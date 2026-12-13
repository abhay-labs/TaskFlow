import { Avatar } from "@/components/ui/avatar";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { AssigneeWorkloadReport, TeamWorkloadReport } from "@/types/stage7";

export function TeamWorkloadCard({ report }: { report: TeamWorkloadReport }) {
  const maxOpen = Math.max(1, ...report.items.map((t) => t.open_issues));

  return (
    <Card>
      <CardHeader className="flex flex-wrap items-center justify-between gap-2 pb-2">
        <div>
          <CardTitle className="text-base">Team Workload</CardTitle>
          <p className="text-xs text-muted-foreground">
            Distinct open org issues:{" "}
            <span className="font-semibold text-foreground">{report.org_distinct_open_issues}</span>
            {" "}· Members in multiple teams count under each team
          </p>
        </div>
      </CardHeader>
      <CardContent>
        {report.items.length === 0 ? (
          <p className="py-8 text-center text-sm text-muted-foreground">No active teams found.</p>
        ) : (
          <div className="space-y-2.5 text-xs">
            {report.items.map((team) => (
              <div key={team.team_id} className="space-y-1">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-medium text-foreground">
                    {team.team_name}
                    {team.department ? (
                      <span className="ml-1.5 text-muted-foreground">({team.department})</span>
                    ) : null}
                    <span className="ml-2 text-[11px] text-muted-foreground">
                      {team.member_count} members
                    </span>
                  </span>
                  <span className="font-mono text-muted-foreground">
                    {team.open_issues} open ({team.open_story_points} pts) · {team.done_in_range_issues} done ·{" "}
                    <span className={team.overdue_issues > 0 ? "font-semibold text-destructive" : ""}>
                      {team.overdue_issues} overdue
                    </span>
                  </span>
                </div>
                <div className="h-2.5 w-full overflow-hidden rounded bg-muted">
                  <div
                    className="h-full rounded bg-primary"
                    style={{ width: `${(team.open_issues / maxOpen) * 100}%` }}
                  />
                </div>
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export function AssigneeWorkloadCard({ report }: { report: AssigneeWorkloadReport }) {
  const maxOpen = Math.max(1, ...report.items.map((a) => a.open_issues));

  return (
    <Card>
      <CardHeader className="flex flex-wrap items-center justify-between gap-2 pb-2">
        <div>
          <CardTitle className="text-base">Assignee Workload</CardTitle>
          <p className="text-xs text-muted-foreground">
            {report.total_open_issues} open issues ({report.unassigned_open_issues} unassigned)
          </p>
        </div>
      </CardHeader>
      <CardContent>
        {report.items.length === 0 ? (
          <p className="py-8 text-center text-sm text-muted-foreground">
            No assigned or unassigned issues match the current filters.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-border text-muted-foreground">
                  <th className="py-2 pr-3 font-medium">Assignee</th>
                  <th className="py-2 pr-3 font-medium">Load Bar</th>
                  <th className="py-2 pr-3 font-medium">Open</th>
                  <th className="py-2 pr-3 font-medium">In Progress</th>
                  <th className="py-2 pr-3 font-medium">Done (Window)</th>
                  <th className="py-2 pr-3 font-medium">Overdue</th>
                  <th className="py-2 font-medium">Open Points</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {report.items.map((row) => (
                  <tr key={row.assignee_id || "unassigned"}>
                    <td className="py-2.5 pr-3">
                      <div className="flex items-center gap-2">
                        <Avatar name={row.full_name} size="xs" />
                        <div>
                          <p className="font-medium text-foreground">{row.full_name}</p>
                          {row.email && <p className="text-[11px] text-muted-foreground">{row.email}</p>}
                        </div>
                      </div>
                    </td>
                    <td className="w-36 py-2.5 pr-3">
                      <div className="h-2.5 w-full overflow-hidden rounded bg-muted">
                        <div
                          className={`h-full rounded ${row.is_unassigned ? "bg-amber-500" : "bg-primary"}`}
                          style={{ width: `${(row.open_issues / maxOpen) * 100}%` }}
                        />
                      </div>
                    </td>
                    <td className="py-2.5 pr-3 font-mono font-semibold text-foreground">{row.open_issues}</td>
                    <td className="py-2.5 pr-3 font-mono text-muted-foreground">{row.in_progress_issues}</td>
                    <td className="py-2.5 pr-3 font-mono text-emerald-700 dark:text-emerald-400">
                      {row.done_in_range_issues}
                    </td>
                    <td
                      className={`py-2.5 pr-3 font-mono ${
                        row.overdue_issues > 0 ? "font-semibold text-destructive" : "text-muted-foreground"
                      }`}
                    >
                      {row.overdue_issues}
                    </td>
                    <td className="py-2.5 font-mono text-foreground">{row.open_story_points}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
