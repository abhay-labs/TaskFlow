import { apiRequest } from "@/services/api-client";
import type { CommentRead, MentionCandidateRead } from "@/types/stage3";

export const stage5bApi = {
  listMentionCandidates: (
    orgId: string,
    projectId: string,
    query: string,
    visibility: "INTERNAL" | "EXTERNAL",
    limit = 10,
  ) => {
    const sp = new URLSearchParams({
      q: query,
      visibility,
      limit: String(limit),
    });
    return apiRequest<MentionCandidateRead[]>(
      `/organizations/${orgId}/projects/${projectId}/mentions/candidates?${sp.toString()}`,
    );
  },

  getComment: (orgId: string, commentId: string) =>
    apiRequest<CommentRead>(`/organizations/${orgId}/comments/${commentId}`),
};
