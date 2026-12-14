"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, CircleSlash, Clock, FileDiff, Play, RotateCcw, ShieldAlert, Sparkles, Terminal, Wand2, XCircle } from "lucide-react";
import Link from "next/link";
import { useRef, useState } from "react";
import { AiExplain } from "@/components/ai-explain";
import { ErrorBox, Loading } from "@/components/state";
import { PageHeader } from "@/components/ui/info";
import { Term } from "@/components/ui/term";
import { DATA_MODE, get, post } from "@/lib/api";

type Change = { base: string; files: { path: string; status: string; lines: number; kind: string }[]; sample: { path: string; function: string } | null };
type Selection = { id: number | null; decision: "proceed" | "abstain"; residual_risk: number; selected: string[]; total: number; reasons: string[];
  seconds_selected: number; seconds_all: number };
type RunResult = { results: { test: string; status: "passed" | "failed" | "timeout" | "not_run" | "missing"; passed: boolean | null }[]; seconds: number;
  passed: boolean; complete: boolean; full_suite_seconds: number | null };

const pct = (x: number) => `${Math.round(x * 100)}%`;

const STATUS_LABEL = { passed: "passed", failed: "failed", timeout: "timed out", not_run: "not run (time limit)", missing: "not run (file deleted or renamed)" } as const;

function summary(r: RunResult): string {
  const n = (s: string) => r.results.filter((x) => x.status === s).length;
  const parts = [n("failed") && `${n("failed")} failed`, n("timeout") && `${n("timeout")} timed out`, n("not_run") && `${n("not_run")} not run (time limit)`, n("missing") && `${n("missing")} not found`].filter(Boolean);
  return `${parts.join(", ")}: fix them before you push.`;
}

function Step({ n, title, done, children }: { n: number; title: string; done?: boolean; children: React.ReactNode }) {
  return (
    <section className="card-shadow rounded-2xl border border-border bg-card p-5">
      <div className="mb-4 flex items-center gap-3">
        <span className={`grid h-8 w-8 place-items-center rounded-full text-sm font-semibold ${done ? "bg-good/15 text-good-ink" : "bg-accent-soft text-accent"}`}>
          {done ? <CheckCircle2 size={16} aria-hidden /> : n}
        </span>
        <h2 className="text-base font-semibold">{title}</h2>
      </div>
      {children}
    </section>
  );
}

export default function CheckMyChange() {
  const qc = useQueryClient();
  const change = useQuery({ queryKey: ["change"], queryFn: () => get<Change>("/change"), enabled: DATA_MODE === "live" });
  const [sel, setSel] = useState<Selection | null>(null);
  const [ran, setRan] = useState<RunResult | null>(null);
  // Each selection has a generation. A run result is kept only while its selection is still the current one, so an
  // older run that finishes late cannot mark a newer selection as passed.
  const gen = useRef(0);
  const run = useMutation({
    mutationFn: async (v: { tests: string[]; gen: number }) => ({ gen: v.gen, result: await post<RunResult>("/run", { tests: v.tests }) }),
    onMutate: () => setRan(null),     // a rerun never shows the previous result beside its own error
    onSuccess: (d) => { if (d.gen === gen.current) setRan(d.result); },
  });
  const reset = () => { gen.current += 1; setSel(null); setRan(null); run.reset(); qc.invalidateQueries({ queryKey: ["change"] }); };
  const sample = useMutation({ mutationFn: (action: "apply" | "undo") => post("/sample-change", { action }), onSuccess: reset });
  // Asking again drops the old selection and its run at once, so neither can be used while the new one is pending or after it failed.
  const pick = useMutation({ mutationFn: () => post<Selection>("/select", {}),
    onMutate: () => { gen.current += 1; setSel(null); setRan(null); run.reset(); return gen.current; },
    onSuccess: (d, _v, g) => { if (g !== gen.current) return; setSel(d); setRan(null); qc.invalidateQueries({ queryKey: ["change"] }); } });
  const [copy, setCopy] = useState<"idle" | "ok" | "failed">("idle");

  if (DATA_MODE !== "live") return <ErrorBox error={new Error("This page needs `codetwin serve` running in your project.")} />;
  if (change.error) return <ErrorBox error={change.error} />;
  if (!change.data) return <Loading />;
  const c = change.data;
  const source = c.files.filter((f) => f.kind === "source");
  // POSIX shell quoting: a path with a space or a quote stays one argument.
  const q = (p: string) => (/^[\w@%+=:,./-]+$/.test(p) ? p : `'${p.replace(/'/g, `'\\''`)}'`);
  // An empty or very long list would give a command that does nothing or that a shell may refuse: re-select and run.
  const files = sel ? sel.selected.map(q).join(" ") : "";
  const cmd = sel && sel.selected.length > 0 && files.length <= 4000 ? `codetwin run ${files}` : "codetwin select && codetwin run";

  return (
    <div className="space-y-5">
      <PageHeader title="Check my change">
        Edit your code, then come here. CodeTwin tells you which tests your change needs, how much
        <Term k="residual-risk"> risk is left</Term> if you skip the others, and runs them for you. Three steps:
      </PageHeader>

      <Step n={1} title="Your change" done={c.files.length > 0}>
        {c.files.length === 0 ? (
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <p className="text-muted">No change yet: the project is the same as the <Term k="recorded-commit">recorded commit</Term> <code>{c.base.slice(0, 8)}</code>. Edit any file, or try a sample:</p>
            <button onClick={() => sample.mutate("apply")} disabled={sample.isPending || run.isPending || pick.isPending}
              className="inline-flex items-center gap-1.5 rounded-lg border border-border px-3 py-1.5 font-medium hover:border-accent disabled:opacity-50">
              <Wand2 size={15} aria-hidden /> Try a sample change
            </button>
          </div>
        ) : (
          <div className="space-y-3">
            <ul className="divide-y divide-border rounded-xl border border-border text-sm">
              {c.files.map((f) => (
                <li key={f.path} className="flex items-center gap-3 px-3 py-2">
                  <FileDiff size={15} className="text-muted" aria-hidden />
                  <Link href={`/files/?path=${encodeURIComponent(f.path)}`} className="font-mono hover:text-accent">{f.path}</Link>
                  <span className="ml-auto text-xs text-muted">{f.kind} · {f.lines} line{f.lines === 1 ? "" : "s"} changed</span>
                </li>
              ))}
            </ul>
            {c.sample && (
              <div className="flex flex-wrap items-center gap-3 rounded-xl bg-accent-soft px-3 py-2 text-xs">
                <span>Sample change: one harmless line added to <code>{c.sample.function}</code> in <code>{c.sample.path}</code>.</span>
                <button onClick={() => sample.mutate("undo")} disabled={sample.isPending || run.isPending || pick.isPending}
                  className="ml-auto inline-flex items-center gap-1 font-medium text-accent hover:underline"><RotateCcw size={13} aria-hidden /> Undo sample</button>
              </div>
            )}
            {source.length === 0 && <p className="text-xs text-muted">Only tests or other files changed: CodeTwin runs the changed tests and nothing else.</p>}
          </div>
        )}
        {sample.error && <p className="mt-2 text-sm text-bad-ink">{(sample.error as Error).message}</p>}
      </Step>

      <Step n={2} title="Which tests should I run?" done={!!sel}>
        {!sel ? (
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <button onClick={() => pick.mutate()} disabled={pick.isPending || c.files.length === 0}
              className="inline-flex items-center gap-1.5 rounded-lg bg-accent px-4 py-2 font-medium text-white disabled:opacity-50">
              <Sparkles size={15} aria-hidden /> {pick.isPending ? "Thinking…" : "Find the tests my change needs"}
            </button>
            {c.files.length === 0 && <span className="text-muted">Make a change first (step 1).</span>}
            {pick.error && <span className="text-bad-ink">{(pick.error as Error).message}</span>}
          </div>
        ) : (
          <div className="space-y-4">
            <div className={`flex gap-3 rounded-xl border p-4 text-sm ${sel.decision === "proceed" ? "border-good/40 bg-good/10" : "border-warn/40 bg-warn/10"}`}>
              {sel.decision === "proceed" ? <CheckCircle2 className="mt-0.5 shrink-0 text-good" size={18} /> : <ShieldAlert className="mt-0.5 shrink-0 text-warn" size={18} />}
              <div>
                <p className="font-semibold">
                  Run {sel.selected.length} of {sel.total} test files · skip {sel.total - sel.selected.length} ({pct(sel.total ? 1 - sel.selected.length / sel.total : 0)})
                </p>
                <p className="mt-1">
                  {sel.decision === "proceed"
                    ? <>Safe to skip the rest: the <Term k="residual-risk">risk left</Term> is {pct(sel.residual_risk)}, under your <Term k="target">target</Term>.</>
                    : <>CodeTwin was not sure enough to skip by score alone, so it <Term k="abstain">abstained</Term>: it picked every test that runs the code you changed. Still {sel.total - sel.selected.length} test files you do not need to run.</>}
                </p>
                <p className="mt-1 text-xs text-muted">Recorded test time: {sel.seconds_selected.toFixed(2)} s for these vs {sel.seconds_all.toFixed(2)} s for all. {sel.id !== null && <Link href={`/decisions/detail/?id=${sel.id}`} className="text-accent hover:underline">Why these tests?</Link>}</p>
              </div>
            </div>
            <ul className="grid gap-1.5 text-sm sm:grid-cols-2">
              {sel.selected.map((t) => {
                const r = ran?.results.find((x) => x.test === t);
                return (
                  <li key={t} className="flex items-center gap-2 rounded-lg border border-border px-3 py-1.5">
                    {r == null ? <Play size={13} className="text-muted" aria-hidden /> : r.passed ? <CheckCircle2 size={14} className="text-good" aria-label="passed" />
                      : r.passed === false ? <XCircle size={14} className="text-bad" aria-label="failed" /> : <CircleSlash size={14} className="text-muted" aria-label="could not run" />}
                    <code className="truncate">{t}</code>
                  </li>
                );
              })}
            </ul>
            <button onClick={() => pick.mutate()} disabled={run.isPending || pick.isPending} className="text-xs disabled:opacity-50 text-muted hover:text-accent">Ask again after more edits</button>
          </div>
        )}
      </Step>

      <Step n={3} title="Run the tests" done={!!ran && ran.passed}>
        <div className="space-y-4 text-sm">
          <div className="flex flex-wrap items-center gap-3">
            <button onClick={() => sel && run.mutate({ tests: sel.selected, gen: gen.current })} disabled={!sel || run.isPending || sel.selected.length === 0}
              className="inline-flex items-center gap-1.5 rounded-lg bg-accent px-4 py-2 font-medium text-white disabled:opacity-50">
              <Play size={15} aria-hidden /> {run.isPending ? "Running…" : `Run ${sel ? sel.selected.length : ""} selected test file${sel?.selected.length === 1 ? "" : "s"} on this computer`}
            </button>
            {!sel && <span className="text-muted">Get the tests first (step 2).</span>}
            {run.error && <span className="text-bad-ink">{(run.error as Error).message}</span>}
          </div>
          {ran && (
            <div className={`flex gap-3 rounded-xl border p-4 ${ran.passed ? "border-good/40 bg-good/10" : "border-bad/40 bg-bad/10"}`}>
              {ran.passed ? <CheckCircle2 className="shrink-0 text-good" size={18} aria-label="passed" />
                : ran.results.some((r) => r.status === "failed") ? <XCircle className="shrink-0 text-bad" size={18} aria-label="failed" />
                : <Clock className="shrink-0 text-bad" size={18} aria-label={ran.complete ? "timed out" : "not all run"} />}
              <p>
                <b>{ran.passed ? "All selected tests passed." : summary(ran)}</b>{" "}
                Took {ran.seconds.toFixed(1)} s with the project&apos;s own test runner.
                {ran.results.filter((r) => r.status !== "passed").slice(0, 8).map((r) => (
                  <span key={r.test} className="mt-1 block text-xs"><code>{r.test}</code>: {STATUS_LABEL[r.status]}</span>
                ))}
                {ran.full_suite_seconds != null && <span className="text-muted"> (The whole suite took {ran.full_suite_seconds.toFixed(1)} s when recorded; on a suite this small, starting the runner costs more than the tests.)</span>}
              </p>
            </div>
          )}
          <div className="grid gap-3 md:grid-cols-2">
            <div className="rounded-xl border border-border p-3">
              <p className="flex items-center gap-1.5 text-xs font-semibold"><Terminal size={14} aria-hidden /> In your terminal</p>
              <code className="mt-2 block overflow-x-auto whitespace-nowrap rounded-lg bg-card-2 px-2 py-1.5 text-xs">{cmd}</code>
              <button onClick={async () => { try { await navigator.clipboard.writeText(cmd); setCopy("ok"); } catch { setCopy("failed"); } }}
                className="mt-1.5 text-xs text-accent hover:underline">{copy === "ok" ? "Copied" : "Copy"}</button>
              {copy === "failed" && <p className="mt-1 text-xs text-bad-ink">Could not copy: select the command above and copy it by hand.</p>}
            </div>
            <div className="rounded-xl border border-border p-3 text-xs">
              <p className="font-semibold">On GitHub (CI)</p>
              <p className="mt-2 text-muted">Nothing to click: with the CodeTwin GitHub Action, every pull request gets this same selection, runs only those tests, and posts the result as a comment on the pull request.</p>
            </div>
          </div>
        </div>
      </Step>

      {sel && (
        <AiExplain key={`${sel.id ?? "none"}:${sel.selected.join(",")}:${run.submittedAt}:${ran ? "ran" : "not"}`} page="Check my change" label="Explain in plain words"
          question="In plain words for a developer: what did CodeTwin decide for this change, why these tests, and what should I do next? Use only this evidence."
          context={{ changed_files: c.files, decision: sel.decision, residual_risk: sel.residual_risk, selected: sel.selected,
            test_files: sel.total, reasons: sel.reasons, run: ran ? { passed: ran.passed, results: ran.results } : "not run yet" }} />
      )}
    </div>
  );
}
