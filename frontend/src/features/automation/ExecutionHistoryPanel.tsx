import { RefreshCw } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { AutomationExecution, AutomationRule } from "@/types/stage7";

interface ExecutionHistoryPanelProps {
  executions: AutomationExecution[];
  rulesById: Map<string, AutomationRule>;
  isProjectScope?: boolean;
  total: number;
  page: number;
  totalPages: number;
  statusFilter: string;
  onStatusFilterChange: (status: string) => void;
  onPageChange: (page: number) => void;
  onRetry: (executionId: string) => void;
  retryingId: string | null;
}

const RETRYABLE = new Set(["FAILED", "DEAD_LETTER", "BLOCKED_RATE_LIMIT"]);

function statusVariant(status: string): "default" | "secondary" | "destructive" | "outline" {
  if (status === "SUCCEEDED") return "default";
  if (status === "FAILED" || status === "DEAD_LETTER") return "destructive";
  if (status.startsWith("BLOCKED")) return "secondary";
  return "outline";
}

export function ExecutionHistoryPanel({
  executions,
  rulesById,
  isProjectScope = false,
  total,
  page,
  totalPages,
  statusFilter,
  onStatusFilterChange,
  onPageChange,
  onRetry,
  retryingId,
}: ExecutionHistoryPanelProps) {
  return (
    <Card>
      <CardHeader className="flex flex-wrap items-center justify-between gap-2 pb-3">
        <CardTitle className="text-base">Execution History ({total})</CardTitle>
        <select
          aria-label="Filter execution status"
          className="h-8 rounded-md border border-input bg-card px-2.5 text-xs text-foreground"
          value={statusFilter}
          onChange={(e) => onStatusFilterChange(e.target.value)}
        >
          <option value="">All Statuses</option>
          <option value="SUCCEEDED">SUCCEEDED</option>
          <option value="FAILED">FAILED</option>
          <option value="DEAD_LETTER">DEAD_LETTER</option>
          <option value="BLOCKED_DEPTH">BLOCKED_DEPTH</option>
          <option value="BLOCKED_LOOP">BLOCKED_LOOP</option>
          <option value="BLOCKED_RATE_LIMIT">BLOCKED_RATE_LIMIT</option>
        </select>
      </CardHeader>

      <CardContent>
        {executions.length === 0 ? (
          <p className="py-8 text-center text-sm text-muted-foreground">
            No automation execution logs found.
          </p>
        ) : (
          <div className="space-y-3">
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-border text-muted-foreground">
                    <th className="py-2 pr-3 font-medium">Timestamp</th>
                    <th className="py-2 pr-3 font-medium">Rule</th>
                    <th className="py-2 pr-3 font-medium">Status</th>
                    <th className="py-2 pr-3 font-medium">Depth</th>
                    <th className="py-2 pr-3 font-medium">Duration</th>
                    <th className="py-2 pr-3 font-medium">Details / Error</th>
                    <th className="py-2 font-medium text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {executions.map((ex) => {
                    const rule = rulesById.get(ex.rule_id);
                    const isOrgWide =
                      ex.rule_scope === "ORGANIZATION" || (rule ? rule.project_id === null : false);
                    const ruleDisplayName = ex.rule_name || rule?.name || ex.rule_id.slice(0, 8);
                    const isStatusRetryable = RETRYABLE.has(ex.status);
                    const blockedByProjectScope = isProjectScope && isOrgWide;
                    const canRetry =
                      isStatusRetryable && !blockedByProjectScope && Boolean(rule?.is_enabled);
                    return (
                      <tr key={ex.id}>
                        <td className="whitespace-nowrap py-2.5 pr-3 text-muted-foreground">
                          {new Date(ex.created_at).toLocaleString()}
                        </td>
                        <td className="py-2.5 pr-3 font-medium text-foreground">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span>{ruleDisplayName}</span>
                            {isOrgWide && (
                              <Badge variant="outline" className="text-[10px]">
                                Org-Wide Rule
                              </Badge>
                            )}
                          </div>
                        </td>
                        <td className="py-2.5 pr-3">
                          <Badge variant={statusVariant(ex.status)}>{ex.status}</Badge>
                        </td>
                        <td className="py-2.5 pr-3 font-mono text-foreground">{ex.depth}</td>
                        <td className="py-2.5 pr-3 font-mono text-foreground">{ex.duration_ms}ms</td>
                        <td className="max-w-xs py-2.5 pr-3 text-muted-foreground">
                          {ex.error_message ? (
                            <span className="text-destructive">
                              {ex.error_code ? `[${ex.error_code}] ` : ""}
                              {ex.error_message}
                            </span>
                          ) : (
                            <span>
                              {ex.actions_summary_json.length} action(s) processed
                            </span>
                          )}
                        </td>
                        <td className="py-2 text-right">
                          {isStatusRetryable && blockedByProjectScope ? (
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              disabled
                              title="Org-wide rule executions must be retried from Organization Automation"
                            >
                              Retry (Org Only)
                            </Button>
                          ) : canRetry ? (
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              disabled={retryingId === ex.id}
                              onClick={() => onRetry(ex.id)}
                            >
                              <RefreshCw className="h-3 w-3" />
                              Retry
                            </Button>
                          ) : isStatusRetryable && rule && !rule.is_enabled ? (
                            <span className="text-[11px] text-muted-foreground">Rule disabled</span>
                          ) : null}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {totalPages > 1 && (
              <div className="flex items-center justify-end gap-2 pt-2 text-xs">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={page <= 1}
                  onClick={() => onPageChange(page - 1)}
                >
                  Previous
                </Button>
                <span className="text-muted-foreground">
                  Page {page} of {totalPages}
                </span>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={page >= totalPages}
                  onClick={() => onPageChange(page + 1)}
                >
                  Next
                </Button>
              </div>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
