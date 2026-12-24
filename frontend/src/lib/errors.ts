/**
 * Typed API failures.
 *
 * Every failure the API client raises is one of these, so screens can branch
 * on a type (or on `status`) instead of parsing messages. Messages are always
 * safe to show: they come from the backend's `detail` (which it writes for
 * people) or from fixed copy here — never a stack trace, a token, or a raw
 * response body.
 */

export const RATE_LIMIT_MESSAGE = "Too many requests. Please try again shortly.";
export const NETWORK_ERROR_MESSAGE = "Could not reach the server. Check your connection and try again.";

/** A non-2xx response from the backend. */
export class ApiError extends Error {
  readonly status: number;
  /** The backend's own explanation, when it gave one. */
  readonly detail: string | null;

  constructor(status: number, detail: string | null, message?: string) {
    super(message ?? detail ?? `Request failed (${status}).`);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

/** 401: missing, expired, or refused credentials. */
export class AuthenticationError extends ApiError {
  constructor(detail: string | null = null) {
    super(401, detail, detail ?? "Your session has expired. Please sign in again.");
    this.name = "AuthenticationError";
  }
}

/** 403: authenticated, but this role may not do it. */
export class PermissionError extends ApiError {
  constructor(detail: string | null = null) {
    super(403, detail, detail ?? "You don't have permission to do that.");
    this.name = "PermissionError";
  }
}

/** 429: rate limited. The message is always the fixed friendly sentence. */
export class RateLimitError extends ApiError {
  /** Seconds the backend asked us to wait, when it said. */
  readonly retryAfter: number | undefined;

  constructor(message: string = RATE_LIMIT_MESSAGE, retryAfter?: number) {
    super(429, message, RATE_LIMIT_MESSAGE);
    this.name = "RateLimitError";
    this.retryAfter = retryAfter;
  }
}

/** The request never produced a response (offline, DNS, CORS, server down). */
export class NetworkError extends Error {
  constructor(message: string = NETWORK_ERROR_MESSAGE) {
    super(message);
    this.name = "NetworkError";
  }
}

/** True for the DOMException `fetch` and readers raise on cancellation. */
export function isAbortError(error: unknown): boolean {
  return (
    (typeof DOMException !== "undefined" && error instanceof DOMException && error.name === "AbortError") ||
    (error instanceof Error && error.name === "AbortError")
  );
}

/** Build the typed error for a non-2xx status. */
export function errorForStatus(status: number, detail: string | null, retryAfter?: number): ApiError {
  if (status === 401) return new AuthenticationError(detail);
  if (status === 403) return new PermissionError(detail);
  if (status === 429) return new RateLimitError(RATE_LIMIT_MESSAGE, retryAfter);
  return new ApiError(status, detail);
}
