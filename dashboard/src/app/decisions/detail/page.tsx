"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, CheckCircle2, ShieldAlert } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { AiExplain } from "@/components/ai-explain";
import { Empty, ErrorBox, Loading } from "@/components/state";
import { TrustCard } from "@/components/trust-card";
import { Badge } from "@/components/ui/badge";
import { Card, Stat } from "@/components/ui/card";
import { fmtPct, RiskGauge } from "@/components/ui/charts";
import { Info, PageHeader } from "@/components/ui/info";
import { Term } from "@/components/ui/term";
import { DATA_MODE, get, trustOf, type DecisionDetail, type DecisionRow, type Summary } from "@/lib/api";
import { skippedShare } from "@/lib/analysis";

function Detail() {
  const id = Number(useSearchParams().get("id"));
  const qc = useQueryClient();
  // Live: ask the API for this one decision, so an old one is found however many came after it. The demo snapshot
  // has no per-decision files, so it looks the decision up in its (complete) list.
  const one = useQuery({
    queryKey: ["decision", id, DATA_MODE],
    queryFn: async (): Promise<DecisionRow | null> => {
      if (DATA_MODE === "demo") {
        // Same query key as the decisions page, so the list is downloaded once and shared.
        const rows = await qc.fetchQuery({ queryKey: ["decisions", 500],
          queryFn: () => get<DecisionRow[]>("/decisions", { limit: "500" }) });
        return rows.find((r) => r.id === id) ?? null;
      }
      try {
        return await get<DecisionRow>(`/decisions/${id}`);
      } catch (e) {
        if (e instanceof Error && e.message.startsWith("404")) return null;
        throw e;
      }
    },
    enabled: Number.isInteger(id) && id > 0,
  });
  const summary = useQuery({ queryKey: ["summary"], queryFn: () => get<Summary>("/summary") });
  if (one.error) return <ErrorBox error={one.error} />;
  if (one.isPending && Number.isInteger(id) && id > 0) return <Loading />;
  const d = one.data;
  if (!d) return <Empty>No decision with that number. <Link href="/decisions/" className="text-accent underline">Back to all decisions</Link></Empty>;
  // Candidates scored for this change: the suite as it was at the decision's base, not today's.
  const scores = (d as Partial<DecisionDetail>).scores ?? {};      // the demo list has no scores
  const candidates = Object.keys(scores).length;
  const total = candidates || (summary.data?.test_files ?? 0);
  const skip = candidates ? Math.min(1, Math.max(0, 1 - d.selected.length / candidates)) : skippedShare(d, total, summary.data?.recorded_commit);
  const abstain = d.decision === "abstain";
  const trust = trustOf(d);
  return (
    <div className="space-y-6">
      <Link href="/decisions/" className="inline-flex items-center gap-1 text-sm text-muted hover:text-foreground"><ArrowLeft size={14} /> All decisions</Link>
      <PageHeader title={`Decision #${d.id}`} actions={<Term k={abstain ? "abstain" : "proceed"} align="end"><Badge tone={abstain ? "amber" : "green"}>{d.decision}</Badge></Term>}>
        {new Date(d.recorded * 1000).toLocaleString()} · base commit <code>{d.base.slice(0, 10)}</code> · mode {d.mode}
      </PageHeader>

      <div className={`flex gap-3 rounded-2xl border p-4 text-sm ${abstain ? "border-warn/40 bg-warn/10" : "border-good/40 bg-good/10"}`}>
        {abstain ? <ShieldAlert className="mt-0.5 shrink-0 text-warn" size={18} /> : <CheckCircle2 className="mt-0.5 shrink-0 text-good" size={18} />}
        <p>
          {abstain
            ? "The evidence was too weak to skip tests safely, so CodeTwin asked for a broader run instead of guessing."
            : "The risk of skipping the other tests stayed under the target, so only the selected tests need to run."}
        </p>
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Residual risk">
          <RiskGauge value={d.residual_risk ?? null} target={d.alpha} />
          <p className="mt-2 text-center text-xs text-muted"><Term k="residual-risk">Residual risk</Term>: chance a skipped test mattered. <Term k="target">Target</Term>: the most risk accepted.</p>
        </Card>
        <div className="grid gap-4 sm:grid-cols-2 lg:col-span-2">
          <Stat label={<Term k="selection" align="start">Tests to run</Term>} value={d.selected.length}
            hint={candidates ? `of ${candidates} test files at that commit` : total && d.base === summary.data?.recorded_commit ? `of ${total} test files` : undefined} />
          <Stat label={<>Tests skipped <Info>Share of test files left out. An estimate of effort saved, not of time (it assumes similar test durations).</Info></>}
            value={summary.error && !candidates ? "error" : skip == null ? "–" : `${(skip * 100).toFixed(0)}%`}
            hint={summary.error && !candidates ? "could not load the test count" : "share of test files; time saved can differ"} />
          <Stat label={<Term k="missed" align="start">Outcome</Term>} value={d.missed == null ? "pending" : d.missed ? "missed" : "safe"}
            hint={d.missed == null ? "not labelled yet: known after a full test run of this change" : "from the later full run"} />
          <Stat label={<Term k="cutoff" align="end">Cut-off score</Term>} value={d.threshold == null ? "–" : d.threshold.toFixed(2)} hint={d.alpha == null ? undefined : `target miss rate ${fmtPct(d.alpha)}`} />
        </div>
      </div>

      {trust && <TrustCard trust={trust} />}

      <AiExplain key={d.id} page={`Decision #${d.id} (${d.decision})`}
        question="Explain in plain words why CodeTwin made this decision for this change: why these tests, what the residual risk means here, and why it proceeded or abstained. Then suggest what the developer should do next. Use only this evidence."
        context={{ decision: d.decision, residual_risk: d.residual_risk, target: d.alpha, threshold: d.threshold,
          outcome: d.missed == null ? "not labelled yet" : d.missed ? "missed a needed test" : "no needed test missed",
          reasons: d.reasons, selected: d.selected, test_files_at_commit: candidates || null,
          top_scores: Object.entries(scores).filter(([, v]) => v != null).sort((a, b) => (b[1] as number) - (a[1] as number)).slice(0, 10) }}
        label="Explain this decision" />

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Why CodeTwin decided this">
          <ul className="list-disc space-y-2 pl-5 text-sm">{d.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
        </Card>
        <Card title={`Tests selected (${d.selected.length})`}>
          <ul className="divide-y divide-border text-sm">
            {d.selected.map((t) => <li key={t} className="py-2"><code>{t}</code></li>)}
          </ul>
        </Card>
      </div>
    </div>
  );
}

export default function DecisionDetailPage() {
  return <Suspense fallback={<Loading />}><Detail /></Suspense>;
}
