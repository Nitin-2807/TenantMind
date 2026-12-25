"use client";

/**
 * Authentication state for the whole app.
 *
 * The session itself lives in the token store (`./tokens`); this provider only
 * exposes it to React through `useSyncExternalStore` and adds the actions that
 * change it. On the server there is no session to read, so `status` starts as
 * `loading` and settles on the client's first render.
 */

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useSyncExternalStore,
  type ReactNode,
} from "react";

import * as authApi from "@/lib/api/auth";
import {
  AUTH_EXPIRED_EVENT,
  clearStoredSession,
  getRefreshToken,
  getServerSnapshot,
  getSnapshot,
  setSession,
  setTenantSlug,
  subscribe,
} from "@/lib/auth/tokens";
import type { TenantRegistrationRequest, User } from "@/lib/types";

export type AuthStatus = "loading" | "authenticated" | "anonymous";

export interface AuthContextValue {
  status: AuthStatus;
  user: User | null;
  /** The signed-in workspace, by slug. */
  tenant: { slug: string } | null;
  login: (tenantSlug: string, email: string, password: string) => Promise<User>;
  register: (payload: TenantRegistrationRequest) => Promise<User>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

/** `useSyncExternalStore` with no subscription: false on the server, true on the client. */
const noopSubscribe = () => () => undefined;

export function AuthProvider({ children }: { children: ReactNode }) {
  const snapshot = useSyncExternalStore(subscribe, getSnapshot, getServerSnapshot);
  const hydrated = useSyncExternalStore(
    noopSubscribe,
    () => true,
    () => false,
  );

  // A refresh that failed elsewhere cleared the store, which already re-renders
  // us; listening keeps other tabs' expiries in step as well.
  useEffect(() => {
    const onExpired = () => undefined;
    window.addEventListener(AUTH_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(AUTH_EXPIRED_EVENT, onExpired);
  }, []);

  const login = useCallback(async (tenantSlug: string, email: string, password: string) => {
    const response = await authApi.login({ tenant_slug: tenantSlug, email, password });
    setSession(response.user, response.tokens);
    setTenantSlug(tenantSlug);
    return response.user;
  }, []);

  const register = useCallback(async (payload: TenantRegistrationRequest) => {
    const response = await authApi.registerTenant(payload);
    setSession(response.user, response.tokens);
    setTenantSlug(response.tenant?.slug ?? payload.slug);
    return response.user;
  }, []);

  const logout = useCallback(async () => {
    const refreshToken = getRefreshToken();
    // Clear locally first so the UI signs out at once, whatever the network does.
    clearStoredSession();
    if (refreshToken) {
      try {
        await authApi.logout(refreshToken);
      } catch {
        // Best effort: the refresh token expires on its own.
      }
    }
  }, []);

  const value = useMemo<AuthContextValue>(() => {
    const signedIn = Boolean(snapshot.accessToken && snapshot.user);
    const status: AuthStatus = !hydrated ? "loading" : signedIn ? "authenticated" : "anonymous";
    return {
      status,
      user: signedIn ? snapshot.user : null,
      tenant: snapshot.tenantSlug ? { slug: snapshot.tenantSlug } : null,
      login,
      register,
      logout,
    };
  }, [snapshot, hydrated, login, register, logout]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside <AuthProvider>.");
  return context;
}
