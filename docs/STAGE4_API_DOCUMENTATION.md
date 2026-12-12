# TaskFlow — Stage 4 API Documentation

Base prefix: `/api/v1`

## 1. Workflow Endpoints
| Method | Path | Permission | Description |
|---|---|---|---|
| `GET` | `/organizations/{org_id}/projects/{project_id}/workflows` | `VIEW_PROJECT` | List workflows for project (auto-initializes default if missing) |
| `POST` | `/organizations/{org_id}/projects/{project_id}/workflows` | `MANAGE_WORKFLOWS` | Create workflow with optional custom statuses |
| `GET` | `/organizations/{org_id}/projects/{project_id}/workflows/{workflow_id}` | `VIEW_PROJECT` | Get workflow details, statuses, and transitions |
| `PATCH` | `/organizations/{org_id}/projects/{project_id}/workflows/{workflow_id}` | `MANAGE_WORKFLOWS` | Rename workflow or switch default workflow |
| `POST` | `/organizations/{org_id}/projects/{project_id}/workflows/{workflow_id}/archive` | `MANAGE_WORKFLOWS` | Archive non-default workflow |
| `POST` | `/organizations/{org_id}/projects/{project_id}/workflows/{workflow_id}/statuses` | `MANAGE_WORKFLOWS` | Add workflow status (`TO_DO` / `IN_PROGRESS` / `DONE`) |
| `PATCH` | `/organizations/{org_id}/projects/{project_id}/workflows/{workflow_id}/statuses/{status_id}` | `MANAGE_WORKFLOWS` | Update status name, category, color, position, or `is_initial` |
| `DELETE` | `/organizations/{org_id}/projects/{project_id}/workflows/{workflow_id}/statuses/{status_id}` | `MANAGE_WORKFLOWS` | Delete unused status |
| `POST` | `/organizations/{org_id}/projects/{project_id}/workflows/{workflow_id}/transitions` | `MANAGE_WORKFLOWS` | Create transition rule (`allowed_roles`, `required_fields`, `conditions`) |
| `PATCH` | `/organizations/{org_id}/projects/{project_id}/workflows/{workflow_id}/transitions/{transition_id}` | `MANAGE_WORKFLOWS` | Update transition rule |
| `DELETE` | `/organizations/{org_id}/projects/{project_id}/workflows/{workflow_id}/transitions/{transition_id}` | `MANAGE_WORKFLOWS` | Delete transition rule |
| `GET` | `/organizations/{org_id}/issues/{issue_id}/transitions` | `VIEW_PROJECT` | Evaluate and list available transitions with `allowed` + `reason` |

## 2. Boards, Columns & Drag-and-Drop Endpoints
| Method | Path | Permission | Description |
|---|---|---|---|
| `GET` | `/organizations/{org_id}/projects/{project_id}/boards` | `VIEW_PROJECT` | List accessible project boards (`INTERNAL_ONLY` hidden from Guests) |
| `POST` | `/organizations/{org_id}/projects/{project_id}/boards` | `MANAGE_BOARDS` | Create Kanban or Scrum board |
| `GET` | `/organizations/{org_id}/boards/{board_id}` | `VIEW_PROJECT` + Board ACL | Board metadata and column configuration |
| `PATCH` | `/organizations/{org_id}/boards/{board_id}` | `MANAGE_BOARDS` | Update board settings, workflow, or visibility |
| `POST` | `/organizations/{org_id}/boards/{board_id}/archive` | `MANAGE_BOARDS` | Archive non-default board |
| `POST` | `/organizations/{org_id}/boards/{board_id}/restore` | `MANAGE_BOARDS` | Restore archived board |
| `GET` | `/organizations/{org_id}/boards/{board_id}/view` | `VIEW_PROJECT` + Board ACL | Ordered column issues, active sprint, and soft WIP warnings |
| `POST` | `/organizations/{org_id}/boards/{board_id}/move-issue` | `MOVE_ISSUE` + Board ACL | Validate workflow transition, persist fractional `rank_order`, return soft WIP warnings (`409` on version mismatch) |
| `POST` | `/organizations/{org_id}/boards/{board_id}/backlog/reorder` | `MOVE_ISSUE` + Board ACL | Update issue fractional `rank_order` within backlog or sprint |
| `POST` | `/organizations/{org_id}/boards/{board_id}/columns` | `MANAGE_BOARDS` | Add board column |
| `PATCH` | `/organizations/{org_id}/boards/{board_id}/columns/{column_id}` | `MANAGE_BOARDS` | Rename column, map statuses, or configure soft `wip_limit` |
| `PUT` | `/organizations/{org_id}/boards/{board_id}/columns/reorder` | `MANAGE_BOARDS` | Reorder columns |
| `DELETE` | `/organizations/{org_id}/boards/{board_id}/columns/{column_id}` | `MANAGE_BOARDS` | Remove column (minimum 1 column retained) |
| `GET/POST/DELETE` | `/organizations/{org_id}/boards/{board_id}/members...` | `VIEW_PROJECT` / `MANAGE_BOARDS` | Manage `PRIVATE` board memberships |

## 3. Scrum Backlog & Sprint Lifecycle Endpoints
| Method | Path | Permission | Description |
|---|---|---|---|
| `GET` | `/organizations/{org_id}/boards/{board_id}/backlog` | `VIEW_PROJECT` + Board ACL | Backlog issues, open/active sprints, and completed sprint history |
| `POST` | `/organizations/{org_id}/boards/{board_id}/sprints` | `MANAGE_SPRINTS` | Create planned sprint on Scrum board |
| `POST` | `/organizations/{org_id}/boards/{board_id}/sprints/allocate` | `MANAGE_SPRINTS` | Move issues between backlog (`sprint_id=null`) and sprint |
| `PATCH` | `/organizations/{org_id}/sprints/{sprint_id}` | `MANAGE_SPRINTS` | Update sprint name, goal, and dates |
| `POST` | `/organizations/{org_id}/sprints/{sprint_id}/start` | `MANAGE_SPRINTS` | Transactionally activate sprint (max 1 `ACTIVE` per Scrum board; `409` otherwise) |
| `POST` | `/organizations/{org_id}/sprints/{sprint_id}/complete` | `MANAGE_SPRINTS` | Complete sprint, snapshot outcomes, roll over incomplete issues (`BACKLOG` or `MOVE_TO_SPRINT`) |
| `POST` | `/organizations/{org_id}/sprints/{sprint_id}/cancel` | `MANAGE_SPRINTS` | Cancel sprint and safely return issues to backlog |
| `GET` | `/organizations/{org_id}/sprints/{sprint_id}/statistics` | `VIEW_PROJECT` + Board ACL | Issue count and story-point completion statistics |

## 4. WebSocket Endpoint
- `GET (WS) /api/v1/ws/subscribe?org_id={uuid}&channel={directory|audit|project:<uuid>|board:<uuid>}&token={jwt}`
