import { FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  FolderKanban,
  LayoutDashboard,
  ListTodo,
  MailPlus,
  Plus,
  Search,
  Settings,
} from "lucide-react";
import { Link } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { ApiRequestError } from "@/services/api-client";
import { stage3Api } from "@/services/stage3-api";
import { taskflowApi } from "@/services/taskflow-api";

export function ProjectsPage() {
  const { activeOrgId, hasOrgPermission } = useAuth();
  const queryClient = useQueryClient();

  const [statusFilter, setStatusFilter] = useState<"ACTIVE" | "ARCHIVED" | "ALL">("ACTIVE");
  const [searchText, setSearchText] = useState("");
  const [showCreate, setShowCreate] = useState(false);

  const [newKey, setNewKey] = useState("");
  const [newName, setNewName] = useState("");
  const [newDesc, setNewDesc] = useState("");
  const [newCategory, setNewCategory] = useState("SOFTWARE");
  const [newVisibility, setNewVisibility] = useState("PRIVATE");
  const [newLeadId, setNewLeadId] = useState("");
  const [createError, setCreateError] = useState<string | null>(null);

  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteRole, setInviteRole] = useState("GUEST");
  const [issuedToken, setIssuedToken] = useState<string | null>(null);
  const [inviteError, setInviteError] = useState<string | null>(null);

  const canCreateProject = hasOrgPermission("org:create_project");
  const canViewDir = hasOrgPermission("org:view_directory");

  const { data: projects = [], isLoading, isError, error } = useQuery({
    queryKey: ["org-projects", activeOrgId, statusFilter, searchText],
    queryFn: () =>
      stage3Api.listOrgProjects(activeOrgId!, {
        status: statusFilter,
        q: searchText.trim() || undefined,
      }),
    enabled: Boolean(activeOrgId),
  });

  const { data: orgMembersPage } = useQuery({
    queryKey: ["org-members-for-projects", activeOrgId],
    queryFn: () => taskflowApi.listOrgMembers(activeOrgId!, { page: 1 }),
    enabled: Boolean(activeOrgId && canCreateProject && canViewDir),
  });

  const activeProject = projects.find((p) => p.id === selectedProjectId) ?? projects[0] ?? null;

  const { data: projectMembers = [] } = useQuery({
    queryKey: ["project-members", activeOrgId, activeProject?.id],
    queryFn: () => taskflowApi.listProjectMembers(activeOrgId!, activeProject!.id),
    enabled: Boolean(
      activeOrgId &&
        activeProject &&
        activeProject.my_permissions.includes("project:view_internal_comments"),
    ),
  });

  const createProjectMutation = useMutation({
    mutationFn: () =>
      stage3Api.createProject(activeOrgId!, {
        key: newKey.trim().toUpperCase(),
        name: newName.trim(),
        description: newDesc.trim() || undefined,
        category: newCategory,
        visibility: newVisibility,
        lead_id: newLeadId || null,
      }),
    onSuccess: (created) => {
      setNewKey("");
      setNewName("");
      setNewDesc("");
      setNewLeadId("");
      setCreateError(null);
      setShowCreate(false);
      setSelectedProjectId(created.id);
      queryClient.invalidateQueries({ queryKey: ["org-projects", activeOrgId] });
    },
    onError: (err) => {
      setCreateError(err instanceof ApiRequestError ? err.message : "Failed to create project.");
    },
  });

  const inviteMutation = useMutation({
    mutationFn: () =>
      taskflowApi.createProjectInvitation(activeOrgId!, activeProject!.id, {
        email: inviteEmail.trim(),
        role: inviteRole,
      }),
    onSuccess: (res) => {
      setInviteEmail("");
      setInviteError(null);
      setIssuedToken(res.invitation_token ?? null);
      queryClient.invalidateQueries({ queryKey: ["project-members", activeOrgId, activeProject?.id] });
    },
    onError: (err) => {
      setInviteError(err instanceof ApiRequestError ? err.message : "Invitation failed.");
    },
  });

  if (!activeOrgId) {
    return <p className="text-sm text-muted-foreground">Select an organization first.</p>;
  }

  function handleCreateProject(e: FormEvent) {
    e.preventDefault();
    createProjectMutation.mutate();
  }

  function handleInvite(e: FormEvent) {
    e.preventDefault();
    if (!activeProject) return;
    inviteMutation.mutate();
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Projects</h1>
          <p className="text-sm text-muted-foreground">
            Manage software & delivery projects, issues, permissions, and project settings.
          </p>
        </div>
        {canCreateProject && (
          <Button type="button" onClick={() => setShowCreate((v) => !v)}>
            <Plus className="h-4 w-4" />
            New Project
          </Button>
        )}
      </div>

      {showCreate && canCreateProject && (
        <Card className="border-primary/30 bg-white">
          <CardHeader>
            <CardTitle className="text-base">Create Project</CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleCreateProject} className="grid gap-3 sm:grid-cols-3">
              {createError && (
                <p className="sm:col-span-3 rounded border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
                  {createError}
                </p>
              )}
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">Project Key *</label>
                <Input
                  required
                  placeholder="ENG"
                  maxLength={10}
                  value={newKey}
                  onChange={(e) => setNewKey(e.target.value.toUpperCase())}
                />
              </div>
              <div className="sm:col-span-2">
                <label className="mb-1 block text-xs font-medium text-slate-700">Project Name *</label>
                <Input
                  required
                  placeholder="Core Platform Engineering"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">Category</label>
                <select
                  aria-label="Category"
                  value={newCategory}
                  onChange={(e) => setNewCategory(e.target.value)}
                  className="h-9 w-full rounded-md border border-input bg-background px-2.5 text-sm"
                >
                  <option value="SOFTWARE">SOFTWARE</option>
                  <option value="OPERATIONS">OPERATIONS</option>
                  <option value="CLIENT_DELIVERY">CLIENT_DELIVERY</option>
                  <option value="MARKETING">MARKETING</option>
                  <option value="GENERAL">GENERAL</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">Visibility</label>
                <select
                  aria-label="Visibility"
                  value={newVisibility}
                  onChange={(e) => setNewVisibility(e.target.value)}
                  className="h-9 w-full rounded-md border border-input bg-background px-2.5 text-sm"
                >
                  <option value="PRIVATE">PRIVATE (Explicit Members)</option>
                  <option value="ORGANIZATION">ORGANIZATION (Members Read-Only)</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">Project Lead</label>
                <select
                  aria-label="Project Lead"
                  value={newLeadId}
                  onChange={(e) => setNewLeadId(e.target.value)}
                  className="h-9 w-full rounded-md border border-input bg-background px-2.5 text-sm"
                >
                  <option value="">Creator (Default)</option>
                  {(orgMembersPage?.items ?? [])
                    .filter((m) => m.role !== "GUEST" && m.status === "ACTIVE")
                    .map((m) => (
                      <option key={m.user_id} value={m.user_id}>
                        {m.full_name} ({m.role})
                      </option>
                    ))}
                </select>
              </div>
              <div className="sm:col-span-3">
                <label className="mb-1 block text-xs font-medium text-slate-700">Description</label>
                <Input
                  placeholder="Scope and objectives for this workspace"
                  value={newDesc}
                  onChange={(e) => setNewDesc(e.target.value)}
                />
              </div>
              <div className="flex gap-2 sm:col-span-3">
                <Button type="submit" disabled={createProjectMutation.isPending}>
                  {createProjectMutation.isPending ? "Creating..." : "Create Project"}
                </Button>
                <Button type="button" variant="outline" onClick={() => setShowCreate(false)}>
                  Cancel
                </Button>
              </div>
            </form>
          </CardContent>
        </Card>
      )}

      <div className="flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[220px] max-w-sm">
          <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-muted-foreground" />
          <Input
            placeholder="Filter by key or project name..."
            className="pl-8"
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
          />
        </div>
        <select
          aria-label="Filter projects by status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value as "ACTIVE" | "ARCHIVED" | "ALL")}
          className="h-9 rounded-md border border-input bg-background px-2.5 text-sm"
        >
          <option value="ACTIVE">Active Projects</option>
          <option value="ARCHIVED">Archived Projects</option>
          <option value="ALL">All Projects</option>
        </select>
      </div>

      {isLoading ? (
        <p className="text-sm text-muted-foreground">Loading projects...</p>
      ) : isError ? (
        <Card>
          <CardContent className="py-6 text-sm text-rose-700">
            {error instanceof Error ? error.message : "Failed to load projects."}
          </CardContent>
        </Card>
      ) : projects.length === 0 ? (
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            {canCreateProject
              ? "No matching projects found. Click 'New Project' to create one."
              : "No projects have been assigned to your account yet."}
          </CardContent>
        </Card>
      ) : (
        <div className="grid gap-6 md:grid-cols-3">
          <div className="space-y-2">
            {projects.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => setSelectedProjectId(p.id)}
                className={`w-full rounded-lg border p-3 text-left transition-colors ${
                  activeProject?.id === p.id
                    ? "border-primary bg-primary/5"
                    : "border-border bg-white hover:bg-slate-50"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-xs font-semibold text-primary">{p.key}</span>
                  <div className="flex items-center gap-1">
                    {p.is_archived && <Badge variant="destructive">ARCHIVED</Badge>}
                    <Badge variant="outline">{p.my_project_role}</Badge>
                  </div>
                </div>
                <p className="mt-1 font-medium text-slate-900">{p.name}</p>
                <p className="mt-0.5 text-xs text-muted-foreground">
                  {p.category ?? "SOFTWARE"} · {p.visibility ?? "PRIVATE"}
                </p>
              </button>
            ))}
          </div>

          {activeProject && (
            <div className="space-y-6 md:col-span-2">
              <Card>
                <CardHeader>
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <CardTitle className="flex items-center gap-2">
                      <FolderKanban className="h-4 w-4 text-primary" />
                      {activeProject.key} — {activeProject.name}
                    </CardTitle>
                    <div className="flex flex-wrap gap-2">
                      <Link to={`/projects/${activeProject.id}`}>
                        <Button size="sm" variant="outline">
                          <LayoutDashboard className="h-3.5 w-3.5" />
                          Overview
                        </Button>
                      </Link>
                      <Link to={`/projects/${activeProject.id}/issues`}>
                        <Button size="sm">
                          <ListTodo className="h-3.5 w-3.5" />
                          Issues
                        </Button>
                      </Link>
                      {(activeProject.my_permissions.includes("project:edit_settings") ||
                        activeProject.my_permissions.includes("project:manage_members") ||
                        activeProject.my_permissions.includes("project:manage_custom_fields")) && (
                        <Link to={`/projects/${activeProject.id}/settings`}>
                          <Button size="sm" variant="outline">
                            <Settings className="h-3.5 w-3.5" />
                            Settings
                          </Button>
                        </Link>
                      )}
                    </div>
                  </div>
                </CardHeader>
                <CardContent className="space-y-3 text-sm">
                  {activeProject.description && (
                    <p className="text-slate-600">{activeProject.description}</p>
                  )}
                  <div className="flex flex-wrap gap-4 text-xs text-muted-foreground">
                    <span>Lead: {activeProject.lead_name ?? "Unassigned"}</span>
                    <span>Issues created: {activeProject.next_issue_number ?? 0}</span>
                    <span>Visibility: {activeProject.visibility ?? "PRIVATE"}</span>
                  </div>
                  <div>
                    <p className="mb-1.5 text-xs font-semibold uppercase text-muted-foreground">
                      Effective Project Permissions
                    </p>
                    <div className="flex flex-wrap gap-1.5">
                      {activeProject.my_permissions.map((perm) => (
                        <Badge key={perm} variant="secondary">
                          {perm}
                        </Badge>
                      ))}
                    </div>
                  </div>
                  <div className="border-t pt-3">
                    <p className="mb-2 text-xs font-semibold uppercase text-muted-foreground">
                      Project Members ({projectMembers.length})
                    </p>
                    <div className="space-y-1.5">
                      {projectMembers.map((pm) => (
                        <div
                          key={pm.id}
                          className="flex items-center justify-between rounded border px-3 py-1.5 text-xs"
                        >
                          <span>
                            {pm.full_name} ({pm.email})
                          </span>
                          <Badge variant={pm.role === "GUEST" ? "secondary" : "default"}>
                            {pm.role}
                          </Badge>
                        </div>
                      ))}
                    </div>
                  </div>
                </CardContent>
              </Card>

              {activeProject.my_permissions.includes("project:invite_guests") && (
                <Card>
                  <CardHeader>
                    <CardTitle className="flex items-center gap-2 text-base">
                      <MailPlus className="h-4 w-4 text-primary" />
                      Invite Collaborator / External Guest
                    </CardTitle>
                  </CardHeader>
                  <CardContent>
                    <form onSubmit={handleInvite} className="grid gap-3 sm:grid-cols-3">
                      {inviteError && (
                        <p className="sm:col-span-3 text-sm text-destructive">{inviteError}</p>
                      )}
                      {issuedToken && (
                        <div className="sm:col-span-3 rounded border border-emerald-200 bg-emerald-50 p-2 text-xs text-emerald-900">
                          Guest invitation link:{" "}
                          <Link
                            to={`/invitations/accept?type=project&token=${encodeURIComponent(issuedToken)}`}
                            className="font-mono font-semibold underline"
                          >
                            /invitations/accept?type=project&token={issuedToken}
                          </Link>
                        </div>
                      )}
                      <Input
                        type="email"
                        required
                        placeholder="client@partner.com"
                        className="sm:col-span-2"
                        value={inviteEmail}
                        onChange={(e) => setInviteEmail(e.target.value)}
                      />
                      <select
                        value={inviteRole}
                        onChange={(e) => setInviteRole(e.target.value)}
                        className="h-9 rounded-md border border-input bg-background px-2.5 text-sm"
                      >
                        <option value="GUEST">GUEST (External)</option>
                        <option value="VIEWER">VIEWER</option>
                        <option value="DEVELOPER">DEVELOPER</option>
                        <option value="PROJECT_LEAD">PROJECT_LEAD</option>
                      </select>
                      <div className="sm:col-span-3">
                        <Button type="submit" disabled={inviteMutation.isPending}>
                          {inviteMutation.isPending ? "Sending..." : "Send Project Invitation"}
                        </Button>
                      </div>
                    </form>
                  </CardContent>
                </Card>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
