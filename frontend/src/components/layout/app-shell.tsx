"use client";

/**
 * Application shell: role-aware sidebar (fixed on desktop, drawer on mobile),
 * topbar with identity/session controls, and the routed page content.
 *
 * The mobile drawer behaves as a modal: it traps the page behind it (scroll
 * lock, `aria-modal`), closes on Escape, on the backdrop, on its close button
 * and on navigation, and hands focus back to the menu button when it closes.
 */

import { usePathname } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";

import { useAuth } from "@/lib/auth/auth-provider";
import type { UserRole } from "@/lib/types";

import { CloseIcon } from "@/components/icons";
import { SidebarContent } from "@/components/layout/sidebar";
import { Topbar } from "@/components/layout/topbar";

export function AppShell({ children }: { children: ReactNode }) {
  const { user, logout } = useAuth();
  const pathname = usePathname();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [openedFor, setOpenedFor] = useState(pathname);
  const drawerRef = useRef<HTMLDivElement>(null);
  const menuButtonRef = useRef<HTMLButtonElement>(null);

  // Close the drawer when the route changes (a link was followed).
  if (mobileOpen && openedFor !== pathname) {
    setMobileOpen(false);
    setOpenedFor(pathname);
  }

  useEffect(() => {
    if (!mobileOpen) return undefined;
    const drawer = drawerRef.current;
    drawer?.querySelector<HTMLElement>("a, button")?.focus();
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMobileOpen(false);
    };
    document.addEventListener("keydown", onKeyDown);
    const { overflow } = document.body.style;
    document.body.style.overflow = "hidden";
    const menuButton = menuButtonRef.current;
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.body.style.overflow = overflow;
      menuButton?.focus();
    };
  }, [mobileOpen]);

  if (!user) return null; // Guarded by RequireAuth in the layout.

  const role = user.role as UserRole;
  const openMobile = () => {
    setOpenedFor(pathname);
    setMobileOpen(true);
  };
  const closeMobile = () => setMobileOpen(false);

  return (
    <div className="min-h-screen bg-background">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-3 focus:z-[60] focus:rounded-lg focus:bg-primary focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-primary-foreground"
      >
        Skip to main content
      </a>

      {/* Desktop sidebar */}
      <aside className="fixed inset-y-0 left-0 z-40 hidden w-64 border-r border-border bg-surface lg:block">
        <SidebarContent role={role} email={user.email} onSignOut={logout} />
      </aside>

      {/* Mobile drawer */}
      {mobileOpen ? (
        <div className="fixed inset-0 z-50 lg:hidden">
          <div className="absolute inset-0 bg-black/50" onClick={closeMobile} aria-hidden="true" />
          <div
            ref={drawerRef}
            role="dialog"
            aria-modal="true"
            aria-label="Navigation"
            className="absolute inset-y-0 left-0 flex w-72 max-w-[85vw] flex-col border-r border-border bg-surface shadow-xl"
          >
            <button
              type="button"
              onClick={closeMobile}
              aria-label="Close navigation menu"
              className="absolute right-3 top-3 flex h-8 w-8 items-center justify-center rounded-lg text-muted transition-colors hover:bg-background hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <CloseIcon className="h-5 w-5" />
            </button>
            <SidebarContent
              role={role}
              email={user.email}
              onNavigate={closeMobile}
              onSignOut={logout}
            />
          </div>
        </div>
      ) : null}

      <div className="flex min-h-screen flex-col lg:pl-64">
        <Topbar
          user={user}
          onLogout={logout}
          onMenuClick={openMobile}
          menuButtonRef={menuButtonRef}
          menuOpen={mobileOpen}
        />
        <main
          id="main-content"
          tabIndex={-1}
          className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 focus:outline-none sm:px-6 lg:px-8"
        >
          {children}
        </main>
      </div>
    </div>
  );
}
