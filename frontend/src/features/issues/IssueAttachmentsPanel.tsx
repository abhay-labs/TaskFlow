import { ChangeEvent, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  Download,
  FileArchive,
  FileText,
  Image as ImageIcon,
  Paperclip,
  RefreshCw,
  Trash2,
  Upload,
} from "lucide-react";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiRequestError } from "@/services/api-client";
import { stage5aApi } from "@/services/stage5a-api";
import type { AttachmentRead } from "@/types/stage5a";

interface IssueAttachmentsPanelProps {
  orgId: string;
  issueId: string;
  canUpload: boolean;
  canView: boolean;
  isArchived: boolean;
  onChanged?: () => void;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function FileTypeIcon({ mimeType }: { mimeType: string }) {
  if (mimeType.startsWith("image/")) {
    return <ImageIcon className="h-4 w-4 shrink-0 text-sky-600 dark:text-sky-400" />;
  }
  if (mimeType === "application/zip" || mimeType.includes("spreadsheet") || mimeType.includes("word")) {
    return <FileArchive className="h-4 w-4 shrink-0 text-amber-600 dark:text-amber-400" />;
  }
  return <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />;
}

export function IssueAttachmentsPanel({
  orgId,
  issueId,
  canUpload,
  canView,
  isArchived,
  onChanged,
}: IssueAttachmentsPanelProps) {
  const queryClient = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [uploadProgress, setUploadProgress] = useState<number>(0);
  const [failedFile, setFailedFile] = useState<File | null>(null);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [confirmDeleteAtt, setConfirmDeleteAtt] = useState<AttachmentRead | null>(null);

  const queryKey = ["issue-attachments", orgId, issueId];

  const {
    data: attachments = [],
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery({
    queryKey,
    queryFn: () => stage5aApi.listIssueAttachments(orgId, issueId),
    enabled: Boolean(orgId && issueId && canView),
  });

  const uploadMut = useMutation({
    mutationFn: (file: File) =>
      stage5aApi.uploadIssueAttachment(orgId, issueId, file, (pct) => setUploadProgress(pct)),
    onMutate: () => {
      setUploadProgress(5);
      setUploadError(null);
      setFailedFile(null);
    },
    onSuccess: () => {
      setUploadProgress(0);
      setFailedFile(null);
      setUploadError(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
      queryClient.invalidateQueries({ queryKey });
      onChanged?.();
    },
    onError: (err, file) => {
      setUploadProgress(0);
      setFailedFile(file);
      setUploadError(
        err instanceof ApiRequestError
          ? err.message
          : "Attachment upload failed. Please check the file and retry.",
      );
      if (fileInputRef.current) fileInputRef.current.value = "";
    },
  });

  const deleteMut = useMutation({
    mutationFn: (attachmentId: string) => stage5aApi.deleteAttachment(orgId, attachmentId),
    onSuccess: () => {
      setConfirmDeleteAtt(null);
      queryClient.invalidateQueries({ queryKey });
      onChanged?.();
    },
    onError: (err) => {
      setConfirmDeleteAtt(null);
      setDownloadError(
        err instanceof ApiRequestError ? err.message : "Failed to delete attachment.",
      );
    },
  });

  const handleFileSelected = (e: ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    uploadMut.mutate(file);
  };

  const handleDownload = async (att: AttachmentRead) => {
    setDownloadError(null);
    setDownloadingId(att.id);
    try {
      await stage5aApi.downloadAttachmentFile(orgId, att.id, att.original_filename);
    } catch (err) {
      setDownloadError(
        err instanceof ApiRequestError ? err.message : "Failed to download attachment.",
      );
    } finally {
      setDownloadingId(null);
    }
  };

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-2 border-b border-border py-3.5">
        <CardTitle className="flex items-center gap-2 text-sm font-semibold">
          <Paperclip className="h-4 w-4 text-primary" />
          Attachments ({attachments.length})
        </CardTitle>
        {canUpload && !isArchived && (
          <div>
            <input
              ref={fileInputRef}
              type="file"
              aria-label="Upload attachment file"
              className="hidden"
              accept=".png,.jpg,.jpeg,.gif,.webp,.pdf,.txt,.csv,.md,.json,.zip,.docx,.xlsx"
              onChange={handleFileSelected}
              disabled={uploadMut.isPending}
            />
            <Button
              type="button"
              size="sm"
              variant="outline"
              disabled={uploadMut.isPending}
              onClick={() => fileInputRef.current?.click()}
            >
              <Upload className="h-3.5 w-3.5" />
              {uploadMut.isPending ? `Uploading (${uploadProgress}%)` : "Upload File"}
            </Button>
          </div>
        )}
      </CardHeader>
      <CardContent className="space-y-3 pt-4">
        {uploadMut.isPending && (
          <div className="space-y-1.5 rounded-lg border border-sky-200 bg-sky-50 p-3 text-xs text-sky-900 dark:border-sky-800/70 dark:bg-sky-950/50 dark:text-sky-200">
            <div className="flex items-center justify-between">
              <span className="font-medium">Uploading to secure object storage...</span>
              <span className="tabular-nums">{uploadProgress}%</span>
            </div>
            <div className="h-1.5 w-full overflow-hidden rounded-full bg-sky-200 dark:bg-sky-900">
              <div
                className="h-full bg-sky-600 transition-all dark:bg-sky-400"
                style={{ width: `${uploadProgress}%` }}
              />
            </div>
          </div>
        )}

        {uploadError && (
          <div
            role="alert"
            className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive"
          >
            <div className="flex items-center gap-2">
              <AlertCircle className="h-4 w-4 shrink-0" />
              <span>{uploadError}</span>
            </div>
            {failedFile && canUpload && !isArchived && (
              <Button
                type="button"
                size="xs"
                variant="outline"
                onClick={() => uploadMut.mutate(failedFile)}
              >
                <RefreshCw className="h-3 w-3" />
                Retry Upload
              </Button>
            )}
          </div>
        )}

        {downloadError && (
          <div
            role="alert"
            className="flex items-center justify-between gap-2 rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-xs text-destructive"
          >
            <span>{downloadError}</span>
            <button
              type="button"
              className="underline"
              onClick={() => setDownloadError(null)}
            >
              Dismiss
            </button>
          </div>
        )}

        {!canView ? (
          <p className="py-4 text-center text-xs text-muted-foreground">
            You do not have permission to view attachments on this issue.
          </p>
        ) : isLoading ? (
          <div className="space-y-2 py-2">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : isError ? (
          <div className="flex items-center justify-between rounded-lg border border-destructive/30 bg-destructive/10 p-3 text-xs text-destructive">
            <span>
              {error instanceof ApiRequestError
                ? error.message
                : "Unable to load issue attachments."}
            </span>
            <Button type="button" size="xs" variant="outline" onClick={() => refetch()}>
              Retry
            </Button>
          </div>
        ) : attachments.length === 0 ? (
          <p className="py-4 text-center text-sm text-muted-foreground">
            No attachments uploaded yet. Supported types: images, PDF, text, CSV, Markdown, JSON, ZIP, Office docs.
          </p>
        ) : (
          <ul className="divide-y divide-border rounded-lg border border-border">
            {attachments.map((att) => (
              <li
                key={att.id}
                className="flex flex-wrap items-center justify-between gap-3 px-3.5 py-2.5 text-sm transition-colors hover:bg-muted/40"
              >
                <div className="flex min-w-0 items-center gap-2.5">
                  <FileTypeIcon mimeType={att.mime_type} />
                  <div className="min-w-0">
                    <div className="truncate font-medium text-foreground">
                      {att.original_filename}
                    </div>
                    <div className="flex flex-wrap items-center gap-2 text-[11px] text-muted-foreground">
                      <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
                        {att.mime_type}
                      </Badge>
                      <span>{formatBytes(att.size_bytes)}</span>
                      <span title={`SHA-256: ${att.checksum_sha256}`}>
                        sha256:{att.checksum_sha256.slice(0, 10)}
                      </span>
                      {att.uploader && <span>by {att.uploader.full_name}</span>}
                      <span>{new Date(att.created_at).toLocaleString()}</span>
                    </div>
                  </div>
                </div>
                <div className="flex items-center gap-1.5">
                  <Button
                    type="button"
                    size="xs"
                    variant="outline"
                    disabled={downloadingId === att.id}
                    aria-label={`Download ${att.original_filename}`}
                    onClick={() => handleDownload(att)}
                  >
                    <Download className="h-3.5 w-3.5" />
                    {downloadingId === att.id ? "Downloading..." : "Download"}
                  </Button>
                  {att.can_delete && !isArchived && (
                    <Button
                      type="button"
                      size="xs"
                      variant="outline"
                      disabled={deleteMut.isPending}
                      aria-label={`Delete ${att.original_filename}`}
                      className="text-destructive hover:bg-destructive/10"
                      onClick={() => setConfirmDeleteAtt(att)}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </CardContent>

      <ConfirmDialog
        open={Boolean(confirmDeleteAtt)}
        title="Delete attachment?"
        description={
          confirmDeleteAtt
            ? `"${confirmDeleteAtt.original_filename}" will be deleted from this issue and scheduled for object storage purge.`
            : ""
        }
        confirmLabel={deleteMut.isPending ? "Deleting..." : "Delete Attachment"}
        destructive
        onCancel={() => setConfirmDeleteAtt(null)}
        onConfirm={() => {
          if (confirmDeleteAtt) deleteMut.mutate(confirmDeleteAtt.id);
        }}
      />
    </Card>
  );
}
