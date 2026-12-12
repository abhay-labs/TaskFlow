# TaskFlow — Stage 3 Project Permission Matrix (`app/core/permissions.py`)

| Operation | Permission Key | `PROJECT_ADMIN` | `PROJECT_LEAD` | `DEVELOPER` | `VIEWER` | `GUEST` |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| View project & issues | `project:view` | Yes | Yes | Yes | Yes | Assigned project only |
| View internal comments & directory members | `project:view_internal_comments` | Yes | Yes | Yes | Yes | **No** (`403`) |
| Access private attachments | `project:access_private_attachments` | Yes | Yes | Yes | Yes | Assigned project |
| Create issues | `project:create_issue` | Yes | Yes | Yes | **No** | Non-EPIC only (`STORY`/`TASK`/`BUG`/`SUBTASK`) |
| Edit issue details & links | `project:edit_issue` | Yes | Yes | Yes | **No** | **No** |
| Move / transition basic status | `project:move_issue` | Yes | Yes | Yes | **No** | **No** |
| Assign issues | `project:assign_issue` | Yes | Yes | Yes | **No** | **No** |
| Archive / restore issues | `project:archive_issue` | Yes | **Limited** (Cannot archive `EPIC` with active children) | **No** | **No** | **No** |
| Add comments & replies | `project:add_comment` | Yes (`INTERNAL`/`EXTERNAL`) | Yes (`INTERNAL`/`EXTERNAL`) | Yes (`INTERNAL`/`EXTERNAL`) | **No** (`403`) | **`EXTERNAL` only** (`403` on `INTERNAL` roots/replies) |
| Query `@mention` autocomplete | `project:add_comment` | Yes (email visible) | Yes (email visible) | Yes (email visible) | **No** (`403`) | **`EXTERNAL` scope only** (emails redacted; no `INTERNAL` queries) |
| Moderate comments | `project:moderate_comments` | Yes | Yes | Own comments only | **No** | Own external comments only |
| Upload attachments | `project:upload_attachment` | Yes | Yes | Yes | **No** (`403`) | Assigned active project only |
| Delete attachments | `project:delete_attachment` | Yes | Yes | Own uploads only | **No** (`403`) | **No** (`403`) |
| Receive & manage own notifications | Org + project access | Yes (all visible events) | Yes (all visible events) | Yes (all visible events) | Yes (all visible events) | **`EXTERNAL` visible events only** (own notifications only; `INTERNAL` suppressed) |
| Manage labels | `project:manage_labels` | Yes | Yes | **No** | **No** | **No** |
| Manage components | `project:manage_components` | Yes | Yes | **No** | **No** | **No** |
| Manage custom fields | `project:manage_custom_fields` | Yes | Yes | **No** | **No** | **No** |
| Edit project settings | `project:edit_settings` | Yes (inc. key before issues) | **Limited** (Cannot alter project key) | **No** | **No** | **No** |
| Manage project members | `project:manage_members` | Yes | **Limited** (Cannot grant/modify/remove `PROJECT_ADMIN`) | **No** | **No** | **No** |
| Archive / restore / administer project | `project:archive` / `project:administer` | Yes | **No** | **No** | **No** | **No** |

- **Organization Overrides:** `ORG_OWNER` and `ORG_ADMIN` hold `PROJECT_ADMIN` privileges on active projects within their organization. External `GUEST` organization members are always capped at `GUEST` effective project role regardless of row overrides. `PROJECT.visibility = 'ORGANIZATION'` grants read-only `VIEWER` access only to internal `MEMBER` users (never to `GUEST`).
