"use client";

import {
  forwardRef,
  useEffect,
  useId,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type Ref,
} from "react";

import { SendIcon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/cn";
import { VALIDATION, validateQuestion } from "@/lib/validation";

interface ComposerProps {
  onSubmit: (question: string) => void;
  disabled?: boolean;
  loading?: boolean;
  /** Text to place in the box (e.g. a clicked example). `nonce` re-applies the same text. */
  draft?: { text: string; nonce: number } | null;
}

const MAX = VALIDATION.questionMax;

export const Composer = forwardRef(function Composer(
  { onSubmit, disabled, loading, draft }: ComposerProps,
  ref: Ref<HTMLTextAreaElement>,
) {
  const [question, setQuestion] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [appliedNonce, setAppliedNonce] = useState<number | null>(null);
  const hintId = useId();
  const errorId = useId();

  // Adopt a new draft once; the user can then edit it freely.
  if (draft && draft.nonce !== appliedNonce) {
    setAppliedNonce(draft.nonce);
    setQuestion(draft.text);
    setError(null);
  }

  useEffect(() => {
    if (!draft || !ref || typeof ref === "function") return;
    const element = ref.current;
    if (!element) return;
    element.focus();
    element.setSelectionRange(element.value.length, element.value.length);
  }, [draft, ref]);

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (disabled || loading) return;
    const validationError = validateQuestion(question);
    if (validationError) {
      setError(validationError);
      return;
    }
    setError(null);
    onSubmit(question.trim());
    setQuestion("");
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    // Enter sends, Shift+Enter adds a line. Never send while an IME is
    // composing (Japanese, Chinese, Korean input confirm with Enter).
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      handleSubmit(e as unknown as FormEvent);
    }
  };

  const nearLimit = question.length >= MAX * 0.9;

  return (
    <form onSubmit={handleSubmit} className="border-t border-border bg-surface p-3 sm:p-4">
      <label htmlFor="assistant-question" className="sr-only">
        Ask a question
      </label>
      <div
        className={cn(
          "rounded-xl border bg-background transition-colors focus-within:ring-2 focus-within:ring-ring",
          error ? "border-danger" : "border-border",
        )}
      >
        <textarea
          ref={ref}
          id="assistant-question"
          aria-label="Ask a question about your documents"
          aria-describedby={error ? `${errorId} ${hintId}` : hintId}
          aria-invalid={Boolean(error)}
          rows={2}
          className="block max-h-48 min-h-[3.5rem] w-full resize-y rounded-xl bg-transparent px-3 py-2.5 text-sm text-foreground placeholder:text-muted focus:outline-none disabled:cursor-not-allowed disabled:opacity-60"
          placeholder="Ask a question about your documents…"
          value={question}
          onChange={(e) => {
            setQuestion(e.target.value);
            if (error) setError(null);
          }}
          onKeyDown={handleKeyDown}
          disabled={disabled || loading}
          maxLength={MAX}
        />
        <div className="flex items-center justify-between gap-3 px-3 pb-2">
          <span id={hintId} className="text-xs text-muted">
            <span className="hidden sm:inline">Enter to send · Shift+Enter for a new line · </span>
            <span className={cn(nearLimit && "font-medium text-warning")}>
              {question.length}/{MAX}
            </span>
          </span>
          <Button type="submit" size="sm" disabled={disabled || loading} loading={loading}>
            {loading ? null : <SendIcon className="h-3.5 w-3.5" />}
            Send
          </Button>
        </div>
      </div>
      {error && (
        <p id={errorId} role="alert" className="mt-1.5 text-xs text-danger">
          {error}
        </p>
      )}
    </form>
  );
});
