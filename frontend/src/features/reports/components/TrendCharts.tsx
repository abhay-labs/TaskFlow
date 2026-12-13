import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type {
  CreatedVsResolvedPoint,
  CycleLeadTimeReport,
  SprintBurndownReport,
  SprintVelocityReport,
} from "@/types/stage7";

export function CreatedVsResolvedChartCard({
  series,
  title = "Created vs Resolved Issues",
}: {
  series: CreatedVsResolvedPoint[];
  title?: string;
}) {
  const maxVal = Math.max(
    1,
    ...series.flatMap((pt) => [pt.created_count, pt.resolved_count]),
  );
  const totalCreated = series.reduce((a, b) => a + b.created_count, 0);
  const totalResolved = series.reduce((a, b) => a + b.resolved_count, 0);

  const width = 640;
  const height = 210;
  const padL = 32;
  const padR = 12;
  const padT = 14;
  const padB = 28;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;
  const step = series.length > 0 ? plotW / series.length : plotW;
  const barW = Math.max(3, Math.min(18, step * 0.34));

  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between pb-2">
        <CardTitle className="text-base">{title}</CardTitle>
        <div className="flex items-center gap-3 text-xs">
          <span className="flex items-center gap-1 text-sky-700 dark:text-sky-400">
            <span className="inline-block h-2.5 w-2.5 rounded-xs bg-sky-500" />
            Created ({totalCreated})
          </span>
          <span className="flex items-center gap-1 text-emerald-700 dark:text-emerald-400">
            <span className="inline-block h-2.5 w-2.5 rounded-xs bg-emerald-500" />
            Resolved ({totalResolved})
          </span>
        </div>
      </CardHeader>
      <CardContent>
        {series.length === 0 ? (
          <p className="py-10 text-center text-sm text-muted-foreground">No trend data available.</p>
        ) : (
          <div className="w-full overflow-x-auto">
            <svg viewBox={`0 0 ${width} ${height}`} className="h-52 w-full min-w-[360px]" role="img" aria-label={title}>
              {[0, 0.5, 1].map((ratio) => {
                const y = padT + plotH - ratio * plotH;
                const val = Math.round(maxVal * ratio);
                return (
                  <g key={ratio}>
                    <line x1={padL} y1={y} x2={width - padR} y2={y} className="stroke-border" strokeDasharray="3 3" />
                    <text x={padL - 6} y={y + 3} textAnchor="end" fontSize="10" className="fill-muted-foreground">
                      {val}
                    </text>
                  </g>
                );
              })}

              {series.map((pt, idx) => {
                const cx = padL + idx * step + step / 2;
                const hC = (pt.created_count / maxVal) * plotH;
                const hR = (pt.resolved_count / maxVal) * plotH;
                const showTick =
                  series.length <= 10 ||
                  idx === 0 ||
                  idx === series.length - 1 ||
                  idx % Math.ceil(series.length / 6) === 0;
                return (
                  <g key={pt.bucket_start}>
                    <rect
                      x={cx - barW - 1}
                      y={padT + plotH - hC}
                      width={barW}
                      height={Math.max(0, hC)}
                      rx="2"
                      fill="#0ea5e9"
                    >
                      <title>{`${pt.label}: Created ${pt.created_count}`}</title>
                    </rect>
                    <rect
                      x={cx + 1}
                      y={padT + plotH - hR}
                      width={barW}
                      height={Math.max(0, hR)}
                      rx="2"
                      fill="#10b981"
                    >
                      <title>{`${pt.label}: Resolved ${pt.resolved_count}`}</title>
                    </rect>
                    {showTick && (
                      <text x={cx} y={height - 8} textAnchor="middle" fontSize="9" className="fill-muted-foreground">
                        {pt.label.slice(5)}
                      </text>
                    )}
                  </g>
                );
              })}
            </svg>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export function SprintVelocityChartCard({ report }: { report: SprintVelocityReport }) {
  const sprints = report.items;
  const maxPts = Math.max(
    1,
    ...sprints.flatMap((s) => [s.committed_points, s.completed_points]),
  );
  const width = 620;
  const height = 220;
  const padL = 36;
  const padR = 16;
  const padT = 16;
  const padB = 34;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;
  const step = sprints.length > 0 ? plotW / sprints.length : plotW;
  const barW = Math.max(8, Math.min(28, step * 0.3));

  return (
    <Card>
      <CardHeader className="flex flex-wrap items-center justify-between gap-2 pb-2">
        <div>
          <CardTitle className="text-base">Sprint Velocity ({report.board_name})</CardTitle>
          <p className="text-xs text-muted-foreground">
            Avg Velocity: <span className="font-semibold text-foreground">{report.average_velocity_points} pts</span> ·{" "}
            {report.average_velocity_issues} issues across {report.completed_sprints_count} completed sprints
          </p>
        </div>
        <div className="flex items-center gap-3 text-xs">
          <span className="flex items-center gap-1 text-muted-foreground">
            <span className="inline-block h-2.5 w-2.5 rounded-xs bg-slate-400 dark:bg-slate-600" /> Committed
          </span>
          <span className="flex items-center gap-1 text-primary">
            <span className="inline-block h-2.5 w-2.5 rounded-xs bg-primary" /> Completed
          </span>
        </div>
      </CardHeader>
      <CardContent>
        {sprints.length === 0 ? (
          <p className="py-10 text-center text-sm text-muted-foreground">
            No completed or active sprints on this board yet.
          </p>
        ) : (
          <div className="w-full overflow-x-auto">
            <svg viewBox={`0 0 ${width} ${height}`} className="h-56 w-full min-w-[360px]" role="img" aria-label="Sprint velocity chart">
              {[0, 0.5, 1].map((r) => {
                const y = padT + plotH - r * plotH;
                return (
                  <g key={r}>
                    <line x1={padL} y1={y} x2={width - padR} y2={y} className="stroke-border" strokeDasharray="3 3" />
                    <text x={padL - 6} y={y + 3} textAnchor="end" fontSize="10" className="fill-muted-foreground">
                      {Math.round(maxPts * r)}
                    </text>
                  </g>
                );
              })}

              {sprints.map((sp, i) => {
                const cx = padL + i * step + step / 2;
                const hComm = (sp.committed_points / maxPts) * plotH;
                const hComp = (sp.completed_points / maxPts) * plotH;
                return (
                  <g key={sp.sprint_id}>
                    <rect
                      x={cx - barW - 2}
                      y={padT + plotH - hComm}
                      width={barW}
                      height={Math.max(0, hComm)}
                      rx="2"
                      fill="#cbd5e1"
                    >
                      <title>{`${sp.sprint_name}: Committed ${sp.committed_points} pts (${sp.committed_issues} issues)`}</title>
                    </rect>
                    <rect
                      x={cx + 2}
                      y={padT + plotH - hComp}
                      width={barW}
                      height={Math.max(0, hComp)}
                      rx="2"
                      fill="#4f46e5"
                    >
                      <title>{`${sp.sprint_name}: Completed ${sp.completed_points} pts (${sp.completed_issues} issues)`}</title>
                    </rect>
                    <text x={cx} y={height - 10} textAnchor="middle" fontSize="10" className="fill-muted-foreground">
                      {sp.sprint_name.length > 14 ? `${sp.sprint_name.slice(0, 12)}…` : sp.sprint_name}
                    </text>
                  </g>
                );
              })}
            </svg>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export function SprintBurndownChartCard({ report }: { report: SprintBurndownReport }) {
  const pts = report.series;
  const maxVal = Math.max(
    1,
    report.initial_points,
    ...pts.map((p) => Math.max(p.ideal_remaining_points, p.actual_remaining_points ?? 0)),
  );
  const width = 620;
  const height = 220;
  const padL = 36;
  const padR = 16;
  const padT = 16;
  const padB = 30;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  const toX = (idx: number) =>
    pts.length <= 1 ? padL + plotW / 2 : padL + (idx / (pts.length - 1)) * plotW;
  const toY = (val: number) => padT + plotH - (val / maxVal) * plotH;

  const idealPath = pts.map((p, i) => `${i === 0 ? "M" : "L"} ${toX(i)} ${toY(p.ideal_remaining_points)}`).join(" ");
  const actualPts = pts
    .map((p, i) => (p.actual_remaining_points !== null ? { i, v: p.actual_remaining_points, day: p.day } : null))
    .filter((x): x is { i: number; v: number; day: string } => x !== null);
  const actualPath = actualPts.map((p, idx) => `${idx === 0 ? "M" : "L"} ${toX(p.i)} ${toY(p.v)}`).join(" ");

  return (
    <Card>
      <CardHeader className="flex flex-wrap items-center justify-between gap-2 pb-2">
        <div>
          <CardTitle className="text-base">Sprint Burndown ({report.sprint_name})</CardTitle>
          <p className="text-xs text-muted-foreground">
            Initial: {report.initial_points} pts ({report.initial_issues} issues) · Remaining:{" "}
            <span className="font-semibold text-foreground">{report.remaining_points} pts</span>
          </p>
        </div>
        <div className="flex items-center gap-3 text-xs">
          <span className="flex items-center gap-1 text-muted-foreground">
            <span className="inline-block h-0.5 w-4 border-t-2 border-dashed border-slate-400" /> Ideal
          </span>
          <span className="flex items-center gap-1 text-rose-700 dark:text-rose-400">
            <span className="inline-block h-0.5 w-4 bg-rose-600" /> Actual Remaining
          </span>
        </div>
      </CardHeader>
      <CardContent>
        {!report.is_started || pts.length === 0 ? (
          <p className="py-10 text-center text-sm text-muted-foreground">
            {report.is_started
              ? "No daily burndown points recorded yet."
              : "Sprint has not started yet. Start the sprint to track daily burndown."}
          </p>
        ) : (
          <div className="w-full overflow-x-auto">
            <svg viewBox={`0 0 ${width} ${height}`} className="h-56 w-full min-w-[360px]" role="img" aria-label="Sprint burndown chart">
              {[0, 0.5, 1].map((r) => {
                const y = padT + plotH - r * plotH;
                return (
                  <g key={r}>
                    <line x1={padL} y1={y} x2={width - padR} y2={y} className="stroke-border" strokeDasharray="3 3" />
                    <text x={padL - 6} y={y + 3} textAnchor="end" fontSize="10" className="fill-muted-foreground">
                      {Math.round(maxVal * r)}
                    </text>
                  </g>
                );
              })}

              <path d={idealPath} fill="none" stroke="#94a3b8" strokeWidth="2" strokeDasharray="5 4" />
              {actualPath && <path d={actualPath} fill="none" stroke="#e11d48" strokeWidth="2.5" />}

              {actualPts.map((pt) => (
                <circle key={pt.day} cx={toX(pt.i)} cy={toY(pt.v)} r="3.2" fill="#e11d48">
                  <title>{`${pt.day}: ${pt.v} pts remaining`}</title>
                </circle>
              ))}

              {pts.map((pt, idx) => {
                const showTick =
                  pts.length <= 8 || idx === 0 || idx === pts.length - 1 || idx % Math.ceil(pts.length / 6) === 0;
                return showTick ? (
                  <text key={pt.day} x={toX(idx)} y={height - 8} textAnchor="middle" fontSize="9" className="fill-muted-foreground">
                    {pt.day.slice(5)}
                  </text>
                ) : null;
              })}
            </svg>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export function CycleLeadTimePanel({ report }: { report: CycleLeadTimeReport }) {
  const maxHist = Math.max(
    1,
    ...report.lead_histogram.map((b) => b.count),
    ...report.cycle_histogram.map((b) => b.count),
  );

  return (
    <div className="space-y-4">
      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-base">Cycle Time (In Progress → Done)</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <div className="grid grid-cols-4 gap-2 rounded-lg bg-muted/60 p-2.5 text-center">
              <div>
                <p className="text-muted-foreground">Avg</p>
                <p className="font-semibold tabular-nums text-foreground">{report.cycle_time.avg_hours ?? "—"}h</p>
              </div>
              <div>
                <p className="text-muted-foreground">Median</p>
                <p className="font-semibold tabular-nums text-foreground">{report.cycle_time.median_hours ?? "—"}h</p>
              </div>
              <div>
                <p className="text-muted-foreground">P85</p>
                <p className="font-semibold tabular-nums text-foreground">{report.cycle_time.p85_hours ?? "—"}h</p>
              </div>
              <div>
                <p className="text-muted-foreground">P95</p>
                <p className="font-semibold tabular-nums text-foreground">{report.cycle_time.p95_hours ?? "—"}h</p>
              </div>
            </div>
            {report.cycle_histogram.map((b) => (
              <div key={b.label} className="flex items-center gap-2">
                <span className="w-20 text-muted-foreground">{b.label}</span>
                <div className="h-2.5 flex-1 overflow-hidden rounded bg-muted">
                  <div
                    className="h-full rounded bg-sky-500"
                    style={{ width: `${(b.count / maxHist) * 100}%` }}
                  />
                </div>
                <span className="w-8 text-right font-mono">{b.count}</span>
              </div>
            ))}
            {report.skipped_in_progress_count > 0 && (
              <p className="text-[11px] text-muted-foreground">
                Note: {report.skipped_in_progress_count} resolved issue(s) skipped In Progress and are excluded from cycle averages.
              </p>
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="pb-2">
            <CardTitle className="text-base">Lead Time (Created → Done)</CardTitle>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <div className="grid grid-cols-4 gap-2 rounded-lg bg-muted/60 p-2.5 text-center">
              <div>
                <p className="text-muted-foreground">Avg</p>
                <p className="font-semibold tabular-nums text-foreground">{report.lead_time.avg_hours ?? "—"}h</p>
              </div>
              <div>
                <p className="text-muted-foreground">Median</p>
                <p className="font-semibold tabular-nums text-foreground">{report.lead_time.median_hours ?? "—"}h</p>
              </div>
              <div>
                <p className="text-muted-foreground">P85</p>
                <p className="font-semibold tabular-nums text-foreground">{report.lead_time.p85_hours ?? "—"}h</p>
              </div>
              <div>
                <p className="text-muted-foreground">P95</p>
                <p className="font-semibold tabular-nums text-foreground">{report.lead_time.p95_hours ?? "—"}h</p>
              </div>
            </div>
            {report.lead_histogram.map((b) => (
              <div key={b.label} className="flex items-center gap-2">
                <span className="w-20 text-muted-foreground">{b.label}</span>
                <div className="h-2.5 flex-1 overflow-hidden rounded bg-muted">
                  <div
                    className="h-full rounded bg-indigo-500"
                    style={{ width: `${(b.count / maxHist) * 100}%` }}
                  />
                </div>
                <span className="w-8 text-right font-mono">{b.count}</span>
              </div>
            ))}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-base">
            Resolved Issues ({report.resolved_issues_count})
          </CardTitle>
        </CardHeader>
        <CardContent>
          {report.recent_issues.length === 0 ? (
            <p className="py-6 text-center text-sm text-muted-foreground">
              No resolved issues in the selected date window.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b text-muted-foreground">
                    <th className="py-2 pr-3 font-medium">Key</th>
                    <th className="py-2 pr-3 font-medium">Summary</th>
                    <th className="py-2 pr-3 font-medium">Priority</th>
                    <th className="py-2 pr-3 font-medium">Cycle (h)</th>
                    <th className="py-2 font-medium">Lead (h)</th>
                  </tr>
                </thead>
                <tbody className="divide-y">
                  {report.recent_issues.map((row) => (
                    <tr key={row.issue_id}>
                      <td className="py-2 pr-3 font-mono font-semibold text-primary">{row.issue_key}</td>
                      <td className="max-w-xs truncate py-2 pr-3 text-foreground">{row.summary}</td>
                      <td className="py-2 pr-3">{row.priority}</td>
                      <td className="py-2 pr-3 font-mono">
                        {row.cycle_time_hours !== null ? `${row.cycle_time_hours}h` : "—"}
                      </td>
                      <td className="py-2 font-mono">{row.lead_time_hours}h</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
