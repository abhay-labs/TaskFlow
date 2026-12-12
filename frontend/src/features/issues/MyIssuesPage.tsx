import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { CheckSquare } from "lucide-react";
import { Link } from "react-router-dom";
import { IssuePriorityBadge, IssueStatusBadge, IssueTypeBadge } from "@/components/common/IssueBadges";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { stage3Api } from "@/services/stage3-api";

export function MyIssuesPage() {
  const [scope, setScope] = useState<"assigned" | "reported" | "all">("assigned");

  const { data: issues = [], isLoading, isError, error } = useQuery({
    queryKey: ["my-issues", scope],
    queryFn: () => stage3Api.listMyIssues(scope),
  });

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight">
            <CheckSquare className="h-5 w-5 text-primary" />
            My Issues
          </h1>
          <p className="text-sm text-muted-foreground">
            Work items assigned to or reported by you across permitted projects.
          </p>
        </div>
        <div className="flex gap-2">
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
              size="sm"
              variant={scope === val ? "default" : "outline"}
              onClick={() => setScope(val)}
            >
              {label}
            </Button>
          ))}
        </div>
      </div>

      {isLoading ? (
        <p className="text-sm text-muted-foreground">Loading your issues...</p>
      ) : isError ? (
        <Card>
          <CardContent className="py-6 text-sm text-rose-700">
            {error instanceof Error ? error.message : "Failed to load issues."}
          </CardContent>
        </Card>
      ) : issues.length === 0 ? (
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            No issues found in this view.
          </CardContent>
        </Card>
      ) : (
        <Card className="overflow-hidden">
          <div className="divide-y">
            {issues.map((iss) => (
              <Link
                key={iss.id}
                to={`/projects/${iss.project_id}/issues/${iss.id}?org=${encodeURIComponent(iss.organization_id)}`}
                className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 text-sm hover:bg-slate-50"
              >
                <div className="flex items-center gap-2.5 min-w-0">
                  <span className="font-mono text-xs font-semibold text-primary shrink-0">
                    {iss.issue_key}
                  </span>
                  <IssueTypeBadge type={iss.issue_type} />
                  <span className="truncate font-medium text-slate-900">{iss.summary}</span>
                  <span className="hidden text-xs text-muted-foreground sm:inline">
                    ({iss.project_name})
                  </span>
                </div>
                <div className="flex items-center gap-2 shrink-0">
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
