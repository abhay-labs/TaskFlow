import { ApiRequestError, apiRequest, apiUrl, getAccessToken, readCookie } from "@/services/api-client";
import type {
  AssigneeWorkloadReport,
  AutomationExecution,
  AutomationRule,
  AutomationRuleCreatePayload,
  CsvReportType,
  CycleLeadTimeReport,
  OrgAnalyticsDashboard,
  PaginatedAutomationExecutions,
  ProjectAnalyticsDashboard,
  ReportFilterParams,
  SprintBurndownReport,
  SprintProgressReport,
  SprintVelocityReport,
  TeamWorkloadReport,
} from "@/types/stage7";

function buildQuery(params?: object): string {
  if (!params) return "";
  const qs = new URLSearchParams();
  for (const [key, value] of Object.entries(params as Record<string, unknown>)) {
    if (value === undefined || value === null || value === "") continue;
    qs.set(key, String(value));
  }
  const encoded = qs.toString();
  return encoded ? `?${encoded}` : "";
}

export const stage7ReportsApi = {
  getOrgDashboard(orgId: string, filters: ReportFilterParams): Promise<OrgAnalyticsDashboard> {
    return apiRequest<OrgAnalyticsDashboard>(
      `/organizations/${orgId}/reports/dashboard${buildQuery(filters)}`,
    );
  },

  getOrgCycleLeadTime(orgId: string, filters: ReportFilterParams): Promise<CycleLeadTimeReport> {
    return apiRequest<CycleLeadTimeReport>(
      `/organizations/${orgId}/reports/cycle-lead-time${buildQuery(filters)}`,
    );
  },

  getTeamWorkload(orgId: string, filters: ReportFilterParams): Promise<TeamWorkloadReport> {
    return apiRequest<TeamWorkloadReport>(
      `/organizations/${orgId}/reports/workload/teams${buildQuery(filters)}`,
    );
  },

  getOrgAssigneeWorkload(orgId: string, filters: ReportFilterParams): Promise<AssigneeWorkloadReport> {
    return apiRequest<AssigneeWorkloadReport>(
      `/organizations/${orgId}/reports/workload/assignees${buildQuery(filters)}`,
    );
  },

  getProjectDashboard(
    orgId: string,
    projectId: string,
    filters: ReportFilterParams,
  ): Promise<ProjectAnalyticsDashboard> {
    return apiRequest<ProjectAnalyticsDashboard>(
      `/organizations/${orgId}/projects/${projectId}/reports/dashboard${buildQuery(filters)}`,
    );
  },

  getProjectCycleLeadTime(
    orgId: string,
    projectId: string,
    filters: ReportFilterParams,
  ): Promise<CycleLeadTimeReport> {
    return apiRequest<CycleLeadTimeReport>(
      `/organizations/${orgId}/projects/${projectId}/reports/cycle-lead-time${buildQuery(filters)}`,
    );
  },

  getProjectAssigneeWorkload(
    orgId: string,
    projectId: string,
    filters: ReportFilterParams,
  ): Promise<AssigneeWorkloadReport> {
    return apiRequest<AssigneeWorkloadReport>(
      `/organizations/${orgId}/projects/${projectId}/reports/workload/assignees${buildQuery(filters)}`,
    );
  },

  getBoardVelocity(
    orgId: string,
    boardId: string,
    limit = 10,
    includeActive = true,
  ): Promise<SprintVelocityReport> {
    return apiRequest<SprintVelocityReport>(
      `/organizations/${orgId}/boards/${boardId}/reports/velocity${buildQuery({
        limit,
        include_active: includeActive,
      })}`,
    );
  },

  getSprintBurndown(orgId: string, sprintId: string): Promise<SprintBurndownReport> {
    return apiRequest<SprintBurndownReport>(
      `/organizations/${orgId}/sprints/${sprintId}/reports/burndown`,
    );
  },

  getSprintProgress(orgId: string, sprintId: string): Promise<SprintProgressReport> {
    return apiRequest<SprintProgressReport>(
      `/organizations/${orgId}/sprints/${sprintId}/reports/progress`,
    );
  },

  async downloadCsv(options: {
    orgId: string;
    reportType: CsvReportType;
    filters: ReportFilterParams;
    projectId?: string;
    boardId?: string;
    sprintId?: string;
  }): Promise<void> {
    const { orgId, reportType, filters, projectId, boardId, sprintId } = options;
    const basePath = projectId
      ? `/organizations/${orgId}/projects/${projectId}/reports/export`
      : `/organizations/${orgId}/reports/export`;
    const query = buildQuery({
      ...filters,
      report_type: reportType,
      format: "csv",
      board_id: boardId,
      sprint_id: sprintId,
    });
    const token = getAccessToken();
    const csrf = readCookie("taskflow_csrf");
    const headers = new Headers();
    if (token) headers.set("Authorization", `Bearer ${token}`);
    if (csrf) headers.set("X-CSRF-Token", csrf);

    const res = await fetch(apiUrl(`${basePath}${query}`), {
      method: "GET",
      credentials: "include",
      headers,
    });
    if (!res.ok) {
      throw new ApiRequestError(res.status, `http_${res.status}`, `CSV export failed (${res.status})`);
    }
    const blob = await res.blob();
    const disp = res.headers.get("content-disposition") || "";
    const match = disp.match(/filename="?([^";]+)"?/i);
    const filename = match?.[1] || `taskflow_${reportType}.csv`;
    const objectUrl = URL.createObjectURL(blob);
    try {
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
    } finally {
      URL.revokeObjectURL(objectUrl);
    }
  },
};

function autoBase(orgId: string, projectId?: string): string {
  return projectId
    ? `/organizations/${orgId}/projects/${projectId}/automation`
    : `/organizations/${orgId}/automation`;
}

export const stage7AutomationApi = {
  listRules(orgId: string, projectId?: string): Promise<AutomationRule[]> {
    return apiRequest<AutomationRule[]>(`${autoBase(orgId, projectId)}/rules`);
  },

  createRule(
    orgId: string,
    payload: AutomationRuleCreatePayload,
    projectId?: string,
  ): Promise<AutomationRule> {
    return apiRequest<AutomationRule>(`${autoBase(orgId, projectId)}/rules`, {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateRule(
    orgId: string,
    ruleId: string,
    payload: Partial<AutomationRuleCreatePayload>,
    projectId?: string,
  ): Promise<AutomationRule> {
    return apiRequest<AutomationRule>(`${autoBase(orgId, projectId)}/rules/${ruleId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
  },

  toggleRule(
    orgId: string,
    ruleId: string,
    is_enabled: boolean,
    projectId?: string,
  ): Promise<AutomationRule> {
    return apiRequest<AutomationRule>(`${autoBase(orgId, projectId)}/rules/${ruleId}/toggle`, {
      method: "POST",
      body: JSON.stringify({ is_enabled }),
    });
  },

  deleteRule(orgId: string, ruleId: string, projectId?: string): Promise<{ message: string }> {
    return apiRequest<{ message: string }>(`${autoBase(orgId, projectId)}/rules/${ruleId}`, {
      method: "DELETE",
    });
  },

  listExecutions(
    orgId: string,
    options?: {
      projectId?: string;
      ruleId?: string;
      status?: string;
      page?: number;
      pageSize?: number;
    },
  ): Promise<PaginatedAutomationExecutions> {
    const query = buildQuery({
      rule_id: options?.ruleId,
      status: options?.status,
      page: options?.page ?? 1,
      page_size: options?.pageSize ?? 25,
    });
    return apiRequest<PaginatedAutomationExecutions>(
      `${autoBase(orgId, options?.projectId)}/executions${query}`,
    );
  },

  retryExecution(
    orgId: string,
    executionId: string,
    projectId?: string,
  ): Promise<{ queued: boolean; outbox_id: string; execution_id: string }> {
    return apiRequest<{ queued: boolean; outbox_id: string; execution_id: string }>(
      `${autoBase(orgId, projectId)}/executions/${executionId}/retry`,
      { method: "POST" },
    );
  },
};

export type { AutomationExecution };
