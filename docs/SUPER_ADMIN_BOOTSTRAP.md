# TaskFlow — Primary Super Admin Bootstrap Guide

## 1. Designated Primary Identity
Configured via environment variable:
```env
TASKFLOW_BOOTSTRAP_SUPERADMIN_EMAIL=abhayjaiswal919@gmail.com
BOOTSTRAP_SUPERADMIN_REQUIRE_VERIFIED_EMAIL=true
```
Implementation module: [bootstrap.py](file:///E:/taskflow/backend/app/modules/auth/bootstrap.py) & [seed.py](file:///E:/taskflow/backend/app/database/seed.py).

## 2. Role Boundaries (Never Conflate)
| Role | Scope | Capabilities |
| :--- | :--- | :--- |
| **Global Super Admin** (`users.is_superadmin = true`) | Platform-wide (non-tenant) | Create/suspend organizations, manage user activation status (`GET /users`, `PATCH /users/{id}/status`), view cross-org directory via `taskflow_superadmin` `SECURITY DEFINER` routines. Does **not** automatically grant internal `ORG_OWNER` or `PROJECT_ADMIN` rights inside tenant data unless explicitly assigned. |
| **Organization Owner** (`ORG_OWNER`) | Single Organization | Full settings, billing/governance, member & role administration, ownership transfer, project creation inside that organization. |
| **Organization Admin** (`ORG_ADMIN`) | Single Organization | Manage members, invitations, teams, and projects inside that organization; cannot remove `ORG_OWNER`. |
| **Project Admin** (`PROJECT_ADMIN`) | Single Project | Manage workflows, boards, sprints, project members, labels, components, custom fields, and project settings for that project. |

## 3. Security Guarantees
1. **No Public Promotion Endpoint:** No HTTP route promotes any user to `is_superadmin = true`.
2. **Public Registration Hardened:** `POST /api/v1/auth/register` always creates `is_superadmin = false`, even if called with `abhayjaiswal919@gmail.com`.
3. **Immutable Profile Email:** `PATCH /api/v1/users/me` (`UpdateProfileRequest` with `extra="forbid"`) rejects `email` and `is_superadmin` fields (`422`). Users cannot hijack the bootstrap email via profile edits.
4. **Verified Email Ownership Gate:** Activating an existing account requires a valid signed `superadmin_email_bootstrap` JWT verification token or explicit trusted administrative CLI attestation (`--verify-existing`), bound strictly to `TASKFLOW_BOOTSTRAP_SUPERADMIN_EMAIL`.
5. **No Default Password:** First-time account creation refuses empty or hardcoded fallback passwords and requires an explicit password of at least 12 characters via environment variable or interactive prompt (`getpass`).
6. **PostgreSQL RLS Preserved:** `taskflow_app` (`NOBYPASSRLS`) and `taskflow_superadmin` role separation remain untouched.

## 4. First-Time Bootstrap & Existing-Account Activation
### Option A — Register via UI/API first, then verify & activate:
1. Register `abhayjaiswal919@gmail.com` normally at `http://localhost:5173/register` using your own strong password.
2. Issue and apply the signed 15-minute verification token from a trusted admin shell:
```powershell
Set-Location E:\taskflow
docker compose exec backend python -m app.modules.auth.bootstrap --issue-token --email abhayjaiswal919@gmail.com
docker compose exec backend python -m app.modules.auth.bootstrap --verification-token "<PASTE_TOKEN>"
```

### Option B — Direct interactive CLI creation (prompts securely for password):
```powershell
Set-Location E:\taskflow
docker compose exec -it backend python -m app.modules.auth.bootstrap --verify-existing --prompt-password
```
