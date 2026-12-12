import { Fragment, useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, CornerDownRight, MessageSquare } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { stage5bApi } from "@/services/stage5b-api";
import type {
  CommentMentionRead,
  CommentRead,
  MentionCandidateRead,
  PaginatedCommentsRead,
} from "@/types/stage3";

interface MentionEntry {
  user_id: string;
  full_name: string;
}

interface MentionComposerProps {
  orgId: string;
  projectId: string;
  visibility: "INTERNAL" | "EXTERNAL";
  value: string;
  onChange: (nextValue: string) => void;
  selectedMentions: MentionEntry[];
  onMentionsChange: (nextMentions: MentionEntry[]) => void;
  placeholder: string;
  rows?: number;
  required?: boolean;
  ariaLabel?: string;
}

function extractTrailingMentionQuery(text: string): string | null {
  const match = text.match(/(?:^|\s)@([^\s@]{1,40})$/);
  return match ? match[1] : null;
}

export function extractActiveMentionIds(text: string, entries: MentionEntry[]): string[] {
  const uniqueIds = new Set<string>();
  for (const entry of entries) {
    if (text.includes(`@${entry.full_name}`)) {
      uniqueIds.add(entry.user_id);
    }
  }
  return Array.from(uniqueIds);
}

function MentionComposer({
  orgId,
  projectId,
  visibility,
  value,
  onChange,
  selectedMentions,
  onMentionsChange,
  placeholder,
  rows = 3,
  required = false,
  ariaLabel,
}: MentionComposerProps) {
  const activeQuery = extractTrailingMentionQuery(value);
  const [debouncedQuery, setDebouncedQuery] = useState<string | null>(null);

  useEffect(() => {
    if (!activeQuery) {
      setDebouncedQuery(null);
      return;
    }
    const timer = setTimeout(() => setDebouncedQuery(activeQuery), 120);
    return () => clearTimeout(timer);
  }, [activeQuery]);

  const { data: candidates = [], isFetching } = useQuery({
    queryKey: ["mention-candidates", orgId, projectId, visibility, debouncedQuery],
    queryFn: () => stage5bApi.listMentionCandidates(orgId, projectId, debouncedQuery!, visibility),
    enabled: Boolean(orgId && projectId && debouncedQuery),
  });

  const selectCandidate = (cand: MentionCandidateRead) => {
    const replaced = value.replace(/@[^\s@]{1,40}$/, `@${cand.full_name} `);
    onChange(replaced);
    if (!selectedMentions.some((m) => m.user_id === cand.user_id)) {
      onMentionsChange([...selectedMentions, { user_id: cand.user_id, full_name: cand.full_name }]);
    }
  };

  return (
    <div className="relative">
      <textarea
        rows={rows}
        required={required}
        aria-label={ariaLabel}
        placeholder={placeholder}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full rounded-md border border-input bg-white px-3 py-2 text-sm"
      />
      {debouncedQuery && (isFetching || candidates.length > 0) && (
        <div
          role="listbox"
          aria-label="Mention suggestions"
          className="absolute left-0 right-0 z-20 mt-1 max-h-48 overflow-y-auto rounded-md border bg-white shadow-lg"
        >
          {isFetching && candidates.length === 0 ? (
            <div className="px-3 py-2 text-xs text-muted-foreground">Searching project members...</div>
          ) : (
            candidates.map((cand) => (
              <button
                key={cand.user_id}
                type="button"
                role="option"
                onClick={() => selectCandidate(cand)}
                className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left text-xs hover:bg-slate-100"
              >
                <span className="font-medium text-slate-900">@{cand.full_name}</span>
                <span className="truncate text-[11px] text-muted-foreground">
                  {cand.disambiguator}
                </span>
              </button>
            ))
          )}
        </div>
      )}
    </div>
  );
}

function renderHighlightedContent(content: string, mentions: CommentMentionRead[] = []) {
  if (!mentions.length) {
    return content;
  }
  const tokens = Array.from(new Set(mentions.map((m) => `@${m.full_name}`))).sort(
    (a, b) => b.length - a.length,
  );
  if (tokens.length === 0) return content;

  const escaped = tokens.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const regex = new RegExp(`(${escaped.join("|")})`, "g");
  const parts = content.split(regex);
  return parts.map((part, idx) =>
    tokens.includes(part) ? (
      <span
        key={idx}
        className="inline-block rounded bg-sky-100 px-1 py-0.5 font-medium text-sky-900"
      >
        {part}
      </span>
    ) : (
      <Fragment key={idx}>{part}</Fragment>
    ),
  );
}

interface CommentNodeProps {
  orgId: string;
  projectId: string;
  comment: CommentRead;
  currentUserId?: string;
  canComment: boolean;
  canModerateComments: boolean;
  isArchived: boolean;
  isGuest: boolean;
  onReply: (payload: {
    content: string;
    visibility: "INTERNAL" | "EXTERNAL";
    parent_comment_id: string;
    mention_user_ids?: string[];
  }) => Promise<void>;
  onEdit: (commentId: string, content: string, mentionIds?: string[]) => Promise<void>;
  onDelete: (commentId: string) => void;
  submittingReply: boolean;
  submittingEdit: boolean;
}

function CommentNode({
  orgId,
  projectId,
  comment,
  currentUserId,
  canComment,
  canModerateComments,
  isArchived,
  isGuest,
  onReply,
  onEdit,
  onDelete,
  submittingReply,
  submittingEdit,
}: CommentNodeProps) {
  const [collapsed, setCollapsed] = useState(false);
  const [replyOpen, setReplyOpen] = useState(false);
  const [replyText, setReplyText] = useState("");
  const [replyMentions, setReplyMentions] = useState<MentionEntry[]>([]);

  const [editing, setEditing] = useState(false);
  const [editText, setEditText] = useState(comment.content);
  const [editMentions, setEditMentions] = useState<MentionEntry[]>(comment.mentions ?? []);

  const depth = comment.thread_depth ?? 0;
  const replies = comment.replies ?? [];
  const isDeleted = Boolean(comment.is_deleted);
  const canModify = !isArchived && !isDeleted && (comment.author_id === currentUserId || canModerateComments);
  const canReplyToThis = canComment && !isArchived && !isDeleted && depth < 4 && !(isGuest && comment.visibility === "INTERNAL");

  return (
    <div className={depth > 0 ? "mt-2 border-l-2 border-slate-200 pl-3" : ""}>
      <div
        className={`rounded-lg border p-3 text-sm ${
          isDeleted ? "bg-slate-50/80 border-dashed" : "bg-white"
        }`}
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            {depth > 0 && <CornerDownRight className="h-3.5 w-3.5 text-slate-400" />}
            <span className={`font-semibold ${isDeleted ? "text-slate-500 italic" : "text-slate-900"}`}>
              {isDeleted ? "Deleted Comment" : comment.author.full_name}
            </span>
            <Badge variant={comment.visibility === "INTERNAL" ? "secondary" : "outline"}>
              {comment.visibility}
            </Badge>
            {depth > 0 && (
              <span className="text-[10px] text-muted-foreground">Depth {depth}</span>
            )}
            {comment.is_edited && !isDeleted && (
              <span className="text-[11px] text-muted-foreground">(edited)</span>
            )}
          </div>
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <span>{new Date(comment.created_at).toLocaleString()}</span>
            {canReplyToThis && (
              <button
                type="button"
                onClick={() => setReplyOpen((prev) => !prev)}
                className="text-sky-700 hover:underline"
              >
                Reply
              </button>
            )}
            {canModify && (
              <>
                <button
                  type="button"
                  onClick={() => {
                    setEditing(true);
                    setEditText(comment.content);
                    setEditMentions(comment.mentions ?? []);
                  }}
                  className="text-primary hover:underline"
                >
                  Edit
                </button>
                <button
                  type="button"
                  onClick={() => onDelete(comment.id)}
                  className="text-rose-600 hover:underline"
                >
                  Delete
                </button>
              </>
            )}
          </div>
        </div>

        {editing ? (
          <div className="mt-2 space-y-2">
            <MentionComposer
              orgId={orgId}
              projectId={projectId}
              visibility={comment.visibility}
              value={editText}
              onChange={setEditText}
              selectedMentions={editMentions}
              onMentionsChange={setEditMentions}
              placeholder="Edit comment (type @ to mention project members)..."
              rows={2}
              ariaLabel="Edit comment content"
            />
            <div className="flex gap-2">
              <Button
                type="button"
                size="sm"
                disabled={submittingEdit}
                onClick={async () => {
                  const mIds = extractActiveMentionIds(editText, editMentions);
                  await onEdit(
                    comment.id,
                    editText,
                    editMentions.length > 0 || (comment.mentions?.length ?? 0) > 0 ? mIds : undefined,
                  );
                  setEditing(false);
                }}
              >
                Save
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => setEditing(false)}
              >
                Cancel
              </Button>
            </div>
          </div>
        ) : isDeleted ? (
          <p className="mt-2 italic text-slate-500">[Comment deleted]</p>
        ) : (
          <p className="mt-2 whitespace-pre-wrap text-slate-700">
            {renderHighlightedContent(comment.content, comment.mentions)}
          </p>
        )}

        {replyOpen && (
          <form
            onSubmit={async (e) => {
              e.preventDefault();
              if (!replyText.trim()) return;
              const mentionIds = extractActiveMentionIds(replyText, replyMentions);
              await onReply({
                content: replyText.trim(),
                visibility: comment.visibility,
                parent_comment_id: comment.id,
                ...(mentionIds.length > 0 ? { mention_user_ids: mentionIds } : {}),
              });
              setReplyText("");
              setReplyMentions([]);
              setReplyOpen(false);
              setCollapsed(false);
            }}
            className="mt-3 space-y-2 rounded-md border bg-slate-50 p-2.5"
          >
            <div className="flex items-center justify-between text-[11px] text-muted-foreground">
              <span>Replying to {isDeleted ? "thread" : comment.author.full_name}</span>
              <Badge variant="outline">{comment.visibility} (Inherited)</Badge>
            </div>
            <MentionComposer
              orgId={orgId}
              projectId={projectId}
              visibility={comment.visibility}
              value={replyText}
              onChange={setReplyText}
              selectedMentions={replyMentions}
              onMentionsChange={setReplyMentions}
              placeholder="Write a reply... Type @ to mention a project member"
              rows={2}
              required
              ariaLabel="Reply comment content"
            />
            <div className="flex gap-2">
              <Button type="submit" size="sm" disabled={submittingReply}>
                {submittingReply ? "Posting..." : "Post Reply"}
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => setReplyOpen(false)}
              >
                Cancel
              </Button>
            </div>
          </form>
        )}

        {replies.length > 0 && (
          <div className="mt-2">
            <button
              type="button"
              onClick={() => setCollapsed((c) => !c)}
              className="inline-flex items-center gap-1 text-xs font-medium text-slate-600 hover:text-slate-900"
            >
              {collapsed ? (
                <>
                  <ChevronRight className="h-3.5 w-3.5" />
                  Show {replies.length} {replies.length === 1 ? "reply" : "replies"}
                </>
              ) : (
                <>
                  <ChevronDown className="h-3.5 w-3.5" />
                  Hide {replies.length} {replies.length === 1 ? "reply" : "replies"}
                </>
              )}
            </button>
          </div>
        )}
      </div>

      {!collapsed && replies.length > 0 && (
        <div className="space-y-2">
          {replies.map((reply) => (
            <CommentNode
              key={reply.id}
              orgId={orgId}
              projectId={projectId}
              comment={reply}
              currentUserId={currentUserId}
              canComment={canComment}
              canModerateComments={canModerateComments}
              isArchived={isArchived}
              isGuest={isGuest}
              onReply={onReply}
              onEdit={onEdit}
              onDelete={onDelete}
              submittingReply={submittingReply}
              submittingEdit={submittingEdit}
            />
          ))}
        </div>
      )}
    </div>
  );
}

interface CommentThreadSectionProps {
  orgId: string;
  projectId: string;
  commentsPage?: PaginatedCommentsRead;
  isLoadingComments?: boolean;
  currentUserId?: string;
  canComment: boolean;
  canViewInternalComments: boolean;
  canModerateComments: boolean;
  isArchived: boolean;
  isGuest: boolean;
  commentPage: number;
  onCommentPageChange: (nextPage: number) => void;
  onCreateComment: (payload: {
    content: string;
    visibility: "INTERNAL" | "EXTERNAL";
    parent_comment_id?: string;
    mention_user_ids?: string[];
  }) => Promise<unknown>;
  onUpdateComment: (payload: {
    id: string;
    content: string;
    mention_user_ids?: string[];
  }) => Promise<unknown>;
  onDeleteComment: (id: string) => void;
  isCreating: boolean;
  isUpdating: boolean;
}

export function CommentThreadSection({
  orgId,
  projectId,
  commentsPage,
  isLoadingComments = false,
  currentUserId,
  canComment,
  canViewInternalComments,
  canModerateComments,
  isArchived,
  isGuest,
  commentPage,
  onCommentPageChange,
  onCreateComment,
  onUpdateComment,
  onDeleteComment,
  isCreating,
  isUpdating,
}: CommentThreadSectionProps) {
  const [commentText, setCommentText] = useState("");
  const [commentVisibility, setCommentVisibility] = useState<"INTERNAL" | "EXTERNAL">(
    isGuest ? "EXTERNAL" : "INTERNAL",
  );
  const [selectedMentions, setSelectedMentions] = useState<MentionEntry[]>([]);

  useEffect(() => {
    setCommentVisibility(isGuest ? "EXTERNAL" : "INTERNAL");
  }, [isGuest]);

  const effectiveVis: "INTERNAL" | "EXTERNAL" = isGuest ? "EXTERNAL" : commentVisibility;

  return (
    <div className="space-y-4">
      {canComment && (
        <form
          onSubmit={async (e) => {
            e.preventDefault();
            const trimmed = commentText.trim();
            if (!trimmed) return;
            const mentionIds = extractActiveMentionIds(trimmed, selectedMentions);
            await onCreateComment({
              content: trimmed,
              visibility: effectiveVis,
              ...(mentionIds.length > 0 ? { mention_user_ids: mentionIds } : {}),
            });
            setCommentText("");
            setSelectedMentions([]);
          }}
          className="space-y-2 rounded-lg border bg-slate-50 p-3"
        >
          <MentionComposer
            orgId={orgId}
            projectId={projectId}
            visibility={effectiveVis}
            value={commentText}
            onChange={setCommentText}
            selectedMentions={selectedMentions}
            onMentionsChange={setSelectedMentions}
            placeholder={
              isGuest
                ? "Write an external comment visible to the team..."
                : "Write a comment... Type @ to mention a project member"
            }
            rows={3}
            required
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
            <Button type="submit" size="sm" disabled={isCreating}>
              {isCreating ? "Posting..." : "Post Comment"}
            </Button>
          </div>
        </form>
      )}

      {isLoadingComments ? (
        <div className="space-y-2 py-2">
          <div className="h-14 animate-pulse rounded-md bg-slate-100" />
          <div className="h-14 animate-pulse rounded-md bg-slate-100" />
        </div>
      ) : !commentsPage || commentsPage.items.length === 0 ? (
        <div className="flex flex-col items-center gap-1 py-6 text-center text-sm text-muted-foreground">
          <MessageSquare className="h-5 w-5 text-slate-400" />
          <p>No comments yet.</p>
        </div>
      ) : (
        <div className="space-y-3">
          {commentsPage.items.map((c) => (
            <CommentNode
              key={c.id}
              orgId={orgId}
              projectId={projectId}
              comment={c}
              currentUserId={currentUserId}
              canComment={canComment}
              canModerateComments={canModerateComments}
              isArchived={isArchived}
              isGuest={isGuest}
              onReply={async (payload) => {
                await onCreateComment(payload);
              }}
              onEdit={async (id, content, mentionIds) => {
                await onUpdateComment({
                  id,
                  content,
                  ...(mentionIds !== undefined ? { mention_user_ids: mentionIds } : {}),
                });
              }}
              onDelete={onDeleteComment}
              submittingReply={isCreating}
              submittingEdit={isUpdating}
            />
          ))}

          {commentsPage.total_pages > 1 && (
            <div className="flex items-center justify-between border-t pt-3 text-xs text-muted-foreground">
              <span>
                Page {commentsPage.page} of {commentsPage.total_pages} ({commentsPage.total} threads)
              </span>
              <div className="flex gap-2">
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={commentPage <= 1}
                  onClick={() => onCommentPageChange(commentPage - 1)}
                >
                  Previous
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  disabled={commentPage >= commentsPage.total_pages}
                  onClick={() => onCommentPageChange(commentPage + 1)}
                >
                  Next
                </Button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
