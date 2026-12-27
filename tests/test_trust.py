"""Report section `trust` (#123): one signal per piece of evidence, no single score."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from codetwin.cli import main
from codetwin.engine import Engine
from codetwin.report import trust


def _ctx(sections: dict, change=None):
    return SimpleNamespace(sections=sections, change=change)


def _status(out: dict) -> dict[str, str]:
    return {s["signal"]: s["status"] for s in out["signals"]}


def test_every_signal_is_unknown_without_evidence() -> None:
    out = trust.contribute(_ctx({}))
    assert set(_status(out).values()) == {"unknown"} and out["warnings"] == []
    assert "score" not in out and out["summary"].startswith("no warnings from 0 of 7 signals")


def test_signals_read_the_other_sections() -> None:
    change = SimpleNamespace(without_runtime_evidence={"src/x.go": "no test runner configured"},
                             impact=lambda: SimpleNamespace(unknowns=[]))
    sections = {
        "test_gaps": {"files": {"src/a.py": {"lines": [3, 4], "changed_lines": 5}}, "summary": "..."},
        "changed_symbols": {"untested": [], "symbols": [], "summary": "..."},
        "freshness": {"commits_behind": 12, "stale": True, "stale_after": 10, "summary": "..."},
        "cross_repo": {"repos": [{"name": "web", "status": "not-synced", "tests": {}}], "summary": "..."},
        "change_risk": {"q": 0.02, "alpha": 0.1, "above_target": False, "summary": "..."},
    }
    out = trust.contribute(_ctx(sections, change))
    assert _status(out) == {"test_gaps": "warning", "changed_symbols": "ok", "weakcheck": "unknown",
                            "freshness": "warning", "unknowns": "warning", "cross_repo": "warning",
                            "change_risk": "ok"}
    gaps = next(s for s in out["signals"] if s["signal"] == "test_gaps")
    assert gaps["evidence"] == {"src/a.py": [3, 4]} and "2 changed lines" in gaps["text"]
    assert out["warnings"] == ["test_gaps", "freshness", "unknowns", "cross_repo"]


def test_a_failed_section_is_unknown_not_ok() -> None:
    out = trust.contribute(_ctx({"change_risk": {"error": "ValueError: x", "summary": "section failed: x"}}))
    assert _status(out)["change_risk"] == "unknown"


def test_select_reports_trust_after_the_other_sections(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    main(["-C", str(toy_repo), "record"])
    p = toy_repo / "src/shop/price.py"
    p.write_text(p.read_text().replace('i["price"]', 'i["price"] * 1'))
    with Engine(toy_repo) as eng:
        d = eng.select()
    t = d.extras["trust"]
    assert _status(t)["test_gaps"] == "ok" and _status(t)["change_risk"] in ("ok", "warning")
    assert list(d.extras)[-1] == "trust" and d.selected                        # the selection is unchanged by it


def test_malformed_sections_give_unknown_not_a_failed_section() -> None:
    out = trust.contribute(_ctx({"change_risk": {"q": 0.5, "above_target": True, "summary": "..."},
                                 "test_gaps": {"files": {"src/a.py": [1, 2], "src/b.py": {"lines": [7]}}}}))
    assert _status(out)["change_risk"] == "unknown" and _status(out)["test_gaps"] == "warning"
    gaps = next(s for s in out["signals"] if s["signal"] == "test_gaps")
    assert gaps["evidence"] == {"src/b.py": [7]}


def test_trust_reaches_explain_and_the_dashboard_api(toy_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """`explain` and `GET /api/decisions/{id}` show the stored section; it is not uploaded (it names repositories)."""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from codetwin import report
    from codetwin.server.app import create_app

    main(["-C", str(toy_repo), "init"])
    main(["-C", str(toy_repo), "record"])
    p = toy_repo / "src/shop/price.py"
    p.write_text(p.read_text().replace('i["price"]', 'i["price"] * 1'))
    with Engine(toy_repo) as eng:
        d = eng.select()
    capsys.readouterr()
    main(["-C", str(toy_repo), "explain"])
    shown = json.loads(capsys.readouterr().out)["extras"]["trust"]
    detail = TestClient(create_app(toy_repo)).get(f"/api/decisions/{d.id}").json()
    assert detail["sections"] == {"trust": shown} and len(shown["signals"]) == 7
    assert "trust" not in report.publishable()
