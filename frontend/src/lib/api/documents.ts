/** `/documents` and `/admin/documents/{id}/status`. */

import { request } from "@/lib/api/http";
import type { Document, DocumentAdminStatus, DocumentList, UserRole } from "@/lib/types";

export function listDocuments(): Promise<DocumentList> {
  return request<DocumentList>("/documents");
}

export function getDocument(id: string): Promise<Document> {
  return request<Document>(`/documents/${encodeURIComponent(id)}`);
}

/** Ingestion status for administrators (403 for every other role). */
export function getDocumentAdminStatus(id: string): Promise<DocumentAdminStatus> {
  return request<DocumentAdminStatus>(`/admin/documents/${encodeURIComponent(id)}/status`);
}

/**
 * Upload one file. `allowedRoles` omitted means every role may view it; a list
 * is sent as one repeated `allowed_roles` form field per role, which is how
 * the backend's list form field is read (a JSON string is rejected with 422).
 * The tenant is never sent: it comes from the access token.
 */
export function uploadDocument(file: File, allowedRoles?: UserRole[]): Promise<Document> {
  const form = new FormData();
  form.append("file", file);
  for (const role of allowedRoles ?? []) form.append("allowed_roles", role);
  return request<Document>("/documents", { method: "POST", formData: form });
}

export async function deleteDocument(id: string): Promise<void> {
  await request<void>(`/documents/${encodeURIComponent(id)}`, { method: "DELETE" });
}
