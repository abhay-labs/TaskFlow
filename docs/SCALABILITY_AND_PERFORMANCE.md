# TaskFlow — Scalability and Performance Strategy

Designed to serve **1,000+ registered users** smoothly with headroom for **5,000+ concurrent/active corporate users** via horizontal scaling without rewriting the modular monolith.

## 1. Horizontal Application Scaling
- **Stateless FastAPI Instances:** Zero local in-memory session state; all auth revocations, rate limits, and WebSocket Pub/Sub live in Redis. Scaling from 2 to N instances only adds upstream entries in Nginx.
- **WebSocket Fan-Out:** Redis Pub/Sub decouples mutation origin from connected sockets across `App Instance 1..N`.

## 2. Database & Query Optimization
- **Composite Tenant Indexes:** Leading `organization_id` on every composite index (`(organization_id, project_id, sprint_id, status_id, rank)`).
- **Full-Text Search:** PostgreSQL `GIN` index over `to_tsvector` for instant `Ctrl+K` global search and issue filtering.
- **Connection Pooling:** SQLAlchemy async pool (`pool_size=20, max_overflow=40` per instance) fronted by **PgBouncer** in transaction-pooling mode if instance count grows beyond 4 replicas (using `SET LOCAL` for RLS compatibility).
- **Read-Replica Routing:** Analytical endpoints (`/reports/burndown`, `/velocity`, `/workload`) can route read-only sessions to **PostgreSQL Standby** to keep OLTP board drags sub-50ms.
- **N+1 Prevention:** Mandatory `selectinload` / `joinedload` and batch aggregate queries (`get_subtask_counts`) enforced in repository reviews.

## 3. Caching & Async Offloading
- **Redis Caching:** Cache Keycloak JWKS public keys (TTL 15m), permission scheme lookups (invalidated on admin edit), and heavy report aggregations (short TTL 30–60s).
- **Celery Worker Queues:** Separate queues (`high_priority` for notifications/WebSocket triggers, `default` for automation rules, `bulk` for exports) so heavy jobs never starve real-time notifications.
- **Fractional Indexing (`rank`):** Updating board card order modifies 1 row rather than O(N) rows.
