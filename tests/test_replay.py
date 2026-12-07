"""Replaying labelled history under other risk targets (risk/replay.py)."""
import math

import pytest

from codetwin.risk import replay


def _change(i: int, scores: dict[str, float], affected: set[str], selected: set[str], forced=frozenset()) -> dict:
    return {"id": i, "base": "b", "verdict": "proceed", "missed": bool(affected - selected), "selected": selected,
            "scores": scores, "forced": set(forced), "affected": affected}


def test_uncalibrated_changes_use_the_fixed_threshold_and_count_misses() -> None:
    # alpha 0.5 needs 2 earlier changes before CRC applies, so both changes use threshold 0.5
    cs = [_change(1, {"a": 0.9, "b": 0.2}, {"b"}, {"a"}), _change(2, {"a": 0.9, "b": 0.2}, set(), {"a"})]
    r = replay.replay(cs, 0.5, {"b": {"a": 1.0, "b": 3.0}})
    assert r["misses"] == 1 and r["miss_rate"] == 0.5
    assert r["run_share"] == 0.5 and r["seconds_share"] == pytest.approx(2 / 8)


def test_forced_tests_always_run_and_a_strict_target_runs_more() -> None:
    cs = [_change(i, {"f": 0.0, "a": 0.6, "b": 0.3}, {"b"} if i % 2 else set(), {"f", "a"}, {"f"})
          for i in range(40)]
    loose, strict = replay.replay(cs, 0.5, {}), replay.replay(cs, 0.05, {})
    assert strict["run_share"] >= loose["run_share"] and strict["misses"] <= loose["misses"]
    assert loose["seconds_share"] is None                     # no durations recorded: no time share
    assert replay._min_affected(cs[0]) == math.inf and replay._min_affected(cs[1]) == 0.3


def test_actual_reports_what_ran_against_the_full_suite() -> None:
    [a] = replay.actual([_change(7, {"a": 0.9, "b": 0.2}, set(), {"a"})], {"b": {"a": 1.5, "b": 2.0}})
    assert a == {"id": 7, "verdict": "proceed", "missed": False, "ran": 1, "total": 2, "ran_seconds": 1.5,
                 "total_seconds": 3.5}


def test_engine_history_reads_commits(toy_repo) -> None:
    # `--format=@@` is rejected by newer git ("invalid --pretty format"); the error was swallowed, so the co-change
    # feature silently saw no history. tformat: works on every git version.
    from codetwin.cli import main
    from codetwin.engine import Engine
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        [files] = eng.history()
    assert "src/shop/price.py" in files
