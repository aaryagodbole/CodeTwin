"""Tests for `codetwin doctor`."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from codetwin.cli import main


def _by_check(items: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    return {item["check"]: item for item in items}


def test_doctor_plain_folder_fails_git_and_config(tmp_path: Path, capsys: Any) -> None:
    """A plain folder reports git and config failures, skips dependent checks, and exits 1."""
    capsys.readouterr()
    assert main(["-C", str(tmp_path), "doctor", "--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    checks = _by_check(out)

    assert [item["check"] for item in out] == ["git", "config", "language", "evidence", "freshness", "extras"]
    assert checks["git"]["status"] == "fail"
    assert checks["git"]["fix"] == "run git init"
    assert checks["config"]["status"] == "fail"
    assert checks["config"]["fix"] == "run codetwin init"
    assert checks["language"]["status"] == "warn"
    assert checks["evidence"]["status"] == "warn"
    assert checks["freshness"]["status"] == "warn"
    assert checks["extras"]["status"] in ("ok", "warn")


def test_doctor_after_init_only_fails_evidence(toy_repo: Path, capsys: Any) -> None:
    """After `codetwin init` without `record`, doctor exits 1 with an evidence failure."""
    main(["-C", str(toy_repo), "init"])
    capsys.readouterr()
    assert main(["-C", str(toy_repo), "doctor", "--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    checks = _by_check(out)

    assert checks["git"]["status"] == "ok"
    assert checks["config"]["status"] == "ok"
    assert checks["language"]["status"] == "ok"
    assert checks["evidence"]["status"] == "fail"
    assert checks["evidence"]["fix"] == "run codetwin record"
    assert checks["freshness"]["status"] == "warn"


def test_doctor_after_init_and_record_exits_zero(toy_repo: Path, capsys: Any) -> None:
    """After `codetwin init` and `codetwin record`, all core checks are ok and doctor exits 0."""
    main(["-C", str(toy_repo), "init"])
    main(["-C", str(toy_repo), "record"])
    capsys.readouterr()
    assert main(["-C", str(toy_repo), "doctor", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    checks = _by_check(out)

    for name in ("git", "config", "language", "evidence", "freshness"):
        assert checks[name]["status"] == "ok"
        assert checks[name]["fix"] == ""
    assert "2 test files" in checks["evidence"]["message"]
