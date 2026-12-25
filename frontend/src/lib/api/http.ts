/**
 * The one place the frontend talks to the backend.
 *
 * - Every path is relative to {@link API_BASE} (`/api/v1`, proxied same-origin
 *   by Next.js, unless `NEXT_PUBLIC_API_BASE_URL` points elsewhere).
 * - Authenticated requests carry the stored access token. A token whose `exp`
 *   has passed is refreshed *before* the request; a 401 triggers exactly one
 *   refresh-and-retry. Concurrent callers share one refresh.
 * - A failed refresh clears the session, marks it expired for the login notice
 *   and fires {@link AUTH_EXPIRED_EVENT}.
 * - Every failure is a typed error from `@/lib/errors`.
 */

import {
  ApiError,
  AuthenticationError,
  NetworkError,
  errorForStatus,
  isAbortError,
} from "@/lib/errors";
import {
  AUTH_EXPIRED_EVENT,
  clearStoredSession,
  getAccessToken,
  getRefreshToken,
  isTokenExpired,
  markSessionExpired,
  updateTokens,
} from "@/lib/auth/tokens";
import type { LoginResponse } from "@/lib/types";

export const API_BASE = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "/api/v1").replace(/\/+$/, "");

export function apiUrl(path: string): string {
  return `${API_BASE}${path.startsWith("/") ? path : `/${path}`}`;
}

export interface RequestOptions {
  method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
  /** A JSON body. Mutually exclusive with `formData`. */
  json?: unknown;
  /** A multipart body; the browser sets the boundary header. */
  formData?: FormData;
  /** Extra headers. */
  headers?: Record<string, string>;
  /** Send the access token and handle 401 with a refresh. Default true. */
  auth?: boolean;
  signal?: AbortSignal;
}

// ------------------------------------------------------------ error body

/** The backend's `detail`: a string, or FastAPI's list of field problems. */
export function detailOf(body: unknown): string | null {
  if (!body || typeof body !== "object") return null;
  const detail = (body as { detail?: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => {
        if (item && typeof item === "object" && typeof (item as { msg?: unknown }).msg === "string") {
          const msg = (item as { msg: string }).msg.replace(/^Value error, /, "");
          const loc = (item as { loc?: unknown }).loc;
          const field = Array.isArray(loc) ? loc.filter((part) => part !== "body").join(".") : "";
          return field ? `${field}: ${msg}` : msg;
        }
        return null;
      })
      .filter((message): message is string => Boolean(message));
    return messages.length ? messages.join("; ") : null;
  }
  return null;
}

async function readBody(response: Response): Promise<unknown> {
  const text = await response.text().catch(() => "");
  if (!text) return undefined;
  try {
    return JSON.parse(text);
  } catch {
    return undefined;
  }
}

function retryAfterOf(response: Response): number | undefined {
  const raw = response.headers.get("Retry-After");
  if (!raw) return undefined;
  const seconds = Number(raw);
  return Number.isFinite(seconds) ? seconds : undefined;
}

/** Turn a non-2xx response into its typed error. */
export async function errorFromResponse(response: Response): Promise<ApiError> {
  const body = await readBody(response);
  return errorForStatus(response.status, detailOf(body), retryAfterOf(response));
}

// --------------------------------------------------------------- refresh

let refreshInFlight: Promise<boolean> | null = null;

function expireSession(): void {
  clearStoredSession();
  markSessionExpired();
  try {
    if (typeof window !== "undefined" && typeof window.dispatchEvent === "function") {
      window.dispatchEvent(new Event(AUTH_EXPIRED_EVENT));
    }
  } catch {
    // A non-browser environment without Event: nothing to notify.
  }
}

async function performRefresh(): Promise<boolean> {
  const refreshToken = getRefreshToken();
  if (!refreshToken) return false;
  try {
    const response = await fetch(apiUrl("/auth/refresh"), {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
    if (!response.ok) return false;
    const body = (await readBody(response)) as LoginResponse | undefined;
    if (!body?.tokens?.access_token || !body.tokens.refresh_token) return false;
    updateTokens(body.tokens, body.user);
    return true;
  } catch {
    return false;
  }
}

/**
 * Exchange the refresh token for a new pair. Returns whether it worked; on
 * failure the session is expired. Concurrent callers share one exchange.
 */
export function refreshSession(): Promise<boolean> {
  if (!refreshInFlight) {
    refreshInFlight = performRefresh()
      .then((ok) => {
        if (!ok) expireSession();
        return ok;
      })
      .finally(() => {
        refreshInFlight = null;
      });
  }
  return refreshInFlight;
}

/** The access token to send, refreshed first if it has certainly expired. */
async function currentAccessToken(): Promise<string | null> {
  const token = getAccessToken();
  if (token && isTokenExpired(token) && getRefreshToken()) {
    await refreshSession();
    return getAccessToken();
  }
  return token;
}

// --------------------------------------------------------------- request

function buildInit(options: RequestOptions, token: string | null): RequestInit {
  const headers: Record<string, string> = { Accept: "application/json", ...options.headers };
  let body: BodyInit | undefined;
  if (options.formData) {
    body = options.formData;
  } else if (options.json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.json);
  }
  if (token) headers.Authorization = `Bearer ${token}`;
  return {
    method: options.method ?? (body === undefined ? "GET" : "POST"),
    headers,
    body,
    signal: options.signal,
  };
}

async function send(url: string, init: RequestInit): Promise<Response> {
  try {
    return await fetch(url, init);
  } catch (error) {
    if (isAbortError(error) || error instanceof ApiError) throw error;
    throw new NetworkError();
  }
}

/**
 * Send one request and return the raw successful response.
 * Handles the token, the refresh-and-retry, and error mapping.
 */
export async function sendRequest(path: string, options: RequestOptions = {}): Promise<Response> {
  const auth = options.auth ?? true;
  const url = apiUrl(path);
  const token = auth ? await currentAccessToken() : null;

  let response = await send(url, buildInit(options, token));

  if (response.status === 401 && auth && getRefreshToken()) {
    const refreshed = await refreshSession();
    if (!refreshed) throw new AuthenticationError();
    response = await send(url, buildInit(options, getAccessToken()));
    if (response.status === 401) {
      expireSession();
    }
  }

  if (!response.ok) throw await errorFromResponse(response);
  return response;
}

/** Send a request and parse its JSON body (`undefined` for 204/empty). */
export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const response = await sendRequest(path, options);
  if (response.status === 204) return undefined as T;
  return (await readBody(response)) as T;
}
