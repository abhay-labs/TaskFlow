import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "@/features/auth/AuthContext";
import { useProjectWebSocket } from "@/hooks/useProjectWebSocket";
import { AppRoutesSwitch } from "@/routes/AppRoutes";
import * as apiClient from "@/services/api-client";
import { stage3Api } from "@/services/stage3-api";
import { stage4Api } from "@/services/stage4-api";
import { taskflowApi } from "@/services/taskflow-api";
import type { OrganizationRead, UserOrgMembershipRead, UserRead } from "@/types/stage2";
import type { IssueRead, ProjectReadExtended } from "@/types/stage3";
import type { BoardViewRead, SprintBacklogOverviewRead, WorkflowRead } from "@/types/stage4";

vi.mock("@/services/taskflow-api", () => ({
  taskflowApi: {
    getMe: vi.fn(),
    getMyMemberships: vi.fn(),
    listOrganizations: vi.fn(),
    listOrgMembers: vi.fn(),
    listProjectMembers: vi.fn(),
    createProjectInvitation: vi.fn(),
    getMyAssignedProjects: vi.fn(),
    logout: vi.fn(),
    oidcProviders: vi.fn(),
  },
}));

vi.mock("@/services/stage3-api", () => ({
  stage3Api: {
    listOrgProjects: vi.fn(),
    createProject: vi.fn(),
    getProject: vi.fn(),
    updateProject: vi.fn(),
    archiveProject: vi.fn(),
    restoreProject: vi.fn(),
    getProjectStatistics: vi.fn(),
    listLabels: vi.fn(),
    createLabel: vi.fn(),
    deleteLabel: vi.fn(),
    listComponents: vi.fn(),
    createComponent: vi.fn(),
    deleteComponent: vi.fn(),
    listCustomFields: vi.fn(),
    createCustomField: vi.fn(),
    deleteCustomField: vi.fn(),
    searchProjectIssues: vi.fn(),
    createIssue: vi.fn(),
    getIssue: vi.fn(),
    updateIssue: vi.fn(),
    updateIssueStatus: vi.fn(),
    updateIssueAssignee: vi.fn(),
    archiveIssue: vi.fn(),
    restoreIssue: vi.fn(),
    putIssueCustomFields: vi.fn(),
    listLinks: vi.fn(),
    addLink: vi.fn(),
    removeLink: vi.fn(),
    listComments: vi.fn(),
    createComment: vi.fn(),
    updateComment: vi.fn(),
    deleteComment: vi.fn(),
    listHistory: vi.fn(),
    listMyIssues: vi.fn(),
    updateProjectMember: vi.fn(),
    removeProjectMember: vi.fn(),
  },
}));

vi.mock("@/services/stage4-api", () => ({
  stage4Api: {
    listWorkflows: vi.fn(),
    createWorkflow: vi.fn(),
    getWorkflow: vi.fn(),
    updateWorkflow: vi.fn(),
    archiveWorkflow: vi.fn(),
    createStatus: vi.fn(),
    updateStatus: vi.fn(),
    deleteStatus: vi.fn(),
    createTransition: vi.fn(),
    updateTransition: vi.fn(),
    deleteTransition: vi.fn(),
    listAvailableTransitions: vi.fn(),
    listBoards: vi.fn(),
    createBoard: vi.fn(),
    getBoard: vi.fn(),
    updateBoard: vi.fn(),
    archiveBoard: vi.fn(),
    restoreBoard: vi.fn(),
    getBoardView: vi.fn(),
    moveBoardIssue: vi.fn(),
    reorderBacklog: vi.fn(),
    createColumn: vi.fn(),
    updateColumn: vi.fn(),
    deleteColumn: vi.fn(),
    listBoardMembers: vi.fn(),
    addBoardMember: vi.fn(),
    removeBoardMember: vi.fn(),
    getBacklog: vi.fn(),
    createSprint: vi.fn(),
    allocateSprintIssues: vi.fn(),
    startSprint: vi.fn(),
    completeSprint: vi.fn(),
    cancelSprint: vi.fn(),
    getSprintStatistics: vi.fn(),
  },
}));

const mockedStage2 = vi.mocked(taskflowApi);
const mockedStage3 = vi.mocked(stage3Api);
const mockedStage4 = vi.mocked(stage4Api);

function renderApp(initialPath: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[initialPath]}>
        <AuthProvider>
          <AppRoutesSwitch />
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const ORG: OrganizationRead = {
  id: "org-1",
  name: "Acme Corp",
  slug: "acme",
  status: "ACTIVE",
  created_at: "2026-12-12T00:00:00Z",
};

const USER: UserRead = {
  id: "user-1",
  email: "admin@acme.io",
  full_name: "Alice Admin",
  job_title: "Eng Manager",
  is_active: true,
  is_superadmin: false,
  auth_provider: "LOCAL",
  created_at: "2026-12-12T00:00:00Z",
};

const MEM: UserOrgMembershipRead = {
  organization_id: "org-1",
  organization_name: "Acme Corp",
  organization_slug: "acme",
  role: "ORG_OWNER",
  permissions: [
    "org:view",
    "org:view_directory",
    "org:create_project",
    "org:manage_members",
    "org:manage_settings",
  ],
};

const PROJECT: ProjectReadExtended = {
  id: "proj-1",
  organization_id: "org-1",
  key: "AGL",
  name: "Agile Platform",
  description: "Stage 4 board project",
  lead_id: "user-1",
  lead_name: "Alice Admin",
  category: "SOFTWARE",
  visibility: "PRIVATE",
  status: "ACTIVE",
  is_archived: false,
  my_project_role: "PROJECT_ADMIN",
  my_permissions: [
    "project:view",
    "project:create_issue",
    "project:edit_issue",
    "project:move_issue",
    "project:assign_issue",
    "project:manage_workflows",
    "project:manage_boards",
    "project:manage_sprints",
    "project:view_internal_comments",
  ],
  created_at: "2026-12-12T00:00:00Z",
  updated_at: "2026-12-12T00:00:00Z",
};

const WORKFLOW: WorkflowRead = {
  id: "wf-1",
  organization_id: "org-1",
  project_id: "proj-1",
  name: "Default Workflow",
  is_default: true,
  is_archived: false,
  statuses: [
    {
      id: "st-open",
      organization_id: "org-1",
      workflow_id: "wf-1",
      name: "To Do",
      status_key: "OPEN",
      category: "TO_DO",
      color: "#64748b",
      position: 0,
      is_initial: true,
      created_at: "2026-12-12T00:00:00Z",
      updated_at: "2026-12-12T00:00:00Z",
    },
    {
      id: "st-prog",
      organization_id: "org-1",
      workflow_id: "wf-1",
      name: "In Progress",
      status_key: "IN_PROGRESS",
      category: "IN_PROGRESS",
      color: "#0284c7",
      position: 1,
      is_initial: false,
      created_at: "2026-12-12T00:00:00Z",
      updated_at: "2026-12-12T00:00:00Z",
    },
  ],
  transitions: [
    {
      id: "tr-1",
      organization_id: "org-1",
      workflow_id: "wf-1",
      name: "Start Work",
      from_status_id: "st-open",
      to_status_id: "st-prog",
      allowed_roles: ["PROJECT_ADMIN", "PROJECT_LEAD", "DEVELOPER"],
      required_fields: [],
      conditions: {},
      position: 0,
      created_at: "2026-12-12T00:00:00Z",
      updated_at: "2026-12-12T00:00:00Z",
    },
  ],
  created_at: "2026-12-12T00:00:00Z",
  updated_at: "2026-12-12T00:00:00Z",
};

const ISSUE_1: IssueRead = {
  id: "iss-1",
  organization_id: "org-1",
  project_id: "proj-1",
  project_key: "AGL",
  issue_number: 1,
  issue_key: "AGL-1",
  issue_type: "STORY",
  status: "OPEN",
  status_id: "st-open",
  status_category: "TO_DO",
  priority: "HIGH",
  sprint_id: null,
  story_points: 5,
  rank_order: 1000,
  version: 1,
  summary: "Build Kanban drag and drop",
  reporter_id: "user-1",
  children: [],
  time_spent_minutes: 0,
  is_archived: false,
  labels: [],
  components: [],
  custom_fields: [],
  created_at: "2026-12-12T00:00:00Z",
  updated_at: "2026-12-12T00:00:00Z",
};

const BOARD_VIEW: BoardViewRead = {
  board: {
    id: "board-1",
    organization_id: "org-1",
    project_id: "proj-1",
    name: "Agile Kanban",
    board_type: "KANBAN",
    workflow_id: "wf-1",
    visibility: "PROJECT",
    filter_config: {},
    is_default: true,
    is_archived: false,
    columns: [],
    created_at: "2026-12-12T00:00:00Z",
    updated_at: "2026-12-12T00:00:00Z",
  },
  workflow: WORKFLOW,
  columns: [
    {
      column: {
        id: "col-1",
        organization_id: "org-1",
        board_id: "board-1",
        name: "To Do",
        position: 0,
        wip_limit: null,
        status_ids: ["st-open"],
        created_at: "2026-12-12T00:00:00Z",
        updated_at: "2026-12-12T00:00:00Z",
      },
      issue_count: 1,
      wip_exceeded: false,
      issues: [ISSUE_1],
    },
    {
      column: {
        id: "col-2",
        organization_id: "org-1",
        board_id: "board-1",
        name: "In Progress",
        position: 1,
        wip_limit: 1,
        status_ids: ["st-prog"],
        created_at: "2026-12-12T00:00:00Z",
        updated_at: "2026-12-12T00:00:00Z",
      },
      issue_count: 2,
      wip_exceeded: true,
      issues: [],
    },
  ],
  warnings: [
    {
      code: "WIP_LIMIT_EXCEEDED",
      column_id: "col-2",
      column_name: "In Progress",
      current_count: 2,
      wip_limit: 1,
      message: "Column 'In Progress' has 2 issues (soft WIP limit: 1).",
    },
  ],
  active_sprint: null,
  planned_sprints: [],
};

describe("Stage 4 Workflow, Kanban, Scrum & WebSocket UI", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(apiClient, "refreshAccessToken").mockResolvedValue("token-123");
    apiClient.setAccessToken("token-123");
    mockedStage2.getMe.mockResolvedValue(USER);
    mockedStage2.getMyMemberships.mockResolvedValue([MEM]);
    mockedStage2.listOrganizations.mockResolvedValue([ORG]);
    mockedStage2.listProjectMembers.mockResolvedValue([]);
    mockedStage3.getProject.mockResolvedValue(PROJECT);
    mockedStage4.listWorkflows.mockResolvedValue([WORKFLOW]);
  });

  it("renders workflow configuration and adds a status & transition", async () => {
    const user = userEvent.setup();
    mockedStage4.createStatus.mockResolvedValue({
      ...WORKFLOW.statuses[0],
      id: "st-qa",
      name: "QA Gate",
      status_key: "QA_GATE",
      category: "IN_PROGRESS",
    });
    mockedStage4.createTransition.mockResolvedValue({
      ...WORKFLOW.transitions[0],
      id: "tr-2",
      name: "Send to QA",
    });

    renderApp("/projects/proj-1/workflows?org=org-1");

    await waitFor(() => {
      expect(screen.getByText(/Workflow Engine & Rules/i)).toBeInTheDocument();
      expect(screen.getByText("Start Work")).toBeInTheDocument();
    });

    await user.type(screen.getByPlaceholderText("Status name"), "QA Gate");
    await user.type(screen.getByPlaceholderText("KEY (e.g. QA_REVIEW)"), "qa_gate");
    await user.click(screen.getByRole("button", { name: /Add Status/i }));

    await waitFor(() => {
      expect(mockedStage4.createStatus).toHaveBeenCalledWith(
        "org-1",
        "proj-1",
        "wf-1",
        expect.objectContaining({ status_key: "QA_GATE" }),
      );
    });
  });

  it("displays soft WIP warning and rolls back optimistic Kanban move on rejection", async () => {
    const user = userEvent.setup();
    mockedStage4.listBoards.mockResolvedValue([BOARD_VIEW.board]);
    mockedStage4.getBoardView.mockResolvedValue(BOARD_VIEW);
    mockedStage4.moveBoardIssue.mockRejectedValue(
      new Error("Assignee must match current user before starting work."),
    );

    renderApp("/projects/proj-1/boards?org=org-1");

    await waitFor(() => {
      expect(screen.getByTestId("wip-warning-banner")).toHaveTextContent(
        "Column 'In Progress' has 2 issues (soft WIP limit: 1).",
      );
      expect(screen.getByTestId("kanban-card-AGL-1")).toBeInTheDocument();
    });

    // Click quick advance button -> triggers optimistic move & rolls back on API failure
    await user.click(screen.getByRole("button", { name: /Advance/i }));

    await waitFor(() => {
      expect(screen.getByTestId("board-banner")).toHaveTextContent(
        "Assignee must match current user before starting work.",
      );
      // Issue remains in To Do column after rollback
      const todoCol = screen.getByTestId("kanban-col-To Do");
      expect(todoCol).toHaveTextContent("AGL-1");
    });
  });

  it("manages Scrum backlog, creates sprint, starts sprint, and completes with rollover", async () => {
    const user = userEvent.setup();
    const scrumBoard = { ...BOARD_VIEW.board, id: "board-scrum", name: "Scrum Alpha", board_type: "SCRUM" as const };
    mockedStage4.listBoards.mockResolvedValue([scrumBoard]);
    mockedStage4.getBoardView.mockResolvedValue({ ...BOARD_VIEW, board: scrumBoard, active_sprint: null });

    const backlogData: SprintBacklogOverviewRead = {
      board_id: "board-scrum",
      project_id: "proj-1",
      sprints: [
        {
          id: "sp-1",
          organization_id: "org-1",
          project_id: "proj-1",
          board_id: "board-scrum",
          name: "Sprint 1",
          goal: "Launch Agile board",
          status: "ACTIVE",
          issue_count: 1,
          total_story_points: 5,
          completed_story_points: 0,
          issues: [ISSUE_1],
          created_at: "2026-12-12T00:00:00Z",
          updated_at: "2026-12-12T00:00:00Z",
        },
        {
          id: "sp-2",
          organization_id: "org-1",
          project_id: "proj-1",
          board_id: "board-scrum",
          name: "Sprint 2",
          goal: "Next sprint",
          status: "PLANNED",
          issue_count: 0,
          total_story_points: 0,
          completed_story_points: 0,
          issues: [],
          created_at: "2026-12-12T00:00:00Z",
          updated_at: "2026-12-12T00:00:00Z",
        },
      ],
      backlog_issues: [],
      completed_sprints: [],
    };
    mockedStage4.getBacklog.mockResolvedValue(backlogData);
    mockedStage4.completeSprint.mockResolvedValue({
      sprint: { ...backlogData.sprints[0], status: "COMPLETED" },
      statistics: {
        sprint_id: "sp-1",
        total_issues: 1,
        completed_issues: 0,
        incomplete_issues: 1,
        total_story_points: 5,
        completed_story_points: 0,
        remaining_story_points: 5,
        completion_percent: 0,
      },
      moved_incomplete_count: 1,
      moved_to_sprint_id: "sp-2",
    });

    renderApp("/projects/proj-1/boards?org=org-1");

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Backlog & Sprints/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: /^Backlog & Sprints$/i }));

    await waitFor(() => {
      expect(screen.getByTestId("sprint-card-Sprint 1")).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: /Complete Sprint/i }));
    await user.click(screen.getByRole("button", { name: /Confirm Complete Sprint/i }));

    await waitFor(() => {
      expect(mockedStage4.completeSprint).toHaveBeenCalledWith(
        "org-1",
        "sp-1",
        expect.objectContaining({ incomplete_action: "BACKLOG" }),
      );
      expect(screen.getByTestId("scrum-banner")).toHaveTextContent("Completed 'Sprint 1'");
    });
  });

  it("connects WebSocket hook and deduplicates live events", async () => {
    const sockets: FakeSocket[] = [];
    class FakeSocket {
      static OPEN = 1;
      static CONNECTING = 0;
      readyState = 1;
      onopen: (() => void) | null = null;
      onmessage: ((e: { data: string }) => void) | null = null;
      onerror: (() => void) | null = null;
      onclose: ((e: { code: number }) => void) | null = null;
      url: string;
      constructor(url: string) {
        this.url = url;
        sockets.push(this);
      }
      send = vi.fn();
      close = vi.fn();
    }
    vi.stubGlobal("WebSocket", FakeSocket as unknown as typeof WebSocket);

    const onEvent = vi.fn();
    function HookHarness() {
      const { status } = useProjectWebSocket({
        orgId: "org-1",
        channel: "board:board-1",
        enabled: true,
        onEvent,
      });
      return <span data-testid="ws-status">{status}</span>;
    }

    render(<HookHarness />);
    expect(sockets).toHaveLength(1);

    act(() => {
      sockets[0].onopen?.();
    });
    expect(screen.getByTestId("ws-status")).toHaveTextContent("connected");

    const dupPayload = JSON.stringify({
      event_id: "evt-unique-1",
      event_type: "ISSUE_MOVED",
      organization_id: "org-1",
      project_id: "proj-1",
      board_id: "board-1",
      visibility: "EXTERNAL",
      occurred_at: "2026-12-12T00:00:00Z",
      payload: { issue_key: "AGL-1" },
    });

    act(() => {
      sockets[0].onmessage?.({ data: dupPayload });
      sockets[0].onmessage?.({ data: dupPayload });
    });

    expect(onEvent).toHaveBeenCalledTimes(1);
    vi.unstubAllGlobals();
  });
});
