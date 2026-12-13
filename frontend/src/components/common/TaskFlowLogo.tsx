import { cn } from "@/components/ui/button";

export function TaskFlowLogo({
  compact = false,
  showSubtitle = false,
  className,
}: {
  compact?: boolean;
  showSubtitle?: boolean;
  className?: string;
}) {
  return (
    <div className={cn("flex items-center gap-2.5", className)}>
      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground shadow-xs">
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
      {!compact && (
        <div className="leading-none">
          <span className="text-[15px] font-semibold tracking-tight text-foreground">TaskFlow</span>
          {showSubtitle && (
            <p className="mt-0.5 text-[11px] font-medium text-muted-foreground">
              Enterprise Workspace
            </p>
          )}
        </div>
      )}
    </div>
  );
}
