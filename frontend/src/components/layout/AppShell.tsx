import { useEffect, useMemo, useState } from "react";
import {
  Activity,
  BarChart3,
  Bell,
  Building2,
  CheckSquare,
  ChevronLeft,
  ChevronRight,
  FolderKanban,
  HelpCircle,
  KeyRound,
  Keyboard,
  LogOut,
  MailPlus,
  Menu,
  Moon,
  Plus,
  ScrollText,
  Search,
  Settings,
  ShieldCheck,
  SlidersHorizontal,
  Sun,
  UserCheck,
  Users,
  UsersRound,
  Zap,
} from "lucide-react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { TaskFlowLogo } from "@/components/common/TaskFlowLogo";
import { CommandPalette } from "@/components/layout/CommandPalette";
import { NotificationBell } from "@/components/layout/NotificationBell";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Drawer } from "@/components/ui/drawer";
import { Dropdown, DropdownItem } from "@/components/ui/dropdown-menu";
import { Breadcrumbs, type BreadcrumbItem } from "@/components/ui/feedback";
import { IconButton } from "@/components/ui/icon-button";
import { Select } from "@/components/ui/select";
import { Tooltip } from "@/components/ui/tooltip";
import { useTheme } from "@/contexts/ThemeContext";
import { useAuth } from "@/features/auth/AuthContext";
import { NotificationCenterProvider } from "@/features/notifications/NotificationCenterContext";

interface NavItem {
  to: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  visible: boolean;
}

interface NavGroup {
  title: string;
  items: NavItem[];
}

function buildBreadcrumbs(pathname: string, isGuest: boolean): BreadcrumbItem[] {
  const root: BreadcrumbItem = isGuest
    ? { label: "Guest Portal", to: "/guest/projects" }
    : { label: "Workspace", to: "/overview" };

  if (pathname === "/overview" || pathname === "/guest/projects") {
    return [root, { label: isGuest ? "Shared Projects" : "Overview" }];
  }
  if (pathname === "/projects") return [root, { label: "Projects" }];
  if (pathname === "/my-issues") return [root, { label: "My Issues" }];
  if (pathname === "/notifications") return [root, { label: "Notifications" }];
  if (pathname === "/settings/notifications")
    return [root, { label: "Notifications", to: "/notifications" }, { label: "Preferences" }];
  if (pathname === "/profile") return [root, { label: "Profile & Sessions" }];
  if (pathname === "/reports") return [root, { label: "Reports & Analytics" }];
  if (pathname === "/automation") return [root, { label: "Automation" }];
  if (pathname === "/teams") return [root, { label: "Teams" }];
  if (pathname.startsWith("/teams/"))
    return [root, { label: "Teams", to: "/teams" }, { label: "Team Details" }];
  if (pathname === "/members") return [root, { label: "Members" }];
  if (pathname === "/invitations") return [root, { label: "Invitations" }];
  if (pathname === "/roles") return [root, { label: "Roles & Permissions" }];
  if (pathname === "/audit-logs") return [root, { label: "Audit Logs" }];
  if (pathname === "/settings") return [root, { label: "Organization Settings" }];
  if (pathname === "/admin/users") return [root, { label: "Global Admin" }];

  const projMatch = pathname.match(/^\/projects\/([^/]+)(?:\/(.*))?$/);
  if (projMatch) {
    const projectId = projMatch[1];
    const sub = projMatch[2] ?? "";
    const crumbs: BreadcrumbItem[] = [
      root,
      { label: isGuest ? "Shared Projects" : "Projects", to: isGuest ? "/guest/projects" : "/projects" },
      { label: "Project", to: `/projects/${projectId}` },
    ];
    if (sub === "summary") crumbs.push({ label: "Summary" });
    else if (sub.startsWith("boards")) crumbs.push({ label: "Board" });
    else if (sub === "backlog") crumbs.push({ label: "Backlog" });
    else if (sub === "sprints") crumbs.push({ label: "Active Sprints" });
    else if (sub === "components") crumbs.push({ label: "Components" });
    else if (sub === "people") crumbs.push({ label: "People" });
    else if (sub.startsWith("issues/")) {
      crumbs.push({ label: "Issues", to: `/projects/${projectId}/issues` });
      crumbs.push({ label: "Issue Detail" });
    } else if (sub.startsWith("issues")) crumbs.push({ label: "Issues" });
    else if (sub.startsWith("workflows")) crumbs.push({ label: "Workflows" });
    else if (sub.startsWith("reports")) crumbs.push({ label: "Reports" });
    else if (sub.startsWith("automation")) crumbs.push({ label: "Automation" });
    else if (sub.startsWith("settings")) crumbs.push({ label: "Settings" });
    return crumbs;
  }

  return [root];
}

export function AppShell() {
  const {
    user,
    organizations,
    activeOrgId,
    activeRole,
    isGuest,
    isSuperAdmin,
    hasOrgPermission,
    switchOrganization,
    logout,
  } = useAuth();
  const { resolvedTheme, toggleTheme } = useTheme();
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [commandOpen, setCommandOpen] = useState(false);
  const location = useLocation();
  const navigate = useNavigate();

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCommandOpen((v) => !v);
      }
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, []);

  useEffect(() => {
    setMobileOpen(false);
  }, [location.pathname]);

  const navGroups: NavGroup[] = useMemo(
    () =>
      isGuest
        ? [
            {
              title: "Workspace",
              items: [
                { to: "/guest/projects", label: "Shared Projects", icon: FolderKanban, visible: true },
                { to: "/my-issues", label: "My Issues", icon: CheckSquare, visible: true },
                { to: "/notifications", label: "Notifications", icon: Bell, visible: true },
              ],
            },
            {
              title: "Account",
              items: [
                {
                  to: "/settings/notifications",
                  label: "Notification Settings",
                  icon: SlidersHorizontal,
                  visible: true,
                },
                { to: "/profile", label: "Profile & Sessions", icon: KeyRound, visible: true },
              ],
            },
          ]
        : [
            {
              title: "Workspace",
              items: [
                { to: "/overview", label: "Organization", icon: Building2, visible: true },
                { to: "/projects", label: "Projects", icon: FolderKanban, visible: true },
                { to: "/my-issues", label: "My Issues", icon: CheckSquare, visible: true },
                { to: "/notifications", label: "Notifications", icon: Bell, visible: true },
              ],
            },
            {
              title: "Insights & Automation",
              items: [
                {
                  to: "/reports",
                  label: "Reports",
                  icon: BarChart3,
                  visible: hasOrgPermission("org:view_reports"),
                },
                {
                  to: "/automation",
                  label: "Automation",
                  icon: Zap,
                  visible: hasOrgPermission("org:manage_automation"),
                },
              ],
            },
            {
              title: "Administration",
              items: [
                {
                  to: "/teams",
                  label: "Teams",
                  icon: UsersRound,
                  visible: hasOrgPermission("org:view_directory"),
                },
                {
                  to: "/members",
                  label: "Members",
                  icon: Users,
                  visible: hasOrgPermission("org:view_directory"),
                },
                {
                  to: "/invitations",
                  label: "Invitations",
                  icon: MailPlus,
                  visible: hasOrgPermission("org:manage_members"),
                },
                {
                  to: "/roles",
                  label: "Roles & RBAC",
                  icon: ShieldCheck,
                  visible: Boolean(activeOrgId),
                },
                {
                  to: "/audit-logs",
                  label: "Audit Logs",
                  icon: ScrollText,
                  visible: hasOrgPermission("org:view_audit_logs"),
                },
                {
                  to: "/settings",
                  label: "Org Settings",
                  icon: Settings,
                  visible: hasOrgPermission("org:manage_settings"),
                },
                {
                  to: "/admin/users",
                  label: "Global Admin",
                  icon: UserCheck,
                  visible: isSuperAdmin,
                },
              ],
            },
            {
              title: "Account",
              items: [
                {
                  to: "/settings/notifications",
                  label: "Notification Settings",
                  icon: SlidersHorizontal,
                  visible: true,
                },
                { to: "/profile", label: "Profile & Sessions", icon: KeyRound, visible: true },
              ],
            },
          ],
    [activeOrgId, hasOrgPermission, isGuest, isSuperAdmin],
  );

  const breadcrumbs = useMemo(
    () => buildBreadcrumbs(location.pathname, isGuest),
    [location.pathname, isGuest],
  );

  const projectMatch = location.pathname.match(/^\/projects\/([^/]+)/);
  const currentProjectId = projectMatch?.[1];

  async function handleLogout() {
    await logout();
    navigate("/login", { replace: true });
  }

  function renderSidebarContent(isCollapsed: boolean) {
    return (
      <>
        {!isCollapsed && (
          <div className="border-b border-sidebar-border p-3">
            <label
              htmlFor="org-switcher"
              className="mb-1.5 block text-[11px] font-semibold uppercase tracking-wider text-muted-foreground"
            >
              Organization
            </label>
            {organizations.length > 0 ? (
              <Select
                id="org-switcher"
                aria-label="Organization Switcher"
                value={activeOrgId ?? ""}
                onChange={(e) => switchOrganization(e.target.value)}
                className="h-8 text-xs font-medium"
              >
                {organizations.map((org) => (
                  <option key={org.id} value={org.id}>
                    {org.name} ({org.my_role ?? "MEMBER"})
                  </option>
                ))}
              </Select>
            ) : (
              <p className="text-xs text-muted-foreground">No organization assigned yet</p>
            )}
            {activeRole && (
              <div className="mt-2 flex items-center gap-2">
                <Badge variant={isGuest ? "secondary" : "default"}>{activeRole}</Badge>
                {isGuest && (
                  <span className="text-[11px] text-muted-foreground">Restricted Guest</span>
                )}
              </div>
            )}
          </div>
        )}

        <nav aria-label="Primary Navigation" className="flex-1 space-y-4 overflow-y-auto p-2.5">
          {navGroups.map((group) => {
            const visibleItems = group.items.filter((item) => item.visible);
            if (visibleItems.length === 0) return null;
            return (
              <div key={group.title} className="space-y-1">
                {!isCollapsed && (
                  <p className="px-2.5 pb-0.5 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground/80">
                    {group.title}
                  </p>
                )}
                {visibleItems.map((item) => {
                  const Icon = item.icon;
                  const navLink = (
                    <NavLink
                      key={item.to}
                      to={item.to}
                      className={({ isActive }) =>
                        `flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13px] font-medium transition-colors ${
                          isActive
                            ? "bg-primary/10 text-primary dark:bg-primary/20 dark:text-indigo-300"
                            : "text-sidebar-foreground/80 hover:bg-muted hover:text-foreground"
                        } ${isCollapsed ? "justify-center px-0" : ""}`
                      }
                    >
                      <Icon className="h-4 w-4 shrink-0" />
                      {!isCollapsed && <span className="truncate">{item.label}</span>}
                    </NavLink>
                  );
                  return isCollapsed ? (
                    <Tooltip key={item.to} content={item.label} side="right">
                      {navLink}
                    </Tooltip>
                  ) : (
                    navLink
                  );
                })}
              </div>
            );
          })}
        </nav>

        <div className="border-t border-sidebar-border p-3">
          {!isCollapsed && user && (
            <div className="mb-2.5 flex items-center gap-2.5">
              <Avatar name={user.full_name} size="md" />
              <div className="min-w-0">
                <p className="truncate text-xs font-semibold text-foreground">{user.full_name}</p>
                <p className="truncate text-[11px] text-muted-foreground">{user.email}</p>
              </div>
            </div>
          )}
          <Button
            variant="outline"
            size="sm"
            onClick={handleLogout}
            className="w-full justify-center"
          >
            <LogOut className="h-3.5 w-3.5" />
            {!isCollapsed && <span>Sign out</span>}
          </Button>
        </div>
      </>
    );
  }

  return (
    <NotificationCenterProvider>
      <div className="flex min-h-screen bg-background text-foreground">
        {/* Desktop Sidebar */}
        <aside
          className={`hidden lg:flex shrink-0 flex-col border-r border-sidebar-border bg-sidebar transition-all duration-200 ${
            collapsed ? "w-16" : "w-64"
          }`}
        >
          <div className="flex h-14 items-center justify-between border-b border-sidebar-border px-3">
            {!collapsed ? (
              <Link
                to={isGuest ? "/guest/projects" : "/overview"}
                className="rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                <TaskFlowLogo />
              </Link>
            ) : (
              <Link
                to={isGuest ? "/guest/projects" : "/overview"}
                aria-label="TaskFlow Home"
                className="mx-auto"
              >
                <TaskFlowLogo compact />
              </Link>
            )}
            {!collapsed && (
              <IconButton
                label="Collapse sidebar"
                onClick={() => setCollapsed(true)}
                variant="ghost"
              >
                <ChevronLeft className="h-4 w-4" />
              </IconButton>
            )}
          </div>
          {collapsed && (
            <div className="flex justify-center border-b border-sidebar-border py-1.5">
              <IconButton label="Expand sidebar" onClick={() => setCollapsed(false)} variant="ghost">
                <ChevronRight className="h-4 w-4" />
              </IconButton>
            </div>
          )}
          {renderSidebarContent(collapsed)}
        </aside>

        {/* Mobile Drawer */}
        <Drawer
          open={mobileOpen}
          onClose={() => setMobileOpen(false)}
          title="TaskFlow Workspace"
          side="left"
        >
          <div className="flex h-full flex-col">{renderSidebarContent(false)}</div>
        </Drawer>

        {/* Main Column */}
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-3 border-b border-border bg-card/95 px-4 backdrop-blur-sm lg:px-6">
            <div className="flex min-w-0 items-center gap-3">
              <IconButton
                label="Open navigation menu"
                onClick={() => setMobileOpen(true)}
                variant="outline"
                className="lg:hidden"
              >
                <Menu className="h-4 w-4" />
              </IconButton>
              <div className="min-w-0">
                <Breadcrumbs items={breadcrumbs} className="truncate" />
              </div>
            </div>

            <div className="flex shrink-0 items-center gap-2">
              <button
                type="button"
                onClick={() => setCommandOpen(true)}
                aria-label="Open global search"
                className="hidden h-8 items-center gap-2 rounded-md border border-input bg-background px-2.5 text-xs text-muted-foreground transition-colors hover:bg-muted hover:text-foreground sm:inline-flex"
              >
                <Search className="h-3.5 w-3.5" />
                <span className="hidden md:inline">Search workspace...</span>
                <kbd className="rounded border border-border bg-card px-1 py-0.5 font-mono text-[10px]">
                  ⌘K
                </kbd>
              </button>
              <IconButton
                label="Search workspace"
                onClick={() => setCommandOpen(true)}
                variant="outline"
                className="sm:hidden"
              >
                <Search className="h-4 w-4" />
              </IconButton>

              {!isGuest && (
                <Button
                  type="button"
                  size="sm"
                  onClick={() =>
                    navigate(
                      currentProjectId
                        ? `/projects/${currentProjectId}/issues?create=1`
                        : "/projects",
                    )
                  }
                  className="hidden sm:inline-flex"
                >
                  <Plus className="h-3.5 w-3.5" />
                  <span className="hidden md:inline">Create</span>
                </Button>
              )}

              <IconButton
                label={resolvedTheme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
                onClick={toggleTheme}
                variant="outline"
              >
                {resolvedTheme === "dark" ? (
                  <Sun className="h-4 w-4" />
                ) : (
                  <Moon className="h-4 w-4" />
                )}
              </IconButton>

              <NotificationBell />

              <Dropdown
                trigger={({ toggle }) => (
                  <IconButton label="Workspace help and diagnostics" onClick={toggle} variant="ghost">
                    <HelpCircle className="h-4 w-4 text-muted-foreground" />
                  </IconButton>
                )}
              >
                {(close) => (
                  <div className="space-y-1 p-1">
                    <div className="px-2.5 py-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                      Workspace Help
                    </div>
                    <DropdownItem
                      onClick={() => {
                        close();
                        setCommandOpen(true);
                      }}
                    >
                      <Keyboard className="h-3.5 w-3.5 text-muted-foreground" />
                      Quick Jump & Search (Ctrl+K)
                    </DropdownItem>
                    <DropdownItem
                      onClick={() => {
                        close();
                        navigate("/foundation");
                      }}
                    >
                      <Activity className="h-3.5 w-3.5 text-muted-foreground" />
                      System Connectivity & Health
                    </DropdownItem>
                  </div>
                )}
              </Dropdown>

              {isSuperAdmin && (
                <Badge variant="success" className="hidden sm:inline-flex">
                  SUPER_ADMIN
                </Badge>
              )}

              {user && (
                <Dropdown
                  trigger={({ toggle }) => (
                    <button
                      type="button"
                      onClick={toggle}
                      aria-label="User profile menu"
                      className="flex items-center gap-2 rounded-full border border-border bg-card p-0.5 pr-2 text-xs hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    >
                      <Avatar name={user.full_name} size="sm" />
                      <span className="hidden max-w-[100px] truncate font-medium md:inline">
                        {user.full_name.split(" ")[0]}
                      </span>
                    </button>
                  )}
                >
                  {(close) => (
                    <div className="space-y-1 p-1">
                      <div className="border-b border-border px-2.5 py-2">
                        <p className="truncate text-xs font-semibold text-foreground">
                          {user.full_name}
                        </p>
                        <p className="truncate text-[11px] text-muted-foreground">{user.email}</p>
                      </div>
                      <DropdownItem
                        onClick={() => {
                          close();
                          navigate("/profile");
                        }}
                      >
                        <KeyRound className="h-3.5 w-3.5 text-muted-foreground" />
                        Profile & Security Sessions
                      </DropdownItem>
                      <DropdownItem
                        onClick={() => {
                          close();
                          navigate("/settings/notifications");
                        }}
                      >
                        <SlidersHorizontal className="h-3.5 w-3.5 text-muted-foreground" />
                        Notification Preferences
                      </DropdownItem>
                      <DropdownItem
                        onClick={() => {
                          close();
                          toggleTheme();
                        }}
                      >
                        {resolvedTheme === "dark" ? (
                          <Sun className="h-3.5 w-3.5 text-muted-foreground" />
                        ) : (
                          <Moon className="h-3.5 w-3.5 text-muted-foreground" />
                        )}
                        {resolvedTheme === "dark" ? "Light Theme" : "Dark Theme"}
                      </DropdownItem>
                      <div className="my-1 border-t border-border" />
                      <DropdownItem
                        destructive
                        onClick={() => {
                          close();
                          void handleLogout();
                        }}
                      >
                        <LogOut className="h-3.5 w-3.5" />
                        Sign out
                      </DropdownItem>
                    </div>
                  )}
                </Dropdown>
              )}
            </div>
          </header>

          <main className={currentProjectId ? "min-w-0 flex-1" : "min-w-0 flex-1 p-4 sm:p-6"}>
            <div className={currentProjectId ? "h-full" : "mx-auto max-w-7xl"}>
              <Outlet />
            </div>
          </main>
        </div>
      </div>

      <CommandPalette open={commandOpen} onClose={() => setCommandOpen(false)} />
    </NotificationCenterProvider>
  );
}
