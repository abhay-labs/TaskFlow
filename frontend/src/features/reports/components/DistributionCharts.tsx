import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { PriorityDistributionItem, StatusDistributionItem } from "@/types/stage7";

const PRIORITY_COLORS: Record<string, string> = {
  HIGHEST: "#dc2626",
  HIGH: "#f97316",
  MEDIUM: "#eab308",
  LOW: "#3b82f6",
  LOWEST: "#94a3b8",
};

export function StatusDistributionCard({ items }: { items: StatusDistributionItem[] }) {
  const total = items.reduce((acc, i) => acc + i.count, 0);
  const radius = 52;
  const circumference = 2 * Math.PI * radius;
  let cumulativeOffset = 0;

  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-base">Issue Status Distribution</CardTitle>
      </CardHeader>
      <CardContent>
        {total === 0 ? (
          <p className="py-10 text-center text-sm text-muted-foreground">
            No issues match the selected filters.
          </p>
        ) : (
          <div className="flex flex-col items-center gap-5 sm:flex-row sm:items-start">
            <div className="relative h-36 w-36 shrink-0">
              <svg viewBox="0 0 140 140" className="h-full w-full -rotate-90" role="img" aria-label="Status distribution donut chart">
                <circle
                  cx="70"
                  cy="70"
                  r={radius}
                  fill="none"
                  className="stroke-muted"
                  strokeWidth="18"
                />
                {items.map((item) => {
                  const segLength = (item.count / total) * circumference;
                  const strokeDasharray = `${segLength} ${circumference - segLength}`;
                  const strokeDashoffset = -cumulativeOffset;
                  cumulativeOffset += segLength;
                  return (
                    <circle
                      key={`${item.status_key}-${item.category}`}
                      cx="70"
                      cy="70"
                      r={radius}
                      fill="none"
                      stroke={item.color || "#64748b"}
                      strokeWidth="18"
                      strokeDasharray={strokeDasharray}
                      strokeDashoffset={strokeDashoffset}
                    >
                      <title>{`${item.status_name}: ${item.count} (${item.percent}%)`}</title>
                    </circle>
                  );
                })}
              </svg>
              <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center">
                <span className="text-xl font-bold tabular-nums text-foreground">{total}</span>
                <span className="text-[10px] uppercase tracking-wider text-muted-foreground">Issues</span>
              </div>
            </div>

            <div className="w-full flex-1 space-y-2 text-xs">
              {items.map((item) => (
                <div key={`${item.status_key}-${item.category}`} className="space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="flex items-center gap-2 font-medium text-foreground">
                      <span
                        className="inline-block h-2.5 w-2.5 rounded-full"
                        style={{ backgroundColor: item.color || "#64748b" }}
                      />
                      {item.status_name}
                      <span className="rounded bg-muted px-1.5 py-0.5 text-[10px] text-muted-foreground">
                        {item.category}
                      </span>
                    </span>
                    <span className="font-mono text-muted-foreground">
                      {item.count} ({item.percent}%)
                    </span>
                  </div>
                  <div className="h-1.5 w-full overflow-hidden rounded-full bg-muted">
                    <div
                      className="h-full rounded-full"
                      style={{
                        width: `${Math.max(2, item.percent)}%`,
                        backgroundColor: item.color || "#64748b",
                      }}
                    />
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

export function PriorityDistributionCard({ items }: { items: PriorityDistributionItem[] }) {
  const maxCount = Math.max(1, ...items.map((i) => i.total_count));
  const total = items.reduce((acc, i) => acc + i.total_count, 0);

  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-base">Priority Distribution</CardTitle>
      </CardHeader>
      <CardContent>
        {total === 0 ? (
          <p className="py-10 text-center text-sm text-muted-foreground">
            No issues match the selected filters.
          </p>
        ) : (
          <div className="space-y-3 text-xs">
            {items.map((item) => {
              const openW = (item.open_count / maxCount) * 100;
              const doneW = (item.done_count / maxCount) * 100;
              const color = PRIORITY_COLORS[item.priority] || "#64748b";
              return (
                <div key={item.priority} className="space-y-1">
                  <div className="flex items-center justify-between">
                    <span className="flex items-center gap-2 font-medium text-foreground">
                      <span
                        className="inline-block h-2.5 w-2.5 rounded-xs"
                        style={{ backgroundColor: color }}
                      />
                      {item.priority}
                    </span>
                    <span className="font-mono text-muted-foreground">
                      {item.open_count} open · {item.done_count} done ({item.percent}%)
                    </span>
                  </div>
                  <div className="flex h-2.5 w-full overflow-hidden rounded bg-muted">
                    {openW > 0 && (
                      <div
                        className="h-full"
                        style={{ width: `${openW}%`, backgroundColor: color }}
                        title={`Open: ${item.open_count}`}
                      />
                    )}
                    {doneW > 0 && (
                      <div
                        className="h-full bg-emerald-400/75"
                        style={{ width: `${doneW}%` }}
                        title={`Done: ${item.done_count}`}
                      />
                    )}
                  </div>
                </div>
              );
            })}
            <div className="flex items-center gap-4 pt-1 text-[11px] text-muted-foreground">
              <span className="flex items-center gap-1">
                <span className="inline-block h-2 w-2 rounded-xs bg-orange-500" /> Open
              </span>
              <span className="flex items-center gap-1">
                <span className="inline-block h-2 w-2 rounded-xs bg-emerald-400" /> Done
              </span>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
}
