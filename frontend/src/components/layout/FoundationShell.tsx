import { Outlet } from "react-router-dom";
import { TaskFlowLogo } from "@/components/common/TaskFlowLogo";

export function FoundationShell() {
  return (
    <div className="min-h-screen bg-background text-foreground">
      <header className="border-b bg-card">
        <div className="mx-auto flex h-14 max-w-5xl items-center justify-between px-6">
          <TaskFlowLogo />
          <span className="text-xs text-muted-foreground">
            Enterprise Architecture Foundation
          </span>
        </div>
      </header>
      <main className="mx-auto max-w-5xl p-6">
        <Outlet />
      </main>
    </div>
  );
}
