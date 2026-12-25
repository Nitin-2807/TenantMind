"use client";

import { forwardRef, type SelectHTMLAttributes } from "react";

import { cn } from "@/lib/cn";

/**
 * A chevron drawn as a background image: the native arrow is removed by
 * `appearance-none` for consistent styling, and without a replacement nothing
 * told people the control was a dropdown. Slate-400 reads on both themes.
 */
const CHEVRON =
  "url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 20 20' fill='none' stroke='%2394a3b8' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M6 8l4 4 4-4'/%3E%3C/svg%3E\")";

export const Select = forwardRef<HTMLSelectElement, SelectHTMLAttributes<HTMLSelectElement>>(
  function Select({ className, children, style, ...props }, ref) {
    return (
      <select
        ref={ref}
        className={cn(
          "h-10 w-full cursor-pointer appearance-none rounded-lg border border-border bg-surface bg-no-repeat px-3 pr-9 text-sm text-foreground transition-colors focus:border-primary focus:outline-none focus:ring-2 focus:ring-ring/30 disabled:cursor-not-allowed disabled:opacity-60",
          className,
        )}
        style={{
          backgroundImage: CHEVRON,
          backgroundPosition: "right 0.6rem center",
          backgroundSize: "1rem 1rem",
          ...style,
        }}
        {...props}
      >
        {children}
      </select>
    );
  },
);
