import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { CommentThreadSection } from "@/features/issues/CommentThreadSection";
import { stage5bApi } from "@/services/stage5b-api";
import type { CommentRead, PaginatedCommentsRead } from "@/types/stage3";

vi.mock("@/services/stage5b-api", () => ({
  stage5bApi: {
    listMentionCandidates: vi.fn(),
    getComment: vi.fn(),
  },
}));

const mockedStage5b = vi.mocked(stage5bApi);

const NESTED_THREAD_PAGE: PaginatedCommentsRead = {
  total: 2,
  total_comments: 3,
  page: 1,
  page_size: 25,
  total_pages: 2,
  items: [
    {
      id: "c-root-deleted",
      organization_id: "org-1",
      project_id: "proj-1",
      issue_id: "iss-1",
      author_id: "u-dev",
      author: { id: "u-dev", full_name: "Deleted User" },
      parent_comment_id: null,
      thread_depth: 0,
      content: "[Comment deleted]",
      visibility: "EXTERNAL",
      is_edited: false,
      edited_at: null,
      is_deleted: true,
      mentions: [],
      created_at: "2026-12-12T10:00:00Z",
      updated_at: "2026-12-12T10:01:00Z",
      replies: [
        {
          id: "c-child-1",
          organization_id: "org-1",
          project_id: "proj-1",
          issue_id: "iss-1",
          author_id: "u-lead",
          author: { id: "u-lead", full_name: "Priya Lead" },
          parent_comment_id: "c-root-deleted",
          thread_depth: 1,
          content: "Follow up for @Alex Rivera",
          visibility: "EXTERNAL",
          is_edited: false,
          edited_at: null,
          is_deleted: false,
          mentions: [{ user_id: "u-alex-1", full_name: "Alex Rivera" }],
          replies: [],
          created_at: "2026-12-12T10:05:00Z",
          updated_at: "2026-12-12T10:05:00Z",
        },
      ],
    },
    {
      id: "c-depth-4",
      organization_id: "org-1",
      project_id: "proj-1",
      issue_id: "iss-1",
      author_id: "u-dev",
      author: { id: "u-dev", full_name: "Dev Author" },
      parent_comment_id: "c-depth-3",
      thread_depth: 4,
      content: "Depth 4 limit leaf",
      visibility: "INTERNAL",
      is_edited: false,
      edited_at: null,
      is_deleted: false,
      mentions: [],
      replies: [],
      created_at: "2026-12-12T10:10:00Z",
      updated_at: "2026-12-12T10:10:00Z",
    },
  ],
};

describe("Stage 5B CommentThreadSection & @Mentions", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders deleted tombstone with intact reply, toggles collapse, and highlights mentions", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const onPageChange = vi.fn();
    const user = userEvent.setup();

    render(
      <QueryClientProvider client={qc}>
        <CommentThreadSection
          orgId="org-1"
          projectId="proj-1"
          commentsPage={NESTED_THREAD_PAGE}
          currentUserId="u-dev"
          canComment
          canViewInternalComments
          canModerateComments={false}
          isArchived={false}
          isGuest={false}
          commentPage={1}
          onCommentPageChange={onPageChange}
          onCreateComment={vi.fn().mockResolvedValue({})}
          onUpdateComment={vi.fn().mockResolvedValue({})}
          onDeleteComment={vi.fn()}
          isCreating={false}
          isUpdating={false}
        />
      </QueryClientProvider>,
    );

    expect(screen.getByText("[Comment deleted]")).toBeInTheDocument();
    expect(screen.getByText("Follow up for")).toBeInTheDocument();
    expect(screen.getByText("@Alex Rivera")).toBeInTheDocument();
    expect(screen.getByText("Depth 4")).toBeInTheDocument();

    // Depth 4 comment must only leave 1 Reply button (on c-child-1, not c-root-deleted or c-depth-4)
    expect(screen.getAllByRole("button", { name: "Reply" })).toHaveLength(1);

    // Collapse child reply & expand back
    await user.click(screen.getByRole("button", { name: /Hide 1 reply/i }));
    expect(screen.queryByText("@Alex Rivera")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Show 1 reply/i }));
    expect(screen.getByText("@Alex Rivera")).toBeInTheDocument();

    // Pagination triggers next page
    await user.click(screen.getByRole("button", { name: "Next" }));
    expect(onPageChange).toHaveBeenCalledWith(2);
  });

  it("autocompletes @mention candidates without guest emails and submits reply with inherited visibility", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const onCreate = vi.fn().mockResolvedValue({} as CommentRead);
    mockedStage5b.listMentionCandidates.mockResolvedValueOnce([
      {
        user_id: "u-alex-1",
        full_name: "Alex Rivera",
        project_role: "DEVELOPER",
        disambiguator: "Developer · #1a2b3c",
        email: null,
      },
    ]);
    const user = userEvent.setup();

    render(
      <QueryClientProvider client={qc}>
        <CommentThreadSection
          orgId="org-1"
          projectId="proj-1"
          commentsPage={{
            ...NESTED_THREAD_PAGE,
            items: [NESTED_THREAD_PAGE.items[0]],
            total: 1,
            total_pages: 1,
          }}
          currentUserId="u-guest"
          canComment
          canViewInternalComments={false}
          canModerateComments={false}
          isArchived={false}
          isGuest
          commentPage={1}
          onCommentPageChange={vi.fn()}
          onCreateComment={onCreate}
          onUpdateComment={vi.fn().mockResolvedValue({})}
          onDeleteComment={vi.fn()}
          isCreating={false}
          isUpdating={false}
        />
      </QueryClientProvider>,
    );

    expect(screen.getByText("EXTERNAL Only")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Reply" }));

    const replyBox = screen.getByLabelText("Reply comment content");
    await user.type(replyBox, "Checking with @Ale");

    const suggestion = await screen.findByRole("option", { name: /@Alex Rivera/i });
    expect(suggestion).toHaveTextContent("Developer · #1a2b3c");
    await user.click(suggestion);

    await user.click(screen.getByRole("button", { name: /Post Reply/i }));
    await waitFor(() => {
      expect(onCreate).toHaveBeenCalledWith({
        content: "Checking with @Alex Rivera",
        visibility: "EXTERNAL",
        parent_comment_id: "c-child-1",
        mention_user_ids: ["u-alex-1"],
      });
    });
  });
});
