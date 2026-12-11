# TaskFlow — Local Development Docker Configuration Plan

## 1. Profile Architecture for an 8 GB RAM Development Machine
To keep daily local development lightweight on an 8 GB RAM machine while supporting full-stack enterprise testing on demand, `docker-compose.yml` defines three profiles:

| Profile | Services Included | Activation | Target Memory Budget* |
| :--- | :--- | :--- | :---: |
| **`core` (default)** | `postgres`, `redis`, `minio`, `minio_init`, `backend`, `celery_worker`, `frontend` | `docker compose up -d` | ~1.9 GB target |
| **`oidc` (optional)** | `keycloak` (`start-dev`, `-Xms256m -Xmx512m`) | `docker compose --profile oidc up -d` | +~640 MB target |
| **`monitoring` (optional)** | `prometheus` (`15d` retention), `alertmanager` (SMTP), `grafana` | `docker compose --profile monitoring up -d` | +~420 MB target |

> **Important Note on Memory Estimates:** Container `mem_limit` settings in `docker-compose.yml` serve as upper caps and target budgets, **not guarantees**. Actual resident memory usage and startup behavior must be measured directly using `docker stats` on the target host machine.

## 2. Lightweight Tuning Controls
- **PostgreSQL:** `shared_buffers=128MB`, `max_connections=50`.
- **Redis:** `--maxmemory 96mb --maxmemory-policy allkeys-lru`.
- **Celery Worker:** `--concurrency=2` in local development.
- **Keycloak (`oidc` profile):** Disabled by default so local email/password development avoids JVM overhead until running OIDC integration milestones.
