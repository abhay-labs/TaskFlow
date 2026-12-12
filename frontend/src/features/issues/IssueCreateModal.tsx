import { FormEvent, useMemo, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { X } from "lucide-react";
import { CustomFieldInputs } from "@/components/common/CustomFieldInputs";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiRequestError } from "@/services/api-client";
import { stage3Api } from "@/services/stage3-api";
import type { ProjectMemberRead } from "@/types/stage2";
import type {
  ComponentRead,
  CustomFieldDefinitionRead,
  IssuePriority,
  IssueRead,
  IssueType,
  LabelRead,
} from "@/types/stage3";

interface IssueCreateModalProps {
  open: boolean;
  orgId: string;
  projectId: string;
  isGuest: boolean;
  canAssign: boolean;
  defaultParent?: { id: string; issue_key: string; defaultType?: IssueType } | null;
  members: ProjectMemberRead[];
  labels: LabelRead[];
  components: ComponentRead[];
  customFields: CustomFieldDefinitionRead[];
  parentCandidates: IssueRead[];
  onClose: () => void;
  onCreated: (issue: IssueRead) => void;
}

export function IssueCreateModal({
  open,
  orgId,
  projectId,
  isGuest,
  canAssign,
  defaultParent = null,
  members,
  labels,
  components,
  customFields,
  parentCandidates,
  onClose,
  onCreated,
}: IssueCreateModalProps) {
  const [summary, setSummary] = useState("");
  const [description, setDescription] = useState("");
  const [issueType, setIssueType] = useState<IssueType>(defaultParent?.defaultType ?? "TASK");
  const [priority, setPriority] = useState<IssuePriority>("MEDIUM");
  const [assigneeId, setAssigneeId] = useState("");
  const [parentId, setParentId] = useState(defaultParent?.id ?? "");
  const [dueDate, setDueDate] = useState("");
  const [estimateMinutes, setEstimateMinutes] = useState("");
  const [selectedLabelIds, setSelectedLabelIds] = useState<string[]>([]);
  const [selectedCompIds, setSelectedCompIds] = useState<string[]>([]);
  const [cfValues, setCfValues] = useState<Record<string, unknown>>({});
  const [error, setError] = useState<string | null>(null);

  const validParents = useMemo(() => {
    if (issueType === "EPIC") return [];
    if (issueType === "SUBTASK") {
      return parentCandidates.filter((i) => ["STORY", "TASK", "BUG"].includes(i.issue_type));
    }
    return parentCandidates.filter((i) => i.issue_type === "EPIC");
  }, [issueType, parentCandidates]);

  const createMutation = useMutation({
    mutationFn: () =>
      stage3Api.createIssue(orgId, projectId, {
        summary: summary.trim(),
        description: description.trim() || undefined,
        issue_type: issueType,
        priority,
        assignee_id: canAssign && assigneeId ? assigneeId : null,
        parent_id: issueType !== "EPIC" && parentId ? parentId : null,
        due_date: dueDate || null,
        original_estimate_minutes: estimateMinutes ? Number(estimateMinutes) : null,
        label_ids: selectedLabelIds,
        component_ids: selectedCompIds,
        custom_fields: cfValues,
      }),
    onSuccess: (created) => {
      setSummary("");
      setDescription("");
      setCfValues({});
      setError(null);
      onCreated(created);
    },
    onError: (err) => {
      setError(err instanceof ApiRequestError ? err.message : "Failed to create issue.");
    },
  });

  if (!open) return null;

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    if (summary.trim().length < 2) {
      setError("Summary must be at least 2 characters.");
      return;
    }
    createMutation.mutate();
  }

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Create Issue"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/40 p-4"
    >
      <div className="max-h-[90vh] w-full max-w-2xl overflow-y-auto rounded-xl border border-slate-200 bg-white p-6 shadow-2xl">
        <div className="flex items-center justify-between border-b pb-3">
          <h2 className="text-lg font-semibold text-slate-900">Create Issue</h2>
          <button
            type="button"
            aria-label="Close create issue dialog"
            onClick={onClose}
            className="rounded p-1 text-slate-500 hover:bg-slate-100"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          {error && (
            <p className="rounded border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">
              {error}
            </p>
          )}

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">Issue Type</label>
              <select
                aria-label="Issue Type"
                value={issueType}
                onChange={(e) => {
                  const next = e.target.value as IssueType;
                  setIssueType(next);
                  if (next === "EPIC") setParentId("");
                }}
                className="h-9 w-full rounded-md border border-input bg-background px-2.5 text-sm"
              >
                {!isGuest && <option value="EPIC">EPIC</option>}
                <option value="STORY">STORY</option>
                <option value="TASK">TASK</option>
                <option value="BUG">BUG</option>
                <option value="SUBTASK">SUBTASK</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">Priority</label>
              <select
                aria-label="Priority"
                value={priority}
                onChange={(e) => setPriority(e.target.value as IssuePriority)}
                className="h-9 w-full rounded-md border border-input bg-background px-2.5 text-sm"
              >
                <option value="HIGHEST">HIGHEST</option>
                <option value="HIGH">HIGH</option>
                <option value="MEDIUM">MEDIUM</option>
                <option value="LOW">LOW</option>
                <option value="LOWEST">LOWEST</option>
              </select>
            </div>
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">Summary *</label>
            <Input
              required
              placeholder="Concise action-oriented title"
              value={summary}
              onChange={(e) => setSummary(e.target.value)}
            />
          </div>

          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">Description</label>
            <textarea
              rows={3}
              placeholder="Context, reproduction steps, acceptance notes..."
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
            />
          </div>

          <div className="grid gap-3 sm:grid-cols-3">
            {canAssign && (
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">Assignee</label>
                <select
                  aria-label="Assignee"
                  value={assigneeId}
                  onChange={(e) => setAssigneeId(e.target.value)}
                  className="h-9 w-full rounded-md border border-input bg-background px-2 text-sm"
                >
                  <option value="">Unassigned</option>
                  {members.map((m) => (
                    <option key={m.user_id} value={m.user_id}>
                      {m.full_name} ({m.role})
                    </option>
                  ))}
                </select>
              </div>
            )}

            {issueType !== "EPIC" && (
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-700">
                  Parent {issueType === "SUBTASK" ? "*" : "(Optional Epic)"}
                </label>
                <select
                  aria-label="Parent Issue"
                  required={issueType === "SUBTASK"}
                  value={parentId}
                  onChange={(e) => setParentId(e.target.value)}
                  className="h-9 w-full rounded-md border border-input bg-background px-2 text-sm"
                >
                  <option value="">None</option>
                  {validParents.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.issue_key} — {p.summary}
                    </option>
                  ))}
                </select>
              </div>
            )}

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">Due Date</label>
              <Input type="date" value={dueDate} onChange={(e) => setDueDate(e.target.value)} />
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                Original Estimate (min)
              </label>
              <Input
                type="number"
                min={0}
                placeholder="120"
                value={estimateMinutes}
                onChange={(e) => setEstimateMinutes(e.target.value)}
              />
            </div>
          </div>

          {labels.length > 0 && (
            <div>
              <p className="mb-1 text-xs font-medium text-slate-700">Labels</p>
              <div className="flex flex-wrap gap-2">
                {labels.map((lbl) => {
                  const active = selectedLabelIds.includes(lbl.id);
                  return (
                    <button
                      key={lbl.id}
                      type="button"
                      onClick={() =>
                        setSelectedLabelIds((prev) =>
                          active ? prev.filter((id) => id !== lbl.id) : [...prev, lbl.id],
                        )
                      }
                      className={`rounded-full border px-2.5 py-0.5 text-xs ${
                        active ? "border-primary bg-primary/10 font-medium text-primary" : "bg-white"
                      }`}
                    >
                      {lbl.name}
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {components.length > 0 && (
            <div>
              <p className="mb-1 text-xs font-medium text-slate-700">Components</p>
              <div className="flex flex-wrap gap-2">
                {components.map((comp) => {
                  const active = selectedCompIds.includes(comp.id);
                  return (
                    <button
                      key={comp.id}
                      type="button"
                      onClick={() =>
                        setSelectedCompIds((prev) =>
                          active ? prev.filter((id) => id !== comp.id) : [...prev, comp.id],
                        )
                      }
                      className={`rounded border px-2.5 py-0.5 text-xs ${
                        active ? "border-primary bg-primary/10 font-medium text-primary" : "bg-white"
                      }`}
                    >
                      {comp.name}
                    </button>
                  );
                })}
              </div>
            </div>
          )}

          {customFields.length > 0 && (
            <div className="border-t pt-3">
              <p className="mb-2 text-xs font-semibold uppercase text-muted-foreground">
                Project Custom Fields
              </p>
              <CustomFieldInputs
                definitions={customFields}
                values={cfValues}
                onChange={(k, v) => setCfValues((prev) => ({ ...prev, [k]: v }))}
              />
            </div>
          )}

          <div className="flex justify-end gap-2 border-t pt-4">
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" disabled={createMutation.isPending}>
              {createMutation.isPending ? "Creating..." : "Create Issue"}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
}
