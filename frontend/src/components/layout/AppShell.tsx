import { useState } from "react";
import {
  BarChart3,
  Bell,
  Building2,
  CheckSquare,
  ChevronLeft,
  ChevronRight,
  FolderKanban,
  KeyRound,
  LogOut,
  MailPlus,
  ScrollText,
  Settings,
  ShieldCheck,
  SlidersHorizontal,
  UserCheck,
  Users,
  UsersRound,
  Zap,
} from "lucide-react";
import { Link, NavLink, Outlet, useNavigate } from "react-router-dom";
import { NotificationBell } from "@/components/layout/NotificationBell";
import { TaskFlowLogo } from "@/components/common/TaskFlowLogo";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/features/auth/AuthContext";
import { NotificationCenterProvider } from "@/features/notifications/NotificationCenterContext";

interface NavItem {
  to: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  visible: boolean;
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
  const [collapsed, setCollapsed] = useState(false);
  const navigate = useNavigate();

  const navItems: NavItem[] = isGuest
    ? [
        { to: "/guest/projects", label: "Shared Projects", icon: FolderKanban, visible: true },
        { to: "/my-issues", label: "My Issues", icon: CheckSquare, visible: true },
        { to: "/notifications", label: "Notifications", icon: Bell, visible: true },
        { to: "/settings/notifications", label: "Notification Settings", icon: SlidersHorizontal, visible: true },
        { to: "/profile", label: "Profile & Sessions", icon: KeyRound, visible: true },
      ]
    : [
        { to: "/overview", label: "Organization", icon: Building2, visible: true },
        { to: "/projects", label: "Projects", icon: FolderKanban, visible: true },
        { to: "/my-issues", label: "My Issues", icon: CheckSquare, visible: true },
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
        { to: "/notifications", label: "Notifications", icon: Bell, visible: true },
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
          to: "/settings/notifications",
          label: "Notification Settings",
          icon: SlidersHorizontal,
          visible: true,
        },
        {
          to: "/admin/users",
          label: "Global Admin",
          icon: UserCheck,
          visible: isSuperAdmin,
        },
        { to: "/profile", label: "Profile & Sessions", icon: KeyRound, visible: true },
      ];

  async function handleLogout() {
    await logout();
    navigate("/login", { replace: true });
  }

  return (
    <NotificationCenterProvider>
      <div className="flex min-h-screen bg-slate-50 text-slate-900">
      <aside
        className={`flex flex-col border-r border-slate-200 bg-white transition-all duration-200 ${
          collapsed ? "w-16" : "w-64"
        }`}
      >
        <div className="flex h-14 items-center justify-between border-b border-slate-200 px-3">
          {!collapsed && (
            <Link to={isGuest ? "/guest/projects" : "/overview"}>
              <TaskFlowLogo />
            </Link>
          )}
          <Button
            variant="outline"
            size="sm"
            aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
            onClick={() => setCollapsed((c) => !c)}
            className="h-8 w-8 p-0"
          >
            {collapsed ? <ChevronRight className="h-4 w-4" /> : <ChevronLeft className="h-4 w-4" />}
          </Button>
        </div>

        {!collapsed && (
          <div className="border-b border-slate-200 p-3">
            <label
              htmlFor="org-switcher"
              className="mb-1 block text-[11px] font-semibold uppercase tracking-wider text-slate-500"
            >
              Organization
            </label>
            {organizations.length > 0 ? (
              <select
                id="org-switcher"
                aria-label="Organization Switcher"
                value={activeOrgId ?? ""}
                onChange={(e) => switchOrganization(e.target.value)}
                className="w-full rounded-md border border-input bg-background px-2.5 py-1.5 text-sm font-medium focus:outline-none focus:ring-2 focus:ring-ring"
              >
                {organizations.map((org) => (
                  <option key={org.id} value={org.id}>
                    {org.name} ({org.my_role ?? "MEMBER"})
                  </option>
                ))}
              </select>
            ) : (
              <p className="text-xs text-muted-foreground">No organization assigned yet</p>
            )}
            {activeRole && (
              <div className="mt-2 flex items-center gap-2">
                <Badge variant={isGuest ? "secondary" : "default"}>{activeRole}</Badge>
                {isGuest && <span className="text-[11px] text-slate-500">Restricted Guest</span>}
              </div>
            )}
          </div>
        )}

        <nav aria-label="Primary Navigation" className="flex-1 space-y-1 p-2">
          {navItems
            .filter((item) => item.visible)
            .map((item) => {
              const Icon = item.icon;
              return (
                <NavLink
                  key={item.to}
                  to={item.to}
                  className={({ isActive }) =>
                    `flex items-center gap-2.5 rounded-md px-2.5 py-2 text-sm font-medium transition-colors ${
                      isActive
                        ? "bg-primary/10 text-primary"
                        : "text-slate-700 hover:bg-slate-100 hover:text-slate-900"
                    }`
                  }
                >
                  <Icon className="h-4 w-4 shrink-0" />
                  {!collapsed && <span>{item.label}</span>}
                </NavLink>
              );
            })}
        </nav>

        <div className="border-t border-slate-200 p-3">
          {!collapsed && user && (
            <div className="mb-2">
              <p className="truncate text-sm font-medium">{user.full_name}</p>
              <p className="truncate text-xs text-muted-foreground">{user.email}</p>
            </div>
          )}
          <Button
            variant="outline"
            size="sm"
            onClick={handleLogout}
            className="w-full justify-center"
          >
            <LogOut className="h-4 w-4" />
            {!collapsed && <span>Sign out</span>}
          </Button>
        </div>
      </aside>

      <div className="flex flex-1 flex-col">
        <header className="flex h-14 items-center justify-between border-b border-slate-200 bg-white px-6">
          <div className="flex items-center gap-3 text-sm text-slate-600">
            <span className="font-medium text-slate-900">TaskFlow Enterprise Workspace</span>
            <span className="text-slate-300">|</span>
            <span className="hidden sm:inline">PostgreSQL RLS &amp; RBAC Enforced</span>
          </div>
          <div className="flex items-center gap-3">
            <NotificationBell />
            {isSuperAdmin && <Badge variant="success">SUPER_ADMIN</Badge>}
          </div>
        </header>
        <main className="flex-1 p-6">
          <div className="mx-auto max-w-6xl">
            <Outlet />
          </div>
        </main>
      </div>
    </div>
    </NotificationCenterProvider>
  );
}
