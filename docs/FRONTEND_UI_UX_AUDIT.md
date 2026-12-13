# TaskFlow — Enterprise Frontend UI/UX Audit & Transformation Plan

**Repository:** `E:\taskflow\frontend`
**Audit Baseline Commit:** `0aad9a8d81cfa71a701a73f11dd7d3722ead702b` (Stage 7 complete)
**Baseline Test Verification:** `9 passed (9)` Vitest suites, `33 passed (33)` tests

---

## 1. Phase 0 — Complete Route & File Inventory

`frontend/src` contains 92 source files across UI primitives, layouts, 11 feature domains, 7 typed API clients, hooks, and 9 Vitest test suites covering 28 routes defined in `src/routes/AppRoutes.tsx`:

| Group | Route Path | Component | Auth / Permission Guard |
| --- | --- | --- | --- |
| Public / Auth | `/login` | `LoginPage` | Public |
| Public / Auth | `/register` | `RegisterPage` | Public |
| Public / Auth | `/forgot-password` | `ForgotPasswordPage` | Public |
| Public / Auth | `/reset-password` | `ResetPasswordPage` | Public |
| Public / Auth | `/invitations/accept` | `AcceptInvitationPage` | Mixed (token preview + register/accept) |
| Public / Diagnostics | `/foundation` | `FoundationStatusPage` | Public (uses `FoundationShell`) |
| Workspace Core | `/` | Role redirect | Authenticated (`GUEST` → `/guest/projects`, others → `/overview`) |
| Workspace Core | `/overview` | `OrganizationOverviewPage` | Authenticated, `disallowGuest` |
| Workspace Core | `/projects` | `ProjectsPage` | Authenticated, `disallowGuest` |
| Workspace Core | `/projects/:projectId` | `ProjectDetailPage` | Authenticated |
| Workspace Core | `/projects/:projectId/issues` | `ProjectIssuesPage` | Authenticated |
| Workspace Core | `/projects/:projectId/issues/:issueId` | `IssueDetailPage` | Authenticated |
| Workspace Core | `/projects/:projectId/boards` | `ProjectBoardsPage` | Authenticated |
| Workspace Core | `/projects/:projectId/boards/:boardId` | `KanbanBoardView` (Scrum/Kanban) | Authenticated |
| Workspace Core | `/projects/:projectId/workflows` | `WorkflowSettingsPage` | Authenticated |
| Workspace Core | `/projects/:projectId/reports` | `ProjectAnalyticsDashboardPage` | Authenticated |
| Workspace Core | `/projects/:projectId/automation` | `AutomationRulesPage` | Authenticated |
| Workspace Core | `/projects/:projectId/settings` | `ProjectSettingsPage` | Authenticated, `disallowGuest` |
| Workspace Core | `/my-issues` | `MyIssuesPage` | Authenticated, `disallowGuest` |
| Guest Portal | `/guest/projects` | `GuestProjectsPage` | Authenticated |
| Notifications | `/notifications` | `NotificationsPage` | Authenticated |
| Notifications | `/settings/notifications` | `NotificationPreferencesPage` | Authenticated |
| Profile | `/profile` | `ProfileSessionsPage` | Authenticated |
| Org / Admin | `/roles` | `RolesPermissionsPage` | `org:manage_roles` |
| Org / Admin | `/teams`, `/teams/:teamId` | `TeamsPage`, `TeamDetailPage` | `org:view_members` |
| Org / Admin | `/members` | `MembersPage` | `org:view_members` |
| Org / Admin | `/invitations` | `InvitationsPage` | `org:invite_members` |
| Org / Admin | `/reports` | `OrgAnalyticsDashboardPage` | `disallowGuest` + `org:view_reports` |
| Org / Admin | `/automation` | `AutomationRulesPage` | `disallowGuest` + `org:manage_automation` |
| Org / Admin | `/settings` | `OrganizationSettingsPage` | `org:manage_settings` |
| Org / Admin | `/audit-logs` | `AuditLogsPage` | `org:view_audit_logs` |
| Super Admin | `/admin/users` | `AdminUsersPage` | `requireSuperAdmin` |

---

## 2. Visual, Structural & UX Gaps Observed

### Baseline Browser Check (`http://localhost:5173`)
Live inspection at `1440×900` and `375×812` on public routes (`/login`, `/register`, `/forgot-password`, `/reset-password`):
- `/login` desktop (`browser_evidence/d018784f-120f-43b1-bc8c-27bbb4afca6c/final_step_2.png`) and mobile (`browser_evidence/9c86841b-27f3-4cee-9b59-c1e496403b5b/final_step_10.png`) render an isolated single centered card on flat `#F8FAFC` background with zero brand storytelling, an outdated `STAGE 1` badge in `TaskFlowLogo.tsx`, `#2563EB` primary instead of TaskFlow's indigo system (`#4F46E5`), and `OIDC-Ready` pill without enterprise split-screen layout.
- `/register`, `/forgot-password`, `/reset-password` share the same minimal bare card pattern.

### Codebase Audit Findings
1. **No Dark Mode Support (`src/index.css`, `tailwind.config.ts`)**
   - `tailwind.config.ts` specifies `darkMode: ["class"]`, yet `src/index.css` defines only `:root` variables and omits `.dark` entirely.
   - Across `frontend/src` (excluding test files), static analysis identified **332 hardcoded light-theme utility matches** (`bg-white`, `bg-slate-*`, `text-slate-*`, `border-slate-*`) spanning 41 files (highest density in `RuleBuilderModal.tsx`: 29, `CommentThreadSection.tsx`: 20, `IssueCreateModal.tsx`: 18, `IssueBadges.tsx`: 18, `AppShell.tsx`: 17, `KanbanBoardView.tsx`: 16, `NotificationBell.tsx`: 16, `IssueDetailPage.tsx`: 14).
2. **Minimal UI Primitive Layer (`src/components/ui/`)**
   - Only 4 primitives exist (`badge.tsx`, `button.tsx`, `card.tsx`, `input.tsx`). Modals (`IssueCreateModal`, `RuleBuilderModal`, `ConfirmDialog`) reimplement fixed overlays without focus trapping, `aria-modal`, Escape handling consistency, or reusable `Dialog` / `Drawer` / `DataTable` / `Tabs` / `Select` / `Toast` / `EmptyState` / `LoadingSkeleton` primitives.
3. **Flat Navigation & Dated Chrome (`AppShell.tsx`)**
   - Desktop-only collapsible sidebar (`w-64` / `w-16`) renders up to 15 flat vertical items without logical grouping (`Workspace`, `Analytics & Automation`, `Organization`, `Platform`), active contextual shortcuts, collapsed tooltips, or a responsive mobile drawer below `lg`.
   - Top bar displays static engineering copy (`TaskFlow Enterprise Workspace | PostgreSQL RLS & RBAC Enforced`), lacking dynamic breadcrumbs, Global Search (`Cmd/Ctrl+K`), Quick Create Issue trigger, Theme toggle (light/dark), Help menu, and User Profile dropdown menu.
   - `TaskFlowLogo.tsx` renders a stale `STAGE 1` pill.
4. **Layout & Hierarchy Inconsistencies Across Feature Modules**
   - `OrganizationOverviewPage`: mostly placeholder welcome/onboarding cards rather than actionable personal workstreams (assigned issues, created issues, project progress cards, recent activity).
   - `IssueDetailPage`: lacks clean sticky metadata sidebar / tabbed Activity + Comments + Attachments separation and clear inline transition pills.
   - `KanbanBoardView` & `ScrumBacklogView`: functional `dnd-kit` drag-and-drop and sprint rollover workflows, but heavy hardcoded `bg-white`/`bg-slate-*` surfaces, inconsistent column headers/WIP indicators, and cramped mobile scrolling.
   - `Reports` & `Automation`: strong backend-connected analytics/AST capabilities, but charts, filter toolbars, rule trees, and execution logs rely on raw `<select>`, inconsistent `bg-white` borders, and lack skeleton/empty polish.

---

## 3. Target Design System Specification

### Color Palette (Semantic CSS Variables)
- **Light (`:root`)**
  - `--background`: `#F8FAFC` (`210 40% 98%`)
  - `--surface` / `--card`: `#FFFFFF` (`0 0% 100%`)
  - `--surface-secondary` / `--muted`: `#F1F5F9` (`210 40% 96%`)
  - `--foreground`: `#0F172A` (`222 47% 11%`)
  - `--muted-foreground`: `#64748B` (`215 16% 47%`)
  - `--border` / `--input`: `#E2E8F0` (`214 32% 91%`)
  - `--primary`: `#4F46E5` (`243 75% 59%`), hover `#4338CA` (`245 58% 51%`), subtle `#EEF2FF`
  - `--navy`: `#253858` (`218 41% 25%`)
  - Semantic status: `--success` (`#16A34A`), `--warning` (`#D97706`), `--destructive` (`#DC2626`), `--info` (`#2563EB`)
- **Dark (`.dark`)** — layered deep slate surfaces (never crude inverted colors)
  - `--background`: `#0B1120` (`222 47% 8%`)
  - `--surface` / `--card`: `#111827` (`222 39% 11%`)
  - `--surface-secondary` / `--muted`: `#1E293B` (`217 33% 17%`)
  - `--foreground`: `#F8FAFC` (`210 40% 98%`)
  - `--muted-foreground`: `#94A3B8` (`215 20% 65%`)
  - `--border` / `--input`: `#1E293B` (`217 33% 17%`) / `#334155`
  - `--primary`: `#6366F1` (`239 84% 67%`), hover `#818CF8`

### Typography, Elevation & Spacing
- Font stack: `'Inter', system-ui, -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif` (monospace `'JetBrains Mono', ui-monospace, SFMono-Regular, monospace` for issue keys, logs, tokens).
- Radii: `6px` inputs/buttons (`rounded-md`), `8px`–`12px` cards/dialogs (`rounded-lg`/`rounded-xl`), full pill for tags/avatars.
- Elevation: subtle `1px solid` hairline borders + micro shadows (`shadow-xs`, `shadow-sm`, `shadow-lg` on modals/popovers).

---

## 4. Phased Implementation Roadmap

1. **Phase 1 — Design System, Theme, AppShell & Reusable Primitives**
   - `ThemeContext` (persisted `taskflow_theme` + `prefers-color-scheme` support), global CSS tokens & custom thin scrollbars, typography in `index.html`.
   - New primitives in `src/components/ui/`: `icon-button`, `select`, `tabs`, `dialog`, `drawer`, `dropdown-menu`, `tooltip`, `avatar`, `table` (`DataTable`), `pagination`, `skeleton`, `empty-state`, `error-state`, `page-header`, `filter-bar`, `stat-card`, `chart-card`, `toast` (`ToastContext`).
   - Updated `AppShell` + `TaskFlowLogo` (remove `STAGE 1`), grouped collapsible sidebar, mobile drawer, dynamic `Breadcrumbs`, `CommandPalette` / Global Search (`Ctrl/Cmd+K`), Quick Create modal/shortcut, Theme toggle, Help popover, User Profile dropdown, enhanced `NotificationBell`.
2. **Phase 2 — Auth, Dashboard, Projects, Issues, Kanban & Scrum**
   - Split-screen enterprise auth pages (`Login`, `Register`, `ForgotPassword`, `ResetPassword`, `AcceptInvitation`) + polished `FoundationStatusPage` + `GuestProjectsPage`.
   - Rich `OrganizationOverviewPage` workspace hub (assigned issues, created issues, project progress grid, notifications/activity stream, status breakdown).
   - Projects List (Grid/Table toggle, filters, pagination), `ProjectDetailPage`, `ProjectSettingsPage`.
   - Issues (`MyIssuesPage`, `ProjectIssuesPage`, `IssueCreateModal`, `IssueDetailPage`, `CommentThreadSection`, `IssueAttachmentsPanel`, `CustomFieldInputs`).
   - Boards & Workflows (`ProjectBoardsPage`, `KanbanBoardView`, `ScrumBacklogView`, `WorkflowSettingsPage`) preserving `dnd-kit` and rollback semantics.
3. **Phase 3 — Analytics, Automation, Notifications & Org/Admin**
   - Reports (`OrgAnalyticsDashboardPage`, `ProjectAnalyticsDashboardPage`, `SprintAnalyticsView`, `components/*`).
   - Automation (`AutomationRulesPage`, `RuleBuilderModal`, `ExecutionHistoryPanel`).
   - Notifications (`NotificationsPage`, `NotificationPreferencesPage`, `notificationMeta.ts`).
   - Admin & Org (`TeamsPage`, `TeamDetailPage`, `MembersPage`, `InvitationsPage`, `RolesPermissionsPage`, `AuditLogsPage`, `AdminUsersPage`, `OrganizationSettingsPage`, `ProfileSessionsPage`).
4. **Phase 4 — Dark Mode, Contrast, Keyboard A11y & Responsive Polish**
   - Eliminate all hardcoded `bg-white`/`bg-slate-*`/`text-slate-*`/`border-slate-*` across non-test code; verify `375px` to `1920px` layouts, keyboard navigation, focus rings, ARIA labels.
5. **Phase 5 — Full Verification & Regression Checks**
   - `npx tsc --noEmit`, complete `npx vitest run`, `npm run build`, and live browser inspection across viewports and routes.
