"""Tests for `codetwin.savings`, `codetwin savings` CLI command, and `GET /api/savings`."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from codetwin.cli import main
from codetwin.engine import Engine
from codetwin.evidence import model
from codetwin.savings import savings


def test_savings_empty_store_returns_zeros(toy_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        assert savings(eng.store) == {
            "decisions": 0,
            "seconds_full": 0.0,
            "seconds_saved": 0.0,
            "percent_saved": 0.0,
            "abstentions": 0,
            "labelled": 0,
            "missed": 0,
            "skipped": 0,
        }

    capsys.readouterr()
    assert main(["-C", str(toy_repo), "savings", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["decisions"] == 0

    assert main(["-C", str(toy_repo), "savings"]) == 0
    out = capsys.readouterr().out.strip()
    assert out.startswith("0 decisions · saved 0 min of 0 (0%)")


def test_savings_after_select_and_learn_and_api_match(toy_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pytest.importorskip("fastapi")
    pytest.importorskip("httpx")
    from fastapi.testclient import TestClient

    from codetwin.server.app import create_app

    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
        p = toy_repo / "src/shop/price.py"
        p.write_text(p.read_text().replace('i["price"]', 'i["price"] * 1'))
        eng.select()
        eng.learn()
        direct = savings(eng.store)

    assert direct["decisions"] == 1
    assert direct["labelled"] == 1
    assert direct["missed"] == 0
    assert direct["skipped"] == 0
    assert 0.0 <= direct["percent_saved"] <= 100.0

    capsys.readouterr()
    assert main(["-C", str(toy_repo), "savings", "--json"]) == 0
    cli_json = json.loads(capsys.readouterr().out)
    assert cli_json == direct

    assert main(["-C", str(toy_repo), "savings"]) == 0
    cli_text = capsys.readouterr().out.strip()
    assert "1 decisions · " in cli_text
    assert "0 of 1 labelled selections missed a test" in cli_text

    client = TestClient(create_app(toy_repo))
    resp = client.get("/api/savings")
    assert resp.status_code == 200
    assert resp.json() == direct
    assert client.post("/api/savings").status_code == 405


def test_savings_counts_abstentions_misses_and_missing_runs(
    toy_repo: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    main(["-C", str(toy_repo), "init"])
    sha_ok = "a" * 40
    sha_missing = "b" * 40
    with Engine(toy_repo) as eng:
        eng.store.save_run(
            model.TestRun(
                sha=sha_ok,
                durations={"tests/test_price.py": 120.0, "tests/test_other.py": 240.0},
                wall=360.0,
            )
        )
        # Decision 1: proceed, saved 240s of 360s, labelled missed=False
        did1 = eng.store.save_decision(
            base=sha_ok, mode="calibrated", alpha=0.05, alpha_t=0.05, threshold=0.2,
            residual_risk=0.02, decision="proceed", selected=["tests/test_price.py"], reasons=[],
        )
        eng.store.save_outcome(did1, missed=False)
        # Decision 2: abstain, saved 0s of 360s, labelled missed=True
        did2 = eng.store.save_decision(
            base=sha_ok, mode="calibrated", alpha=0.05, alpha_t=0.05, threshold=0.2,
            residual_risk=0.10, decision="abstain",
            selected=["tests/test_price.py", "tests/test_other.py"], reasons=[],
        )
        eng.store.save_outcome(did2, missed=True)
        # Decision 3: base commit has no stored test_run -> skipped
        eng.store.save_decision(
            base=sha_missing, mode="calibrated", alpha=0.05, alpha_t=0.05, threshold=0.2,
            residual_risk=0.0, decision="proceed", selected=[], reasons=[],
        )
        got = savings(eng.store)

    assert got == {
        "decisions": 3,
        "seconds_full": 720.0,
        "seconds_saved": 240.0,
        "percent_saved": 33.3,
        "abstentions": 1,
        "labelled": 2,
        "missed": 1,
        "skipped": 1,
    }

    capsys.readouterr()
    assert main(["-C", str(toy_repo), "savings"]) == 0
    out = capsys.readouterr().out.strip()
    assert out == (
        "3 decisions · saved 4 min of 12 (33%) · 1 abstentions · "
        "1 of 2 labelled selections missed a test · 1 skipped (run missing)"
    )


def test_savings_includes_more_than_1000_decisions(toy_repo: Path) -> None:
    """All stored decisions are included in totals rather than silently truncating at 1,000."""
    main(["-C", str(toy_repo), "init"])
    sha = "c" * 40
    with Engine(toy_repo) as eng:
        eng.store.save_run(
            model.TestRun(
                sha=sha,
                durations={"tests/test_price.py": 10.0, "tests/test_other.py": 30.0},
                wall=40.0,
            )
        )
        with eng.store._tx():
            rev = eng.store._revision(sha)
            tid = eng.store._entity("tests/test_price.py")
            for i in range(1, 1006):
                eng.store.con.execute(
                    "insert into decision (id, recorded, base_revision_id, mode, alpha, alpha_t, threshold, "
                    "residual_risk, verdict) values (?,?,?,?,?,?,?,?,?)",
                    (i, float(i), rev, "calibrated", 0.05, 0.05, 0.2, 0.01, "proceed"),
                )
                eng.store.con.execute("insert into decision_selection values (?,?)", (i, tid))
        got = savings(eng.store)
        limited = savings(eng.store, limit=10)
        negative = savings(eng.store, limit=-1)
        zero = savings(eng.store, limit=0)

    assert got["decisions"] == 1005
    assert got["seconds_full"] == 40200.0
    assert got["seconds_saved"] == 30150.0
    assert got["percent_saved"] == 75.0
    assert limited["decisions"] == 10
    assert negative["decisions"] == 0
    assert zero["decisions"] == 0


def test_savings_reads_consistent_snapshot_under_writer_lock(toy_repo: Path) -> None:
    """`savings()` uses a deferred read snapshot so an active WAL writer does not block or leak uncommitted rows."""
    import sqlite3

    main(["-C", str(toy_repo), "init"])
    sha = "d" * 40
    with Engine(toy_repo) as eng:
        eng.store.save_run(
            model.TestRun(
                sha=sha,
                durations={"tests/test_price.py": 10.0, "tests/test_other.py": 30.0},
                wall=40.0,
            )
        )
        eng.store.save_decision(
            base=sha, mode="calibrated", alpha=0.05, alpha_t=0.05, threshold=0.2,
            residual_risk=0.01, decision="proceed", selected=["tests/test_price.py"], reasons=[],
        )

        writer = sqlite3.connect(eng.store.path, timeout=0.1)
        writer.execute("begin immediate")
        try:
            # Uncommitted run modification in another connection must not block or leak into savings().
            writer.execute("update test_result set duration = 999.0")
            got = savings(eng.store)
        finally:
            writer.rollback()
            writer.close()

    assert got["decisions"] == 1
    assert got["seconds_full"] == 40.0
    assert got["seconds_saved"] == 30.0
