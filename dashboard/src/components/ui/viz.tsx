"use client";

import { useEffect, useRef, useState } from "react";

/* ----------------------------------------------------------------------------------------- count-up number */

/** A number that counts up once when it first appears (respects reduced motion). */
/** Keyboard activation for chart marks that are buttons (Enter or Space), so charts work without a mouse. */
export function onPress(fn: () => void) {
  return (e: React.KeyboardEvent) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fn(); } };
}

export function CountUp({ value, decimals = 0, suffix = "", duration = 900 }: { value: number; decimals?: number; suffix?: string; duration?: number }) {
  const [shown, setShown] = useState(0);
  useEffect(() => {
    const reduce = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    const start = performance.now();
    let raf = 0;
    const tick = (t: number) => {
      const k = reduce ? 1 : Math.min(1, (t - start) / duration);
      setShown(value * (1 - Math.pow(1 - k, 3)));
      if (k < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    // If frames never run (background tab, print, headless capture), still end on the real number.
    const done = setTimeout(() => setShown(value), duration + 150);
    return () => { cancelAnimationFrame(raf); clearTimeout(done); };
  }, [value, duration]);
  return <>{shown.toFixed(decimals)}{suffix}</>;
}

/* ------------------------------------------------------------------------------------------------ treemap */

export type TreemapItem = { id: string; label: string; value: number; share: number | null; detail: string[] };
type Rect = { x: number; y: number; w: number; h: number };

/** Squarified treemap layout (Bruls et al.): rows of rectangles with aspect ratios close to 1. */
function squarify(items: TreemapItem[], box: Rect): (TreemapItem & Rect)[] {
  const total = items.reduce((a, b) => a + b.value, 0);
  if (!total) return [];
  const scale = (box.w * box.h) / total;
  const nodes = [...items].sort((a, b) => b.value - a.value).map((it) => ({ it, area: it.value * scale }));
  const out: (TreemapItem & Rect)[] = [];
  let r = { ...box };
  let row: typeof nodes = [];
  const worst = (row: typeof nodes, side: number) => {
    const s = row.reduce((a, b) => a + b.area, 0);
    const mx = Math.max(...row.map((n) => n.area)), mn = Math.min(...row.map((n) => n.area));
    return Math.max((side * side * mx) / (s * s), (s * s) / (side * side * mn));
  };
  const place = (row: typeof nodes) => {
    const s = row.reduce((a, b) => a + b.area, 0);
    if (r.w >= r.h) {
      const w = s / r.h;
      let y = r.y;
      for (const n of row) { const h = n.area / w; out.push({ ...n.it, x: r.x, y, w, h }); y += h; }
      r = { x: r.x + w, y: r.y, w: r.w - w, h: r.h };
    } else {
      const h = s / r.w;
      let x = r.x;
      for (const n of row) { const w = n.area / h; out.push({ ...n.it, x, y: r.y, w, h }); x += w; }
      r = { x: r.x, y: r.y + h, w: r.w, h: r.h - h };
    }
  };
  for (const n of nodes) {
    const side = Math.min(r.w, r.h);
    if (!row.length || worst([...row, n], side) <= worst(row, side)) row.push(n);
    else { place(row); row = [n]; }
  }
  if (row.length) place(row);
  return out;
}

/** Text cut to fit `width` SVG units at about `per` units per character. */
const fit = (s: string, width: number, per: number) => {
  const n = Math.floor(width / per);
  return s.length <= n ? s : `${s.slice(0, Math.max(2, n - 1))}…`;
};

/** Sequential scale (one hue, light to dark) for the share of a file's functions that tests run. */
export const SHARE_STEPS = [
  { min: 0, label: "0%" }, { min: 0.25, label: "25%+" }, { min: 0.5, label: "50%+" }, { min: 0.75, label: "75%+" }, { min: 1, label: "100%" },
];
const SHARE_FILL = [0.14, 0.3, 0.48, 0.68, 0.9];
function shareFill(share: number | null): { fill: string; opacity: number } {
  if (share == null) return { fill: "var(--muted)", opacity: 0.18 };
  let i = 0;
  SHARE_STEPS.forEach((s, k) => { if (share >= s.min) i = k; });
  return { fill: "var(--good)", opacity: SHARE_FILL[i] };
}

export function Treemap({ items, onOpen, height = 420 }: { items: TreemapItem[]; onOpen?: (id: string) => void; height?: number }) {
  const W = 1000, H = height;
  const rects = squarify(items.filter((i) => i.value > 0), { x: 0, y: 0, w: W, h: H });
  const [hover, setHover] = useState<(TreemapItem & Rect) | null>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ x: number; y: number; w: number } | null>(null);
  return (
    <div ref={wrap} className="relative" onMouseLeave={() => { setHover(null); setPos(null); }}
      onMouseMove={(e) => { const b = wrap.current?.getBoundingClientRect(); if (b) setPos({ x: e.clientX - b.left, y: e.clientY - b.top, w: b.width }); }}>
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label="Code health map: one box per source file">
        {rects.map((r) => {
          const f = shareFill(r.share);
          const big = r.w > 90 && r.h > 34;
          const untested = r.share === 0;
          return (
            <g key={r.id} className="cursor-pointer outline-none focus-visible:opacity-80" onClick={() => onOpen?.(r.id)} onMouseEnter={() => setHover(r)}
              tabIndex={0} role="button" aria-label={`${r.label}: ${r.detail.join(", ")}. Open file`}
              onFocus={() => setHover(r)} onBlur={() => setHover(null)} onKeyDown={onPress(() => onOpen?.(r.id))}>
              {/* 2px surface gap between boxes */}
              <rect x={r.x + 1} y={r.y + 1} width={Math.max(0, r.w - 2)} height={Math.max(0, r.h - 2)} rx={6}
                fill={f.fill} fillOpacity={hover?.id === r.id ? Math.min(1, f.opacity + 0.15) : f.opacity}
                stroke={untested ? "var(--bad)" : hover?.id === r.id ? "var(--foreground)" : "none"} strokeWidth={untested ? 2 : 1.5}
                strokeDasharray={untested ? "6 4" : undefined} />
              {big && (
                <>
                  <text x={r.x + 10} y={r.y + 20} fontSize={13} fontWeight={600} fill="var(--foreground)" className="pointer-events-none">
                    {fit(r.label, r.w - 20, 7.6)}
                  </text>
                  {r.h > 52 && r.w > 120 && <text x={r.x + 10} y={r.y + 38} fontSize={11} fill="var(--muted-ink)" className="pointer-events-none">{fit(r.detail[0], r.w - 20, 6.2)}</text>}
                </>
              )}
            </g>
          );
        })}
      </svg>
      {hover && pos && (
        <div className="pointer-events-none absolute z-10 max-w-xs rounded-xl border border-border bg-card px-3 py-2 text-xs shadow-xl"
          style={{ left: Math.max(0, Math.min(pos.x + 14, pos.w - 260)), top: pos.y + 14 }}>
          <p className="mb-1 break-all font-mono font-semibold">{hover.id}</p>
          {hover.detail.map((d) => <p key={d} className="text-muted">{d}</p>)}
          <p className="mt-1 text-accent">Click to open</p>
        </div>
      )}
    </div>
  );
}

export function ShareLegend() {
  return (
    <div className="flex flex-wrap items-center gap-3 text-xs text-muted">
      <span>Functions run by a test:</span>
      {SHARE_STEPS.map((s, i) => (
        <span key={s.label} className="inline-flex items-center gap-1">
          <span className="h-3 w-5 rounded" style={{ background: "var(--good)", opacity: SHARE_FILL[i] }} aria-hidden />{s.label}
        </span>
      ))}
      <span className="inline-flex items-center gap-1"><span className="h-3 w-5 rounded border-2 border-dashed border-bad" aria-hidden />no function tested</span>
      <span className="inline-flex items-center gap-1"><span className="h-3 w-5 rounded bg-muted/20" aria-hidden />no functions</span>
      <span>· box size = lines of code</span>
    </div>
  );
}

/* --------------------------------------------------------------------------------------- decision timeline */

export type TimelinePoint = { id: number; tests: number; decision: "proceed" | "abstain"; missed: boolean | null; risk: number | null };

const DECISION_COLOR = { proceed: "var(--accent)", abstain: "var(--warn)" } as const;

/** One dot per change, oldest left: height = tests run, colour = decision, red ring = a needed test was missed. */
export function DecisionTimeline({ points, onOpen }: { points: TimelinePoint[]; onOpen?: (id: number) => void }) {
  const W = 1000, H = 220, L = 34, B = 24, T = 10;
  const maxY = Math.max(4, ...points.map((p) => p.tests));
  const x = (i: number) => L + (points.length <= 1 ? 0 : (i / (points.length - 1)) * (W - L - 12));
  const y = (v: number) => T + (1 - v / maxY) * (H - T - B);
  const [hover, setHover] = useState<number | null>(null);
  const ticks = [0, Math.round(maxY / 2), maxY];
  const hp = hover != null ? points[hover] : null;
  return (
    <div className="relative">
      <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label="Tests run for each change, oldest first"
        onMouseLeave={() => setHover(null)}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={L} x2={W - 6} y1={y(t)} y2={y(t)} stroke="var(--border)" strokeWidth={1} />
            <text x={L - 8} y={y(t) + 4} fontSize={11} textAnchor="end" fill="var(--muted)">{t}</text>
          </g>
        ))}
        <text x={L} y={H - 4} fontSize={11} fill="var(--muted)">oldest change</text>
        <text x={W - 6} y={H - 4} fontSize={11} fill="var(--muted)" textAnchor="end">newest</text>
        {hover != null && <line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} stroke="var(--muted)" strokeDasharray="3 3" />}
        {points.map((p, i) => (
          <g key={p.id} className="cursor-pointer outline-none" onMouseEnter={() => setHover(i)} onClick={() => onOpen?.(p.id)}
            tabIndex={0} role="button" onFocus={() => setHover(i)} onBlur={() => setHover(null)} onKeyDown={onPress(() => onOpen?.(p.id))}
            aria-label={`Decision ${p.id}: ${p.decision}, ${p.tests} test files run${p.missed ? ", missed a needed test" : ""}. Open decision`}>
            <rect x={x(i) - 6} y={T} width={12} height={H - T - B} fill="transparent" />
            <circle cx={x(i)} cy={y(p.tests)} r={hover === i ? 6.5 : 4.5} fill={DECISION_COLOR[p.decision]}
              stroke={p.missed ? "var(--bad)" : "var(--card)"} strokeWidth={p.missed ? 2.5 : 2} />
          </g>
        ))}
      </svg>
      {hp && hover != null && (
        <div className="pointer-events-none absolute top-2 z-10 rounded-xl border border-border bg-card px-3 py-2 text-xs shadow-xl"
          style={{ left: `min(calc(${(x(hover) / W) * 100}% + 12px), calc(100% - 190px))` }}>
          <p className="font-semibold">Decision #{hp.id} · {hp.decision}</p>
          <p className="text-muted">{hp.tests} test file{hp.tests === 1 ? "" : "s"} run</p>
          <p className="text-muted">risk left {hp.risk == null ? "–" : `${(hp.risk * 100).toFixed(1)}%`}</p>
          <p className={hp.missed ? "text-bad-ink" : "text-muted"}>{hp.missed == null ? "outcome not known" : hp.missed ? "missed a needed test" : "no needed test missed"}</p>
        </div>
      )}
      <div className="mt-2 flex flex-wrap gap-4 text-xs text-muted">
        <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full" style={{ background: DECISION_COLOR.proceed }} />proceed: ran only the selected tests</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full" style={{ background: DECISION_COLOR.abstain }} />abstain: evidence too weak, ran more</span>
        <span className="inline-flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-full border-2 border-bad" />missed a needed test</span>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------------------------------- impact flow */

export type FlowNode = { id: string; label: string; sub?: string; tone: "change" | "file" | "repo" | "test" };
export type FlowEdge = { from: string; to: string };

const FLOW_TONE = {
  change: { fill: "var(--accent-soft)", stroke: "var(--accent)" },
  file: { fill: "color-mix(in srgb, var(--bad) 14%, transparent)", stroke: "var(--bad)" },
  repo: { fill: "color-mix(in srgb, var(--warn) 14%, transparent)", stroke: "var(--warn)" },
  test: { fill: "color-mix(in srgb, var(--good) 14%, transparent)", stroke: "var(--good)" },
} as const;

/** Columns of nodes joined by curved, flowing links: how a change travels to other code and its tests. */
export function ImpactFlow({ columns, edges, titles }: { columns: FlowNode[][]; edges: FlowEdge[]; titles: string[] }) {
  const W = 1000, NH = 34, GAP = 10, TOP = 30;
  const rows = Math.max(1, ...columns.map((c) => c.length));
  const H = TOP + rows * (NH + GAP) + 8;
  const colW = 190;
  const xs = columns.map((_, i) => (columns.length === 1 ? 0 : (i * (W - colW)) / (columns.length - 1)));
  const pos = new Map<string, { x: number; y: number }>();
  columns.forEach((col, i) => {
    const offset = TOP + ((rows - col.length) * (NH + GAP)) / 2;
    col.forEach((n, k) => pos.set(n.id, { x: xs[i], y: offset + k * (NH + GAP) }));
  });
  const [hover, setHover] = useState<string | null>(null);
  const lit = (e: FlowEdge) => hover != null && (e.from === hover || e.to === hover);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="h-auto w-full" role="img" aria-label="How the change reaches other code and tests">
      <style>{`.ct-flow{stroke-dasharray:6 6;animation:ct-flow 1.2s linear infinite}@keyframes ct-flow{to{stroke-dashoffset:-12}}@media (prefers-reduced-motion:reduce){.ct-flow{animation:none}}`}</style>
      {titles.map((t, i) => (
        <text key={t} x={xs[i] + colW / 2} y={14} textAnchor="middle" fontSize={12} fontWeight={600} fill="var(--muted)">{t}</text>
      ))}
      {edges.map((e) => {
        const a = pos.get(e.from), b = pos.get(e.to);
        if (!a || !b) return null;
        const x1 = a.x + colW, y1 = a.y + NH / 2, x2 = b.x, y2 = b.y + NH / 2, mx = (x1 + x2) / 2;
        return <path key={`${e.from}>${e.to}`} d={`M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`} fill="none"
          className="ct-flow" stroke={lit(e) ? "var(--foreground)" : "var(--muted)"} strokeOpacity={hover && !lit(e) ? 0.15 : 0.7} strokeWidth={lit(e) ? 2.5 : 1.5} />;
      })}
      {columns.flat().map((n) => {
        const p = pos.get(n.id)!;
        const tone = FLOW_TONE[n.tone];
        return (
          <g key={n.id} onMouseEnter={() => setHover(n.id)} onMouseLeave={() => setHover(null)} className="cursor-default">
            <title>{n.sub ? `${n.id}\n${n.sub}` : n.id}</title>
            <rect x={p.x} y={p.y} width={colW} height={NH} rx={9} fill={tone.fill} stroke={tone.stroke} strokeWidth={hover === n.id ? 2 : 1} />
            <text x={p.x + 10} y={p.y + (n.sub ? 15 : 21)} fontSize={12} fontWeight={600} fill="var(--foreground)" fontFamily="var(--font-mono)">{fit(n.label, colW - 18, 7.3)}</text>
            {n.sub && <text x={p.x + 10} y={p.y + 28} fontSize={10} fill="var(--muted)">{fit(n.sub, colW - 18, 5.6)}</text>}
          </g>
        );
      })}
    </svg>
  );
}
