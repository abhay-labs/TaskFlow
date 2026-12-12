import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { IssueAttachmentsPanel } from "@/features/issues/IssueAttachmentsPanel";
import { ApiRequestError } from "@/services/api-client";
import { stage5aApi } from "@/services/stage5a-api";
import type { AttachmentRead } from "@/types/stage5a";

vi.mock("@/services/stage5a-api", () => ({
  stage5aApi: {
    listIssueAttachments: vi.fn(),
    uploadIssueAttachment: vi.fn(),
    getPresignedDownloadUrl: vi.fn(),
    downloadAttachmentFile: vi.fn(),
    deleteAttachment: vi.fn(),
  },
}));

const mockedStage5a = vi.mocked(stage5aApi);

const SAMPLE_ATT: AttachmentRead = {
  id: "att-1",
  organization_id: "org-1",
  project_id: "proj-1",
  issue_id: "issue-1",
  uploader_id: "u-dev",
  uploader: { id: "u-dev", full_name: "Dev User", email: "dev@acme.io" },
  original_filename: "architecture.png",
  mime_type: "image/png",
  size_bytes: 2048,
  checksum_sha256: "a".repeat(64),
  status: "READY",
  can_delete: true,
  created_at: "2026-12-12T12:00:00Z",
  updated_at: "2026-12-12T12:00:00Z",
};

function renderPanel(props: { canUpload: boolean; canView: boolean; isArchived?: boolean }) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <IssueAttachmentsPanel
        orgId="org-1"
        issueId="issue-1"
        canUpload={props.canUpload}
        canView={props.canView}
        isArchived={props.isArchived ?? false}
      />
    </QueryClientProvider>,
  );
}

describe("Stage 5A IssueAttachmentsPanel", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("renders empty state, uploads a file with server confirmation, and downloads", async () => {
    mockedStage5a.listIssueAttachments
      .mockResolvedValueOnce([])
      .mockResolvedValueOnce([SAMPLE_ATT]);
    mockedStage5a.uploadIssueAttachment.mockResolvedValueOnce(SAMPLE_ATT);
    mockedStage5a.downloadAttachmentFile.mockResolvedValueOnce();

    const user = userEvent.setup();
    renderPanel({ canUpload: true, canView: true });

    expect(await screen.findByText(/No attachments uploaded yet/i)).toBeInTheDocument();

    const input = screen.getByLabelText(/Upload attachment file/i) as HTMLInputElement;
    const pngFile = new File(["fake-png-bytes"], "architecture.png", { type: "image/png" });
    fireEvent.change(input, { target: { files: [pngFile] } });

    await waitFor(() => {
      expect(mockedStage5a.uploadIssueAttachment).toHaveBeenCalledWith(
        "org-1",
        "issue-1",
        pngFile,
        expect.any(Function),
      );
    });

    expect(await screen.findByText("architecture.png")).toBeInTheDocument();
    expect(screen.getByText("2.0 KB")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Download architecture\.png/i }));
    await waitFor(() => {
      expect(mockedStage5a.downloadAttachmentFile).toHaveBeenCalledWith(
        "org-1",
        "att-1",
        "architecture.png",
      );
    });
  });

  it("displays upload validation error and allows retry without fake success row", async () => {
    mockedStage5a.listIssueAttachments.mockResolvedValue([]);
    mockedStage5a.uploadIssueAttachment
      .mockRejectedValueOnce(
        new ApiRequestError(400, "attachment_magic_bytes_rejected", "Executable PE/MZ content is not permitted"),
      )
      .mockResolvedValueOnce(SAMPLE_ATT);

    const user = userEvent.setup();
    renderPanel({ canUpload: true, canView: true });
    await screen.findByText(/No attachments uploaded yet/i);

    const input = screen.getByLabelText(/Upload attachment file/i);
    const badFile = new File(["MZ"], "evil.png", { type: "image/png" });
    fireEvent.change(input, { target: { files: [badFile] } });

    expect(
      await screen.findByText(/Executable PE\/MZ content is not permitted/i),
    ).toBeInTheDocument();
    expect(screen.queryByText("evil.png")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Retry Upload/i }));
    await waitFor(() => {
      expect(mockedStage5a.uploadIssueAttachment).toHaveBeenCalledTimes(2);
    });
  });

  it("hides Delete button when can_delete is false and hides Upload button for Viewer", async () => {
    mockedStage5a.listIssueAttachments.mockResolvedValueOnce([
      { ...SAMPLE_ATT, can_delete: false, uploader: { id: "u-dev", full_name: "Dev User", email: null } },
    ]);

    renderPanel({ canUpload: false, canView: true });

    expect(await screen.findByText("architecture.png")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Upload File/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Delete architecture\.png/i })).not.toBeInTheDocument();
  });
});
