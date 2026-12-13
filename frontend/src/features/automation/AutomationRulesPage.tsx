import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  ArrowLeft,
  Pencil,
  Plus,
  Power,
  Trash2,
  Zap,
} from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useAuth } from "@/features/auth/AuthContext";
import { ExecutionHistoryPanel } from "@/features/automation/ExecutionHistoryPanel";
import { RuleBuilderModal } from "@/features/automation/RuleBuilderModal";
import { stage3Api } from "@/services/stage3-api";
import { stage4Api } from "@/services/stage4-api";
import { stage7AutomationApi } from "@/services/stage7-api";
import { taskflowApi } from "@/services/taskflow-api";
import type { AutomationRule, AutomationRuleCreatePayload } from "@/types/stage7";

export function AutomationRulesPage() {
  const { projectId } = useParams();
  const [searchParams] = useSearchParams();
  const { activeOrgId, hasOrgPermission } = useAuth();
  const orgId = searchParams.get("org") || activeOrgId;
  const queryClient = useQueryClient();

  const [tab, setTab] = useState<"rules" | "executions">("rules");
  const [modalOpen, setModalOpen] = useState(false);
  const [editingRule, setEditingRule] = useState<AutomationRule | null>(null);
  const [execRuleFilter, setExecRuleFilter] = useState<string>("");
  const [execStatusFilter, setExecStatusFilter] = useState<string>("");
  const [execPage, setExecPage] = useState<number>(1);
  const [actionErr, setActionErr] = useState<string | null>(null);
  const [actionBanner, setActionBanner] = useState<string | null>(null);

  const isProjectScope = Boolean(projectId);

  const { data: project, isLoading: projLoading } = useQuery({
    queryKey: ["project-detail", orgId, projectId],
    queryFn: () => stage3Api.getProject(orgId!, projectId!),
    enabled: Boolean(orgId && projectId),
  });

  const canManage = isProjectScope
    ? Boolean(project?.my_permissions.includes("project:manage_automation"))
    : hasOrgPermission("org:manage_automation");

  const { data: labels = [] } = useQuery({
    queryKey: ["project-labels", orgId, projectId],
    queryFn: () => stage3Api.listLabels(orgId!, projectId!),
    enabled: Boolean(orgId && projectId && canManage),
  });

  const { data: members = [] } = useQuery({
    queryKey: ["project-members", orgId, projectId],
    queryFn: () => taskflowApi.listProjectMembers(orgId!, projectId!),
    enabled: Boolean(orgId && projectId && canManage),
  });

  const { data: orgMembersPage } = useQuery({
    queryKey: ["org-members-list", orgId],
    queryFn: () => taskflowApi.listOrgMembers(orgId!, { page: 1 }),
    enabled: Boolean(orgId && !isProjectScope && canManage && hasOrgPermission("org:view_directory")),
  });

  const { data: workflows = [] } = useQuery({
    queryKey: ["project-workflows", orgId, projectId],
    queryFn: () => stage4Api.listWorkflows(orgId!, projectId!),
    enabled: Boolean(orgId && projectId && canManage),
  });

  const {
    data: rules = [],
    isLoading: rulesLoading,
    isError: rulesError,
    error: rulesErrObj,
  } = useQuery({
    queryKey: ["automation-rules", orgId, projectId || "org"],
    queryFn: () => stage7AutomationApi.listRules(orgId!, projectId),
    enabled: Boolean(orgId && canManage),
  });

  const { data: executionsPage } = useQuery({
    queryKey: [
      "automation-executions",
      orgId,
      projectId || "org",
      execRuleFilter,
      execStatusFilter,
      execPage,
    ],
    queryFn: () =>
      stage7AutomationApi.listExecutions(orgId!, {
        projectId,
        ruleId: execRuleFilter || undefined,
        status: execStatusFilter || undefined,
        page: execPage,
        pageSize: 20,
      }),
    enabled: Boolean(orgId && canManage && tab === "executions"),
  });

  const rulesById = useMemo(() => {
    const m = new Map<string, AutomationRule>();
    for (const r of rules) m.set(r.id, r);
    return m;
  }, [rules]);

  const projectStatusOptions = useMemo(() => {
    const seen = new Set<string>();
    const opts: { id: string; label: string }[] = [];
    for (const wf of workflows) {
      for (const st of wf.statuses) {
        if (!seen.has(st.status_key)) {
          seen.add(st.status_key);
          opts.push({ id: st.status_key, label: `${st.name} (${st.status_key})` });
        }
      }
    }
    return opts;
  }, [workflows]);

  const saveMutation = useMutation({
    mutationFn: (payload: AutomationRuleCreatePayload) => {
      if (editingRule) {
        return stage7AutomationApi.updateRule(orgId!, editingRule.id, payload, projectId);
      }
      return stage7AutomationApi.createRule(orgId!, payload, projectId);
    },
    onSuccess: () => {
      setModalOpen(false);
      setEditingRule(null);
      setActionErr(null);
      setActionBanner(editingRule ? "Automation rule updated." : "Automation rule created.");
      queryClient.invalidateQueries({ queryKey: ["automation-rules", orgId, projectId || "org"] });
    },
    onError: (err) => {
      setActionErr(err instanceof Error ? err.message : "Failed to save rule.");
    },
  });

  const toggleMutation = useMutation({
    mutationFn: ({ id, nextEnabled }: { id: string; nextEnabled: boolean }) =>
      stage7AutomationApi.toggleRule(orgId!, id, nextEnabled, projectId),
    onSuccess: (updated) => {
      setActionErr(null);
      setActionBanner(
        `Rule '${updated.name}' is now ${updated.is_enabled ? "enabled" : "disabled"}.`,
      );
      queryClient.invalidateQueries({ queryKey: ["automation-rules", orgId, projectId || "org"] });
    },
    onError: (err) => {
      setActionErr(err instanceof Error ? err.message : "Toggle failed.");
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (id: string) => stage7AutomationApi.deleteRule(orgId!, id, projectId),
    onSuccess: () => {
      setActionErr(null);
      setActionBanner("Automation rule deleted.");
      queryClient.invalidateQueries({ queryKey: ["automation-rules", orgId, projectId || "org"] });
    },
    onError: (err) => {
      setActionErr(err instanceof Error ? err.message : "Delete failed.");
    },
  });

  const retryMutation = useMutation({
    mutationFn: (executionId: string) =>
      stage7AutomationApi.retryExecution(orgId!, executionId, projectId),
    onSuccess: () => {
      setActionErr(null);
      setActionBanner("Retry event queued on automation worker.");
      queryClient.invalidateQueries({ queryKey: ["automation-executions", orgId] });
    },
    onError: (err) => {
      setActionErr(err instanceof Error ? err.message : "Retry failed.");
    },
  });

  if (!orgId) return <p className="text-sm text-muted-foreground">Select an organization first.</p>;
  if (isProjectScope && projLoading) {
    return <p className="text-sm text-muted-foreground">Loading project automation settings...</p>;
  }
  if (!canManage) {
    return (
      <Card className="border-destructive/30">
        <CardHeader>
          <CardTitle className="text-destructive">Access Restricted</CardTitle>
        </CardHeader>
        <CardContent className="text-sm text-muted-foreground">
          {isProjectScope
            ? "Project Admin or Organization Admin permission is required to manage project automation."
            : "Organization Admin or Owner permission is required to manage organization automation."}
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          {isProjectScope && project && (
            <Link
              to={`/projects/${project.id}?org=${encodeURIComponent(orgId)}`}
              className="mb-1 inline-flex items-center gap-1 text-xs font-medium text-muted-foreground hover:text-foreground transition-colors"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              Back to {project.key}
            </Link>
          )}
          <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight text-foreground">
            <Zap className="h-6 w-6 text-primary" />
            {isProjectScope && project ? `${project.key} · Automation Rules` : "Organization Automation"}
          </h1>
          <p className="text-sm text-muted-foreground">
            Declarative workflow automation with recursion guardrails (max depth 3), loop protection, and execution history.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex gap-1 rounded-xl border border-border bg-card p-1">
            <button
              type="button"
              onClick={() => setTab("rules")}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                tab === "rules"
                  ? "bg-primary text-primary-foreground shadow-xs"
                  : "text-muted-foreground hover:bg-muted hover:text-foreground"
              }`}
            >
              Rules ({rules.length})
            </button>
            <button
              type="button"
              onClick={() => {
                setExecRuleFilter("");
                setTab("executions");
              }}
              className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                tab === "executions"
                  ? "bg-primary text-primary-foreground shadow-xs"
                  : "text-muted-foreground hover:bg-muted hover:text-foreground"
              }`}
            >
              Execution History
            </button>
          </div>
          <Button
            type="button"
            size="sm"
            onClick={() => {
              setEditingRule(null);
              setActionErr(null);
              setModalOpen(true);
            }}
          >
            <Plus className="h-4 w-4" /> New Rule
          </Button>
        </div>
      </div>

      {actionBanner && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-800 dark:border-emerald-800/70 dark:bg-emerald-950/50 dark:text-emerald-200">
          {actionBanner}
        </div>
      )}
      {(rulesError || (!modalOpen && actionErr)) && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/10 px-3.5 py-2.5 text-xs text-destructive">
          {(!modalOpen && actionErr) || (rulesErrObj instanceof Error ? rulesErrObj.message : "Failed loading rules.")}
        </div>
      )}

      {tab === "rules" && (
        rulesLoading ? (
          <Card>
            <CardContent className="py-10 text-center text-sm text-muted-foreground">
              Loading automation rules...
            </CardContent>
          </Card>
        ) : rules.length === 0 ? (
          <Card>
            <CardContent className="py-12 text-center text-sm text-muted-foreground">
              No automation rules configured yet. Click &ldquo;New Rule&rdquo; to automate triage, transitions, comments, or alerts.
            </CardContent>
          </Card>
        ) : (
          <div className="space-y-3">
            {rules.map((rule) => (
              <Card key={rule.id} className={!rule.is_enabled ? "opacity-80" : ""}>
                <CardContent className="flex flex-wrap items-start justify-between gap-4 pt-4">
                  <div className="space-y-1.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-foreground">{rule.name}</span>
                      <Badge variant="outline">{rule.trigger_event}</Badge>
                      <Badge variant={rule.is_enabled ? "default" : "secondary"}>
                        {rule.is_enabled ? "Enabled" : "Disabled"}
                      </Badge>
                      {rule.project_id === null && (
                        <Badge variant="outline">Org-Wide</Badge>
                      )}
                      {rule.disabled_reason && (
                        <Badge variant="destructive" className="gap-1">
                          <AlertTriangle className="h-3 w-3" />
                          Circuit Open
                        </Badge>
                      )}
                    </div>
                    {rule.description && (
                      <p className="text-xs text-muted-foreground">{rule.description}</p>
                    )}
                    {rule.disabled_reason && (
                      <p className="text-xs text-destructive">{rule.disabled_reason}</p>
                    )}
                    <p className="text-[11px] text-muted-foreground">
                      Conditions: {rule.condition_json?.rules?.length || 0} ({rule.condition_json?.op || "AND"}) ·{" "}
                      Actions: {rule.actions_json?.map((a) => a.type).join(" → ")} · Scope: {rule.execution_scope}
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5">
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() => {
                        setExecRuleFilter(rule.id);
                        setExecPage(1);
                        setTab("executions");
                      }}
                    >
                      History
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      onClick={() =>
                        toggleMutation.mutate({ id: rule.id, nextEnabled: !rule.is_enabled })
                      }
                    >
                      <Power className="h-3.5 w-3.5" />
                      {rule.is_enabled ? "Disable" : "Enable"}
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      aria-label={`Edit ${rule.name}`}
                      onClick={() => {
                        setEditingRule(rule);
                        setActionErr(null);
                        setModalOpen(true);
                      }}
                    >
                      <Pencil className="h-3.5 w-3.5" />
                    </Button>
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      aria-label={`Delete ${rule.name}`}
                      onClick={() => deleteMutation.mutate(rule.id)}
                    >
                      <Trash2 className="h-3.5 w-3.5 text-destructive" />
                    </Button>
                  </div>
                </CardContent>
              </Card>
            ))}
          </div>
        )
      )}

      {tab === "executions" && executionsPage && (
        <ExecutionHistoryPanel
          executions={executionsPage.items}
          rulesById={rulesById}
          isProjectScope={isProjectScope}
          total={executionsPage.total}
          page={executionsPage.page}
          totalPages={executionsPage.total_pages}
          statusFilter={execStatusFilter}
          onStatusFilterChange={(st) => {
            setExecStatusFilter(st);
            setExecPage(1);
          }}
          onPageChange={setExecPage}
          onRetry={(id) => retryMutation.mutate(id)}
          retryingId={retryMutation.isPending ? retryMutation.variables ?? null : null}
        />
      )}

      {modalOpen && (
        <RuleBuilderModal
          existing={editingRule}
          projectLabels={labels.map((l) => ({ id: l.id, label: l.name }))}
          projectMembers={
            isProjectScope
              ? members
                  .filter((m) => m.role !== "GUEST")
                  .map((m) => ({ id: m.user_id, label: m.full_name }))
              : (orgMembersPage?.items ?? [])
                  .filter((m) => m.status === "ACTIVE" && m.role !== "GUEST")
                  .map((m) => ({ id: m.user_id, label: `${m.full_name} (${m.email})` }))
          }
          projectStatuses={projectStatusOptions}
          isSubmitting={saveMutation.isPending}
          errorMessage={actionErr}
          onClose={() => {
            setModalOpen(false);
            setEditingRule(null);
          }}
          onSubmit={(payload) => saveMutation.mutate(payload)}
        />
      )}
    </div>
  );
}
