"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Database, FolderTree, GitCommit, Network, ShieldCheck, Zap } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { DecisionTable } from "@/app/decisions/table";
import { ErrorBox, Loading } from "@/components/state";
import { Card, Stat } from "@/components/ui/card";
import { Donut, fmtPct, RiskGauge } from "@/components/ui/charts";
import { Info } from "@/components/ui/info";
import { Term } from "@/components/ui/term";
import { type ChangeColumn, ChangeColumns } from "@/components/ui/replay-viz";
import { CountUp, DecisionTimeline, ShareLegend, Treemap } from "@/components/ui/viz";
import { skippedShare } from "@/lib/analysis";
import { DATA_MODE, get, type Calibration, type DecisionRow, type Savings, type Summary } from "@/lib/api";

const pct = (x: number | null | undefined) => (x == null ? "–" : fmtPct(x));

type HeatFile = { path: string; lines: number; functions: number; tested_functions: number; tests: number; importers: number };

function median(xs: number[]): number {
  if (!xs.length) return 0;
  const s = [...xs].sort((a, b) => a - b);
  return s.length % 2 ? s[(s.length - 1) / 2] : (s[s.length / 2 - 1] + s[s.length / 2]) / 2;
}

/** The headline: what CodeTwin did on every change with a known outcome, counted up on load. */
function Headline({ rows, suite }: { rows: DecisionRow[]; suite: number }) {
  const known = rows.filter((d) => d.missed != null);
  if (!known.length) return null;
  const proceeded = known.filter((d) => d.decision === "proceed").length;
  const misses = known.filter((d) => d.missed).length;
  const med = median(known.map((d) => d.selected.length));
  const items = [
    { value: known.length, label: <Term k="checked" align="start">real changes checked</Term>, sub: "from the project's own history, each later checked by running every test" },
    { value: (proceeded / known.length) * 100, suffix: "%", label: <Term k="proceed">ran only the tests they needed</Term>, sub: <>the rest <Term k="abstain">abstained</Term>: evidence too weak, so more tests</> },
    { value: med, decimals: med % 1 ? 1 : 0, label: <Term k="selection">median test files selected</Term>, sub: suite ? `out of ${suite} test files in the project` : "per change" },
    { value: misses, label: <Term k="missed" align="end">{misses === 1 ? "needed test missed" : "needed tests missed"}</Term>, sub: `a bug-catching test was skipped in ${((misses / known.length) * 100).toFixed(1)}% of changes` },
  ];
  return (
    <div className="relative z-10 rounded-2xl border border-border bg-card p-5">
      {/* The glow is clipped in its own layer, so the meanings of the underlined words can open outside the box. */}
      <div aria-hidden className="pointer-events-none absolute inset-0 overflow-hidden rounded-2xl">
        <div className="absolute -right-24 -top-24 h-64 w-64 rounded-full bg-accent/20 blur-3xl" />
        <div className="absolute -bottom-24 left-1/3 h-56 w-56 rounded-full bg-good/10 blur-3xl" />
      </div>
      <div className="relative grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
        {items.map((it, i) => (
          <div key={i}>
            <p className="text-4xl font-semibold tracking-tight tabular-nums"><CountUp value={it.value} decimals={it.decimals ?? 0} suffix={it.suffix ?? ""} /></p>
            <p className="mt-1 text-sm font-medium">{it.label}</p>
            <p className="text-xs text-muted">{it.sub}</p>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function Overview() {
  const summary = useQuery({ queryKey: ["summary"], queryFn: () => get<Summary>("/summary") });
  const decisions = useQuery({ queryKey: ["decisions", 10], queryFn: () => get<DecisionRow[]>("/decisions", { limit: "10" }) });
  const calibration = useQuery({ queryKey: ["calibration"], queryFn: () => get<Calibration>("/calibration") });
  const history = useQuery({ queryKey: ["decisions", 1000], queryFn: () => get<DecisionRow[]>("/decisions", { limit: "1000" }) });
  const heat = useQuery({ queryKey: ["heatmap"], queryFn: () => get<{ files: HeatFile[] }>("/heatmap") });
  // What each checked change selected out of the suite it had (live API only; same data as History replay).
  const replay = useQuery({ queryKey: ["replay"], queryFn: () => get<{ actual: ChangeColumn[] }>("/replay"), enabled: DATA_MODE === "live" });
  // Not in cloud mode: the hosted API has no money estimate yet, so the card is left out instead of erroring.
  const money = useQuery({ queryKey: ["savings", "cost"], queryFn: () => get<Savings>("/savings", { cost: "true" }), enabled: DATA_MODE !== "cloud" });
  const router = useRouter();
  if (summary.error) return <ErrorBox error={summary.error} />;
  if (!summary.data) return <Loading />;
  const s = summary.data;
  const rows = decisions.data ?? [];
  // Decision cards wait for their own request: an empty list before it answers is not "no decisions".
  const decisionState = decisions.error ? <ErrorBox error={decisions.error} /> : !decisions.data ? <Loading /> : null;
  const latest = rows[0];
  const proceed = rows.filter((d) => d.decision === "proceed").length;
  const missed = rows.filter((d) => d.missed === true).length;
  const pending = rows.filter((d) => d.missed == null).length;
  const safe = rows.length - missed - pending;
  // Only decisions against the recording whose suite size we know (see skippedShare).
  const shares = rows.map((d) => skippedShare(d, s.test_files, s.recorded_commit)).filter((x): x is number => x != null);
  const avgSkipped = shares.length ? shares.reduce((a, b) => a + b, 0) / shares.length : null;
  const cols = (replay.data?.actual ?? []).filter((c) => c.total > 0);   // changes made before any test file are not drawn
  const replayState = DATA_MODE !== "live" ? null : replay.error ? <ErrorBox error={replay.error} /> : replay.isPending ? <Loading /> : null;
  // The columns draw only changes with a score and an outcome, so a change that edited only tests would vanish
  // from the overview: list those separately (#134).
  const testOnly = (history.data ?? []).filter((d) => d.mode === "no-source-change");
  const ranAll = cols.reduce((a, c) => a + c.ran, 0), suiteAll = cols.reduce((a, c) => a + c.total, 0);
  const rate = calibration.data && calibration.data.labelled ? calibration.data.misses / calibration.data.labelled : null;
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Overview</h1>
        <p className="mt-1 max-w-3xl text-sm text-muted">
          CodeTwin picks the <Term k="selection">tests a code change needs</Term>, tells you the <Term k="residual-risk">risk left</Term> when
          the others are skipped, and <Term k="abstain">says so</Term> when it cannot judge. New here? Hover any underlined word,
          or open <Link href="/help/" className="text-accent hover:underline">Help</Link>.
        </p>
        <p className="mt-1 text-xs text-muted">Project: {s.root} · packages {s.packages.join(", ") || "–"}</p>
      </div>

      {history.data && <Headline rows={history.data} suite={s.test_files} />}

      <div className="grid gap-3 sm:grid-cols-3">
        {[
          { href: "/map/", icon: Network, title: "Dependency graph", text: "See how files and tests connect" },
          { href: "/repository/", icon: FolderTree, title: "Repository analysis", text: "Hubs, untested files, unknowns" },
          { href: "/decisions/", icon: Database, title: "Decisions", text: "Why each change got its tests" },
        ].map(({ href, icon: Icon, title, text }) => (
          <Link key={href} href={href} className="card-shadow group flex items-center gap-3 rounded-2xl border border-border bg-card p-4 transition hover:border-accent">
            <span className="grid h-10 w-10 place-items-center rounded-xl bg-accent-soft text-accent"><Icon size={18} aria-hidden /></span>
            <span className="min-w-0"><span className="block text-sm font-semibold">{title}</span><span className="block truncate text-xs text-muted">{text}</span></span>
            <ArrowRight size={16} className="ml-auto text-muted transition group-hover:translate-x-0.5 group-hover:text-accent" aria-hidden />
          </Link>
        ))}
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Latest residual risk" action={<Info align="end">Risk left: the estimated chance that a test this change affects was skipped. Lower is safer. Above the target ({latest?.alpha != null ? fmtPct(latest.alpha) : "you set"}), CodeTwin abstains and asks for more tests instead of guessing.</Info>}>
          {decisionState ?? (<>
            {/* The target this decision was made with (its recorded alpha), not today's configuration. */}
            <RiskGauge value={latest ? (latest.residual_risk ?? null) : null} target={latest ? latest.alpha : null} />
            <p className="mt-1 text-center text-xs text-muted">
              {latest ? `Decision #${latest.id} · ${latest.decision}` : "No decision yet"}
            </p>
            {latest?.decision === "abstain" && (() => {
              // The gauge shows the risk after the broader run; say what the first estimate was and why it abstained.
              const why = latest.reasons.find((r) => /residual risk .*> target|no coverage|static evidence/.test(r)) ?? latest.reasons[0];
              return why ? <p className="mt-2 rounded-lg bg-warn/10 px-2.5 py-1.5 text-center text-xs text-warn-ink">Abstained: {why}</p> : null;
            })()}
          </>)}
        </Card>
        <div className="grid gap-4 sm:grid-cols-2 lg:col-span-2">
          <Stat label={<Term k="miss-rate" align="start">Observed miss rate</Term>} value={calibration.error ? "error" : pct(rate)}
            hint={calibration.error ? "could not load calibration"
              : `${calibration.data?.misses ?? 0} of ${calibration.data?.labelled ?? 0} checked changes missed a needed test · target ${pct(s.alpha)}`} icon={ShieldCheck} />
          <Stat label="Decisions" value={s.decisions}
            hint={`${s.labelled_decisions} checked against the whole suite; the rest had no test evidence to check`} icon={Database} />
          <Stat label={<Term k="recorded-commit" align="start">Recorded commit</Term>} value={<code className="text-xl">{s.recorded_commit?.slice(0, 8) ?? "none"}</code>}
            hint={`${s.test_files} test files`} icon={GitCommit} />
          {suiteAll ? (
            <Stat label={<>Test runs saved <Info>Over every checked change: test files CodeTwin left out, out of the candidate test files it considered at each change (a test that was renamed can count twice). History replay shows it change by change.</Info></>}
              value={`${Math.round((1 - ranAll / suiteAll) * 100)}%`} hint={`${suiteAll - ranAll} of ${suiteAll} candidate test-file runs skipped`} icon={Zap} />
          ) : (
            <Stat label={<>Test files skipped <Info>Average share of test files left out of a run, over the latest decisions made against the current recording. An estimate of effort saved; it assumes similar test durations.</Info></>}
              value={decisions.error ? "error" : !decisions.data ? "…" : avgSkipped == null ? "–" : `${(avgSkipped * 100).toFixed(0)}%`}
              hint={s.suite_seconds == null ? "estimate" : `full suite takes ${s.suite_seconds.toFixed(1)}s`} icon={Zap} />
          )}
        </div>
      </div>

      {cols.length > 0 ? (
        <Card title="Every checked change, oldest to newest"
          action={<Info align="end">One column per change that was later checked against the whole test suite. The full column is every test file that existed then; the coloured part is what CodeTwin selected. Changes made before the project had any test file are not drawn. Click a column to open the decision.</Info>}>
          <ChangeColumns points={cols} onOpen={(id) => router.push(`/decisions/detail/?id=${id}`)} />
        </Card>
      ) : replayState ? replayState : history.data && history.data.some((d) => d.missed != null) && (
        <Card title="Every change, oldest to newest"
          action={<Info align="end">One dot per change with a known outcome. Height: test files CodeTwin ran. A low dot that never turns red is the point: few tests, nothing needed was skipped.</Info>}>
          <DecisionTimeline
            points={[...history.data].reverse().filter((d) => d.missed != null)
              .map((d) => ({ id: d.id, tests: d.selected.length, decision: d.decision, missed: d.missed, risk: d.residual_risk }))}
            onOpen={(id) => router.push(`/decisions/detail/?id=${id}`)} />
        </Card>
      )}

      {testOnly.length > 0 && (
        <Card title="Changes that edited only tests"
          action={<span className="inline-flex items-center gap-3">
            <Info align="end">{`${testOnly.length} of the last ${history.data?.length ?? 0} ${(history.data?.length ?? 0) === 1 ? "decision" : "decisions"} had no source change. Those are not drawn in the change columns: only the added or changed tests ran, so there is no score to compare. The latest ${Math.min(5, testOnly.length)} ${Math.min(5, testOnly.length) === 1 ? "is" : "are"} listed; the Decisions page lists the latest 500.`}</Info>
            <Link href="/decisions/" className="inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline">All decisions <ArrowRight size={13} /></Link>
          </span>}>
          <DecisionTable rows={testOnly.slice(0, 5)} />
        </Card>
      )}

      {/* A bad [cost] table answers 400: say why instead of dropping the card. The query is off in cloud mode. */}
      {money.error && (
        <Card title="Estimated CI money saved"><ErrorBox error={money.error} title={<>
          <strong>Could not estimate the cost.</strong> Check the <code>[cost]</code> table in <code>.codetwin.toml</code> (docs/cost.md).
        </>} /></Card>
      )}

      {!money.error && money.data?.cost && money.data.decisions > 0 && (() => {
        const c = money.data.cost;
        const usd = (x: number) => `${x.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${c.currency}`;
        return (
          <Card title="Estimated CI money saved"
            action={<Info align="end">{`An estimate, not a bill: saved test minutes priced at one runner type's rate. Shown with the miss rate, because skipped tests are only worth the money if they were not needed. Set [cost] in .codetwin.toml to change the runner or price (docs/cost.md).`}</Info>}>
            <div className="grid gap-4 sm:grid-cols-3">
              <div><div className="text-xs text-muted">So far ({money.data.decisions} decisions)</div><div className="text-2xl font-semibold">{usd(c.saved_total)}</div></div>
              <div><div className="text-xs text-muted">Per month</div><div className="text-2xl font-semibold">{c.saved_per_month == null ? "–" : `≈ ${usd(c.saved_per_month)}`}</div>
                <div className="text-xs text-muted">{c.saved_per_week == null ? "too few days to scale" : `≈ ${usd(c.saved_per_week)} per week`}</div></div>
              <div><div className="text-xs text-muted">Observed miss rate</div><div className="text-2xl font-semibold">{c.labelled ? fmtPct(c.missed / c.labelled) : "–"}</div>
                <div className="text-xs text-muted">{c.missed} of {c.labelled} checked changes missed a needed test</div></div>
            </div>
            <ul className="mt-3 list-disc space-y-0.5 pl-5 text-xs text-muted">{c.assumptions.map((a) => <li key={a}>Assumes {a}</li>)}</ul>
          </Card>
        );
      })()}

      {heat.data && heat.data.files.length > 0 && (
        <Card title="Code health map"
          action={<Link href="/files/" className="inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline">Open explorer <ArrowRight size={13} /></Link>}>
          <Treemap
            items={heat.data.files.map((f) => ({
              id: f.path, label: f.path.split("/").at(-1) ?? f.path, value: f.lines,
              share: f.functions ? f.tested_functions / f.functions : null,
              detail: [
                f.functions ? `${f.tested_functions}/${f.functions} functions run by tests` : "no functions",
                `${f.lines} lines · ${f.tests} test file${f.tests === 1 ? "" : "s"} · used by ${f.importers}`,
              ],
            }))}
            onOpen={(p) => router.push(`/files/?path=${encodeURIComponent(p)}`)} />
          <div className="mt-3"><ShareLegend /></div>
        </Card>
      )}

      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Recent outcomes">
          {decisionState ?? (<>
            <Donut parts={[
              { label: "Safe", value: safe, color: "var(--good)" },
              { label: "Missed", value: missed, color: "var(--bad)" },
              { label: "Pending", value: pending, color: "var(--muted)" },
            ]} />
            <p className="mt-4 text-xs text-muted">{proceed} of the last {rows.length} decisions proceeded; the rest abstained and recommended a broader selection.</p>
          </>)}
        </Card>
        <Card title="Latest decisions" className="lg:col-span-2"
          action={<Link href="/decisions/" className="inline-flex items-center gap-1 text-xs font-medium text-accent hover:underline">All decisions <ArrowRight size={13} /></Link>}>
          {decisions.error ? <ErrorBox error={decisions.error} /> : decisions.data ? <DecisionTable rows={rows} /> : <Loading />}
        </Card>
      </div>
    </div>
  );
}
