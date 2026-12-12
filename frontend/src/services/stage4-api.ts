import { apiRequest } from "@/services/api-client";
import type {
  AvailableTransitionRead,
  BoardColumnRead,
  BoardFilterParams,
  BoardMemberRead,
  BoardMemberRole,
  BoardMoveIssueResponse,
  BoardRead,
  BoardType,
  BoardViewRead,
  BoardVisibility,
  SprintBacklogOverviewRead,
  SprintCompleteResponse,
  SprintRead,
  SprintStatisticsRead,
  StatusCategory,
  WorkflowRead,
  WorkflowStatusRead,
  WorkflowTransitionRead,
} from "@/types/stage4";

export const stage4Api = {
  // Workflows
  listWorkflows(orgId: string, projectId: string, includeArchived = false) {
    return apiRequest<WorkflowRead[]>(
      `/organizations/${orgId}/projects/${projectId}/workflows?include_archived=${includeArchived}`,
    );
  },
  createWorkflow(
    orgId: string,
    projectId: string,
    payload: {
      name: string;
      description?: string;
      is_default?: boolean;
      statuses?: {
        name: string;
        status_key: string;
        category: StatusCategory;
        color?: string;
        position?: number;
        is_initial?: boolean;
      }[];
    },
  ) {
    return apiRequest<WorkflowRead>(`/organizations/${orgId}/projects/${projectId}/workflows`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  getWorkflow(orgId: string, projectId: string, workflowId: string) {
    return apiRequest<WorkflowRead>(
      `/organizations/${orgId}/projects/${projectId}/workflows/${workflowId}`,
    );
  },
  updateWorkflow(
    orgId: string,
    projectId: string,
    workflowId: string,
    payload: { name?: string; description?: string | null; is_default?: boolean },
  ) {
    return apiRequest<WorkflowRead>(
      `/organizations/${orgId}/projects/${projectId}/workflows/${workflowId}`,
      { method: "PATCH", body: JSON.stringify(payload) },
    );
  },
  archiveWorkflow(orgId: string, projectId: string, workflowId: string) {
    return apiRequest<WorkflowRead>(
      `/organizations/${orgId}/projects/${projectId}/workflows/${workflowId}/archive`,
      { method: "POST" },
    );
  },
  createStatus(
    orgId: string,
    projectId: string,
    workflowId: string,
    payload: {
      name: string;
      status_key: string;
      category: StatusCategory;
      color?: string;
      position?: number;
      is_initial?: boolean;
    },
  ) {
    return apiRequest<WorkflowStatusRead>(
      `/organizations/${orgId}/projects/${projectId}/workflows/${workflowId}/statuses`,
      { method: "POST", body: JSON.stringify(payload) },
    );
  },
  updateStatus(
    orgId: string,
    projectId: string,
    workflowId: string,
    statusId: string,
    payload: {
      name?: string;
      category?: StatusCategory;
      color?: string;
      position?: number;
      is_initial?: boolean;
    },
  ) {
    return apiRequest<WorkflowStatusRead>(
      `/organizations/${orgId}/projects/${projectId}/workflows/${workflowId}/statuses/${statusId}`,
      { method: "PATCH", body: JSON.stringify(payload) },
    );
  },
  deleteStatus(orgId: string, projectId: string, workflowId: string, statusId: string) {
    return apiRequest<void>(
      `/organizations/${orgId}/projects/${projectId}/workflows/${workflowId}/statuses/${statusId}`,
      { method: "DELETE" },
    );
  },
  createTransition(
    orgId: string,
    projectId: string,
    workflowId: string,
    payload: {
      name: string;
      from_status_id?: string | null;
      to_status_id: string;
      allowed_roles?: string[];
      required_fields?: string[];
      conditions?: Record<string, unknown>;
      validation_message?: string | null;
      position?: number;
    },
  ) {
    return apiRequest<WorkflowTransitionRead>(
      `/organizations/${orgId}/projects/${projectId}/workflows/${workflowId}/transitions`,
      { method: "POST", body: JSON.stringify(payload) },
    );
  },
  updateTransition(
    orgId: string,
    projectId: string,
    workflowId: string,
    transitionId: string,
    payload: {
      name?: string;
      from_status_id?: string | null;
      to_status_id?: string;
      allowed_roles?: string[];
      required_fields?: string[];
      conditions?: Record<string, unknown>;
      validation_message?: string | null;
      position?: number;
    },
  ) {
    return apiRequest<WorkflowTransitionRead>(
      `/organizations/${orgId}/projects/${projectId}/workflows/${workflowId}/transitions/${transitionId}`,
      { method: "PATCH", body: JSON.stringify(payload) },
    );
  },
  deleteTransition(orgId: string, projectId: string, workflowId: string, transitionId: string) {
    return apiRequest<void>(
      `/organizations/${orgId}/projects/${projectId}/workflows/${workflowId}/transitions/${transitionId}`,
      { method: "DELETE" },
    );
  },
  listAvailableTransitions(orgId: string, issueId: string) {
    return apiRequest<AvailableTransitionRead[]>(
      `/organizations/${orgId}/issues/${issueId}/transitions`,
    );
  },

  // Boards & Columns
  listBoards(orgId: string, projectId: string, includeArchived = false) {
    return apiRequest<BoardRead[]>(
      `/organizations/${orgId}/projects/${projectId}/boards?include_archived=${includeArchived}`,
    );
  },
  createBoard(
    orgId: string,
    projectId: string,
    payload: {
      name: string;
      description?: string;
      board_type: BoardType;
      workflow_id?: string;
      visibility?: BoardVisibility;
      is_default?: boolean;
    },
  ) {
    return apiRequest<BoardRead>(`/organizations/${orgId}/projects/${projectId}/boards`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  getBoard(orgId: string, boardId: string) {
    return apiRequest<BoardRead>(`/organizations/${orgId}/boards/${boardId}`);
  },
  updateBoard(
    orgId: string,
    boardId: string,
    payload: {
      name?: string;
      description?: string | null;
      workflow_id?: string;
      visibility?: BoardVisibility;
      is_default?: boolean;
    },
  ) {
    return apiRequest<BoardRead>(`/organizations/${orgId}/boards/${boardId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },
  archiveBoard(orgId: string, boardId: string) {
    return apiRequest<BoardRead>(`/organizations/${orgId}/boards/${boardId}/archive`, {
      method: "POST",
    });
  },
  restoreBoard(orgId: string, boardId: string) {
    return apiRequest<BoardRead>(`/organizations/${orgId}/boards/${boardId}/restore`, {
      method: "POST",
    });
  },
  getBoardView(orgId: string, boardId: string, filters: BoardFilterParams = {}) {
    const sp = new URLSearchParams();
    if (filters.q) sp.set("q", filters.q);
    if (filters.assignee_id) sp.set("assignee_id", filters.assignee_id);
    if (filters.issue_type) sp.set("issue_type", filters.issue_type);
    if (filters.priority) sp.set("priority", filters.priority);
    if (filters.label_id) sp.set("label_id", filters.label_id);
    if (filters.sprint_id) sp.set("sprint_id", filters.sprint_id);
    const qs = sp.toString();
    return apiRequest<BoardViewRead>(
      `/organizations/${orgId}/boards/${boardId}/view${qs ? `?${qs}` : ""}`,
    );
  },
  moveBoardIssue(
    orgId: string,
    boardId: string,
    payload: {
      issue_id: string;
      target_column_id: string;
      target_status_id?: string;
      before_issue_id?: string | null;
      after_issue_id?: string | null;
      sprint_id?: string | null;
      expected_version?: number;
    },
  ) {
    return apiRequest<BoardMoveIssueResponse>(`/organizations/${orgId}/boards/${boardId}/move-issue`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  reorderBacklog(
    orgId: string,
    boardId: string,
    payload: {
      issue_id: string;
      before_issue_id?: string | null;
      after_issue_id?: string | null;
      sprint_id?: string | null;
    },
  ) {
    return apiRequest<{ issue_id: string; rank_order: number; version: number }>(
      `/organizations/${orgId}/boards/${boardId}/backlog/reorder`,
      { method: "POST", body: JSON.stringify(payload) },
    );
  },
  createColumn(
    orgId: string,
    boardId: string,
    payload: { name: string; wip_limit?: number | null; status_ids: string[]; position?: number },
  ) {
    return apiRequest<BoardColumnRead>(`/organizations/${orgId}/boards/${boardId}/columns`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  updateColumn(
    orgId: string,
    boardId: string,
    columnId: string,
    payload: {
      name?: string;
      wip_limit?: number | null;
      clear_wip_limit?: boolean;
      status_ids?: string[];
      position?: number;
    },
  ) {
    return apiRequest<BoardColumnRead>(
      `/organizations/${orgId}/boards/${boardId}/columns/${columnId}`,
      { method: "PATCH", body: JSON.stringify(payload) },
    );
  },
  deleteColumn(orgId: string, boardId: string, columnId: string) {
    return apiRequest<void>(`/organizations/${orgId}/boards/${boardId}/columns/${columnId}`, {
      method: "DELETE",
    });
  },
  listBoardMembers(orgId: string, boardId: string) {
    return apiRequest<BoardMemberRead[]>(`/organizations/${orgId}/boards/${boardId}/members`);
  },
  addBoardMember(orgId: string, boardId: string, payload: { user_id: string; role: BoardMemberRole }) {
    return apiRequest<BoardMemberRead>(`/organizations/${orgId}/boards/${boardId}/members`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  removeBoardMember(orgId: string, boardId: string, userId: string) {
    return apiRequest<void>(`/organizations/${orgId}/boards/${boardId}/members/${userId}`, {
      method: "DELETE",
    });
  },

  // Scrum Backlog & Sprints
  getBacklog(orgId: string, boardId: string, filters: BoardFilterParams = {}) {
    const sp = new URLSearchParams();
    if (filters.q) sp.set("q", filters.q);
    if (filters.issue_type) sp.set("issue_type", filters.issue_type);
    if (filters.priority) sp.set("priority", filters.priority);
    if (filters.assignee_id) sp.set("assignee_id", filters.assignee_id);
    const qs = sp.toString();
    return apiRequest<SprintBacklogOverviewRead>(
      `/organizations/${orgId}/boards/${boardId}/backlog${qs ? `?${qs}` : ""}`,
    );
  },
  createSprint(
    orgId: string,
    boardId: string,
    payload: { name: string; goal?: string; start_date?: string | null; end_date?: string | null },
  ) {
    return apiRequest<SprintRead>(`/organizations/${orgId}/boards/${boardId}/sprints`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  allocateSprintIssues(
    orgId: string,
    boardId: string,
    payload: { sprint_id: string | null; issue_ids: string[] },
  ) {
    return apiRequest<{ updated: number; sprint_id: string | null }>(
      `/organizations/${orgId}/boards/${boardId}/sprints/allocate`,
      { method: "POST", body: JSON.stringify(payload) },
    );
  },
  startSprint(
    orgId: string,
    sprintId: string,
    payload: { start_date?: string | null; end_date?: string | null; goal?: string | null } = {},
  ) {
    return apiRequest<SprintRead>(`/organizations/${orgId}/sprints/${sprintId}/start`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  completeSprint(
    orgId: string,
    sprintId: string,
    payload: { incomplete_action: "BACKLOG" | "MOVE_TO_SPRINT"; target_sprint_id?: string | null },
  ) {
    return apiRequest<SprintCompleteResponse>(`/organizations/${orgId}/sprints/${sprintId}/complete`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },
  cancelSprint(orgId: string, sprintId: string) {
    return apiRequest<SprintRead>(`/organizations/${orgId}/sprints/${sprintId}/cancel`, {
      method: "POST",
    });
  },
  getSprintStatistics(orgId: string, sprintId: string) {
    return apiRequest<SprintStatisticsRead>(`/organizations/${orgId}/sprints/${sprintId}/statistics`);
  },
};
