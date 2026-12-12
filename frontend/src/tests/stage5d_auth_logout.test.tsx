import { QueryClient, QueryClientProvider, useQueryClient } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { AuthProvider, useAuth } from "@/features/auth/AuthContext";
import * as apiClient from "@/services/api-client";
import { taskflowApi } from "@/services/taskflow-api";

vi.mock("@/services/taskflow-api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/services/taskflow-api")>();
  return {
    ...actual,
    taskflowApi: {
      ...actual.taskflowApi,
      getMe: vi.fn(),
      getMyMemberships: vi.fn(),
      listOrganizations: vi.fn(),
      logout: vi.fn(),
    },
  };
});

function LogoutHarness() {
  const { isAuthenticated, user, logout } = useAuth();
  const qc = useQueryClient();
  const cachedNotifs = qc.getQueryData(["notifications", "unread-count", "org-1"]);

  return (
    <div>
      <span data-testid="auth-state">{isAuthenticated ? user?.email : "logged-out"}</span>
      <span data-testid="cached-state">{cachedNotifs ? "present" : "cleared"}</span>
      <button type="button" onClick={() => void logout()}>
        Logout Now
      </button>
    </div>
  );
}

describe("AuthContext logout React Query cache cleanup", () => {
  it("clears user-specific React Query caches on logout", async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, "refreshAccessToken").mockResolvedValue("tok-user-a");
    vi.mocked(taskflowApi.getMe).mockResolvedValue({
      id: "user-a",
      email: "usera@acme.io",
      full_name: "User A",
      is_active: true,
      is_superadmin: false,
    });
    vi.mocked(taskflowApi.getMyMemberships).mockResolvedValue([
      {
        organization_id: "org-1",
        organization_name: "Acme",
        role: "MEMBER",
        status: "ACTIVE",
        permissions: ["org:view"],
      },
    ]);
    vi.mocked(taskflowApi.listOrganizations).mockResolvedValue([
      { id: "org-1", name: "Acme", slug: "acme", status: "ACTIVE", my_role: "MEMBER" },
    ]);
    vi.mocked(taskflowApi.logout).mockResolvedValue(undefined);

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    qc.setQueryData(["notifications", "unread-count", "org-1"], { unread_count: 7 });

    render(
      <QueryClientProvider client={qc}>
        <MemoryRouter>
          <AuthProvider>
            <LogoutHarness />
          </AuthProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByTestId("auth-state")).toHaveTextContent("usera@acme.io");
    });
    expect(screen.getByTestId("cached-state")).toHaveTextContent("present");

    await user.click(screen.getByRole("button", { name: "Logout Now" }));

    await waitFor(() => {
      expect(screen.getByTestId("auth-state")).toHaveTextContent("logged-out");
    });
    expect(screen.getByTestId("cached-state")).toHaveTextContent("cleared");
    expect(qc.getQueryData(["notifications", "unread-count", "org-1"])).toBeUndefined();
  });
});
