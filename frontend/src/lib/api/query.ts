/**
 * `/query`, `/query/stream`, `/query/history` and feedback.
 *
 * {@link streamQuery} consumes the Server-Sent Events lifecycle
 * `start → answer → citations → done`, or `error`. Malformed frames are
 * skipped. An `error` event is delivered to `onEvent` and then rejects the
 * promise with a typed error; cancellation through `signal` rejects with the
 * standard `AbortError`.
 */

import { request, sendRequest } from "@/lib/api/http";
import { ApiError, NetworkError, RATE_LIMIT_MESSAGE, RateLimitError, isAbortError } from "@/lib/errors";
import type {
  FeedbackResponse,
  FeedbackValue,
  HistoryResponse,
  QueryAnswer,
  SSEStreamEvent,
} from "@/lib/types";

export function askQuestion(question: string): Promise<QueryAnswer> {
  return request<QueryAnswer>("/query", { method: "POST", json: { question } });
}

export function getHistory(limit = 50, offset = 0): Promise<HistoryResponse> {
  const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
  return request<HistoryResponse>(`/query/history?${params.toString()}`);
}

export function submitFeedback(queryId: string, value: FeedbackValue): Promise<FeedbackResponse> {
  return request<FeedbackResponse>(`/query/${encodeURIComponent(queryId)}/feedback`, {
    method: "POST",
    json: { value },
  });
}

// ----------------------------------------------------------------- SSE

export interface StreamHandlers {
  onEvent: (event: SSEStreamEvent) => void;
  signal?: AbortSignal;
}

const KNOWN_EVENTS = new Set(["start", "answer", "citations", "done", "error"]);

/** HTTP status that best matches each stream error code. */
const STATUS_FOR_CODE: Record<string, number> = {
  rejected: 422,
  retrieval_failed: 503,
  generation_failed: 503,
};

function abortError(): DOMException {
  return new DOMException("The request was cancelled.", "AbortError");
}

/** Parse one SSE frame (the text between blank lines). */
export function parseFrame(frame: string): SSEStreamEvent | null {
  let eventName = "message";
  const data: string[] = [];
  for (const line of frame.split("\n")) {
    if (!line || line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") eventName = value;
    else if (field === "data") data.push(value);
  }
  if (!KNOWN_EVENTS.has(eventName) || data.length === 0) return null;
  try {
    const payload = JSON.parse(data.join("\n")) as unknown;
    if (!payload || typeof payload !== "object" || Array.isArray(payload)) return null;
    return { ...(payload as Record<string, unknown>), type: eventName } as SSEStreamEvent;
  } catch {
    return null;
  }
}

function errorForEvent(event: Extract<SSEStreamEvent, { type: "error" }>): Error {
  if (event.code === "rate_limited") return new RateLimitError(RATE_LIMIT_MESSAGE, event.retry_after);
  const status = STATUS_FOR_CODE[event.code] ?? 500;
  const detail = typeof event.detail === "string" && event.detail ? event.detail : null;
  return new ApiError(status, detail, detail ?? "Something went wrong. Please try again.");
}

export async function streamQuery(question: string, handlers: StreamHandlers): Promise<void> {
  const { onEvent, signal } = handlers;
  if (signal?.aborted) throw abortError();

  const response = await sendRequest("/query/stream", {
    method: "POST",
    json: { question },
    headers: { Accept: "text/event-stream" },
    signal,
  });

  if (!response.body) throw new NetworkError("The answer stream could not be opened.");

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const onAbort = () => {
    void reader.cancel().catch(() => undefined);
  };
  signal?.addEventListener("abort", onAbort);

  let buffer = "";
  try {
    for (;;) {
      let chunk: ReadableStreamReadResult<Uint8Array>;
      try {
        chunk = await reader.read();
      } catch (error) {
        if (signal?.aborted || isAbortError(error)) throw abortError();
        throw new NetworkError("The connection was interrupted while the answer streamed.");
      }
      if (signal?.aborted) throw abortError();
      if (chunk.done) break;

      buffer += decoder.decode(chunk.value, { stream: true }).replace(/\r\n?/g, "\n");
      let boundary = buffer.indexOf("\n\n");
      while (boundary !== -1) {
        const frame = buffer.slice(0, boundary);
        buffer = buffer.slice(boundary + 2);
        const event = parseFrame(frame);
        if (event) {
          onEvent(event);
          if (event.type === "error") throw errorForEvent(event);
          if (event.type === "done") return;
        }
        boundary = buffer.indexOf("\n\n");
      }
    }

    if (signal?.aborted) throw abortError();
    const trailing = buffer.trim() ? parseFrame(buffer) : null;
    if (trailing) {
      onEvent(trailing);
      if (trailing.type === "error") throw errorForEvent(trailing);
      if (trailing.type === "done") return;
    }
    throw new NetworkError("The answer stream ended before it finished.");
  } finally {
    signal?.removeEventListener("abort", onAbort);
    try {
      reader.releaseLock();
    } catch {
      // Already released or cancelled.
    }
  }
}
