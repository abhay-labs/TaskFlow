import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { TaskFlowLogo } from "@/components/common/TaskFlowLogo";
import { Avatar, AvatarGroup } from "@/components/ui/avatar";
import { Dialog } from "@/components/ui/dialog";
import { EmptyState, ErrorState } from "@/components/ui/feedback";
import { Combobox } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ThemeProvider, useTheme } from "@/contexts/ThemeContext";
import { ToastProvider, useToast } from "@/contexts/ToastContext";

function ThemeHarness() {
  const { resolvedTheme, toggleTheme } = useTheme();
  const { toast } = useToast();
  return (
    <div>
      <span data-testid="resolved-theme">{resolvedTheme}</span>
      <button type="button" onClick={toggleTheme}>
        Toggle Theme
      </button>
      <button
        type="button"
        onClick={() => toast({ title: "Saved settings", variant: "success" })}
      >
        Trigger Toast
      </button>
    </div>
  );
}

describe("TaskFlow Enterprise Design System & UI Primitives", () => {
  beforeEach(() => {
    document.documentElement.classList.remove("dark");
    window.localStorage.clear();
  });

  it("renders TaskFlowLogo without legacy STAGE 1 badge", () => {
    render(<TaskFlowLogo showSubtitle />);
    expect(screen.getByText("TaskFlow")).toBeInTheDocument();
    expect(screen.getByText("Enterprise Workspace")).toBeInTheDocument();
    expect(screen.queryByText(/STAGE 1/i)).not.toBeInTheDocument();
  });

  it("switches light/dark theme on html root and persists to localStorage", () => {
    render(
      <ThemeProvider>
        <ToastProvider>
          <ThemeHarness />
        </ToastProvider>
      </ThemeProvider>,
    );

    expect(screen.getByTestId("resolved-theme")).toHaveTextContent("light");
    expect(document.documentElement.classList.contains("dark")).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Toggle Theme" }));
    expect(screen.getByTestId("resolved-theme")).toHaveTextContent("dark");
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    expect(window.localStorage.getItem("taskflow_theme")).toBe("dark");

    fireEvent.click(screen.getByRole("button", { name: "Trigger Toast" }));
    expect(screen.getByText("Saved settings")).toBeInTheDocument();
  });

  it("supports accessible Dialog, Tabs, Combobox, AvatarGroup, EmptyState and ErrorState", async () => {
    const onClose = vi.fn();
    const onTab = vi.fn();
    const onPick = vi.fn();
    const onRetry = vi.fn();

    render(
      <MemoryRouter>
        <div>
          <Dialog open onClose={onClose} title="Workspace Dialog">
            <p>Inside dialog content</p>
          </Dialog>

          <Tabs value="first" onValueChange={onTab}>
            <TabsList ariaLabel="Sample tabs">
              <TabsTrigger value="first">First Tab</TabsTrigger>
              <TabsTrigger value="second">Second Tab</TabsTrigger>
            </TabsList>
            <TabsContent value="first">Tab One Body</TabsContent>
            <TabsContent value="second">Tab Two Body</TabsContent>
          </Tabs>

          <Combobox
            options={[
              { value: "u1", label: "Alex Morgan", description: "Engineering" },
              { value: "u2", label: "Sam Patel", description: "Design" },
            ]}
            value=""
            onChange={onPick}
            ariaLabel="Pick owner"
          />

          <Avatar name="Alex Morgan" />
          <AvatarGroup names={["Alex Morgan", "Sam Patel", "Taylor Kim"]} max={2} />

          <EmptyState title="No items" description="Create your first work item." />
          <ErrorState message="Request timed out." onRetry={onRetry} />
        </div>
      </MemoryRouter>,
    );

    expect(screen.getByRole("dialog", { name: "Workspace Dialog" })).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("tab", { name: "Second Tab" }));
    expect(onTab).toHaveBeenCalledWith("second");

    fireEvent.click(screen.getByRole("button", { name: "Pick owner" }));
    fireEvent.click(screen.getByText("Sam Patel"));
    expect(onPick).toHaveBeenCalledWith("u2");

    expect(screen.getByText("+1")).toBeInTheDocument();
    expect(screen.getByText("No items")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(onRetry).toHaveBeenCalledTimes(1));
  });
});
