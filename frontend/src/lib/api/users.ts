/** `/users` — administrators only. */

import { request } from "@/lib/api/http";
import type { InviteUserRequest, User, UserList, UserRole } from "@/lib/types";

export function listUsers(): Promise<UserList> {
  return request<UserList>("/users");
}

export function inviteUser(payload: InviteUserRequest): Promise<User> {
  return request<User>("/users/invite", { method: "POST", json: payload });
}

export function changeUserRole(userId: string, role: UserRole): Promise<User> {
  return request<User>(`/users/${encodeURIComponent(userId)}/role`, {
    method: "PATCH",
    json: { role },
  });
}

export async function deleteUser(userId: string): Promise<void> {
  await request<void>(`/users/${encodeURIComponent(userId)}`, { method: "DELETE" });
}
