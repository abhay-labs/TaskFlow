import { useEffect, useMemo, useState } from "react";
import { useMutation, useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  Clock,
  FolderKanban,
  Kanban,
  LayoutGrid,
  List,
  ListTodo,
  Lock,
  MoreHorizontal,
  Plus,
  RotateCcw,
  Settings,
  Users,
} from "lucide-react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { ProjectIconBadge } from "@/components/common/ProjectIconBadge";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Dropdown, DropdownItem } from "@/components/ui/dropdown-menu";
import {
  EmptyState,
  ErrorState,
  FilterBar,
  PageHeader,
} from "@/components/ui/feedback";
import { SearchInput } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { CardSkeleton } from "@/components/ui/skeleton";
import {
  DataTableContainer,
  Table,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useAuth } from "@/features/auth/AuthContext";
import { CreateProjectWizardModal } from "@/features/projects/CreateProjectWizardModal";
import { stage3Api } from "@/services/stage3-api";
import { stage4Api } from "@/services/stage4-api";
import { taskflowApi } from "@/services/taskflow-api";
import type { ProjectReadExtended, ProjectStatisticsRead } from "@/types/stage3";
import type { BoardRead } from "@/types/stage4";
import {
  formatCategoryLabel,
  formatProjectRoleLabel,
  formatRelativeTime,
  getRecentProjectIds,
  type ProjectMethodology,
} from "@/utils/projectMeta";

type ScopeTab = "ALL" | "MINE" | "RECENT" | "ACTIVE" | "ARCHIVED";

export function ProjectsPage() {
  const { user, activeOrgId, hasOrgPermission } = useAuth();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [scopeTab, setScopeTab] = useState<ScopeTab>("ALL");
  const [categoryFilter, setCategoryFilter] = useState<string>("");
  const [methodologyFilter, setMethodologyFilter] = useState<string>("");
  const [searchText, setSearchText] = useState("");
  const [sortBy, setSortBy] = useState<"updated" | "name" | "key">("updated");
  const [viewMode, setViewMode] = useState<"grid" | "list">("grid");
  const [wizardOpen, setWizardOpen] = useState(false);
  const [archiveTarget, setArchiveTarget] = useState<ProjectReadExtended | null>(null);

  const canCreateProject = hasOrgPermission("org:create_project");
  const canViewDir = hasOrgPermission("org:view_directory");

  useEffect(() => {
    if (searchParams.get("create") === "1" && canCreateProject) {
      setWizardOpen(true);
      const next = new URLSearchParams(searchParams);
      next.delete("create");
      setSearchParams(next, { replace: true });
    }
  }, [searchParams, canCreateProject, setSearchParams]);

  // Fetch ALL org projects accessible to user so scope tabs (Active / Archived / My Projects / Recent) stay instant & accurate
  const {
    data: projects = [],
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery({
    queryKey: ["org-projects", activeOrgId, "ALL"],
    queryFn: () => stage3Api.listOrgProjects(activeOrgId!, { status: "ALL" }),
    enabled: Boolean(activeOrgId),
  });

  const { data: orgMembersPage } = useQuery({
    queryKey: ["org-members-for-projects", activeOrgId],
    queryFn: () => taskflowApi.listOrgMembers(activeOrgId!, { page: 1 }),
    enabled: Boolean(activeOrgId && canCreateProject && canViewDir),
  });

  // Optional enrichment: per-project statistics & board methodology (gracefully omitted if unavailable/unmocked)
  const statsQueries = useQueries({
    queries: projects.map((p) => ({
      queryKey: ["project-statistics", activeOrgId, p.id],
      queryFn: async () => {
        if (typeof stage3Api?.getProjectStatistics !== "function") return null;
        try {
          return (await stage3Api.getProjectStatistics(activeOrgId!, p.id)) ?? null;
        } catch {
          return null;
        }
      },
      enabled: Boolean(activeOrgId && p.my_project_role !== null),
      retry: false,
      staleTime: 30_000,
    })),
  });

  const boardQueries = useQueries({
    queries: projects.map((p) => ({
      queryKey: ["project-boards", activeOrgId, p.id],
      queryFn: async () => {
        if (typeof stage4Api?.listBoards !== "function") return [] as BoardRead[];
        try {
          return (await stage4Api.listBoards(activeOrgId!, p.id)) ?? [];
        } catch {
          return [] as BoardRead[];
        }
      },
      enabled: Boolean(activeOrgId && p.my_project_role !== null),
      retry: false,
      staleTime: 30_000,
    })),
  });

  const statsMap = useMemo(() => {
    const map = new Map<string, ProjectStatisticsRead>();
    projects.forEach((p, idx) => {
      const data = statsQueries[idx]?.data;
      if (data) map.set(p.id, data);
    });
    return map;
  }, [projects, statsQueries]);

  const methodologyMap = useMemo(() => {
    const map = new Map<string, ProjectMethodology | null>();
    projects.forEach((p, idx) => {
      const boards = boardQueries[idx]?.data;
      if (!boards) {
        map.set(p.id, null);
        return;
      }
      if (boards.length === 0) {
        map.set(p.id, "GENERAL");
        return;
      }
      const defBoard = boards.find((b) => b.is_default) ?? boards[0];
      map.set(p.id, defBoard.board_type === "SCRUM" ? "SCRUM" : "KANBAN");
    });
    return map;
  }, [projects, boardQueries]);

  const hasBoardDetection = useMemo(
    () => Array.from(methodologyMap.values()).some((v) => v !== null),
    [methodologyMap],
  );

  const recentIds = useMemo(
    () => getRecentProjectIds(user?.id, activeOrgId),
    [user?.id, activeOrgId],
  );

  const archiveMutation = useMutation({
    mutationFn: (proj: ProjectReadExtended) =>
      proj.is_archived
        ? stage3Api.restoreProject(activeOrgId!, proj.id)
        : stage3Api.archiveProject(activeOrgId!, proj.id),
    onSuccess: () => {
      setArchiveTarget(null);
      queryClient.invalidateQueries({ queryKey: ["org-projects", activeOrgId] });
    },
    onError: () => {
      setArchiveTarget(null);
    },
  });

  const filteredProjects = useMemo(() => {
    const q = searchText.trim().toLowerCase();
    const filtered = projects.filter((p) => {
      if (scopeTab === "ACTIVE" && p.is_archived) return false;
      if (scopeTab === "ARCHIVED" && !p.is_archived) return false;
      if (scopeTab === "MINE" && !p.my_project_role) return false;
      if (scopeTab === "RECENT" && !recentIds.includes(p.id)) return false;

      if (categoryFilter && (p.category ?? "SOFTWARE") !== categoryFilter) return false;

      if (methodologyFilter) {
        const meth = methodologyMap.get(p.id) ?? "GENERAL";
        if (meth !== methodologyFilter) return false;
      }

      if (q) {
        const hay = `${p.key} ${p.name} ${p.description ?? ""} ${p.lead_name ?? ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });

    return [...filtered].sort((a, b) => {
      if (scopeTab === "RECENT") {
        return recentIds.indexOf(a.id) - recentIds.indexOf(b.id);
      }
      if (sortBy === "name") return a.name.localeCompare(b.name);
      if (sortBy === "key") return a.key.localeCompare(b.key);
      return new Date(b.updated_at).getTime() - new Date(a.updated_at).getTime();
    });
  }, [
    projects,
    scopeTab,
    recentIds,
    categoryFilter,
    methodologyFilter,
    methodologyMap,
    searchText,
    sortBy,
  ]);

  const counts = useMemo(
    () => ({
      all: projects.length,
      mine: projects.filter((p) => Boolean(p.my_project_role)).length,
      recent: projects.filter((p) => recentIds.includes(p.id)).length,
      active: projects.filter((p) => !p.is_archived).length,
      archived: projects.filter((p) => p.is_archived).length,
    }),
    [projects, recentIds],
  );

  const hasActiveFilters = Boolean(
    searchText.trim() || categoryFilter || methodologyFilter || scopeTab !== "ALL",
  );

  function clearFilters() {
    setScopeTab("ALL");
    setCategoryFilter("");
    setMethodologyFilter("");
    setSearchText("");
  }

  if (!activeOrgId) {
    return (
      <EmptyState
        title="No organization selected"
        description="Choose an organization from the workspace switcher to browse projects."
      />
    );
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title="Projects"
        description="Manage and organize your organization's projects."
        actions={
          <div className="flex items-center gap-2">
            <div
              role="group"
              aria-label="Project directory layout"
              className="inline-flex rounded-lg border border-border bg-card p-0.5"
            >
              <Button
                type="button"
                size="xs"
                variant={viewMode === "grid" ? "subtle" : "ghost"}
                onClick={() => setViewMode("grid")}
                aria-pressed={viewMode === "grid"}
              >
                <LayoutGrid className="h-3.5 w-3.5" />
                Grid
              </Button>
              <Button
                type="button"
                size="xs"
                variant={viewMode === "list" ? "subtle" : "ghost"}
                onClick={() => setViewMode("list")}
                aria-pressed={viewMode === "list"}
              >
                <List className="h-3.5 w-3.5" />
                List
              </Button>
            </div>
            {canCreateProject && (
              <Button type="button" onClick={() => setWizardOpen(true)}>
                <Plus className="h-4 w-4" />
                New Project
              </Button>
            )}
          </div>
        }
      />

      {/* Scope Tabs */}
      <div className="flex flex-wrap items-center gap-1.5 border-b border-border pb-3">
        {(
          [
            { id: "ALL", label: "All Projects", count: counts.all },
            { id: "MINE", label: "My Projects", count: counts.mine },
            { id: "RECENT", label: "Recently Viewed", count: counts.recent },
            { id: "ACTIVE", label: "Active", count: counts.active },
            { id: "ARCHIVED", label: "Archived", count: counts.archived },
          ] as { id: ScopeTab; label: string; count: number }[]
        ).map((t) => {
          const selected = scopeTab === t.id;
          return (
            <button
              key={t.id}
              type="button"
              onClick={() => setScopeTab(t.id)}
              className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                selected
                  ? "bg-primary/10 text-primary dark:bg-primary/20 dark:text-indigo-300"
                  : "text-muted-foreground hover:bg-muted hover:text-foreground"
              }`}
            >
              <span>{t.label}</span>
              <span
                className={`rounded-full px-1.5 py-0 text-[10px] tabular-nums ${
                  selected
                    ? "bg-primary/15 text-primary dark:text-indigo-200"
                    : "bg-muted text-muted-foreground"
                }`}
              >
                {t.count}
              </span>
            </button>
          );
        })}
      </div>

      {/* Filter Bar */}
      <FilterBar>
        <SearchInput
          value={searchText}
          onValueChange={setSearchText}
          placeholder="Search projects by key, name, or lead..."
          containerClassName="min-w-[220px] flex-1 max-w-md"
        />
        <Select
          aria-label="Filter by category"
          value={categoryFilter}
          onChange={(e) => setCategoryFilter(e.target.value)}
          className="w-40"
        >
          <option value="">All Categories</option>
          <option value="SOFTWARE">Software</option>
          <option value="OPERATIONS">Operations</option>
          <option value="CLIENT_DELIVERY">Client Delivery</option>
          <option value="MARKETING">Marketing</option>
          <option value="GENERAL">General</option>
        </Select>
        {hasBoardDetection && (
          <Select
            aria-label="Filter by methodology"
            value={methodologyFilter}
            onChange={(e) => setMethodologyFilter(e.target.value)}
            className="w-40"
          >
            <option value="">All Methodologies</option>
            <option value="SCRUM">Scrum</option>
            <option value="KANBAN">Kanban</option>
            <option value="GENERAL">General</option>
          </Select>
        )}
        <Select
          aria-label="Sort projects"
          value={sortBy}
          onChange={(e) => setSortBy(e.target.value as "updated" | "name" | "key")}
          className="w-40"
        >
          <option value="updated">Last Updated</option>
          <option value="name">Name (A–Z)</option>
          <option value="key">Key (A–Z)</option>
        </Select>
      </FilterBar>

      {/* Main Content States */}
      {isLoading ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          <CardSkeleton count={6} />
        </div>
      ) : isError ? (
        <ErrorState
          message={error instanceof Error ? error.message : "Failed to load projects."}
          onRetry={() => void refetch()}
        />
      ) : projects.length === 0 ? (
        <EmptyState
          icon={<FolderKanban className="h-6 w-6 text-primary" />}
          title="No projects in this workspace yet"
          description={
            canCreateProject
              ? "Create your first project to set up boards, issue workflows, and team access."
              : "No projects have been assigned or shared with your account yet."
          }
          action={
            canCreateProject ? (
              <Button type="button" onClick={() => setWizardOpen(true)}>
                <Plus className="h-4 w-4" />
                Create Project
              </Button>
            ) : undefined
          }
        />
      ) : filteredProjects.length === 0 ? (
        <EmptyState
          title="No matching projects found"
          description="No projects matched your active search or filter criteria."
          action={
            hasActiveFilters ? (
              <Button type="button" variant="outline" onClick={clearFilters}>
                Clear Filters
              </Button>
            ) : undefined
          }
        />
      ) : viewMode === "grid" ? (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {filteredProjects.map((p) => {
            const stats = statsMap.get(p.id);
            const meth = methodologyMap.get(p.id);
            const perms = p.my_permissions ?? [];
            const canOpenSettings =
              perms.includes("project:edit_settings") ||
              perms.includes("project:manage_members") ||
              perms.includes("project:manage_labels") ||
              perms.includes("project:manage_components") ||
              perms.includes("project:manage_custom_fields");
            const canArchive = perms.includes("project:archive");
            const canViewPeople = perms.includes("project:view_internal_comments");
            const issueCount = stats ? stats.total_issues : p.next_issue_number ?? 0;

            return (
              <Card
                key={p.id}
                className="group flex flex-col justify-between transition-colors hover:border-primary/40"
              >
                <CardContent className="flex flex-1 flex-col gap-3.5 p-5">
                  {/* Card Top */}
                  <div className="flex items-start justify-between gap-2">
                    <Link
                      to={`/projects/${p.id}`}
                      className="flex min-w-0 items-start gap-3 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring rounded-md"
                    >
                      <ProjectIconBadge project={p} size="md" />
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="truncate text-sm font-semibold text-foreground group-hover:text-primary">
                            {p.name}
                          </span>
                        </div>
                        <div className="mt-0.5 flex flex-wrap items-center gap-1.5">
                          <span className="rounded bg-primary/10 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-primary">
                            {p.key}
                          </span>
                          <span className="text-[11px] text-muted-foreground">
                            {formatCategoryLabel(p.category)}
                          </span>
                          {meth && (
                            <Badge variant="outline" className="px-1.5 py-0 text-[10px]">
                              {meth}
                            </Badge>
                          )}
                        </div>
                      </div>
                    </Link>

                    <div className="flex shrink-0 items-center gap-1">
                      <Badge variant={p.is_archived ? "destructive" : "success"}>
                        {p.is_archived ? "Archived" : "Active"}
                      </Badge>
                      <Dropdown
                        trigger={({ toggle }) => (
                          <button
                            type="button"
                            onClick={toggle}
                            aria-label={`Actions for ${p.name}`}
                            className="inline-flex h-7 w-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                          >
                            <MoreHorizontal className="h-4 w-4" />
                          </button>
                        )}
                      >
                        {(close) => (
                          <div className="space-y-0.5 p-0.5">
                            <DropdownItem
                              onClick={() => {
                                close();
                                navigate(`/projects/${p.id}`);
                              }}
                            >
                              <FolderKanban className="h-3.5 w-3.5 text-muted-foreground" />
                              Open Workspace
                            </DropdownItem>
                            <DropdownItem
                              onClick={() => {
                                close();
                                navigate(`/projects/${p.id}/boards`);
                              }}
                            >
                              <Kanban className="h-3.5 w-3.5 text-muted-foreground" />
                              Board &amp; Backlog
                            </DropdownItem>
                            <DropdownItem
                              onClick={() => {
                                close();
                                navigate(`/projects/${p.id}/issues`);
                              }}
                            >
                              <ListTodo className="h-3.5 w-3.5 text-muted-foreground" />
                              Issues Navigator
                            </DropdownItem>
                            {canViewPeople && (
                              <DropdownItem
                                onClick={() => {
                                  close();
                                  navigate(`/projects/${p.id}/people`);
                                }}
                              >
                                <Users className="h-3.5 w-3.5 text-muted-foreground" />
                                People
                              </DropdownItem>
                            )}
                            {canOpenSettings && (
                              <DropdownItem
                                onClick={() => {
                                  close();
                                  navigate(`/projects/${p.id}/settings`);
                                }}
                              >
                                <Settings className="h-3.5 w-3.5 text-muted-foreground" />
                                Project Settings
                              </DropdownItem>
                            )}
                            {canArchive && (
                              <>
                                <div className="my-1 border-t border-border" />
                                <DropdownItem
                                  destructive={!p.is_archived}
                                  onClick={() => {
                                    close();
                                    setArchiveTarget(p);
                                  }}
                                >
                                  {p.is_archived ? (
                                    <RotateCcw className="h-3.5 w-3.5" />
                                  ) : (
                                    <Archive className="h-3.5 w-3.5" />
                                  )}
                                  {p.is_archived ? "Restore Project" : "Archive Project"}
                                </DropdownItem>
                              </>
                            )}
                          </div>
                        )}
                      </Dropdown>
                    </div>
                  </div>

                  {/* Description */}
                  <p className="line-clamp-2 min-h-[2.25rem] text-xs leading-relaxed text-muted-foreground">
                    {p.description || "No project description provided."}
                  </p>

                  {/* Lead & Visibility */}
                  <div className="flex items-center justify-between gap-2 text-xs">
                    <div className="flex min-w-0 items-center gap-2">
                      <Avatar name={p.lead_name || "Unassigned"} size="xs" />
                      <span className="truncate text-muted-foreground">
                        Lead:{" "}
                        <span className="font-medium text-foreground">
                          {p.lead_name || "Unassigned"}
                        </span>
                      </span>
                    </div>
                    <span
                      className="inline-flex shrink-0 items-center gap-1 text-[11px] text-muted-foreground"
                      title={`Visibility: ${p.visibility ?? "PRIVATE"}`}
                    >
                      <Lock className="h-3 w-3" />
                      {p.visibility === "ORGANIZATION" ? "Org" : "Private"}
                    </span>
                  </div>

                  {/* Metrics Footer */}
                  <div className="mt-auto flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3 text-[11px] text-muted-foreground">
                    <div className="flex items-center gap-3 tabular-nums">
                      <span className="inline-flex items-center gap-1">
                        <ListTodo className="h-3.5 w-3.5" />
                        {issueCount} {issueCount === 1 ? "issue" : "issues"}
                      </span>
                      {stats && (
                        <span className="inline-flex items-center gap-1">
                          <Users className="h-3.5 w-3.5" />
                          {stats.member_count}
                        </span>
                      )}
                      <span
                        className="inline-flex items-center gap-1"
                        title={new Date(p.updated_at).toLocaleString()}
                      >
                        <Clock className="h-3.5 w-3.5" />
                        {formatRelativeTime(p.updated_at)}
                      </span>
                    </div>
                    {p.my_project_role && (
                      <Badge variant="outline" className="text-[10px]">
                        {formatProjectRoleLabel(p.my_project_role)}
                      </Badge>
                    )}
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
      ) : (
        <DataTableContainer>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Project</TableHead>
                <TableHead>Key</TableHead>
                <TableHead>Type</TableHead>
                <TableHead>Lead</TableHead>
                <TableHead>Issues</TableHead>
                <TableHead>Members</TableHead>
                <TableHead>Status</TableHead>
                <TableHead>Updated</TableHead>
                <TableHead className="text-right">Actions</TableHead>
              </TableRow>
            </TableHeader>
            <tbody>
              {filteredProjects.map((p) => {
                const stats = statsMap.get(p.id);
                const meth = methodologyMap.get(p.id);
                const perms = p.my_permissions ?? [];
                const canOpenSettings =
                  perms.includes("project:edit_settings") ||
                  perms.includes("project:manage_members") ||
                  perms.includes("project:manage_custom_fields");
                const issueCount = stats ? stats.total_issues : p.next_issue_number ?? 0;

                return (
                  <TableRow key={p.id}>
                    <TableCell>
                      <Link
                        to={`/projects/${p.id}`}
                        className="flex items-center gap-2.5 font-medium text-foreground hover:text-primary"
                      >
                        <ProjectIconBadge project={p} size="sm" />
                        <div className="min-w-0">
                          <p className="truncate font-semibold">{p.name}</p>
                          {p.description && (
                            <p className="max-w-[260px] truncate text-[11px] text-muted-foreground">
                              {p.description}
                            </p>
                          )}
                        </div>
                      </Link>
                    </TableCell>
                    <TableCell>
                      <span className="rounded bg-primary/10 px-2 py-0.5 font-mono text-xs font-semibold text-primary">
                        {p.key}
                      </span>
                    </TableCell>
                    <TableCell className="text-xs text-muted-foreground">
                      <div className="flex flex-wrap items-center gap-1">
                        <span>{formatCategoryLabel(p.category)}</span>
                        {meth && (
                          <Badge variant="outline" className="text-[10px]">
                            {meth}
                          </Badge>
                        )}
                      </div>
                    </TableCell>
                    <TableCell>
                      <div className="flex items-center gap-2 text-xs">
                        <Avatar name={p.lead_name || "Unassigned"} size="xs" />
                        <span className="text-foreground">{p.lead_name || "Unassigned"}</span>
                      </div>
                    </TableCell>
                    <TableCell className="text-xs tabular-nums">{issueCount}</TableCell>
                    <TableCell className="text-xs tabular-nums">
                      {stats ? stats.member_count : "—"}
                    </TableCell>
                    <TableCell>
                      <Badge variant={p.is_archived ? "destructive" : "success"}>
                        {p.is_archived ? "Archived" : "Active"}
                      </Badge>
                    </TableCell>
                    <TableCell
                      className="text-xs text-muted-foreground"
                      title={new Date(p.updated_at).toLocaleString()}
                    >
                      {formatRelativeTime(p.updated_at)}
                    </TableCell>
                    <TableCell className="text-right">
                      <div className="flex justify-end gap-1.5">
                        <Link to={`/projects/${p.id}/boards`}>
                          <Button size="xs" variant="outline">
                            Board
                          </Button>
                        </Link>
                        <Link to={`/projects/${p.id}/issues`}>
                          <Button size="xs">Issues</Button>
                        </Link>
                        {canOpenSettings && (
                          <Link to={`/projects/${p.id}/settings`}>
                            <Button size="xs" variant="ghost" aria-label={`Settings for ${p.name}`}>
                              <Settings className="h-3.5 w-3.5" />
                            </Button>
                          </Link>
                        )}
                      </div>
                    </TableCell>
                  </TableRow>
                );
              })}
            </tbody>
          </Table>
        </DataTableContainer>
      )}

      {canCreateProject && (
        <CreateProjectWizardModal
          open={wizardOpen}
          orgId={activeOrgId}
          existingProjects={projects}
          orgMembers={orgMembersPage?.items ?? []}
          onClose={() => setWizardOpen(false)}
          onCreated={(created) => {
            setWizardOpen(false);
            navigate(`/projects/${created.id}`);
          }}
        />
      )}

      <ConfirmDialog
        open={Boolean(archiveTarget)}
        title={archiveTarget?.is_archived ? "Restore Project" : "Archive Project"}
        description={
          archiveTarget?.is_archived
            ? `Restoring "${archiveTarget?.name}" makes issues, boards, and workflows editable again.`
            : `Archiving "${archiveTarget?.name}" puts the project into read-only mode. Existing issues and history remain preserved.`
        }
        confirmLabel={archiveTarget?.is_archived ? "Restore Project" : "Archive Project"}
        destructive={!archiveTarget?.is_archived}
        loading={archiveMutation.isPending}
        onCancel={() => setArchiveTarget(null)}
        onConfirm={() => {
          if (archiveTarget) archiveMutation.mutate(archiveTarget);
        }}
      />
    </div>
  );
}
