import { FormEvent, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight,
  BarChart3,
  Bell,
  Building2,
  CheckSquare,
  FolderKanban,
  FolderPlus,
  Kanban,
  Plus,
  Shield,
} from "lucide-react";
import { Link } from "react-router-dom";
import { IssuePriorityBadge, IssueStatusBadge, IssueTypeBadge } from "@/components/common/IssueBadges";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, PageHeader, StatCard } from "@/components/ui/feedback";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/features/auth/AuthContext";
import { useNotificationCenter } from "@/features/notifications/NotificationCenterContext";
import { formatNotificationTime } from "@/features/notifications/notificationMeta";
import { ApiRequestError } from "@/services/api-client";
import { stage3Api } from "@/services/stage3-api";
import { taskflowApi } from "@/services/taskflow-api";

export function OrganizationOverviewPage() {
  const {
    user,
    organizations,
    activeOrgId,
    activeRole,
    isSuperAdmin,
    hasOrgPermission,
    refreshSessionData,
  } = useAuth();
  const queryClient = useQueryClient();
  const notifCenter = useNotificationCenter();

  const activeOrg = organizations.find((o) => o.id === activeOrgId) ?? null;

  const [orgName, setOrgName] = useState("");
  const [orgSlug, setOrgSlug] = useState("");
  const [orgDesc, setOrgDesc] = useState("");
  const [orgErr, setOrgErr] = useState<string | null>(null);

  const [projKey, setProjKey] = useState("");
  const [projName, setProjName] = useState("");
  const [projErr, setProjErr] = useState<string | null>(null);

  const { data: projects = [], isLoading: projectsLoading } = useQuery({
    queryKey: ["org-projects", activeOrgId],
    queryFn: () => taskflowApi.listOrgProjects(activeOrgId!),
    enabled: Boolean(activeOrgId),
  });

  const { data: assignedIssues = [], isLoading: assignedLoading } = useQuery({
    queryKey: ["overview-my-issues"],
    queryFn: async () => {
      try {
        const res = await stage3Api.listMyIssues("assigned");
        return Array.isArray(res) ? res : [];
      } catch {
        return [];
      }
    },
    enabled: Boolean(user),
    retry: false,
  });

  const issueBreakdown = useMemo(() => {
    const open = assignedIssues.filter((i) => i.status === "OPEN").length;
    const inProgress = assignedIssues.filter((i) => i.status === "IN_PROGRESS").length;
    const highPriority = assignedIssues.filter(
      (i) => i.priority === "HIGH" || i.priority === "HIGHEST",
    ).length;
    return { open, inProgress, highPriority };
  }, [assignedIssues]);

  const createOrgMutation = useMutation({
    mutationFn: () =>
      taskflowApi.createOrganization({
        name: orgName.trim(),
        slug: orgSlug.trim().toLowerCase(),
        description: orgDesc.trim() || undefined,
      }),
    onSuccess: async () => {
      setOrgName("");
      setOrgSlug("");
      setOrgDesc("");
      setOrgErr(null);
      await refreshSessionData();
    },
    onError: (err) => {
      setOrgErr(err instanceof ApiRequestError ? err.message : "Failed to create organization.");
    },
  });

  const createProjectMutation = useMutation({
    mutationFn: () =>
      taskflowApi.createProject(activeOrgId!, {
        key: projKey.trim().toUpperCase(),
        name: projName.trim(),
      }),
    onSuccess: () => {
      setProjKey("");
      setProjName("");
      setProjErr(null);
      queryClient.invalidateQueries({ queryKey: ["org-projects", activeOrgId] });
    },
    onError: (err) => {
      setProjErr(err instanceof ApiRequestError ? err.message : "Failed to create project.");
    },
  });

  function handleCreateOrg(e: FormEvent) {
    e.preventDefault();
    setOrgErr(null);
    createOrgMutation.mutate();
  }

  function handleCreateProject(e: FormEvent) {
    e.preventDefault();
    setProjErr(null);
    createProjectMutation.mutate();
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Organization Overview"
        description={
          user
            ? `Welcome back, ${user.full_name.split(" ")[0]}. Multi-tenant workspace secured with PostgreSQL RLS and RBAC.`
            : "Multi-tenant workspace isolated with PostgreSQL Row-Level Security and RBAC."
        }
        meta={
          activeOrg && (
            <div className="flex items-center gap-2">
              <Badge variant={activeOrg.status === "ACTIVE" ? "success" : "destructive"}>
                {activeOrg.status}
              </Badge>
              <Badge variant="outline">{activeRole}</Badge>
            </div>
          )
        }
        actions={
          activeOrg && (
            <div className="flex flex-wrap gap-2">
              <Link to="/projects">
                <Button size="sm" variant="outline">
                  <FolderKanban className="h-3.5 w-3.5" />
                  Projects
                </Button>
              </Link>
              <Link to="/my-issues">
                <Button size="sm" variant="outline">
                  <CheckSquare className="h-3.5 w-3.5" />
                  My Issues
                </Button>
              </Link>
              {hasOrgPermission("org:view_reports") && (
                <Link to="/reports">
                  <Button size="sm">
                    <BarChart3 className="h-3.5 w-3.5" />
                    Analytics
                  </Button>
                </Link>
              )}
            </div>
          )
        }
      />

      {activeOrg ? (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatCard
              label="Active Projects"
              value={projectsLoading ? "—" : projects.length}
              hint={`In ${activeOrg.name}`}
              icon={<FolderKanban className="h-4 w-4" />}
              tone="primary"
            />
            <StatCard
              label="Assigned to Me"
              value={assignedLoading ? "—" : assignedIssues.length}
              hint={`${issueBreakdown.inProgress} in progress · ${issueBreakdown.open} open`}
              icon={<CheckSquare className="h-4 w-4" />}
              tone="default"
            />
            <StatCard
              label="High Priority Items"
              value={assignedLoading ? "—" : issueBreakdown.highPriority}
              hint="HIGH or HIGHEST priority"
              icon={<Kanban className="h-4 w-4" />}
              tone={issueBreakdown.highPriority > 0 ? "warning" : "success"}
            />
            <StatCard
              label="Unread Alerts"
              value={notifCenter.unreadCount}
              hint="Live workspace notifications"
              icon={<Bell className="h-4 w-4" />}
              tone={notifCenter.unreadCount > 0 ? "danger" : "default"}
            />
          </div>

          <div className="grid gap-6 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader className="flex flex-row items-center justify-between border-b border-border pb-3.5">
                <div>
                  <CardTitle className="flex items-center gap-2 text-base">
                    <Shield className="h-4 w-4 text-primary" />
                    Projects ({projects.length})
                  </CardTitle>
                  <CardDescription>
                    Jump straight to agile boards, issues, or project settings.
                  </CardDescription>
                </div>
                <Link to="/projects" className="text-xs font-medium text-primary hover:underline">
                  View all →
                </Link>
              </CardHeader>
              <CardContent className="space-y-4 pt-4">
                {projectsLoading ? (
                  <div className="space-y-2.5">
                    <Skeleton className="h-12 w-full" />
                    <Skeleton className="h-12 w-full" />
                  </div>
                ) : projects.length === 0 ? (
                  <EmptyState
                    title="No projects in this organization yet"
                    description="Create a project below or ask an administrator for access."
                  />
                ) : (
                  <ul className="space-y-2">
                    {projects.map((p) => (
                      <li
                        key={p.id}
                        className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-card px-3.5 py-2.5 text-sm transition-colors hover:bg-muted/40"
                      >
                        <div className="min-w-0">
                          <Link
                            to={`/projects/${p.id}`}
                            className="flex items-center gap-2 font-medium text-foreground hover:text-primary"
                          >
                            <span className="rounded bg-primary/10 px-1.5 py-0.5 font-mono text-xs font-semibold text-primary">
                              {p.key}
                            </span>
                            <span className="truncate">{p.name}</span>
                          </Link>
                        </div>
                        <div className="flex items-center gap-2">
                          <Badge variant="secondary">{p.my_project_role ?? "MEMBER"}</Badge>
                          <Link to={`/projects/${p.id}/boards`}>
                            <Button size="xs" variant="outline">
                              Board
                            </Button>
                          </Link>
                          <Link to={`/projects/${p.id}/issues`}>
                            <Button size="xs" variant="ghost">
                              Issues
                              <ArrowRight className="h-3 w-3" />
                            </Button>
                          </Link>
                        </div>
                      </li>
                    ))}
                  </ul>
                )}

                {hasOrgPermission("org:create_project") && (
                  <form
                    onSubmit={handleCreateProject}
                    className="space-y-3 rounded-lg border border-border bg-muted/40 p-3.5"
                  >
                    <p className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wide text-muted-foreground">
                      <FolderPlus className="h-3.5 w-3.5 text-primary" />
                      Quick Create Project
                    </p>
                    {projErr && <p className="text-xs text-destructive">{projErr}</p>}
                    <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                      <Input
                        required
                        placeholder="KEY (e.g. CORE)"
                        value={projKey}
                        onChange={(e) => setProjKey(e.target.value.toUpperCase())}
                        maxLength={10}
                      />
                      <Input
                        required
                        placeholder="Project name"
                        className="sm:col-span-2"
                        value={projName}
                        onChange={(e) => setProjName(e.target.value)}
                      />
                    </div>
                    <Button type="submit" size="sm" loading={createProjectMutation.isPending}>
                      {createProjectMutation.isPending ? "Creating..." : "Create Project"}
                    </Button>
                  </form>
                )}
              </CardContent>
            </Card>

            <div className="space-y-6">
              <Card>
                <CardHeader className="border-b border-border pb-3">
                  <CardTitle className="flex items-center gap-2 text-base">
                    <Building2 className="h-4 w-4 text-primary" />
                    {activeOrg.name}
                  </CardTitle>
                  <CardDescription>Active workspace tenant details</CardDescription>
                </CardHeader>
                <CardContent className="space-y-2.5 pt-4 text-sm">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-muted-foreground">Slug</span>
                    <span className="font-mono text-xs text-foreground">{activeOrg.slug}</span>
                  </div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-muted-foreground">Organization ID</span>
                    <span className="truncate font-mono text-xs text-foreground max-w-[180px]">
                      {activeOrg.id}
                    </span>
                  </div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-muted-foreground">Description</span>
                    <span className="text-right text-xs text-foreground">
                      {activeOrg.description || "No description set"}
                    </span>
                  </div>
                </CardContent>
              </Card>

              <Card>
                <CardHeader className="flex flex-row items-center justify-between border-b border-border pb-3">
                  <CardTitle className="flex items-center gap-2 text-base">
                    <Bell className="h-4 w-4 text-primary" />
                    Recent Activity
                  </CardTitle>
                  <Link
                    to="/notifications"
                    className="text-xs font-medium text-primary hover:underline"
                  >
                    Inbox →
                  </Link>
                </CardHeader>
                <CardContent className="pt-3">
                  {notifCenter.recentNotifications.length === 0 ? (
                    <p className="py-4 text-center text-xs text-muted-foreground">
                      No recent workspace notifications.
                    </p>
                  ) : (
                    <div className="divide-y divide-border">
                      {notifCenter.recentNotifications.slice(0, 4).map((n) => (
                        <div key={n.id} className="py-2.5 text-xs">
                          <p className="truncate font-medium text-foreground">{n.title}</p>
                          <p className="mt-0.5 truncate text-muted-foreground">{n.body}</p>
                          <p className="mt-0.5 text-[11px] text-muted-foreground/80">
                            {formatNotificationTime(n.created_at)}
                          </p>
                        </div>
                      ))}
                    </div>
                  )}
                </CardContent>
              </Card>
            </div>
          </div>

          <Card>
            <CardHeader className="flex flex-row items-center justify-between border-b border-border pb-3.5">
              <div>
                <CardTitle className="text-base">Assigned to Me</CardTitle>
                <CardDescription>Issues currently awaiting your action across projects.</CardDescription>
              </div>
              <Link to="/my-issues" className="text-xs font-medium text-primary hover:underline">
                Open My Issues →
              </Link>
            </CardHeader>
            <CardContent className="pt-3">
              {assignedLoading ? (
                <div className="space-y-2 py-2">
                  <Skeleton className="h-10 w-full" />
                  <Skeleton className="h-10 w-full" />
                </div>
              ) : assignedIssues.length === 0 ? (
                <p className="py-6 text-center text-xs text-muted-foreground">
                  No open issues assigned to you right now.
                </p>
              ) : (
                <div className="divide-y divide-border">
                  {assignedIssues.slice(0, 6).map((iss) => (
                    <Link
                      key={iss.id}
                      to={`/projects/${iss.project_id}/issues/${iss.id}`}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-md px-2 py-2.5 text-sm hover:bg-muted/50 transition-colors"
                    >
                      <div className="flex min-w-0 items-center gap-2">
                        <span className="shrink-0 font-mono text-xs font-semibold text-primary">
                          {iss.issue_key}
                        </span>
                        <IssueTypeBadge type={iss.issue_type} />
                        <span className="truncate font-medium text-foreground">{iss.summary}</span>
                      </div>
                      <div className="flex shrink-0 items-center gap-2">
                        <span className="hidden text-xs text-muted-foreground sm:inline">
                          {iss.project_name}
                        </span>
                        <IssuePriorityBadge priority={iss.priority} />
                        <IssueStatusBadge status={iss.status} />
                      </div>
                    </Link>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>
        </>
      ) : (
        <EmptyState
          title="No organization workspace active"
          description="You do not belong to an organization yet. Ask an administrator for an invitation or create one if you hold Super Admin privileges."
        />
      )}

      {isSuperAdmin && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Plus className="h-4 w-4 text-primary" />
              Create Organization (Super Admin Only)
            </CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleCreateOrg} className="grid gap-3 md:grid-cols-3">
              {orgErr && <p className="md:col-span-3 text-sm text-destructive">{orgErr}</p>}
              <Input
                required
                placeholder="Organization Name"
                value={orgName}
                onChange={(e) => setOrgName(e.target.value)}
              />
              <Input
                required
                placeholder="slug (e.g. acme-eng)"
                value={orgSlug}
                onChange={(e) => setOrgSlug(e.target.value)}
              />
              <Input
                placeholder="Description (optional)"
                value={orgDesc}
                onChange={(e) => setOrgDesc(e.target.value)}
              />
              <div className="md:col-span-3">
                <Button type="submit" loading={createOrgMutation.isPending}>
                  {createOrgMutation.isPending ? "Creating organization..." : "Create Organization"}
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      )}
    </div>
  );
}
