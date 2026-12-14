"use client";

import { useQuery } from "@tanstack/react-query";
import { Clock, GitCommit, ShieldCheck, Zap } from "lucide-react";
import { useState } from "react";
import { Empty, ErrorBox, Loading } from "@/components/state";
import { Card, Stat } from "@/components/ui/card";
import { Info, PageHeader } from "@/components/ui/info";
import { Term } from "@/components/ui/term";
import { type CurvePoint, SavingsChart, TradeoffChart } from "@/components/ui/replay-viz";
import { CountUp } from "@/components/ui/viz";
import { get } from "@/lib/api";

type Actual = { id: number; verdict: "proceed" | "abstain"; missed: boolean; ran: number; total: number; ran_seconds: number; total_seconds: number };
type Replay = { alpha: number; actual: Actual[]; curve: (CurvePoint & { seconds_share: number | null })[] };

const pct = (x: number) => `${Math.round(x * 100)}%`;

export default function HistoryReplay() {
  const q = useQuery({ queryKey: ["replay"], queryFn: () => get<Replay>("/replay") });
  const [picked, setPicked] = useState<number | null>(null);
  if (q.error) return <ErrorBox error={q.error} />;
  if (!q.data) return <Loading />;
  const { actual, curve, alpha } = q.data;
  const header = (
    <PageHeader title="History replay">
      Every past change CodeTwin decided on and later checked against the whole test suite. How many test runs did it
      save, did it ever skip a test that was needed, and what would a stricter or looser risk target have done?
    </PageHeader>
  );
  if (!actual.length) {
    return <div className="space-y-6">{header}<Empty>No checked changes yet. Run <code>codetwin select</code> then <code>codetwin learn</code> on a few changes.</Empty></div>;
  }

  const ran = actual.reduce((s, a) => s + a.ran, 0), total = actual.reduce((s, a) => s + a.total, 0);
  const secRan = actual.reduce((s, a) => s + a.ran_seconds, 0), secAll = actual.reduce((s, a) => s + a.total_seconds, 0);
  const misses = actual.filter((a) => a.missed).length;
  const sel = picked ?? curve.reduce((b, c) => (Math.abs(c.alpha - alpha) < Math.abs(b.alpha - alpha) ? c : b), curve[0]).alpha;
  const cur = curve.find((c) => c.alpha === sel)!;
  const idx = curve.indexOf(cur);

  return (
    <div className="space-y-6">
      {header}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Changes checked" value={<CountUp value={actual.length} />} icon={GitCommit} hint="real commits, oldest to newest" />
        <Stat label="Test runs saved" value={total ? <CountUp value={Math.round((1 - ran / total) * 100)} suffix="%" /> : "–"} icon={Zap}
          hint={total ? `${total - ran} of ${total} test-file runs skipped` : "no scored tests recorded"} />
        <Stat label="Test time saved" value={secAll ? `${pct(1 - secRan / secAll)}` : "–"} icon={Clock}
          hint={secAll ? `${secRan.toFixed(1)} s instead of ${secAll.toFixed(1)} s` : "no timings recorded"} />
        <Stat label={<Term k="missed" align="end">Needed tests missed</Term>} value={<CountUp value={misses} />} icon={ShieldCheck}
          hint={`in ${actual.length} changes, checked by running everything`} />
      </div>

      <Card title="Test runs saved, change by change"
        action={<Info>After each change CodeTwin later ran the whole suite (<code>codetwin learn</code>) to check
          whether it skipped a test the change affected. The dashed line is what running everything every time costs;
          the blue line is what CodeTwin really ran, abstains included.</Info>}>
        <SavingsChart points={actual} />
      </Card>

      <Card title="What if you pick a different risk target?"
        action={<Info align="end">The risk target is the share of changes you accept missing a needed test. The
          stored scores and outcomes of every change are replayed in order under each target, exactly as <code>select
          </code> computes its threshold. Two safety parts are left out on purpose so the trade-off is visible: the
          abstain fallback and the adaptive level. That is why a dot can miss tests while the real run (green) missed none.</Info>}>
        <div className="grid gap-6 lg:grid-cols-[1fr_280px]">
          <TradeoffChart curve={curve} selected={sel} onPick={setPicked}
            actual={total ? { run_share: ran / total, miss_rate: misses / actual.length } : null} />
          <div className="space-y-4">
            <div className="block text-sm">
              <span className="text-muted"><Term k="target" align="start">Risk target</Term></span>
              <label htmlFor="risk-target" className="sr-only">Risk target</label>
              <div className="mt-1 text-3xl font-semibold tracking-tight">{pct(sel)}</div>
              <input id="risk-target" type="range" min={0} max={curve.length - 1} step={1} value={idx} aria-label="Risk target"
                onChange={(e) => setPicked(curve[Number(e.target.value)].alpha)} className="mt-2 w-full accent-[var(--accent)]" />
              <div className="flex justify-between text-xs text-muted"><span>stricter</span><span>looser</span></div>
            </div>
            <dl className="space-y-2 text-sm">
              <div className="flex justify-between"><dt className="text-muted">Test files run</dt><dd className="font-medium">{pct(cur.run_share)}</dd></div>
              {cur.seconds_share != null && <div className="flex justify-between"><dt className="text-muted">Test time</dt><dd className="font-medium">{pct(cur.seconds_share)}</dd></div>}
              <div className="flex justify-between"><dt className="text-muted">Changes that missed a test</dt>
                <dd className={`font-medium ${cur.miss_rate > sel ? "text-bad-ink" : ""}`}>{cur.misses} of {cur.changes} ({pct(cur.miss_rate)})</dd></div>
            </dl>
            <p className="text-xs text-muted">
              {cur.miss_rate <= sel ? "Stayed within the target." : "Above the target with the threshold alone. The real pipeline also abstains when a change's estimated risk is above the project target, so some of these would have run more tests."}
              {" "}Your project&apos;s target is {pct(alpha)}. With very strict targets the first changes have too little history
              to calibrate, so a fixed threshold is used until there is.
            </p>
          </div>
        </div>
      </Card>
    </div>
  );
}
