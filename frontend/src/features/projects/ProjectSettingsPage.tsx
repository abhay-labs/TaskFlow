import { FormEvent, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  Bell,
  Component,
  GitMerge,
  Layers,
  ListChecks,
  Lock,
  Plus,
  RotateCcw,
  Settings,
  ShieldCheck,
  SlidersHorizontal,
  Tag,
  Trash2,
  Users,
} from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { IssueTypeBadge } from "@/components/common/IssueBadges";
import { ProjectIconBadge } from "@/components/common/ProjectIconBadge";
import { Avatar } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState, PageHeader } from "@/components/ui/feedback";
import { Input, Textarea } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { CardSkeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/features/auth/AuthContext";
import { ApiRequestError } from "@/services/api-client";
import { stage3Api } from "@/services/stage3-api";
import { taskflowApi } from "@/services/taskflow-api";
import type { CustomFieldType } from "@/types/stage3";
import {
  PROJECT_ICON_OPTIONS,
  resolveProjectIconOption,
  saveProjectIcon,
  type ProjectIconKey,
} from "@/utils/projectMeta";

type SettingsSection =
  | "general"
  | "people"
  | "permissions"
  | "issue-types"
  | "labels"
  | "components"
  | "custom-fields"
  | "workflows"
  | "notifications"
  | "archive";

const PROJECT_ROLE_MATRIX = [
  {
    role: "PROJECT_ADMIN",
    title: "Project Admin",
    summary:
      "Full control over project settings, key (before issues exist), archiving, members, boards, sprints, and workflows.",
  },
  {
    role: "PROJECT_LEAD",
    title: "Project Lead",
    summary:
      "Manage sprints, boards, labels, components, custom fields, guests, and issue transitions; cannot archive project or modify key.",
  },
  {
    role: "DEVELOPER",
    title: "Developer",
    summary:
      "Create, edit, move, and assign issues; comment internally/externally; view and export project reports.",
  },
  {
    role: "VIEWER",
    title: "Viewer",
    summary:
      "Read-only access to internal comments, issues, boards, and reports; cannot mutate issues or settings.",
  },
  {
    role: "GUEST",
    title: "External Guest",
    summary:
      "Strictly scoped to assigned project: create issues and EXTERNAL comments only; blocked from internal comments, directory, and admin.",
  },
];

export function ProjectSettingsPage() {
  const { projectId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const { activeOrgId, hasOrgPermission } = useAuth();
  const orgId = searchParams.get("org") || activeOrgId;
  const queryClient = useQueryClient();

  const [section, setSection] = useState<SettingsSection>("general");
  const [banner, setBanner] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [confirmArchiveOpen, setConfirmArchiveOpen] = useState(false);

  const { data: project, isLoading } = useQuery({
    queryKey: ["project-detail", orgId, projectId],
    queryFn: () => stage3Api.getProject(orgId!, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const perms = new Set(project?.my_permissions ?? []);
  const canEditSettings = perms.has("project:edit_settings");
  const canAdminProject = perms.has("project:administer");
  const canArchiveProject = perms.has("project:archive");
  const canManageMembers = perms.has("project:manage_members");
  const canManageLabels = perms.has("project:manage_labels");
  const canManageComponents = perms.has("project:manage_components");
  const canManageCF = perms.has("project:manage_custom_fields");

  const [name, setName] = useState("");
  const [key, setKey] = useState("");
  const [description, setDescription] = useState("");
  const [category, setCategory] = useState("SOFTWARE");
  const [visibility, setVisibility] = useState("PRIVATE");
  const [leadId, setLeadId] = useState("");
  const [startDate, setStartDate] = useState("");
  const [targetDate, setTargetDate] = useState("");
  const [iconKey, setIconKey] = useState<ProjectIconKey>("layers");

  useEffect(() => {
    if (project) {
      setName(project.name);
      setKey(project.key);
      setDescription(project.description || "");
      setCategory(project.category || "SOFTWARE");
      setVisibility(project.visibility || "PRIVATE");
      setLeadId(project.lead_id || "");
      setStartDate(project.start_date || "");
      setTargetDate(project.target_date || "");
      setIconKey(resolveProjectIconOption(project).key);
    }
  }, [project]);

  const { data: orgMembersPage } = useQuery({
    queryKey: ["org-members-settings", orgId],
    queryFn: () => taskflowApi.listOrgMembers(orgId!, { page: 1 }),
    enabled: Boolean(orgId && hasOrgPermission("org:view_directory")),
  });

  const { data: members = [] } = useQuery({
    queryKey: ["project-members", orgId, projectId],
    queryFn: () => taskflowApi.listProjectMembers(orgId!, projectId),
    enabled: Boolean(orgId && projectId && perms.has("project:view_internal_comments")),
  });

  const { data: labels = [] } = useQuery({
    queryKey: ["project-labels", orgId, projectId],
    queryFn: () => stage3Api.listLabels(orgId!, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const { data: components = [] } = useQuery({
    queryKey: ["project-components", orgId, projectId],
    queryFn: () => stage3Api.listComponents(orgId!, projectId, true),
    enabled: Boolean(orgId && projectId),
  });

  const { data: customFields = [] } = useQuery({
    queryKey: ["project-custom-fields", orgId, projectId],
    queryFn: () => stage3Api.listCustomFields(orgId!, projectId, true),
    enabled: Boolean(orgId && projectId),
  });

  const [addUserId, setAddUserId] = useState("");
  const [addRole, setAddRole] = useState("DEVELOPER");
  const [labelName, setLabelName] = useState("");
  const [labelColor, setLabelColor] = useState("#4F46E5");
  const [compName, setCompName] = useState("");
  const [compDesc, setCompDesc] = useState("");
  const [compLeadId, setCompLeadId] = useState("");
  const [cfName, setCfName] = useState("");
  const [cfKey, setCfKey] = useState("");
  const [cfType, setCfType] = useState<CustomFieldType>("TEXT");
  const [cfRequired, setCfRequired] = useState(false);
  const [cfOptions, setCfOptions] = useState("");

  const notifyOk = (text: string) => setBanner({ kind: "ok", text });
  const notifyErr = (err: unknown) =>
    setBanner({
      kind: "err",
      text: err instanceof ApiRequestError ? err.message : "Operation failed.",
    });

  const saveGeneralMut = useMutation({
    mutationFn: () => {
      if (project) saveProjectIcon(project.id, iconKey);
      return stage3Api.updateProject(orgId!, projectId, {
        ...(canAdminProject && (project?.next_issue_number ?? 0) === 0
          ? { key: key.trim().toUpperCase() }
          : {}),
        name: name.trim(),
        description: description.trim() || null,
        category,
        visibility,
        lead_id: leadId || null,
        start_date: startDate || null,
        target_date: targetDate || null,
      });
    },
    onSuccess: () => {
      notifyOk("Project settings saved.");
      queryClient.invalidateQueries({ queryKey: ["project-detail", orgId, projectId] });
      queryClient.invalidateQueries({ queryKey: ["org-projects", orgId] });
    },
    onError: notifyErr,
  });

  const archiveMut = useMutation({
    mutationFn: () =>
      project?.is_archived
        ? stage3Api.restoreProject(orgId!, projectId)
        : stage3Api.archiveProject(orgId!, projectId),
    onSuccess: (res) => {
      setConfirmArchiveOpen(false);
      notifyOk(res.is_archived ? "Project archived." : "Project restored.");
      queryClient.invalidateQueries({ queryKey: ["project-detail", orgId, projectId] });
      queryClient.invalidateQueries({ queryKey: ["org-projects", orgId] });
    },
    onError: (err) => {
      setConfirmArchiveOpen(false);
      notifyErr(err);
    },
  });

  const addMemberMut = useMutation({
    mutationFn: () =>
      taskflowApi.addProjectMember(orgId!, projectId, { user_id: addUserId, role: addRole }),
    onSuccess: () => {
      setAddUserId("");
      notifyOk("Project member added.");
      queryClient.invalidateQueries({ queryKey: ["project-members", orgId, projectId] });
    },
    onError: notifyErr,
  });

  const updateMemberMut = useMutation({
    mutationFn: ({ id, role }: { id: string; role: string }) =>
      stage3Api.updateProjectMember(orgId!, projectId, id, role),
    onSuccess: () => {
      notifyOk("Member role updated.");
      queryClient.invalidateQueries({ queryKey: ["project-members", orgId, projectId] });
    },
    onError: notifyErr,
  });

  const removeMemberMut = useMutation({
    mutationFn: (id: string) => stage3Api.removeProjectMember(orgId!, projectId, id),
    onSuccess: () => {
      notifyOk("Member removed.");
      queryClient.invalidateQueries({ queryKey: ["project-members", orgId, projectId] });
    },
    onError: notifyErr,
  });

  const createLabelMut = useMutation({
    mutationFn: () =>
      stage3Api.createLabel(orgId!, projectId, { name: labelName.trim(), color: labelColor }),
    onSuccess: () => {
      setLabelName("");
      notifyOk("Label created.");
      queryClient.invalidateQueries({ queryKey: ["project-labels", orgId, projectId] });
    },
    onError: notifyErr,
  });

  const deleteLabelMut = useMutation({
    mutationFn: (id: string) => stage3Api.deleteLabel(orgId!, projectId, id),
    onSuccess: () => {
      notifyOk("Label deleted.");
      queryClient.invalidateQueries({ queryKey: ["project-labels", orgId, projectId] });
    },
    onError: notifyErr,
  });

  const createCompMut = useMutation({
    mutationFn: () =>
      stage3Api.createComponent(orgId!, projectId, {
        name: compName.trim(),
        description: compDesc.trim() || undefined,
        lead_id: compLeadId || null,
      }),
    onSuccess: () => {
      setCompName("");
      setCompDesc("");
      setCompLeadId("");
      notifyOk("Component created.");
      queryClient.invalidateQueries({ queryKey: ["project-components", orgId, projectId] });
    },
    onError: notifyErr,
  });

  const deleteCompMut = useMutation({
    mutationFn: (id: string) => stage3Api.deleteComponent(orgId!, projectId, id),
    onSuccess: () => {
      notifyOk("Component deleted.");
      queryClient.invalidateQueries({ queryKey: ["project-components", orgId, projectId] });
    },
    onError: notifyErr,
  });

  const createCFMut = useMutation({
    mutationFn: () =>
      stage3Api.createCustomField(orgId!, projectId, {
        name: cfName.trim(),
        field_key: cfKey.trim(),
        field_type: cfType,
        is_required: cfRequired,
        options: cfOptions
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean),
      }),
    onSuccess: () => {
      setCfName("");
      setCfKey("");
      setCfOptions("");
      setCfRequired(false);
      notifyOk("Custom field created.");
      queryClient.invalidateQueries({ queryKey: ["project-custom-fields", orgId, projectId] });
    },
    onError: notifyErr,
  });

  const deleteCFMut = useMutation({
    mutationFn: (id: string) => stage3Api.deleteCustomField(orgId!, projectId, id),
    onSuccess: (res) => {
      notifyOk(res.message);
      queryClient.invalidateQueries({ queryKey: ["project-custom-fields", orgId, projectId] });
    },
    onError: notifyErr,
  });

  if (!orgId) return <EmptyState title="Select an organization first" />;
  if (isLoading || !project) return <CardSkeleton count={2} />;

  const activeOrgUsers = (orgMembersPage?.items ?? []).filter((m) => m.status === "ACTIVE");
  const orgQuery = `?org=${encodeURIComponent(orgId)}`;

  const navItems: {
    id: SettingsSection;
    label: string;
    icon: React.ComponentType<{ className?: string }>;
    visible: boolean;
  }[] = [
    { id: "general", label: "General & Details", icon: Settings, visible: true },
    { id: "people", label: `People (${members.length})`, icon: Users, visible: true },
    { id: "permissions", label: "Permissions", icon: ShieldCheck, visible: true },
    { id: "issue-types", label: "Issue Types", icon: Layers, visible: true },
    { id: "labels", label: `Labels (${labels.length})`, icon: Tag, visible: true },
    { id: "components", label: `Components (${components.length})`, icon: Component, visible: true },
    {
      id: "custom-fields",
      label: `Custom Fields (${customFields.length})`,
      icon: SlidersHorizontal,
      visible: true,
    },
    { id: "workflows", label: "Workflows", icon: GitMerge, visible: true },
    { id: "notifications", label: "Notifications", icon: Bell, visible: true },
    { id: "archive", label: "Archive Project", icon: Archive, visible: canArchiveProject },
  ];

  return (
    <div className="space-y-5">
      <PageHeader
        title={`${project.key} Project Settings`}
        description="Configure project identity, access controls, issue schemas, and lifecycle."
      />

      {banner && (
        <div
          className={`rounded-lg border px-3.5 py-2.5 text-sm ${
            banner.kind === "ok"
              ? "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800/70 dark:bg-emerald-950/50 dark:text-emerald-200"
              : "border-destructive/30 bg-destructive/10 text-destructive"
          }`}
        >
          {banner.text}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Left Settings Navigation */}
        <aside className="lg:col-span-3">
          <Card>
            <CardContent className="p-2">
              <nav aria-label="Project settings sections" className="space-y-0.5">
                {navItems
                  .filter((item) => item.visible)
                  .map((item) => {
                    const Icon = item.icon;
                    const active = section === item.id;
                    return (
                      <button
                        key={item.id}
                        type="button"
                        onClick={() => setSection(item.id)}
                        className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-xs font-medium transition ${
                          active
                            ? "bg-primary/10 text-primary dark:bg-primary/20 dark:text-indigo-300"
                            : "text-foreground/80 hover:bg-muted hover:text-foreground"
                        }`}
                      >
                        <Icon className="h-4 w-4 shrink-0" />
                        <span className="truncate">{item.label}</span>
                      </button>
                    );
                  })}
              </nav>
            </CardContent>
          </Card>
        </aside>

        {/* Right Content Area */}
        <div className="lg:col-span-9 space-y-5">
          {section === "general" && (
            <Card>
              <CardHeader className="border-b border-border pb-3.5">
                <CardTitle className="text-base">General &amp; Project Details</CardTitle>
              </CardHeader>
              <CardContent className="pt-5">
                <form
                  onSubmit={(e: FormEvent) => {
                    e.preventDefault();
                    saveGeneralMut.mutate();
                  }}
                  className="grid gap-4 sm:grid-cols-2"
                >
                  <div>
                    <label className="mb-1 block text-xs font-medium text-foreground">
                      Project Name
                    </label>
                    <Input
                      required
                      disabled={!canEditSettings || project.is_archived}
                      value={name}
                      onChange={(e) => setName(e.target.value)}
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-foreground">
                      Project Key{" "}
                      {(project.next_issue_number ?? 0) > 0 && "(Locked once issues exist)"}
                    </label>
                    <Input
                      disabled={
                        !canAdminProject ||
                        (project.next_issue_number ?? 0) > 0 ||
                        project.is_archived
                      }
                      value={key}
                      onChange={(e) => setKey(e.target.value.toUpperCase())}
                      className="font-mono"
                    />
                    {(project.next_issue_number ?? 0) > 0 && (
                      <p className="mt-1 inline-flex items-center gap-1 text-[11px] text-muted-foreground">
                        <Lock className="h-3 w-3" />
                        Key cannot change because issue keys ({project.key}-1+) already depend on it.
                      </p>
                    )}
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-foreground">Category</label>
                    <Select
                      disabled={!canEditSettings || project.is_archived}
                      value={category}
                      onChange={(e) => setCategory(e.target.value)}
                    >
                      <option value="SOFTWARE">SOFTWARE</option>
                      <option value="OPERATIONS">OPERATIONS</option>
                      <option value="CLIENT_DELIVERY">CLIENT_DELIVERY</option>
                      <option value="MARKETING">MARKETING</option>
                      <option value="GENERAL">GENERAL</option>
                    </Select>
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-foreground">Visibility</label>
                    <Select
                      disabled={!canEditSettings || project.is_archived}
                      value={visibility}
                      onChange={(e) => setVisibility(e.target.value)}
                    >
                      <option value="PRIVATE">PRIVATE</option>
                      <option value="ORGANIZATION">ORGANIZATION (Internal Read-Only)</option>
                    </Select>
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-foreground">
                      Start Date
                    </label>
                    <Input
                      type="date"
                      disabled={!canEditSettings || project.is_archived}
                      value={startDate}
                      onChange={(e) => setStartDate(e.target.value)}
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs font-medium text-foreground">
                      Target Date
                    </label>
                    <Input
                      type="date"
                      disabled={!canEditSettings || project.is_archived}
                      value={targetDate}
                      onChange={(e) => setTargetDate(e.target.value)}
                    />
                  </div>
                  <div className="sm:col-span-2">
                    <label className="mb-1 block text-xs font-medium text-foreground">
                      Project Lead
                    </label>
                    <Select
                      disabled={!canEditSettings || project.is_archived}
                      value={leadId}
                      onChange={(e) => setLeadId(e.target.value)}
                    >
                      <option value="">Unassigned</option>
                      {activeOrgUsers
                        .filter((m) => m.role !== "GUEST")
                        .map((m) => (
                          <option key={m.user_id} value={m.user_id}>
                            {m.full_name} ({m.role})
                          </option>
                        ))}
                    </Select>
                  </div>
                  <div className="sm:col-span-2">
                    <label className="mb-1.5 block text-xs font-medium text-foreground">
                      Workspace Icon
                    </label>
                    <div className="grid grid-cols-4 gap-2 sm:grid-cols-8">
                      {PROJECT_ICON_OPTIONS.map((opt) => (
                        <button
                          key={opt.key}
                          type="button"
                          onClick={() => setIconKey(opt.key)}
                          className={`flex flex-col items-center gap-1 rounded-lg border p-1.5 text-[10px] transition ${
                            iconKey === opt.key
                              ? "border-primary bg-primary/5 ring-1 ring-primary"
                              : "border-border bg-card hover:bg-muted"
                          }`}
                        >
                          <ProjectIconBadge project={project} iconKey={opt.key} size="sm" />
                          <span className="truncate text-muted-foreground">{opt.label}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                  <div className="sm:col-span-2">
                    <label className="mb-1 block text-xs font-medium text-foreground">
                      Description
                    </label>
                    <Textarea
                      rows={3}
                      disabled={!canEditSettings || project.is_archived}
                      value={description}
                      onChange={(e) => setDescription(e.target.value)}
                    />
                  </div>
                  {canEditSettings && !project.is_archived && (
                    <div className="sm:col-span-2">
                      <Button type="submit" loading={saveGeneralMut.isPending}>
                        {saveGeneralMut.isPending ? "Saving..." : "Save Changes"}
                      </Button>
                    </div>
                  )}
                </form>
              </CardContent>
            </Card>
          )}

          {section === "people" && (
            <Card>
              <CardHeader className="flex flex-row items-center justify-between border-b border-border pb-3.5">
                <CardTitle className="flex items-center gap-2 text-base">
                  <Users className="h-4 w-4 text-primary" />
                  Project Members &amp; Roles
                </CardTitle>
                <Link to={`/projects/${projectId}/people${orgQuery}`}>
                  <Button size="xs" variant="outline">
                    Open People Page
                  </Button>
                </Link>
              </CardHeader>
              <CardContent className="space-y-4 pt-4">
                {canManageMembers && !project.is_archived && (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      if (addUserId) addMemberMut.mutate();
                    }}
                    className="flex flex-wrap gap-2"
                  >
                    <Select
                      required
                      value={addUserId}
                      onChange={(e) => setAddUserId(e.target.value)}
                      className="min-w-[220px] flex-1"
                    >
                      <option value="">Select organization member...</option>
                      {activeOrgUsers.map((m) => (
                        <option key={m.user_id} value={m.user_id}>
                          {m.full_name} ({m.email}) — {m.role}
                        </option>
                      ))}
                    </Select>
                    <Select
                      value={addRole}
                      onChange={(e) => setAddRole(e.target.value)}
                      className="w-44"
                    >
                      <option value="DEVELOPER">DEVELOPER</option>
                      <option value="VIEWER">VIEWER</option>
                      <option value="PROJECT_LEAD">PROJECT_LEAD</option>
                      {canAdminProject && <option value="PROJECT_ADMIN">PROJECT_ADMIN</option>}
                      <option value="GUEST">GUEST</option>
                    </Select>
                    <Button type="submit" loading={addMemberMut.isPending}>
                      <Plus className="h-4 w-4" />
                      Add Member
                    </Button>
                  </form>
                )}
                <div className="divide-y divide-border rounded-lg border border-border">
                  {members.map((m) => (
                    <div
                      key={m.id}
                      className="flex flex-wrap items-center justify-between gap-2 px-3.5 py-2.5 text-sm"
                    >
                      <div className="flex min-w-0 items-center gap-2.5">
                        <Avatar name={m.full_name} size="sm" />
                        <div className="min-w-0">
                          <p className="truncate font-medium text-foreground">{m.full_name}</p>
                          <p className="truncate text-xs text-muted-foreground">{m.email}</p>
                        </div>
                      </div>
                      <div className="flex items-center gap-2">
                        {canManageMembers && !project.is_archived ? (
                          <>
                            <Select
                              aria-label={`Role for ${m.full_name}`}
                              value={m.role}
                              onChange={(e) =>
                                updateMemberMut.mutate({ id: m.id, role: e.target.value })
                              }
                              className="h-8 w-36 text-xs"
                            >
                              <option value="PROJECT_ADMIN">PROJECT_ADMIN</option>
                              <option value="PROJECT_LEAD">PROJECT_LEAD</option>
                              <option value="DEVELOPER">DEVELOPER</option>
                              <option value="VIEWER">VIEWER</option>
                              <option value="GUEST">GUEST</option>
                            </Select>
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              onClick={() => removeMemberMut.mutate(m.id)}
                              aria-label={`Remove ${m.full_name}`}
                            >
                              <Trash2 className="h-3.5 w-3.5 text-destructive" />
                            </Button>
                          </>
                        ) : (
                          <Badge variant="outline">{m.role}</Badge>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          )}

          {section === "permissions" && (
            <Card>
              <CardHeader className="border-b border-border pb-3.5">
                <CardTitle className="flex items-center gap-2 text-base">
                  <ShieldCheck className="h-4 w-4 text-primary" />
                  Project Permissions Scheme
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-4 pt-4 text-xs">
                <div className="rounded-lg border border-border bg-muted/30 p-3">
                  <p className="font-semibold text-foreground">
                    Your Effective Project Role: {project.my_project_role ?? "Organization Access"}
                  </p>
                  <div className="mt-2 flex flex-wrap gap-1">
                    {project.my_permissions.map((perm) => (
                      <Badge key={perm} variant="secondary" className="text-[10px]">
                        {perm}
                      </Badge>
                    ))}
                  </div>
                </div>
                <div className="space-y-2.5">
                  {PROJECT_ROLE_MATRIX.map((r) => (
                    <div
                      key={r.role}
                      className="rounded-lg border border-border bg-card p-3"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-semibold text-foreground">{r.title}</span>
                        <Badge variant="outline" className="font-mono text-[10px]">
                          {r.role}
                        </Badge>
                      </div>
                      <p className="mt-1 text-muted-foreground">{r.summary}</p>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          )}

          {section === "issue-types" && (
            <Card>
              <CardHeader className="border-b border-border pb-3.5">
                <CardTitle className="flex items-center gap-2 text-base">
                  <ListChecks className="h-4 w-4 text-primary" />
                  Issue Types Scheme
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-3 pt-4 text-xs">
                <p className="text-muted-foreground">
                  TaskFlow standardizes issue hierarchy across all projects. Use Custom Fields to add project-specific attributes.
                </p>
                <div className="grid gap-2.5 sm:grid-cols-2">
                  {(
                    [
                      { type: "EPIC", desc: "Large initiative spanning sprints or workstreams." },
                      { type: "STORY", desc: "User-facing requirement or deliverable increment." },
                      { type: "TASK", desc: "Technical or operational unit of work." },
                      { type: "BUG", desc: "Defect, regression, or incident remediation." },
                      { type: "SUBTASK", desc: "Child breakdown item linked to a parent issue." },
                    ] as const
                  ).map((item) => (
                    <div
                      key={item.type}
                      className="rounded-lg border border-border bg-muted/25 p-3"
                    >
                      <IssueTypeBadge type={item.type} />
                      <p className="mt-1.5 text-muted-foreground">{item.desc}</p>
                    </div>
                  ))}
                </div>
              </CardContent>
            </Card>
          )}

          {section === "labels" && (
            <Card>
              <CardHeader className="border-b border-border pb-3.5">
                <CardTitle className="flex items-center gap-2 text-base">
                  <Tag className="h-4 w-4 text-primary" />
                  Project Labels
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-4 pt-4">
                {canManageLabels && !project.is_archived && (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      createLabelMut.mutate();
                    }}
                    className="flex flex-wrap gap-2"
                  >
                    <Input
                      required
                      placeholder="Label name (e.g. security, frontend)"
                      value={labelName}
                      onChange={(e) => setLabelName(e.target.value)}
                      className="max-w-xs"
                    />
                    <input
                      type="color"
                      aria-label="Label color"
                      value={labelColor}
                      onChange={(e) => setLabelColor(e.target.value)}
                      className="h-9 w-12 cursor-pointer rounded-md border border-input bg-card p-0.5"
                    />
                    <Button type="submit" loading={createLabelMut.isPending}>
                      Add Label
                    </Button>
                  </form>
                )}
                <div className="flex flex-wrap gap-2">
                  {labels.map((lbl) => (
                    <div
                      key={lbl.id}
                      className="inline-flex items-center gap-2 rounded-full border border-border bg-card px-3 py-1 text-xs text-foreground"
                    >
                      <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: lbl.color }} />
                      <span className="font-medium">{lbl.name}</span>
                      {canManageLabels && !project.is_archived && (
                        <button
                          type="button"
                          aria-label={`Delete label ${lbl.name}`}
                          onClick={() => deleteLabelMut.mutate(lbl.id)}
                          className="text-muted-foreground hover:text-destructive"
                        >
                          ×
                        </button>
                      )}
                    </div>
                  ))}
                  {labels.length === 0 && (
                    <p className="text-sm text-muted-foreground">No labels yet.</p>
                  )}
                </div>
              </CardContent>
            </Card>
          )}

          {section === "components" && (
            <Card>
              <CardHeader className="flex flex-row items-center justify-between border-b border-border pb-3.5">
                <CardTitle className="text-base">Components</CardTitle>
                <Link to={`/projects/${projectId}/components${orgQuery}`}>
                  <Button size="xs" variant="outline">
                    Open Components View
                  </Button>
                </Link>
              </CardHeader>
              <CardContent className="space-y-4 pt-4">
                {canManageComponents && !project.is_archived && (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      createCompMut.mutate();
                    }}
                    className="grid gap-2 sm:grid-cols-3"
                  >
                    <Input
                      required
                      placeholder="Component name (e.g. Payments API)"
                      value={compName}
                      onChange={(e) => setCompName(e.target.value)}
                    />
                    <Input
                      placeholder="Optional description"
                      value={compDesc}
                      onChange={(e) => setCompDesc(e.target.value)}
                    />
                    <div className="flex gap-2">
                      <Select
                        value={compLeadId}
                        onChange={(e) => setCompLeadId(e.target.value)}
                        className="flex-1"
                      >
                        <option value="">No component lead</option>
                        {activeOrgUsers
                          .filter((m) => m.role !== "GUEST")
                          .map((m) => (
                            <option key={m.user_id} value={m.user_id}>
                              {m.full_name}
                            </option>
                          ))}
                      </Select>
                      <Button type="submit" loading={createCompMut.isPending}>
                        Add
                      </Button>
                    </div>
                  </form>
                )}
                <div className="divide-y divide-border rounded-lg border border-border">
                  {components.map((c) => (
                    <div key={c.id} className="flex items-center justify-between px-3.5 py-2.5 text-sm">
                      <div>
                        <p className="font-medium text-foreground">{c.name}</p>
                        <p className="text-xs text-muted-foreground">
                          {c.description || "No description"} · Lead: {c.lead_name || "Unassigned"}
                        </p>
                      </div>
                      {canManageComponents && !project.is_archived && (
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={() => deleteCompMut.mutate(c.id)}
                          aria-label={`Delete component ${c.name}`}
                        >
                          <Trash2 className="h-3.5 w-3.5 text-destructive" />
                        </Button>
                      )}
                    </div>
                  ))}
                  {components.length === 0 && (
                    <p className="p-4 text-center text-sm text-muted-foreground">No components yet.</p>
                  )}
                </div>
              </CardContent>
            </Card>
          )}

          {section === "custom-fields" && (
            <Card>
              <CardHeader className="border-b border-border pb-3.5">
                <CardTitle className="text-base">Custom Field Definitions</CardTitle>
              </CardHeader>
              <CardContent className="space-y-4 pt-4">
                {canManageCF && !project.is_archived && (
                  <form
                    onSubmit={(e) => {
                      e.preventDefault();
                      createCFMut.mutate();
                    }}
                    className="grid gap-3 rounded-lg border border-border bg-muted/40 p-3.5 sm:grid-cols-3"
                  >
                    <Input
                      required
                      placeholder="Display Name (e.g. Environment)"
                      value={cfName}
                      onChange={(e) => setCfName(e.target.value)}
                    />
                    <Input
                      required
                      placeholder="field_key (snake_case)"
                      value={cfKey}
                      onChange={(e) => setCfKey(e.target.value.toLowerCase())}
                    />
                    <Select
                      aria-label="Field Type"
                      value={cfType}
                      onChange={(e) => setCfType(e.target.value as CustomFieldType)}
                    >
                      <option value="TEXT">TEXT</option>
                      <option value="NUMBER">NUMBER</option>
                      <option value="DATE">DATE</option>
                      <option value="BOOLEAN">BOOLEAN</option>
                      <option value="SINGLE_SELECT">SINGLE_SELECT</option>
                      <option value="MULTI_SELECT">MULTI_SELECT</option>
                      <option value="URL">URL</option>
                    </Select>
                    {(cfType === "SINGLE_SELECT" || cfType === "MULTI_SELECT") && (
                      <Input
                        required
                        placeholder="Comma-separated options (e.g. prod, staging, qa)"
                        className="sm:col-span-2"
                        value={cfOptions}
                        onChange={(e) => setCfOptions(e.target.value)}
                      />
                    )}
                    <label className="inline-flex items-center gap-2 text-xs font-medium text-foreground">
                      <input
                        type="checkbox"
                        checked={cfRequired}
                        onChange={(e) => setCfRequired(e.target.checked)}
                        className="rounded border-input accent-primary"
                      />
                      Required field
                    </label>
                    <div>
                      <Button type="submit" size="sm" loading={createCFMut.isPending}>
                        Create Custom Field
                      </Button>
                    </div>
                  </form>
                )}

                <div className="divide-y divide-border rounded-lg border border-border">
                  {customFields.map((cf) => (
                    <div
                      key={cf.id}
                      className="flex items-center justify-between px-3.5 py-2.5 text-sm"
                    >
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-medium text-foreground">{cf.name}</span>
                          <span className="font-mono text-xs text-muted-foreground">{cf.field_key}</span>
                          <Badge variant="outline">{cf.field_type}</Badge>
                          {cf.is_required && <Badge variant="destructive">Required</Badge>}
                          {cf.is_archived && <Badge variant="secondary">Archived</Badge>}
                        </div>
                        {cf.options.length > 0 && (
                          <p className="mt-0.5 text-xs text-muted-foreground">
                            Options: {cf.options.join(", ")}
                          </p>
                        )}
                      </div>
                      {canManageCF && !project.is_archived && !cf.is_archived && (
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={() => deleteCFMut.mutate(cf.id)}
                          aria-label={`Delete custom field ${cf.name}`}
                        >
                          <Trash2 className="h-3.5 w-3.5 text-destructive" />
                        </Button>
                      )}
                    </div>
                  ))}
                  {customFields.length === 0 && (
                    <p className="p-4 text-center text-sm text-muted-foreground">
                      No custom fields configured for this project.
                    </p>
                  )}
                </div>
              </CardContent>
            </Card>
          )}

          {section === "workflows" && (
            <Card>
              <CardHeader className="border-b border-border pb-3.5">
                <CardTitle className="flex items-center gap-2 text-base">
                  <GitMerge className="h-4 w-4 text-primary" />
                  Project Workflows
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-3 pt-4 text-xs">
                <p className="text-muted-foreground">
                  Configure statuses (`TO_DO`, `IN_PROGRESS`, `DONE`), transitions, role guards, and required fields for boards in {project.name}.
                </p>
                <Link to={`/projects/${projectId}/workflows${orgQuery}`}>
                  <Button size="sm">Open Workflow Designer</Button>
                </Link>
              </CardContent>
            </Card>
          )}

          {section === "notifications" && (
            <Card>
              <CardHeader className="border-b border-border pb-3.5">
                <CardTitle className="flex items-center gap-2 text-base">
                  <Bell className="h-4 w-4 text-primary" />
                  Notifications Governance
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-3 pt-4 text-xs">
                <p className="text-muted-foreground">
                  TaskFlow delivers real-time WebSocket inbox alerts and SMTP email notifications based on each member&apos;s organization notification preferences (`issue_assigned`, `status_changed`, `comment_mention`, `reply`). Separate per-project notification schemes are not enabled in the backend API.
                </p>
                <Link to="/settings/notifications">
                  <Button size="sm" variant="outline">
                    Configure Notification Preferences
                  </Button>
                </Link>
              </CardContent>
            </Card>
          )}

          {section === "archive" && canArchiveProject && (
            <Card className="border-rose-200 dark:border-rose-900/60">
              <CardHeader className="border-b border-border pb-3.5">
                <CardTitle className="text-base">
                  {project.is_archived ? "Restore Project" : "Archive Project"}
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-3 pt-4 text-xs">
                <p className="text-muted-foreground">
                  {project.is_archived
                    ? `Restoring ${project.name} re-enables creating issues, updating workflows, and moving cards across boards.`
                    : `Archiving ${project.name} preserves all issues, comments, attachments, and audit history in strict read-only mode.`}
                </p>
                <Button
                  type="button"
                  variant={project.is_archived ? "default" : "destructive"}
                  size="sm"
                  onClick={() => setConfirmArchiveOpen(true)}
                >
                  {project.is_archived ? (
                    <RotateCcw className="h-4 w-4" />
                  ) : (
                    <Archive className="h-4 w-4" />
                  )}
                  {project.is_archived ? "Restore Project" : "Archive Project"}
                </Button>
              </CardContent>
            </Card>
          )}
        </div>
      </div>

      <ConfirmDialog
        open={confirmArchiveOpen}
        title={project.is_archived ? "Restore Project?" : "Archive Project?"}
        description={
          project.is_archived
            ? `Restoring ${project.key} will re-enable creating and editing issues.`
            : `Archiving ${project.key} preserves all issues read-only and blocks new mutations until restored.`
        }
        confirmLabel={project.is_archived ? "Restore" : "Archive"}
        destructive={!project.is_archived}
        loading={archiveMut.isPending}
        onConfirm={() => archiveMut.mutate()}
        onCancel={() => setConfirmArchiveOpen(false)}
      />
    </div>
  );
}
