import * as React from "react";
import { cn } from "@/components/ui/button";

type BadgeVariant = "default" | "secondary" | "outline" | "destructive" | "success";

const VARIANT_CLASSES: Record<BadgeVariant, string> = {
  default: "bg-primary/10 text-primary border-primary/20",
  secondary: "bg-secondary text-secondary-foreground border-transparent",
  outline: "bg-background text-foreground border-border",
  destructive: "bg-destructive/10 text-destructive border-destructive/20",
  success: "bg-emerald-50 text-emerald-700 border-emerald-200",
};

export function Badge({
  className,
  variant = "default",
  ...props
}: React.HTMLAttributes<HTMLSpanElement> & { variant?: BadgeVariant }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium",
        VARIANT_CLASSES[variant],
        className,
      )}
      {...props}
    />
  );
}
