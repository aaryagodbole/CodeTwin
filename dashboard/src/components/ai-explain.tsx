"use client";

// An inline "explain this with AI" card: sends what the page shows (never source code) to /api/ask and renders the
// answer. Advisory only: the decision itself always comes from the calibrated engine.
import { useMutation } from "@tanstack/react-query";
import { Sparkles } from "lucide-react";
import { Answer } from "@/components/ask-panel";
import { Card } from "@/components/ui/card";
import { DATA_MODE, post } from "@/lib/api";

type AskAnswer = { answer: string; provider: string; model: string };

export function AiExplain({ page, context, question, label = "Explain with AI" }: {
  page: string; context: unknown; question: string; label?: string;
}) {
  const m = useMutation({ mutationFn: () => post<AskAnswer>("/ask", { question, page, context, history: [] }) });
  if (DATA_MODE !== "live") return null;
  return (
    <Card title="AI explanation"
      action={<button onClick={() => m.mutate()} disabled={m.isPending}
        className="inline-flex items-center gap-1.5 rounded-lg bg-accent px-3 py-1.5 text-xs font-medium text-white disabled:opacity-50">
        <Sparkles size={14} aria-hidden /> {m.isPending ? "Thinking…" : m.data ? "Ask again" : label}
      </button>}>
      {m.error ? <p className="text-sm text-bad-ink">Could not answer: {(m.error as Error).message}</p>
        : m.data ? (
          <div className="space-y-3 text-sm leading-relaxed">
            <Answer text={m.data.answer || "(no answer)"} />
            <p className="text-xs text-muted">{m.data.provider} · {m.data.model} · advisory: written from this page&apos;s evidence; the decision itself comes from CodeTwin&apos;s calibrated risk, not the AI.</p>
          </div>
        ) : <p className="text-sm text-muted">Get a plain-language explanation of this page and a suggested next step. Only the evidence shown here is sent, never source code.</p>}
    </Card>
  );
}
