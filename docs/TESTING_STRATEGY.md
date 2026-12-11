# TaskFlow — Enterprise Testing Strategy

## 1. Test Pyramid & Tooling
| Layer | Tooling | Scope & Target Coverage |
| :--- | :--- | :--- |
| **Unit Tests** | `pytest` | Security/Argon2/JWT, OIDC token claim parsers, RBAC/Guest policy evaluator, `rank_between`, workflow transition & automation rule evaluators. |
| **Integration Tests** | `pytest` + `httpx` + PostgreSQL + Redis + MinIO | Full API endpoints, Alembic `upgrade`/`downgrade`, `SET LOCAL` RLS tenant isolation, optimistic `409` concurrency, Celery eager/worker task execution, WebSocket room auth & Pub/Sub broadcast. |
| **Security Tests** | `pytest` security suite | Cross-organization IDOR attempts, External `GUEST` privilege escalation & directory-enumeration checks, invalid workflow transition (`422`/`403`), refresh token replay revocation, malicious file upload rejection, rate-limit `429` enforcement. |
| **Frontend UI Tests** | **Vitest + React Testing Library (`jsdom`)** | Auth flows, organization switcher, permission-based sidebar/route guards, team creation, and guest invitation registration & strict portal UI restriction. |
| **End-to-End (E2E)** | **Playwright** | Planned Stage 9 full-browser E2E suite (currently API + Frontend component integration + live smoke tested). |
| **Load & Performance** | **Locust / k6** | Simulate **1,000+ registered users** / 200+ concurrent active board & API users; verify p95 API latency `< 200ms`, zero duplicate `KEY-N` collisions under burst issue creation, and zero connection-pool exhaustion. |

## 2. CI / Phase Exit Gates
- Every phase requires 100% passing unit + integration + security tests for the completed scope, strict TypeScript (`tsc -b`) + Vite build pass, and reproducible Alembic migrations before advancing.
- Production readiness requires full Playwright E2E + Locust load test execution report with zero unresolved Critical/High defects.
