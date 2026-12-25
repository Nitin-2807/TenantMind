/**
 * API client contract: token handling, one refresh-and-retry on 401, proactive
 * refresh of an expired token, session expiry on a failed refresh, and typed
 * error mapping.
 */

import { afterEach, describe, expect, it, vi } from "vitest";

import { listDocuments } from "@/lib/api/documents";
import { request } from "@/lib/api/http";
import {
  AUTH_EXPIRED_EVENT,
  STORAGE_KEYS,
  consumeSessionExpiredFlag,
  getAccessToken,
  getRefreshToken,
} from "@/lib/auth/tokens";
import {
  ApiError,
  AuthenticationError,
  NetworkError,
  PermissionError,
  RateLimitError,
} from "@/lib/errors";
import { clearSession, jsonResponse, mockFetchByUrl, seedSession, TEST_USER } from "@/test/utils";

/** An unsigned JWT whose only claim is `exp` (seconds since the epoch). */
function jwtExpiringAt(exp: number): string {
  const encode = (value: object) => btoa(JSON.stringify(value)).replace(/=+$/, "");
  return `${encode({ alg: "none" })}.${encode({ sub: "u", exp })}.sig`;
}

const NEW_TOKENS = {
  access_token: jwtExpiringAt(9_999_999_999),
  refresh_token: "refresh-token-new",
  token_type: "Bearer",
  expires_in_seconds: 900,
};

afterEach(() => {
  vi.unstubAllGlobals();
  clearSession();
});

describe("request", () => {
  it("sends the bearer token and parses JSON", async () => {
    seedSession();
    const fetchMock = mockFetchByUrl(() => jsonResponse({ body: { items: [] } }));

    await expect(listDocuments()).resolves.toEqual({ items: [] });

    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/documents");
    expect((init?.headers as Record<string, string>).Authorization).toMatch(/^Bearer /);
  });

  it("refreshes once on a 401 and retries with the new token", async () => {
    seedSession();
    const seen: string[] = [];
    mockFetchByUrl((url, init) => {
      if (url.endsWith("/auth/refresh")) {
        expect(JSON.parse(String(init?.body))).toEqual({ refresh_token: "refresh-token-abc" });
        return jsonResponse({ body: { user: TEST_USER, tokens: NEW_TOKENS } });
      }
      const auth = (init?.headers as Record<string, string>).Authorization;
      seen.push(auth);
      return auth === `Bearer ${NEW_TOKENS.access_token}`
        ? jsonResponse({ body: { items: [] } })
        : jsonResponse({ status: 401, body: { detail: "Could not validate credentials" } });
    });

    await expect(listDocuments()).resolves.toEqual({ items: [] });
    expect(seen).toHaveLength(2);
    expect(getAccessToken()).toBe(NEW_TOKENS.access_token);
    expect(getRefreshToken()).toBe("refresh-token-new");
  });

  it("shares one refresh between concurrent 401s", async () => {
    seedSession();
    let refreshes = 0;
    mockFetchByUrl((url, init) => {
      if (url.endsWith("/auth/refresh")) {
        refreshes += 1;
        return jsonResponse({ body: { user: TEST_USER, tokens: NEW_TOKENS } });
      }
      const auth = (init?.headers as Record<string, string>).Authorization;
      return auth === `Bearer ${NEW_TOKENS.access_token}`
        ? jsonResponse({ body: { items: [] } })
        : jsonResponse({ status: 401 });
    });

    await Promise.all([listDocuments(), listDocuments(), listDocuments()]);
    expect(refreshes).toBe(1);
  });

  it("refreshes an expired token before sending it", async () => {
    seedSession();
    window.localStorage.setItem(STORAGE_KEYS.accessToken, jwtExpiringAt(1_000_000_000));
    const calls: string[] = [];
    mockFetchByUrl((url) => {
      calls.push(url);
      if (url.endsWith("/auth/refresh")) {
        return jsonResponse({ body: { user: TEST_USER, tokens: NEW_TOKENS } });
      }
      return jsonResponse({ body: { items: [] } });
    });

    await listDocuments();
    expect(calls).toEqual(["/api/v1/auth/refresh", "/api/v1/documents"]);
  });

  it("expires the session when the refresh is refused", async () => {
    seedSession();
    const expired = vi.fn();
    window.addEventListener(AUTH_EXPIRED_EVENT, expired);
    mockFetchByUrl((url) =>
      url.endsWith("/auth/refresh")
        ? jsonResponse({ status: 401, body: { detail: "Could not validate credentials" } })
        : jsonResponse({ status: 401 }),
    );

    await expect(listDocuments()).rejects.toBeInstanceOf(AuthenticationError);
    expect(getAccessToken()).toBeNull();
    expect(expired).toHaveBeenCalledTimes(1);
    expect(consumeSessionExpiredFlag()).toBe(true);
    window.removeEventListener(AUTH_EXPIRED_EVENT, expired);
  });

  it("does not try to refresh an unauthenticated request", async () => {
    const fetchMock = mockFetchByUrl(() => jsonResponse({ status: 401, body: { detail: "nope" } }));

    await expect(
      request("/auth/login", { method: "POST", json: {}, auth: false }),
    ).rejects.toMatchObject({ status: 401, detail: "nope" });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it.each([
    [403, PermissionError],
    [429, RateLimitError],
    [500, ApiError],
  ])("maps %i to a typed error", async (status, type) => {
    seedSession();
    mockFetchByUrl(() => jsonResponse({ status, body: { detail: "reason" }, headers: { "Retry-After": "7" } }));

    const error = await listDocuments().catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(type);
    expect((error as ApiError).status).toBe(status);
    if (error instanceof RateLimitError) {
      expect(error.retryAfter).toBe(7);
      expect(error.message).toBe("Too many requests. Please try again shortly.");
    }
  });

  it("joins FastAPI's field errors into one readable detail", async () => {
    seedSession();
    mockFetchByUrl(() =>
      jsonResponse({
        status: 422,
        body: {
          detail: [
            { loc: ["body", "email"], msg: "Value error, not an email", type: "value_error" },
            { loc: ["body", "password"], msg: "String should have at least 12 characters" },
          ],
        },
      }),
    );

    const error = (await listDocuments().catch((caught: unknown) => caught)) as ApiError;
    expect(error.detail).toBe(
      "email: not an email; password: String should have at least 12 characters",
    );
  });

  it("returns undefined for 204", async () => {
    seedSession();
    mockFetchByUrl(() => new Response(null, { status: 204 }));
    await expect(request("/documents/x", { method: "DELETE" })).resolves.toBeUndefined();
  });

  it("turns a transport failure into a NetworkError", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(listDocuments()).rejects.toBeInstanceOf(NetworkError);
  });
});
