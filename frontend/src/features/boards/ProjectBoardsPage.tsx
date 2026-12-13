import { FormEvent, useCallback, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BarChart3, GitMerge, Kanban, Plus, Radio } from "lucide-react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { KanbanBoardView } from "@/features/boards/KanbanBoardView";
import { ScrumBacklogView } from "@/features/sprints/ScrumBacklogView";
import { useProjectWebSocket } from "@/hooks/useProjectWebSocket";
import { stage3Api } from "@/services/stage3-api";
import { stage4Api } from "@/services/stage4-api";
import type { BoardType, BoardVisibility, RealtimeEventEnvelope } from "@/types/stage4";

interface ProjectBoardsPageProps {
  initialMode?: "board" | "backlog" | "sprints";
}

export function ProjectBoardsPage({ initialMode = "board" }: ProjectBoardsPageProps) {
  const { projectId = "", boardId: routeBoardId } = useParams();
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { activeOrgId } = useAuth();
  const orgId = searchParams.get("org") || activeOrgId;
  const queryClient = useQueryClient();

  const [tab, setTab] = useState<"board" | "backlog">(
    initialMode === "backlog" ? "backlog" : "board",
  );

  useEffect(() => {
    setTab(initialMode === "backlog" ? "backlog" : "board");
  }, [initialMode]);
  const [showCreate, setShowCreate] = useState(false);
  const [newBoardName, setNewBoardName] = useState("");
  const [newBoardType, setNewBoardType] = useState<BoardType>("KANBAN");
  const [newBoardVis, setNewBoardVis] = useState<BoardVisibility>("PROJECT");
  const [newWorkflowId, setNewWorkflowId] = useState("");
  const [errMsg, setErrMsg] = useState<string | null>(null);

  const { data: project } = useQuery({
    queryKey: ["project-detail", orgId, projectId],
    queryFn: () => stage3Api.getProject(orgId!, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const { data: boards = [], isLoading: boardsLoading } = useQuery({
    queryKey: ["project-boards", orgId, projectId],
    queryFn: () => stage4Api.listBoards(orgId!, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const { data: workflows = [] } = useQuery({
    queryKey: ["project-workflows", orgId, projectId],
    queryFn: () => stage4Api.listWorkflows(orgId!, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const activeBoard =
    boards.find((b) => b.id === routeBoardId) ||
    ((initialMode === "backlog" || initialMode === "sprints")
      ? boards.find((b) => b.board_type === "SCRUM")
      : undefined) ||
    boards.find((b) => b.is_default) ||
    boards[0];

  const handleRealtimeEvent = useCallback(
    (_evt: RealtimeEventEnvelope) => {
      if (!orgId || !activeBoard) return;
      queryClient.invalidateQueries({ queryKey: ["board-view", orgId, activeBoard.id] });
      queryClient.invalidateQueries({ queryKey: ["board-backlog", orgId, activeBoard.id] });
    },
    [orgId, activeBoard, queryClient],
  );

  const { status: wsStatus } = useProjectWebSocket({
    orgId,
    channel: activeBoard ? `board:${activeBoard.id}` : null,
    enabled: Boolean(orgId && activeBoard),
    onEvent: handleRealtimeEvent,
  });

  const createBoardMutation = useMutation({
    mutationFn: () =>
      stage4Api.createBoard(orgId!, projectId, {
        name: newBoardName.trim(),
        board_type: newBoardType,
        visibility: newBoardVis,
        workflow_id: newWorkflowId || undefined,
      }),
    onSuccess: (created) => {
      setNewBoardName("");
      setShowCreate(false);
      setErrMsg(null);
      queryClient.invalidateQueries({ queryKey: ["project-boards", orgId, projectId] });
      navigate(`/projects/${projectId}/boards/${created.id}?org=${encodeURIComponent(orgId!)}`);
      if (created.board_type === "SCRUM") {
        setTab("backlog");
      }
    },
    onError: (e) => setErrMsg(e instanceof Error ? e.message : "Failed to create board."),
  });

  if (!orgId) return <p className="text-sm text-muted-foreground">Select an organization first.</p>;

  const perms = project?.my_permissions ?? [];
  const canManageBoards = perms.includes("project:manage_boards");

  const handleCreateBoard = (e: FormEvent) => {
    e.preventDefault();
    if (!newBoardName.trim()) return;
    createBoardMutation.mutate();
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight">
              <Kanban className="h-5 w-5 text-primary" />
              {activeBoard
                ? initialMode === "backlog" && activeBoard.board_type === "SCRUM"
                  ? `${activeBoard.name} — Backlog`
                  : initialMode === "sprints" && activeBoard.board_type === "SCRUM"
                    ? `${activeBoard.name} — Active Sprints`
                    : activeBoard.name
                : "Project Boards"}
            </h1>
            {activeBoard && (
              <>
                <Badge>{activeBoard.board_type}</Badge>
                <Badge variant="outline">{activeBoard.visibility}</Badge>
                <Badge
                  variant="outline"
                  className={
                    wsStatus === "connected"
                      ? "border-emerald-300 bg-emerald-50 text-emerald-700 dark:border-emerald-800/70 dark:bg-emerald-950/60 dark:text-emerald-300"
                      : "text-muted-foreground"
                  }
                >
                  <Radio className="mr-1 h-3 w-3" />
                  {wsStatus === "connected" ? "Live Sync" : wsStatus}
                </Badge>
              </>
            )}
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {boards.length > 0 && (
            <select
              aria-label="Switch board"
              className="h-9 rounded-md border border-input bg-card px-2.5 text-sm text-foreground shadow-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              value={activeBoard?.id || ""}
              onChange={(e) => {
                setTab("board");
                navigate(
                  `/projects/${projectId}/boards/${e.target.value}?org=${encodeURIComponent(orgId)}`,
                );
              }}
            >
              {boards.map((b) => (
                <option key={b.id} value={b.id}>
                  {b.name} ({b.board_type})
                </option>
              ))}
            </select>
          )}
          <Link to={`/projects/${projectId}/workflows?org=${encodeURIComponent(orgId)}`}>
            <Button size="sm" variant="outline">
              <GitMerge className="mr-1.5 h-4 w-4" />
              Workflows
            </Button>
          </Link>
          <Link
            to={`/projects/${projectId}/reports?org=${encodeURIComponent(orgId)}&tab=sprints${
              activeBoard ? `&boardId=${encodeURIComponent(activeBoard.id)}` : ""
            }`}
          >
            <Button size="sm" variant="outline">
              <BarChart3 className="mr-1.5 h-4 w-4" />
              Sprint Analytics
            </Button>
          </Link>
          {canManageBoards && (
            <Button size="sm" onClick={() => setShowCreate((v) => !v)}>
              <Plus className="mr-1 h-4 w-4" />
              New Board
            </Button>
          )}
        </div>
      </div>

      {errMsg && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/10 px-3.5 py-2.5 text-xs text-destructive">
          {errMsg}
        </div>
      )}

      {showCreate && canManageBoards && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Create Agile Board</CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleCreateBoard} className="grid gap-3 sm:grid-cols-5">
              <Input
                placeholder="Board name (e.g. Core Scrum)"
                value={newBoardName}
                onChange={(e) => setNewBoardName(e.target.value)}
                required
              />
              <select
                aria-label="Board Type"
                className="h-9 rounded-md border border-input bg-card px-2.5 text-sm text-foreground"
                value={newBoardType}
                onChange={(e) => setNewBoardType(e.target.value as BoardType)}
              >
                <option value="KANBAN">KANBAN</option>
                <option value="SCRUM">SCRUM</option>
              </select>
              <select
                aria-label="Board Visibility"
                className="h-9 rounded-md border border-input bg-card px-2.5 text-sm text-foreground"
                value={newBoardVis}
                onChange={(e) => setNewBoardVis(e.target.value as BoardVisibility)}
              >
                <option value="PROJECT">PROJECT</option>
                <option value="INTERNAL_ONLY">INTERNAL_ONLY</option>
                <option value="PRIVATE">PRIVATE</option>
              </select>
              <select
                aria-label="Workflow"
                className="h-9 rounded-md border border-input bg-card px-2.5 text-sm text-foreground"
                value={newWorkflowId}
                onChange={(e) => setNewWorkflowId(e.target.value)}
              >
                <option value="">Default Workflow</option>
                {workflows.map((wf) => (
                  <option key={wf.id} value={wf.id}>
                    {wf.name}
                  </option>
                ))}
              </select>
              <Button type="submit" disabled={createBoardMutation.isPending}>
                Create Board
              </Button>
            </form>
          </CardContent>
        </Card>
      )}

      {boardsLoading ? (
        <p className="text-sm text-muted-foreground">Loading boards...</p>
      ) : !activeBoard ? (
        <Card>
          <CardContent className="py-10 text-center text-sm text-muted-foreground">
            No accessible boards found in this project.
          </CardContent>
        </Card>
      ) : (
        <>
          {activeBoard.board_type === "SCRUM" && (
            <div className="flex gap-2 border-b border-border pb-2.5">
              <Button
                size="sm"
                variant={tab === "board" ? "default" : "outline"}
                onClick={() => setTab("board")}
              >
                Active Sprint Board
              </Button>
              <Button
                size="sm"
                variant={tab === "backlog" ? "default" : "outline"}
                onClick={() => setTab("backlog")}
              >
                Backlog & Sprints
              </Button>
            </div>
          )}

          {activeBoard.board_type === "SCRUM" && tab === "backlog" ? (
            <ScrumBacklogView
              orgId={orgId}
              projectId={projectId}
              boardId={activeBoard.id}
              permissions={perms}
              onSwitchToActiveBoard={() => setTab("board")}
            />
          ) : (
            <KanbanBoardView
              orgId={orgId}
              projectId={projectId}
              boardId={activeBoard.id}
              permissions={perms}
              onSwitchToBacklog={() => setTab("backlog")}
            />
          )}
        </>
      )}
    </div>
  );
}
