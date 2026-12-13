import React from "react";
import { CheckCircle2, Lock, Moon, ShieldCheck, Sun, Workflow } from "lucide-react";
import { Link } from "react-router-dom";
import { TaskFlowLogo } from "@/components/common/TaskFlowLogo";
import { IconButton } from "@/components/ui/icon-button";
import { useTheme } from "@/contexts/ThemeContext";

interface AuthShellProps {
  title: string;
  subtitle: string;
  badge?: React.ReactNode;
  footer?: React.ReactNode;
  children: React.ReactNode;
}

export function AuthShell({ title, subtitle, badge, footer, children }: AuthShellProps) {
  const { resolvedTheme, toggleTheme } = useTheme();

  return (
    <div className="flex min-h-screen bg-background text-foreground">
      {/* Left Enterprise Panel (Desktop) */}
      <div className="relative hidden w-[44%] flex-col justify-between overflow-hidden bg-navy p-10 text-white lg:flex">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 opacity-15"
          style={{
            backgroundImage:
              "radial-gradient(circle at 20% 20%, rgba(99,102,241,0.7), transparent 45%), radial-gradient(circle at 80% 80%, rgba(56,189,248,0.4), transparent 45%)",
          }}
        />
        <div className="relative flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-500 text-white shadow-sm">
              <svg
                viewBox="0 0 24 24"
                className="h-4 w-4"
                fill="none"
                stroke="currentColor"
                strokeWidth="2.2"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
              >
                <rect x="3" y="4" width="7" height="7" rx="1.5" />
                <rect x="14" y="4" width="7" height="11" rx="1.5" />
                <path d="M6.5 11v5.5A1.5 1.5 0 0 0 8 18h6" />
              </svg>
            </div>
            <span className="text-base font-semibold tracking-tight">TaskFlow</span>
          </div>
          <Link
            to="/foundation"
            className="text-xs font-medium text-slate-300 hover:text-white transition-colors"
          >
            System Health
          </Link>
        </div>

        <div className="relative space-y-6 max-w-md">
          <div className="space-y-2.5">
            <p className="inline-flex items-center gap-1.5 rounded-full border border-white/15 bg-white/10 px-2.5 py-1 text-[11px] font-medium text-indigo-200">
              <ShieldCheck className="h-3.5 w-3.5" />
              Multi-Tenant Workspace Architecture
            </p>
            <h2 className="text-2xl font-semibold tracking-tight leading-snug">
              Structured engineering execution with row-level tenant isolation.
            </h2>
            <p className="text-sm text-slate-300 leading-relaxed">
              Plan sprints, enforce custom issue workflows, automate rules safely, and collaborate with internal teams and external guests.
            </p>
          </div>

          <ul className="space-y-3 text-xs text-slate-200">
            <li className="flex items-center gap-2.5">
              <Workflow className="h-4 w-4 shrink-0 text-indigo-300" />
              <span>Configurable Kanban & Scrum boards with live updates</span>
            </li>
            <li className="flex items-center gap-2.5">
              <Lock className="h-4 w-4 shrink-0 text-indigo-300" />
              <span>PostgreSQL RLS boundaries, RBAC & scoped external guest portals</span>
            </li>
            <li className="flex items-center gap-2.5">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-indigo-300" />
              <span>Sprint velocity, burndown insights, and event-driven automation</span>
            </li>
          </ul>
        </div>

        <p className="relative text-xs text-slate-400">
          TaskFlow Enterprise · Security-first work management
        </p>
      </div>

      {/* Right Form Area */}
      <div className="flex flex-1 flex-col justify-between px-4 py-6 sm:px-8">
        <div className="flex items-center justify-between">
          <div className="lg:hidden">
            <TaskFlowLogo />
          </div>
          <div className="ml-auto flex items-center gap-2">
            <IconButton
              label={resolvedTheme === "dark" ? "Switch to light mode" : "Switch to dark mode"}
              onClick={toggleTheme}
              variant="outline"
            >
              {resolvedTheme === "dark" ? (
                <Sun className="h-4 w-4" />
              ) : (
                <Moon className="h-4 w-4" />
              )}
            </IconButton>
          </div>
        </div>

        <main className="mx-auto my-8 w-full max-w-md rounded-2xl border border-border bg-card p-6 shadow-card sm:p-8">
          <div className="space-y-2 pb-5">
            <div className="flex items-center justify-between gap-2">
              <div className="hidden lg:block">
                <TaskFlowLogo />
              </div>
              {badge}
            </div>
            <h1 className="pt-2 text-xl font-semibold tracking-tight text-foreground">{title}</h1>
            <p className="text-sm text-muted-foreground">{subtitle}</p>
          </div>

          {children}

          {footer && (
            <div className="mt-6 border-t border-border pt-4 text-center text-sm text-muted-foreground">
              {footer}
            </div>
          )}
        </main>

        <div className="text-center text-xs text-muted-foreground">
          <Link to="/foundation" className="hover:text-foreground hover:underline">
            Connectivity & Diagnostics
          </Link>
        </div>
      </div>
    </div>
  );
}
