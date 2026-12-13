import { FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  ArrowLeft,
  ArrowRight,
  GitMerge,
  Plus,
  ShieldAlert,
  Trash2,
} from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { ApiRequestError } from "@/services/api-client";
import { stage3Api } from "@/services/stage3-api";
import { stage4Api } from "@/services/stage4-api";
import type { StatusCategory } from "@/types/stage4";

const PROJECT_ROLES = ["PROJECT_ADMIN", "PROJECT_LEAD", "DEVELOPER", "VIEWER"];
const REQUIRED_FIELD_OPTIONS = [
  { key: "assignee_id", label: "Assignee" },
  { key: "description", label: "Description" },
  { key: "due_date", label: "Due Date" },
  { key: "story_points", label: "Story Points" },
];

export function WorkflowSettingsPage() {
  const { projectId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const { activeOrgId } = useAuth();
  const orgId = searchParams.get("org") || activeOrgId;
  const queryClient = useQueryClient();

  const [selectedWorkflowId, setSelectedWorkflowId] = useState<string | null>(null);
  const [banner, setBanner] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  // Create Workflow form
  const [newWfName, setNewWfName] = useState("");
  const [newWfDesc, setNewWfDesc] = useState("");
  const [newWfDefault, setNewWfDefault] = useState(false);

  // Add Status form
  const [stName, setStName] = useState("");
  const [stKey, setStKey] = useState("");
  const [stCategory, setStCategory] = useState<StatusCategory>("IN_PROGRESS");
  const [stColor, setStColor] = useState("#2563eb");

  // Add Transition form
  const [trName, setTrName] = useState("");
  const [trFromId, setTrFromId] = useState<string>("");
  const [trToId, setTrToId] = useState<string>("");
  const [trRoles, setTrRoles] = useState<string[]>(["PROJECT_ADMIN", "PROJECT_LEAD", "DEVELOPER"]);
  const [trReqFields, setTrReqFields] = useState<string[]>([]);
  const [trOnlyAssignee, setTrOnlyAssignee] = useState(false);
  const [trRequireUnblocked, setTrRequireUnblocked] = useState(false);
  const [trDisallowOpenSubs, setTrDisallowOpenSubs] = useState(false);
  const [trMessage, setTrMessage] = useState("");

  const { data: project } = useQuery({
    queryKey: ["project-detail", orgId, projectId],
    queryFn: () => stage3Api.getProject(orgId!, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const {
    data: workflows = [],
    isLoading,
    isError,
    error,
  } = useQuery({
    queryKey: ["project-workflows", orgId, projectId],
    queryFn: () => stage4Api.listWorkflows(orgId!, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const canManage = Boolean(project?.my_permissions.includes("project:manage_workflows"));
  const activeWf =
    workflows.find((w) => w.id === selectedWorkflowId) ||
    workflows.find((w) => w.is_default) ||
    workflows[0];

  const invalidate = () => {
    queryClient.invalidateQueries({ queryKey: ["project-workflows", orgId, projectId] });
    queryClient.invalidateQueries({ queryKey: ["project-boards", orgId, projectId] });
  };

  const createWfMutation = useMutation({
    mutationFn: () =>
      stage4Api.createWorkflow(orgId!, projectId, {
        name: newWfName.trim(),
        description: newWfDesc.trim() || undefined,
        is_default: newWfDefault,
      }),
    onSuccess: (wf) => {
      setNewWfName("");
      setNewWfDesc("");
      setNewWfDefault(false);
      setSelectedWorkflowId(wf.id);
      setBanner({ kind: "ok", text: `Workflow '${wf.name}' created.` });
      invalidate();
    },
    onError: (e) =>
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Failed to create workflow." }),
  });

  const setDefaultMutation = useMutation({
    mutationFn: (workflowId: string) =>
      stage4Api.updateWorkflow(orgId!, projectId, workflowId, { is_default: true }),
    onSuccess: () => {
      setBanner({ kind: "ok", text: "Default project workflow updated." });
      invalidate();
    },
    onError: (e) =>
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Update failed." }),
  });

  const archiveWfMutation = useMutation({
    mutationFn: (workflowId: string) => stage4Api.archiveWorkflow(orgId!, projectId, workflowId),
    onSuccess: () => {
      setSelectedWorkflowId(null);
      setBanner({ kind: "ok", text: "Workflow archived." });
      invalidate();
    },
    onError: (e) =>
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Cannot archive workflow." }),
  });

  const addStatusMutation = useMutation({
    mutationFn: () =>
      stage4Api.createStatus(orgId!, projectId, activeWf!.id, {
        name: stName.trim(),
        status_key: stKey.trim().toUpperCase(),
        category: stCategory,
        color: stColor,
        position: activeWf!.statuses.length,
      }),
    onSuccess: (st) => {
      setStName("");
      setStKey("");
      setBanner({ kind: "ok", text: `Status '${st.name}' (${st.status_key}) added.` });
      invalidate();
    },
    onError: (e) =>
      setBanner({
        kind: "err",
        text: e instanceof ApiRequestError ? e.message : "Failed to create status.",
      }),
  });

  const deleteStatusMutation = useMutation({
    mutationFn: (statusId: string) =>
      stage4Api.deleteStatus(orgId!, projectId, activeWf!.id, statusId),
    onSuccess: () => {
      setBanner({ kind: "ok", text: "Status deleted." });
      invalidate();
    },
    onError: (e) =>
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Status in use." }),
  });

  const addTransitionMutation = useMutation({
    mutationFn: () =>
      stage4Api.createTransition(orgId!, projectId, activeWf!.id, {
        name: trName.trim(),
        from_status_id: trFromId || null,
        to_status_id: trToId,
        allowed_roles: trRoles,
        required_fields: trReqFields,
        conditions: {
          only_assignee: trOnlyAssignee,
          require_unblocked: trRequireUnblocked,
          disallow_subtasks_open: trDisallowOpenSubs,
        },
        validation_message: trMessage.trim() || null,
      }),
    onSuccess: () => {
      setTrName("");
      setTrMessage("");
      setTrOnlyAssignee(false);
      setTrRequireUnblocked(false);
      setTrDisallowOpenSubs(false);
      setTrReqFields([]);
      setBanner({ kind: "ok", text: "Workflow transition rule saved." });
      invalidate();
    },
    onError: (e) =>
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Failed to save transition." }),
  });

  const deleteTransitionMutation = useMutation({
    mutationFn: (transitionId: string) =>
      stage4Api.deleteTransition(orgId!, projectId, activeWf!.id, transitionId),
    onSuccess: () => {
      setBanner({ kind: "ok", text: "Transition deleted." });
      invalidate();
    },
    onError: (e) =>
      setBanner({ kind: "err", text: e instanceof Error ? e.message : "Failed to delete transition." }),
  });

  if (!orgId) return <p className="text-sm text-muted-foreground">Select an organization first.</p>;
  if (isLoading) return <p className="text-sm text-muted-foreground">Loading project workflows...</p>;
  if (isError) {
    return (
      <Card>
        <CardContent className="py-8 text-sm text-rose-700">
          {error instanceof Error ? error.message : "Unable to load workflows."}
        </CardContent>
      </Card>
    );
  }

  const toggleRole = (role: string) => {
    setTrRoles((prev) => (prev.includes(role) ? prev.filter((r) => r !== role) : [...prev, role]));
  };

  const toggleReqField = (key: string) => {
    setTrReqFields((prev) =>
      prev.includes(key) ? prev.filter((f) => f !== key) : [...prev, key],
    );
  };

  const handleCreateWf = (e: FormEvent) => {
    e.preventDefault();
    if (!newWfName.trim()) return;
    createWfMutation.mutate();
  };

  const handleAddStatus = (e: FormEvent) => {
    e.preventDefault();
    if (!activeWf || !stName.trim() || !stKey.trim()) return;
    addStatusMutation.mutate();
  };

  const handleAddTransition = (e: FormEvent) => {
    e.preventDefault();
    if (!activeWf || !trName.trim() || !trToId) return;
    addTransitionMutation.mutate();
  };

  const statusMap = new Map(activeWf?.statuses.map((s) => [s.id, s]) ?? []);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <Link
            to={`/projects/${projectId}?org=${encodeURIComponent(orgId)}`}
            className="inline-flex items-center gap-1.5 text-xs font-medium text-muted-foreground hover:text-foreground transition-colors"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to {project?.name || "Project"}
          </Link>
          <h1 className="mt-1 flex items-center gap-2 text-2xl font-semibold tracking-tight">
            <GitMerge className="h-5 w-5 text-primary" />
            Workflow Engine & Rules
          </h1>
          <p className="text-sm text-muted-foreground">
            Define statuses, categories, allowed role transitions, conditions, and required field validators.
          </p>
        </div>
        <Link to={`/projects/${projectId}/boards?org=${encodeURIComponent(orgId)}`}>
          <Button variant="outline" size="sm">
            Open Boards
          </Button>
        </Link>
      </div>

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

      {!canManage && (
        <div className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-800 dark:border-amber-800/70 dark:bg-amber-950/40 dark:text-amber-200">
          <ShieldAlert className="h-4 w-4 shrink-0" />
          Read-only view: Only Project Administrators can modify workflow statuses or transition rules.
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-12">
        <div className="space-y-4 lg:col-span-4">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Project Workflows</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              {workflows.map((wf) => (
                <div
                  key={wf.id}
                  onClick={() => setSelectedWorkflowId(wf.id)}
                  role="button"
                  tabIndex={0}
                  className={`cursor-pointer rounded-lg border p-3 transition ${
                    activeWf?.id === wf.id
                      ? "border-primary bg-primary/5"
                      : "border-border bg-card hover:bg-muted/40"
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-semibold">{wf.name}</span>
                    {wf.is_default && <Badge variant="secondary">Default</Badge>}
                  </div>
                  <p className="mt-1 text-xs text-muted-foreground">
                    {wf.statuses.length} statuses · {wf.transitions.length} transitions
                  </p>
                  {canManage && (
                    <div className="mt-2 flex gap-2">
                      {!wf.is_default && (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={(e) => {
                            e.stopPropagation();
                            setDefaultMutation.mutate(wf.id);
                          }}
                        >
                          Set Default
                        </Button>
                      )}
                      {!wf.is_default && (
                        <Button
                          size="sm"
                          variant="outline"
                          onClick={(e) => {
                            e.stopPropagation();
                            archiveWfMutation.mutate(wf.id);
                          }}
                        >
                          <Archive className="h-3.5 w-3.5" />
                        </Button>
                      )}
                    </div>
                  )}
                </div>
              ))}
            </CardContent>
          </Card>

          {canManage && (
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Create Workflow</CardTitle>
              </CardHeader>
              <CardContent>
                <form onSubmit={handleCreateWf} className="space-y-3">
                  <Input
                    placeholder="Workflow name (e.g. Strict Release)"
                    value={newWfName}
                    onChange={(e) => setNewWfName(e.target.value)}
                    required
                  />
                  <Input
                    placeholder="Description (optional)"
                    value={newWfDesc}
                    onChange={(e) => setNewWfDesc(e.target.value)}
                  />
                  <label className="flex items-center gap-2 text-xs text-foreground">
                    <input
                      type="checkbox"
                      checked={newWfDefault}
                      onChange={(e) => setNewWfDefault(e.target.checked)}
                    />
                    Make project default workflow
                  </label>
                  <Button type="submit" size="sm" disabled={createWfMutation.isPending}>
                    <Plus className="mr-1 h-4 w-4" />
                    Create Workflow
                  </Button>
                </form>
              </CardContent>
            </Card>
          )}
        </div>

        <div className="space-y-6 lg:col-span-8">
          {activeWf ? (
            <>
              <Card>
                <CardHeader>
                  <CardTitle className="text-base">
                    Statuses in "{activeWf.name}" ({activeWf.statuses.length})
                  </CardTitle>
                </CardHeader>
                <CardContent className="space-y-4">
                  <div className="grid gap-2 sm:grid-cols-2">
                    {activeWf.statuses.map((st) => (
                      <div
                        key={st.id}
                        className="flex items-center justify-between rounded-md border px-3 py-2"
                      >
                        <div>
                          <div className="flex items-center gap-2">
                            <span
                              className="inline-block h-2.5 w-2.5 rounded-full"
                              style={{ backgroundColor: st.color }}
                            />
                            <span className="text-sm font-medium">{st.name}</span>
                            {st.is_initial && <Badge variant="outline">Initial</Badge>}
                          </div>
                          <div className="mt-1 flex items-center gap-2 text-xs text-muted-foreground">
                            <span className="font-mono">{st.status_key}</span>
                            <span>·</span>
                            <span>{st.category}</span>
                          </div>
                        </div>
                        {canManage && activeWf.statuses.length > 1 && (
                          <Button
                            size="sm"
                            variant="outline"
                            aria-label={`Delete status ${st.name}`}
                            onClick={() => deleteStatusMutation.mutate(st.id)}
                          >
                            <Trash2 className="h-3.5 w-3.5 text-destructive" />
                          </Button>
                        )}
                      </div>
                    ))}
                  </div>

                  {canManage && (
                    <form
                      onSubmit={handleAddStatus}
                      className="grid gap-2 rounded-lg border border-border bg-muted/40 p-3 sm:grid-cols-5"
                    >
                      <Input
                        placeholder="Status name"
                        value={stName}
                        onChange={(e) => setStName(e.target.value)}
                        required
                      />
                      <Input
                        placeholder="KEY (e.g. QA_REVIEW)"
                        value={stKey}
                        onChange={(e) => setStKey(e.target.value.toUpperCase())}
                        required
                      />
                      <select
                        aria-label="Status Category"
                        className="h-9 rounded-md border border-input bg-card px-2 py-1.5 text-sm text-foreground"
                        value={stCategory}
                        onChange={(e) => setStCategory(e.target.value as StatusCategory)}
                      >
                        <option value="TO_DO">TO_DO</option>
                        <option value="IN_PROGRESS">IN_PROGRESS</option>
                        <option value="DONE">DONE</option>
                      </select>
                      <Input
                        type="color"
                        aria-label="Status Color"
                        value={stColor}
                        onChange={(e) => setStColor(e.target.value)}
                      />
                      <Button type="submit" size="sm" disabled={addStatusMutation.isPending}>
                        <Plus className="mr-1 h-4 w-4" />
                        Add Status
                      </Button>
                    </form>
                  )}
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle className="text-base">
                    Transitions & Guard Validators ({activeWf.transitions.length})
                  </CardTitle>
                </CardHeader>
                <CardContent className="space-y-4">
                  {activeWf.transitions.length === 0 ? (
                    <p className="text-sm text-muted-foreground">No transitions configured yet.</p>
                  ) : (
                    <div className="space-y-2">
                      {activeWf.transitions.map((tr) => {
                        const fromSt = tr.from_status_id ? statusMap.get(tr.from_status_id) : null;
                        const toSt = statusMap.get(tr.to_status_id);
                        return (
                          <div
                            key={tr.id}
                            className="flex flex-wrap items-center justify-between gap-3 rounded-md border p-3"
                          >
                            <div className="space-y-1">
                              <div className="flex flex-wrap items-center gap-2 text-sm font-medium">
                                <span>{tr.name}</span>
                                <Badge variant="outline">
                                  {fromSt ? fromSt.status_key : "ANY STATUS"}
                                </Badge>
                                <ArrowRight className="h-3.5 w-3.5 text-muted-foreground" />
                                <Badge>{toSt?.status_key || "TARGET"}</Badge>
                              </div>
                              <div className="flex flex-wrap gap-2 text-xs text-muted-foreground">
                                <span>Roles: {tr.allowed_roles.join(", ") || "All"}</span>
                                {tr.required_fields.length > 0 && (
                                  <span>· Required: {tr.required_fields.join(", ")}</span>
                                )}
                                {Boolean(tr.conditions.only_assignee) && <span>· Only Assignee</span>}
                                {Boolean(tr.conditions.require_unblocked) && (
                                  <span>· Must Be Unblocked</span>
                                )}
                                {Boolean(tr.conditions.disallow_subtasks_open) && (
                                  <span>· Subtasks Done</span>
                                )}
                              </div>
                            </div>
                            {canManage && (
                              <Button
                                size="sm"
                                variant="outline"
                                aria-label={`Delete transition ${tr.name}`}
                                onClick={() => deleteTransitionMutation.mutate(tr.id)}
                              >
                                <Trash2 className="h-3.5 w-3.5 text-destructive" />
                              </Button>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}

                  {canManage && (
                    <form
                      onSubmit={handleAddTransition}
                      className="space-y-3 rounded-lg border border-border bg-muted/40 p-4"
                    >
                      <h4 className="text-sm font-semibold text-foreground">Add Transition Rule</h4>
                      <div className="grid gap-2 sm:grid-cols-3">
                        <Input
                          placeholder="Transition name (e.g. Send to QA)"
                          value={trName}
                          onChange={(e) => setTrName(e.target.value)}
                          required
                        />
                        <select
                          aria-label="From Status"
                          className="h-9 rounded-md border border-input bg-card px-2 py-1.5 text-sm text-foreground"
                          value={trFromId}
                          onChange={(e) => setTrFromId(e.target.value)}
                        >
                          <option value="">Any Status (Global)</option>
                          {activeWf.statuses.map((s) => (
                            <option key={s.id} value={s.id}>
                              From: {s.name} ({s.status_key})
                            </option>
                          ))}
                        </select>
                        <select
                          aria-label="To Status"
                          className="h-9 rounded-md border border-input bg-card px-2 py-1.5 text-sm text-foreground"
                          value={trToId}
                          onChange={(e) => setTrToId(e.target.value)}
                          required
                        >
                          <option value="">Select target status...</option>
                          {activeWf.statuses.map((s) => (
                            <option key={s.id} value={s.id}>
                              To: {s.name} ({s.status_key})
                            </option>
                          ))}
                        </select>
                      </div>

                      <div className="grid gap-3 sm:grid-cols-2">
                        <div>
                          <p className="mb-1 text-xs font-medium text-foreground">Allowed Project Roles</p>
                          <div className="flex flex-wrap gap-2">
                            {PROJECT_ROLES.map((r) => (
                              <label key={r} className="flex items-center gap-1 text-xs text-foreground">
                                <input
                                  type="checkbox"
                                  checked={trRoles.includes(r)}
                                  onChange={() => toggleRole(r)}
                                />
                                {r}
                              </label>
                            ))}
                          </div>
                        </div>

                        <div>
                          <p className="mb-1 text-xs font-medium text-foreground">Required Fields</p>
                          <div className="flex flex-wrap gap-2">
                            {REQUIRED_FIELD_OPTIONS.map((f) => (
                              <label key={f.key} className="flex items-center gap-1 text-xs">
                                <input
                                  type="checkbox"
                                  checked={trReqFields.includes(f.key)}
                                  onChange={() => toggleReqField(f.key)}
                                />
                                {f.label}
                              </label>
                            ))}
                          </div>
                        </div>
                      </div>

                      <div className="flex flex-wrap gap-4 text-xs">
                        <label className="flex items-center gap-1.5">
                          <input
                            type="checkbox"
                            checked={trOnlyAssignee}
                            onChange={(e) => setTrOnlyAssignee(e.target.checked)}
                          />
                          Require current user is assignee
                        </label>
                        <label className="flex items-center gap-1.5">
                          <input
                            type="checkbox"
                            checked={trRequireUnblocked}
                            onChange={(e) => setTrRequireUnblocked(e.target.checked)}
                          />
                          Require no open blockers
                        </label>
                        <label className="flex items-center gap-1.5">
                          <input
                            type="checkbox"
                            checked={trDisallowOpenSubs}
                            onChange={(e) => setTrDisallowOpenSubs(e.target.checked)}
                          />
                          Disallow open subtasks
                        </label>
                      </div>

                      <div className="flex flex-wrap gap-2">
                        <Input
                          className="flex-1"
                          placeholder="Custom validation failure message (optional)"
                          value={trMessage}
                          onChange={(e) => setTrMessage(e.target.value)}
                        />
                        <Button type="submit" size="sm" disabled={addTransitionMutation.isPending}>
                          <Plus className="mr-1 h-4 w-4" />
                          Save Transition
                        </Button>
                      </div>
                    </form>
                  )}
                </CardContent>
              </Card>
            </>
          ) : (
            <Card>
              <CardContent className="py-10 text-center text-sm text-muted-foreground">
                No workflows found for this project.
              </CardContent>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
