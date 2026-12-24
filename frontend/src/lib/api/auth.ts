/** `/auth/*`: registration, sign-in, refresh and sign-out. */

import { request } from "@/lib/api/http";
import type {
  LoginRequest,
  LoginResponse,
  TenantRegistrationRequest,
  TenantRegistrationResponse,
} from "@/lib/types";

/** Create a workspace and its first admin; returns a signed-in session. */
export function registerTenant(payload: TenantRegistrationRequest): Promise<TenantRegistrationResponse> {
  return request<TenantRegistrationResponse>("/auth/register-tenant", {
    method: "POST",
    json: payload,
    auth: false,
  });
}

export function login(payload: LoginRequest): Promise<LoginResponse> {
  return request<LoginResponse>("/auth/login", { method: "POST", json: payload, auth: false });
}

export function refresh(refreshToken: string): Promise<LoginResponse> {
  return request<LoginResponse>("/auth/refresh", {
    method: "POST",
    json: { refresh_token: refreshToken },
    auth: false,
  });
}

/** Revoke a refresh token. Always 204, whether or not it was still valid. */
export async function logout(refreshToken: string): Promise<void> {
  await request<void>("/auth/logout", {
    method: "POST",
    json: { refresh_token: refreshToken },
    auth: false,
  });
}
