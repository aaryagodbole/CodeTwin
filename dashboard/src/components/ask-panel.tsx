"use client";

import { useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { Bot, Send, Sparkles, X } from "lucide-react";
import { usePathname, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { analyseRepo } from "@/lib/analysis";
import { DATA_MODE, get, post, type Graph } from "@/lib/api";

type Turn = { role: "user" | "assistant"; content: string; meta?: string };
type LlmStatus = {
  enabled: boolean; other_keys?: string[];
  providers: { name: string; model: string | null; key_env: string; has_key: boolean; get_key: string; needs_model?: boolean }[];
};

const norm = (p: string) => (p.endsWith("/") ? p : `${p}/`);

/** What the current page shows, taken from the data it already loaded (react-query cache). No source code. */
function pageEvidence(path: string, search: URLSearchParams, qc: QueryClient): { page: string; context: unknown } {
  const data = (key: unknown[]) => qc.getQueryData(key);
  const latest = (prefix: string) => qc.getQueriesData({ queryKey: [prefix] }).map(([, d]) => d).filter(Boolean).at(-1);
  switch (norm(path)) {
    case "/": {
      // The timeline and the health map as numbers, not their 1000 rows: counts per verdict and the least-tested files.
      const all = (data(["decisions", 1000]) as { decision: string; missed: boolean | null }[] | undefined) ?? [];
      const heat = (data(["heatmap"]) as { files: { path: string; functions: number; tested_functions: number; lines: number }[] } | undefined)?.files ?? [];
      const timeline = { changes: all.length, proceed: all.filter((d) => d.decision === "proceed").length,
        abstain: all.filter((d) => d.decision === "abstain").length, missed: all.filter((d) => d.missed).length };
      const leastTested = [...heat].filter((f) => f.functions > 0)
        .sort((a, b) => a.tested_functions / a.functions - b.tested_functions / b.functions).slice(0, 10);
      return { page: "Overview", context: { summary: data(["summary"]), decisions: data(["decisions", 10]), calibration: data(["calibration"]),
        timeline, health_map: { files: heat.length, least_tested: leastTested } } };
    }
    case "/hotspots/": {
      const h = data(["hotspots"]) as { files: { path: string; changes: number; functions: number; tested_functions: number }[]; commits: number; coupled: unknown[] } | undefined;
      return { page: "Hotspots (files that change often vs. functions no test runs) and files that change together",
        context: h ? { commits: h.commits, coupled: h.coupled, busiest: [...h.files].sort((a, b) => b.changes - a.changes).slice(0, 15) } : undefined };
    }
    case "/replay/": {
      const r = data(["replay"]) as { alpha: number; actual: { ran: number; total: number; missed: boolean; verdict: string }[]; curve: unknown[] } | undefined;
      return { page: "History replay (test runs saved, and the history replayed under other risk targets; the replay leaves out abstain and the adaptive level)",
        context: r ? { target: r.alpha, curve: r.curve, changes: r.actual.length, ran: r.actual.reduce((s, a) => s + a.ran, 0),
          whole_suite: r.actual.reduce((s, a) => s + a.total, 0), missed: r.actual.filter((a) => a.missed).length,
          abstained: r.actual.filter((a) => a.verdict === "abstain").length } : undefined };
    }
    case "/results/":
      return { page: "Results (calibration: observed miss rate vs target)", context: data(["calibration"]) };
    case "/decisions/":
      return { page: "Decisions list", context: (latest("decisions") as unknown[] | undefined)?.slice(0, 40) };
    case "/decisions/detail/": {
      const id = Number(search.get("id"));
      return { page: `Decision #${id}`, context: { decision: qc.getQueriesData({ queryKey: ["decision", id] }).map(([, d]) => d).find(Boolean), summary: data(["summary"]) } };
    }
    case "/repository/":
    case "/map/": {
      const g = data(["map"]) as Graph | undefined;
      const a = g ? analyseRepo(g) : undefined;
      return { page: "Repository analysis / dependency graph", context: a ? { ...a, hubs: a.hubs.slice(0, 15), untested: a.untested.slice(0, 40) } : undefined };
    }
    case "/graph/":
      return { page: `Impact graph of ${search.get("file") ?? "?"}`, context: latest("graph") };
    case "/files/": {
      const f = data(["file", search.get("path") ?? ""]) as Record<string, unknown> | undefined;
      // The file's links, functions and tests; never its source lines.
      return { page: `File ${search.get("path") ?? ""}`, context: f ? { ...f, lines: undefined } : undefined };
    }
    case "/crossrepo/":
      return { page: "Impact on other repositories", context: latest("crossrepo") };
    case "/review/":
      return { page: "Pull request review of the current change", context: data(["review-result"]) };
    case "/weakcheck/":
      return { page: "Weak tests (extreme mutation of changed functions)", context: data(["weakcheck-result"]) };
    default:
      return { page: path, context: undefined };
  }
}

const SUGGEST: Record<string, string[]> = {
  "/": ["Explain this overview in simple words", "Is it safe to skip tests right now?"],
  "/results/": ["What does this chart prove?", "Why is the observed miss rate below the target?"],
  "/decisions/detail/": ["Why did CodeTwin decide this?", "What does residual risk mean here?"],
  "/crossrepo/": ["Which other team should I warn, and why?", "What can CodeTwin not see here?"],
  "/review/": ["Summarise this review for my team lead", "What should I fix first?"],
  "/weakcheck/": ["What is a weak test?", "Which function needs a better test?"],
  "/files/": ["What is this file for, and who depends on it?", "Which functions here have no test?"],
  "/repository/": ["Which files are risky to change?", "What does unresolved mean?"],
  "/hotspots/": ["Where should I write the next test?", "Why do these files change together?"],
  "/replay/": ["How many test runs did CodeTwin save?", "What happens if I pick a stricter risk target?"],
};

/** Tiny Markdown: `code` and **bold** only, as text nodes (no HTML from the model is rendered). */
function Inline({ text }: { text: string }) {
  const parts = text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g);
  return <>{parts.map((p, i) => p.startsWith("`") && p.endsWith("`") ? <code key={i} className="rounded bg-card-2 px-1">{p.slice(1, -1)}</code>
    : p.startsWith("**") && p.endsWith("**") ? <b key={i}>{p.slice(2, -2)}</b> : <span key={i}>{p}</span>)}</>;
}

export function Answer({ text }: { text: string }) {
  return (
    <div className="space-y-1.5">
      {text.split("\n").filter((l) => l.trim()).map((l, i) => {
        const bullet = /^\s*([-*]|\d+\.)\s+/.exec(l);
        return bullet ? <p key={i} className="pl-3 -indent-3">• <Inline text={l.slice(bullet[0].length)} /></p>
          : <p key={i}><Inline text={l.replace(/^#+\s*/, "")} /></p>;
      })}
    </div>
  );
}

export function AskPanel() {
  const path = usePathname();
  const search = useSearchParams();
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);
  const status = useQuery({ queryKey: ["llm"], queryFn: () => get<LlmStatus>("/llm"), enabled: open && DATA_MODE === "live" });

  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [turns, busy]);

  if (DATA_MODE !== "live") return null;
  const ev = pageEvidence(path, search, qc);
  const provider = status.data?.providers.find((p) => p.has_key);

  async function ask(question: string) {
    const q = question.trim();
    if (!q || busy) return;
    // Earlier answers only: a failed request and the question it failed on are not conversation. The API keeps at most
    // 20 turns and the model sees the last 6, so send the last 6.
    const history = turns
      .filter((t, i) => t.meta !== "error" && !(t.role === "user" && turns[i + 1]?.meta === "error"))
      .slice(-6)
      .map(({ role, content }) => ({ role, content }));
    setTurns((t) => [...t, { role: "user", content: q }]);
    setDraft("");
    setBusy(true);
    try {
      const r = await post<{ answer: string; provider: string; model: string }>("/ask", { question: q, page: ev.page, context: ev.context ?? null, history });
      setTurns((t) => [...t, { role: "assistant", content: r.answer || "(no answer)", meta: `${r.provider} · ${r.model}` }]);
    } catch (e) {
      setTurns((t) => [...t, { role: "assistant", content: `Could not answer: ${(e as Error).message}`, meta: "error" }]);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      {!open && (
        <button onClick={() => setOpen(true)}
          className="fixed bottom-5 right-5 z-30 flex items-center gap-2 rounded-full bg-accent px-4 py-3 text-sm font-medium text-white shadow-lg transition hover:scale-[1.03]">
          <Sparkles size={16} aria-hidden /> Ask CodeTwin AI
        </button>
      )}
      {open && (
        <aside aria-label="Ask CodeTwin AI"
          className="fixed inset-y-0 right-0 z-30 flex w-full max-w-md flex-col border-l border-border bg-card shadow-2xl">
          <div className="flex items-center justify-between border-b border-border px-4 py-3">
            <div className="flex items-center gap-2">
              <span className="grid h-8 w-8 place-items-center rounded-lg bg-accent-soft text-accent"><Bot size={16} aria-hidden /></span>
              <div>
                <p className="text-sm font-semibold">Ask CodeTwin AI</p>
                <p className="text-xs text-muted">About: {ev.page}</p>
              </div>
            </div>
            <button onClick={() => setOpen(false)} aria-label="Close" className="rounded-lg p-1.5 text-muted hover:bg-card-2"><X size={18} /></button>
          </div>

          <div className="flex-1 space-y-3 overflow-y-auto px-4 py-4 text-sm">
            {status.data && !status.data.enabled && (
              <div className="rounded-xl border border-warn/40 bg-warn/10 p-3 text-xs leading-relaxed">
                AI answers are off: no model is ready for <code>codetwin serve</code>. Any OpenAI-compatible model works.
                Set one key and restart, for example
                <code className="mt-1 block">export {status.data.providers.find((p) => p.key_env)?.key_env ?? "GROQ_API_KEY"}=…</code>
                {!!status.data.other_keys?.length && <>or {status.data.other_keys.map((k, i) => <span key={k}>{i ? ", " : ""}<code>{k}</code></span>)}. </>}
                For a local model with no internet:
                <code className="mt-1 block">CODETWIN_LLM_PROVIDER=ollama CODETWIN_LLM_MODEL=llama3.2 codetwin serve</code>
                {status.data.providers.some((p) => p.needs_model && p.has_key) && <> The chosen provider also needs a model: set <code>CODETWIN_LLM_MODEL</code>. </>}
                Everything else on the dashboard works without it.
              </div>
            )}
            {turns.length === 0 && (
              <div className="space-y-2">
                <p className="text-muted">Ask about what this page shows. Answers use only this page&apos;s evidence; CodeTwin says so when the evidence does not contain the answer.</p>
                <div className="flex flex-wrap gap-1.5">
                  {(SUGGEST[norm(path)] ?? ["Explain this page in simple words"]).map((s) => (
                    <button key={s} onClick={() => ask(s)} className="rounded-full border border-border px-3 py-1 text-xs hover:bg-card-2">{s}</button>
                  ))}
                </div>
              </div>
            )}
            {turns.map((t, i) => (
              <div key={i} className={t.role === "user" ? "ml-8 rounded-2xl rounded-br-sm bg-accent px-3 py-2 text-white" : "mr-4 rounded-2xl rounded-bl-sm bg-card-2 px-3 py-2"}>
                {t.role === "assistant" ? <Answer text={t.content} /> : t.content}
                {t.meta && <p className="mt-1 text-[10px] text-muted">{t.meta}</p>}
              </div>
            ))}
            {busy && <p className="text-xs text-muted">Thinking…</p>}
            <div ref={end} />
          </div>

          <form className="border-t border-border p-3" onSubmit={(e) => { e.preventDefault(); ask(draft); }}>
            <div className="flex gap-2">
              <input value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Ask about this page…" maxLength={2000}
                className="min-w-0 flex-1 rounded-xl border border-border bg-background px-3 py-2 text-sm" aria-label="Question" />
              <button disabled={busy || !draft.trim()} aria-label="Send"
                className="grid h-9 w-9 place-items-center rounded-xl bg-accent text-white disabled:opacity-40"><Send size={16} /></button>
            </div>
            <p className="mt-2 text-[10px] leading-snug text-muted">
              Sends your question and this page&apos;s evidence (file names, tests, numbers; no source code) to {provider ? `${provider.name} (${provider.model})` : "the configured LLM provider"}.
            </p>
          </form>
        </aside>
      )}
    </>
  );
}
