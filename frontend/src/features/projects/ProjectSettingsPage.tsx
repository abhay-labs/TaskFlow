import { FormEvent, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Archive, ArrowLeft, Plus, RotateCcw, Settings, Tag, Trash2, Users } from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { ApiRequestError } from "@/services/api-client";
import { stage3Api } from "@/services/stage3-api";
import { taskflowApi } from "@/services/taskflow-api";
import type { CustomFieldType } from "@/types/stage3";

export function ProjectSettingsPage() {
  const { projectId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const { activeOrgId, hasOrgPermission } = useAuth();
  const orgId = searchParams.get("org") || activeOrgId;
  const queryClient = useQueryClient();

  const [tab, setTab] = useState<"general" | "members" | "labels" | "components" | "custom-fields">("general");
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

  // General form state
  const [name, setName] = useState("");
  const [key, setKey] = useState("");
  const [description, setDescription] = useState("");
  const [category, setCategory] = useState("SOFTWARE");
  const [visibility, setVisibility] = useState("PRIVATE");
  const [leadId, setLeadId] = useState("");

  useEffect(() => {
    if (project) {
      setName(project.name);
      setKey(project.key);
      setDescription(project.description || "");
      setCategory(project.category || "SOFTWARE");
      setVisibility(project.visibility || "PRIVATE");
      setLeadId(project.lead_id || "");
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

  // Form states for sub-resources
  const [addUserId, setAddUserId] = useState("");
  const [addRole, setAddRole] = useState("DEVELOPER");

  const [labelName, setLabelName] = useState("");
  const [labelColor, setLabelColor] = useState("#6366f1");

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
    mutationFn: () =>
      stage3Api.updateProject(orgId!, projectId, {
        ...(canAdminProject && (project?.next_issue_number ?? 0) === 0 ? { key: key.trim().toUpperCase() } : {}),
        name: name.trim(),
        description: description.trim() || null,
        category,
        visibility,
        lead_id: leadId || null,
      }),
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
    mutationFn: () => taskflowApi.addProjectMember(orgId!, projectId, { user_id: addUserId, role: addRole }),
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
    mutationFn: () => stage3Api.createLabel(orgId!, projectId, { name: labelName.trim(), color: labelColor }),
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

  if (!orgId) return <p className="text-sm text-muted-foreground">Select an organization first.</p>;
  if (isLoading || !project) return <p className="text-sm text-muted-foreground">Loading project settings...</p>;

  const activeOrgUsers = (orgMembersPage?.items ?? []).filter((m) => m.status === "ACTIVE");

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <Link
            to={`/projects/${project.id}`}
            className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to {project.key} Overview
          </Link>
          <h1 className="mt-1 flex items-center gap-2 text-2xl font-semibold tracking-tight">
            <Settings className="h-5 w-5 text-primary" />
            {project.key} Settings
          </h1>
        </div>
        {canArchiveProject && (
          <Button
            type="button"
            variant="outline"
            onClick={() => setConfirmArchiveOpen(true)}
            className={project.is_archived ? "border-emerald-300 text-emerald-700" : "border-rose-300 text-rose-700"}
          >
            {project.is_archived ? <RotateCcw className="h-4 w-4" /> : <Archive className="h-4 w-4" />}
            {project.is_archived ? "Restore Project" : "Archive Project"}
          </Button>
        )}
      </div>

      {banner && (
        <div
          className={`rounded-md border px-3 py-2 text-sm ${
            banner.kind === "ok"
              ? "border-emerald-200 bg-emerald-50 text-emerald-800"
              : "border-rose-200 bg-rose-50 text-rose-700"
          }`}
        >
          {banner.text}
        </div>
      )}

      <div className="flex flex-wrap gap-2 border-b pb-2">
        {(
          [
            ["general", "General"],
            ["members", `Members (${members.length})`],
            ["labels", `Labels (${labels.length})`],
            ["components", `Components (${components.length})`],
            ["custom-fields", `Custom Fields (${customFields.length})`],
          ] as const
        ).map(([id, label]) => (
          <Button
            key={id}
            type="button"
            size="sm"
            variant={tab === id ? "default" : "outline"}
            onClick={() => setTab(id)}
          >
            {label}
          </Button>
        ))}
      </div>

      {tab === "general" && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">General Settings</CardTitle>
          </CardHeader>
          <CardContent>
            <form
              onSubmit={(e: FormEvent) => {
                e.preventDefault();
                saveGeneralMut.mutate();
              }}
              className="grid gap-4 sm:grid-cols-2"
            >
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">Project Name</label>
                <Input
                  required
                  disabled={!canEditSettings || project.is_archived}
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">
                  Project Key {(project.next_issue_number ?? 0) > 0 && "(Locked once issues exist)"}
                </label>
                <Input
                  disabled={!canAdminProject || (project.next_issue_number ?? 0) > 0 || project.is_archived}
                  value={key}
                  onChange={(e) => setKey(e.target.value.toUpperCase())}
                />
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">Category</label>
                <select
                  disabled={!canEditSettings || project.is_archived}
                  value={category}
                  onChange={(e) => setCategory(e.target.value)}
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
                  disabled={!canEditSettings || project.is_archived}
                  value={visibility}
                  onChange={(e) => setVisibility(e.target.value)}
                  className="h-9 w-full rounded-md border border-input bg-background px-2.5 text-sm"
                >
                  <option value="PRIVATE">PRIVATE</option>
                  <option value="ORGANIZATION">ORGANIZATION (Internal Read-Only)</option>
                </select>
              </div>
              <div className="sm:col-span-2">
                <label className="mb-1 block text-xs font-medium text-slate-700">Project Lead</label>
                <select
                  disabled={!canEditSettings || project.is_archived}
                  value={leadId}
                  onChange={(e) => setLeadId(e.target.value)}
                  className="h-9 w-full rounded-md border border-input bg-background px-2.5 text-sm"
                >
                  <option value="">Unassigned</option>
                  {activeOrgUsers
                    .filter((m) => m.role !== "GUEST")
                    .map((m) => (
                      <option key={m.user_id} value={m.user_id}>
                        {m.full_name} ({m.role})
                      </option>
                    ))}
                </select>
              </div>
              <div className="sm:col-span-2">
                <label className="mb-1 block text-xs font-medium text-slate-700">Description</label>
                <textarea
                  rows={3}
                  disabled={!canEditSettings || project.is_archived}
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
                />
              </div>
              {canEditSettings && !project.is_archived && (
                <div className="sm:col-span-2">
                  <Button type="submit" disabled={saveGeneralMut.isPending}>
                    {saveGeneralMut.isPending ? "Saving..." : "Save Changes"}
                  </Button>
                </div>
              )}
            </form>
          </CardContent>
        </Card>
      )}

      {tab === "members" && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Users className="h-4 w-4 text-primary" />
              Project Members & Roles
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            {canManageMembers && !project.is_archived && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  if (addUserId) addMemberMut.mutate();
                }}
                className="flex flex-wrap gap-2"
              >
                <select
                  required
                  value={addUserId}
                  onChange={(e) => setAddUserId(e.target.value)}
                  className="h-9 min-w-[220px] flex-1 rounded-md border border-input bg-background px-2.5 text-sm"
                >
                  <option value="">Select organization member...</option>
                  {activeOrgUsers.map((m) => (
                    <option key={m.user_id} value={m.user_id}>
                      {m.full_name} ({m.email}) — {m.role}
                    </option>
                  ))}
                </select>
                <select
                  value={addRole}
                  onChange={(e) => setAddRole(e.target.value)}
                  className="h-9 rounded-md border border-input bg-background px-2.5 text-sm"
                >
                  <option value="DEVELOPER">DEVELOPER</option>
                  <option value="VIEWER">VIEWER</option>
                  <option value="PROJECT_LEAD">PROJECT_LEAD</option>
                  {canAdminProject && <option value="PROJECT_ADMIN">PROJECT_ADMIN</option>}
                  <option value="GUEST">GUEST</option>
                </select>
                <Button type="submit" disabled={addMemberMut.isPending}>
                  <Plus className="h-4 w-4" />
                  Add Member
                </Button>
              </form>
            )}
            <div className="divide-y rounded border">
              {members.map((m) => (
                <div key={m.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
                  <div>
                    <p className="font-medium text-slate-900">{m.full_name}</p>
                    <p className="text-xs text-muted-foreground">{m.email}</p>
                  </div>
                  <div className="flex items-center gap-2">
                    {canManageMembers && !project.is_archived ? (
                      <>
                        <select
                          aria-label={`Role for ${m.full_name}`}
                          value={m.role}
                          onChange={(e) => updateMemberMut.mutate({ id: m.id, role: e.target.value })}
                          className="h-8 rounded border border-input bg-background px-2 text-xs"
                        >
                          <option value="PROJECT_ADMIN">PROJECT_ADMIN</option>
                          <option value="PROJECT_LEAD">PROJECT_LEAD</option>
                          <option value="DEVELOPER">DEVELOPER</option>
                          <option value="VIEWER">VIEWER</option>
                          <option value="GUEST">GUEST</option>
                        </select>
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          onClick={() => removeMemberMut.mutate(m.id)}
                        >
                          <Trash2 className="h-3.5 w-3.5 text-rose-600" />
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

      {tab === "labels" && (
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2 text-base">
              <Tag className="h-4 w-4 text-primary" />
              Project Labels
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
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
                  className="h-9 w-12 cursor-pointer rounded border p-0.5"
                />
                <Button type="submit" disabled={createLabelMut.isPending}>
                  Add Label
                </Button>
              </form>
            )}
            <div className="flex flex-wrap gap-2">
              {labels.map((lbl) => (
                <div
                  key={lbl.id}
                  className="inline-flex items-center gap-2 rounded-full border bg-white px-3 py-1 text-xs"
                >
                  <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: lbl.color }} />
                  <span className="font-medium">{lbl.name}</span>
                  {canManageLabels && !project.is_archived && (
                    <button
                      type="button"
                      aria-label={`Delete label ${lbl.name}`}
                      onClick={() => deleteLabelMut.mutate(lbl.id)}
                      className="text-slate-400 hover:text-rose-600"
                    >
                      ×
                    </button>
                  )}
                </div>
              ))}
              {labels.length === 0 && <p className="text-sm text-muted-foreground">No labels yet.</p>}
            </div>
          </CardContent>
        </Card>
      )}

      {tab === "components" && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Components</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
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
                  <select
                    value={compLeadId}
                    onChange={(e) => setCompLeadId(e.target.value)}
                    className="h-9 flex-1 rounded-md border border-input bg-background px-2 text-sm"
                  >
                    <option value="">No component lead</option>
                    {activeOrgUsers
                      .filter((m) => m.role !== "GUEST")
                      .map((m) => (
                        <option key={m.user_id} value={m.user_id}>
                          {m.full_name}
                        </option>
                      ))}
                  </select>
                  <Button type="submit" disabled={createCompMut.isPending}>
                    Add
                  </Button>
                </div>
              </form>
            )}
            <div className="divide-y rounded border">
              {components.map((c) => (
                <div key={c.id} className="flex items-center justify-between px-3 py-2 text-sm">
                  <div>
                    <p className="font-medium">{c.name}</p>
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
                    >
                      <Trash2 className="h-3.5 w-3.5 text-rose-600" />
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

      {tab === "custom-fields" && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Custom Field Definitions</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            {canManageCF && !project.is_archived && (
              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  createCFMut.mutate();
                }}
                className="grid gap-3 rounded border bg-slate-50 p-3 sm:grid-cols-3"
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
                <select
                  aria-label="Field Type"
                  value={cfType}
                  onChange={(e) => setCfType(e.target.value as CustomFieldType)}
                  className="h-9 rounded-md border border-input bg-background px-2 text-sm"
                >
                  <option value="TEXT">TEXT</option>
                  <option value="NUMBER">NUMBER</option>
                  <option value="DATE">DATE</option>
                  <option value="BOOLEAN">BOOLEAN</option>
                  <option value="SINGLE_SELECT">SINGLE_SELECT</option>
                  <option value="MULTI_SELECT">MULTI_SELECT</option>
                  <option value="URL">URL</option>
                </select>
                {(cfType === "SINGLE_SELECT" || cfType === "MULTI_SELECT") && (
                  <Input
                    required
                    placeholder="Comma-separated options (e.g. prod, staging, qa)"
                    className="sm:col-span-2"
                    value={cfOptions}
                    onChange={(e) => setCfOptions(e.target.value)}
                  />
                )}
                <label className="inline-flex items-center gap-2 text-xs font-medium">
                  <input
                    type="checkbox"
                    checked={cfRequired}
                    onChange={(e) => setCfRequired(e.target.checked)}
                  />
                  Required field
                </label>
                <div>
                  <Button type="submit" size="sm" disabled={createCFMut.isPending}>
                    Create Custom Field
                  </Button>
                </div>
              </form>
            )}

            <div className="divide-y rounded border">
              {customFields.map((cf) => (
                <div key={cf.id} className="flex items-center justify-between px-3 py-2 text-sm">
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-medium">{cf.name}</span>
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
                    >
                      <Trash2 className="h-3.5 w-3.5 text-rose-600" />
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
