"use client";

import { Card } from "@/components/ui/card";
import { PageHeader } from "@/components/ui/info";
import { GLOSSARY } from "@/lib/glossary";

const STEPS = [
  ["You change some code", "CodeTwin compares it with the recorded commit, where it once ran every test and saved which code each test runs."],
  ["It scores every test", "Each test gets a score: how likely it is to be affected by your change."],
  ["It picks tests and states the risk left", "Tests above the cut-off are selected. It estimates the chance that a skipped test mattered (residual risk)."],
  ["Proceed or abstain", "If that risk is under your target, run only the selected tests (proceed). If not, it says so and asks for more tests (abstain) instead of guessing."],
] as const;

export default function Help() {
  return (
    <div className="space-y-6">
      <PageHeader title="Help & glossary">
        CodeTwin picks which tests a code change needs, tells you how much risk is left when the others are skipped, and
        says so when it cannot judge. Every underlined word on the dashboard links to its meaning here.
      </PageHeader>
      <Card title="How CodeTwin decides, in 4 steps">
        <ol className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {STEPS.map(([title, text], i) => (
            <li key={title} className="rounded-xl border border-border p-4">
              <span className="grid h-7 w-7 place-items-center rounded-full bg-accent-soft text-sm font-semibold text-accent">{i + 1}</span>
              <p className="mt-2 text-sm font-semibold">{title}</p>
              <p className="mt-1 text-xs leading-relaxed text-muted">{text}</p>
            </li>
          ))}
        </ol>
      </Card>
      <Card title="Glossary">
        <dl className="grid gap-x-8 gap-y-4 md:grid-cols-2">
          {Object.values(GLOSSARY).map((g) => (
            <div key={g.term}>
              <dt className="text-sm font-semibold">{g.term}</dt>
              <dd className="mt-0.5 text-sm text-muted">{g.simple}</dd>
              {"example" in g && g.example && <dd className="mt-1 text-xs text-muted/80">Example: {g.example}</dd>}
            </div>
          ))}
        </dl>
      </Card>
    </div>
  );
}
