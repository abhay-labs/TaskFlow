# TaskFlow — UI & UX Guidelines

## 1. Design Direction & Visual System
- **Palette:** Clean neutral slate surfaces (`#F8FAFC` light / `#090D16` dark) with crisp high-contrast indigo/blue primary actions (`#2563EB`) and semantic status tokens (`TODO`: slate, `IN_PROGRESS`: blue, `DONE`: emerald, `URGENT`: rose).
- **Typography & Spacing:** Consistent typographic scale (`Inter` / system sans + `JetBrains Mono` / monospace for issue keys `CORE-101`), 4px spacing grid, subtle 1px borders over heavy drop shadows.

## 2. Core Layout & Navigation
- **Collapsible Left Sidebar:** Brand header, Organization Switcher, primary navigation (`Dashboard`, `Projects`, `Saved Filters`, `Administration`, `Settings`), and user profile/session menu; collapses cleanly to icon rail (`64px`).
- **Top Header Bar:** Global Search trigger (`Ctrl+K`), Notifications bell with unread badge & popover, Keyboard Shortcuts help (`?`), and Light/Dark theme toggle.
- **Project Workspace Header:** Project Key badge, Methodology badge, Archive status, and contextual tabs (`Board`, `Backlog`, `Issues`, `Sprints`, `Reports`, `Activity`, `Settings`).

## 3. Interaction Patterns
- **Board Drag-and-Drop (`dnd-kit`):** Activation distance constraint (`6px`) so clicks open the Issue Detail Modal cleanly while drags show smooth card elevation, drop-column highlighting, and WIP limit warnings.
- **Issue Detail Modal:** Two-column responsive layout — left pane for editable title, description, subtasks, threaded comments (`@mention` autocomplete), attachments, and activity; right pane for status, priority, assignee, story points, due date, components, labels, and custom fields.
- **Keyboard Shortcuts:** `Ctrl+K` (Global Search), `C` (Create Issue), `?` (Shortcuts Help), `Esc` (Close Modal).
- **Empty, Loading & Error States:** Skeleton/spinner loaders during fetches, informative empty states with direct CTA buttons, and dismissible inline error banners with retry/rollback messages (including `409 Conflict` concurrent-edit alerts).
- **Accessibility:** Semantic headings, ARIA labels on icon buttons/selects, keyboard focus rings, and sufficient color contrast across both light and dark modes.
