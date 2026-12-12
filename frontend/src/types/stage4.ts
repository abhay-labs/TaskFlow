import type { IssuePriority, IssueRead, IssueType } from "@/types/stage3";

export type StatusCategory = "TO_DO" | "IN_PROGRESS" | "DONE";
export type BoardType = "KANBAN" | "SCRUM";
export type BoardVisibility = "PROJECT" | "INTERNAL_ONLY" | "PRIVATE";
export type BoardMemberRole = "ADMIN" | "EDITOR" | "VIEWER";
export type SprintStatus = "PLANNED" | "ACTIVE" | "COMPLETED" | "CANCELLED";

export interface WorkflowStatusRead {
  id: string;
  organization_id: string;
  workflow_id: string;
  name: string;
  status_key: string;
  category: StatusCategory;
  color: string;
  position: number;
  is_initial: boolean;
  created_at: string;
  updated_at: string;
}

export interface WorkflowTransitionRead {
  id: string;
  organization_id: string;
  workflow_id: string;
  name: string;
  from_status_id?: string | null;
  to_status_id: string;
  allowed_roles: string[];
  required_fields: string[];
  conditions: Record<string, unknown>;
  validation_message?: string | null;
  position: number;
  created_at: string;
  updated_at: string;
}

export interface WorkflowRead {
  id: string;
  organization_id: string;
  project_id: string;
  name: string;
  description?: string | null;
  is_default: boolean;
  is_archived: boolean;
  statuses: WorkflowStatusRead[];
  transitions: WorkflowTransitionRead[];
  created_at: string;
  updated_at: string;
}

export interface AvailableTransitionRead {
  transition_id: string;
  name: string;
  to_status: WorkflowStatusRead;
  allowed: boolean;
  reason?: string | null;
}

export interface BoardColumnRead {
  id: string;
  organization_id: string;
  board_id: string;
  name: string;
  position: number;
  wip_limit?: number | null;
  status_ids: string[];
  created_at: string;
  updated_at: string;
}

export interface BoardRead {
  id: string;
  organization_id: string;
  project_id: string;
  name: string;
  description?: string | null;
  board_type: BoardType;
  workflow_id?: string | null;
  visibility: BoardVisibility;
  filter_config: Record<string, unknown>;
  is_default: boolean;
  is_archived: boolean;
  columns: BoardColumnRead[];
  created_at: string;
  updated_at: string;
}

export interface BoardMemberRead {
  id: string;
  board_id: string;
  user_id: string;
  full_name: string;
  email?: string | null;
  role: BoardMemberRole;
  joined_at: string;
}

export interface BoardWarningRead {
  code: string;
  column_id: string;
  column_name: string;
  current_count: number;
  wip_limit: number;
  message: string;
}

export interface BoardSprintSummary {
  id: string;
  name: string;
  goal?: string | null;
  status: SprintStatus;
  start_date?: string | null;
  end_date?: string | null;
}

export interface BoardColumnIssuesRead {
  column: BoardColumnRead;
  issue_count: number;
  wip_exceeded: boolean;
  issues: IssueRead[];
}

export interface BoardViewRead {
  board: BoardRead;
  workflow: WorkflowRead;
  columns: BoardColumnIssuesRead[];
  warnings: BoardWarningRead[];
  active_sprint?: BoardSprintSummary | null;
  planned_sprints: BoardSprintSummary[];
}

export interface BoardMoveIssueResponse {
  issue: IssueRead;
  target_column_id: string;
  warnings: BoardWarningRead[];
  column_counts: Record<string, number>;
}

export interface SprintStatisticsRead {
  sprint_id: string;
  total_issues: number;
  completed_issues: number;
  incomplete_issues: number;
  total_story_points: number;
  completed_story_points: number;
  remaining_story_points: number;
  completion_percent: number;
}

export interface SprintRead {
  id: string;
  organization_id: string;
  project_id: string;
  board_id: string;
  name: string;
  goal?: string | null;
  status: SprintStatus;
  start_date?: string | null;
  end_date?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  cancelled_at?: string | null;
  issue_count: number;
  total_story_points: number;
  completed_story_points: number;
  issues: IssueRead[];
  created_at: string;
  updated_at: string;
}

export interface SprintBacklogOverviewRead {
  board_id: string;
  project_id: string;
  sprints: SprintRead[];
  backlog_issues: IssueRead[];
  completed_sprints: SprintRead[];
}

export interface SprintCompleteResponse {
  sprint: SprintRead;
  statistics: SprintStatisticsRead;
  moved_incomplete_count: number;
  moved_to_sprint_id?: string | null;
}

export interface BoardFilterParams {
  q?: string;
  assignee_id?: string;
  issue_type?: IssueType | "";
  priority?: IssuePriority | "";
  label_id?: string;
  sprint_id?: string;
}

export interface RealtimeEventEnvelope {
  event_id: string;
  event_type: string;
  organization_id: string;
  project_id?: string | null;
  board_id?: string | null;
  recipient_user_id?: string | null;
  visibility: string;
  occurred_at: string;
  payload: Record<string, unknown>;
}
