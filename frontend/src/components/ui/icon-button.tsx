import * as React from "react";
import { Button, type ButtonProps, cn } from "@/components/ui/button";

export interface IconButtonProps extends Omit<ButtonProps, "size"> {
  label: string;
  size?: "xs" | "sm" | "default";
}

const SIZE_MAP = {
  xs: "h-7 w-7",
  sm: "h-8 w-8",
  default: "h-9 w-9",
} as const;

export const IconButton = React.forwardRef<HTMLButtonElement, IconButtonProps>(
  ({ label, size = "sm", variant = "ghost", className, children, title, ...props }, ref) => (
    <Button
      ref={ref}
      type="button"
      variant={variant}
      size="icon"
      aria-label={label}
      title={title ?? label}
      className={cn(SIZE_MAP[size], "shrink-0", className)}
      {...props}
    >
      {children}
    </Button>
  ),
);
IconButton.displayName = "IconButton";
