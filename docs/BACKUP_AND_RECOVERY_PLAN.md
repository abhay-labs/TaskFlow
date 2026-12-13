# TaskFlow — Backup and Recovery Plan (P0-C)

## 1. Target Objectives (Design Targets vs. Measured Evidence)
- **Target RPO:** `<= 15 minutes`
  - **PostgreSQL:** `wal_level = replica`, `archive_mode = on`, `archive_timeout = 300` (5 min max idle WAL lag), `wal_compression = zstd`, continuous fail-closed `wal-g wal-push`.
  - **MinIO Attachments:** Bucket versioning (`mc version enable`) + every-10-minute version-aware `restic` snapshots (`export_minio_versions.py` + `restic backup`), alerting at `12m` warning and `15m` critical breach (`last_success_unixtime`).
- **Target RTO:** `< 30 minutes` for Hot Standby promotion or cold restore at low/moderate attachment volumes; `< 2 hours` for larger attachment cold WAN restores.

> **Verification Policy:** RPO and RTO figures remain **target objectives** until verified by timed isolated drills recorded in Section 6.

## 2. Implemented Architecture & Credential Separation
1. **PostgreSQL 16 (`infra/postgres/Dockerfile`):**
   - Pinned `wal-g v3.0.10` compiled on Alpine musl with `libsodium` (`USE_LIBSODIUM=1`) on digest-pinned `postgres:16-alpine`.
   - Dedicated role `taskflow_backup` (`NOSUPERUSER`, `NOBYPASSRLS`, `NOREPLICATION`, `pg_read_all_settings`, `pg_read_all_stats`, `EXECUTE` strictly on `pg_catalog.pg_backup_start(text, boolean)`, `pg_catalog.pg_backup_stop(boolean)`, `pg_catalog.pg_switch_wal()`). Zero `SELECT`/`INSERT`/`UPDATE`/`DELETE` on `public.*` or `internal_security.*`.
   - **Existing Cluster Role Provisioning:** `/docker-entrypoint-initdb.d/02-backup-role.sh` only executes on brand-new `PGDATA` initialization. On any pre-existing PostgreSQL cluster/volume, operators must execute:
     ```bash
     docker exec -e PG_BACKUP_PASSWORD='<STRONG_BACKUP_DB_PASSWORD>' taskflow_postgres /usr/local/bin/ensure-backup-role.sh
     ```
   - **Scheduled Physical Base Backups (`pg-physical-backup.sh`):** Daily at `02:00 UTC` via non-root `supercronic` running as OS user `postgres` (`UID 70`) inside the `postgres` container with `flock` serialization, `WALG_UPLOAD_CONCURRENCY=2`, and `wal-g backup-list --detail --json` sentinel verification before advancing `taskflow_pg_physical_basebackup_last_success_unixtime`. Separate daily `age` globals export (`backup_postgres.sh` at `02:15 UTC`) emits `taskflow_pg_globals_export_*` only.
   - `postgres` remains solely on internal network `taskflow_data` (`internal: true`) and ships WAL segments and physical base backups through `s3_egress_proxy` (`BACKUP_S3_ALLOW_HOSTS:BACKUP_S3_ALLOW_PORTS`). Failed `wal-push` or `backup-push` returns non-zero and increments failure metrics.
2. **MinIO Historical Protection & Disk-Backed Staging (`docker-compose.yml` + `infra/backup/`):**
   - `taskflow-attachments` enables bucket versioning (`mc version enable`) and 35-day noncurrent version ILM cleanup (`mc ilm rule add --noncurrent-expire-days 35 --expire-delete-marker`).
   - Application runtime credentials in production must use the scoped `taskflow-app-object-rw` service account (`taskflow_minio_app` — `PutObject`, `GetObject`, `DeleteObject`, `ListBucket` ONLY; zero `s3:DeleteObjectVersion` or `s3:BypassGovernanceRetention`).
   - Non-root `backup_runner` (`UID 10001`, `read_only: true`, `mem_limit: 256m`) exports `ListObjectVersions` + `GetObject(VersionId=...)` (hard-failing if versioning is disabled) to dedicated disk-backed volume `taskflow_backup_staging` (`/var/lib/taskflow-backup/staging`, never `taskflow_miniodata` or RAM `tmpfs`). Preflight checks verify `BACKUP_STAGING_MIN_FREE_MB` and `BACKUP_STAGING_MAX_USAGE_RATIO` (`0.85`) against estimated export size before downloading, emit `taskflow_backup_staging_*` metrics, serialize via `flock`, and clean incomplete staging directories on error/exit.
   - **Host Disk Sizing Requirement:** Provision `taskflow_backup_staging` host volume to at least `2.5x` total current + 35-day noncurrent attachment size plus `BACKUP_STAGING_MIN_FREE_MB` margin, and alert on `TaskFlowBackupStagingSpaceLow` (`>= 85%`).
3. **Offsite Immutability & Identity Split:**
   - **Writer (`BACKUP_S3_ACCESS_KEY`):** `PutObject`, `GetObject`, `ListBucket`, `PutObjectRetention` (`COMPLIANCE` `14d` applied once only to previously untagged object versions; never extends future or renews expired retention), and `DeleteObject` restricted exclusively to `minio-restic/locks/*`.
   - **Verifier (`BACKUP_VERIFIER_S3_ACCESS_KEY`):** Strictly read-only (`GetObject`, `GetObjectVersion`, `ListBucket`), mandatory with zero fallback to writer credentials. `verify_backups.sh` fails closed on `wal-g wal-verify integrity timeline` errors.
   - **Maintainer (`BACKUP_MAINTAINER_S3_ACCESS_KEY`):** Separate privileged identity running `prune_retention.sh` strictly past lock expiry (`KEEP_DAYS >= 21 > OBJECT_LOCK_DAYS=14`). Never apply S3 Lifecycle expiration to shared `minio-restic/` packs.

## 3. Client-Side Encryption, Key Recovery & Compromise Playbook
- **Separate Keys (Never reuse `JWT_SECRET_KEY`, DB passwords, or S3 keys):**
  - `WALG_LIBSODIUM_KEY`: 32-byte base64 key encrypting PostgreSQL base backups & WAL archives.
  - `RESTIC_PASSWORD`: passphrase encrypting MinIO versioned `restic` snapshots.
  - `BACKUP_AGE_PUBLIC_KEY` / offline `BACKUP_AGE_SECRET_KEY`: encrypts `pg_dumpall --globals-only --no-role-passwords` role exports (`postgres/globals/`).
- **Offline Break-Glass Escrow:** Keep dual encrypted offline escrow copies of `WALG_LIBSODIUM_KEY`, `RESTIC_PASSWORD`, and `BACKUP_AGE_SECRET_KEY` independent of runtime servers and secret managers.
- **Rotation:** `restic key add` -> update Secret Manager -> verify -> `restic key remove`; for WAL-G, deploy new `WALG_LIBSODIUM_KEY`, take fresh full `backup-push`, retain old key until prior 21d chain expires.
- **Compromise / Key Loss:** Never fall back to unencrypted backups. On key compromise, rotate S3 keys + all backup encryption keys and re-seed encrypted archives on a new prefix. On total key loss, provision new keys immediately and execute fresh encrypted full backups from live healthy volumes.

## 4. PITR & Attachment Consistency Rules (`reconcile_attachments.py`)
- **`READY`:** `100%` mandatory in restored MinIO at $T$ matching `size_bytes` and `checksum_sha256`. Missing or corrupt `READY` blob fails DR (`exit 2`).
- **`PENDING` / `DELETED` / `PURGED`:** Excluded from mandatory downloadable objects at $T$; stale `PENDING` or `DELETED` rows are swept via existing attachment cleanup tasks on resume.
- Objects created in snapshots strictly after $T$ (`LastModified > T + 5s`) are excluded from restored head bucket state.

## 5. Redis Disaster Recovery & Auth Continuity
- PostgreSQL `user_sessions.revoked_at` and `users.is_active` remain authoritative on every HTTP & WebSocket check.
- **Ordinary Redis crash:** Session/user revocations stay enforced by PostgreSQL; Celery Beat recovers pending `notification_outbox` (`30s`) and `email_delivery_logs` (`60s`) automatically; run attachment cleanup sweep for orphaned `DELETED` rows. Maximum exposure on standalone non-session JTI revocations is bounded by `ACCESS_TOKEN_EXPIRE_MINUTES=15`.
- **Suspected Redis security compromise:** Perform mandatory **zero-overlap JWT key rotation** (`JWT_KEY_ID` rotated, `JWT_PREVIOUS_KEYS_JSON=[]`, `python -m app.modules.auth.jwt_keyring sync`, rolling restart of `backend`), immediately invalidating all in-flight access tokens across FastAPI and PostgreSQL RLS functions.

## 6. Drill & Measurement Log
| Drill Date (UTC) | Scenario | Measured RPO | Measured RTO | Outcome & Notes |
| :--- | :--- | :---: | :---: | :--- |
| 2026-12-13T09:01:27Z | Isolated WAL-G PITR + MinIO versioned DR drill (`tests/integration/test_stage5e_p0c_backup_dr.py`) | 111.47s (fixture scale) | 25.92s (fixture scale) | PASSED (`1 passed in 376.32s`). Verified `wal-g st check read`, `taskflow_backup` least privilege, `s3_egress_proxy` deny, encrypted base backup + WAL outage/recovery, `age` globals decrypt, Object Lock WORM + `backup_writer` deny, prune guardrail, PITR `post_t` exclusion, and `reconcile_attachments.py` (+ corrupted blob negative test). Production RPO/RTO scales with DB/MinIO volume size and offsite bandwidth. |
| 2026-12-13T09:59:23Z | Post-audit remediation DR drill + Object Lock + 140 MiB disk staging + fail-closed WAL verify (`tests/integration/test_stage5e_p0c_backup_dr.py`) | 64.92s (fixture scale) | 13.92s (fixture scale) | PASSED (`2 passed in 188.10s`). Verified non-root `postgres` `supercronic` schedule + `pg-physical-backup.sh` sentinel check + separated globals export metrics, idempotent COMPLIANCE Object Lock (no 12h/13h extension, expired prune via maintainer), 140 MiB disk-backed export + low-space ENOSPC preflight fail, `flock` overlap skip, scoped `taskflow-app-object-rw` `DeleteObjectVersion` deny, and strict JSON `wal-g wal-verify` failure detection. |
