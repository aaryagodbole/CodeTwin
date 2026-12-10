"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, FlaskConical, HelpCircle, ShieldAlert, XCircle } from "lucide-react";
import { useState } from "react";
import { Empty, ErrorBox } from "@/components/state";
import { Badge } from "@/components/ui/badge";
import { Card, Stat } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/info";
import { Term } from "@/components/ui/term";
import { DATA_MODE, post } from "@/lib/api";

type Fn = {
  file: string; line: number; end: number; name: string | null;
  status: "checked" | "unchecked" | "untested" | "unsupported" | "error";
  tests: string[]; killers: string[]; baseline_failures: string[];
};
type WeakResult = { base: string; functions: Fn[]; unchecked: number };

const STATUS = {
  checked: { tone: "green", label: "tests notice a fault", icon: CheckCircle2 },
  unchecked: { tone: "red", label: "weak: tests do not notice", icon: XCircle },
  untested: { tone: "amber", label: "no test runs it", icon: HelpCircle },
  unsupported: { tone: "gray", label: "language not supported", icon: HelpCircle },
  error: { tone: "gray", label: "no evidence", icon: HelpCircle },
} as const;

const ORDER = ["unchecked", "untested", "checked", "error", "unsupported"];

export default function WeakTests() {
  const qc = useQueryClient();
  const [base, setBase] = useState("");
  const m = useMutation({
    mutationFn: () => post<WeakResult>("/weakcheck", { base: base.trim() || null }),
    onSuccess: (d) => qc.setQueryData(["weakcheck-result"], d),
  });
  const r = m.data ?? (qc.getQueryData(["weakcheck-result"]) as WeakResult | undefined);
  const count = (s: Fn["status"]) => r?.functions.filter((f) => f.status === s).length ?? 0;

  return (
    <div className="space-y-6">
      <PageHeader title="Weak tests"
        actions={
          <form className="flex items-center gap-2 text-sm" onSubmit={(e) => { e.preventDefault(); m.mutate(); }}>
            <input value={base} onChange={(e) => setBase(e.target.value)} placeholder="base (latest recorded)" aria-label="Compare with"
              className="w-44 rounded-lg border border-border bg-card px-2 py-1 font-mono" />
            <button disabled={m.isPending || DATA_MODE !== "live"} className="rounded-lg bg-accent px-3 py-1 font-medium text-white disabled:opacity-50">
              {m.isPending ? "Running tests…" : "Check my change"}
            </button>
          </form>
        }>
        A test can run a function without checking its result. Coverage then looks safe while a bug would pass. For every
        function you changed, CodeTwin breaks it on purpose (its body returns an empty value) and runs the tests that
        execute it: if none fails, those tests are weak for this function.
      </PageHeader>

      {m.error && <ErrorBox error={m.error} />}
      {m.isPending && <p className="text-sm text-muted">Running the tests of each changed function against a broken copy of it. This can take a minute.</p>}
      {!r && !m.isPending && <Empty>Change a function in the repository, then press <b>Check my change</b>.</Empty>}

      {r && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label="Functions changed" value={r.functions.length} icon={FlaskConical} hint="checked one by one" />
            <Stat label={<Term k="weak-test">Weak tests</Term>} value={count("unchecked")} icon={ShieldAlert} hint="run it but never notice a fault" />
            <Stat label="Well tested" value={count("checked")} icon={CheckCircle2} hint="a test fails on the broken copy" />
            <Stat label="No test runs it" value={count("untested")} icon={HelpCircle} hint="not executed by any test" />
          </div>
          {r.functions.length === 0 ? <Empty>No changed functions since the recorded commit.</Empty> : (
            <Card title="Changed functions">
              <ul className="space-y-3">
                {[...r.functions].sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status)).map((f) => {
                  const s = STATUS[f.status] ?? STATUS.error;
                  const Icon = s.icon;
                  return (
                    <li key={`${f.file}:${f.line}`} className="rounded-xl border border-border p-3">
                      <div className="flex flex-wrap items-center gap-2">
                        <Icon className="h-4 w-4" aria-hidden />
                        <span className="font-mono font-medium">{f.name ?? "function"}</span>
                        <code className="text-xs text-muted">{f.file}:{f.line}-{f.end}</code>
                        <span className="ml-auto"><Badge tone={s.tone}>{s.label}</Badge></span>
                      </div>
                      <div className="mt-2 grid gap-2 text-xs sm:grid-cols-2">
                        <div>
                          <p className="text-muted">Tests that run it ({f.tests.length})</p>
                          <ul>{f.tests.map((t) => <li key={t}><code>{t}</code></li>)}</ul>
                        </div>
                        <div>
                          <p className="text-muted">Tests that caught the broken copy ({f.killers.length})</p>
                          {f.killers.length ? <ul>{f.killers.map((t) => <li key={t}><code>{t}</code></li>)}</ul>
                            : <p className={f.status === "unchecked" ? "text-bad-ink" : "text-muted"}>{f.status === "unchecked" ? "none: add an assertion on this function's result" : "–"}</p>}
                        </div>
                      </div>
                      {f.baseline_failures.length > 0 && <p className="mt-1 text-xs text-muted">Ignored {f.baseline_failures.length} test file(s) that already fail without the mutation.</p>}
                    </li>
                  );
                })}
              </ul>
            </Card>
          )}
          <p className="text-xs text-muted">Compared with recorded commit <code>{r.base.slice(0, 10)}</code>. Nothing is stored; the broken copies are made in a scratch copy of the repository, never in your files.</p>
        </>
      )}
    </div>
  );
}
