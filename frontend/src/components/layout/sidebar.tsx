"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useState } from "react";

import { cn } from "@/lib/cn";
import {
  ChatIcon,
  ChartIcon,
  DashboardIcon,
  DocumentsIcon,
  HistoryIcon,
  LogoutIcon,
  SettingsIcon,
  UsersIcon,
} from "@/components/icons";
import { navForRole, type NavItem } from "@/components/layout/nav-items";
import type { UserRole } from "@/lib/types";

const iconByKey: Record<NavItem["iconKey"], (props: { className?: string }) => React.JSX.Element> = {
  dashboard: DashboardIcon,
  documents: DocumentsIcon,
  assistant: ChatIcon,
  history: HistoryIcon,
  users: UsersIcon,
  usage: ChartIcon,
  settings: SettingsIcon,
};

function NavLinks({ role, onNavigate }: { role: UserRole; onNavigate?: () => void }) {
  const pathname = usePathname();
  const items = navForRole(role);
  const general = items.filter((item) => !item.href.startsWith("/admin"));
  const admin = items.filter((item) => item.href.startsWith("/admin"));

  const renderLink = (item: NavItem) => {
    const Icon = iconByKey[item.iconKey];
    const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
    return (
      <li key={item.href}>
        <Link
          href={item.href}
          onClick={onNavigate}
          aria-current={active ? "page" : undefined}
          className={cn(
            "flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            active
              ? "bg-primary/10 text-primary"
              : "text-muted hover:bg-background hover:text-foreground",
          )}
        >
          <Icon className="h-5 w-5 shrink-0" />
          {item.label}
        </Link>
      </li>
    );
  };

  return (
    <nav aria-label="Main navigation" className="flex flex-1 flex-col gap-4 px-3">
      <ul className="flex flex-col gap-1">{general.map(renderLink)}</ul>
      {admin.length > 0 ? (
        <div>
          <p className="px-3 pb-1 text-xs font-semibold uppercase tracking-wide text-muted">Admin</p>
          <ul className="flex flex-col gap-1">{admin.map(renderLink)}</ul>
        </div>
      ) : null}
    </nav>
  );
}

export function SidebarBrand() {
  return (
    <div className="flex h-14 shrink-0 items-center gap-2 border-b border-border px-5">
      <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary text-sm font-bold text-primary-foreground">
        T
      </span>
      <span className="text-base font-semibold tracking-tight text-foreground">TenantMind</span>
    </div>
  );
}

function SidebarAccount({
  email,
  role,
  onSignOut,
}: {
  email: string;
  role: UserRole;
  onSignOut: () => Promise<void> | void;
}) {
  const router = useRouter();
  const [signingOut, setSigningOut] = useState(false);

  const signOut = async () => {
    setSigningOut(true);
    try {
      await onSignOut();
    } finally {
      router.replace("/login");
    }
  };

  return (
    <div className="shrink-0 border-t border-border p-3">
      <div className="flex items-center gap-3 rounded-lg px-2 py-2">
        <span
          aria-hidden="true"
          className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-primary/10 text-sm font-semibold uppercase text-primary"
        >
          {email.charAt(0)}
        </span>
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-medium text-foreground" title={email}>
            {email}
          </p>
          <p className="text-xs capitalize text-muted">{role}</p>
        </div>
        <button
          type="button"
          onClick={() => void signOut()}
          disabled={signingOut}
          aria-label="Sign out of TenantMind"
          title="Sign out"
          className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg text-muted transition-colors hover:bg-background hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50"
        >
          <LogoutIcon className="h-4 w-4" />
        </button>
      </div>
    </div>
  );
}

export function SidebarContent({
  role,
  email,
  onNavigate,
  onSignOut,
}: {
  role: UserRole;
  email?: string;
  onNavigate?: () => void;
  onSignOut?: () => Promise<void> | void;
}) {
  return (
    <div className="flex h-full flex-col">
      <SidebarBrand />
      <div className="flex-1 overflow-y-auto py-4">
        <NavLinks role={role} onNavigate={onNavigate} />
      </div>
      {email && onSignOut ? <SidebarAccount email={email} role={role} onSignOut={onSignOut} /> : null}
    </div>
  );
}
