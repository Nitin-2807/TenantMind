/** `/admin/usage` — administrators only. */

import { request } from "@/lib/api/http";
import type { UsageSummary } from "@/lib/types";

export function getUsage(): Promise<UsageSummary> {
  return request<UsageSummary>("/admin/usage");
}
