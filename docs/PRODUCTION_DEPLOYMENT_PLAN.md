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
   - Run backward-compatible Alembic migrations (`alembic upgrade head`).
   - Rolling-restart `app-1`, verify `/health/ready`, then rolling-restart `app-2` and `celery_worker`.
5. **Rollback Procedure:** Drain traffic from new app containers, revert to previous immutable image tag, and execute `alembic downgrade -1` (or restore pre-deploy snapshot if schema change was destructive).
