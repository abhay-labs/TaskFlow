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
   - Inject production secrets from your deployment secret manager (never commit `.env` or use dev placeholders; verify `DEBUG=false`, `COOKIE_SECURE=true`, strong `JWT_SECRET_KEY`, and unique DB/S3 credentials).
   - Run backward-compatible Alembic migrations (`alembic upgrade head`) using `MIGRATION_DATABASE_URL`.
   - Provision/sync the JWT keyring and policy into PostgreSQL: `python -m app.modules.auth.jwt_keyring sync` (requires `MIGRATION_DATABASE_URL`; omit `MIGRATION_DATABASE_URL` from runtime application containers).
   - Rolling-restart `app-1`, verify `/health/ready` (`database`, `redis`, `storage`, `jwt_sync` all `ok`), then rolling-restart `app-2` and `celery_worker`.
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
