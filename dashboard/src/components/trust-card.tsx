import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import type { TrustSection } from "@/lib/api";

const TONE = { ok: "green", warning: "amber", unknown: "gray" } as const;

const NAMES: Record<string, string> = {
  test_gaps: "Changed lines", changed_symbols: "Changed functions", weakcheck: "Do the tests check?",
  freshness: "Age of the evidence", unknowns: "Blind spots", cross_repo: "Connected repositories", change_risk: "Risk of this change",
};

/** Report section `trust`: how far a green run of the selected tests can be trusted, one signal per row. */
export function TrustCard({ trust }: { trust: TrustSection }) {
  return (
    <Card title="How far to trust a green run">
      <p className="mb-3 text-sm text-muted">
        If the selected tests pass, this is what that does and does not tell you. There is no overall score on purpose.
      </p>
      <ul className="divide-y divide-border text-sm">
        {trust.signals.map((s) => (
          <li key={s.signal} className="flex flex-col gap-1 py-2.5 sm:flex-row sm:items-start sm:gap-4">
            <span className="flex shrink-0 items-center justify-between gap-3 sm:w-64">
              <span className="font-medium">{NAMES[s.signal] ?? s.signal.replaceAll("_", " ")}</span>
              <Badge tone={TONE[s.status] ?? "gray"}>{s.status}</Badge>
            </span>
            <span className="min-w-0 text-muted">{s.text}</span>
          </li>
        ))}
      </ul>
    </Card>
  );
}
