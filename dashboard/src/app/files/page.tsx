"use client";

import { useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronRight, FileCode2, FlaskConical, Folder, FolderOpen, Network, Search } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { EDGE_STYLES } from "@/components/graph-view";
import { Empty, ErrorBox, Loading } from "@/components/state";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Info } from "@/components/ui/info";
import { get, type Graph } from "@/lib/api";

type Link_ = { path: string; type: string; detail?: string };
type Sym = { name: string; kind: string; start: number; end: number; tests: string[] };
export type FileDetail = {
  path: string; kind: "source" | "test"; size: number; lines: string[] | null; symbols: Sym[];
  uses: Link_[]; used_by: Link_[]; runs: string[]; recorded_commit: string | null; has_coverage: boolean;
};

type Tree = { name: string; path: string; dirs: Map<string, Tree>; files: { name: string; path: string; kind: string }[] };

function buildTree(g: Graph): Tree {
  const root: Tree = { name: "", path: "", dirs: new Map(), files: [] };
  for (const n of g.nodes) {
    if (!n.path || n.path === "?" || n.kind === "unknown") continue;
    const parts = n.path.split("/");
    let t = root;
    parts.slice(0, -1).forEach((part, i) => {
      if (!t.dirs.has(part)) t.dirs.set(part, { name: part, path: parts.slice(0, i + 1).join("/"), dirs: new Map(), files: [] });
      t = t.dirs.get(part)!;
    });
    t.files.push({ name: parts.at(-1)!, path: n.path, kind: n.kind });
  }
  return root;
}

function TreeView({ t, selected, open, toggle, filter, depth = 0 }: {
  t: Tree; selected: string; open: Set<string>; toggle: (p: string) => void; filter: string; depth?: number;
}) {
  const match = (p: string) => !filter || p.toLowerCase().includes(filter);
  const hasMatch = (d: Tree): boolean => d.files.some((f) => match(f.path)) || [...d.dirs.values()].some(hasMatch);
  const dirs = [...t.dirs.values()].filter(hasMatch).sort((a, b) => a.name.localeCompare(b.name));
  const files = t.files.filter((f) => match(f.path)).sort((a, b) => a.name.localeCompare(b.name));
  const pad = { paddingLeft: `${depth * 14 + 6}px` };
  return (
    <ul>
      {dirs.map((d) => {
        const isOpen = !!filter || open.has(d.path);
        return (
          <li key={d.path}>
            <button onClick={() => toggle(d.path)} style={pad} aria-expanded={isOpen}
              className="flex w-full items-center gap-1 rounded-md py-1 pr-2 text-left text-sm hover:bg-card-2">
              {isOpen ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />}
              {isOpen ? <FolderOpen size={15} className="text-accent" aria-hidden /> : <Folder size={15} className="text-accent" aria-hidden />}
              <span className="truncate">{d.name}</span>
            </button>
            {isOpen && <TreeView t={d} selected={selected} open={open} toggle={toggle} filter={filter} depth={depth + 1} />}
          </li>
        );
      })}
      {files.map((f) => (
        <li key={f.path}>
          <Link href={`/files/?path=${encodeURIComponent(f.path)}`} style={{ paddingLeft: `${depth * 14 + 25}px` }}
            aria-current={f.path === selected ? "page" : undefined}
            className={`flex items-center gap-1.5 rounded-md py-1 pr-2 text-sm ${f.path === selected ? "bg-accent-soft font-medium text-accent-ink" : "hover:bg-card-2"}`}>
            {f.kind === "test" ? <FlaskConical size={14} className="shrink-0 text-good" aria-hidden /> : <FileCode2 size={14} className="shrink-0 text-muted" aria-hidden />}
            <span className="truncate">{f.name}</span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

function FileLink({ l, note }: { l: Link_; note?: string }) {
  const unknown = l.path === "?";
  const style = EDGE_STYLES[l.type];
  const body = (
    <>
      <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: style?.color ?? "var(--muted)" }} aria-hidden />
      <code className="truncate">{unknown ? "unresolved (dynamic code)" : l.path}</code>
      <span className="ml-auto shrink-0 text-[11px] text-muted">{l.type}{note ? ` · ${note}` : ""}</span>
    </>
  );
  return unknown
    ? <li className="flex items-center gap-2 rounded-lg px-2 py-1 text-xs" title={l.detail}>{body}</li>
    : <li><Link href={`/files/?path=${encodeURIComponent(l.path)}`} title={l.detail}
      className="flex items-center gap-2 rounded-lg px-2 py-1 text-xs hover:bg-card-2">{body}</Link></li>;
}

/** Same file reached by several kinds of evidence: one row, the kinds listed. */
function merge(links: Link_[]): Link_[] {
  const by = new Map<string, Link_>();
  for (const l of links) {
    const prev = by.get(l.path);
    by.set(l.path, prev ? { ...prev, type: `${prev.type} + ${l.type}` } : l);
  }
  return [...by.values()];
}

function Code({ lines, mark }: { lines: string[]; mark?: [number, number] }) {
  const box = useRef<HTMLDivElement>(null);
  const first = useRef<HTMLTableRowElement>(null);
  // Scroll only the code box (scrollIntoView would also move the page under the reader's cursor).
  useEffect(() => {
    if (box.current && first.current) box.current.scrollTo({ top: first.current.offsetTop - 40, behavior: "smooth" });
  }, [mark]);
  return (
    <div ref={box} className="relative max-h-[560px] overflow-auto rounded-xl border border-border bg-background font-mono text-xs leading-5">
      <table className="w-full border-collapse">
        <tbody>
          {lines.map((l, i) => {
            const n = i + 1;
            const on = mark && n >= mark[0] && n <= mark[1];
            return (
              <tr key={n} ref={mark && n === mark[0] ? first : undefined} className={on ? "bg-accent-soft" : undefined}>
                <td className="select-none border-r border-border px-2 text-right align-top text-muted">{n}</td>
                <td className="whitespace-pre px-3">{l || " "}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Detail({ path }: { path: string }) {
  const q = useQuery({ queryKey: ["file", path], queryFn: () => get<FileDetail>("/file", { path }) });
  const [mark, setMark] = useState<Sym | null>(null);
  if (q.error) return <ErrorBox error={q.error} />;
  if (!q.data) return <Loading />;
  const d = q.data;
  const usedBy = merge(d.used_by);
  const tests = usedBy.filter((l) => l.type.includes("runtime"));
  const importers = usedBy.filter((l) => !l.type.includes("runtime"));
  const uses = merge(d.uses);
  const fns = d.symbols.filter((s) => s.kind === "function" || s.kind === "method");
  const tested = fns.filter((s) => s.tests.length).length;
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="break-all font-mono text-lg font-semibold">{d.path}</h1>
        <Badge tone={d.kind === "test" ? "green" : "accent"}>{d.kind === "test" ? "test file" : "source file"}</Badge>
        <Link href={`/graph/?file=${encodeURIComponent(d.path)}`} className="ml-auto flex items-center gap-1 text-sm text-accent hover:underline">
          <Network size={14} aria-hidden /> Impact graph
        </Link>
      </div>
      <p className="text-sm text-muted">
        {d.kind === "source"
          ? <>Used by <b>{importers.length}</b> {importers.length === 1 ? "file" : "files"} · run by <b>{tests.length}</b> test {tests.length === 1 ? "file" : "files"} · uses <b>{uses.filter((u) => u.path !== "?").length}</b> · {fns.length} functions, {tested} run by a test</>
          : <>Runs <b>{d.runs.length}</b> files while it executes · imports <b>{uses.length}</b> · {d.symbols.length} test functions</>}
      </p>

      <div className="grid gap-4 lg:grid-cols-3">
        <Card title={d.kind === "test" ? "Files it runs" : "Tests that run it"}>
          {(d.kind === "test" ? d.runs.map((p) => ({ path: p, type: "runtime" })) : tests).length ? (
            <ul className="space-y-0.5">{(d.kind === "test" ? d.runs.map((p) => ({ path: p, type: "runtime" })) : tests).map((l) => <FileLink key={l.path} l={l} />)}</ul>
          ) : <p className="text-sm text-muted">{d.has_coverage ? "None: no test executed this file." : "No recorded run yet."}</p>}
        </Card>
        <Card title="Used by">
          {importers.length ? <ul className="space-y-0.5">{importers.map((l) => <FileLink key={l.path} l={l} />)}</ul>
            : <p className="text-sm text-muted">No other file imports it.</p>}
        </Card>
        <Card title="Uses">
          {uses.length ? <ul className="space-y-0.5">{uses.map((l) => <FileLink key={l.path} l={l} />)}</ul>
            : <p className="text-sm text-muted">It imports no other file of this project.</p>}
        </Card>
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
        <Card title={d.kind === "test" ? "Test functions" : "Functions"}>
          {d.symbols.length ? (
            <ul className="max-h-[560px] space-y-1 overflow-auto">
              {d.symbols.map((s) => (
                <li key={`${s.name}:${s.start}`}>
                  <button onClick={() => setMark(s)}
                    className={`w-full rounded-lg px-2 py-1.5 text-left text-xs ${mark === s ? "bg-accent-soft" : "hover:bg-card-2"}`}>
                    <div className="flex items-center gap-2">
                      <span className="truncate font-mono font-medium">{s.name}</span>
                      <span className="ml-auto shrink-0 text-muted">{s.start}-{s.end}</span>
                    </div>
                    {d.kind === "source" && (
                      <p className={s.tests.length ? "text-muted" : "text-warn-ink"}>
                        {s.tests.length ? `run by ${s.tests.map((t) => t.split("/").at(-1)).join(", ")}` : "no test runs this function"}
                      </p>
                    )}
                  </button>
                </li>
              ))}
            </ul>
          ) : <p className="text-sm text-muted">No functions found.</p>}
        </Card>
        <Card title={`Code${mark ? ` · ${mark.name}` : ""}`}
          action={<Info>Read from your repository by the local CodeTwin API. Click a function to highlight it. The code is never sent to Ask AI.</Info>}>
          {d.lines ? <Code lines={d.lines} mark={mark ? [mark.start, mark.end] : undefined} /> : <p className="text-sm text-muted">File too large to show ({Math.round(d.size / 1000)} KB).</p>}
        </Card>
      </div>
    </div>
  );
}

function Explorer() {
  const params = useSearchParams();
  const router = useRouter();
  const path = params.get("path") ?? "";
  const map = useQuery({ queryKey: ["map"], queryFn: () => get<Graph>("/map") });
  const tree = useMemo(() => (map.data ? buildTree(map.data) : undefined), [map.data]);
  const [filter, setFilter] = useState("");
  // A folder is open when the user opened it, or by default when it holds the selected file or is a top folder.
  const [toggled, setToggled] = useState<Map<string, boolean>>(new Map());
  const open = useMemo(() => {
    const parts = path.split("/");
    const auto = new Set([...(tree?.dirs.keys() ?? []), ...parts.slice(0, -1).map((_, i) => parts.slice(0, i + 1).join("/"))]);
    for (const [p, on] of toggled) if (on) auto.add(p); else auto.delete(p);
    return auto;
  }, [path, tree, toggled]);
  // First visit: open the most-used source file.
  useEffect(() => {
    if (path || !map.data) return;
    const counts = new Map<string, number>();
    for (const e of map.data.edges) if (e.type === "static") counts.set(e.target, (counts.get(e.target) ?? 0) + 1);
    const top = [...counts.entries()].filter(([p]) => p !== "?").sort((a, b) => b[1] - a[1])[0]?.[0];
    if (top) router.replace(`/files/?path=${encodeURIComponent(top)}`);
  }, [path, map.data, router]);

  if (map.error) return <ErrorBox error={map.error} />;
  if (!tree) return <Loading />;
  if (!tree.files.length && !tree.dirs.size) return <Empty>Nothing recorded yet. Run <code>codetwin record</code>.</Empty>;
  const toggle = (p: string) => setToggled((m) => new Map(m).set(p, !open.has(p)));
  return (
    <div className="grid gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
      <aside className="rounded-2xl border border-border bg-card p-3 lg:sticky lg:top-20 lg:max-h-[calc(100vh-7rem)] lg:overflow-auto">
        <p className="mb-2 px-1 text-xs font-semibold uppercase tracking-wider text-muted">Explorer</p>
        <label className="mb-2 flex items-center gap-2 rounded-lg border border-border px-2 py-1">
          <Search size={14} className="text-muted" aria-hidden />
          <input value={filter} onChange={(e) => setFilter(e.target.value.toLowerCase())} placeholder="Find a file"
            className="min-w-0 flex-1 bg-transparent text-sm outline-none" aria-label="Find a file" />
        </label>
        <TreeView t={tree} selected={path} open={open} toggle={toggle} filter={filter} />
      </aside>
      <section className="min-w-0">{path ? <Detail key={path} path={path} /> : <Empty>Pick a file on the left.</Empty>}</section>
    </div>
  );
}

export default function FilesPage() {
  return <Suspense fallback={<Loading />}><Explorer /></Suspense>;
}
