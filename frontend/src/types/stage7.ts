export type DatePreset = "7d" | "30d" | "90d" | "custom";
export type Granularity = "auto" | "day" | "week";
export type CsvReportType =
  | "summary"
  | "status_distribution"
  | "priority_distribution"
  | "created_vs_resolved"
  | "cycle_lead_time"
  | "team_workload"
  | "assignee_workload"
  | "sprint_velocity"
  | "sprint_burndown";

export interface ReportFilterParams {
  preset: DatePreset;
  date_from?: string;
  date_to?: string;
  granularity?: Granularity;
  issue_type?: string;
  priority?: string;
  assignee_id?: string;
  project_id?: string;
  team_id?: string;
  include_archived?: boolean;
}

export interface StatusDistributionItem {
  status_key: string;
  status_name: string;
  category: string;
  color: string;
  count: number;
  story_points: number;
  percent: number;
}

export interface StatusDistributionReport {
  scope: "organization" | "project";
  total_issues: number;
  total_story_points: number;
  items: StatusDistributionItem[];
  by_category: Record<string, number>;
  date_from: string;
  date_to: string;
}

export interface PriorityDistributionItem {
  priority: string;
  total_count: number;
  open_count: number;
  done_count: number;
  story_points: number;
  percent: number;
}

export interface PriorityDistributionReport {
  scope: "organization" | "project";
  total_issues: number;
  items: PriorityDistributionItem[];
  date_from: string;
  date_to: string;
}

export interface CreatedVsResolvedPoint {
  bucket_start: string;
  bucket_end: string;
  label: string;
  created_count: number;
  resolved_count: number;
  net_change: number;
  cumulative_net: number;
}

export interface CreatedVsResolvedReport {
  scope: "organization" | "project";
  granularity: "day" | "week";
  date_from: string;
  date_to: string;
  total_created: number;
  total_resolved: number;
  net_change: number;
  series: CreatedVsResolvedPoint[];
}

export interface DurationStats {
  sample_size: number;
  avg_hours: number | null;
  median_hours: number | null;
  p85_hours: number | null;
  p95_hours: number | null;
  min_hours: number | null;
  max_hours: number | null;
}

export interface DurationHistogramBucket {
  label: string;
  count: number;
}

export interface ResolvedIssueCycleLeadRow {
  issue_id: string;
  issue_key: string;
  summary: string;
  issue_type: string;
  priority: string;
  status: string;
  created_at: string;
  resolved_at: string;
  lead_time_hours: number;
  cycle_time_hours: number | null;
}

export interface CycleLeadTimeReport {
  scope: "organization" | "project";
  date_from: string;
  date_to: string;
  resolved_issues_count: number;
  skipped_in_progress_count: number;
  lead_time: DurationStats;
  cycle_time: DurationStats;
  lead_histogram: DurationHistogramBucket[];
  cycle_histogram: DurationHistogramBucket[];
  recent_issues: ResolvedIssueCycleLeadRow[];
}

export interface DashboardSummaryKpis {
  total_issues: number;
  todo_issues: number;
  in_progress_issues: number;
  done_issues: number;
  completion_rate_percent: number;
  unassigned_issues: number;
  overdue_issues: number;
  created_in_range: number;
  resolved_in_range: number;
  total_story_points: number;
  completed_story_points: number;
  avg_cycle_time_hours: number | null;
  median_cycle_time_hours: number | null;
  avg_lead_time_hours: number | null;
  median_lead_time_hours: number | null;
}

export interface ProjectBreakdownItem {
  project_id: string;
  project_key: string;
  project_name: string;
  visibility: string;
  total_issues: number;
  open_issues: number;
  done_issues: number;
  overdue_issues: number;
  completion_rate_percent: number;
}

export interface ActiveSprintOverview {
  sprint_id: string;
  sprint_name: string;
  board_id: string;
  board_name: string;
  total_issues: number;
  done_issues: number;
  total_story_points: number;
  completed_story_points: number;
  completion_percent: number;
  end_date: string | null;
}

export interface OrgAnalyticsDashboard {
  organization_id: string;
  date_from: string;
  date_to: string;
  total_projects: number;
  active_sprints_count: number;
  kpis: DashboardSummaryKpis;
  status_distribution: StatusDistributionItem[];
  priority_distribution: PriorityDistributionItem[];
  created_vs_resolved: CreatedVsResolvedPoint[];
  project_breakdown: ProjectBreakdownItem[];
}

export interface ProjectAnalyticsDashboard {
  organization_id: string;
  project_id: string;
  project_key: string;
  project_name: string;
  date_from: string;
  date_to: string;
  kpis: DashboardSummaryKpis;
  status_distribution: StatusDistributionItem[];
  priority_distribution: PriorityDistributionItem[];
  created_vs_resolved: CreatedVsResolvedPoint[];
  active_sprints: ActiveSprintOverview[];
}

export interface SprintVelocityItem {
  sprint_id: string;
  sprint_name: string;
  status: string;
  start_date: string | null;
  end_date: string | null;
  started_at: string | null;
  completed_at: string | null;
  committed_issues: number;
  completed_issues: number;
  planned_points: number;
  committed_points: number;
  completed_points: number;
  unestimated_issues: number;
  scope_added_issues: number;
  scope_removed_issues: number;
  completion_percent: number;
}

export interface SprintVelocityReport {
  board_id: string;
  board_name: string;
  project_id: string;
  completed_sprints_count: number;
  average_velocity_points: number;
  average_velocity_issues: number;
  items: SprintVelocityItem[];
}

export interface SprintBurndownPoint {
  day: string;
  ideal_remaining_points: number;
  actual_remaining_points: number | null;
  ideal_remaining_issues: number;
  actual_remaining_issues: number | null;
  scope_added_issues: number;
  scope_removed_issues: number;
  completed_on_day: number;
}

export interface SprintBurndownReport {
  sprint_id: string;
  sprint_name: string;
  sprint_status: string;
  board_id: string;
  board_name: string;
  start_date: string | null;
  end_date: string | null;
  is_started: boolean;
  initial_points: number;
  initial_issues: number;
  remaining_points: number;
  remaining_issues: number;
  series: SprintBurndownPoint[];
}

export interface SprintProgressReport {
  sprint_id: string;
  sprint_name: string;
  sprint_status: string;
  board_id: string;
  board_name: string;
  goal: string | null;
  start_date: string | null;
  end_date: string | null;
  is_overdue: boolean;
  days_elapsed: number;
  days_remaining: number;
  total_issues: number;
  todo_issues: number;
  in_progress_issues: number;
  done_issues: number;
  blocked_issues: number;
  total_story_points: number;
  completed_story_points: number;
  remaining_story_points: number;
  completion_percent: number;
  points_completion_percent: number;
  priority_breakdown: PriorityDistributionItem[];
  scope_added_count: number;
  scope_removed_count: number;
}

export interface TeamWorkloadItem {
  team_id: string;
  team_name: string;
  department: string | null;
  member_count: number;
  open_issues: number;
  in_progress_issues: number;
  done_in_range_issues: number;
  overdue_issues: number;
  open_story_points: number;
  high_priority_issues: number;
  priority_counts: Record<string, number>;
}

export interface TeamWorkloadReport {
  organization_id: string;
  date_from: string;
  date_to: string;
  org_distinct_open_issues: number;
  items: TeamWorkloadItem[];
}

export interface AssigneeWorkloadItem {
  assignee_id: string | null;
  full_name: string;
  email: string | null;
  is_unassigned: boolean;
  total_assigned: number;
  todo_issues: number;
  in_progress_issues: number;
  open_issues: number;
  done_in_range_issues: number;
  overdue_issues: number;
  open_story_points: number;
  estimated_minutes: number;
  remaining_minutes: number;
  priority_counts: Record<string, number>;
}

export interface AssigneeWorkloadReport {
  scope: "organization" | "project";
  date_from: string;
  date_to: string;
  total_open_issues: number;
  unassigned_open_issues: number;
  items: AssigneeWorkloadItem[];
}

// --- Phase 7E: Automation Console Types ---

export type AutomationTriggerEvent =
  | "ISSUE_CREATED"
  | "ISSUE_UPDATED"
  | "ISSUE_STATUS_CHANGED"
  | "ISSUE_ASSIGNED"
  | "ISSUE_PRIORITY_CHANGED"
  | "ISSUE_DUE_DATE_CHANGED"
  | "COMMENT_CREATED";

export type ConditionField =
  | "issue_type"
  | "priority"
  | "status_key"
  | "status_category"
  | "assignee_id"
  | "reporter_id"
  | "story_points"
  | "due_date"
  | "labels"
  | "comment_visibility"
  | "old_status_key"
  | "new_status_key"
  | "old_priority"
  | "new_priority";

export type ConditionOperator =
  | "eq"
  | "neq"
  | "in"
  | "not_in"
  | "contains"
  | "is_empty"
  | "is_not_empty"
  | "changed_to"
  | "changed_from"
  | "gt"
  | "gte"
  | "lt"
  | "lte";

export interface ConditionPredicate {
  kind: "predicate";
  field: ConditionField;
  op: ConditionOperator;
  value?: string | number | boolean | string[] | null;
}

export interface ConditionGroup {
  kind: "group";
  op: "AND" | "OR";
  rules: Array<ConditionGroup | ConditionPredicate>;
}

export type AutomationAction =
  | {
      type: "UPDATE_FIELDS";
      priority?: string;
      story_points?: number;
      due_date?: string;
      due_in_days?: number;
      add_label_ids?: string[];
      remove_label_ids?: string[];
    }
  | {
      type: "CHANGE_STATUS";
      target_status_key?: string;
      target_status_id?: string;
    }
  | {
      type: "ASSIGN_ISSUE";
      mode: "USER" | "REPORTER" | "UNASSIGN";
      assignee_id?: string;
    }
  | {
      type: "ADD_COMMENT";
      content: string;
      visibility: "INTERNAL" | "EXTERNAL";
    }
  | {
      type: "SEND_NOTIFICATION";
      recipient_mode: "ASSIGNEE" | "REPORTER" | "PROJECT_ADMINS" | "USER";
      user_id?: string;
      message: string;
      visibility: "INTERNAL" | "EXTERNAL";
    };

export interface AutomationRule {
  id: string;
  organization_id: string;
  project_id: string | null;
  name: string;
  description: string | null;
  is_enabled: boolean;
  priority_order: number;
  trigger_event: AutomationTriggerEvent;
  condition_json: ConditionGroup;
  actions_json: AutomationAction[];
  execution_scope: "ALL_ISSUES" | "EXTERNAL_ONLY";
  consecutive_failures: number;
  disabled_reason: string | null;
  last_triggered_at: string | null;
  created_by_id: string | null;
  updated_by_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface AutomationRuleCreatePayload {
  name: string;
  description?: string;
  is_enabled?: boolean;
  priority_order?: number;
  trigger_event: AutomationTriggerEvent;
  condition: ConditionGroup;
  actions: AutomationAction[];
  execution_scope?: "ALL_ISSUES" | "EXTERNAL_ONLY";
}

export interface AutomationExecution {
  id: string;
  organization_id: string;
  project_id: string;
  rule_id: string;
  rule_name?: string | null;
  rule_scope?: "PROJECT" | "ORGANIZATION" | null;
  outbox_event_id: string | null;
  issue_id: string | null;
  correlation_id: string;
  depth: number;
  status: string;
  attempt_count: number;
  duration_ms: number;
  actions_summary_json: Record<string, unknown>[];
  error_code: string | null;
  error_message: string | null;
  created_at: string;
}

export interface PaginatedAutomationExecutions {
  items: AutomationExecution[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}
