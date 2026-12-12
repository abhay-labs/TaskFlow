# TaskFlow — Invitation Email & SMTP Configuration Guide

## 1. Sender Identity
All TaskFlow organization, team, project, and external guest invitation emails are configured to send as:
- **From Name:** `TaskFlow`
- **From Email:** `abhayjaiswal919@gmail.com`
- **Reply-To:** `abhayjaiswal919@gmail.com`
- **Formatted Header:** `TaskFlow <abhayjaiswal919@gmail.com>`

## 2. Environment Variables (Safe Configuration)
Add the non-secret defaults in [.env.example](file:///E:/taskflow/.env.example) / [.env.development](file:///E:/taskflow/.env.development), and put the real Gmail App Password **only** inside untracked `.env` (or your production secret manager):

```env
APP_BASE_URL=http://localhost:5173
EMAIL_BACKEND=smtp
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=abhayjaiswal919@gmail.com
SMTP_PASSWORD=<YOUR_16_CHAR_GMAIL_APP_PASSWORD>
SMTP_FROM_EMAIL=abhayjaiswal919@gmail.com
SMTP_FROM_NAME=TaskFlow
SMTP_REPLY_TO=abhayjaiswal919@gmail.com
SMTP_USE_TLS=true
SMTP_USE_SSL=false
```

Never commit `SMTP_PASSWORD` to GitHub.

## 3. Creating & Rotating a Gmail App Password
1. Sign in to the Google Account `abhayjaiswal919@gmail.com` and enable **2-Step Verification** under Security settings.
2. Open **Google Account -> Security -> App passwords** (requires 2SV enabled).
3. Create an App Password labeled `TaskFlow SMTP` and copy the 16-character password.
4. Set `SMTP_PASSWORD=` in your untracked local `E:\taskflow\.env` (or production secrets vault) and restart `backend` and `celery_worker`:
   ```powershell
   docker compose up -d --force-recreate backend celery_worker
   ```
5. **Credential Rotation:** Generate a new Gmail App Password, update `.env` / secrets vault, restart `backend` and `celery_worker`, then revoke the old App Password inside Google Account Security.

## 4. Architecture & Security Controls
- **Provider Abstraction:** [email.py](file:///E:/taskflow/backend/app/integrations/email.py) defines `EmailBackend` (`SMTPEmailBackend`, `InMemoryEmailBackend`) so Gmail/SES/Postmark can swap cleanly via config.
- **Templates:** [email_templates.py](file:///E:/taskflow/backend/app/integrations/email_templates.py) renders HTML-escaped (`html.escape`) responsive HTML + plain-text fallback templates for organization, team (`team_id`), project, and external guest invitations linking to `{APP_BASE_URL}/invitations/accept?type=...&token=...`.
- **No Fake Delivery:** When `SMTP_PASSWORD` is empty on a remote SMTP relay such as `smtp.gmail.com`, `SMTPEmailBackend` returns `SKIPPED_UNCONFIGURED` rather than claiming delivery succeeded. When the server rejects credentials or recipients, the exception propagates cleanly.
- **Async Celery Delivery & Idempotency:** Invitation creation (`organizations/service.py`, `projects/service.py`) commits PostgreSQL state first, then dispatches `taskflow.email.send_invitation` on Celery queue `email` ([tasks.py](file:///E:/taskflow/backend/app/workers/tasks.py)) with exponential retry backoff (`max_retries=4`) and Redis idempotency (`taskflow:email_sent:invite:<kind>:<id>`).
- **Log Redaction:** [logging.py](file:///E:/taskflow/backend/app/core/logging.py) redacts `smtp_password`, `smtp_username`, `invitation_token`, `bootstrap_token`, and emails from structured logs.

## 5. Testing Invitation Delivery Safely
- **Automated Local SMTP + Mock Suite:** `pytest tests/integration/test_superadmin_and_invitations_email.py` exercises `InMemoryEmailBackend`, idempotency dedupe, log-token redaction, and real TCP MIME transmission against an ephemeral local SMTP test sink.
- **Verifying Live Gmail Delivery (Manual Check Once App Password Is Set):**
  1. Populate `SMTP_PASSWORD` in untracked `E:\taskflow\.env` and restart containers (`docker compose up -d`).
  2. Invite a test email via `POST /api/v1/organizations/{org_id}/invitations` and inspect `docker compose logs celery_worker` for `status=SENT` and confirm receipt in the target inbox showing `TaskFlow <abhayjaiswal919@gmail.com>`.
