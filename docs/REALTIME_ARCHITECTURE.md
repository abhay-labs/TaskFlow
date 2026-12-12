# TaskFlow — Real-Time WebSocket & Redis Pub/Sub Architecture (Stage 4)

## Overview
Live board, workflow, sprint, issue, and comment updates flow through authenticated WebSocket subscriptions (`WSS /api/v1/ws/subscribe`) backed by Redis Pub/Sub (`taskflow:ws:events`).

## Authentication & Channel Authorization
- Endpoint: `GET /api/v1/ws/subscribe?org_id=<uuid>&channel=<channel>&token=<jwt>`
- Supported channels:
  - `user:me`: private authenticated inbox stream bound strictly to verified JWT `user.id` (room `org:{org_id}:user:{user_id}`); rejects spoofed `user:<uuid>` channels (`4400`) and non-members (`4403`).
  - `directory`: requires `OrgPermission.VIEW_DIRECTORY` (Guests rejected with `4403`).
  - `audit`: requires `OrgPermission.VIEW_AUDIT_LOGS` (Guests rejected with `4403`).
  - `project:<project_id>`: verifies active organization membership, project existence in `org_id`, and `ProjectMembership` (or `ORG_OWNER`/`ORG_ADMIN`).
  - `board:<board_id>`: verifies project membership AND board visibility (`INTERNAL_ONLY` closes Guests with `4403`; `PRIVATE` requires `BoardMembership` or `PROJECT_ADMIN`/`PROJECT_LEAD`).
- Every HTTP/WS handshake checks Redis token/session revocation keys (`taskflow:revoked_jti:*`, `taskflow:revoked_sid:*`) and DB `UserSession.revoked_at`, sets `SET LOCAL app.current_org_id` for lookup, and clears tenant context immediately before entering the message loop.

## Cross-Process Redis Fan-Out & Guest Event Filtering
- Services invoke `publish_realtime_event(...)` **only after** PostgreSQL transaction commit.
- Minimal event envelopes (`event_id`, `event_type`, `organization_id`, `project_id`, `board_id`, `visibility`, `occurred_at`, `payload`) are published to Redis channel `taskflow:ws:events`.
- Stage 5B comment lifecycle event types published on `project:<project_id>`: `COMMENT_CREATED`, `COMMENT_REPLIED`, `COMMENT_UPDATED`, `COMMENT_DELETED`, and `COMMENT_MENTIONED` (payloads carry UUIDs and author display names only; zero user email addresses and zero deleted text).
- Stage 5C private user notification event published solely to `org:{org_id}:user:{recipient_user_id}` (`user:me`): `NOTIFICATION_CREATED` (carries safe summary copy, resource UUIDs, and `visibility`; excludes emails and raw `INTERNAL` comment bodies).
- Each FastAPI worker runs `ws_manager.ensure_pubsub_listener()` in its lifespan and broadcasts matching room messages to `org:{org_id}:project:{project_id}` and `org:{org_id}:board:{board_id}`.
- Before writing any WebSocket frame, `ConnectionManager.broadcast_room` checks subscriber role: events with `visibility == "INTERNAL"` (including internal comments and internal-only/private board events) are **dropped server-side for all `GUEST` connections**.

## Frontend Reconnect & Deduplication
`useProjectWebSocket` tracks seen `event_id` values (ring set), performs exponential backoff reconnect (skipping retry on terminal `4401`/`4403`/`4404` close codes), and sends `"ping"` keepalives every 25s.
