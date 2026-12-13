import { FormEvent, useState } from "react";
import { Plus, Trash2, X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import type {
  AutomationAction,
  AutomationRule,
  AutomationRuleCreatePayload,
  AutomationTriggerEvent,
  ConditionField,
  ConditionGroup,
  ConditionOperator,
} from "@/types/stage7";

interface OptionItem {
  id: string;
  label: string;
}

interface RuleBuilderModalProps {
  existing?: AutomationRule | null;
  projectLabels?: OptionItem[];
  projectMembers?: OptionItem[];
  projectStatuses?: OptionItem[];
  isSubmitting: boolean;
  errorMessage: string | null;
  onClose: () => void;
  onSubmit: (payload: AutomationRuleCreatePayload) => void;
}

const MAX_AST_DEPTH = 3;
const MAX_PREDICATES = 20;

const TRIGGERS: { value: AutomationTriggerEvent; label: string }[] = [
  { value: "ISSUE_CREATED", label: "Issue Created" },
  { value: "ISSUE_UPDATED", label: "Issue Updated" },
  { value: "ISSUE_STATUS_CHANGED", label: "Issue Status Changed" },
  { value: "ISSUE_ASSIGNED", label: "Issue Assigned" },
  { value: "ISSUE_PRIORITY_CHANGED", label: "Issue Priority Changed" },
  { value: "ISSUE_DUE_DATE_CHANGED", label: "Issue Due Date Changed" },
  { value: "COMMENT_CREATED", label: "Comment Created" },
];

const CONDITION_FIELDS: { value: ConditionField; label: string }[] = [
  { value: "issue_type", label: "Issue Type" },
  { value: "priority", label: "Priority" },
  { value: "status_key", label: "Status Key" },
  { value: "status_category", label: "Status Category" },
  { value: "assignee_id", label: "Assignee ID" },
  { value: "reporter_id", label: "Reporter ID" },
  { value: "story_points", label: "Story Points" },
  { value: "due_date", label: "Due Date" },
  { value: "labels", label: "Labels" },
  { value: "comment_visibility", label: "Comment Visibility" },
  { value: "new_status_key", label: "New Status Key" },
  { value: "old_status_key", label: "Old Status Key" },
  { value: "new_priority", label: "New Priority" },
  { value: "old_priority", label: "Old Priority" },
];

const CONDITION_OPS: { value: ConditionOperator; label: string }[] = [
  { value: "eq", label: "Equals" },
  { value: "neq", label: "Not Equals" },
  { value: "in", label: "In List (comma-separated)" },
  { value: "not_in", label: "Not In List (comma-separated)" },
  { value: "contains", label: "Contains" },
  { value: "is_empty", label: "Is Empty" },
  { value: "is_not_empty", label: "Is Not Empty" },
  { value: "changed_to", label: "Changed To" },
  { value: "changed_from", label: "Changed From" },
  { value: "gt", label: "Greater Than" },
  { value: "gte", label: "Greater or Equal" },
  { value: "lt", label: "Less Than" },
  { value: "lte", label: "Less or Equal" },
];

function cloneGroup(group?: ConditionGroup | null): ConditionGroup {
  if (!group || group.kind !== "group") {
    return { kind: "group", op: "AND", rules: [] };
  }
  return {
    kind: "group",
    op: group.op === "OR" ? "OR" : "AND",
    rules: Array.isArray(group.rules)
      ? group.rules.map((child) =>
          child.kind === "group" ? cloneGroup(child) : { ...child },
        )
      : [],
  };
}

function measureAst(node: ConditionGroup, depth = 1): { maxDepth: number; predicates: number } {
  let maxDepth = depth;
  let predicates = 0;
  for (const child of node.rules) {
    if (child.kind === "predicate") {
      predicates += 1;
    } else {
      const sub = measureAst(child, depth + 1);
      maxDepth = Math.max(maxDepth, sub.maxDepth);
      predicates += sub.predicates;
    }
  }
  return { maxDepth, predicates };
}

function normalizeConditionGroup(node: ConditionGroup): ConditionGroup {
  return {
    kind: "group",
    op: node.op,
    rules: node.rules.map((child) => {
      if (child.kind === "group") {
        return normalizeConditionGroup(child);
      }
      if (child.op === "is_empty" || child.op === "is_not_empty") {
        return { kind: "predicate", field: child.field, op: child.op, value: null };
      }
      if (child.op === "in" || child.op === "not_in") {
        const listVal = Array.isArray(child.value)
          ? child.value
          : String(child.value || "")
              .split(",")
              .map((s) => s.trim())
              .filter(Boolean);
        return { kind: "predicate", field: child.field, op: child.op, value: listVal };
      }
      return { ...child };
    }),
  };
}

function ConditionGroupEditor({
  group,
  depth,
  totalPredicates,
  onChange,
  onRemove,
  onLimitError,
}: {
  group: ConditionGroup;
  depth: number;
  totalPredicates: number;
  onChange: (next: ConditionGroup) => void;
  onRemove?: () => void;
  onLimitError: (msg: string) => void;
}) {
  const addPredicate = () => {
    if (totalPredicates >= MAX_PREDICATES) {
      onLimitError(`Maximum ${MAX_PREDICATES} condition predicates permitted.`);
      return;
    }
    onChange({
      ...group,
      rules: [
        ...group.rules,
        { kind: "predicate", field: "priority", op: "eq", value: "HIGH" },
      ],
    });
  };

  const addSubGroup = () => {
    if (depth >= MAX_AST_DEPTH) {
      onLimitError(`Maximum condition nesting depth is ${MAX_AST_DEPTH}.`);
      return;
    }
    onChange({
      ...group,
      rules: [
        ...group.rules,
        { kind: "group", op: group.op === "AND" ? "OR" : "AND", rules: [] },
      ],
    });
  };

  return (
    <div
      className={`space-y-2.5 rounded-lg border p-3.5 ${
        depth === 1 ? "border-border bg-muted/40" : "border-primary/40 bg-card"
      }`}
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="font-semibold text-foreground">
            {depth === 1 ? "Conditions" : `Nested Group (Depth ${depth})`}
          </span>
          <select
            aria-label={depth === 1 ? "Condition combinator" : `Nested combinator depth ${depth}`}
            className="h-7 rounded border border-input bg-card px-2 text-xs text-foreground"
            value={group.op}
            onChange={(e) => onChange({ ...group, op: e.target.value as "AND" | "OR" })}
          >
            <option value="AND">Match ALL (AND)</option>
            <option value="OR">Match ANY (OR)</option>
          </select>
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <Button type="button" size="sm" variant="outline" onClick={addPredicate}>
            <Plus className="h-3.5 w-3.5" /> Add Condition
          </Button>
          {depth < MAX_AST_DEPTH && (
            <Button type="button" size="sm" variant="outline" onClick={addSubGroup}>
              <Plus className="h-3.5 w-3.5" /> Add Sub-Group
            </Button>
          )}
          {onRemove && (
            <button
              type="button"
              onClick={onRemove}
              className="rounded p-1 text-destructive hover:bg-destructive/10"
              aria-label={`Remove nested group depth ${depth}`}
            >
              <Trash2 className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>

      {group.rules.length === 0 ? (
        <p className="text-muted-foreground">
          {depth === 1
            ? "No conditions — rule executes on every matching trigger."
            : "Empty sub-group — add conditions or remove it."}
        </p>
      ) : (
        <div className="space-y-2">
          {group.rules.map((child, idx) => {
            if (child.kind === "group") {
              return (
                <ConditionGroupEditor
                  key={`grp-${depth}-${idx}`}
                  group={child}
                  depth={depth + 1}
                  totalPredicates={totalPredicates}
                  onChange={(updatedSub) => {
                    const nextRules = [...group.rules];
                    nextRules[idx] = updatedSub;
                    onChange({ ...group, rules: nextRules });
                  }}
                  onRemove={() =>
                    onChange({ ...group, rules: group.rules.filter((_, i) => i !== idx) })
                  }
                  onLimitError={onLimitError}
                />
              );
            }
            const pred = child;
            return (
              <div
                key={`pred-${depth}-${idx}`}
                className="flex flex-wrap items-center gap-2 rounded-lg border border-border bg-card p-2"
              >
                <select
                  aria-label={`Condition field ${depth}.${idx + 1}`}
                  className="h-8 rounded border border-input bg-card px-2 text-xs text-foreground"
                  value={pred.field}
                  onChange={(e) => {
                    const nextRules = [...group.rules];
                    nextRules[idx] = { ...pred, field: e.target.value as ConditionField };
                    onChange({ ...group, rules: nextRules });
                  }}
                >
                  {CONDITION_FIELDS.map((f) => (
                    <option key={f.value} value={f.value}>
                      {f.label}
                    </option>
                  ))}
                </select>
                <select
                  aria-label={`Condition operator ${depth}.${idx + 1}`}
                  className="h-8 rounded border border-input bg-card px-2 text-xs text-foreground"
                  value={pred.op}
                  onChange={(e) => {
                    const nextRules = [...group.rules];
                    nextRules[idx] = { ...pred, op: e.target.value as ConditionOperator };
                    onChange({ ...group, rules: nextRules });
                  }}
                >
                  {CONDITION_OPS.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.label}
                    </option>
                  ))}
                </select>
                {pred.op !== "is_empty" && pred.op !== "is_not_empty" && (
                  <Input
                    className="h-8 w-44 text-xs"
                    aria-label={`Condition value ${depth}.${idx + 1}`}
                    value={Array.isArray(pred.value) ? pred.value.join(", ") : String(pred.value ?? "")}
                    onChange={(e) => {
                      const nextRules = [...group.rules];
                      nextRules[idx] = { ...pred, value: e.target.value };
                      onChange({ ...group, rules: nextRules });
                    }}
                    placeholder="Value"
                  />
                )}
                <button
                  type="button"
                  onClick={() =>
                    onChange({ ...group, rules: group.rules.filter((_, i) => i !== idx) })
                  }
                  className="ml-auto rounded p-1 text-destructive hover:bg-destructive/10"
                  aria-label={`Remove condition ${depth}.${idx + 1}`}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

export function RuleBuilderModal({
  existing,
  projectLabels = [],
  projectMembers = [],
  projectStatuses = [],
  isSubmitting,
  errorMessage,
  onClose,
  onSubmit,
}: RuleBuilderModalProps) {
  const initialAst = cloneGroup(existing?.condition_json);
  const initialStats = measureAst(initialAst);
  const astLocked = initialStats.maxDepth > MAX_AST_DEPTH || initialStats.predicates > MAX_PREDICATES;

  const [name, setName] = useState(existing?.name || "");
  const [description, setDescription] = useState(existing?.description || "");
  const [triggerEvent, setTriggerEvent] = useState<AutomationTriggerEvent>(
    existing?.trigger_event || "ISSUE_CREATED",
  );
  const [priorityOrder, setPriorityOrder] = useState<number>(existing?.priority_order ?? 100);
  const [executionScope, setExecutionScope] = useState<"ALL_ISSUES" | "EXTERNAL_ONLY">(
    existing?.execution_scope || "ALL_ISSUES",
  );
  const [conditionGroup, setConditionGroup] = useState<ConditionGroup>(initialAst);
  const [actions, setActions] = useState<AutomationAction[]>(
    existing?.actions_json?.length
      ? existing.actions_json
      : [{ type: "UPDATE_FIELDS", priority: "HIGH" }],
  );
  const [localError, setLocalError] = useState<string | null>(null);

  const astStats = measureAst(conditionGroup);

  const addAction = (type: AutomationAction["type"]) => {
    if (actions.length >= 5) {
      setLocalError("Maximum 5 actions per automation rule.");
      return;
    }
    if (type === "UPDATE_FIELDS") {
      setActions([...actions, { type: "UPDATE_FIELDS", priority: "HIGH" }]);
    } else if (type === "CHANGE_STATUS") {
      setActions([
        ...actions,
        { type: "CHANGE_STATUS", target_status_key: projectStatuses[0]?.id || "IN_PROGRESS" },
      ]);
    } else if (type === "ASSIGN_ISSUE") {
      setActions([...actions, { type: "ASSIGN_ISSUE", mode: "REPORTER" }]);
    } else if (type === "ADD_COMMENT") {
      setActions([
        ...actions,
        { type: "ADD_COMMENT", content: "Automated update on {{issue.key}}", visibility: "INTERNAL" },
      ]);
    } else {
      setActions([
        ...actions,
        {
          type: "SEND_NOTIFICATION",
          recipient_mode: "ASSIGNEE",
          message: "Rule triggered for {{issue.key}}",
          visibility: "INTERNAL",
        },
      ]);
    }
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    setLocalError(null);
    if (!name.trim() || name.trim().length < 2) {
      setLocalError("Rule name must be at least 2 characters.");
      return;
    }
    if (actions.length === 0) {
      setLocalError("At least one action is required.");
      return;
    }
    for (const act of actions) {
      if (act.type === "ASSIGN_ISSUE" && act.mode === "USER" && !act.assignee_id) {
        setLocalError("Select a target member for 'Assign to Specific Member'.");
        return;
      }
      if (act.type === "SEND_NOTIFICATION" && act.recipient_mode === "USER" && !act.user_id) {
        setLocalError("Select a target member for 'Notify Specific Member'.");
        return;
      }
    }

    const finalCondition = astLocked
      ? cloneGroup(existing?.condition_json)
      : normalizeConditionGroup(conditionGroup);

    onSubmit({
      name: name.trim(),
      description: description.trim() || undefined,
      priority_order: priorityOrder,
      trigger_event: triggerEvent,
      execution_scope: executionScope,
      condition: finalCondition,
      actions,
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-[2px]">
      <Card className="max-h-[90vh] w-full max-w-3xl overflow-y-auto shadow-2xl">
        <CardHeader className="flex flex-row items-center justify-between border-b border-border pb-3.5">
          <CardTitle className="text-base font-semibold text-foreground">
            {existing ? `Edit Automation Rule: ${existing.name}` : "Create Automation Rule"}
          </CardTitle>
          <button
            type="button"
            aria-label="Close modal"
            onClick={onClose}
            className="rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
          >
            <X className="h-4 w-4" />
          </button>
        </CardHeader>

        <CardContent className="pt-4">
          <form onSubmit={handleSubmit} className="space-y-5 text-xs">
            {(localError || errorMessage) && (
              <div className="rounded-lg border border-destructive/30 bg-destructive/10 px-3 py-2 text-destructive">
                {localError || errorMessage}
              </div>
            )}

            <div className="grid gap-3 sm:grid-cols-2">
              <div>
                <label className="mb-1 block font-medium text-foreground">Rule Name</label>
                <Input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. Escalate High Priority Bugs"
                  required
                />
              </div>
              <div>
                <label className="mb-1 block font-medium text-foreground">Trigger Event</label>
                <select
                  aria-label="Trigger event"
                  className="h-9 w-full rounded-md border border-input bg-card px-2.5 text-xs text-foreground"
                  value={triggerEvent}
                  onChange={(e) => setTriggerEvent(e.target.value as AutomationTriggerEvent)}
                >
                  {TRIGGERS.map((t) => (
                    <option key={t.value} value={t.value}>
                      {t.label}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="mb-1 block font-medium text-foreground">Priority Order</label>
                <Input
                  type="number"
                  min={1}
                  max={10000}
                  value={priorityOrder}
                  onChange={(e) => setPriorityOrder(Number(e.target.value) || 100)}
                />
              </div>
              <div>
                <label className="mb-1 block font-medium text-foreground">Trigger Scope</label>
                <select
                  aria-label="Execution scope"
                  className="h-9 w-full rounded-md border border-input bg-card px-2.5 text-xs text-foreground"
                  value={executionScope}
                  onChange={(e) =>
                    setExecutionScope(e.target.value as "ALL_ISSUES" | "EXTERNAL_ONLY")
                  }
                >
                  <option value="ALL_ISSUES">All Issues & Internal Comments</option>
                  <option value="EXTERNAL_ONLY">External Events Only</option>
                </select>
              </div>
            </div>

            <div>
              <label className="mb-1 block font-medium text-foreground">Description</label>
              <Input
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Optional description of what this automation does"
              />
            </div>

            {/* Conditions */}
            {astLocked ? (
              <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-amber-900 dark:border-amber-800/70 dark:bg-amber-950/45 dark:text-amber-200">
                <p className="font-semibold">Complex Nested Condition Tree Locked</p>
                <p className="mt-1">
                  This rule uses {initialStats.maxDepth} nesting levels / {initialStats.predicates} predicates. Existing nested conditions will be preserved verbatim on save to prevent destructive flattening.
                </p>
              </div>
            ) : (
              <ConditionGroupEditor
                group={conditionGroup}
                depth={1}
                totalPredicates={astStats.predicates}
                onChange={setConditionGroup}
                onLimitError={setLocalError}
              />
            )}

            {/* Actions */}
            <div className="space-y-2.5 rounded-lg border border-border bg-muted/40 p-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold text-foreground">Actions ({actions.length}/5)</span>
                <div className="flex flex-wrap gap-1.5">
                  <Button type="button" size="sm" variant="outline" onClick={() => addAction("UPDATE_FIELDS")}>
                    + Field
                  </Button>
                  <Button type="button" size="sm" variant="outline" onClick={() => addAction("CHANGE_STATUS")}>
                    + Status
                  </Button>
                  <Button type="button" size="sm" variant="outline" onClick={() => addAction("ASSIGN_ISSUE")}>
                    + Assign
                  </Button>
                  <Button type="button" size="sm" variant="outline" onClick={() => addAction("ADD_COMMENT")}>
                    + Comment
                  </Button>
                  <Button type="button" size="sm" variant="outline" onClick={() => addAction("SEND_NOTIFICATION")}>
                    + Notify
                  </Button>
                </div>
              </div>

              <div className="space-y-2">
                {actions.map((act, idx) => (
                  <div key={idx} className="space-y-2 rounded-lg border border-border bg-card p-2.5">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-foreground">
                        {idx + 1}. {act.type}
                      </span>
                      <button
                        type="button"
                        onClick={() => setActions(actions.filter((_, i) => i !== idx))}
                        className="rounded p-1 text-destructive hover:bg-destructive/10"
                        aria-label={`Remove action ${idx + 1}`}
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>

                    {act.type === "UPDATE_FIELDS" && (
                      <div className="grid gap-2 sm:grid-cols-3">
                        <select
                          aria-label={`Update priority ${idx + 1}`}
                          className="h-8 rounded border border-input bg-card px-2 text-xs text-foreground"
                          value={act.priority || ""}
                          onChange={(e) => {
                            const next = [...actions];
                            next[idx] = { ...act, priority: e.target.value || undefined };
                            setActions(next);
                          }}
                        >
                          <option value="">Keep Priority</option>
                          <option value="HIGHEST">HIGHEST</option>
                          <option value="HIGH">HIGH</option>
                          <option value="MEDIUM">MEDIUM</option>
                          <option value="LOW">LOW</option>
                          <option value="LOWEST">LOWEST</option>
                        </select>
                        <Input
                          type="number"
                          min={0}
                          max={365}
                          placeholder="Due in N days"
                          value={act.due_in_days ?? ""}
                          onChange={(e) => {
                            const next = [...actions];
                            next[idx] = {
                              ...act,
                              due_in_days: e.target.value === "" ? undefined : Number(e.target.value),
                            };
                            setActions(next);
                          }}
                        />
                        {projectLabels.length > 0 && (
                          <select
                            aria-label={`Add label ${idx + 1}`}
                            className="h-8 rounded border border-input bg-card px-2 text-xs text-foreground"
                            value={act.add_label_ids?.[0] || ""}
                            onChange={(e) => {
                              const next = [...actions];
                              next[idx] = {
                                ...act,
                                add_label_ids: e.target.value ? [e.target.value] : [],
                              };
                              setActions(next);
                            }}
                          >
                            <option value="">No Label Change</option>
                            {projectLabels.map((l) => (
                              <option key={l.id} value={l.id}>
                                Add Label: {l.label}
                              </option>
                            ))}
                          </select>
                        )}
                      </div>
                    )}

                    {act.type === "CHANGE_STATUS" && (
                      <div className="flex flex-wrap gap-2">
                        {projectStatuses.length > 0 ? (
                          <select
                            aria-label={`Target status ${idx + 1}`}
                            className="h-8 rounded border border-input bg-card px-2 text-xs text-foreground"
                            value={act.target_status_key || ""}
                            onChange={(e) => {
                              const next = [...actions];
                              next[idx] = { ...act, target_status_key: e.target.value };
                              setActions(next);
                            }}
                          >
                            {projectStatuses.map((s) => (
                              <option key={s.id} value={s.id}>
                                {s.label}
                              </option>
                            ))}
                          </select>
                        ) : (
                          <Input
                            placeholder="Status key (e.g. IN_PROGRESS)"
                            value={act.target_status_key || ""}
                            onChange={(e) => {
                              const next = [...actions];
                              next[idx] = { ...act, target_status_key: e.target.value.toUpperCase() };
                              setActions(next);
                            }}
                          />
                        )}
                      </div>
                    )}

                    {act.type === "ASSIGN_ISSUE" && (
                      <div className="grid gap-2 sm:grid-cols-2">
                        <select
                          aria-label={`Assign mode ${idx + 1}`}
                          className="h-8 rounded border border-input bg-card px-2 text-xs text-foreground"
                          value={act.mode}
                          onChange={(e) => {
                            const mode = e.target.value as "USER" | "REPORTER" | "UNASSIGN";
                            const next = [...actions];
                            next[idx] = {
                              type: "ASSIGN_ISSUE",
                              mode,
                              assignee_id: mode === "USER" ? act.assignee_id || projectMembers[0]?.id : undefined,
                            };
                            setActions(next);
                          }}
                        >
                          <option value="REPORTER">Assign to Reporter</option>
                          <option value="UNASSIGN">Unassign Issue</option>
                          <option value="USER">Assign to Specific Member</option>
                        </select>
                        {act.mode === "USER" && (
                          <select
                            aria-label={`Assign user ${idx + 1}`}
                            className="h-8 rounded border border-input bg-card px-2 text-xs text-foreground"
                            value={act.assignee_id || ""}
                            onChange={(e) => {
                              const next = [...actions];
                              next[idx] = { ...act, assignee_id: e.target.value || undefined };
                              setActions(next);
                            }}
                          >
                            <option value="">Select member...</option>
                            {projectMembers.map((m) => (
                              <option key={m.id} value={m.id}>
                                {m.label}
                              </option>
                            ))}
                          </select>
                        )}
                      </div>
                    )}

                    {act.type === "ADD_COMMENT" && (
                      <div className="space-y-2">
                        <Input
                          value={act.content}
                          onChange={(e) => {
                            const next = [...actions];
                            next[idx] = { ...act, content: e.target.value };
                            setActions(next);
                          }}
                          placeholder="Supports {{issue.key}}, {{issue.summary}}, {{issue.priority}}, {{issue.status}}"
                        />
                        <select
                          aria-label={`Comment visibility ${idx + 1}`}
                          className="h-8 rounded border border-input bg-card px-2 text-xs text-foreground"
                          value={act.visibility}
                          onChange={(e) => {
                            const next = [...actions];
                            next[idx] = {
                              ...act,
                              visibility: e.target.value as "INTERNAL" | "EXTERNAL",
                            };
                            setActions(next);
                          }}
                        >
                          <option value="INTERNAL">INTERNAL (Team Only)</option>
                          <option value="EXTERNAL">EXTERNAL (Guest Visible)</option>
                        </select>
                      </div>
                    )}

                    {act.type === "SEND_NOTIFICATION" && (
                      <div className="space-y-2">
                        <div className="grid gap-2 sm:grid-cols-3">
                          <select
                            aria-label={`Notification target ${idx + 1}`}
                            className="h-8 rounded border border-input bg-card px-2 text-xs text-foreground"
                            value={act.recipient_mode}
                            onChange={(e) => {
                              const mode = e.target.value as
                                | "ASSIGNEE"
                                | "REPORTER"
                                | "PROJECT_ADMINS"
                                | "USER";
                              const next = [...actions];
                              next[idx] = {
                                ...act,
                                recipient_mode: mode,
                                user_id: mode === "USER" ? act.user_id || projectMembers[0]?.id : undefined,
                              };
                              setActions(next);
                            }}
                          >
                            <option value="ASSIGNEE">Assignee</option>
                            <option value="REPORTER">Reporter</option>
                            <option value="PROJECT_ADMINS">Project Admins</option>
                            <option value="USER">Specific Member</option>
                          </select>
                          <Input
                            className="sm:col-span-2"
                            value={act.message}
                            onChange={(e) => {
                              const next = [...actions];
                              next[idx] = { ...act, message: e.target.value };
                              setActions(next);
                            }}
                            placeholder="Notification message ({{issue.key}})"
                          />
                        </div>
                        {act.recipient_mode === "USER" && (
                          <select
                            aria-label={`Notification user ${idx + 1}`}
                            className="h-8 w-full rounded border border-input bg-card px-2 text-xs text-foreground"
                            value={act.user_id || ""}
                            onChange={(e) => {
                              const next = [...actions];
                              next[idx] = { ...act, user_id: e.target.value || undefined };
                              setActions(next);
                            }}
                          >
                            <option value="">Select member...</option>
                            {projectMembers.map((m) => (
                              <option key={m.id} value={m.id}>
                                {m.label}
                              </option>
                            ))}
                          </select>
                        )}
                      </div>
                    )}
                  </div>
                ))}
              </div>
            </div>

            <div className="flex justify-end gap-2 border-t border-border pt-3">
              <Button type="button" variant="outline" onClick={onClose}>
                Cancel
              </Button>
              <Button type="submit" disabled={isSubmitting}>
                {isSubmitting ? "Saving..." : existing ? "Update Rule" : "Create Rule"}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
