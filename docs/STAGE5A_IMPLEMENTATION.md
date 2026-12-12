# TaskFlow — Stage 5A Implementation Summary (MinIO Attachments & Safe Cleanup)

## Implemented Scope (Stage 5A Only)

- **Database & RLS (`alembic/versions/0007_stage5a_attachments.py`):**
  - Added `public.attachments` table (`id`, `organization_id`, `project_id`, `issue_id`, `uploader_id`, `original_filename`, `storage_key`, `mime_type`, `size_bytes`, `checksum_sha256`, `status`, `deleted_at`, `deleted_by_id`, `created_at`, `updated_at`).
  - Enforced `ENABLE ROW LEVEL SECURITY` + `FORCE ROW LEVEL SECURITY` with fail-closed `tenant_isolation` policy and least-privilege `taskflow_app` grants.
- **RBAC (`app/core/permissions.py`):**
  - Added `ProjectPermission.UPLOAD_ATTACHMENT` (`GUEST`, `DEVELOPER`, `PROJECT_LEAD`, `PROJECT_ADMIN`) and `ProjectPermission.DELETE_ATTACHMENT` (`DEVELOPER` own uploads, `PROJECT_LEAD`, `PROJECT_ADMIN`).
- **Storage & Attachments Module (`app/integrations/storage.py`, `app/modules/attachments/*`):**
  - Extended `ObjectStorageBackend` & `S3StorageBackend` with `head_object`, `object_exists`, and short-lived `generate_presigned_download_url`.
  - Implemented `POST /organizations/{org_id}/issues/{issue_id}/attachments`, `GET /organizations/{org_id}/issues/{issue_id}/attachments`, `GET /organizations/{org_id}/attachments/{attachment_id}/presigned-url`, `GET /organizations/{org_id}/attachments/{attachment_id}/download`, and `DELETE /organizations/{org_id}/attachments/{attachment_id}`.
- **Celery Cleanup (`app/workers/celery_app.py`, `app/workers/tasks.py`, `docker-compose.yml`):**
  - Added `file_cleanup` queue and idempotent `taskflow.files.cleanup_deleted_attachment` / `taskflow.files.cleanup_abandoned_uploads` tasks operating inside explicit tenant RLS context.
- **Frontend (`frontend/src/features/issues/IssueAttachmentsPanel.tsx`, `IssueDetailPage.tsx`, `stage5a-api.ts`):**
  - Integrated private attachment list, server-confirmed upload with progress and retry, authorized blob download, and role-aware deletion with confirmation modal.

> Stage 5B (threaded comments/@mentions), Stage 5C/5D (notifications, preferences, delivery, bell UI), and Stage 5E remain outside Stage 5A and await explicit approval.
