# TaskFlow — Infrastructure & Observability Architecture

## 1. Docker Compose Profiles (`core`, `oidc`, `monitoring`)
- **`core` (Default):** `postgres`, `redis`, `minio`, `minio_init`, `backend`, `celery_worker`, `frontend`.
- **`oidc` (Optional Profile):** `keycloak` (for future SSO/OIDC testing and milestone validation).
- **`monitoring` (Optional Profile):** `prometheus`, `alertmanager`, `grafana`, `postgres_exporter`, `redis_exporter`.

## 2. Observability & Alerting Specifications
- **Prometheus Retention:** `15d` (`--storage.tsdb.retention.time=15d`).
- **Privacy & Redaction Rule:** Metrics and structured JSON logs **must never** contain passwords, JWTs, refresh tokens, API keys, user emails/PII, or private issue titles/descriptions/comments. Metrics only emit aggregate labels (`method`, `route_template`, `status_code`, `queue_name`).
- **Alert Destination:** Configurable via `Alertmanager` — **SMTP email** initially, with receiver architecture structured to add Slack and Microsoft Teams webhooks later.

## 3. Initial Alert Rules & Severity Levels (`infra/prometheus/alerts.yml`)
| Alert Name | Condition | Severity | Operational Procedure |
| :--- | :--- | :---: | :--- |
| `TaskFlowBackendDown` | `up{job="taskflow_backend"} == 0` for `1m` | **Critical** | Inspect container logs (`docker logs taskflow_backend`), verify `/health/ready`, restart or roll back instance. |
| `TaskFlowHigh5xxRate` | `5xx` error rate `> 5%` for `5m` | **High** | Correlate `request_id` in JSON logs, inspect DB/Redis readiness, check recent deployment. |
| `TaskFlowHighLatencyP95` | API p95 latency `> 1.0s` for `5m` | **Warning** | Check PostgreSQL slow queries, lock contention, or Celery backlog growth. |
| `TaskFlowPostgresDown` | `pg_up == 0` for `1m` | **Critical** | Verify primary PostgreSQL health/disk; initiate Hot Standby promotion runbook if primary unrecoverable. |
| `TaskFlowRedisDown` | `redis_up == 0` for `1m` | **Critical** | Check Redis memory/AOF; restart Redis (note: active WS & Celery queue recovery). |
| `TaskFlowHighAuthFailures` | Rate of `401`/`403` auth errors spikes `> 30/min` | **Warning** | Inspect audit events for brute-force or misconfigured client; verify rate-limiter health. |
