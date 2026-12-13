import { Moon, Sun } from "lucide-react";
import { Link, Outlet } from "react-router-dom";
import { TaskFlowLogo } from "@/components/common/TaskFlowLogo";
import { IconButton } from "@/components/ui/icon-button";
import { useTheme } from "@/contexts/ThemeContext";

export function FoundationShell() {
  const { resolvedTheme, toggleTheme } = useTheme();

  return (
    <div className="min-h-screen bg-background text-foreground">
      <header className="border-b border-border bg-card">
        <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4 sm:px-6">
          <div className="flex items-center gap-4">
            <Link to="/login" className="focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring rounded-md">
              <TaskFlowLogo />
            </Link>
            <span className="hidden text-xs text-muted-foreground sm:inline">
              System Diagnostics & Platform Health
            </span>
          </div>
          <div className="flex items-center gap-2">
            <IconButton
              label={resolvedTheme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
              onClick={toggleTheme}
            >
              {resolvedTheme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </IconButton>
            <Link
              to="/login"
              className="rounded-md border border-border bg-card px-3 py-1.5 text-xs font-medium text-foreground hover:bg-muted transition-colors"
            >
              Sign in
            </Link>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-6xl p-4 sm:p-6">
        <Outlet />
      </main>
    </div>
  );
}
