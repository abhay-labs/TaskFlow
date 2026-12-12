export interface AttachmentUploaderSummary {
  id: string;
  full_name: string;
  email?: string | null;
}

export interface AttachmentRead {
  id: string;
  organization_id: string;
  project_id: string;
  issue_id: string;
  uploader_id: string;
  uploader?: AttachmentUploaderSummary | null;
  original_filename: string;
  mime_type: string;
  size_bytes: number;
  checksum_sha256: string;
  status: string;
  can_delete: boolean;
  created_at: string;
  updated_at: string;
}

export interface AttachmentPresignedUrlRead {
  attachment_id: string;
  download_url: string;
  expires_in_seconds: number;
  original_filename: string;
  mime_type: string;
  size_bytes: number;
}

export interface AttachmentDeleteRead {
  id: string;
  status: string;
  deleted_at: string;
}
