"use client";

import { PageHeader } from "@/components/layout/page-header";
import { Chat } from "@/components/assistant/chat";

export default function AssistantPage() {
  return (
    <div className="mx-auto w-full max-w-4xl">
      <PageHeader
        title="AI Assistant"
        description="Ask questions about your documents"
      />
      <Chat />
    </div>
  );
}
