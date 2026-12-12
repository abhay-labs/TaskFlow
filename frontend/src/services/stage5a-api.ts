import {
  ApiRequestError,
  apiRequest,
  apiUrl,
  getAccessToken,
  refreshAccessToken,
} from "@/services/api-client";
import type {
  AttachmentDeleteRead,
  AttachmentPresignedUrlRead,
  AttachmentRead,
} from "@/types/stage5a";

function parseXhrError(status: number, responseText: string): ApiRequestError {
  try {
    const parsed = JSON.parse(responseText) as {
      error?: { code?: string; message?: string; request_id?: string | null };
    };
    if (parsed?.error) {
      return new ApiRequestError(
        status,
        parsed.error.code || `http_${status}`,
        parsed.error.message || `Upload failed with HTTP ${status}`,
        parsed.error.request_id,
      );
    }
  } catch {
    // Non-JSON response body
  }
  return new ApiRequestError(status, `http_${status}`, `Upload failed with HTTP ${status}`);
}

function sendXhrUpload(
  url: string,
  file: File,
  token: string | null,
  onProgress?: (percent: number) => void,
): Promise<{ status: number; responseText: string }> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url, true);
    xhr.withCredentials = true;
    if (token) {
      xhr.setRequestHeader("Authorization", `Bearer ${token}`);
    }
    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable && ev.total > 0 && onProgress) {
        onProgress(Math.min(99, Math.round((ev.loaded / ev.total) * 100)));
      }
    };
    xhr.onload = () => {
      resolve({ status: xhr.status, responseText: xhr.responseText || "" });
    };
    xhr.onerror = () => {
      reject(new ApiRequestError(0, "network_error", "Network error while uploading attachment"));
    };
    const formData = new FormData();
    formData.append("file", file, file.name);
    xhr.send(formData);
  });
}

export const stage5aApi = {
  listIssueAttachments: (orgId: string, issueId: string) =>
    apiRequest<AttachmentRead[]>(`/organizations/${orgId}/issues/${issueId}/attachments`),

  uploadIssueAttachment: async (
    orgId: string,
    issueId: string,
    file: File,
    onProgress?: (percent: number) => void,
  ): Promise<AttachmentRead> => {
    const url = apiUrl(`/organizations/${orgId}/issues/${issueId}/attachments`);
    let token = getAccessToken();
    let res = await sendXhrUpload(url, file, token, onProgress);
    if (res.status === 401) {
      const nextToken = await refreshAccessToken();
      if (nextToken) {
        token = nextToken;
        res = await sendXhrUpload(url, file, token, onProgress);
      }
    }
    if (res.status < 200 || res.status >= 300) {
      throw parseXhrError(res.status, res.responseText);
    }
    onProgress?.(100);
    return JSON.parse(res.responseText) as AttachmentRead;
  },

  getPresignedDownloadUrl: (orgId: string, attachmentId: string) =>
    apiRequest<AttachmentPresignedUrlRead>(
      `/organizations/${orgId}/attachments/${attachmentId}/presigned-url`,
    ),

  downloadAttachmentFile: async (
    orgId: string,
    attachmentId: string,
    filename: string,
  ): Promise<void> => {
    const url = apiUrl(`/organizations/${orgId}/attachments/${attachmentId}/download?mode=stream`);
    const doFetch = (token: string | null) =>
      fetch(url, {
        method: "GET",
        credentials: "include",
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });

    let response = await doFetch(getAccessToken());
    if (response.status === 401) {
      const nextToken = await refreshAccessToken();
      if (nextToken) {
        response = await doFetch(nextToken);
      }
    }
    if (!response.ok) {
      const text = await response.text();
      throw parseXhrError(response.status, text);
    }
    const blob = await response.blob();
    const objectUrl = URL.createObjectURL(blob);
    try {
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
    } finally {
      URL.revokeObjectURL(objectUrl);
    }
  },

  deleteAttachment: (orgId: string, attachmentId: string) =>
    apiRequest<AttachmentDeleteRead>(`/organizations/${orgId}/attachments/${attachmentId}`, {
      method: "DELETE",
    }),
};
