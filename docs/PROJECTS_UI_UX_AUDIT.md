# TaskFlow — Jira-Inspired Enterprise Projects UI/UX Audit & Implementation Plan

**Audit Date:** 2026-12-14
**Repository:** `E:\taskflow\` (`main`)
**Scope:** Frontend UI/UX transformation of the Projects module (`E:\taskflow\frontend\`), preserving all existing backend APIs, database schemas, authentication, RLS, and RBAC.

---

## 1. Phase 0 — Read-Only Audit of Existing Implementation

### 1.1 Existing Frontend Baseline
- **Routing (`frontend/src/routes/AppRoutes.tsx`):**
  - Projects routes (`/projects`, `/projects/:projectId`, `/projects/:projectId/boards`, `/projects/:projectId/issues`, `/projects/:projectId/issues/:issueId`, `/projects/:projectId/workflows`, `/projects/:projectId/reports`, `/projects/:projectId/automation`, `/projects/:projectId/settings`) currently render inside `AppShell` without a dedicated project-scoped sidebar workspace.
- **Projects Directory (`frontend/src/features/projects/ProjectsPage.tsx`):**
  - Supports `split` (project list + inline preview panel) and basic `table` views, `ACTIVE`/`ARCHIVED`/`ALL` status dropdown, search text input, and inline `Create Project` card.
  - Gaps: No project filter pills (`My Projects`, `Recently Viewed`, `Scrum`/`Kanban`/`General`, Category filter), no structured 4-step Creation Wizard, no Grid of uniform enterprise project cards with context actions, and inline guest invitation panel clutters the directory.
- **Project Overview (`frontend/src/features/projects/ProjectDetailPage.tsx`):**
  - Renders `StatCard` counters from `getProjectStatistics`, `Recent Issues` list, and `Members & Breakdown` card.
  - Gaps: Lacks dedicated Project Workspace sidebar navigation, completion percentage visualization, sprint summary panel, priority/type breakdown progress bars, and structured Project Information card (start/target dates, created date, visibility).
- **Issues Navigator (`frontend/src/features/issues/ProjectIssuesPage.tsx`):**
  - Supports backend search, filters (`issue_type`, `status`, `priority`, `label_id`, `component_id`, `include_archived`), sorting, pagination, inline quick status/assignee, and `IssueCreateModal`.
  - Gaps: Lacks quick filter presets, table vs split-detail inspector view, bulk selection + batch updates, reporter/updated columns, and keyboard navigation shortcuts.
- **Boards, Backlog & Reports (`ProjectBoardsPage.tsx`, `KanbanBoardView.tsx`, `ScrumBacklogView.tsx`, `ProjectAnalyticsDashboardPage.tsx`):**
  - Solid core `@dnd-kit` Kanban, Scrum backlog/sprints, WebSocket sync, and Stage 7 charts, but currently feel like disconnected standalone pages rather than tabs/views of a unified Project Workspace.
- **People & Settings (`ProjectSettingsPage.tsx`):**
  - Uses top horizontal tabs (`General`, `Members`, `Labels`, `Components`, `Custom Fields`) rather than a Jira-style left-side settings navigation; lacks dedicated `Project People` page, `Permissions` reference matrix, `Issue Types` overview, and `Notifications` governance note.

### 1.2 Verified Backend API Capabilities vs Gaps (Strictly Read-Only Audit)

| Module / Capability | Backend Support Status | Verified Endpoints / Fields | Planned UI Handling |
|---|---|---|---|
| **Projects Directory & Lifecycle** | Supported | `GET/POST /organizations/{org_id}/projects`, `GET/PATCH .../projects/{project_id}`, `POST .../archive`, `POST .../restore` (`key`, `name`, `description`, `lead_id`, `category`, `visibility`, `start_date`, `target_date`) | Full Directory + 4-Step Wizard + Settings |
| **Project Statistics & Summary** | Supported | `GET .../projects/{project_id}/statistics` (`total_issues`, `open_issues`, `in_progress_issues`, `resolved_issues`, `closed_issues`, `archived_issues`, `overdue_issues`, `member_count`, `by_type`, `by_priority`) + Reports APIs | Overview & Summary dashboards with real calculations |
| **Methodology (`Scrum` / `Kanban` / `General`)** | Board-backed | No `methodology` column on `projects`, but `POST .../boards` creates `SCRUM` or `KANBAN` boards | Wizard Step 2 selects Scrum/Kanban (auto-creates default board) or General; Directory inspects accessible boards honestly |
| **Project Issues Navigator** | Supported | `GET .../projects/{project_id}/search` (filters, sort, pagination), `PATCH .../issues/{id}/status`, `PATCH .../issues/{id}/assignee`, `GET .../issues/{id}/history` | Table + Split Detail View, Quick Filters, Bulk Actions (sequential existing PATCH calls) |
| **Saved Issue Filters** | **Not Supported** | No saved-filter backend endpoints | Omit fake server-saved filters; provide client quick-filter presets |
| **Boards & Sprints** | Supported | Workflows, Columns, WIP soft warnings, Fractional Rank, Backlog, Sprints (`PLANNED`, `ACTIVE`, `COMPLETED`) | Polished Kanban, Backlog, Active Sprints inside Workspace |
| **Components** | Supported | `GET/POST/PATCH/DELETE .../projects/{project_id}/components` (`name`, `description`, `lead_id`, `is_archived`) | Dedicated Components page + Settings management |
| **Releases / Versions** | **Not Supported** | Zero Release / FixVersion models or endpoints in backend | **Honest omission**: Do not build fake Releases UI; document capability gap clearly |
| **People & Project Permissions** | Supported | `GET/POST/PATCH/DELETE .../projects/{project_id}/members`, project invitations | Dedicated People page + Permissions matrix reference |
| **Project Notifications** | Organization/User-scoped only | `/organizations/{org_id}/notification-preferences` (no per-project scheme API) | Link honestly to personal/org notification settings in Project Settings |

### 1.3 Baseline Verification (Before Changes)
- `npx tsc --noEmit`: Passed (`0` errors)
- `npx vitest run`: Passed (`10` test files, `36` tests)
- Visual design system tokens in `frontend/src/index.css` already align with `#4F46E5` primary (`--primary: 243 75% 59%`), `#F8FAFC` background, `#FFFFFF` card surface, `#0F172A` main text, `#64748B` secondary text, `#E2E8F0` borders, plus semantic dark mode tokens.

---

## 2. Target Architecture & Implementation Phases
1. **Phase 1:** Design system helpers (`projectMeta.ts`, `ProjectIconBadge`) + Jira-inspired Projects Directory (`ProjectsPage.tsx`).
2. **Phase 2:** 4-Step Create Project Wizard (`CreateProjectWizardModal.tsx`) + Dedicated Project Workspace Shell (`ProjectWorkspaceLayout.tsx`) & nested routes.
3. **Phase 3:** Upgraded Project Overview (`ProjectDetailPage.tsx`), Project Summary (`ProjectSummaryPage.tsx`), and Jira-style Issues Navigator (`ProjectIssuesPage.tsx`).
4. **Phase 4:** Unified Board / Backlog / Active Sprints (`ProjectBoardsPage.tsx`, `KanbanBoardView.tsx`, `ScrumBacklogView.tsx`) & Reports integration.
5. **Phase 5:** Dedicated Project People (`ProjectPeoplePage.tsx`) & left-nav Project Settings (`ProjectSettingsPage.tsx`).
6. **Phase 6:** Dedicated Components page (`ProjectComponentsPage.tsx`) + `updateComponent` API wiring (and honest reporting of Releases backend gap).
7. **Phase 7–8:** Responsive verification (1920px to 375px), accessibility polish, Vitest + TypeScript + Production build, and live Playwright screenshots.

---

## 3. Completed Implementation & Verification Summary

### 3.1 Implemented Frontend Files (`E:\taskflow\frontend\`)
- **Created Utilities & Shared UI:**
  - `src/utils/projectMeta.ts`: Icon presets (`PROJECT_ICON_OPTIONS`), local icon-key persistence (`getProjectIconKey`/`setProjectIconKey`), recent project history (`recordRecentProject`/`getRecentProjectIds`), role/category formatters, and relative timestamp helper (`formatRelativeTime`).
  - `src/components/common/ProjectIconBadge.tsx`: Consistent project emblem badge (`sm`/`md`/`lg`).
- **Created Project Workspace Pages & Modals:**
  - `src/features/projects/CreateProjectWizardModal.tsx`: 4-step Project Creation Wizard (`Details` -> `Methodology` -> `Access` -> `Review`) supporting duplicate-key validation, `SCRUM`/`KANBAN`/`GENERAL` selection with automatic default board creation (`stage4Api.createBoard`), explicit org-member pre-assignment, and `"Quick Create Project"` shortcut preserving Stage 3 test compatibility.
  - `src/features/projects/ProjectWorkspaceLayout.tsx`: Persistent desktop project sidebar (`Planning`, `Tracking`, `Project Admin`) + mobile drawer + workspace header + contextual `Quick Issue` shortcut + `min-w-0` responsive outlet container.
  - `src/features/projects/ProjectSummaryPage.tsx`: Project Summary dashboard (`Completed`, `In Progress`, `Open Backlog`, `Overdue`, `Status Overview` stacked breakdown, `Priority Breakdown`, `Types of Work`, and `Recent Issue Updates`).
  - `src/features/projects/ProjectPeoplePage.tsx`: Dedicated Project People directory with search/role filters, inline role updates respecting `PROJECT_ADMIN` RBAC boundaries, Add People & Invite Collaborator modals, RBAC isolation banner, and `ConfirmDialog` removal confirmation.
  - `src/features/projects/ProjectComponentsPage.tsx`: Full CRUD Components page wired to `listComponents`, `createComponent`, `updateComponent`, and `deleteComponent`, cross-linked to `/projects/:projectId/issues?component_id=...`, with explicit notice explaining that **Releases / Versions** are omitted because no backend release APIs exist.
- **Upgraded Existing Pages & Routing:**
  - `src/routes/AppRoutes.tsx`: Nested `/projects/:projectId/*` routes inside `ProjectWorkspaceLayout` and added `summary`, `backlog`, `sprints`, `components`, and `people`.
  - `src/components/layout/AppShell.tsx`: Updated `buildBreadcrumbs` for new project workspace subroutes and adjusted main container padding for flush workspace sidebar rendering.
  - `src/features/projects/ProjectsPage.tsx`: Jira-inspired Projects Directory with scope tabs (`All Projects`, `My Projects`, `Recently Viewed`, `Active`, `Archived`), category/methodology/sort filters, Grid Cards & List Table views, authorized `...` Context Menu actions, and `ConfirmDialog` archival/restoration.
  - `src/features/projects/ProjectDetailPage.tsx`: Upgraded Overview with progress KPIs, delivery progress bar, Project Info grid (Lead, Type & Methodology, Visibility, Dates), Sprint Summary (`backlogOverview?.sprints.find((s) => s.status === "ACTIVE")`), Recent Issues, Recent Activity (`listHistory`), and Team overview.
  - `src/features/issues/ProjectIssuesPage.tsx`: Issues Navigator with Quick Filter presets (`All Issues`, `Assigned to Me`, `Open`, `In Progress`, `Highest Priority`), flex-wrapped filter bar with readable select controls, `List` vs `Detail View` split inspector, bulk checkboxes + sequential status/assignee updates, `Reporter`/`Updated` columns, `?component_id=` query sync, and `c` keyboard create shortcut.
  - `src/features/boards/ProjectBoardsPage.tsx` & `src/features/boards/KanbanBoardView.tsx`: Unified `initialMode` (`board` / `backlog` / `sprints`) route support, high-density Kanban cards (`Avatar`, issue type, story points, priority, labels), clickable member avatar quick-filters, and preserved `@dnd-kit` drag-and-drop & WIP warning behaviors.
  - `src/features/projects/ProjectSettingsPage.tsx`: Left-side Jira-style Settings navigation (`General & Details`, `People`, `Permissions`, `Issue Types`, `Labels`, `Components`, `Custom Fields`, `Workflows`, `Notifications`, `Archive Project`), start/target date & icon controls, Permissions reference matrix, Issue Types reference, honest Notifications governance link, and Archive `ConfirmDialog`.
- **Tests Added:**
  - `src/tests/projects_jira_ux.test.tsx`: 4 end-to-end UI tests covering Projects Directory & 4-step Wizard, Project Workspace & Summary charts, Issues Split View & Bulk updates, and People / Left-Nav Settings / Components CRUD.

### 3.2 Honest Capability & Boundary Compliance
- **Zero Backend / Schema / RBAC / Auth Edits:** Verified via `git status --short` that only `frontend/` and `docs/` files were modified or added.
- **No Unbacked Fake Modules:** **Releases / Fix Versions** and **Server-Saved Filters** are intentionally omitted and transparently noted in UI & documentation because no supporting backend APIs exist.
- **Permission Boundaries Respected:** Organization vs. Project roles (`ORG_OWNER`/`ORG_ADMIN`/`ORG_MEMBER` vs `PROJECT_ADMIN`/`MAINTAINER`/`DEVELOPER`/`VIEWER`/`GUEST`) remain strictly isolated; unauthorized actions remain hidden or read-only.

### 3.3 Final Verification Results (Post-Final Code Edit)
- **TypeScript (`npx tsc --noEmit`):** Exit code `0` (`0` errors).
- **Vitest (`npx vitest run --maxWorkers=2`):** Exit code `0` — **11 test files passed, 40 tests passed** (`stage2`, `stage3`, `stage4`, `stage5a`, `stage5b`, `stage5d`, `stage5d_auth_logout`, `stage7c_reports`, `stage7e_automation`, `ui_design_system`, `projects_jira_ux`).
- **Production Build (`npm run build` / `tsc -b && vite build`):** Exit code `0` — built `1732` modules cleanly in `12.08s`.
- **Docker Production Nginx Build (`docker compose --profile core up -d --build --wait frontend`):** Healthy on `http://localhost:5173`.
- **Playwright Live Multi-Viewport & Screenshot Audit (`verify_projects_ui.mjs` against `http://localhost:5173`):** Exit code `0`, `runtimeErrors: []`, zero horizontal overflow (`scrollWidth === innerWidth`) across all 16 checks (`1920x1080`, `1440x900`, `1366x768`, `768x1024`, `430x932`, and `375x812`).
- **Git Discipline:** Uncommitted and unpushed as instructed.
