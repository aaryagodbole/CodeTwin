"""Section: how far a green run of the selected tests can be trusted for this change, signal by signal (#123).

Each signal is `ok`, `warning` or `unknown`, with one plain sentence and the evidence it rests on. The signals reuse
what the other sections and the change already hold; this section runs no analysis of its own and never changes the
selection. There is deliberately no single score: none is supported by an evaluation yet (#123).

Signals: changed lines no test ran (`test_gaps`), changed symbols no test executed (`changed_symbols`), whether the
tests check the changed functions (`weakcheck`, not run by `select`), stale evidence (`freshness`), unknowns and
files without runtime evidence, connected repositories (`cross_repo`) and the change-level risk (`change_risk`).
"""
from __future__ import annotations

from typing import Any

NAME = "trust"
READS_SECTIONS = True     # runs after the other sections and reads their results (report.build)


def contribute(ctx) -> dict:
    s = ctx.sections or {}
    signals = [_gaps(s.get("test_gaps")), _symbols(s.get("changed_symbols")), _weak(),
               _freshness(s.get("freshness")), _unknowns(ctx), _cross_repo(s.get("cross_repo")),
               _risk(s.get("change_risk"))]
    warn = [x["signal"] for x in signals if x["status"] == "warning"]
    unknown = [x["signal"] for x in signals if x["status"] == "unknown"]
    if warn:
        summary = f"{len(warn)} of {len(signals)} signals warn ({', '.join(warn)})"
    else:
        summary = f"no warnings from {len(signals) - len(unknown)} of {len(signals)} signals"
    if unknown:
        summary += f"; {len(unknown)} unknown"
    return {"signals": signals, "warnings": warn, "unknown": unknown, "summary": summary}


def _signal(name: str, status: str, text: str, evidence: Any = None) -> dict:
    return {"signal": name, "status": status, "text": text, "evidence": evidence}


def _usable(sec: Any) -> bool:
    return isinstance(sec, dict) and "error" not in sec


def _gaps(sec: Any) -> dict:
    if not _usable(sec) or not isinstance(sec.get("files"), dict):
        return _signal("test_gaps", "unknown", "changed lines were not compared with the recorded coverage")
    files = sec["files"]
    n = sum(len(v.get("lines", [])) for v in files.values() if isinstance(v, dict))
    if n:
        return _signal("test_gaps", "warning", f"{n} changed lines ran under no test before the change, so a green "
                       "run says nothing about them",
                       {f: v.get("lines", []) for f, v in files.items() if isinstance(v, dict)})
    return _signal("test_gaps", "ok", "every changed line ran under some test before the change")


def _symbols(sec: Any) -> dict:
    if not _usable(sec) or not isinstance(sec.get("untested"), list):
        return _signal("changed_symbols", "unknown", "changed functions were not matched with the tests that ran them")
    if sec["untested"]:
        return _signal("changed_symbols", "warning", f"{len(sec['untested'])} changed functions or classes were run "
                       "by no test before the change", sec["untested"])
    return _signal("changed_symbols", "ok", "every changed function or class was run by some test")


def _weak() -> dict:
    return _signal("weakcheck", "unknown", "whether the tests check the changed functions (not only run them) is "
                   "not known; `codetwin weakcheck` runs that check")


def _freshness(sec: Any) -> dict:
    if _usable(sec) and sec.get("stale") and sec.get("commits_behind") is None:    # stale, though not countable
        return _signal("freshness", "warning", str(sec.get("summary") or "the recorded evidence is stale"))
    if not _usable(sec) or sec.get("commits_behind") is None:
        return _signal("freshness", "unknown", "how old the recorded evidence is is not known")
    behind = sec["commits_behind"]
    if sec.get("stale"):
        return _signal("freshness", "warning", f"the recorded run is {behind} commits behind; coverage may have "
                       "moved since, run `codetwin record`", {"commits_behind": behind})
    return _signal("freshness", "ok", f"the recorded run is {behind} commits behind", {"commits_behind": behind})


def _unknowns(ctx) -> dict:
    change = getattr(ctx, "change", None)
    if change is None:
        return _signal("unknowns", "unknown", "the change's unresolved links were not available")
    blind = dict(change.without_runtime_evidence)
    unknowns = list(change.impact().unknowns)
    if blind or unknowns:
        return _signal("unknowns", "warning", f"{len(unknowns)} links the analysis cannot follow and {len(blind)} "
                       "files without runtime evidence: tests reached only through them may be missing",
                       {"unknowns": unknowns[:20], "without_runtime_evidence": blind})
    return _signal("unknowns", "ok", "no unresolved links and runtime evidence for every changed file")


def _cross_repo(sec: Any) -> dict:
    if not _usable(sec) or not isinstance(sec.get("repos"), list):
        return _signal("cross_repo", "unknown", "connected repositories were not analysed")
    repos = [r for r in sec["repos"] if isinstance(r, dict)]
    if not repos:
        return _signal("cross_repo", "ok", "no connected repositories")
    not_analysed = [r.get("name") for r in repos if r.get("status") != "analysed"]
    tests = {r.get("name"): sorted(r.get("tests") or {}) for r in repos if r.get("tests")}
    if not_analysed or tests:
        parts = []
        if not_analysed:
            parts.append(f"{len(not_analysed)} connected repositories could not be analysed")
        if tests:
            parts.append(f"{sum(len(v) for v in tests.values())} tests in connected repositories may be affected "
                         "and are not part of this run")
        return _signal("cross_repo", "warning", "; ".join(parts), {"not_analysed": not_analysed, "tests": tests})
    return _signal("cross_repo", "ok", f"{len(repos)} connected repositories analysed, none affected")


def _risk(sec: Any) -> dict:
    if not _usable(sec) or not isinstance(sec.get("q"), (int, float)) or not isinstance(sec.get("alpha"), (int, float)):
        return _signal("change_risk", "unknown", "the change-level risk was not estimated")
    q, alpha = sec["q"], sec.get("alpha")
    if sec.get("above_target"):
        return _signal("change_risk", "warning", f"the estimated chance that this change breaks a skipped test "
                       f"({q:.1%}) is above the target ({alpha:.0%})", {"q": q, "alpha": alpha})
    return _signal("change_risk", "ok", f"estimated change-level risk {q:.1%} is within the target", {"q": q, "alpha": alpha})
