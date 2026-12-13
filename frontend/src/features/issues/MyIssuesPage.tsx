import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { CheckSquare } from "lucide-react";
import { Link } from "react-router-dom";
import { IssuePriorityBadge, IssueStatusBadge, IssueTypeBadge } from "@/components/common/IssueBadges";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { EmptyState, ErrorState, PageHeader } from "@/components/ui/feedback";
import { TableSkeleton } from "@/components/ui/skeleton";
import { stage3Api } from "@/services/stage3-api";

export function MyIssuesPage() {
  const [scope, setScope] = useState<"assigned" | "reported" | "all">("assigned");

  const { data: issues = [], isLoading, isError, error, refetch } = useQuery({
    queryKey: ["my-issues", scope],
    queryFn: () => stage3Api.listMyIssues(scope),
  });

  return (
    <div className="space-y-6">
      <PageHeader
        title={
          <span className="flex items-center gap-2">
            <CheckSquare className="h-5 w-5 text-primary" />
            My Issues
          </span>
        }
        description="Work items assigned to or reported by you across permitted projects."
        actions={
          <div className="inline-flex flex-wrap gap-1 rounded-lg border border-border bg-card p-1">
            {(
              [
                ["assigned", "Assigned to Me"],
                ["reported", "Reported by Me"],
                ["all", "All My Issues"],
              ] as const
            ).map(([val, label]) => (
              <Button
                key={val}
                type="button"
                size="xs"
                variant={scope === val ? "default" : "ghost"}
                onClick={() => setScope(val)}
              >
                {label}
              </Button>
            ))}
          </div>
        }
      />

      {isLoading ? (
        <TableSkeleton rows={6} cols={4} />
      ) : isError ? (
        <ErrorState
          message={error instanceof Error ? error.message : "Failed to load issues."}
          onRetry={() => void refetch()}
        />
      ) : issues.length === 0 ? (
        <EmptyState
          title="No issues found in this view"
          description="Issues assigned to or reported by you will appear here automatically."
        />
      ) : (
        <Card className="overflow-hidden">
          <div className="divide-y divide-border">
            {issues.map((iss) => (
              <Link
                key={iss.id}
                to={`/projects/${iss.project_id}/issues/${iss.id}?org=${encodeURIComponent(iss.organization_id)}`}
                className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-sm transition-colors hover:bg-muted/50"
              >
                <div className="flex min-w-0 items-center gap-2.5">
                  <span className="shrink-0 font-mono text-xs font-semibold text-primary">
                    {iss.issue_key}
                  </span>
                  <IssueTypeBadge type={iss.issue_type} />
                  <span className="truncate font-medium text-foreground">{iss.summary}</span>
                  <Badge variant="outline" className="hidden text-[10px] sm:inline-flex">
                    {iss.project_name}
                  </Badge>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  {iss.due_date && (
                    <span className="text-xs text-muted-foreground">Due {iss.due_date}</span>
                  )}
                  <IssuePriorityBadge priority={iss.priority} />
                  <IssueStatusBadge status={iss.status} />
                </div>
              </Link>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}
