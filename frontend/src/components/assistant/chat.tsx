"use client";

import { useEffect, useRef, useState } from "react";

import { StopIcon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { useQueryStream } from "@/hooks/use-query-stream";
import { Composer } from "./composer";
import { MessageBubble } from "./message-bubble";
import type { AnswerVerification, Citation, FeedbackValue } from "@/lib/types";

interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  queryId?: string | null;
  grounded?: boolean | null;
  contextTruncated?: boolean | null;
  verification?: AnswerVerification | null;
  retrievalNotice?: string | null;
  citations?: Citation[];
  completed?: boolean;
  inFlight?: boolean;
  feedback?: FeedbackValue | null;
  isError?: boolean;
  errorMessage?: string | null;
}

/** Starter questions shown before the first message; a click fills the composer. */
const EXAMPLE_QUESTIONS = [
  "Summarize the key points of our latest policy document.",
  "What are the deadlines mentioned in our documents?",
  "Who is responsible for approving expenses?",
];

export function Chat() {
  const [messages, setMessages] = useState<Message[]>([]);
  const { state, ask, abort } = useQueryStream();
  const composerRef = useRef<HTMLTextAreaElement>(null);
  // The assistant message currently mirroring the live stream state.
  const [activeAssistantId, setActiveAssistantId] = useState<string | null>(null);
  const [draft, setDraft] = useState<{ text: string; nonce: number } | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const endRef = useRef<HTMLDivElement>(null);
  // Follow the conversation only while the reader is already at the bottom, so
  // scrolling up to re-read an earlier answer is not yanked away mid-stream.
  const stickToBottomRef = useRef(true);

  const handleScroll = () => {
    const element = scrollRef.current;
    if (!element) return;
    stickToBottomRef.current =
      element.scrollHeight - element.scrollTop - element.clientHeight < 80;
  };

  useEffect(() => {
    if (!stickToBottomRef.current) return;
    endRef.current?.scrollIntoView?.({ block: "end" });
  }, [messages, state.answer, state.citations, state.completed, state.error]);

  const handleAsk = async (question: string) => {
    stickToBottomRef.current = true;
    const userMessageId = `user-${Date.now()}`;
    const assistantMessageId = `assistant-${Date.now()}`;
    setActiveAssistantId(assistantMessageId);

    // Add user message
    setMessages((prev) => [
      ...prev,
      {
        id: userMessageId,
        role: "user",
        content: question,
      },
    ]);

    // Add assistant placeholder (rendered live from stream state while active)
    setMessages((prev) => [
      ...prev,
      {
        id: assistantMessageId,
        role: "assistant",
        content: "",
        inFlight: true,
        citations: [],
      },
    ]);

    // Wait for the stream to finish; `ask` resolves with the final outcome.
    // The `state` closed over here would be stale — never sync from it.
    const outcome = await ask(question);

    // Persist the final stream outcome into the assistant message.
    setMessages((prev) => {
      const updated = [...prev];
      const idx = updated.findIndex((m) => m.id === assistantMessageId);
      if (idx >= 0) {
        updated[idx] = {
          ...updated[idx],
          inFlight: false,
          completed: outcome.completed,
          queryId: outcome.queryId,
          content: outcome.answer,
          grounded: outcome.grounded,
          contextTruncated: outcome.contextTruncated,
          verification: outcome.verification,
          retrievalNotice: outcome.retrievalNotice,
          citations: outcome.citations,
          isError: !!outcome.error,
          errorMessage: outcome.error,
        };
      }
      return updated;
    });
    setActiveAssistantId(null);

    // Focus composer after response
    setTimeout(() => {
      composerRef.current?.focus();
    }, 0);
  };

  const handleFeedbackChange = (messageId: string, feedback: FeedbackValue) => {
    setMessages((prev) =>
      prev.map((message) => (message.id === messageId ? { ...message, feedback } : message)),
    );
  };

  const handleAbort = () => {
    abort();
    // Mark last assistant message as not in flight
    setMessages((prev) => {
      const updated = [...prev];
      for (let i = updated.length - 1; i >= 0; i--) {
        if (updated[i].role === "assistant" && updated[i].inFlight) {
          updated[i] = {
            ...updated[i],
            inFlight: false,
            completed: false,
          };
          break;
        }
      }
      return updated;
    });
    setTimeout(() => {
      composerRef.current?.focus();
    }, 0);
  };

  const isInFlight = state.inFlight;

  return (
    <div className="flex h-[calc(100dvh-13rem)] min-h-[24rem] flex-col overflow-hidden rounded-xl border border-border bg-surface shadow-sm">
      <div
        ref={scrollRef}
        onScroll={handleScroll}
        className="flex-1 overflow-y-auto bg-background p-4 sm:p-6"
      >
        {messages.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center text-center">
            <h3 className="text-base font-semibold text-foreground">Ask a question</h3>
            <p className="mt-1 max-w-sm text-sm text-muted">
              Get answers from your documents, with the sources they came from.
            </p>
            <ul className="mt-5 flex w-full max-w-md flex-col gap-2" aria-label="Example questions">
              {EXAMPLE_QUESTIONS.map((example) => (
                <li key={example}>
                  <button
                    type="button"
                    onClick={() => setDraft({ text: example, nonce: Date.now() })}
                    className="w-full rounded-lg border border-border bg-surface px-4 py-2.5 text-left text-sm text-foreground transition-colors hover:border-primary/50 hover:bg-primary/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    {example}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ) : (
          <div className="flex flex-col gap-4">
            {messages.map((message) => {
              // The active assistant message mirrors the live stream state so
              // tokens and citations appear as they arrive (a post-hoc sync
              // would read a stale `state` closure instead).
              const live =
                message.id === activeAssistantId
                  ? {
                      inFlight: state.inFlight,
                      completed: state.completed,
                      queryId: state.queryId,
                      content: state.answer,
                      grounded: state.grounded,
                      contextTruncated: state.contextTruncated,
                      verification: state.verification,
                      retrievalNotice: state.retrievalNotice,
                      citations: state.citations,
                      isError: !!state.error,
                      errorMessage: state.error,
                    }
                  : {};
              return (
                <MessageBubble
                  key={message.id}
                  role={message.role}
                  content={message.content}
                  grounded={message.grounded}
                  contextTruncated={message.contextTruncated}
                  verification={message.verification}
                  retrievalNotice={message.retrievalNotice}
                  citations={message.citations}
                  queryId={message.queryId}
                  completed={message.completed}
                  inFlight={message.inFlight}
                  feedback={message.feedback}
                  isError={message.isError}
                  errorMessage={message.errorMessage}
                  onFeedbackChange={(value) => handleFeedbackChange(message.id, value)}
                  {...live}
                />
              );
            })}
            <div ref={endRef} />
          </div>
        )}
      </div>
      {isInFlight && (
        <div className="flex items-center justify-between gap-3 border-t border-border bg-surface px-4 py-2">
          <span className="text-xs text-muted" aria-hidden="true">
            Working on your answer…
          </span>
          <Button variant="outline" size="sm" onClick={handleAbort}>
            <StopIcon className="h-3.5 w-3.5" />
            Stop
          </Button>
        </div>
      )}
      <Composer
        ref={composerRef}
        onSubmit={handleAsk}
        disabled={isInFlight}
        loading={isInFlight}
        draft={draft}
      />
    </div>
  );
}
