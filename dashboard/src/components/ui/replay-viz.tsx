"use client";

// Charts for the history replay and hotspots pages. Plain SVG, one axis each, hover tooltips, colours from globals.css.
import { useState } from "react";
import { onPress } from "./viz";

const pct = (x: number) => `${Math.round(x * 100)}%`;

/* ------------------------------------------------------------------------------------------- savings */

export type SavingsPoint = { id: number; ran: number; total: number; missed: boolean };

/** Cumulative test-file runs, oldest change first: the full suite against what CodeTwin ran. The gap is the saving. */
export function SavingsChart({ points }: { points: SavingsPoint[] }) {
  const W = 1000, H = 240, L = 46, B = 24, T = 12, R = 12;
  const cum = points.reduce<{ all: number; ran: number }[]>((acc, p) => {
    const last = acc[acc.length - 1] ?? { all: 0, ran: 0 };
    acc.push({ all: last.all + p.total, ran: last.ran + p.ran });
    return acc;
  }, []);
  const maxY = Math.max(1, cum[cum.length - 1]?.all ?? 1);
  const x = (i: number) => L + (cum.length <= 1 ? 0 : (i / (cum.length - 1)) * (W - L - R));
  const y = (v: number) => T + (1 - v / maxY) * (H - T - B);
  const line = (k: "all" | "ran") => cum.map((c, i) => `${i ? "L" : "M"}${x(i)},${y(c[k])}`).join(" ");
  const gap = `${line("all")} ${[...cum].reverse().map((c, j) => `L${x(cum.length - 1 - j)},${y(c.ran)}`).join(" ")} Z`;
  const [hover, setHover] = useState<number | null>(null);
  const h = hover != null ? cum[hover] : null;
  const ticks = Array.from(new Set([0, Math.round(maxY / 2), maxY]));      // no repeated tick when maxY is 1
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img"
        aria-label="Test files run so far: whole suite every time versus CodeTwin's selection" onMouseLeave={() => setHover(null)}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke="var(--border)" />
            <text x={L - 8} y={y(t) + 4} fontSize={11} textAnchor="end" fill="var(--muted)">{t}</text>
          </g>
        ))}
        <path d={gap} fill="var(--good)" opacity={0.14} />
        <path d={line("all")} fill="none" stroke="var(--muted)" strokeWidth={2} strokeDasharray="5 4" />
        <path d={line("ran")} fill="none" stroke="var(--accent)" strokeWidth={2} />
        {hover != null && h && (
          <>
            <line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} stroke="var(--muted)" strokeDasharray="3 3" />
            <circle cx={x(hover)} cy={y(h.all)} r={4.5} fill="var(--muted)" stroke="var(--card)" strokeWidth={2} />
            <circle cx={x(hover)} cy={y(h.ran)} r={4.5} fill="var(--accent)" stroke="var(--card)" strokeWidth={2} />
          </>
        )}
        <text x={L} y={H - 4} fontSize={11} fill="var(--muted)">oldest change</text>
        <text x={W - R} y={H - 4} fontSize={11} fill="var(--muted)" textAnchor="end">newest</text>
        {cum.map((_, i) => (
          <rect key={i} x={x(i) - (W - L - R) / Math.max(cum.length, 1) / 2} y={T} height={H - T - B}
            width={(W - L - R) / Math.max(cum.length, 1)} fill="transparent" onMouseEnter={() => setHover(i)} />
        ))}
      </svg>
      {h && hover != null && (
        <div className="pointer-events-none absolute top-2 z-10 rounded-xl border border-border bg-card px-3 py-2 text-xs shadow-xl"
          style={{ left: `min(calc(${(x(hover) / W) * 100}% + 12px), calc(100% - 210px))` }}>
          <p className="font-semibold">After {hover + 1} change{hover ? "s" : ""}</p>
          <p className="text-muted">whole suite every time: {h.all} test-file runs</p>
          <p className="text-muted">CodeTwin ran: {h.ran}</p>
          <p className="text-good-ink">saved: {h.all - h.ran} ({pct(1 - h.ran / Math.max(h.all, 1))})</p>
        </div>
      )}
      <div className="mt-2 flex flex-wrap gap-4 text-xs text-muted">
        <span className="inline-flex items-center gap-1.5"><span className="w-4 border-t-2 border-dashed border-muted" />run the whole suite every time</span>
        <span className="inline-flex items-center gap-1.5"><span className="w-4 border-t-2 border-accent" />what CodeTwin ran</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-4 rounded-sm bg-good/20" />test runs saved</span>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------------------------------- trade-off */

export type CurvePoint = { alpha: number; run_share: number; miss_rate: number; misses: number; changes: number };

/** Each risk target replayed: share of tests run (x) against share of changes that missed a needed test (y). */
export function TradeoffChart({ curve, selected, actual, onPick }: {
  curve: CurvePoint[]; selected: number; actual: { run_share: number; miss_rate: number } | null; onPick: (alpha: number) => void;
}) {
  const W = 560, H = 300, L = 46, B = 40, T = 12, R = 16;
  const maxY = Math.ceil(Math.max(0.1, actual?.miss_rate ?? 0, ...curve.map((c) => c.miss_rate)) * 1.1 * 10) / 10;   // round up to 10%
  const x = (v: number) => L + v * (W - L - R);
  const y = (v: number) => T + (1 - v / maxY) * (H - T - B);
  const sorted = [...curve].sort((a, b) => a.run_share - b.run_share);
  const path = sorted.map((c, i) => `${i ? "L" : "M"}${x(c.run_share)},${y(c.miss_rate)}`).join(" ");
  const [hover, setHover] = useState<number | null>(null);
  const yt = [0, maxY / 2, maxY];
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label="Tests run versus changes that missed a needed test, per risk target">
        {yt.map((t) => (
          <g key={t}>
            <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke="var(--border)" />
            <text x={L - 8} y={y(t) + 4} fontSize={11} textAnchor="end" fill="var(--muted)">{pct(t)}</text>
          </g>
        ))}
        {[0, 0.25, 0.5, 0.75, 1].map((t) => (
          <text key={t} x={x(t)} y={H - B + 16} fontSize={11} textAnchor="middle" fill="var(--muted)">{pct(t)}</text>
        ))}
        <text x={(L + W - R) / 2} y={H - 4} fontSize={11} textAnchor="middle" fill="var(--muted)">share of test files run</text>
        <text x={12} y={(T + H - B) / 2} fontSize={11} textAnchor="middle" fill="var(--muted)"
          transform={`rotate(-90 12 ${(T + H - B) / 2})`}>changes that missed a test</text>
        <path d={path} fill="none" stroke="var(--accent)" strokeWidth={2} />
        {/* the whole suite: every test, nothing missed */}
        <circle cx={x(1)} cy={y(0)} r={6} fill="var(--muted)" stroke="var(--card)" strokeWidth={2} />
        <text x={x(1) - 10} y={y(0) - 10} fontSize={11} textAnchor="end" fill="var(--muted)">whole suite</text>
        {/* what really happened, with the abstain safety net */}
        {actual && (
          <>
            <rect x={x(actual.run_share) - 6} y={y(actual.miss_rate) - 6} width={12} height={12} rx={2} fill="var(--good)"
              stroke="var(--card)" strokeWidth={2} transform={`rotate(45 ${x(actual.run_share)} ${y(actual.miss_rate)})`} />
            <text x={x(actual.run_share) + 12} y={y(actual.miss_rate) - 8} fontSize={11} fill="var(--good-ink)">what really ran</text>
          </>
        )}
        {curve.map((c, i) => {
          const on = c.alpha === selected;
          return (
            <g key={c.alpha} className="cursor-pointer outline-none" onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}
              onClick={() => onPick(c.alpha)} tabIndex={0} role="button" onFocus={() => setHover(i)} onBlur={() => setHover(null)}
              onKeyDown={onPress(() => onPick(c.alpha))}
              aria-label={`Risk target ${pct(c.alpha)}: runs ${pct(c.run_share)} of test files, ${c.misses} of ${c.changes} changes missed a test`}>
              <circle cx={x(c.run_share)} cy={y(c.miss_rate)} r={14} fill="transparent" />
              <circle cx={x(c.run_share)} cy={y(c.miss_rate)} r={on ? 8 : 5} fill="var(--accent)" stroke="var(--card)" strokeWidth={2} />
              {on && <circle cx={x(c.run_share)} cy={y(c.miss_rate)} r={12} fill="none" stroke="var(--accent)" strokeWidth={1.5} />}
            </g>
          );
        })}
      </svg>
      {hover != null && (
        <div className="pointer-events-none absolute z-10 rounded-xl border border-border bg-card px-3 py-2 text-xs shadow-xl"
          style={{ left: `min(calc(${(x(curve[hover].run_share) / W) * 100}% + 12px), calc(100% - 200px))`, top: 8 }}>
          <p className="font-semibold">Risk target {pct(curve[hover].alpha)}</p>
          <p className="text-muted">runs {pct(curve[hover].run_share)} of test files</p>
          <p className="text-muted">{curve[hover].misses} of {curve[hover].changes} changes missed a test</p>
        </div>
      )}
      <div className="mt-2 flex flex-wrap gap-4 text-xs text-muted">
        <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-accent" />threshold only, per risk target</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rotate-45 rounded-[2px] bg-good" />what really ran (with abstain)</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-muted" />whole suite</span>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------------------------------- hotspots */

export type Hotspot = { path: string; label: string; changes: number; untested: number; lines: number; functions: number; tested: number };

/** Files by how often they changed (x, square-root scale) and share of their functions no test runs (y); size = lines. */
export function HotspotChart({ items, onOpen }: { items: Hotspot[]; onOpen?: (path: string) => void }) {
  const W = 1000, H = 380, L = 64, B = 40, T = 16, R = 24, PAD = 28;   // PAD: room for the biggest bubble
  const maxX = Math.max(1, ...items.map((i) => i.changes));
  const maxLines = Math.max(1, ...items.map((i) => i.lines));
  // vertical range: up to the worst file (at least 25%), so a well-tested project still shows its differences
  const maxY = Math.min(1, Math.max(0.25, Math.ceil(Math.max(...items.map((i) => i.untested)) * 1.2 * 4) / 4));
  const x = (v: number) => L + PAD + Math.sqrt(v / maxX) * (W - L - R - 2 * PAD);
  const y = (v: number) => T + PAD + (1 - v / maxY) * (H - T - B - 2 * PAD);
  const r = (lines: number) => 5 + Math.sqrt(lines / maxLines) * 22;
  const [hover, setHover] = useState<string | null>(null);
  const h = items.find((i) => i.path === hover);
  const xt = [0, Math.round(maxX / 4), maxX].filter((v, i, a) => a.indexOf(v) === i);
  const mid = x(maxX / 4);
  // biggest last so small bubbles stay on top and clickable
  const order = [...items].sort((a, b) => b.lines - a.lines);
  // name the three busiest files and every file with untested functions; move a label up while it would overlap
  const named = [...items].sort((a, b) => b.changes - a.changes).filter((i, k) => k < 3 || i.untested > 0).slice(0, 8);
  const labels: { path: string; label: string; x: number; y: number; anchor: "middle" | "end" }[] = [];
  for (const i of named) {
    const cx = x(i.changes), near = cx > W - R - 90;
    let ly = y(i.untested) - r(i.lines) - 5;
    const w = i.label.length * 6.5, left = near ? cx - w : cx - w / 2;
    while (labels.some((l) => Math.abs(l.y - ly) < 13 && left < (l.anchor === "end" ? l.x : l.x + l.label.length * 3.25) &&
      left + w > (l.anchor === "end" ? l.x - l.label.length * 6.5 : l.x - l.label.length * 3.25))) ly -= 14;
    labels.push({ path: i.path, label: i.label, x: near ? cx + r(i.lines) : cx, y: ly, anchor: near ? "end" : "middle" });
  }
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label="Files by how often they changed and how much of them no test runs">
        <rect x={mid} y={y(maxY)} width={W - R - mid} height={y(maxY / 2) - y(maxY)} fill="var(--bad)" opacity={0.06} />
        <text x={W - R - 8} y={y(maxY) + 16} fontSize={11} textAnchor="end" fill="var(--bad-ink)">changes often, mostly untested: test here first</text>
        {[0, maxY / 2, maxY].map((t) => (
          <g key={t}>
            <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke="var(--border)" />
            <text x={L - 8} y={y(t) + 4} fontSize={11} textAnchor="end" fill="var(--muted)">{`${Number((t * 100).toFixed(1))}%`}</text>
          </g>
        ))}
        {xt.map((t) => <text key={t} x={x(t)} y={H - B + 16} fontSize={11} textAnchor="middle" fill="var(--muted)">{t}</text>)}
        <text x={(L + W - R) / 2} y={H - 4} fontSize={11} textAnchor="middle" fill="var(--muted)">commits that changed the file</text>
        <text x={12} y={(T + H - B) / 2} fontSize={11} textAnchor="middle" fill="var(--muted)"
          transform={`rotate(-90 12 ${(T + H - B) / 2})`}>functions no test runs</text>
        {order.map((i) => (
          <circle key={i.path} cx={x(i.changes)} cy={y(i.untested)} r={r(i.lines)} className="cursor-pointer"
            fill={i.untested >= 0.5 ? "var(--bad)" : i.untested > 0 ? "var(--warn)" : "var(--accent)"}
            fillOpacity={hover === i.path ? 0.9 : 0.55} stroke="var(--card)" strokeWidth={2}
            onMouseEnter={() => setHover(i.path)} onMouseLeave={() => setHover(null)} onClick={() => onOpen?.(i.path)}
            tabIndex={0} role="button" onFocus={() => setHover(i.path)} onBlur={() => setHover(null)}
            onKeyDown={onPress(() => onOpen?.(i.path))}
            aria-label={`${i.path}: changed in ${i.changes} commits, ${i.functions - i.tested} of ${i.functions} functions untested. Open file`} />
        ))}
        {labels.map((l) => (
          <text key={l.path} x={l.x} y={l.y} fontSize={11} textAnchor={l.anchor}
            fill="var(--muted-ink)" className="pointer-events-none">{l.label}</text>
        ))}
      </svg>
      {h && (
        <div className="pointer-events-none absolute z-10 rounded-xl border border-border bg-card px-3 py-2 text-xs shadow-xl"
          style={{ left: `min(calc(${(x(h.changes) / W) * 100}% + 16px), calc(100% - 230px))`, top: `${(y(h.untested) / H) * 100}%` }}>
          <p className="font-mono font-semibold">{h.path}</p>
          <p className="text-muted">changed in {h.changes} commit{h.changes === 1 ? "" : "s"}</p>
          <p className="text-muted">{h.functions - h.tested} of {h.functions} functions run by no test</p>
          <p className="text-muted">{h.lines} lines · click to open</p>
        </div>
      )}
      <div className="mt-2 flex flex-wrap gap-4 text-xs text-muted">
        <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-accent/60" />every function run by a test</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-warn/60" />some functions untested</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full bg-bad/60" />half or more untested</span>
        <span>bubble size = lines of code</span>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------------------------------- changes as columns */

export type ChangeColumn = { id: number; ran: number; total: number; verdict: "proceed" | "abstain"; missed: boolean };

/** One column per change, oldest left. The full column is every test file that existed; the coloured part is what
 *  CodeTwin selected (blue: proceeded, amber: abstained and selected more). A red cap marks a missed needed test. */
export function ChangeColumns({ points, onOpen }: { points: ChangeColumn[]; onOpen?: (id: number) => void }) {
  const W = 1000, H = 220, L = 34, B = 24, T = 10, R = 8;
  const maxY = Math.max(1, ...points.map((p) => p.total));
  const step = (W - L - R) / Math.max(points.length, 1);
  const bw = Math.min(step, Math.max(1.5, step - 2));       // 2px surface gap between columns, never wider than its slot
  const x = (i: number) => L + i * step + (step - bw) / 2;
  const y = (v: number) => T + (1 - v / maxY) * (H - T - B);
  const [pointer, setPointer] = useState<number | null>(null);
  const [focus, setFocus] = useState<number | null>(null);
  const hover = pointer ?? focus;       // leaving with the pointer must not hide the column that has keyboard focus
  const h = hover != null ? points[hover] : null;
  const color = (p: ChangeColumn) => (p.verdict === "proceed" ? "var(--accent)" : "var(--warn)");
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="group" aria-label="Test files selected out of the suite, for each change" onMouseLeave={() => setPointer(null)}>
        {Array.from(new Set([0, Math.round(maxY / 2), maxY])).map((t) => (
          <g key={t}>
            <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke="var(--border)" />
            <text x={L - 8} y={y(t) + 4} fontSize={11} textAnchor="end" fill="var(--muted)">{t}</text>
          </g>
        ))}
        {points.map((p, i) => (
          <g key={p.id} className="cursor-pointer outline-none" onMouseEnter={() => setPointer(i)} onClick={() => onOpen?.(p.id)}
            tabIndex={0} role="button" onFocus={() => setFocus(i)} onBlur={() => setFocus(null)} onKeyDown={onPress(() => onOpen?.(p.id))}
            aria-label={`Decision ${p.id}: ${p.verdict}, selected ${p.ran} of ${p.total} test files${p.missed ? ", missed a needed test" : ""}. Open decision`}>
            <rect x={x(i)} y={y(p.total)} width={bw} height={Math.max(0, y(0) - y(p.total))} rx={Math.min(2, bw / 2)}
              fill="var(--muted)" opacity={hover === i ? 0.32 : 0.16} />
            <rect x={x(i)} y={y(p.ran)} width={bw} height={Math.max(0, y(0) - y(p.ran))} rx={Math.min(2, bw / 2)} fill={color(p)}
              opacity={hover == null || hover === i ? 1 : 0.6} />
            {p.missed && <rect x={x(i)} y={y(p.total) - 4} width={bw} height={3} fill="var(--bad)" />}
          </g>
        ))}
        <text x={L} y={H - 4} fontSize={11} fill="var(--muted)">oldest change</text>
        <text x={W - R} y={H - 4} fontSize={11} fill="var(--muted)" textAnchor="end">newest</text>
      </svg>
      {h && hover != null && (
        <div className="pointer-events-none absolute top-2 z-10 rounded-xl border border-border bg-card px-3 py-2 text-xs shadow-xl"
          style={{ left: `min(calc(${((x(hover) + bw) / W) * 100}% + 10px), calc(100% - 200px))` }}>
          <p className="font-semibold">Decision #{h.id} · {h.verdict}</p>
          <p className="text-muted">selected {h.ran} of {h.total} test files</p>
          <p className={h.missed ? "text-bad-ink" : "text-good-ink"}>{h.missed ? "missed a needed test" : "no needed test missed"}</p>
        </div>
      )}
      <div className="mt-2 flex flex-wrap gap-4 text-xs text-muted">
        <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm bg-accent" />proceeded: only the selected tests</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm bg-warn" />abstained: evidence weak, selected more</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm bg-muted/30" />test files skipped</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-1 w-2.5 bg-bad" />missed a needed test</span>
      </div>
    </div>
  );
}
