/**
 * Request proxy (Next.js 16's renamed middleware) for the `/api/v1` rewrite.
 *
 * The rewrite in `next.config.ts` forwards a visitor's own `X-Forwarded-For`
 * and `X-Real-IP` headers to the API unchanged, and Next.js adds no client
 * address of its own. Left alone, anyone reaching this server directly could
 * write any address they like into those headers, and the API's per-address
 * sign-in limit would trust it.
 *
 * So by default those headers are removed before the request is forwarded, and
 * the API then keys the per-address limit on what it can actually see. When a
 * reverse proxy you control (nginx, a load balancer) sits in front of this
 * server and sets `X-Forwarded-For` from the real connection, set
 * `TRUST_FORWARDED_FOR=true` in this server's environment so the header is
 * kept, and list that proxy in the API's `LOGIN_TRUSTED_PROXIES`.
 */

import { NextResponse, type NextRequest } from "next/server";

const CLIENT_ADDRESS_HEADERS = ["x-forwarded-for", "x-real-ip", "forwarded"] as const;

export function proxy(request: NextRequest) {
  if (process.env.TRUST_FORWARDED_FOR === "true") return NextResponse.next();

  const headers = new Headers(request.headers);
  let changed = false;
  for (const name of CLIENT_ADDRESS_HEADERS) {
    if (headers.has(name)) {
      headers.delete(name);
      changed = true;
    }
  }
  return changed ? NextResponse.next({ request: { headers } }) : NextResponse.next();
}

export const config = {
  matcher: "/api/v1/:path*",
};
