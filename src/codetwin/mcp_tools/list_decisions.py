"""MCP tool exposing recent stored selection decisions and missed-test outcomes."""
from __future__ import annotations

from .. import views
from ..engine import Engine

_FIELDS = ("id", "recorded", "decision", "residual_risk", "selected", "missed")


def register(mcp, root: str) -> None:
    @mcp.tool()
    def list_decisions(limit: int = 10) -> dict:
        """List recent selection decisions, newest first, with their verdict, residual risk, selected
        tests, and whether any affected test was missed. `missed: null` means the outcome has not been
        learned yet (`codetwin learn` has not run). Pass `limit` (clamped to 1..100, default 10) to
        control how many recent decisions are returned."""
        bounded = max(1, min(100, limit))
        with Engine(root) as eng:
            rows = eng.store.decisions(bounded)
        decisions = [{k: row[k] for k in _FIELDS} for row in (views.decision_row(d) for d in rows)]
        proceed = sum(1 for d in decisions if d["decision"] == "proceed")
        abstain = sum(1 for d in decisions if d["decision"] == "abstain")
        labelled = sum(1 for d in decisions if d["missed"] is not None)
        missed = sum(1 for d in decisions if d["missed"] is True)
        summary = (
            f"{len(decisions)} recent decisions: {proceed} proceed, {abstain} abstain; "
            f"{missed} of {labelled} labelled missed a test"
        )
        return {"decisions": decisions, "summary": summary}
