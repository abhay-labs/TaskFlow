# TaskFlow — API Architecture

- **Protocol & Versioning:** REST/JSON over HTTPS (`/api/v1/*`), OpenAPI 3.1 + Swagger UI (`/docs`), WebSockets (`/api/v1/ws/*`), Prometheus metrics (`/metrics`), Health probes (`/health/live`, `/health/ready`).
- **Standard Error Envelope:** `{"error": {"code": "...", "message": "...", "request_id": "...", "details": ...}}` across domain, validation (`422`), conflict (`409`), auth (`401`/`403`), and rate-limit (`429`) errors.
- **Warning Metadata Contract (ADR-005):** Mutating board endpoints return optional `"warnings": [{"code": "WIP_LIMIT_EXCEEDED", "column_id": "...", "current_count": 5, "wip_limit": 4}]` without blocking transitions.

## Endpoint Groups
1. **Authentication & OIDC (`/api/v1/auth/*`):**
   - `GET /auth/oidc/login` & `GET /auth/oidc/callback` (Keycloak Authorization Code + PKCE, verifies `acr`/`amr` MFA claim when required).
   - `POST /auth/login`, `POST /auth/register` (local/dev mode), `POST /auth/refresh` (rotating HttpOnly cookie), `POST /auth/logout` (JTI blocklist + Keycloak end-session).
   - `POST /auth/forgot-password`, `POST /auth/reset-password`, `GET/DELETE /users/me/sessions`.
2. **Organizations, Teams, Permissions & Audit (`/api/v1/organizations/*`):**
   - `POST /organizations` (Super Admin only), `GET /organizations`, `PATCH /organizations/{org_id}`.
   - `GET/POST/PATCH/DELETE /organizations/{org_id}/members` (supports internal `MEMBER` & external `GUEST`).
   - `GET/POST/DELETE /organizations/{org_id}/invitations`, `POST /invitations/{token}/accept`.
   - `GET/POST/PATCH/DELETE /organizations/{org_id}/teams`.
   - `GET/PUT /organizations/{org_id}/permissions` (extensible permission schemes) & `GET /organizations/{org_id}/audit-logs`.
3. **Projects, Workflows & Boards (`/api/v1/projects/*`, `/boards/*`):**
   - `POST /organizations/{org_id}/projects` (`ORG_ADMIN`/`ORG_OWNER`), `GET/PATCH/DELETE /projects/{project_id}`, `GET/POST/PATCH/DELETE /projects/{project_id}/members`.
   - `GET/POST/PATCH /projects/{project_id}/workflows` (statuses, directional transitions, role rules).
   - `GET/POST/PATCH /projects/{project_id}/boards` (columns, WIP limits, swimlanes, quick filters) & `GET /boards/{board_id}/view`.
4. **Issues, Sprints & Collaboration:**
   - `GET/POST /projects/{project_id}/issues`, `GET/PATCH/DELETE /issues/{issue_id}`, `PATCH /issues/{issue_id}/move` (optimistic `version` + transition validation + soft WIP warning).
   - `GET/POST /boards/{board_id}/sprints`, `POST /sprints/{sprint_id}/{start,complete}` (max 1 active sprint per Scrum board).
   - `GET/POST/PATCH/DELETE /issues/{issue_id}/comments`, `POST/GET/DELETE /issues/{issue_id}/attachments` (streamed via MinIO after authorization).
   - `GET/PATCH/POST /notifications*`, `GET /projects/{project_id}/reports/*`, `GET/POST/PATCH/DELETE /projects/{project_id}/automations*`.
5. **WebSocket Endpoints:**
   - `WSS /api/v1/ws/projects/{project_id}` (JWT + ProjectMember authorization)
   - `WSS /api/v1/ws/notifications` (JWT + user-scoped room)
