"""MCP tool exposing recent stored selection decisions and missed-test outcomes."""
from __future__ import annotations

from .. import views
from ..engine import Engine

_MAX_SELECTED = 20


def _decision_summary_row(raw: dict) -> dict:
    row = views.decision_row(raw)
    selected = row["selected"]
    return {
        "id": row["id"],
        "recorded": row["recorded"],
        "decision": row["decision"],
        "residual_risk": row["residual_risk"],
        "selected_count": len(selected),
        "selected": selected[:_MAX_SELECTED],
        "missed": row["missed"],
    }


def register(mcp, root: str) -> None:
    @mcp.tool()
    def list_decisions(limit: int = 10) -> dict:
        """List recent selection decisions, newest first, with their verdict, residual risk, how many
        tests were selected (`selected_count`, plus up to 20 sample paths in `selected`), and whether
        any affected test was missed. `missed: null` means no outcome is recorded for it (`learn` only
        labels the latest decision). Pass `limit` (clamped to 1..100, default 10) to control how many
        recent decisions are returned."""
        bounded = max(1, min(100, limit))
        with Engine(root) as eng:
            rows = eng.store.decisions(bounded)
        decisions = [_decision_summary_row(d) for d in rows]
        proceed = sum(1 for d in decisions if d["decision"] == "proceed")
        abstain = sum(1 for d in decisions if d["decision"] == "abstain")
        labelled = sum(1 for d in decisions if d["missed"] is not None)
        missed = sum(1 for d in decisions if d["missed"] is True)
        summary = (
            f"{len(decisions)} recent decisions: {proceed} proceed, {abstain} abstain; "
            f"{missed} of {labelled} labelled missed a test"
        )
        return {"decisions": decisions, "summary": summary}
