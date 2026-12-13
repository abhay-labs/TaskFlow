import { Download } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { CsvReportType, DatePreset, ReportFilterParams } from "@/types/stage7";

interface SelectOption {
  id: string;
  label: string;
}

interface ReportFilterBarProps {
  filters: ReportFilterParams;
  onChange: (next: ReportFilterParams) => void;
  projects?: SelectOption[];
  teams?: SelectOption[];
  showProjectFilter?: boolean;
  showTeamFilter?: boolean;
  canExport?: boolean;
  isExporting?: boolean;
  exportOptions?: { type: CsvReportType; label: string }[];
  onExport?: (reportType: CsvReportType) => void;
}

const PRESETS: { id: DatePreset; label: string }[] = [
  { id: "7d", label: "7 Days" },
  { id: "30d", label: "30 Days" },
  { id: "90d", label: "90 Days" },
  { id: "custom", label: "Custom" },
];

export function ReportFilterBar({
  filters,
  onChange,
  projects = [],
  teams = [],
  showProjectFilter = false,
  showTeamFilter = false,
  canExport = false,
  isExporting = false,
  exportOptions = [
    { type: "summary", label: "Export Summary CSV" },
    { type: "status_distribution", label: "Export Status CSV" },
    { type: "priority_distribution", label: "Export Priority CSV" },
    { type: "created_vs_resolved", label: "Export Created vs Resolved CSV" },
    { type: "cycle_lead_time", label: "Export Cycle/Lead CSV" },
  ],
  onExport,
}: ReportFilterBarProps) {
  const handlePreset = (preset: DatePreset) => {
    if (preset === "custom") {
      const today = new Date().toISOString().slice(0, 10);
      const past = new Date(Date.now() - 29 * 86400_000).toISOString().slice(0, 10);
      onChange({
        ...filters,
        preset,
        date_from: filters.date_from || past,
        date_to: filters.date_to || today,
      });
    } else {
      onChange({
        ...filters,
        preset,
        date_from: undefined,
        date_to: undefined,
      });
    }
  };

  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-card p-3 shadow-xs">
      <div className="flex flex-wrap items-center gap-2">
        <div className="inline-flex rounded-lg border border-border bg-muted/60 p-0.5" role="group" aria-label="Date preset">
          {PRESETS.map((p) => (
            <button
              key={p.id}
              type="button"
              onClick={() => handlePreset(p.id)}
              className={`rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
                filters.preset === p.id
                  ? "bg-primary text-primary-foreground shadow-xs"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              {p.label}
            </button>
          ))}
        </div>

        {filters.preset === "custom" && (
          <div className="flex items-center gap-1.5">
            <Input
              type="date"
              aria-label="Date from"
              className="h-8 w-36 text-xs"
              value={filters.date_from || ""}
              onChange={(e) => onChange({ ...filters, date_from: e.target.value })}
            />
            <span className="text-xs text-muted-foreground">to</span>
            <Input
              type="date"
              aria-label="Date to"
              className="h-8 w-36 text-xs"
              value={filters.date_to || ""}
              onChange={(e) => onChange({ ...filters, date_to: e.target.value })}
            />
          </div>
        )}

        <select
          aria-label="Filter priority"
          className="h-8 rounded-md border border-input bg-card px-2 text-xs text-foreground"
          value={filters.priority || ""}
          onChange={(e) => onChange({ ...filters, priority: e.target.value || undefined })}
        >
          <option value="">All Priorities</option>
          <option value="HIGHEST">Highest</option>
          <option value="HIGH">High</option>
          <option value="MEDIUM">Medium</option>
          <option value="LOW">Low</option>
          <option value="LOWEST">Lowest</option>
        </select>

        <select
          aria-label="Filter issue type"
          className="h-8 rounded-md border border-input bg-card px-2 text-xs text-foreground"
          value={filters.issue_type || ""}
          onChange={(e) => onChange({ ...filters, issue_type: e.target.value || undefined })}
        >
          <option value="">All Types</option>
          <option value="EPIC">Epic</option>
          <option value="STORY">Story</option>
          <option value="TASK">Task</option>
          <option value="BUG">Bug</option>
          <option value="SUBTASK">Subtask</option>
        </select>

        {showProjectFilter && projects.length > 0 && (
          <select
            aria-label="Filter project"
            className="h-8 max-w-44 rounded-md border border-input bg-card px-2 text-xs text-foreground"
            value={filters.project_id || ""}
            onChange={(e) => onChange({ ...filters, project_id: e.target.value || undefined })}
          >
            <option value="">All Accessible Projects</option>
            {projects.map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
        )}

        {showTeamFilter && teams.length > 0 && (
          <select
            aria-label="Filter team"
            className="h-8 max-w-44 rounded-md border border-input bg-card px-2 text-xs text-foreground"
            value={filters.team_id || ""}
            onChange={(e) => onChange({ ...filters, team_id: e.target.value || undefined })}
          >
            <option value="">All Teams</option>
            {teams.map((t) => (
              <option key={t.id} value={t.id}>
                {t.label}
              </option>
            ))}
          </select>
        )}
      </div>

      {canExport && onExport && (
        <div className="flex items-center gap-2">
          <select
            aria-label="CSV export type"
            defaultValue=""
            disabled={isExporting}
            className="h-8 rounded-md border border-input bg-card px-2.5 text-xs font-medium text-foreground"
            onChange={(e) => {
              const val = e.target.value as CsvReportType | "";
              if (val) {
                onExport(val);
                e.target.value = "";
              }
            }}
          >
            <option value="" disabled>
              {isExporting ? "Exporting..." : "Export CSV..."}
            </option>
            {exportOptions.map((opt) => (
              <option key={opt.type} value={opt.type}>
                {opt.label}
              </option>
            ))}
          </select>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={isExporting}
            onClick={() => onExport(exportOptions[0]?.type || "summary")}
          >
            <Download className="h-3.5 w-3.5" />
            CSV
          </Button>
        </div>
      )}
    </div>
  );
}
