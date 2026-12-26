"use client";

import { useId, useState } from "react";
import Link from "next/link";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { FeedbackControls } from "@/components/assistant/feedback-controls";
import { formatDateTime, formatLatency } from "@/lib/format";
import type { HistoryItem as HistoryItemType } from "@/lib/types";

interface HistoryItemProps {
  item: HistoryItemType;
}

/** Plain-language reason for a failed query, from the backend's `error_kind`. */
function errorReason(kind: string | null): string {
  switch (kind) {
    case "rate_limited":
      return "Not answered: too many questions at once. Try again shortly.";
    case "rejected":
      return "Not answered: the question could not be processed.";
    case "retrieval":
      return "Not answered: the knowledge base was unavailable.";
    case "generation":
      return "Not answered: the answer could not be generated.";
    default:
      return "Not answered.";
  }
}

export function HistoryItem({ item }: HistoryItemProps) {
  const [expanded, setExpanded] = useState(false);
  const [feedback, setFeedback] = useState(item.feedback);

  const isError = item.status === "error";
  const detailsId = useId();

  return (
    <div className="rounded-lg border border-border bg-surface">
      <div className="p-4">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
          <div className="min-w-0 flex-1">
            <h3 className="text-sm font-medium text-foreground line-clamp-2">
              {item.question}
            </h3>
            <p className="mt-1 text-xs text-muted">
              {formatDateTime(item.created_at)}
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {isError ? (
              <Badge tone="danger">Failed</Badge>
            ) : (
              <Badge tone={item.grounded ? "success" : "warning"}>
                {item.grounded ? "Answered" : "No matching documents"}
              </Badge>
            )}
            {item.cache_hit && <Badge tone="brand">Cached</Badge>}
            {item.latency_ms !== null && (
              <span className="text-xs text-muted">
                {formatLatency(item.latency_ms)}
              </span>
            )}
          </div>
        </div>

        {isError && (
          <p className="mt-2 text-xs text-danger">{errorReason(item.error_kind)}</p>
        )}

        {feedback && (
          <div className="mt-2 text-xs text-muted">
            Your feedback: {feedback === "up" ? "👍 Helpful" : "👎 Not helpful"}
          </div>
        )}

        <div className="mt-3">
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setExpanded(!expanded)}
            aria-expanded={expanded}
            aria-controls={detailsId}
          >
            {expanded ? "Hide details" : "View details"}
          </Button>
        </div>

        {expanded && (
          <div id={detailsId} className="mt-4 space-y-4 border-t border-border pt-4">
            <div>
              <h4 className="text-xs font-medium text-muted">Answer</h4>
              {item.retrieval_notice && (
                <p
                  role="note"
                  className="mt-1 rounded-md bg-warning/10 px-2 py-1 text-xs text-warning"
                >
                  {item.retrieval_notice}
                </p>
              )}
              <p className="mt-1 whitespace-pre-wrap text-sm text-foreground">
                {item.answer || (isError ? "No answer was produced." : "—")}
              </p>
            </div>

            {!isError && item.citations && item.citations.length > 0 && (
              <div>
                <h4 className="text-xs font-medium text-muted">Sources</h4>
                <ul className="mt-1 space-y-1">
                  {item.citations.map((citation, idx) => {
                    const pageInfo =
                      citation.page !== null ? ` (p. ${citation.page})` : "";
                    return (
                      <li key={`${citation.document_id}-${idx}`}>
                        <Link
                          href={`/documents/${citation.document_id}`}
                          className="text-sm text-primary hover:underline"
                        >
                          {citation.filename}
                          {pageInfo}
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </div>
            )}

            {!isError && item.id && (
              <div>
                <FeedbackControls
                  queryId={item.id}
                  initialFeedback={feedback}
                  onFeedbackChange={(newFeedback) => setFeedback(newFeedback)}
                />
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
