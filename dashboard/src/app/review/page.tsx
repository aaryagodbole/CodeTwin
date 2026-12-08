"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertOctagon, CheckCircle2, FileCode2, FlaskConical, GitPullRequest, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { Empty, ErrorBox } from "@/components/state";
import { Badge } from "@/components/ui/badge";
import { Card, Stat } from "@/components/ui/card";
import { Info, PageHeader } from "@/components/ui/info";
import { DATA_MODE, post } from "@/lib/api";

type Finding = {
  rule: string; severity: "critical" | "high" | "medium" | "low" | "info"; title: string; message: string;
  source: "evidence" | "linter" | "llm"; path: string | null; start_line: number | null; end_line: number | null;
  evidence: string[]; suggestion: string | null; analyzer: string;
};
type ReviewResult = {
  decision: "proceed" | "abstain"; residual_risk: number; alpha: number | null; blocking: boolean;
  counts: Record<string, number>; selected: string[]; files: { path: string; changed_lines: number; tests: string[]; findings: number }[];
  findings: Finding[]; notes: string[]; changed: Record<string, number>; reasons: string[];
};

const TONE = { critical: "red", high: "red", medium: "amber", low: "accent", info: "gray" } as const;
const ORDER = ["critical", "high", "medium", "low", "info"] as const;
const SOURCE = { evidence: "evidence", linter: "linter", llm: "AI opinion" } as const;

/** Findings arrive as Markdown; show the text without its markup (no HTML is rendered). */
const plain = (s: string) => s.replace(/\*\*|__|`/g, "").replace(/\[([^\]]+)\]\([^)]+\)/g, "$1");

function FindingCard({ f }: { f: Finding }) {
  return (
    <li className="rounded-xl border border-border p-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone={TONE[f.severity]}>{f.severity}</Badge>
        <span className="font-medium">{plain(f.title)}</span>
        <span className="ml-auto text-xs text-muted">{f.rule} · {SOURCE[f.source]}</span>
      </div>
      {f.path && <p className="mt-1 text-xs"><code>{f.path}{f.start_line ? `:${f.start_line}` : ""}{f.end_line && f.end_line !== f.start_line ? `-${f.end_line}` : ""}</code></p>}
      <p className="mt-2 whitespace-pre-line text-sm text-muted">{plain(f.message)}</p>
      {f.evidence.length > 0 && (
        <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-muted">{f.evidence.map((e, i) => <li key={i}>{plain(e)}</li>)}</ul>
      )}
      {f.suggestion && <p className="mt-2 rounded-lg bg-accent-soft px-2.5 py-1.5 text-xs text-accent-ink">Suggestion: {plain(f.suggestion)}</p>}
    </li>
  );
}

export default function Review() {
  const qc = useQueryClient();
  const [base, setBase] = useState("");
  const [llm, setLlm] = useState(false);
  const m = useMutation({
    mutationFn: () => post<ReviewResult>("/review", { base: base.trim() || null, llm }),
    onSuccess: (d) => qc.setQueryData(["review-result"], d),
  });
  // after a failed new request, do not keep showing the previous review as if it were the answer
  const r = m.data ?? (m.isError || m.isPending ? undefined : (qc.getQueryData(["review-result"]) as ReviewResult | undefined));

  return (
    <div className="space-y-6">
      <PageHeader title="Pull request review"
        actions={
          <form className="flex flex-wrap items-center gap-2 text-sm" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
            <input value={base} onChange={(e) => setBase(e.target.value)} placeholder="base (latest recorded)" aria-label="Compare with"
              className="w-44 rounded-lg border border-border bg-card px-2 py-1 font-mono" />
            <label className="flex items-center gap-1.5 text-muted"><input type="checkbox" checked={llm} onChange={(e) => setLlm(e.target.checked)} /> add AI comments</label>
            <button disabled={m.isPending || DATA_MODE !== "live"} className="rounded-lg bg-accent px-3 py-1 font-medium text-white disabled:opacity-50">
              {m.isPending ? "Reviewing…" : "Review my change"}
            </button>
          </form>
        }>
        CodeTwin reviews the current change the way a careful reviewer would, but every comment rests on evidence:
        which tests run it, what risk is left, which other repositories use it, and what it cannot see. The same review is
        posted on GitHub pull requests by the CodeTwin GitHub Action.
      </PageHeader>

      {m.error && <ErrorBox error={m.error} />}
      {!r && !m.isPending && <Empty>Make a change in the repository (or pick a base commit), then press <b>Review my change</b>.</Empty>}

      {r && (
        <>
          <div className={`flex items-start gap-3 rounded-2xl border p-4 ${r.blocking ? "border-bad/40 bg-bad/10" : "border-good/40 bg-good/10"}`}>
            {r.blocking ? <AlertOctagon className="mt-0.5 h-6 w-6 shrink-0 text-bad" aria-hidden /> : <CheckCircle2 className="mt-0.5 h-6 w-6 shrink-0 text-good" aria-hidden />}
            <div>
              <p className="font-semibold">{r.blocking ? "Not ready to merge as is" : "Ready to merge on the evidence"}</p>
              <p className="text-sm text-muted">
                CodeTwin {r.decision === "proceed" ? "proceeds" : "abstains"} with residual risk {(r.residual_risk * 100).toFixed(1)}%
                {r.alpha != null ? ` (target ${(r.alpha * 100).toFixed(0)}%)` : ""}.{" "}
                {r.decision === "abstain" ? "Skipping tests is not safe enough here, so it runs more of them." : "Running only the selected tests is within the target."}
              </p>
            </div>
          </div>

          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label="Files changed" value={Object.keys(r.changed).length} icon={FileCode2} hint={`${Object.values(r.changed).reduce((a, b) => a + b, 0)} changed lines`} />
            <Stat label="Tests selected" value={r.selected.length} icon={FlaskConical} hint="to run for this change" />
            <Stat label="Findings" value={r.findings.length} icon={GitPullRequest} hint={ORDER.filter((s) => r.counts[s]).map((s) => `${r.counts[s]} ${s}`).join(" · ") || "none"} />
            <Stat label={<>Residual risk <Info>Chance that a test which should run for this change is left out. CodeTwin keeps it under the target, or abstains.</Info></>}
              value={`${(r.residual_risk * 100).toFixed(1)}%`} icon={ShieldAlert} hint={r.decision.toUpperCase()} />
          </div>

          <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
            <Card title="Review comments">
              {r.findings.length ? (
                <ul className="space-y-3">
                  {[...r.findings].sort((a, b) => ORDER.indexOf(a.severity) - ORDER.indexOf(b.severity)).map((f, i) => <FindingCard key={`${f.rule}-${i}`} f={f} />)}
                </ul>
              ) : <p className="text-sm text-muted">No findings: the evidence raises nothing for this change.</p>}
            </Card>
            <div className="space-y-4">
              <Card title="Files">
                <ul className="space-y-2 text-sm">
                  {r.files.map((f) => (
                    <li key={f.path}>
                      <code className="break-all">{f.path}</code>
                      <p className="text-xs text-muted">{f.changed_lines} changed lines · {f.tests.length} selected covering tests · {f.findings} findings</p>
                    </li>
                  ))}
                </ul>
              </Card>
              <Card title="Tests to run">
                {r.selected.length ? <ul className="space-y-1 text-xs">{r.selected.map((t) => <li key={t}><code>{t}</code></li>)}</ul>
                  : <p className="text-sm text-muted">None.</p>}
              </Card>
              {r.reasons.length > 0 && (
                <Card title="Why this decision">
                  <ul className="list-disc space-y-1 pl-5 text-xs text-muted">{r.reasons.map((x, i) => <li key={i}>{x}</li>)}</ul>
                </Card>
              )}
              {r.notes.length > 0 && (
                <Card title="Notes">
                  <ul className="list-disc space-y-1 pl-5 text-xs text-muted">{r.notes.map((x, i) => <li key={i}>{x}</li>)}</ul>
                </Card>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
