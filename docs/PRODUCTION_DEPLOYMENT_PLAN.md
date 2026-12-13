# TaskFlow — Production Deployment Plan

Aligned with the production topology diagram: **Company Network / VPN** → **Nginx HTTPS** → **App Instance 1 & App Instance 2** → **PostgreSQL Primary + Standby**, **Redis**, **MinIO Storage**, **Monitoring**, and **Encrypted Backups**.

```mermaid
flowchart TB
    VPN["Company Network / VPN\n(Employees & External Clients)"] --> Nginx["Nginx HTTPS Reverse Proxy\n(TLS 1.3 · Rate Limit · WS Upgrade)"]
    Nginx --> App1["App Instance 1\n(FastAPI + Gunicorn/Uvicorn)"]
    Nginx --> App2["App Instance 2\n(FastAPI + Gunicorn/Uvicorn)"]

    App1 & App2 --> PGPrimary[("PostgreSQL Primary\n(WAL Streaming)")]
    PGPrimary --> PGStandby[("PostgreSQL Standby\n(Hot Standby / Read Replica)")]
    App1 & App2 --> Redis[("Redis 7\n(Auth · Cache · Celery · Pub/Sub)")]
    App1 & App2 --> MinIO[("MinIO Object Storage\n(Private Buckets)")]

    Workers["Celery Background Workers"] --> PGPrimary & Redis & MinIO
    Keycloak["Keycloak OIDC + MFA"] --> PGPrimary
    Nginx --> Keycloak

    Mon["Monitoring\n(Prometheus + Grafana)"] -.-> App1 & App2 & PGPrimary & Workers
    PGPrimary & PGStandby & MinIO --> Backups["Encrypted Off-Host Backups"]
```

## Production Rollout Checklist
1. **Host & Network:** Dedicated Linux server(s) inside company VPN (or DMZ for external client Nginx ingress only); firewall drops external access to ports `5432`, `6379`, `9000`, `9090`.
2. **Stateless App Scaling:** Minimum 2 FastAPI instances behind Nginx upstream (`least_conn` for REST, `ip_hash` or stateless JWT WS handshake with Redis Pub/Sub).
3. **Database High Availability:** PostgreSQL Primary with synchronous/async streaming replication to Hot Standby (`wal_level = replica`), monitored via replication lag alerts.
4. **Zero-Downtime Deploys:**
   - Take pre-deploy `pg_dump` snapshot.
   - Inject production secrets from your deployment secret manager (never commit `.env` or use dev placeholders; verify `DEBUG=false`, `COOKIE_SECURE=true`, strong `JWT_SECRET_KEY`, `REDIS_PASSWORD`, `MINIO_ROOT_*`, `MINIO_APP_*`, and unique DB/S3 credentials).
   - Start infrastructure (`postgres`, `redis`, `minio`, `minio_init`) cleanly before migrations, then run backward-compatible Alembic migrations and JWT keyring sync in an ephemeral job supplying `MIGRATION_DATABASE_URL` (which is **never** present in runtime `backend` or `celery_worker` containers):
     ```bash
     docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.production run --rm --no-deps \
       -e MIGRATION_DATABASE_URL="$MIGRATION_DATABASE_URL" \
       -e POSTGRES_APP_PASSWORD="$POSTGRES_APP_PASSWORD" \
       -e POSTGRES_SUPERADMIN_PASSWORD="$POSTGRES_SUPERADMIN_PASSWORD" \
       backend sh -c "alembic upgrade head && python -m app.modules.auth.jwt_keyring sync"
     ```
   - Rolling-restart `app-1` (`backend`), wait for container healthcheck (`GET /health/ready` verifying `database`, `redis`, `storage`, `jwt_sync` all `ok`), then `celery_worker` (`python -m app.workers.healthcheck` bounded worker ping), and `frontend` (`depends_on: backend: condition: service_healthy`).
5. **Rollback Procedure:** Drain traffic from new app containers, revert to previous immutable image tag, re-sync the matching JWT keyring if rotated (`python -m app.modules.auth.jwt_keyring sync`), and execute `alembic downgrade -1` (or restore pre-deploy snapshot if schema change was destructive).

## Secret Management & JWT Key Rotation Runbook
1. **Secret Provisioning Requirements:**
   - Supply `JWT_KEY_ID`, `JWT_SECRET_KEY` (>=32 high-entropy random bytes), `DATABASE_URL` (`taskflow_app`), `SUPERADMIN_DATABASE_URL` (`taskflow_superadmin`), `STORAGE_ACCESS_KEY`, `STORAGE_SECRET_KEY`, `REDIS_URL`, and `SMTP_PASSWORD` exclusively via Secret Manager / encrypted CI/CD env injection.
   - Keep `MIGRATION_DATABASE_URL` restricted to migration and `jwt_keyring sync` administration jobs.
2. **Planned Key Rotation (`kid` Overlap Policy):**
   - Generate a new random 64-byte secret and assign a new unique `JWT_KEY_ID` (e.g., `key-2026-12`).
   - Move the outgoing active secret into `JWT_PREVIOUS_KEYS_JSON` with an explicit UTC `expires_at` strictly covering at least the active `ACCESS_TOKEN_EXPIRE_MINUTES` window plus clock skew (recommended overlap: `30–60 minutes` for 15-minute access tokens; never indefinite):
     ```json
     [{"kid":"key-2026-11","secret":"<FROM_SECRET_MANAGER>","expires_at":"2026-12-13T01:00:00Z"}]
     ```
   - Run `python -m app.modules.auth.jwt_keyring sync` via `MIGRATION_DATABASE_URL` so both `auth_secrets` (`signing` + `verify` overlap keys) and `auth_jwt_policy` are updated before app restart.
   - Perform a rolling restart of FastAPI instances (`app-1`, `app-2`) and `celery_worker`. New logins/refreshes sign exclusively with `JWT_KEY_ID`; in-flight unexpired tokens signed by `key-2026-11` remain verifiable until `expires_at`.
   - After `expires_at` passes, remove the retired entry (`JWT_PREVIOUS_KEYS_JSON=[]`) and re-run `python -m app.modules.auth.jwt_keyring sync`.
3. **Emergency Compromise Rotation (Zero Overlap):**
   - Set a brand-new `JWT_KEY_ID` + `JWT_SECRET_KEY`, set `JWT_PREVIOUS_KEYS_JSON=[]`, immediately run `python -m app.modules.auth.jwt_keyring sync`, and rolling-restart all app instances (immediately invalidating compromised access tokens across both FastAPI and PostgreSQL; revoke affected `user_sessions` if refresh cookies are also suspect).
4. **Startup & Readiness Failure Troubleshooting:**
   - **Startup fails with `Settings` `ValidationError` naming a variable:** Inspect the named variable in your secret manager/environment (secrets themselves are never printed). Ensure `APP_ENV=production` has `DEBUG=false`, `COOKIE_SECURE=true`, PostgreSQL non-dev credentials, S3/MinIO non-dev keys, non-wildcard `CORS_ORIGINS`, and valid `JWT_ISSUER`/`JWT_AUDIENCE`.
   - **Startup fails or `/health/ready` returns `503` with `jwt_sync: error: ...`:** FastAPI's `JWT_KEY_ID`, `JWT_SECRET_KEY`, `JWT_PREVIOUS_KEYS_JSON`, `JWT_ISSUER`, or `JWT_AUDIENCE` does not match PostgreSQL `internal_security`. Run `python -m app.modules.auth.jwt_keyring sync` with `MIGRATION_DATABASE_URL` and re-check `python -m app.modules.auth.jwt_keyring check`.

## Production Edge, TLS, Proxy & Network Security (P0-B)

### 1. Supported TLS Deployment Models
1. **Model A — External Trusted HTTPS Ingress / Load Balancer (`EDGE_TLS_MODE=external_ingress`):**
   - Browser clients connect over HTTPS to an external reverse proxy or cloud/corporate load balancer (`<your-taskflow-domain>` DNS `A`/`AAAA`/`CNAME` managed with ACME/enterprise PKI certificates at the ingress tier).
   - Ingress terminates TLS 1.2/1.3 and forwards HTTP traffic over a private network to `frontend:8080`, setting `X-Forwarded-Proto: https` and appending to `X-Forwarded-For`.
   - Nginx emits `Strict-Transport-Security` and `Content-Security-Policy` (`wss:` + `upgrade-insecure-requests`).
2. **Model B — Direct TLS Termination at Nginx (`EDGE_TLS_MODE=nginx_tls`):**
   - Host/orchestrator mounts read-only TLS certificate and private key (`TLS_CERTS_DIR:/etc/nginx/certs:ro` with `tls.crt` and `tls.key`). Private keys are never baked into images or committed to Git.
   - Nginx listens on internal ports `8080` (HTTP -> `301 https://$host...`, keeping loopback `/nginx-health` HTTP `200` for container liveness) and `8443` (HTTPS, TLS 1.2 + TLS 1.3 with AEAD ciphers, HTTP/2 enabled).
   - Both models reject startup cleanly in `APP_ENV=production` if `EDGE_TLS_MODE=disabled`, if `nginx_tls` cert/key files are missing/unreadable, or if `PROXY_HEADERS_ENABLED=true` lacks explicit `TRUSTED_PROXY_IPS`.

### 2. Non-Root Edge Container Hardening
- `frontend/Dockerfile` builds static assets in Node and executes `nginx:1.27-alpine` completely unprivileged as `USER 10001:10001` (`uid=10001`, `gid=10001`) on unprivileged ports `8080`/`8443`.
- Runtime PID, `.conf` templates, and Nginx temp buffers write exclusively to `/tmp/nginx`, enabling `read_only: true` root filesystem, `tmpfs: /tmp:rw,noexec,nosuid,size=64m`, `cap_drop: [ALL]`, and `no-new-privileges:true`.
- Static `/usr/share/nginx/html` and `/etc/nginx` remain read-only (`chmod a+rX`); startup runs `nginx -t` before accepting traffic.

### 3. Security Headers & Content-Security-Policy (CSP)
- Shared snippets apply `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`, and `Content-Security-Policy` with `always` (including `404`/`413`/`5xx` error responses and `/api/` / `/assets/` locations).
- **CSP Directives:** `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self' wss:; base-uri 'self'; object-src 'none'; form-action 'self'; frame-ancestors 'none'` (local HTTP dev drops HSTS and allows `ws: wss:`).
- **Documented Exception:** `style-src 'self' 'unsafe-inline'` is retained without `'unsafe-eval'` so `@dnd-kit` Kanban transform styles, dynamic label color indicators, and upload progress bars work; all JS scripts remain strictly `script-src 'self'`.

### 4. Upload Limits, WebSockets & Trusted Proxies
- **Uploads:** FastAPI enforces `MAX_UPLOAD_BYTES=10485760` (`10 MiB`), magic-byte/MIME validation, and per-user upload rate limits; Nginx configures `NGINX_CLIENT_MAX_BODY_SIZE=12m` (10 MiB binary + multipart framing headroom), `proxy_request_buffering off`, `60s` client body timeout, and JSON `413` responses (`error.code = payload_too_large`). Unlimited `0` is rejected at container startup.
- **WebSockets (`/api/v1/ws/`):** Explicit `proxy_http_version 1.1`, `Upgrade`/`Connection` map, `proxy_read_timeout 300s`, `proxy_send_timeout 300s`, `proxy_buffering off`, `proxy_cache off`, and `Cache-Control: no-store`.
- **Trusted Proxy & Client IP Handling:** `backend/app/server.py` configures Uvicorn `--proxy-headers` and `ProxyHeadersMiddleware` **only** when `PROXY_HEADERS_ENABLED=true` with explicit CIDRs in `TRUSTED_PROXY_IPS` (e.g., `172.28.10.0/24` + ingress CIDR). Production startup rejects unrestricted `*` and invalid CIDRs; direct exposure keeps `PROXY_HEADERS_ENABLED=false` so spoofed `X-Forwarded-For` headers are ignored.

### 5. Network Isolation, Commands & TLS Rollback
- **Local Development:**
  ```bash
  docker compose up -d --build
  ```
  Exposes `frontend` on `5173:8080` (`EDGE_TLS_MODE=disabled`, no HSTS) and dev infra ports locally.
- **Production (`docker-compose.prod.yml`):**
  ```bash
  # Model A (External HTTPS Ingress):
  EDGE_TLS_MODE=external_ingress docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.production up -d --build
  # Model B (TLS at Nginx):
  EDGE_TLS_MODE=nginx_tls TLS_CERTS_DIR=/etc/taskflow/certs docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.production up -d --build
  ```
  Only `frontend` publishes ports (`80:8080`, `443:8443`). `postgres`, `redis`, and `minio` sit on internal-only network `taskflow_data`; `backend` and `celery_worker` have zero host-exposed ports (`taskflow_internal` `172.28.10.0/24`).
- **TLS Certificate Renewal & Rollback:** Replace `tls.crt`/`tls.key` in `TLS_CERTS_DIR` atomically and recreate/reload `frontend` (`docker compose ... up -d --force-recreate frontend`) or renew at ingress; on failure, restore previous cert files/previous image tag and re-verify `nginx -t` and `/nginx-health`.
- **Edge Troubleshooting:**
  - `502 Bad Gateway` on `/api/`: confirm `backend` is running on `taskflow_internal` and `BACKEND_UPSTREAM=backend:8000`.
  - `413 payload_too_large` below `10 MiB`: verify `NGINX_CLIENT_MAX_BODY_SIZE=12m` in frontend env; above `10 MiB`, FastAPI `MAX_UPLOAD_BYTES` is intentionally enforced.
  - Rate limit tracking proxy IP instead of client IP: confirm `PROXY_HEADERS_ENABLED=true` and `TRUSTED_PROXY_IPS` covers the Nginx/ingress subnet CIDR (`172.28.10.0/24`).

## Backup & Disaster Recovery Operations (P0-C)
- **Local Core Dev (No Cloud Required):** `docker compose up -d --build` runs with `BACKUP_ENABLED=false` and `PG_ARCHIVE_MODE=off` cleanly under `<1.4 GB` container caps.
- **Production Backup Profile:**
  ```bash
  COMPOSE_PROFILES=core,backup,monitoring docker compose -f docker-compose.yml -f docker-compose.prod.yml --env-file .env.production up -d --build
  ```
  - Production `STORAGE_ACCESS_KEY` must use the dedicated scoped `taskflow-app-object-rw` service account (`taskflow_minio_app`, zero `s3:DeleteObjectVersion` or `s3:BypassGovernanceRetention`). `MINIO_ROOT_USER` and `MINIO_ROOT_PASSWORD` remain strictly isolated to `minio` and `minio_init` and are never injected into `backend` or `celery_worker`.
  - **Existing PostgreSQL Volume Upgrades / Role Credential Reconciliation:** `01-init-roles.sh` only creates roles if absent during fresh `PGDATA` initialization and never silently alters existing installations. On existing volumes, execute explicit reconciliation without logging passwords:
    ```bash
    docker exec -e POSTGRES_USER="$POSTGRES_USER" -e POSTGRES_DB="$POSTGRES_DB" \
      -e POSTGRES_APP_PASSWORD="$POSTGRES_APP_PASSWORD" -e POSTGRES_SUPERADMIN_PASSWORD="$POSTGRES_SUPERADMIN_PASSWORD" \
      -e POSTGRES_REQUIRE_EXPLICIT_PASSWORDS=true taskflow_postgres \
      /usr/local/bin/ensure-runtime-roles.sh --reconcile-passwords
    docker exec -e POSTGRES_USER="$POSTGRES_USER" -e POSTGRES_DB="$POSTGRES_DB" \
      -e PG_BACKUP_PASSWORD="$PG_BACKUP_PASSWORD" -e BACKUP_ENABLED=true \
      -e POSTGRES_REQUIRE_EXPLICIT_PASSWORDS=true taskflow_postgres \
      /usr/local/bin/ensure-backup-role.sh --reconcile-passwords
    ```
  - Provision host storage for `taskflow_backup_staging` (>= 2.5x attachment bucket + 35d noncurrent history) and monitor `TaskFlowBackupStagingSpaceLow`.
  - Scheduled physical `wal-g backup-push` runs at `02:00 UTC` as OS user `postgres`; `backup_runner` runs `*/10` MinIO snapshots, `02:15 UTC` globals export, and `04:00 UTC` read-only verification using strictly separated `BACKUP_VERIFIER_S3_*` credentials; `prune_retention.sh` runs manually/separately under `taskflow-backup-maintainer` past `BACKUP_OBJECT_LOCK_DAYS` (`>= 21d > 14d`).
  - See [BACKUP_AND_RECOVERY_PLAN.md](file:///E:/taskflow/docs/BACKUP_AND_RECOVERY_PLAN.md) for offline key escrow, RPO/RTO alerts, Redis compromise JWT rotation, and PITR runbooks.
