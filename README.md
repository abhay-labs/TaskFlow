# TaskFlow — Enterprise Project & Engineering Management Platform

TaskFlow is an enterprise-grade internal work, Agile, and engineering management platform built with React, TypeScript, Tailwind CSS, Shadcn/UI, FastAPI, SQLAlchemy (Async), PostgreSQL, Redis, Celery, WebSockets, and MinIO.

## Stage 1 Architecture Foundation

### Infrastructure Services (`docker-compose.yml`)
Services are organized into three Docker Compose profiles (`COMPOSE_PROFILES=core` by default for 8 GB RAM laptops):
- **`core` (default):** PostgreSQL 16 (`5432`), Redis 7 (`6379`), MinIO (`9000`/`9001`), FastAPI Backend (`8000`), Celery Worker, React Frontend (`5173`)
- **`oidc` (optional):** Keycloak (`8080`) for future SSO/OIDC testing
- **`monitoring` (optional):** Prometheus (`9090`, 15-day retention), Alertmanager (`9093`, SMTP email), Grafana (`3000`), `postgres_exporter`, `redis_exporter`

### Environment Files
- `.env.development` — Local development configuration (`COMPOSE_PROFILES=core`, `taskflow_app` `NOBYPASSRLS` runtime role vs `taskflow_migrator`)
- `.env.production.example` — Production hardening template (TLS, secure cookies, strict CORS, non-default secrets)

### Local Setup (Docker Compose)
```bash
cp .env.development .env
# Default core stack (~1.9 GB target):
docker compose up -d --build
# Optional profiles:
# docker compose --profile oidc up -d
# docker compose --profile monitoring up -d
docker compose exec backend alembic upgrade head
```

### Local Setup (Manual Backend + Frontend)
```bash
# 1. Backend
cd backend
pip install -r requirements.txt
alembic upgrade head
uvicorn app.main:app --reload --port 8000

# 2. Celery Worker
celery -A app.workers.celery_app worker --loglevel=info

# 3. Frontend
cd frontend
npm install
npm run dev
```

### Health & API Docs
- Swagger UI: `http://localhost:8000/docs`
- Liveness Probe: `GET http://localhost:8000/health/live`
- Readiness Probe (DB + Redis + Storage): `GET http://localhost:8000/health/ready`
- Frontend Status Page: `http://localhost:5173` (verifies live backend & infrastructure connectivity)

### Running Stage 1 Tests
```bash
cd backend
pytest -v
```
