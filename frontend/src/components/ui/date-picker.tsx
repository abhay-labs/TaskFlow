import * as React from "react";
import { Calendar } from "lucide-react";
import { cn } from "@/components/ui/button";

export const DatePicker = React.forwardRef<
  HTMLInputElement,
  React.InputHTMLAttributes<HTMLInputElement>
>(({ className, ...props }, ref) => (
  <div className="relative flex items-center">
    <Calendar className="pointer-events-none absolute left-2.5 h-3.5 w-3.5 text-muted-foreground" />
    <input
      ref={ref}
      type="date"
      className={cn(
        "h-9 w-full rounded-md border border-input bg-card pl-8 pr-2.5 text-sm text-foreground shadow-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50",
        className,
      )}
      {...props}
    />
  </div>
));
DatePicker.displayName = "DatePicker";
