/**
 * Join class names, skipping falsy entries.
 *
 * Deliberately tiny: the design system composes Tailwind utilities by hand and
 * never relies on later classes overriding earlier ones, so no merge step is
 * needed.
 */
export type ClassValue = string | number | false | null | undefined;

export function cn(...values: ClassValue[]): string {
  return values.filter((value) => value !== false && value !== null && value !== undefined && value !== "").join(" ");
}
