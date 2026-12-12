import { FormEvent, useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Archive,
  ArrowLeft,
  Clock,
  GitBranch,
  History,
  Link2,
  MessageSquare,
  Plus,
  RotateCcw,
  Save,
  Trash2,
} from "lucide-react";
import { Link, useParams, useSearchParams } from "react-router-dom";
import { ConfirmDialog } from "@/components/common/ConfirmDialog";
import { CustomFieldInputs } from "@/components/common/CustomFieldInputs";
import { IssuePriorityBadge, IssueTypeBadge } from "@/components/common/IssueBadges";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAuth } from "@/features/auth/AuthContext";
import { IssueAttachmentsPanel } from "@/features/issues/IssueAttachmentsPanel";
import { ApiRequestError } from "@/services/api-client";
import { stage3Api } from "@/services/stage3-api";
import { stage4Api } from "@/services/stage4-api";
import { taskflowApi } from "@/services/taskflow-api";
import type { IssueLinkType, IssuePriority, IssueStatus } from "@/types/stage3";

export function IssueDetailPage() {
  const { projectId = "", issueId = "" } = useParams();
  const [searchParams] = useSearchParams();
  const { activeOrgId, user } = useAuth();
  const orgId = searchParams.get("org") || activeOrgId;
  const queryClient = useQueryClient();

  const [activityTab, setActivityTab] = useState<"comments" | "history">("comments");
  const [banner, setBanner] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [confirmArchiveOpen, setConfirmArchiveOpen] = useState(false);

  // Editable core fields
  const [summary, setSummary] = useState("");
  const [description, setDescription] = useState("");
  const [dueDate, setDueDate] = useState("");
  const [origEst, setOrigEst] = useState("");
  const [remEst, setRemEst] = useState("");
  const [cfValues, setCfValues] = useState<Record<string, unknown>>({});

  // Subtask form
  const [showAddSubtask, setShowAddSubtask] = useState(false);
  const [subtaskSummary, setSubtaskSummary] = useState("");

  // Issue Link form
  const [linkTargetId, setLinkTargetId] = useState("");
  const [linkType, setLinkType] = useState<IssueLinkType>("RELATES_TO");

  // Comment form
  const [commentText, setCommentText] = useState("");
  const [commentVisibility, setCommentVisibility] = useState<"INTERNAL" | "EXTERNAL">("EXTERNAL");
  const [editingCommentId, setEditingCommentId] = useState<string | null>(null);
  const [editingCommentText, setEditingCommentText] = useState("");

  const { data: project } = useQuery({
    queryKey: ["project-detail", orgId, projectId],
    queryFn: () => stage3Api.getProject(orgId!, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const { data: issue, isLoading, isError, error } = useQuery({
    queryKey: ["issue-detail", orgId, issueId],
    queryFn: () => stage3Api.getIssue(orgId!, issueId),
    enabled: Boolean(orgId && issueId),
  });

  const { data: availableTransitions = [] } = useQuery({
    queryKey: ["issue-transitions", orgId, issueId],
    queryFn: async () => {
      try {
        return await stage4Api.listAvailableTransitions(orgId!, issueId);
      } catch {
        return [];
      }
    },
    enabled: Boolean(orgId && issueId && issue),
  });

  useEffect(() => {
    if (issue) {
      setSummary(issue.summary);
      setDescription(issue.description || "");
      setDueDate(issue.due_date || "");
      setOrigEst(issue.original_estimate_minutes != null ? String(issue.original_estimate_minutes) : "");
      setRemEst(issue.remaining_estimate_minutes != null ? String(issue.remaining_estimate_minutes) : "");
      const map: Record<string, unknown> = {};
      for (const cf of issue.custom_fields) {
        map[cf.field_key] = cf.value;
      }
      setCfValues(map);
    }
  }, [issue]);

  const perms = new Set(project?.my_permissions ?? []);
  const isGuest = project?.my_project_role === "GUEST";
  const isArchived = Boolean(project?.is_archived || issue?.is_archived);
  const canEdit = perms.has("project:edit_issue") && !isArchived;
  const canMove = perms.has("project:move_issue") && !isArchived;
  const canAssign = perms.has("project:assign_issue") && !isArchived;
  const canArchive = perms.has("project:archive_issue") && !project?.is_archived;
  const canComment = perms.has("project:add_comment") && !isArchived;
  const canModerateComments = perms.has("project:moderate_comments") && !isArchived;
  const canViewInternalComments = perms.has("project:view_internal_comments");
  const canViewMembers = perms.has("project:view_internal_comments");
  const canUploadAttachment = perms.has("project:upload_attachment") && !isArchived;
  const canAccessAttachments = perms.has("project:access_private_attachments");

  useEffect(() => {
    setCommentVisibility(isGuest ? "EXTERNAL" : "INTERNAL");
  }, [isGuest]);

  const { data: members = [] } = useQuery({
    queryKey: ["project-members", orgId, projectId],
    queryFn: () => taskflowApi.listProjectMembers(orgId!, projectId),
    enabled: Boolean(orgId && projectId && canViewMembers),
  });

  const { data: projectIssuesPage } = useQuery({
    queryKey: ["project-issues-for-linking", orgId, projectId],
    queryFn: () => stage3Api.searchProjectIssues(orgId!, projectId, { page: 1, page_size: 50 }),
    enabled: Boolean(orgId && projectId && canEdit),
  });

  const { data: customFieldDefs = [] } = useQuery({
    queryKey: ["project-custom-fields", orgId, projectId],
    queryFn: () => stage3Api.listCustomFields(orgId!, projectId),
    enabled: Boolean(orgId && projectId),
  });

  const { data: links = [] } = useQuery({
    queryKey: ["issue-links", orgId, issueId],
    queryFn: () => stage3Api.listLinks(orgId!, issueId),
    enabled: Boolean(orgId && issueId && issue),
  });

  const { data: commentsPage } = useQuery({
    queryKey: ["issue-comments", orgId, issueId],
    queryFn: () => stage3Api.listComments(orgId!, issueId),
    enabled: Boolean(orgId && issueId && issue),
  });

  const { data: historyPage } = useQuery({
    queryKey: ["issue-history", orgId, issueId],
    queryFn: () => stage3Api.listHistory(orgId!, issueId),
    enabled: Boolean(orgId && issueId && issue),
  });

  const refreshIssueAll = () => {
    queryClient.invalidateQueries({ queryKey: ["issue-detail", orgId, issueId] });
    queryClient.invalidateQueries({ queryKey: ["issue-transitions", orgId, issueId] });
    queryClient.invalidateQueries({ queryKey: ["issue-history", orgId, issueId] });
    queryClient.invalidateQueries({ queryKey: ["issue-links", orgId, issueId] });
    queryClient.invalidateQueries({ queryKey: ["project-issues", orgId, projectId] });
  };

  const notifyOk = (text: string) => setBanner({ kind: "ok", text });
  const notifyErr = (err: unknown) =>
    setBanner({
      kind: "err",
      text: err instanceof ApiRequestError ? err.message : "Operation failed.",
    });

  const updateIssueMut = useMutation({
    mutationFn: (payload: Record<string, unknown>) => stage3Api.updateIssue(orgId!, issueId, payload),
    onSuccess: () => {
      notifyOk("Issue updated.");
      refreshIssueAll();
    },
    onError: notifyErr,
  });

  const statusMut = useMutation({
    mutationFn: (nextStatus: IssueStatus) => stage3Api.updateIssueStatus(orgId!, issueId, nextStatus),
    onSuccess: () => {
      notifyOk("Status updated.");
      refreshIssueAll();
    },
    onError: notifyErr,
  });

  const assignMut = useMutation({
    mutationFn: (assigneeId: string | null) => stage3Api.updateIssueAssignee(orgId!, issueId, assigneeId),
    onSuccess: () => {
      notifyOk("Assignee updated.");
      refreshIssueAll();
    },
    onError: notifyErr,
  });

  const saveCustomFieldsMut = useMutation({
    mutationFn: () => stage3Api.putIssueCustomFields(orgId!, issueId, cfValues),
    onSuccess: () => {
      notifyOk("Custom fields saved.");
      refreshIssueAll();
    },
    onError: notifyErr,
  });

  const archiveMut = useMutation({
    mutationFn: () =>
      issue?.is_archived ? stage3Api.restoreIssue(orgId!, issueId) : stage3Api.archiveIssue(orgId!, issueId),
    onSuccess: (res) => {
      setConfirmArchiveOpen(false);
      notifyOk(res.is_archived ? "Issue archived." : "Issue restored.");
      refreshIssueAll();
    },
    onError: (err) => {
      setConfirmArchiveOpen(false);
      notifyErr(err);
    },
  });

  const createSubtaskMut = useMutation({
    mutationFn: () =>
      stage3Api.createIssue(orgId!, projectId, {
        summary: subtaskSummary.trim(),
        issue_type: "SUBTASK",
        priority: "MEDIUM",
        parent_id: issueId,
      }),
    onSuccess: () => {
      setSubtaskSummary("");
      setShowAddSubtask(false);
      notifyOk("Subtask added.");
      refreshIssueAll();
    },
    onError: notifyErr,
  });

  const addLinkMut = useMutation({
    mutationFn: () => stage3Api.addLink(orgId!, issueId, { target_issue_id: linkTargetId, link_type: linkType }),
    onSuccess: () => {
      setLinkTargetId("");
      notifyOk("Issue link added.");
      refreshIssueAll();
    },
    onError: notifyErr,
  });

  const removeLinkMut = useMutation({
    mutationFn: (linkId: string) => stage3Api.removeLink(orgId!, issueId, linkId),
    onSuccess: () => {
      notifyOk("Link removed.");
      refreshIssueAll();
    },
    onError: notifyErr,
  });

  const addCommentMut = useMutation({
    mutationFn: () =>
      stage3Api.createComment(orgId!, issueId, {
        content: commentText.trim(),
        visibility: isGuest ? "EXTERNAL" : commentVisibility,
      }),
    onSuccess: () => {
      setCommentText("");
      notifyOk("Comment posted.");
      queryClient.invalidateQueries({ queryKey: ["issue-comments", orgId, issueId] });
      queryClient.invalidateQueries({ queryKey: ["issue-history", orgId, issueId] });
    },
    onError: notifyErr,
  });

  const editCommentMut = useMutation({
    mutationFn: ({ id, content }: { id: string; content: string }) =>
      stage3Api.updateComment(orgId!, id, { content }),
    onSuccess: () => {
      setEditingCommentId(null);
      setEditingCommentText("");
      notifyOk("Comment updated.");
      queryClient.invalidateQueries({ queryKey: ["issue-comments", orgId, issueId] });
      queryClient.invalidateQueries({ queryKey: ["issue-history", orgId, issueId] });
    },
    onError: notifyErr,
  });

  const deleteCommentMut = useMutation({
    mutationFn: (id: string) => stage3Api.deleteComment(orgId!, id),
    onSuccess: () => {
      notifyOk("Comment removed.");
      queryClient.invalidateQueries({ queryKey: ["issue-comments", orgId, issueId] });
      queryClient.invalidateQueries({ queryKey: ["issue-history", orgId, issueId] });
    },
    onError: notifyErr,
  });

  if (!orgId) return <p className="text-sm text-muted-foreground">Select an organization first.</p>;
  if (isLoading) return <p className="text-sm text-muted-foreground">Loading issue details...</p>;
  if (isError || !issue) {
    return (
      <Card>
        <CardContent className="py-8 text-sm text-rose-700">
          {error instanceof Error ? error.message : "Issue not found."}
        </CardContent>
      </Card>
    );
  }

  const canCreateSubtask =
    perms.has("project:create_issue") &&
    !isArchived &&
    ["STORY", "TASK", "BUG"].includes(issue.issue_type);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <Link
            to={`/projects/${projectId}/issues?org=${encodeURIComponent(orgId)}`}
            className="inline-flex items-center gap-1 text-xs font-medium text-primary hover:underline"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Back to {issue.project_key} Issues
          </Link>
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-mono text-sm font-bold text-primary">{issue.issue_key}</span>
            <IssueTypeBadge type={issue.issue_type} />
            <IssuePriorityBadge priority={issue.priority} />
            {issue.is_archived && <Badge variant="destructive">ARCHIVED</Badge>}
            {issue.parent && (
              <Link
                to={`/projects/${projectId}/issues/${issue.parent.id}?org=${encodeURIComponent(orgId)}`}
                className="text-xs text-muted-foreground hover:underline"
              >
                Parent: <span className="font-mono font-medium">{issue.parent.issue_key}</span>
              </Link>
            )}
          </div>
        </div>

        {canArchive && (
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => setConfirmArchiveOpen(true)}
            className={issue.is_archived ? "border-emerald-300 text-emerald-700" : "border-rose-300 text-rose-700"}
          >
            {issue.is_archived ? <RotateCcw className="h-4 w-4" /> : <Archive className="h-4 w-4" />}
            {issue.is_archived ? "Restore Issue" : "Archive Issue"}
          </Button>
        )}
      </div>

      {banner && (
        <div
          className={`rounded-md border px-3 py-2 text-sm ${
            banner.kind === "ok"
              ? "border-emerald-200 bg-emerald-50 text-emerald-800"
              : "border-rose-200 bg-rose-50 text-rose-700"
          }`}
        >
          {banner.text}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        {/* Main Column */}
        <div className="space-y-6 lg:col-span-2">
          <Card>
            <CardContent className="pt-5">
              <form
                onSubmit={(e: FormEvent) => {
                  e.preventDefault();
                  updateIssueMut.mutate({
                    summary: summary.trim(),
                    description: description.trim() || null,
                    due_date: dueDate || null,
                    original_estimate_minutes: origEst !== "" ? Number(origEst) : null,
                    remaining_estimate_minutes: remEst !== "" ? Number(remEst) : null,
                  });
                }}
                className="space-y-4"
              >
                <div>
                  <label className="mb-1 block text-xs font-medium text-muted-foreground">Summary</label>
                  <Input
                    required
                    disabled={!canEdit}
                    value={summary}
                    onChange={(e) => setSummary(e.target.value)}
                    className="text-base font-semibold"
                  />
                </div>
                <div>
                  <label className="mb-1 block text-xs font-medium text-muted-foreground">
                    Description
                  </label>
                  <textarea
                    rows={4}
                    disabled={!canEdit}
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    placeholder="No description provided."
                    className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
                  />
                </div>
                {canEdit && (
                  <Button type="submit" size="sm" disabled={updateIssueMut.isPending}>
                    <Save className="h-3.5 w-3.5" />
                    {updateIssueMut.isPending ? "Saving..." : "Save Summary & Details"}
                  </Button>
                )}
              </form>
            </CardContent>
          </Card>

          {/* Child Issues / Subtasks */}
          <Card>
            <CardHeader className="flex flex-row items-center justify-between py-3">
              <CardTitle className="flex items-center gap-2 text-sm font-semibold">
                <GitBranch className="h-4 w-4 text-primary" />
                Child Issues / Subtasks ({issue.children.length})
              </CardTitle>
              {canCreateSubtask && (
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => setShowAddSubtask((v) => !v)}
                >
                  <Plus className="h-3.5 w-3.5" />
                  Add Subtask
                </Button>
              )}
            </CardHeader>
            <CardContent className="space-y-2 text-sm">
              {showAddSubtask && canCreateSubtask && (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (subtaskSummary.trim().length >= 2) createSubtaskMut.mutate();
                  }}
                  className="flex gap-2 pb-2"
                >
                  <Input
                    required
                    placeholder="Subtask summary..."
                    value={subtaskSummary}
                    onChange={(e) => setSubtaskSummary(e.target.value)}
                  />
                  <Button type="submit" size="sm" disabled={createSubtaskMut.isPending}>
                    Create
                  </Button>
                </form>
              )}
              {issue.children.length === 0 ? (
                <p className="text-xs text-muted-foreground">No child issues attached.</p>
              ) : (
                <div className="divide-y rounded border">
                  {issue.children.map((ch) => (
                    <Link
                      key={ch.id}
                      to={`/projects/${projectId}/issues/${ch.id}?org=${encodeURIComponent(orgId)}`}
                      className="flex items-center justify-between px-3 py-2 text-xs hover:bg-slate-50"
                    >
                      <span className="truncate font-medium">
                        <span className="mr-2 font-mono text-primary">{ch.issue_key}</span>
                        {ch.summary}
                      </span>
                      <Badge variant="outline">{ch.status}</Badge>
                    </Link>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          {/* Linked Issues */}
          <Card>
            <CardHeader className="py-3">
              <CardTitle className="flex items-center gap-2 text-sm font-semibold">
                <Link2 className="h-4 w-4 text-primary" />
                Linked Issues ({links.length})
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-sm">
              {canEdit && (
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (linkTargetId) addLinkMut.mutate();
                  }}
                  className="flex flex-wrap gap-2"
                >
                  <select
                    aria-label="Relationship type"
                    value={linkType}
                    onChange={(e) => setLinkType(e.target.value as IssueLinkType)}
                    className="h-9 rounded-md border border-input bg-background px-2 text-xs"
                  >
                    <option value="RELATES_TO">RELATES_TO</option>
                    <option value="BLOCKS">BLOCKS</option>
                    <option value="IS_BLOCKED_BY">IS_BLOCKED_BY</option>
                    <option value="DUPLICATES">DUPLICATES</option>
                    <option value="IS_DUPLICATED_BY">IS_DUPLICATED_BY</option>
                  </select>
                  <select
                    aria-label="Target issue"
                    value={linkTargetId}
                    onChange={(e) => setLinkTargetId(e.target.value)}
                    className="h-9 min-w-[200px] flex-1 rounded-md border border-input bg-background px-2 text-xs"
                  >
                    <option value="">Select target issue...</option>
                    {(projectIssuesPage?.items ?? [])
                      .filter((cand) => cand.id !== issue.id)
                      .map((cand) => (
                        <option key={cand.id} value={cand.id}>
                          {cand.issue_key} — {cand.summary}
                        </option>
                      ))}
                  </select>
                  <Button type="submit" size="sm" disabled={addLinkMut.isPending}>
                    Link
                  </Button>
                </form>
              )}
              {links.length === 0 ? (
                <p className="text-xs text-muted-foreground">No issue links yet.</p>
              ) : (
                <div className="divide-y rounded border">
                  {links.map((lk) => (
                    <div
                      key={lk.id}
                      className="flex items-center justify-between gap-2 px-3 py-2 text-xs"
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        <Badge variant="outline">{lk.link_type}</Badge>
                        <Link
                          to={`/projects/${projectId}/issues/${lk.related_issue.id}?org=${encodeURIComponent(orgId)}`}
                          className="truncate font-medium hover:underline"
                        >
                          <span className="mr-1.5 font-mono text-primary">
                            {lk.related_issue.issue_key}
                          </span>
                          {lk.related_issue.summary}
                        </Link>
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        <Badge variant="secondary">{lk.related_issue.status}</Badge>
                        {canEdit && (
                          <button
                            type="button"
                            aria-label="Remove link"
                            onClick={() => removeLinkMut.mutate(lk.id)}
                            className="text-slate-400 hover:text-rose-600"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        )}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </CardContent>
          </Card>

          {/* Private MinIO Attachments */}
          {orgId && (
            <IssueAttachmentsPanel
              orgId={orgId}
              issueId={issueId}
              canUpload={canUploadAttachment}
              canView={canAccessAttachments}
              isArchived={isArchived}
              onChanged={refreshIssueAll}
            />
          )}

          {/* Comments & Append-Only Activity Timeline */}
          <Card>
            <CardHeader className="flex flex-row items-center gap-2 border-b py-3">
              <Button
                type="button"
                size="sm"
                variant={activityTab === "comments" ? "default" : "outline"}
                onClick={() => setActivityTab("comments")}
              >
                <MessageSquare className="h-3.5 w-3.5" />
                Comments ({commentsPage?.total ?? 0})
              </Button>
              <Button
                type="button"
                size="sm"
                variant={activityTab === "history" ? "default" : "outline"}
                onClick={() => setActivityTab("history")}
              >
                <History className="h-3.5 w-3.5" />
                Activity History ({historyPage?.total ?? 0})
              </Button>
            </CardHeader>
            <CardContent className="pt-4">
              {activityTab === "comments" ? (
                <div className="space-y-4">
                  {canComment && (
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        if (commentText.trim()) addCommentMut.mutate();
                      }}
                      className="space-y-2 rounded-lg border bg-slate-50 p-3"
                    >
                      <textarea
                        rows={3}
                        required
                        placeholder={
                          isGuest
                            ? "Write an external comment visible to the team..."
                            : "Write a comment..."
                        }
                        value={commentText}
                        onChange={(e) => setCommentText(e.target.value)}
                        className="w-full rounded-md border border-input bg-white px-3 py-2 text-sm"
                      />
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2 text-xs">
                          <span>Visibility:</span>
                          {canViewInternalComments ? (
                            <select
                              aria-label="Comment visibility"
                              value={commentVisibility}
                              onChange={(e) =>
                                setCommentVisibility(e.target.value as "INTERNAL" | "EXTERNAL")
                              }
                              className="h-8 rounded border border-input bg-white px-2 text-xs"
                            >
                              <option value="INTERNAL">INTERNAL (Team Only)</option>
                              <option value="EXTERNAL">EXTERNAL (Visible to Guests)</option>
                            </select>
                          ) : (
                            <Badge variant="outline">EXTERNAL Only</Badge>
                          )}
                        </div>
                        <Button type="submit" size="sm" disabled={addCommentMut.isPending}>
                          {addCommentMut.isPending ? "Posting..." : "Post Comment"}
                        </Button>
                      </div>
                    </form>
                  )}

                  {!commentsPage || commentsPage.items.length === 0 ? (
                    <p className="text-center text-sm text-muted-foreground py-4">No comments yet.</p>
                  ) : (
                    <div className="space-y-3">
                      {commentsPage.items.map((c) => {
                        const canModify =
                          !isArchived && (c.author_id === user?.id || canModerateComments);
                        return (
                          <div key={c.id} className="rounded-lg border p-3 text-sm">
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <div className="flex items-center gap-2">
                                <span className="font-semibold text-slate-900">
                                  {c.author.full_name}
                                </span>
                                <Badge variant={c.visibility === "INTERNAL" ? "secondary" : "outline"}>
                                  {c.visibility}
                                </Badge>
                                {c.is_edited && (
                                  <span className="text-[11px] text-muted-foreground">(edited)</span>
                                )}
                              </div>
                              <div className="flex items-center gap-2 text-xs text-muted-foreground">
                                <span>{new Date(c.created_at).toLocaleString()}</span>
                                {canModify && (
                                  <>
                                    <button
                                      type="button"
                                      onClick={() => {
                                        setEditingCommentId(c.id);
                                        setEditingCommentText(c.content);
                                      }}
                                      className="text-primary hover:underline"
                                    >
                                      Edit
                                    </button>
                                    <button
                                      type="button"
                                      onClick={() => deleteCommentMut.mutate(c.id)}
                                      className="text-rose-600 hover:underline"
                                    >
                                      Delete
                                    </button>
                                  </>
                                )}
                              </div>
                            </div>
                            {editingCommentId === c.id ? (
                              <div className="mt-2 space-y-2">
                                <textarea
                                  rows={2}
                                  value={editingCommentText}
                                  onChange={(e) => setEditingCommentText(e.target.value)}
                                  className="w-full rounded border px-2 py-1 text-sm"
                                />
                                <div className="flex gap-2">
                                  <Button
                                    type="button"
                                    size="sm"
                                    onClick={() =>
                                      editCommentMut.mutate({ id: c.id, content: editingCommentText })
                                    }
                                  >
                                    Save
                                  </Button>
                                  <Button
                                    type="button"
                                    size="sm"
                                    variant="outline"
                                    onClick={() => setEditingCommentId(null)}
                                  >
                                    Cancel
                                  </Button>
                                </div>
                              </div>
                            ) : (
                              <p className="mt-2 whitespace-pre-wrap text-slate-700">{c.content}</p>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  )}
                </div>
              ) : (
                <div className="space-y-2">
                  {!historyPage || historyPage.items.length === 0 ? (
                    <p className="text-center text-sm text-muted-foreground py-4">
                      No activity history recorded yet.
                    </p>
                  ) : (
                    historyPage.items.map((h) => (
                      <div key={h.id} className="flex items-start justify-between gap-3 border-b pb-2 text-xs">
                        <div>
                          <span className="font-semibold text-slate-900">{h.actor_name}</span>{" "}
                          <Badge variant="outline" className="mx-1 text-[10px]">
                            {h.event_type}
                          </Badge>
                          {h.field_name && (
                            <span className="text-slate-600">
                              {h.field_name}
                              {h.old_value ? `: "${h.old_value}" → ` : ": "}
                              {h.new_value ? `"${h.new_value}"` : ""}
                            </span>
                          )}
                        </div>
                        <span className="shrink-0 text-muted-foreground">
                          {new Date(h.created_at).toLocaleString()}
                        </span>
                      </div>
                    ))
                  )}
                </div>
              )}
            </CardContent>
          </Card>
        </div>

        {/* Right Metadata Sidebar */}
        <div className="space-y-4">
          <Card>
            <CardHeader className="py-3">
              <CardTitle className="text-sm font-semibold">Metadata & Fields</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-xs">
              <div>
                <label className="mb-1 block font-medium text-slate-700">Status</label>
                <select
                  aria-label="Issue Status"
                  disabled={!canMove}
                  value={issue.status}
                  onChange={(e) => statusMut.mutate(e.target.value as IssueStatus)}
                  className="h-9 w-full rounded-md border border-input bg-background px-2.5 text-sm"
                >
                  {availableTransitions.length > 0 ? (
                    <>
                      <option value={issue.status}>{issue.status} (Current)</option>
                      {availableTransitions.map((t) => (
                        <option
                          key={t.transition_id}
                          value={t.to_status.status_key}
                          disabled={!t.allowed}
                        >
                          {t.name} → {t.to_status.status_key}
                          {!t.allowed && t.reason ? ` (${t.reason})` : ""}
                        </option>
                      ))}
                    </>
                  ) : (
                    <>
                      <option value="OPEN">OPEN</option>
                      <option value="IN_PROGRESS">IN_PROGRESS</option>
                      <option value="RESOLVED">RESOLVED</option>
                      <option value="CLOSED">CLOSED</option>
                    </>
                  )}
                </select>
              </div>

              <div>
                <label className="mb-1 block font-medium text-slate-700">Priority</label>
                <select
                  aria-label="Issue Priority"
                  disabled={!canEdit}
                  value={issue.priority}
                  onChange={(e) =>
                    updateIssueMut.mutate({ priority: e.target.value as IssuePriority })
                  }
                  className="h-9 w-full rounded-md border border-input bg-background px-2.5 text-sm"
                >
                  <option value="HIGHEST">HIGHEST</option>
                  <option value="HIGH">HIGH</option>
                  <option value="MEDIUM">MEDIUM</option>
                  <option value="LOW">LOW</option>
                  <option value="LOWEST">LOWEST</option>
                </select>
              </div>

              <div>
                <label className="mb-1 block font-medium text-slate-700">Assignee</label>
                {canAssign ? (
                  <select
                    aria-label="Issue Assignee"
                    value={issue.assignee_id || ""}
                    onChange={(e) => assignMut.mutate(e.target.value || null)}
                    className="h-9 w-full rounded-md border border-input bg-background px-2.5 text-sm"
                  >
                    <option value="">Unassigned</option>
                    {members.map((m) => (
                      <option key={m.user_id} value={m.user_id}>
                        {m.full_name} ({m.role})
                      </option>
                    ))}
                  </select>
                ) : (
                  <p className="rounded border px-2.5 py-2 text-sm">
                    {issue.assignee?.full_name || "Unassigned"}
                  </p>
                )}
              </div>

              <div>
                <p className="mb-1 font-medium text-slate-700">Reporter</p>
                <p className="rounded border bg-slate-50 px-2.5 py-1.5 text-sm">
                  {issue.reporter?.full_name || "Unknown"}
                </p>
              </div>

              <div>
                <label className="mb-1 block font-medium text-slate-700">Due Date</label>
                <Input
                  type="date"
                  disabled={!canEdit}
                  value={dueDate}
                  onChange={(e) => setDueDate(e.target.value)}
                />
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="mb-1 flex items-center gap-1 font-medium text-slate-700">
                    <Clock className="h-3 w-3" />
                    Orig Est (m)
                  </label>
                  <Input
                    type="number"
                    min={0}
                    disabled={!canEdit}
                    value={origEst}
                    onChange={(e) => setOrigEst(e.target.value)}
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-700">Rem Est (m)</label>
                  <Input
                    type="number"
                    min={0}
                    disabled={!canEdit}
                    value={remEst}
                    onChange={(e) => setRemEst(e.target.value)}
                  />
                </div>
              </div>

              {issue.labels.length > 0 && (
                <div>
                  <p className="mb-1 font-medium text-slate-700">Labels</p>
                  <div className="flex flex-wrap gap-1">
                    {issue.labels.map((l) => (
                      <Badge key={l.id} variant="outline">
                        {l.name}
                      </Badge>
                    ))}
                  </div>
                </div>
              )}

              {issue.components.length > 0 && (
                <div>
                  <p className="mb-1 font-medium text-slate-700">Components</p>
                  <div className="flex flex-wrap gap-1">
                    {issue.components.map((c) => (
                      <Badge key={c.id} variant="secondary">
                        {c.name}
                      </Badge>
                    ))}
                  </div>
                </div>
              )}
            </CardContent>
          </Card>

          {customFieldDefs.length > 0 && (
            <Card>
              <CardHeader className="py-3">
                <CardTitle className="text-sm font-semibold">Custom Fields</CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                <CustomFieldInputs
                  definitions={customFieldDefs}
                  values={cfValues}
                  disabled={!canEdit}
                  onChange={(k, v) => setCfValues((prev) => ({ ...prev, [k]: v }))}
                />
                {canEdit && (
                  <Button
                    type="button"
                    size="sm"
                    variant="outline"
                    disabled={saveCustomFieldsMut.isPending}
                    onClick={() => saveCustomFieldsMut.mutate()}
                  >
                    {saveCustomFieldsMut.isPending ? "Saving..." : "Save Custom Fields"}
                  </Button>
                )}
              </CardContent>
            </Card>
          )}
        </div>
      </div>

      <ConfirmDialog
        open={confirmArchiveOpen}
        title={issue.is_archived ? "Restore Issue?" : "Archive Issue?"}
        description={
          issue.is_archived
            ? `Restoring ${issue.issue_key} makes it active in project searches again.`
            : `Archiving ${issue.issue_key} hides it from default active lists and locks edits.`
        }
        confirmLabel={issue.is_archived ? "Restore" : "Archive"}
        destructive={!issue.is_archived}
        loading={archiveMut.isPending}
        onConfirm={() => archiveMut.mutate()}
        onCancel={() => setConfirmArchiveOpen(false)}
      />
    </div>
  );
}
