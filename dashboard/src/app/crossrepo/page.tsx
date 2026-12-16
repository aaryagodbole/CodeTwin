"use client";

import { useQuery } from "@tanstack/react-query";
import { ArrowDown, ArrowRight, FileCode2, FlaskConical, GitBranch, HelpCircle } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { Empty, ErrorBox, Loading } from "@/components/state";
import { Badge } from "@/components/ui/badge";
import { Card, Stat } from "@/components/ui/card";
import { Info, PageHeader } from "@/components/ui/info";
import { get } from "@/lib/api";
import { ImpactFlow, type FlowEdge, type FlowNode } from "@/components/ui/viz";

type Consumer = { file: string; link: string; symbols?: string[]; lines?: number[] };
type Repo = {
  name: string; path: string; language: string | null; packages: string[]; status: string;
  runtime_evidence: boolean; consumers: Consumer[]; tests: Record<string, string[]>; unknowns: string[]; summary: string;
};
type CrossRepo = {
  base?: string; changed_files?: string[]; changed_symbols?: string[]; packages?: string[]; repos: Repo[]; summary: string;
};

const USES = "uses-changed-symbol";

const STATUS: Record<string, string> = {
  "not-found": "repository not found at its path",
  "no-package": "this repository's package name is unknown",
  unsupported: "language not supported",
};

function RepoCard({ r }: { r: Repo }) {
  const strong = r.consumers.filter((c) => c.link === USES);
  const weak = r.consumers.filter((c) => c.link !== USES);
  const tests = Object.entries(r.tests);
  const hit = strong.length > 0;
  return (
    <Card
      title={`Repository: ${r.name}`}
      action={r.status !== "analysed" ? <Badge tone="amber">{STATUS[r.status] ?? r.status}</Badge>
        : hit ? <Badge tone="red">affected</Badge> : r.consumers.length ? <Badge tone="amber">imports you</Badge>
          : <Badge tone="green">not affected</Badge>}>
      <div className="space-y-4 text-sm">
        <div>
          <h3 className="mb-1.5 flex items-center gap-1.5 font-medium"><FileCode2 className="h-4 w-4" aria-hidden />
            Files that use what you changed <span className="text-muted">({strong.length})</span></h3>
          {strong.length ? (
            <ul className="space-y-1">
              {strong.map((c) => (
                <li key={c.file} className="rounded-lg bg-bad/10 px-2.5 py-1.5">
                  <code className="break-all">{c.file}</code>
                  {c.symbols?.length ? <> uses <b>{c.symbols.join(", ")}</b></> : null}
                  {c.lines?.length ? <span className="text-muted"> · line {c.lines.slice(0, 6).join(", ")}{c.lines.length > 6 ? "…" : ""}</span> : null}
                </li>
              ))}
            </ul>
          ) : <p className="text-muted">None.</p>}
          {weak.length > 0 && (
            <p className="mt-1.5 text-muted">{weak.length} more {weak.length === 1 ? "file imports" : "files import"} your package without using a changed function: {weak.map((c) => c.file).join(", ")}</p>
          )}
        </div>
        <div>
          <h3 className="mb-1.5 flex items-center gap-1.5 font-medium"><FlaskConical className="h-4 w-4" aria-hidden />
            Their tests to run <span className="text-muted">({tests.length})</span>
            <Info>Runtime: this test executed the consumer file when {r.name} recorded its own run. Static: found from imports only. Direct: the test imports your package itself.</Info></h3>
          {tests.length ? (
            <ul className="flex flex-wrap gap-1.5">
              {tests.map(([t, ev]) => (
                <li key={t} className="rounded-lg border border-border px-2 py-1"><code>{t}</code> <span className="text-xs text-muted">{ev.join(", ")}</span></li>
              ))}
            </ul>
          ) : <p className="text-muted">None found.</p>}
        </div>
        {r.unknowns.length > 0 && (
          <div>
            <h3 className="mb-1.5 flex items-center gap-1.5 font-medium"><HelpCircle className="h-4 w-4" aria-hidden />
              What CodeTwin cannot see here <span className="text-muted">({r.unknowns.length})</span></h3>
            <ul className="list-disc space-y-0.5 pl-5 text-muted">{r.unknowns.map((u) => <li key={u}>{u}</li>)}</ul>
          </div>
        )}
        <p className="text-xs text-muted">
          {r.language ?? "unknown language"} · imports you as {r.packages.join(", ") || "?"} ·{" "}
          {r.runtime_evidence ? "tests from its recorded run" : "no recorded run: tests from imports only"}
        </p>
      </div>
    </Card>
  );
}

/** change -> consumer files (that name it) -> repository -> its tests to run */
function flowOf(syms: string[], repos: Repo[]) {
  const fns: FlowNode[] = syms.map((s) => ({ id: `fn:${s}`, label: s, sub: "changed function", tone: "change" }));
  const files: FlowNode[] = [], rs: FlowNode[] = [], tests: FlowNode[] = [];
  const edges: FlowEdge[] = [];
  for (const r of repos) {
    const strong = r.consumers.filter((c) => c.link === USES);
    if (!strong.length) continue;
    rs.push({ id: `repo:${r.name}`, label: r.name, sub: `${Object.keys(r.tests).length} tests to run`, tone: "repo" });
    for (const c of strong) {
      const id = `file:${r.name}:${c.file}`;
      files.push({ id, label: c.file.split("/").at(-1) ?? c.file, sub: `${r.name} · line ${(c.lines ?? []).slice(0, 3).join(", ")}`, tone: "file" });
      for (const s of c.symbols ?? []) edges.push({ from: `fn:${s}`, to: id });
      edges.push({ from: id, to: `repo:${r.name}` });
    }
    const ts = Object.entries(r.tests).filter(([, ev]) => ev.includes("runtime")).slice(0, 8);
    for (const [t] of ts) {
      const id = `test:${r.name}:${t}`;
      tests.push({ id, label: t.split("/").at(-1) ?? t, sub: r.name, tone: "test" });
      edges.push({ from: `repo:${r.name}`, to: id });
    }
  }
  return { columns: [fns, files, rs, tests], edges };
}

function CrossRepoView() {
  const params = useSearchParams();
  const router = useRouter();
  const base = params.get("base") ?? "HEAD";
  const [draft, setDraft] = useState(base);
  const q = useQuery({ queryKey: ["crossrepo", base], queryFn: () => get<CrossRepo>("/crossrepo", { base }) });

  const header = (
    <PageHeader title="Impact on other repositories"
      actions={
        <form className="flex items-center gap-2 text-sm" onSubmit={(e) => { e.preventDefault(); router.push(`/crossrepo/?base=${encodeURIComponent(draft || "HEAD")}`); }}>
          <label htmlFor="base" className="text-muted">Changes since</label>
          <input id="base" value={draft} onChange={(e) => setDraft(e.target.value)}
            className="w-28 rounded-lg border border-border bg-card px-2 py-1 font-mono" />
          <button className="rounded-lg bg-accent px-3 py-1 font-medium text-white">Check</button>
        </form>
      }>
      A library change can break code in other teams&apos; repositories. CodeTwin follows your change into every connected
      repository: which of their files use what you changed, which of their tests to run, and what it cannot see.
    </PageHeader>
  );

  if (q.error) return <div className="space-y-6">{header}<ErrorBox error={q.error} /></div>;
  if (!q.data) return <div className="space-y-6">{header}<Loading /></div>;
  const d = q.data;
  const repos = d.repos ?? [];
  const files = d.changed_files ?? [];
  const syms = d.changed_symbols ?? [];
  const nUse = repos.reduce((n, r) => n + r.consumers.filter((c) => c.link === USES).length, 0);
  const nTests = repos.reduce((n, r) => n + Object.keys(r.tests).length, 0);
  const nUnk = repos.reduce((n, r) => n + r.unknowns.length, 0);
  const hitRepos = repos.filter((r) => r.consumers.some((c) => c.link === USES));

  return (
    <div className="space-y-6">
      {header}
      {files.length === 0 ? (
        <Empty>No source file changed since <code>{base}</code>. Edit a function that another repository uses, or pick an older commit above (for example <code>HEAD~1</code>).</Empty>
      ) : (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label="Repositories affected" value={`${hitRepos.length} of ${repos.length}`} icon={GitBranch} hint="use a function you changed" />
            <Stat label="Their files that use it" value={nUse} icon={FileCode2} hint="name a changed function" />
            <Stat label="Their tests to run" value={nTests} icon={FlaskConical} hint="in the other repositories" />
            <Stat label="Unknown" value={nUnk} icon={HelpCircle} hint="cannot be decided, listed below" />
          </div>

          {hitRepos.length > 0 && syms.length > 0 && (() => {
            const f = flowOf(syms, repos);
            return (
              <Card title="How your change travels">
                <ImpactFlow columns={f.columns} edges={f.edges}
                  titles={["Your change", "Their files using it", "Repository", "Their tests (runtime)"]} />
                <p className="mt-2 text-xs text-muted">Hover a box to follow its links. Up to 8 tests per repository are drawn; the full list is below.</p>
              </Card>
            );
          })()}

          <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1fr)_auto_minmax(0,2fr)]">
            <Card title="Your change">
              <div className="space-y-3 text-sm">
                <div>
                  <p className="mb-1 text-muted">Files</p>
                  <ul className="space-y-1">{files.map((f) => <li key={f}><code className="break-all">{f}</code></li>)}</ul>
                </div>
                <div>
                  <p className="mb-1 text-muted">Functions changed</p>
                  {syms.length ? (
                    <ul className="flex flex-wrap gap-1.5">{syms.map((s) => <li key={s} className="rounded-lg bg-accent-soft px-2 py-0.5 font-mono text-accent">{s}</li>)}</ul>
                  ) : <p className="text-muted">none (only module-level code)</p>}
                </div>
                <p className="text-xs text-muted">Package: {(d.packages ?? []).join(", ")} · compared with <code>{base}</code></p>
              </div>
            </Card>
            <div className="flex items-center justify-center self-center text-muted" aria-hidden>
              <ArrowRight className="hidden h-8 w-8 lg:block" /><ArrowDown className="h-8 w-8 lg:hidden" />
            </div>
            <div className="space-y-4">
              {repos.length ? repos.map((r) => <RepoCard key={r.name} r={r} />)
                : <Empty>{d.summary}</Empty>}
            </div>
          </div>
        </>
      )}
    </div>
  );
}

export default function CrossRepoPage() {
  return <Suspense fallback={<Loading />}><CrossRepoView /></Suspense>;
}
