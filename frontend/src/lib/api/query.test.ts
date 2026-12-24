/** SSE parsing and the stream's error/abort behaviour. */

import { afterEach, describe, expect, it, vi } from "vitest";

import { parseFrame, streamQuery } from "@/lib/api/query";
import { ApiError, RateLimitError } from "@/lib/errors";
import type { SSEStreamEvent } from "@/lib/types";

function sse(chunks: string[]): Response {
  const encoder = new TextEncoder();
  return new Response(
    new ReadableStream({
      start(controller) {
        for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
        controller.close();
      },
    }),
    { status: 200, headers: { "Content-Type": "text/event-stream" } },
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("parseFrame", () => {
  it("reads event and data lines", () => {
    expect(parseFrame('event: start\ndata: {"query_id":"q1"}')).toEqual({
      type: "start",
      query_id: "q1",
    });
  });

  it("skips malformed or unknown frames", () => {
    expect(parseFrame("event: answer\ndata: {not json")).toBeNull();
    expect(parseFrame('event: surprise\ndata: {"a":1}')).toBeNull();
    expect(parseFrame(": keep-alive comment")).toBeNull();
  });

  it("does not let the payload override the event type", () => {
    expect(parseFrame('event: done\ndata: {"type":"answer","query_id":"q","cache_hit":true}')).toEqual({
      type: "done",
      query_id: "q",
      cache_hit: true,
    });
  });
});

describe("streamQuery", () => {
  it("delivers events split across chunks and CRLF line endings", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        sse([
          'event: start\r\ndata: {"query_id":"q1"}\r\n\r\nevent: ans',
          'wer\r\ndata: {"query_id":"q1","answer":"Hi","grounded":true,"context_truncated":false}\r\n\r\n',
          'event: done\ndata: {"query_id":"q1","cache_hit":false}\n\n',
        ]),
      ),
    );
    const events: SSEStreamEvent[] = [];

    await streamQuery("Q?", { onEvent: (event) => events.push(event) });

    expect(events.map((event) => event.type)).toEqual(["start", "answer", "done"]);
  });

  it("rejects with RateLimitError on a rate_limited error event", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        sse(['event: error\ndata: {"query_id":"q","code":"rate_limited","detail":"x","retry_after":9}\n\n']),
      ),
    );

    const error = await streamQuery("Q?", { onEvent: () => undefined }).catch((caught: unknown) => caught);
    expect(error).toBeInstanceOf(RateLimitError);
    expect((error as RateLimitError).retryAfter).toBe(9);
  });

  it("surfaces the backend's detail for other error events", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        sse([
          'event: error\ndata: {"query_id":"q","code":"retrieval_failed","detail":"The knowledge base is temporarily unavailable"}\n\n',
        ]),
      ),
    );

    const error = (await streamQuery("Q?", { onEvent: () => undefined }).catch(
      (caught: unknown) => caught,
    )) as ApiError;
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(503);
    expect(error.message).toBe("The knowledge base is temporarily unavailable");
  });

  it("reports a stream that ends without done", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(sse(['event: start\ndata: {"query_id":"q"}\n\n'])));
    await expect(streamQuery("Q?", { onEvent: () => undefined })).rejects.toThrow(/ended before/);
  });

  it("rejects with AbortError when cancelled", async () => {
    const encoder = new TextEncoder();
    const body = new ReadableStream({
      start(controller) {
        controller.enqueue(encoder.encode('event: start\ndata: {"query_id":"q"}\n\n'));
      },
    });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(body, { status: 200 })));
    const controller = new AbortController();

    const pending = streamQuery("Q?", {
      onEvent: () => controller.abort(),
      signal: controller.signal,
    });

    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
  });
});
