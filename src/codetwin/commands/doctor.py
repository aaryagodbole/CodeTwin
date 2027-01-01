"""`codetwin doctor`: check repository, configuration, evidence, freshness, and optional extras."""
from __future__ import annotations

import argparse
import importlib.util
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from .. import config
from ..engine import Engine
from ..report.freshness import contribute as check_freshness_report
from ._util import print_json

NAME, HELP, ORDER = "doctor", "check the setup and say what to fix", 5

_SYMBOLS = {"ok": "✓", "warn": "!", "fail": "✗"}
_ASCII_SYMBOLS = {"ok": "+", "warn": "!", "fail": "x"}


def _item(check: str, status: str, message: str, fix: str = "") -> dict[str, str]:
    return {"check": check, "status": status, "message": message, "fix": fix}


def _symbol(status: str) -> str:
    """Return ✓/!/✗ if the terminal encoding supports it, otherwise ASCII +/!/x."""
    sym = _SYMBOLS[status]
    enc = sys.stdout.encoding or "utf-8"
    try:
        sym.encode(enc)
    except (LookupError, UnicodeEncodeError):
        return _ASCII_SYMBOLS[status]
    return sym


def check_git(root: Path) -> dict[str, str]:
    """Check whether `root` is inside a git work tree."""
    try:
        r = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return _item("git", "fail", "git is not installed or not on PATH", "install git and ensure it is on PATH")
    if r.returncode == 0 and r.stdout.strip() == "true":
        return _item("git", "ok", "git repository")
    return _item("git", "fail", "not a git repository", "run git init")


def check_config(root: Path) -> tuple[dict[str, str], config.Config | None]:
    """Check whether `.codetwin.toml` exists and parses cleanly."""
    try:
        cfg = config.load(root)
    except FileNotFoundError:
        return _item("config", "fail", ".codetwin.toml not found", "run codetwin init"), None
    except Exception as e:  # noqa: BLE001 - report invalid config as a check failure, never a traceback
        return _item("config", "fail", f"invalid .codetwin.toml: {e}", "fix .codetwin.toml or run codetwin init"), None
    return _item("config", "ok", ".codetwin.toml loaded"), cfg


def check_language(cfg: config.Config) -> dict[str, str]:
    """Report configured language and verify that the tests folder exists."""
    tests_path = Path(cfg.root) / cfg.tests_dir
    if tests_path.is_dir():
        return _item("language", "ok", f"{cfg.language} (tests in {cfg.tests_dir})")
    return _item(
        "language",
        "warn",
        f"{cfg.language} (tests folder {cfg.tests_dir} not found)",
        f"create {cfg.tests_dir} or update tests_dir in .codetwin.toml",
    )


def check_evidence(root: Path) -> tuple[dict[str, str], str | None]:
    """Check that Engine opens and a complete recorded test run exists."""
    try:
        with Engine(root) as eng:
            run = eng.store.latest_run()
    except Exception as e:  # noqa: BLE001 - unknown language or broken store must be reported, not crash
        return _item("evidence", "fail", f"could not load engine: {e}", "check .codetwin.toml"), None
    if run is None:
        return _item("evidence", "fail", "no recorded test run", "run codetwin record"), None
    return _item("evidence", "ok", f"recorded {run.sha[:10]} ({len(run.durations)} test files)"), run.sha


def check_freshness(cfg: config.Config, sha: str) -> dict[str, str]:
    """Check recorded evidence freshness using the freshness report section."""
    try:
        res = check_freshness_report(SimpleNamespace(cfg=cfg, base=sha))  # type: ignore[arg-type]
    except Exception as e:  # noqa: BLE001 - report a git failure, do not crash
        return _item("freshness", "warn", f"could not check freshness: {e}", "check the git repository")
    summary = str(res["summary"])
    if res.get("stale"):
        return _item("freshness", "warn", summary, "run codetwin record")
    if res.get("commits_behind") is None:
        return _item("freshness", "warn", summary, "run codetwin record on the current checkout")
    return _item("freshness", "ok", summary)


def check_extras() -> dict[str, str]:
    """Check optional server and MCP dependencies via importlib.util.find_spec."""
    missing: list[str] = []
    fixes: list[str] = []
    if importlib.util.find_spec("fastapi") is None or importlib.util.find_spec("uvicorn") is None:
        missing.append("server (fastapi, uvicorn)")
        fixes.append('pip install "codetwin[server]"')
    if importlib.util.find_spec("mcp") is None:
        missing.append("mcp")
        fixes.append('pip install "codetwin[mcp]"')
    if missing:
        return _item("extras", "warn", f"optional extras not installed: {', '.join(missing)}", "; ".join(fixes))
    return _item("extras", "ok", "server (fastapi, uvicorn) and mcp installed")


def run_checks(root: Path) -> list[dict[str, str]]:
    """Run all doctor checks in order and respect dependencies between them."""
    git_res = check_git(root)
    cfg_res, cfg = check_config(root)

    if cfg is None:
        lang_res = _item("language", "warn", "skipped (no valid .codetwin.toml)")
        ev_res = _item("evidence", "warn", "skipped (no valid .codetwin.toml)")
        fresh_res = _item("freshness", "warn", "skipped (no valid .codetwin.toml)")
    else:
        lang_res = check_language(cfg)
        ev_res, sha = check_evidence(root)
        if git_res["status"] != "ok" or sha is None:
            fresh_res = _item("freshness", "warn", "skipped (requires git repository and recorded evidence)")
        else:
            fresh_res = check_freshness(cfg, sha)

    extras_res = check_extras()
    return [git_res, cfg_res, lang_res, ev_res, fresh_res, extras_res]


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--json", action="store_true", help="machine-readable JSON list of checks")


def run(args: argparse.Namespace) -> int:
    results = run_checks(Path(args.root))
    if args.json:
        print_json(results)
    else:
        for r in results:
            print(f"{_symbol(r['status'])} {r['check']}: {r['message']}")
            if r["fix"]:
                print(f"  {r['fix']}")
    return 1 if any(r["status"] == "fail" for r in results) else 0
