import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowLeft,
  BarChart3,
  ChevronRight,
  Component,
  GitMerge,
  Kanban,
  LayoutDashboard,
  Layers,
  ListTodo,
  Menu,
  PieChart,
  Play,
  Plus,
  Settings,
  Users,
  Zap,
} from "lucide-react";
import {
  Link,
  NavLink,
  Outlet,
  useLocation,
  useNavigate,
  useParams,
  useSearchParams,
} from "react-router-dom";
import { ProjectIconBadge } from "@/components/common/ProjectIconBadge";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Drawer } from "@/components/ui/drawer";
import { EmptyState, ErrorState } from "@/components/ui/feedback";
import { CardSkeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/features/auth/AuthContext";
import { stage3Api } from "@/services/stage3-api";
import { stage4Api } from "@/services/stage4-api";
import type { ProjectReadExtended } from "@/types/stage3";
import type { BoardRead } from "@/types/stage4";
import {
  formatCategoryLabel,
  formatProjectRoleLabel,
  recordRecentProject,
} from "@/utils/projectMeta";

export interface ProjectWorkspaceContextValue {
  orgId: string;
  projectId: string;
  project: ProjectReadExtended;
  boards: BoardRead[];
}

interface SidebarLink {
  to: string;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
  visible: boolean;
  end?: boolean;
}

function getSectionLabel(pathname: string): string {
  if (/\/summary$/.test(pathname)) return "Summary";
  if (/\/issues\//.test(pathname)) return "Issue Detail";
  if (/\/issues$/.test(pathname)) return "Issues";
  if (/\/backlog$/.test(pathname)) return "Backlog";
  if (/\/sprints$/.test(pathname)) return "Active Sprints";
  if (/\/boards/.test(pathname)) return "Board";
  if (/\/reports$/.test(pathname)) return "Reports";
  if (/\/components$/.test(pathname)) return "Components";
  if (/\/people$/.test(pathname)) return "People";
  if (/\/workflows$/.test(pathname)) return "Workflows";
  if (/\/automation$/.test(pathname)) return "Automation";
  if (/\/settings$/.test(pathname)) return "Project Settings";
  return "Overview";
}

export function ProjectWorkspaceLayout() {
  const { projectId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const { activeOrgId, user, isGuest } = useAuth();
  const orgId = searchParams.get("org") || activeOrgId;
  const location = useLocation();
  const navigate = useNavigate();

  const [mobileNavOpen, setMobileNavOpen] = useState(false);

  useEffect(() => {
    setMobileNavOpen(false);
  }, [location.pathname]);

  const {
    data: project,
    isError,
    error,
    refetch,
  } = useQuery({
    queryKey: ["project-detail", orgId, projectId],
    queryFn: () => stage3Api.getProject(orgId!, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const { data: boards = [] } = useQuery({
    queryKey: ["project-boards", orgId, projectId],
    queryFn: async () => {
      if (typeof stage4Api?.listBoards !== "function") return [] as BoardRead[];
      try {
        return (await stage4Api.listBoards(orgId!, projectId)) ?? [];
      } catch {
        return [] as BoardRead[];
      }
    },
    enabled: Boolean(orgId && projectId && project),
    retry: false,
  });

  useEffect(() => {
    if (project && orgId) {
      recordRecentProject(user?.id, orgId, project.id);
    }
  }, [project, orgId, user?.id]);

  const perms = useMemo(() => new Set(project?.my_permissions ?? []), [project?.my_permissions]);

  const hasScrumBoard = boards.some((b) => b.board_type === "SCRUM");
  const canCreateIssue = perms.has("project:create_issue") && !project?.is_archived;
  const canOpenSettings =
    perms.has("project:edit_settings") ||
    perms.has("project:manage_members") ||
    perms.has("project:manage_labels") ||
    perms.has("project:manage_components") ||
    perms.has("project:manage_custom_fields");
  const canViewPeople = perms.has("project:view_internal_comments") || perms.has("project:manage_members");
  const canViewReports = perms.has("project:view_reports");
  const canManageAutomation = perms.has("project:manage_automation");
  const projectRoleGuest = project?.my_project_role === "GUEST" || isGuest;

  const orgQuery = orgId ? `?org=${encodeURIComponent(orgId)}` : "";

  const navGroups: { title: string; items: SidebarLink[] }[] = useMemo(
    () => [
      {
        title: "Planning",
        items: [
          {
            to: `/projects/${projectId}${orgQuery}`,
            label: "Overview",
            icon: LayoutDashboard,
            visible: true,
            end: true,
          },
          {
            to: `/projects/${projectId}/summary${orgQuery}`,
            label: "Summary",
            icon: PieChart,
            visible: true,
          },
          {
            to: `/projects/${projectId}/boards${orgQuery}`,
            label: "Board",
            icon: Kanban,
            visible: !projectRoleGuest,
          },
          {
            to: `/projects/${projectId}/backlog${orgQuery}`,
            label: "Backlog",
            icon: Layers,
            visible: !projectRoleGuest && hasScrumBoard,
          },
          {
            to: `/projects/${projectId}/sprints${orgQuery}`,
            label: "Active Sprints",
            icon: Play,
            visible: !projectRoleGuest && hasScrumBoard,
          },
        ],
      },
      {
        title: "Tracking",
        items: [
          {
            to: `/projects/${projectId}/issues${orgQuery}`,
            label: "Issues",
            icon: ListTodo,
            visible: true,
          },
          {
            to: `/projects/${projectId}/reports${orgQuery}`,
            label: "Reports",
            icon: BarChart3,
            visible: canViewReports,
          },
          {
            to: `/projects/${projectId}/components${orgQuery}`,
            label: "Components",
            icon: Component,
            visible: !projectRoleGuest,
          },
        ],
      },
      {
        title: "Project Admin",
        items: [
          {
            to: `/projects/${projectId}/people${orgQuery}`,
            label: "People",
            icon: Users,
            visible: canViewPeople,
          },
          {
            to: `/projects/${projectId}/workflows${orgQuery}`,
            label: "Workflows",
            icon: GitMerge,
            visible: !projectRoleGuest,
          },
          {
            to: `/projects/${projectId}/automation${orgQuery}`,
            label: "Automation",
            icon: Zap,
            visible: canManageAutomation,
          },
          {
            to: `/projects/${projectId}/settings${orgQuery}`,
            label: "Project Settings",
            icon: Settings,
            visible: canOpenSettings,
          },
        ],
      },
    ],
    [
      projectId,
      orgQuery,
      projectRoleGuest,
      hasScrumBoard,
      canViewReports,
      canViewPeople,
      canManageAutomation,
      canOpenSettings,
    ],
  );

  if (!orgId) {
    return (
      <div className="p-6">
        <EmptyState
          title="No organization selected"
          description="Select an organization from the workspace switcher to access this project."
        />
      </div>
    );
  }

  if (isError) {
    return (
      <div className="p-6">
        <ErrorState
          message={error instanceof Error ? error.message : "Project unavailable or unauthorized."}
          onRetry={() => void refetch()}
        />
      </div>
    );
  }

  const currentSection = getSectionLabel(location.pathname);
  const onIssuesPage = /\/issues\/?$/.test(location.pathname);

  const renderProjectNav = () => {
    if (!project) return null;
    return (
    <div className="flex h-full flex-col">
      <div className="border-b border-border p-3.5">
        <Link
          to={projectRoleGuest ? "/guest/projects" : "/projects"}
          className="mb-3 inline-flex items-center gap-1.5 text-[11px] font-medium text-muted-foreground hover:text-primary"
        >
          <ArrowLeft className="h-3 w-3" />
          {projectRoleGuest ? "Shared Projects" : "All Projects"}
        </Link>
        <div className="flex items-center gap-2.5">
          <ProjectIconBadge project={project} size="md" />
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-foreground">{project.name}</p>
            <p className="truncate text-[11px] text-muted-foreground">
              {project.key} · {formatCategoryLabel(project.category)}
            </p>
          </div>
        </div>
      </div>

      <nav aria-label="Project Workspace Navigation" className="flex-1 space-y-4 overflow-y-auto p-2.5">
        {navGroups.map((group) => {
          const items = group.items.filter((i) => i.visible);
          if (items.length === 0) return null;
          return (
            <div key={group.title} className="space-y-0.5">
              <p className="px-2.5 pb-1 text-[10px] font-semibold uppercase tracking-wider text-muted-foreground/80">
                {group.title}
              </p>
              {items.map((item) => {
                const Icon = item.icon;
                return (
                  <NavLink
                    key={item.to}
                    to={item.to}
                    end={item.end}
                    className={({ isActive }) =>
                      `flex items-center gap-2.5 rounded-lg px-2.5 py-1.5 text-[13px] font-medium transition-colors ${
                        isActive
                          ? "bg-primary/10 text-primary dark:bg-primary/20 dark:text-indigo-300"
                          : "text-foreground/80 hover:bg-muted hover:text-foreground"
                      }`
                    }
                  >
                    <Icon className="h-4 w-4 shrink-0" />
                    <span className="truncate">{item.label}</span>
                  </NavLink>
                );
              })}
            </div>
          );
        })}
      </nav>
    </div>
    );
  };

  return (
    <div className="flex min-h-[calc(100vh-3.5rem)]">
      {/* Persistent Desktop Project Sidebar */}
      <aside className="hidden w-56 shrink-0 border-r border-border bg-card/70 md:flex md:flex-col xl:w-60">
        {project ? renderProjectNav() : <div className="p-3"><CardSkeleton count={1} /></div>}
      </aside>

      {/* Mobile / Tablet Project Navigation Drawer */}
      <Drawer
        open={mobileNavOpen}
        onClose={() => setMobileNavOpen(false)}
        title={project ? `${project.key} — ${project.name}` : "Project Menu"}
        side="left"
      >
        {renderProjectNav()}
      </Drawer>

      {/* Workspace Body */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Project Workspace Header */}
        {project && (
        <div key="ws-header" className="border-b border-border bg-card px-4 py-3 sm:px-6">
          <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-3">
              <Button
                type="button"
                size="xs"
                variant="outline"
                onClick={() => setMobileNavOpen(true)}
                className="md:hidden"
                aria-label="Open project menu"
              >
                <Menu className="h-3.5 w-3.5" />
                Project Menu
              </Button>
              <span className="md:hidden">
                <ProjectIconBadge project={project} size="sm" />
              </span>
              <div className="min-w-0">
                <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted-foreground">
                  <Link
                    to={projectRoleGuest ? "/guest/projects" : "/projects"}
                    className="hover:text-foreground"
                  >
                    Projects
                  </Link>
                  <ChevronRight className="h-3 w-3" />
                  <Link to={`/projects/${project.id}${orgQuery}`} className="font-medium hover:text-foreground">
                    {project.key} — {project.name}
                  </Link>
                  <ChevronRight className="h-3 w-3" />
                  <span className="font-medium text-foreground">{currentSection}</span>
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-2">
                  <span className="rounded bg-primary/10 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-primary">
                    {project.key}
                  </span>
                  <Badge variant={project.is_archived ? "destructive" : "success"}>
                    {project.is_archived ? "Archived" : "Active"}
                  </Badge>
                  {project.my_project_role && (
                    <Badge variant="outline">{formatProjectRoleLabel(project.my_project_role)}</Badge>
                  )}
                  <span className="hidden items-center gap-1.5 text-xs text-muted-foreground sm:inline-flex">
                    <Avatar name={project.lead_name || "Unassigned"} size="xs" />
                    <span>Lead: {project.lead_name || "Unassigned"}</span>
                  </span>
                </div>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {canCreateIssue && !onIssuesPage && (
                <Button
                  type="button"
                  size="sm"
                  onClick={() =>
                    navigate(`/projects/${project.id}/issues${orgQuery ? `${orgQuery}&` : "?"}create=1`)
                  }
                >
                  <Plus className="h-3.5 w-3.5" />
                  Quick Issue
                </Button>
              )}
              {!projectRoleGuest && (
                <Link to={`/projects/${project.id}/boards${orgQuery}`}>
                  <Button type="button" size="sm" variant="outline">
                    <Kanban className="h-3.5 w-3.5" />
                    <span className="hidden sm:inline">Board</span>
                  </Button>
                </Link>
              )}
              {canOpenSettings && (
                <Link to={`/projects/${project.id}/settings${orgQuery}`}>
                  <Button type="button" size="sm" variant="outline" aria-label="Project Settings">
                    <Settings className="h-3.5 w-3.5" />
                    <span className="hidden lg:inline">Settings</span>
                  </Button>
                </Link>
              )}
            </div>
          </div>
        </div>
        )}

        {/* Route Outlet */}
        <div key="ws-outlet" className="min-w-0 flex-1 p-4 sm:p-6">
          <div className="mx-auto max-w-7xl">
            <Outlet context={project ? ({ orgId, projectId, project, boards } satisfies ProjectWorkspaceContextValue) : undefined} />
          </div>
        </div>
      </div>
    </div>
  );
}
