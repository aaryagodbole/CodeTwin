"""Tests for `codetwin decisions` command (table, --json, --csv, --limit, empty DB)."""
from __future__ import annotations

import csv
import io
import json
import math
from pathlib import Path

import pytest

from codetwin.cli import main
from codetwin.engine import Engine


def test_decisions_empty_db(toy_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["-C", str(toy_repo), "init"])
    capsys.readouterr()

    assert main(["-C", str(toy_repo), "decisions"]) == 0
    assert capsys.readouterr().out.strip() == "no decisions yet (run codetwin select)"

    assert main(["-C", str(toy_repo), "decisions", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []

    assert main(["-C", str(toy_repo), "decisions", "--csv"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines == ["id,recorded,base,mode,decision,residual_risk,missed,selected"]


def test_decisions_table_json_csv_and_limit(toy_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
        p = toy_repo / "src/shop/price.py"
        p.write_text(p.read_text().replace('i["price"]', 'i["price"] * 1'))
        eng.select()
    capsys.readouterr()

    # Table output before learn (missed: -)
    assert main(["-C", str(toy_repo), "decisions"]) == 0
    out = capsys.readouterr().out.strip()
    assert out.startswith("#1  ")
    assert "risk " in out
    assert "missed: -" in out
    assert ("proceed" in out) or ("abstain" in out)

    # JSON output
    assert main(["-C", str(toy_repo), "decisions", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 1
    assert rows[0]["id"] == 1
    assert rows[0]["decision"] in ("proceed", "abstain")
    assert rows[0]["missed"] is None

    # CSV output
    assert main(["-C", str(toy_repo), "decisions", "--csv"]) == 0
    csv_text = capsys.readouterr().out
    parsed = list(csv.reader(io.StringIO(csv_text)))
    assert parsed[0] == ["id", "recorded", "base", "mode", "decision", "residual_risk", "missed", "selected"]
    assert len(parsed) == 2
    assert parsed[1][0] == "1"
    assert parsed[1][4] in ("proceed", "abstain")
    assert parsed[1][6] == "-"

    # Learn + second decision (newest first, --limit, NaN risk safety, semicolon-joined selected in CSV)
    with Engine(toy_repo) as eng:
        eng.learn()
        sha = eng.store.latest_run_sha()
        assert sha is not None
        eng.store.save_decision(
            base=sha,
            mode="calibrated",
            alpha=0.05,
            alpha_t=0.05,
            threshold=math.nan,
            residual_risk=math.nan,
            decision="abstain",
            selected=["tests/test_a.py", "tests/test_b.py"],
            reasons=["weak evidence"],
        )
    capsys.readouterr()

    assert main(["-C", str(toy_repo), "decisions", "--limit", "1", "--json"]) == 0
    limited = json.loads(capsys.readouterr().out)
    assert len(limited) == 1
    assert limited[0]["id"] == 2
    assert limited[0]["residual_risk"] is None

    assert main(["-C", str(toy_repo), "decisions"]) == 0
    table_lines = capsys.readouterr().out.splitlines()
    assert len(table_lines) == 2
    assert table_lines[0].startswith("#2  ") and "risk -" in table_lines[0] and "2 tests" in table_lines[0]
    assert table_lines[1].startswith("#1  ") and "missed: no" in table_lines[1]

    assert main(["-C", str(toy_repo), "decisions", "--csv"]) == 0
    csv_rows = list(csv.reader(io.StringIO(capsys.readouterr().out)))
    assert csv_rows[1][0] == "2"
    assert csv_rows[1][5] == ""
    assert csv_rows[1][7] == "tests/test_a.py;tests/test_b.py"


def test_decisions_invalid_flags(toy_repo: Path) -> None:
    with pytest.raises(SystemExit):
        main(["-C", str(toy_repo), "decisions", "--limit", "0"])
    with pytest.raises(SystemExit):
        main(["-C", str(toy_repo), "decisions", "--json", "--csv"])
