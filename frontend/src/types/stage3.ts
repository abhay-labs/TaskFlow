import type { ProjectRead } from "@/types/stage2";

export type IssueType = "EPIC" | "STORY" | "TASK" | "BUG" | "SUBTASK";
export type IssueStatus = "OPEN" | "IN_PROGRESS" | "RESOLVED" | "CLOSED" | (string & {});
export type IssuePriority = "LOWEST" | "LOW" | "MEDIUM" | "HIGH" | "HIGHEST";
export type IssueLinkType =
  | "BLOCKS"
  | "IS_BLOCKED_BY"
  | "RELATES_TO"
  | "DUPLICATES"
  | "IS_DUPLICATED_BY";
export type CustomFieldType =
  | "TEXT"
  | "NUMBER"
  | "DATE"
  | "BOOLEAN"
  | "SINGLE_SELECT"
  | "MULTI_SELECT"
  | "URL";

export interface ProjectReadExtended extends ProjectRead {
  lead_id?: string | null;
  lead_name?: string | null;
  category?: string;
  visibility?: string;
  status?: string;
  start_date?: string | null;
  target_date?: string | null;
  created_by_id?: string | null;
  next_issue_number?: number;
  archived_at?: string | null;
}

export interface ProjectStatisticsRead {
  project_id: string;
  total_issues: number;
  open_issues: number;
  in_progress_issues: number;
  resolved_issues: number;
  closed_issues: number;
  archived_issues: number;
  overdue_issues: number;
  member_count: number;
  by_type: Record<string, number>;
  by_priority: Record<string, number>;
}

export interface LabelRead {
  id: string;
  organization_id: string;
  project_id: string;
  name: string;
  color: string;
  created_at: string;
  updated_at: string;
}

export interface ComponentRead {
  id: string;
  organization_id: string;
  project_id: string;
  name: string;
  description?: string | null;
  lead_id?: string | null;
  lead_name?: string | null;
  is_archived: boolean;
  created_at: string;
  updated_at: string;
}

export interface CustomFieldDefinitionRead {
  id: string;
  organization_id: string;
  project_id: string;
  name: string;
  field_key: string;
  field_type: CustomFieldType;
  description?: string | null;
  is_required: boolean;
  options: string[];
  is_archived: boolean;
  created_at: string;
  updated_at: string;
}

export interface IssueUserSummary {
  id: string;
  full_name: string;
  email?: string | null;
}

export interface IssueSummaryRef {
  id: string;
  issue_key: string;
  issue_type: IssueType;
  status: IssueStatus;
  status_id?: string | null;
  status_category?: string;
  priority: IssuePriority;
  sprint_id?: string | null;
  story_points?: number | null;
  rank_order?: number;
  version?: number;
  summary: string;
}

export interface IssueCustomFieldValueRead {
  field_id: string;
  field_key: string;
  field_name: string;
  field_type: CustomFieldType;
  is_required: boolean;
  value: string | number | boolean | string[] | null;
}

export interface IssueRead {
  id: string;
  organization_id: string;
  project_id: string;
  project_key: string;
  issue_number: number;
  issue_key: string;
  issue_type: IssueType;
  status: IssueStatus;
  status_id?: string | null;
  status_category?: string;
  priority: IssuePriority;
  sprint_id?: string | null;
  story_points?: number | null;
  rank_order?: number;
  version?: number;
  summary: string;
  description?: string | null;
  reporter_id: string;
  reporter?: IssueUserSummary | null;
  assignee_id?: string | null;
  assignee?: IssueUserSummary | null;
  parent_id?: string | null;
  parent?: IssueSummaryRef | null;
  children: IssueSummaryRef[];
  start_date?: string | null;
  due_date?: string | null;
  original_estimate_minutes?: number | null;
  remaining_estimate_minutes?: number | null;
  time_spent_minutes: number;
  is_archived: boolean;
  archived_at?: string | null;
  labels: { id: string; name: string; color: string }[];
  components: { id: string; name: string }[];
  custom_fields: IssueCustomFieldValueRead[];
  created_at: string;
  updated_at: string;
}

export interface PaginatedIssuesRead {
  items: IssueRead[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface MyAssignedIssueRead {
  id: string;
  organization_id: string;
  project_id: string;
  project_key: string;
  project_name: string;
  issue_number: number;
  issue_key: string;
  issue_type: IssueType;
  status: IssueStatus;
  status_id?: string | null;
  status_category?: string;
  priority: IssuePriority;
  sprint_id?: string | null;
  story_points?: number | null;
  rank_order?: number;
  version?: number;
  summary: string;
  reporter_id: string;
  assignee_id?: string | null;
  due_date?: string | null;
  updated_at: string;
  created_at: string;
}

export interface IssueLinkRead {
  id: string;
  link_type: IssueLinkType;
  direction: "OUTBOUND" | "INBOUND";
  related_issue: IssueSummaryRef;
  created_at: string;
}

export interface CommentMentionRead {
  user_id: string;
  full_name: string;
}

export interface MentionCandidateRead {
  user_id: string;
  full_name: string;
  project_role: string;
  job_title?: string | null;
  disambiguator: string;
  email?: string | null;
}

export interface CommentRead {
  id: string;
  organization_id: string;
  project_id: string;
  issue_id: string;
  author_id: string;
  author: { id: string; full_name: string };
  parent_comment_id?: string | null;
  thread_depth?: number;
  content: string;
  visibility: "INTERNAL" | "EXTERNAL";
  is_edited: boolean;
  edited_at?: string | null;
  is_deleted?: boolean;
  mentions?: CommentMentionRead[];
  replies?: CommentRead[];
  created_at: string;
  updated_at: string;
}

export interface PaginatedCommentsRead {
  items: CommentRead[];
  total: number;
  total_comments?: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface IssueHistoryRead {
  id: string;
  issue_id: string;
  actor_id: string;
  actor_name: string;
  event_type: string;
  field_name?: string | null;
  old_value?: string | null;
  new_value?: string | null;
  visibility: string;
  metadata_json: Record<string, unknown>;
  created_at: string;
}

export interface PaginatedHistoryRead {
  items: IssueHistoryRead[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}
