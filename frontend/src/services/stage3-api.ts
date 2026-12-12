import { apiRequest } from "@/services/api-client";
import type { ProjectMemberRead } from "@/types/stage2";
import type {
  CommentRead,
  ComponentRead,
  CustomFieldDefinitionRead,
  CustomFieldType,
  IssueCustomFieldValueRead,
  IssueLinkRead,
  IssueLinkType,
  IssuePriority,
  IssueRead,
  IssueStatus,
  IssueType,
  LabelRead,
  MyAssignedIssueRead,
  PaginatedCommentsRead,
  PaginatedHistoryRead,
  PaginatedIssuesRead,
  ProjectReadExtended,
  ProjectStatisticsRead,
} from "@/types/stage3";

export const stage3Api = {
  // Projects Lifecycle & Metadata
  listOrgProjects(orgId: string, params: { status?: "ACTIVE" | "ARCHIVED" | "ALL"; q?: string } = {}) {
    const sp = new URLSearchParams();
    if (params.status) sp.set("status", params.status);
    if (params.q) sp.set("q", params.q);
    const qs = sp.toString();
    return apiRequest<ProjectReadExtended[]>(`/organizations/${orgId}/projects${qs ? `?${qs}` : ""}`);
  },
  createProject(
    orgId: string,
    payload: {
      key: string;
      name: string;
      description?: string;
      lead_id?: string | null;
      category?: string;
      visibility?: string;
      start_date?: string | null;
      target_date?: string | null;
    },
  ) {
    return apiRequest<ProjectReadExtended>(`/organizations/${orgId}/projects`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  getProject(orgId: string, projectId: string) {
    return apiRequest<ProjectReadExtended>(`/organizations/${orgId}/projects/${projectId}`);
  },
  updateProject(
    orgId: string,
    projectId: string,
    payload: {
      key?: string;
      name?: string;
      description?: string | null;
      lead_id?: string | null;
      category?: string;
      visibility?: string;
      start_date?: string | null;
      target_date?: string | null;
    },
  ) {
    return apiRequest<ProjectReadExtended>(`/organizations/${orgId}/projects/${projectId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },
  archiveProject(orgId: string, projectId: string) {
    return apiRequest<ProjectReadExtended>(`/organizations/${orgId}/projects/${projectId}/archive`, {
      method: "POST",
    });
  },
  restoreProject(orgId: string, projectId: string) {
    return apiRequest<ProjectReadExtended>(`/organizations/${orgId}/projects/${projectId}/restore`, {
      method: "POST",
    });
  },
  getProjectStatistics(orgId: string, projectId: string) {
    return apiRequest<ProjectStatisticsRead>(
      `/organizations/${orgId}/projects/${projectId}/statistics`,
    );
  },
  updateProjectMember(orgId: string, projectId: string, membershipId: string, role: string) {
    return apiRequest<ProjectMemberRead>(
      `/organizations/${orgId}/projects/${projectId}/members/${membershipId}`,
      { method: "PATCH", body: JSON.stringify({ role }) },
    );
  },
  removeProjectMember(orgId: string, projectId: string, membershipId: string) {
    return apiRequest<{ message: string }>(
      `/organizations/${orgId}/projects/${projectId}/members/${membershipId}`,
      { method: "DELETE" },
    );
  },

  // Labels
  listLabels(orgId: string, projectId: string) {
    return apiRequest<LabelRead[]>(`/organizations/${orgId}/projects/${projectId}/labels`);
  },
  createLabel(orgId: string, projectId: string, payload: { name: string; color: string }) {
    return apiRequest<LabelRead>(`/organizations/${orgId}/projects/${projectId}/labels`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  updateLabel(
    orgId: string,
    projectId: string,
    labelId: string,
    payload: { name?: string; color?: string },
  ) {
    return apiRequest<LabelRead>(`/organizations/${orgId}/projects/${projectId}/labels/${labelId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },
  deleteLabel(orgId: string, projectId: string, labelId: string) {
    return apiRequest<{ message: string }>(
      `/organizations/${orgId}/projects/${projectId}/labels/${labelId}`,
      { method: "DELETE" },
    );
  },

  // Components
  listComponents(orgId: string, projectId: string, includeArchived = false) {
    return apiRequest<ComponentRead[]>(
      `/organizations/${orgId}/projects/${projectId}/components?include_archived=${includeArchived}`,
    );
  },
  createComponent(
    orgId: string,
    projectId: string,
    payload: { name: string; description?: string; lead_id?: string | null },
  ) {
    return apiRequest<ComponentRead>(`/organizations/${orgId}/projects/${projectId}/components`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  updateComponent(
    orgId: string,
    projectId: string,
    componentId: string,
    payload: { name?: string; description?: string | null; lead_id?: string | null; is_archived?: boolean },
  ) {
    return apiRequest<ComponentRead>(
      `/organizations/${orgId}/projects/${projectId}/components/${componentId}`,
      { method: "PATCH", body: JSON.stringify(payload) },
    );
  },
  deleteComponent(orgId: string, projectId: string, componentId: string) {
    return apiRequest<{ message: string }>(
      `/organizations/${orgId}/projects/${projectId}/components/${componentId}`,
      { method: "DELETE" },
    );
  },

  // Custom Fields
  listCustomFields(orgId: string, projectId: string, includeArchived = false) {
    return apiRequest<CustomFieldDefinitionRead[]>(
      `/organizations/${orgId}/projects/${projectId}/custom-fields?include_archived=${includeArchived}`,
    );
  },
  createCustomField(
    orgId: string,
    projectId: string,
    payload: {
      name: string;
      field_key: string;
      field_type: CustomFieldType;
      description?: string;
      is_required: boolean;
      options: string[];
    },
  ) {
    return apiRequest<CustomFieldDefinitionRead>(
      `/organizations/${orgId}/projects/${projectId}/custom-fields`,
      { method: "POST", body: JSON.stringify(payload) },
    );
  },
  updateCustomField(
    orgId: string,
    projectId: string,
    fieldId: string,
    payload: {
      name?: string;
      description?: string | null;
      is_required?: boolean;
      options?: string[];
      is_archived?: boolean;
    },
  ) {
    return apiRequest<CustomFieldDefinitionRead>(
      `/organizations/${orgId}/projects/${projectId}/custom-fields/${fieldId}`,
      { method: "PATCH", body: JSON.stringify(payload) },
    );
  },
  deleteCustomField(orgId: string, projectId: string, fieldId: string) {
    return apiRequest<{ message: string }>(
      `/organizations/${orgId}/projects/${projectId}/custom-fields/${fieldId}`,
      { method: "DELETE" },
    );
  },

  // Issues & Search
  searchProjectIssues(
    orgId: string,
    projectId: string,
    params: {
      q?: string;
      issue_type?: string;
      status?: string;
      priority?: string;
      assignee_id?: string;
      label_id?: string;
      component_id?: string;
      include_archived?: boolean;
      sort_by?: string;
      sort_dir?: string;
      page?: number;
      page_size?: number;
    } = {},
  ) {
    const sp = new URLSearchParams();
    if (params.q) sp.set("q", params.q);
    if (params.issue_type) sp.set("issue_type", params.issue_type);
    if (params.status) sp.set("status", params.status);
    if (params.priority) sp.set("priority", params.priority);
    if (params.assignee_id) sp.set("assignee_id", params.assignee_id);
    if (params.label_id) sp.set("label_id", params.label_id);
    if (params.component_id) sp.set("component_id", params.component_id);
    if (params.include_archived) sp.set("include_archived", "true");
    if (params.sort_by) sp.set("sort_by", params.sort_by);
    if (params.sort_dir) sp.set("sort_dir", params.sort_dir);
    if (params.page) sp.set("page", String(params.page));
    if (params.page_size) sp.set("page_size", String(params.page_size));
    const qs = sp.toString();
    return apiRequest<PaginatedIssuesRead>(
      `/organizations/${orgId}/projects/${projectId}/search${qs ? `?${qs}` : ""}`,
    );
  },
  createIssue(
    orgId: string,
    projectId: string,
    payload: {
      summary: string;
      description?: string;
      issue_type: IssueType;
      priority: IssuePriority;
      assignee_id?: string | null;
      parent_id?: string | null;
      start_date?: string | null;
      due_date?: string | null;
      original_estimate_minutes?: number | null;
      label_ids?: string[];
      component_ids?: string[];
      custom_fields?: Record<string, unknown>;
    },
  ) {
    return apiRequest<IssueRead>(`/organizations/${orgId}/projects/${projectId}/issues`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  getIssue(orgId: string, issueId: string) {
    return apiRequest<IssueRead>(`/organizations/${orgId}/issues/${issueId}`);
  },
  updateIssue(orgId: string, issueId: string, payload: Record<string, unknown>) {
    return apiRequest<IssueRead>(`/organizations/${orgId}/issues/${issueId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },
  updateIssueStatus(orgId: string, issueId: string, status: IssueStatus) {
    return apiRequest<IssueRead>(`/organizations/${orgId}/issues/${issueId}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    });
  },
  updateIssueAssignee(orgId: string, issueId: string, assignee_id: string | null) {
    return apiRequest<IssueRead>(`/organizations/${orgId}/issues/${issueId}/assignee`, {
      method: "PATCH",
      body: JSON.stringify({ assignee_id }),
    });
  },
  archiveIssue(orgId: string, issueId: string) {
    return apiRequest<IssueRead>(`/organizations/${orgId}/issues/${issueId}/archive`, {
      method: "POST",
    });
  },
  restoreIssue(orgId: string, issueId: string) {
    return apiRequest<IssueRead>(`/organizations/${orgId}/issues/${issueId}/restore`, {
      method: "POST",
    });
  },
  putIssueCustomFields(orgId: string, issueId: string, values: Record<string, unknown>) {
    return apiRequest<IssueCustomFieldValueRead[]>(
      `/organizations/${orgId}/issues/${issueId}/custom-fields`,
      { method: "PUT", body: JSON.stringify({ values }) },
    );
  },
  listMyIssues(scope: "assigned" | "reported" | "all" = "assigned") {
    return apiRequest<MyAssignedIssueRead[]>(`/users/me/issues?scope=${scope}`);
  },

  // Links, Comments & History
  listLinks(orgId: string, issueId: string) {
    return apiRequest<IssueLinkRead[]>(`/organizations/${orgId}/issues/${issueId}/links`);
  },
  addLink(orgId: string, issueId: string, payload: { target_issue_id: string; link_type: IssueLinkType }) {
    return apiRequest<IssueLinkRead>(`/organizations/${orgId}/issues/${issueId}/links`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  removeLink(orgId: string, issueId: string, linkId: string) {
    return apiRequest<{ message: string }>(`/organizations/${orgId}/issues/${issueId}/links/${linkId}`, {
      method: "DELETE",
    });
  },
  listComments(orgId: string, issueId: string, page = 1, pageSize = 25) {
    return apiRequest<PaginatedCommentsRead>(
      `/organizations/${orgId}/issues/${issueId}/comments?page=${page}&page_size=${pageSize}`,
    );
  },
  createComment(
    orgId: string,
    issueId: string,
    payload: {
      content: string;
      visibility: "INTERNAL" | "EXTERNAL";
      parent_comment_id?: string;
      mention_user_ids?: string[];
    },
  ) {
    return apiRequest<CommentRead>(`/organizations/${orgId}/issues/${issueId}/comments`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  updateComment(
    orgId: string,
    commentId: string,
    payload: { content?: string; visibility?: "INTERNAL" | "EXTERNAL"; mention_user_ids?: string[] },
  ) {
    return apiRequest<CommentRead>(`/organizations/${orgId}/comments/${commentId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },
  deleteComment(orgId: string, commentId: string) {
    return apiRequest<{ message: string }>(`/organizations/${orgId}/comments/${commentId}`, {
      method: "DELETE",
    });
  },
  listHistory(orgId: string, issueId: string, page = 1) {
    return apiRequest<PaginatedHistoryRead>(
      `/organizations/${orgId}/issues/${issueId}/history?page=${page}&page_size=30`,
    );
  },
};
