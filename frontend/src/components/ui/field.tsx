import { Children, cloneElement, isValidElement, type ReactElement, type ReactNode } from "react";

import { cn } from "@/lib/cn";

/**
 * Form field wrapper: label + control + error/hint.
 *
 * The hint and the error get ids derived from `htmlFor`, and a single control
 * child is given `aria-describedby` pointing at them, so a screen reader reads
 * "Password, at least 12 characters" or the error along with the field.
 */
export function Field({
  label,
  htmlFor,
  error,
  hint,
  className,
  children,
}: {
  label?: string;
  htmlFor?: string;
  error?: string | null;
  hint?: string;
  className?: string;
  children: ReactNode;
}) {
  const hintId = htmlFor && hint && !error ? `${htmlFor}-hint` : undefined;
  const errorId = htmlFor && error ? `${htmlFor}-error` : undefined;
  const describedBy = [errorId, hintId].filter(Boolean).join(" ") || undefined;

  let control = children;
  if (describedBy && Children.count(children) === 1 && isValidElement(children)) {
    const child = children as ReactElement<{ "aria-describedby"?: string }>;
    const existing = child.props["aria-describedby"];
    control = cloneElement(child, {
      "aria-describedby": [existing, describedBy].filter(Boolean).join(" "),
    });
  }

  return (
    <div className={cn("space-y-1", className)}>
      {label ? (
        <label htmlFor={htmlFor} className="mb-1.5 block text-sm font-medium text-foreground">
          {label}
        </label>
      ) : null}
      {control}
      {hint && !error ? (
        <p id={hintId} className="text-xs text-muted">
          {hint}
        </p>
      ) : null}
      {error ? (
        <p id={errorId} role="alert" className="text-xs text-danger">
          {error}
        </p>
      ) : null}
    </div>
  );
}
