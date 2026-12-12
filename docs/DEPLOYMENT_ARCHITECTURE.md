# TaskFlow — Deployment Architecture

## 1. Containerized Topology (Docker Compose & Production)
- **`frontend`**: React SPA built via multi-stage Node → unprivileged Nginx container (`uid=10001:10001`, ports `8080`/`8443`, `read_only` rootfs, `/nginx-health` liveness) serving static assets and reverse-proxying `/api`, `/api/v1/ws/`, and `/health/`.
- **`backend`**: Python 3.13 + FastAPI + Uvicorn runner (`app/server.py`) with explicit `PROXY_HEADERS_ENABLED` / `TRUSTED_PROXY_IPS` validation (`--proxy-headers`, never `*` in production).
- **`celery_worker`**: Same backend image running `celery -A app.workers.celery_app worker --loglevel=info` for async notifications, `@mentions`, and automation rules.
- **`postgres`**: PostgreSQL 16 with persistent volume, automated `pg_dump` backup script, and healthcheck.
- **`redis`**: Redis 7 for Celery broker, JWT JTI revocation list, rate limiting, and WebSocket Pub/Sub.

## 2. Environment Separation
- **Development (`.env.development`):** `DEBUG=true`, `COOKIE_SECURE=false`, relaxed local CORS (`localhost:5173`), verbose SQL/request logs.
- **Production (`.env.production`):** `DEBUG=false`, `COOKIE_SECURE=true`, HTTPS-only strict CORS origins, strong 64-byte `JWT_SECRET_KEY`, bounded DB pool sizes, S3/object storage credentials, JSON structured logs.

## 3. Health Checks, Backups & Rollback
- **Liveness (`/health/live`):** Confirms FastAPI process responsiveness.
- **Readiness (`/health/ready`):** Verifies PostgreSQL (`SELECT 1`) and Redis (`PING`) connectivity before receiving load-balancer traffic.
- **Migrations & Rollback:** Run `alembic upgrade head` in release pre-deploy step; rollback uses `alembic downgrade -1` paired with pre-deploy PostgreSQL snapshot (`pg_dump`).
