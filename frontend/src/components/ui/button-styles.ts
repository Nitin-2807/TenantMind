/**
 * Button styles, kept out of the "use client" button module so server
 * components (such as not-found) can style a link as a button.
 */

import { cn } from "@/lib/cn";

export type Variant = "primary" | "secondary" | "outline" | "ghost" | "danger";
export type Size = "sm" | "md" | "lg";

export const base =
  "inline-flex items-center justify-center gap-2 rounded-lg font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-background disabled:pointer-events-none disabled:opacity-50 whitespace-nowrap select-none";

export const variants: Record<Variant, string> = {
  primary: "bg-primary text-primary-foreground hover:bg-primary-hover",
  secondary: "bg-surface text-foreground border border-border hover:bg-background",
  // `hover:bg-background`, not `hover:bg-surface`: these variants mostly sit on
  // surface-coloured cards, where a surface hover would show no change at all.
  outline: "border border-border bg-surface text-foreground hover:bg-background",
  ghost: "text-muted hover:text-foreground hover:bg-background",
  danger: "bg-danger text-white hover:bg-danger-hover",
};

export const sizes: Record<Size, string> = {
  sm: "h-8 px-3 text-sm",
  md: "h-10 px-4 text-sm",
  lg: "h-11 px-5 text-base",
};

/** The button look, for a `<Link>` that should read as a button (never nest the two). */
export function buttonClassName({
  variant = "primary",
  size = "md",
  className,
}: { variant?: Variant; size?: Size; className?: string } = {}): string {
  return cn(base, variants[variant], sizes[size], className);
}
