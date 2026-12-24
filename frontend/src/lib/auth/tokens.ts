/**
 * The session store: tokens, the signed-in user and the workspace slug, kept in
 * `localStorage` under `tm.*` keys and exposed as an external store for
 * `useSyncExternalStore`.
 *
 * Reads always go to storage, so a change made by another tab — or directly to
 * `localStorage` — is seen on the next read. The snapshot object is cached and
 * rebuilt only when the stored values change, which is what keeps
 * `useSyncExternalStore` from re-rendering in a loop.
 *
 * Tokens are never logged and never rendered; nothing outside the API client
 * should need them.
 */

import type { TokenPair, User } from "@/lib/types";

export const STORAGE_KEYS = {
  accessToken: "tm.access_token",
  refreshToken: "tm.refresh_token",
  user: "tm.user",
  tenantSlug: "tm.tenant_slug",
  sessionExpired: "tm.session_expired",
} as const;

/** Fired on `window` when a refresh fails and the session is cleared. */
export const AUTH_EXPIRED_EVENT = "tenantmind:auth-expired";

export interface SessionSnapshot {
  accessToken: string | null;
  refreshToken: string | null;
  user: User | null;
  tenantSlug: string | null;
}

function storage(): Storage | null {
  try {
    if (typeof window === "undefined") return null;
    return window.localStorage ?? null;
  } catch {
    return null;
  }
}

function read(key: string): string | null {
  try {
    return storage()?.getItem(key) ?? null;
  } catch {
    return null;
  }
}

function write(key: string, value: string | null): void {
  const store = storage();
  if (!store) return;
  try {
    if (value === null) store.removeItem(key);
    else store.setItem(key, value);
  } catch {
    // Storage full or blocked (private mode): the session lives for this page only.
  }
}

// ------------------------------------------------------------ subscription

const listeners = new Set<() => void>();

function emit(): void {
  for (const listener of listeners) listener();
}

function onStorage(event: StorageEvent): void {
  if (event.key === null || event.key.startsWith("tm.")) emit();
}

export function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  if (listeners.size === 1 && typeof window !== "undefined" && "addEventListener" in window) {
    window.addEventListener("storage", onStorage);
  }
  return () => {
    listeners.delete(listener);
    if (listeners.size === 0 && typeof window !== "undefined" && "removeEventListener" in window) {
      window.removeEventListener("storage", onStorage);
    }
  };
}

// -------------------------------------------------------------- snapshot

let cachedKey: string | null = null;
let cachedSnapshot: SessionSnapshot = {
  accessToken: null,
  refreshToken: null,
  user: null,
  tenantSlug: null,
};

const SERVER_SNAPSHOT: SessionSnapshot = {
  accessToken: null,
  refreshToken: null,
  user: null,
  tenantSlug: null,
};

function parseUser(raw: string | null): User | null {
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as Partial<User> | null;
    if (value && typeof value.id === "string" && typeof value.email === "string" && typeof value.role === "string") {
      return value as User;
    }
  } catch {
    // Corrupt value: treat as signed out.
  }
  return null;
}

export function getSnapshot(): SessionSnapshot {
  const accessToken = read(STORAGE_KEYS.accessToken);
  const refreshToken = read(STORAGE_KEYS.refreshToken);
  const rawUser = read(STORAGE_KEYS.user);
  const tenantSlug = read(STORAGE_KEYS.tenantSlug);
  const key = JSON.stringify([accessToken, refreshToken, rawUser, tenantSlug]);
  if (key !== cachedKey) {
    cachedKey = key;
    cachedSnapshot = { accessToken, refreshToken, user: parseUser(rawUser), tenantSlug };
  }
  return cachedSnapshot;
}

export function getServerSnapshot(): SessionSnapshot {
  return SERVER_SNAPSHOT;
}

// -------------------------------------------------------------- accessors

export function getAccessToken(): string | null {
  return read(STORAGE_KEYS.accessToken);
}

export function getRefreshToken(): string | null {
  return read(STORAGE_KEYS.refreshToken);
}

export function getStoredUser(): User | null {
  return parseUser(read(STORAGE_KEYS.user));
}

export function getTenantSlug(): string | null {
  return read(STORAGE_KEYS.tenantSlug);
}

// --------------------------------------------------------------- writers

/** Persist a freshly issued session (login, registration, refresh). */
export function setSession(user: User, tokens: TokenPair): void {
  write(STORAGE_KEYS.accessToken, tokens.access_token);
  write(STORAGE_KEYS.refreshToken, tokens.refresh_token);
  write(STORAGE_KEYS.user, JSON.stringify(user));
  write(STORAGE_KEYS.sessionExpired, null);
  emit();
}

/** Replace the token pair (and the user, which a refresh also returns). */
export function updateTokens(tokens: TokenPair, user?: User): void {
  write(STORAGE_KEYS.accessToken, tokens.access_token);
  write(STORAGE_KEYS.refreshToken, tokens.refresh_token);
  if (user) write(STORAGE_KEYS.user, JSON.stringify(user));
  emit();
}

export function setTenantSlug(slug: string | null): void {
  write(STORAGE_KEYS.tenantSlug, slug);
  emit();
}

/** Forget the session. The workspace slug is kept so sign-in can prefill it. */
export function clearStoredSession(): void {
  write(STORAGE_KEYS.accessToken, null);
  write(STORAGE_KEYS.refreshToken, null);
  write(STORAGE_KEYS.user, null);
  cachedKey = null;
  emit();
}

/** Remember that the session ended because it expired, for the login notice. */
export function markSessionExpired(): void {
  write(STORAGE_KEYS.sessionExpired, "1");
}

/** Read and clear the expiry flag. True at most once per expiry. */
export function consumeSessionExpiredFlag(): boolean {
  const expired = read(STORAGE_KEYS.sessionExpired) === "1";
  if (expired) write(STORAGE_KEYS.sessionExpired, null);
  return expired;
}

// ------------------------------------------------------------- JWT expiry

/** Seconds of slack so a token about to expire is refreshed before it is sent. */
const EXPIRY_SKEW_SECONDS = 30;

function decodeBase64Url(segment: string): string | null {
  try {
    const base64 = segment.replace(/-/g, "+").replace(/_/g, "/");
    const padded = base64 + "=".repeat((4 - (base64.length % 4)) % 4);
    if (typeof atob === "function") return atob(padded);
    return null;
  } catch {
    return null;
  }
}

/**
 * Whether an access token's `exp` claim is in the past (with a small skew).
 * The signature is not checked — that is the backend's job; this only avoids
 * sending a token that is certain to be refused.
 */
export function isTokenExpired(token: string, nowSeconds: number = Date.now() / 1000): boolean {
  const parts = token.split(".");
  if (parts.length < 2) return false;
  const json = decodeBase64Url(parts[1]);
  if (!json) return false;
  try {
    const payload = JSON.parse(json) as { exp?: unknown };
    if (typeof payload.exp !== "number") return false;
    return payload.exp - EXPIRY_SKEW_SECONDS <= nowSeconds;
  } catch {
    return false;
  }
}
