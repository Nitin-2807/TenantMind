"use client";

import type { AnswerVerification, Citation, FeedbackValue } from "@/lib/types";
import { CitationsPanel } from "./citations-panel";
import { FeedbackControls } from "./feedback-controls";
import { Spinner } from "@/components/ui/spinner";

interface MessageBubbleProps {
  role: "user" | "assistant";
  content: string;
  grounded?: boolean | null;
  contextTruncated?: boolean | null;
  verification?: AnswerVerification | null;
  /** Why the answer may be weaker than usual (keyword-only search); null otherwise. */
  retrievalNotice?: string | null;
  citations?: Citation[];
  queryId?: string | null;
  completed?: boolean;
  inFlight?: boolean;
  feedback?: FeedbackValue | null;
  isError?: boolean;
  errorMessage?: string | null;
  onFeedbackChange?: (feedback: FeedbackValue) => void;
}

export function MessageBubble({
  role,
  content,
  grounded,
  contextTruncated,
  verification = null,
  retrievalNotice = null,
  citations = [],
  queryId,
  completed = false,
  inFlight = false,
  feedback = null,
  isError = false,
  errorMessage = null,
  onFeedbackChange,
}: MessageBubbleProps) {
  if (role === "user") {
    return (
      <div className="flex justify-end">
        <div className="max-w-[90%] rounded-2xl rounded-br-md bg-primary px-4 py-2 text-primary-foreground sm:max-w-[80%]">
          <span className="sr-only">You asked: </span>
          <p className="whitespace-pre-wrap text-sm">{content}</p>
        </div>
      </div>
    );
  }

  // Assistant message
  return (
    <div className="flex justify-start">
      <div className="w-full max-w-[95%] rounded-2xl rounded-bl-md border border-border bg-surface px-4 py-3 shadow-sm sm:max-w-[85%]">
        {isError ? (
          <p role="alert" className="text-sm text-danger">
            {errorMessage || "Something went wrong. Please try again."}
          </p>
        ) : inFlight && content === "" ? (
          <div className="flex items-center gap-2">
            <Spinner size="sm" />
            <span className="text-sm text-muted">Searching your documents…</span>
          </div>
        ) : (
          <>
            {retrievalNotice && (
              <div
                role="note"
                className="mb-2 rounded-md bg-warning/10 px-2 py-1 text-xs text-warning"
              >
                {retrievalNotice}
              </div>
            )}
            {grounded === false && (
              <div className="mb-2 rounded-md bg-warning/10 px-2 py-1 text-xs text-warning">
                We couldn&apos;t find documents matching this question. Try rephrasing, or
                upload more documents.
              </div>
            )}
            {contextTruncated === true && (
              <div className="mb-2 text-xs text-warning">
                Context was truncated — the answer may be incomplete.
              </div>
            )}
            {verification === "unsupported" && (
              <div
                role="note"
                className="mb-2 rounded-md bg-warning/10 px-2 py-1 text-xs text-warning"
              >
                A second check couldn&apos;t confirm this answer from the cited sources.
                Please check them before relying on it.
              </div>
            )}
            <p className="whitespace-pre-wrap text-sm text-foreground">{content}</p>
            {verification === "supported" && (
              <p className="mt-1 text-xs text-muted">Checked against the cited sources.</p>
            )}
            <CitationsPanel citations={citations} />
            {completed && queryId && (
              <FeedbackControls
                queryId={queryId}
                initialFeedback={feedback}
                onFeedbackChange={onFeedbackChange}
              />
            )}
          </>
        )}
      </div>
    </div>
  );
}
