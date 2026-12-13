import * as React from "react";
import { cn } from "@/components/ui/button";

export function Tooltip({
  content,
  children,
  side = "top",
}: {
  content: string;
  children: React.ReactNode;
  side?: "top" | "bottom" | "right";
}) {
  const posCls =
    side === "right"
      ? "left-full top-1/2 ml-2 -translate-y-1/2"
      : side === "bottom"
        ? "top-full left-1/2 mt-1.5 -translate-x-1/2"
        : "bottom-full left-1/2 mb-1.5 -translate-x-1/2";

  return (
    <span className="group/tip relative inline-flex">
      {children}
      <span
        role="tooltip"
        className={cn(
          "pointer-events-none absolute z-50 hidden whitespace-nowrap rounded-md border border-border bg-slate-900 px-2 py-1 text-[11px] font-medium text-white shadow-md group-hover/tip:block group-focus-within/tip:block dark:bg-slate-800",
          posCls,
        )}
      >
        {content}
      </span>
    </span>
  );
}
