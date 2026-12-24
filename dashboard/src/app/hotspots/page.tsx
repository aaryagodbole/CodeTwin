"use client";

import { useQuery } from "@tanstack/react-query";
import { Flame, GitCommit } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Empty, ErrorBox, Loading } from "@/components/state";
import { Card, Stat } from "@/components/ui/card";
import { Info, PageHeader } from "@/components/ui/info";
import { Term } from "@/components/ui/term";
import { type Hotspot, HotspotChart } from "@/components/ui/replay-viz";
import { get } from "@/lib/api";

type Pair = { file: string; partner: string; together: number; commits: number; confidence: number };
type HotFile = { path: string; lines: number; functions: number; tested_functions: number; tests: number; importers: number; changes: number };

export default function Hotspots() {
  const q = useQuery({ queryKey: ["hotspots"], queryFn: () => get<{ files: HotFile[]; commits: number; history_limit: number; bulk_limit: number; coupled: Pair[] }>("/hotspots") });
  const router = useRouter();
  if (q.error) return <ErrorBox error={q.error} />;
  if (!q.data) return <Loading />;
  const items: Hotspot[] = q.data.files.filter((f) => f.functions > 0).map((f) => ({
    path: f.path, label: f.path.split("/").pop() ?? f.path, changes: f.changes, lines: f.lines, functions: f.functions,
    tested: f.tested_functions, untested: 1 - f.tested_functions / f.functions,
  }));
  // risk = how often it changes x how much of it is untested; ties broken by size
  const ranked = [...items].sort((a, b) => b.changes * b.untested - a.changes * a.untested || b.changes - a.changes);
  const hot = ranked.filter((i) => i.changes > 0 && i.untested > 0);
  const untestedFns = items.reduce((s, i) => s + i.functions - i.tested, 0);

  return (
    <div className="space-y-6">
      <PageHeader title="Hotspots">
        Code that changes often is where bugs come in. If tests do not run it, a change there can break things nobody
        notices. Each bubble is a source file, placed by how many commits changed it and how much of it no test runs.
      </PageHeader>
      <div className="grid gap-4 sm:grid-cols-3">
        <Stat label="Commits read" value={q.data.commits} icon={GitCommit}
          hint={`newest ${q.data.history_limit} at most; merges and commits touching over ${q.data.bulk_limit} files left out`} />
        <Stat label={<Term k="hotspot">Hotspots</Term>} value={hot.length} icon={Flame} hint="changed files with untested functions" />
        <Stat label="Untested functions" value={untestedFns} hint={`in ${items.length} source files with functions`} />
      </div>
      <Card title="Where to write the next test"
        action={<Info align="end">Horizontal: commits that changed the file (square-root scale, so busy files do not
          squash the rest). Vertical: share of its functions that no recorded test runs. Files without functions are
          left out. Renames are not followed, so a renamed file starts again at 0.</Info>}>
        {items.length ? <HotspotChart items={items} onOpen={(p) => router.push(`/files/?path=${encodeURIComponent(p)}`)} />
          : <Empty>No source files with functions found.</Empty>}
      </Card>
      <Card title="Files that change together"
        action={<Info align="end">Mined from the same git history (merges and commits touching more than 30 files left
          out). When you change one file of a pair and not the other, <b>Pull request review</b> raises a low-severity
          hint (rule CT008): you may have forgotten the partner. History pattern only, not proof.</Info>}>
        {q.data.coupled.length === 0 ? <Empty>No pair of source files changed together in at least 3 commits and half of one file&apos;s commits.</Empty> : (
          <ul className="space-y-3 text-sm">
            {q.data.coupled.map((p) => (
              <li key={`${p.file}|${p.partner}`} className="flex flex-wrap items-center gap-x-3 gap-y-1">
                <Link href={`/files/?path=${encodeURIComponent(p.file)}`} className="font-mono hover:text-accent">{p.file}</Link>
                <span className="text-muted">⇄</span>
                <Link href={`/files/?path=${encodeURIComponent(p.partner)}`} className="font-mono hover:text-accent">{p.partner}</Link>
                <span className="ml-auto flex items-center gap-2 text-muted">
                  <span className="h-1.5 w-24 overflow-hidden rounded-full bg-card-2">
                    <span className="block h-full rounded-full bg-accent" style={{ width: `${p.confidence * 100}%` }} />
                  </span>
                  {p.together} of {p.commits} commits
                </span>
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Card title="Top hotspots">
        {hot.length === 0 ? <Empty>No hotspots: no file that changed in the history read has untested functions.</Empty> : (
          <ol className="divide-y divide-border text-sm">
            {hot.slice(0, 10).map((h, i) => (
              <li key={h.path} className="flex items-center gap-3 py-2">
                <span className="w-5 text-muted">{i + 1}</span>
                <Link href={`/files/?path=${encodeURIComponent(h.path)}`} className="font-mono hover:text-accent">{h.path}</Link>
                <span className="ml-auto text-muted">{h.changes} commits</span>
                <span className="w-44 text-right">{h.functions - h.tested} of {h.functions} functions untested</span>
              </li>
            ))}
          </ol>
        )}
      </Card>
    </div>
  );
}
