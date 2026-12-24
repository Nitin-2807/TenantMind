/**
 * The proxy must strip client-written forwarding headers, so a visitor cannot
 * pick the address the API's per-address sign-in limit counts.
 */

import { NextRequest } from "next/server";
import { afterEach, expect, it, vi } from "vitest";

import { proxy } from "./proxy";

function forwarded(response: Response, name: string): string | null {
  // NextResponse.next({ request: { headers } }) encodes the upstream headers.
  return response.headers.get(`x-middleware-request-${name}`);
}

afterEach(() => {
  vi.unstubAllEnvs();
});

it("removes X-Forwarded-For, X-Real-IP and Forwarded by default", () => {
  const request = new NextRequest("http://localhost:3000/api/v1/auth/login", {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "x-forwarded-for": "6.6.6.6",
      "x-real-ip": "7.7.7.7",
      forwarded: "for=8.8.8.8",
    },
  });

  const response = proxy(request);
  const kept = response.headers.get("x-middleware-override-headers") ?? "";

  // The request headers were rewritten (not passed through untouched)...
  expect(kept).toContain("content-type");
  // ...and the client-written address headers are not among them.
  expect(kept.split(",")).not.toContain("x-forwarded-for");
  expect(kept.split(",")).not.toContain("x-real-ip");
  expect(kept.split(",")).not.toContain("forwarded");
  expect(forwarded(response, "x-forwarded-for")).toBeNull();
});

it("keeps them when a trusted reverse proxy sits in front", () => {
  vi.stubEnv("TRUST_FORWARDED_FOR", "true");
  const request = new NextRequest("http://localhost:3000/api/v1/auth/login", {
    method: "POST",
    headers: { "x-forwarded-for": "6.6.6.6" },
  });

  const response = proxy(request);

  expect(response.headers.get("x-middleware-override-headers")).toBeNull();
});
