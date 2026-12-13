import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowRight,
  BarChart3,
  Bell,
  CheckSquare,
  FolderKanban,
  Search,
  Settings,
  Users,
  Zap,
} from "lucide-react";
import { useNavigate } from "react-router-dom";
import { IssuePriorityBadge, IssueStatusBadge } from "@/components/common/IssueBadges";
import { Dialog } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { stage3Api } from "@/services/stage3-api";

interface CommandPaletteProps {
  open: boolean;
  onClose: () => void;
}

export function CommandPalette({ open, onClose }: CommandPaletteProps) {
  const { activeOrgId, isGuest, hasOrgPermission, isSuperAdmin } = useAuth();
  const [query, setQuery] = useState("");
  const navigate = useNavigate();

  useEffect(() => {
    if (!open) setQuery("");
  }, [open]);

  const { data: projects = [], isLoading: projectsLoading } = useQuery({
    queryKey: ["cmd-projects", activeOrgId],
    queryFn: () => stage3Api.listOrgProjects(activeOrgId!, { status: "ACTIVE" }),
    enabled: open && Boolean(activeOrgId) && !isGuest,
    staleTime: 30_000,
  });

  const { data: myIssues = [], isLoading: issuesLoading } = useQuery({
    queryKey: ["cmd-my-issues"],
    queryFn: () => stage3Api.listMyIssues("all"),
    enabled: open,
    staleTime: 30_000,
  });

  const quickRoutes = useMemo(() => {
    const base = isGuest
      ? [
          { label: "Shared Projects", to: "/guest/projects", icon: FolderKanban },
          { label: "My Issues", to: "/my-issues", icon: CheckSquare },
          { label: "Notifications", to: "/notifications", icon: Bell },
          { label: "Profile & Security", to: "/profile", icon: Settings },
        ]
      : [
          { label: "Workspace Overview", to: "/overview", icon: FolderKanban },
          { label: "All Projects", to: "/projects", icon: FolderKanban },
          { label: "My Issues", to: "/my-issues", icon: CheckSquare },
          { label: "Notifications", to: "/notifications", icon: Bell },
          ...(hasOrgPermission("org:view_reports")
            ? [{ label: "Analytics & Reports", to: "/reports", icon: BarChart3 }]
            : []),
          ...(hasOrgPermission("org:manage_automation")
            ? [{ label: "Automation Rules", to: "/automation", icon: Zap }]
            : []),
          ...(hasOrgPermission("org:view_directory")
            ? [{ label: "Members Directory", to: "/members", icon: Users }]
            : []),
          ...(isSuperAdmin
            ? [{ label: "Global Admin Console", to: "/admin/users", icon: Settings }]
            : []),
        ];

    const q = query.trim().toLowerCase();
    return q ? base.filter((r) => r.label.toLowerCase().includes(q)) : base;
  }, [hasOrgPermission, isGuest, isSuperAdmin, query]);

  const filteredProjects = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = q
      ? projects.filter(
          (p) =>
            p.name.toLowerCase().includes(q) ||
            p.key.toLowerCase().includes(q) ||
            (p.description ?? "").toLowerCase().includes(q),
        )
      : projects;
    return list.slice(0, 6);
  }, [projects, query]);

  const filteredIssues = useMemo(() => {
    const q = query.trim().toLowerCase();
    const list = q
      ? myIssues.filter(
          (i) =>
            i.summary.toLowerCase().includes(q) ||
            i.issue_key.toLowerCase().includes(q) ||
            i.project_name.toLowerCase().includes(q),
        )
      : myIssues;
    return list.slice(0, 6);
  }, [myIssues, query]);

  function go(to: string) {
    onClose();
    navigate(to);
  }

  return (
    <Dialog open={open} onClose={onClose} maxWidthClass="max-w-xl">
      <div className="space-y-4">
        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            autoFocus
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search projects, your issues, or workspace views..."
            className="h-10 pl-9 pr-12"
            aria-label="Global workspace search"
          />
          <kbd className="pointer-events-none absolute right-2.5 top-1/2 -translate-y-1/2 rounded border border-border bg-muted px-1.5 py-0.5 font-mono text-[10px] text-muted-foreground">
            ESC
          </kbd>
        </div>

        <div className="max-h-[380px] space-y-4 overflow-y-auto pr-1">
          {filteredProjects.length > 0 && (
            <div className="space-y-1.5">
              <p className="px-2 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                Projects
              </p>
              {filteredProjects.map((project) => (
                <button
                  key={project.id}
                  type="button"
                  onClick={() => go(`/projects/${project.id}/boards`)}
                  className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left text-sm hover:bg-muted transition-colors"
                >
                  <div className="flex min-w-0 items-center gap-2.5">
                    <span className="rounded bg-primary/10 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-primary">
                      {project.key}
                    </span>
                    <span className="truncate font-medium text-foreground">{project.name}</span>
                  </div>
                  <span className="flex items-center gap-1 text-xs text-muted-foreground">
                    Board
                    <ArrowRight className="h-3 w-3" />
                  </span>
                </button>
              ))}
            </div>
          )}

          {filteredIssues.length > 0 && (
            <div className="space-y-1.5">
              <p className="px-2 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                Issues
              </p>
              {filteredIssues.map((issue) => (
                <button
                  key={issue.id}
                  type="button"
                  onClick={() => go(`/projects/${issue.project_id}/issues/${issue.id}`)}
                  className="flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-sm hover:bg-muted transition-colors"
                >
                  <div className="flex min-w-0 items-center gap-2">
                    <span className="shrink-0 font-mono text-xs font-semibold text-primary">
                      {issue.issue_key}
                    </span>
                    <span className="truncate text-foreground">{issue.summary}</span>
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    <IssuePriorityBadge priority={issue.priority} />
                    <IssueStatusBadge status={issue.status} />
                  </div>
                </button>
              ))}
            </div>
          )}

          {quickRoutes.length > 0 && (
            <div className="space-y-1.5">
              <p className="px-2 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
                Jump To
              </p>
              <div className="grid gap-1 sm:grid-cols-2">
                {quickRoutes.map((route) => {
                  const Icon = route.icon;
                  return (
                    <button
                      key={route.to}
                      type="button"
                      onClick={() => go(route.to)}
                      className="flex items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs font-medium text-foreground hover:bg-muted transition-colors"
                    >
                      <Icon className="h-3.5 w-3.5 text-muted-foreground" />
                      <span className="truncate">{route.label}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {(projectsLoading || issuesLoading) && (
            <p className="px-2 text-xs text-muted-foreground">Searching workspace...</p>
          )}

          {!projectsLoading &&
            !issuesLoading &&
            filteredProjects.length === 0 &&
            filteredIssues.length === 0 &&
            quickRoutes.length === 0 && (
              <p className="py-6 text-center text-xs text-muted-foreground">
                No matching projects, issues, or routes for "{query}".
              </p>
            )}
        </div>
      </div>
    </Dialog>
  );
}
