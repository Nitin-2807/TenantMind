"use client";

/**
 * Screen-level guards. These decide which *screens* a user sees; the backend
 * authorizes every request regardless, so they are UX, not security.
 */

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, type ReactNode } from "react";

import { useAuth } from "@/lib/auth/auth-provider";
import type { UserRole } from "@/lib/types";

function FullPageSpinner() {
  return (
    <div className="flex min-h-[50vh] items-center justify-center" role="status" aria-label="Loading">
      <span
        aria-hidden="true"
        className="inline-block h-10 w-10 animate-spin rounded-full border-2 border-primary border-t-transparent"
      />
    </div>
  );
}

/** Render children only for a signed-in user; send everyone else to sign-in. */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { status } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (status === "anonymous") router.replace("/login");
  }, [status, router]);

  if (status !== "authenticated") return <FullPageSpinner />;
  return <>{children}</>;
}

/** Like {@link RequireAuth}, and also require one of the given roles. */
export function RequireRole({
  role,
  children,
}: {
  role: UserRole | UserRole[];
  children: ReactNode;
}) {
  const { status, user } = useAuth();
  const allowed = Array.isArray(role) ? role : [role];

  return (
    <RequireAuth>
      {user && allowed.includes(user.role) ? (
        children
      ) : status === "authenticated" ? (
        <div
          role="alert"
          className="mx-auto mt-10 flex max-w-md flex-col items-center rounded-xl border border-border bg-surface px-6 py-10 text-center"
        >
          <h2 className="text-base font-semibold text-foreground">You don&apos;t have access to this page</h2>
          <p className="mt-2 text-sm text-muted">
            This area is for {allowed.join(" or ")} accounts. Ask an administrator if you need access.
          </p>
          <Link
            href="/dashboard"
            className="mt-5 inline-flex h-9 items-center rounded-lg border border-border px-4 text-sm font-medium text-foreground hover:bg-background focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            Back to dashboard
          </Link>
        </div>
      ) : null}
    </RequireAuth>
  );
}
