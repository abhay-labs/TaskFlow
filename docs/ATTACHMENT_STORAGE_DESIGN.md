# TaskFlow — Attachment Storage Architecture (Stage 5A)

## 1. Storage Abstraction (`ObjectStorageBackend` & `S3StorageBackend`)

- Binary payloads are never stored in PostgreSQL; metadata, authorization bindings, and lifecycle state live in `public.attachments`.
- `app/integrations/storage.py` defines `ObjectStorageBackend` (Protocol) with async methods:
  - `put_object(key, data, content_type)`
  - `get_object(key)`
  - `delete_object(key)` (idempotent: ignores 404/`NoSuchKey`)
  - `head_object(key)`
  - `object_exists(key)`
  - `generate_presigned_download_url(key, expires_seconds, filename=None, content_type=None)`
- `S3StorageBackend` wraps `boto3` with Signature Version 4 (`s3v4`), path-style addressing, internal service endpoint (`STORAGE_ENDPOINT_URL`), and optional browser-facing signing endpoint (`STORAGE_PUBLIC_ENDPOINT_URL`) so presigned signatures match the caller's host header cleanly.
- Migrating from MinIO to AWS S3 or another S3-compatible provider requires changing environment variables only.

## 2. Bucket Privacy & Unpredictable Object Keys

- MinIO bucket (`STORAGE_BUCKET=taskflow-attachments`) remains strictly private; anonymous `GET` requests return `403`.
- Storage keys follow `orgs/{org_id}/projects/{project_id}/issues/{issue_id}/{uuid4().hex}{ext}` and never incorporate original client filenames.
- Short-lived presigned URLs (`ATTACHMENT_PRESIGN_EXPIRY_SECONDS=120`) are generated exclusively after passing PostgreSQL RLS + `OrganizationMembership` + `ProjectMembership` + `ProjectPermission.ACCESS_PRIVATE_ATTACHMENTS` authorization.
- Direct streaming (`GET .../download?mode=stream`) sets `Content-Disposition: attachment`, `X-Content-Type-Options: nosniff`, and `Cache-Control: private, no-store`.

## 3. Upload Validation & Security Controls

`app/modules/attachments/validation.py` validates every upload server-side before S3 writes:
1. **Path traversal & filename hardening:** Rejects null bytes, `/`, `\`, `..`, control characters, lengths > 255, and blocked executable/markup extensions (`.exe`, `.dll`, `.bat`, `.ps1`, `.sh`, `.svg`, `.html`, `.js`, `.php`, etc.).
2. **Allowlist & size limits:** Enforces `ATTACHMENT_ALLOWED_EXTENSIONS`, `ATTACHMENT_ALLOWED_MIME_TYPES`, non-empty payload, and `MAX_UPLOAD_BYTES` (bounded chunk reader preventing memory exhaustion).
3. **Magic-byte inspection:** Always rejects PE/MZ (`MZ`), ELF (`\x7fELF`), Mach-O, shell shebangs (`#!`), PHP tags, and HTML/SVG markup regardless of extension or declared header; verifies binary file signatures (PNG, JPEG, GIF, WEBP, PDF, ZIP/Office OpenXML, valid UTF-8/JSON).
4. **Canonical MIME derivation:** Ignores `application/octet-stream` guessing and rejects mismatched declared MIME headers (e.g., `text/html` on `.png`).
5. **Upload rate limiting:** Redis sliding window `RATE_LIMIT_UPLOAD_PER_MIN` keyed per `(user_id, org_id)`.

## 4. Upload Consistency & Idempotent Cleanup

- **Upload flow:** Inserts `PENDING` row -> uploads binary to object storage -> transitions row to `READY`, appends `ATTACHMENT_UPLOADED` to `issue_history` & `audit_events`, and commits. If S3 upload fails, the transaction rolls back so no orphan metadata persists.
- **Deletion flow:** Authorizes `ProjectPermission.DELETE_ATTACHMENT` (additionally restricting `DEVELOPER` to own uploads; `VIEWER`/`GUEST` rejected `403`), transitions status to `DELETED` with `deleted_at`/`deleted_by_id`, appends `ATTACHMENT_DELETED` history & audit events, commits, and dispatches `taskflow.files.cleanup_deleted_attachment` on queue `file_cleanup`.
- **Celery cleanup:** Workers connect via `NullPool` as least-privilege `taskflow_app` (`NOBYPASSRLS`) and acquire explicit `set_tenant_context(session, org_id)`. Both `cleanup_deleted_attachment_task` and `cleanup_abandoned_uploads_task` are idempotent (`PURGED` or already-missing S3 keys succeed without corruption) and retry transient storage failures with exponential backoff.

## 5. PostgreSQL RLS (`public.attachments`)

- Enabled and forced: `ALTER TABLE public.attachments ENABLE ROW LEVEL SECURITY; ALTER TABLE public.attachments FORCE ROW LEVEL SECURITY;`
- Fail-closed policy: `organization_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid`
- Privileges: `REVOKE ALL FROM PUBLIC, taskflow_superadmin;` and `GRANT SELECT, INSERT, UPDATE, DELETE TO taskflow_app;`
- Zero custom-GUC bypasses and zero new `SECURITY DEFINER` routines.
