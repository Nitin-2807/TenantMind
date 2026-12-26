/**
 * Wire types mirroring the backend's response and request schemas.
 *
 * Field names are the backend's own (snake_case) and must not be renamed:
 * these objects are parsed straight from JSON. Declared as type aliases rather
 * than interfaces so they stay assignable to `Record<string, unknown>` where a
 * generic component wants one.
 */

export type UserRole = "admin" | "editor" | "viewer";

export const USER_ROLES: readonly UserRole[] = ["admin", "editor", "viewer"];

export type DocumentStatus = "processing" | "ready" | "failed";

export type FeedbackValue = "up" | "down";

// ---------------------------------------------------------------- auth

export type User = {
  id: string;
  email: string;
  role: UserRole;
  is_active: boolean;
  created_at: string;
};

export type Tenant = {
  id: string;
  name: string;
  slug: string;
  created_at: string;
};

export type TokenPair = {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in_seconds: number;
};

export type LoginRequest = {
  tenant_slug: string;
  email: string;
  password: string;
};

export type LoginResponse = {
  user: User;
  tokens: TokenPair;
};

export type TenantRegistrationRequest = {
  name: string;
  slug: string;
  admin_email: string;
  admin_password: string;
};

export type TenantRegistrationResponse = {
  tenant: Tenant;
  user: User;
  tokens: TokenPair;
};

// ----------------------------------------------------------- documents

export type Document = {
  id: string;
  filename: string;
  status: DocumentStatus;
  /** `null` = every role in the tenant may view it. */
  allowed_roles: string[] | null;
  content_type: string;
  size_bytes: number;
  chunk_count: number;
  error: string | null;
  created_at: string;
  updated_at: string;
};

export type DocumentList = {
  items: Document[];
};

/** `GET /admin/documents/{id}/status` — a focused view of one row. */
export type DocumentAdminStatus = {
  id: string;
  status: DocumentStatus;
  chunk_count: number;
  error: string | null;
  updated_at: string;
};

// --------------------------------------------------------------- query

export type Citation = {
  document_id: string;
  filename: string;
  chunk_index: number;
  page: number | null;
};

export type QueryAnswer = {
  /** The history row this answer was recorded as; feedback is sent to it. */
  id: string;
  question: string;
  answer: string;
  citations: Citation[];
  grounded: boolean;
  context_truncated: boolean;
  /** What a second, smaller model said when it checked the answer. */
  verification?: AnswerVerification;
  /** `keyword_only` when the embedding service was down and only keyword search was used. */
  retrieval_mode?: RetrievalMode;
  /** The sentence to show with a keyword-only answer; null otherwise. */
  retrieval_notice?: string | null;
};

/** How an answer's evidence was found. */
export type RetrievalMode = "standard" | "keyword_only";

/** A second model's check of an answer against the excerpts it cites. */
export type AnswerVerification = "supported" | "unsupported" | "not_checked";

export type HistoryItem = {
  id: string;
  question: string;
  answer: string;
  grounded: boolean;
  context_truncated: boolean;
  retrieval_mode?: RetrievalMode;
  retrieval_notice?: string | null;
  cache_hit: boolean;
  status: string;
  error_kind: string | null;
  citations: Citation[] | null;
  latency_ms: number | null;
  feedback: FeedbackValue | null;
  feedback_at: string | null;
  created_at: string;
};

export type HistoryResponse = {
  items: HistoryItem[];
  limit: number;
  offset: number;
};

export type FeedbackResponse = {
  query_id: string;
  feedback: FeedbackValue;
  feedback_at: string;
};

/** Server-sent events of `POST /query/stream`, in lifecycle order. */
export type SSEStartEvent = { type: "start"; query_id: string };
export type SSEAnswerEvent = {
  type: "answer";
  query_id: string;
  answer: string;
  grounded: boolean;
  context_truncated: boolean;
  verification?: AnswerVerification;
  retrieval_mode?: RetrievalMode;
  retrieval_notice?: string | null;
};
export type SSECitationsEvent = { type: "citations"; query_id: string; citations: Citation[] };
export type SSEDoneEvent = { type: "done"; query_id: string; cache_hit: boolean };
export type SSEErrorEvent = {
  type: "error";
  query_id: string;
  code: string;
  detail: string;
  retry_after?: number;
};

export type SSEStreamEvent =
  | SSEStartEvent
  | SSEAnswerEvent
  | SSECitationsEvent
  | SSEDoneEvent
  | SSEErrorEvent;

// --------------------------------------------------------------- users

export type UserList = {
  items: User[];
};

export type InviteUserRequest = {
  email: string;
  password: string;
  role: UserRole;
};

// --------------------------------------------------------------- admin

export type QueriesByDay = { date: string; count: number };
export type QueriesByUser = { user_id?: string | null; email?: string; count: number };

export type UsageSummary = {
  total_queries: number;
  total_answered: number;
  total_failed: number;
  avg_latency_ms: number | null;
  queries_last_24h: number;
  queries_by_day: QueriesByDay[];
  queries_by_user: QueriesByUser[];
  cache_hit_rate: number;
  feedback_up: number;
  feedback_down: number;
};
