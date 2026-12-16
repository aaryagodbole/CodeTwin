"""Tests for the `list_decisions` MCP tool."""
from __future__ import annotations

import math
from pathlib import Path

from codetwin.cli import main
from codetwin.engine import Engine
from codetwin.mcp_tools.list_decisions import register


class _FakeMCP:
    def __init__(self) -> None:
        self.tools: dict[str, object] = {}

    def tool(self):
        def _decorator(fn):
            self.tools[fn.__name__] = fn
            return fn

        return _decorator


def _tool(root: Path):
    mcp = _FakeMCP()
    register(mcp, str(root))
    return mcp.tools["list_decisions"]


def test_list_decisions_empty_db(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    fn = _tool(toy_repo)
    res = fn()
    assert res == {
        "decisions": [],
        "summary": "0 recent decisions: 0 proceed, 0 abstain; 0 of 0 labelled missed a test",
    }


def test_list_decisions_select_learn_fields_and_clamp(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
        p = toy_repo / "src/shop/price.py"
        p.write_text(p.read_text().replace('i["price"]', 'i["price"] * 1'))
        first = eng.select()

    fn = _tool(toy_repo)
    res = fn()
    assert len(res["decisions"]) == 1
    row = res["decisions"][0]
    assert set(row) == {"id", "recorded", "decision", "residual_risk", "selected", "missed"}
    assert row["id"] == 1
    assert row["decision"] == first.decision
    assert row["missed"] is None
    assert "0 of 0 labelled missed a test" in res["summary"]
    assert f"1 {'proceed' if first.decision == 'proceed' else 'abstain'}" in res["summary"]

    # Learn marks decision #1 as labelled, then seed 104 extra decisions (105 total) to verify 1..100 clamping.
    with Engine(toy_repo) as eng:
        eng.learn()
        sha = eng.store.latest_run_sha()
        assert sha is not None
        for i in range(104):
            did = eng.store.save_decision(
                base=sha,
                mode="calibrated",
                alpha=0.1,
                alpha_t=0.1,
                threshold=0.2,
                residual_risk=math.nan if i == 103 else 0.02,
                decision="abstain" if i % 2 == 0 else "proceed",
                selected=["tests/test_price.py"],
                reasons=["test"],
            )
            if i == 102:
                eng.store.save_outcome(did, True)

    low = fn(0)
    assert len(low["decisions"]) == 1
    assert low["decisions"][0]["id"] == 105
    assert low["decisions"][0]["residual_risk"] is None

    neg = fn(-5)
    assert len(neg["decisions"]) == 1
    assert neg["decisions"][0]["id"] == 105

    high = fn(250)
    assert len(high["decisions"]) == 100
    assert high["decisions"][0]["id"] == 105
    assert high["decisions"][-1]["id"] == 6
    assert high["summary"] == "100 recent decisions: 50 proceed, 50 abstain; 1 of 1 labelled missed a test"

    assert "codetwin learn" in (fn.__doc__ or "")
