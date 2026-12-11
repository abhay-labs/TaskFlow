# TaskFlow — Architecture Decision Records (ADRs)

## Confirmed Business & Architectural Decisions
1. **ADR-001 (Repository):** Clean codebase inside `E:\taskflow\`; `E:\stratum\` remains completely untouched.
2. **ADR-002 (Authentication):** Initial release uses local email/password auth (employees + external guests) with an OIDC-ready `IdentityProvider` abstraction. Keycloak OIDC + MFA runs as an optional `oidc` profile and a separate tested milestone.
3. **ADR-003 (Organization Creation):** Restricted strictly to Super Admins (`is_superadmin = true`).
4. **ADR-004 (Parallel Sprints):** Maximum one `ACTIVE` sprint per Scrum board; independent boards may run separate active sprints.
5. **ADR-005 (WIP Limits):** Soft enforcement returning structured warning metadata (`WIP_LIMIT_EXCEEDED`) without blocking issue movement.
6. **ADR-006 (Attachment Storage):** MinIO integrated via Docker Compose behind an S3-compatible `ObjectStorageBackend` (`boto3`) abstraction.
7. **ADR-007 (Automation Guardrails):** `max_depth = 3`, idempotency keys, loop detection, execution limits, and persistent execution history.
8. **ADR-008 (Project Creation):** Initially `ORG_ADMIN` and `ORG_OWNER`, backed by an extensible permission policy registry.
9. **ADR-009 (External Guests):** `GUEST` role restricted strictly to explicitly invited projects; blocked from internal-only comments, org directories, audit logs, internal settings, unrelated projects, and admin APIs/WebSockets.
10. **ADR-010 (PostgreSQL RLS):** Defense-in-depth alongside app filters using `SET LOCAL app.current_org_id`, dedicated `NOBYPASSRLS` runtime role (`taskflow_app`), `FORCE ROW LEVEL SECURITY`, fail-closed missing-context behavior, and explicit exemptions documented in `MULTI_TENANT_DATA_ISOLATION.md`.
11. **ADR-011 (Docker Profiles):** `core` (default), `oidc` (Keycloak optional), `monitoring` (Prometheus 15d + Alertmanager SMTP + Grafana optional). Memory estimates are target budgets until measured via `docker stats`.
12. **ADR-012 (Observability & Recovery):** Prometheus 15-day retention + configurable SMTP alerts (Slack/Teams extensible), zero PII/secrets in logs/metrics, and 15m RPO / <30m RTO treated as target objectives pending drill proof.
