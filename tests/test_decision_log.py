"""Decision log (#96, E1 to E4 of #71): the stored risk describes the stored selection, test-only changes and report
sections are stored, and migration 0005 keeps every existing decision."""
from __future__ import annotations

import json
import math
import sqlite3
import subprocess
from pathlib import Path

import pytest

from codetwin.change import ChangeContext
from codetwin.cli import main
from codetwin.engine import Engine
from codetwin.risk.residual import residual_risk
from codetwin.selection import decide
from codetwin.store import db as store_db
from codetwin.store.db import Store


def _engine(toy_repo: Path) -> Engine:
    main(["-C", str(toy_repo), "init"])
    main(["-C", str(toy_repo), "record"])
    return Engine(toy_repo)


def _edit_source(toy_repo: Path) -> None:
    p = toy_repo / "src/shop/price.py"
    p.write_text(p.read_text().replace('i["price"]', 'i["price"] * 1'))


# ----------------------------------------------------------------------------------------- E1: abstain to broader
def test_abstain_keeps_the_risk_before_and_stores_the_risk_of_what_runs() -> None:
    rows = {"a": {"forced": False, "cov_file": 1}, "b": {"forced": False, "cov_file": 0}}
    scores = {"a": 0.5, "b": 0.1}
    d = decide(rows, scores, set(), alpha=0.1)            # nothing selected: risk 55% > 10%, widen to file coverage
    assert d.decision == "abstain" and d.selected == {"a"}
    assert d.risk_before == pytest.approx(residual_risk(scores, set()))
    assert d.residual_risk == pytest.approx(residual_risk(scores, {"a"}))
    assert f"{d.risk_before:.1%}" in d.reasons[0] and f"{d.residual_risk:.1%}" in d.reasons[0]
    out = d.to_dict()
    assert out["risk_before"] == round(d.risk_before, 4) and out["residual_risk"] == round(d.residual_risk, 4)


def test_proceed_has_one_risk() -> None:
    d = decide({"a": {"forced": False, "cov_file": 1}}, {"a": 0.01}, {"a"}, alpha=0.1)
    assert d.decision == "proceed" and d.risk_before == d.residual_risk


# ------------------------------------------------------------------- E2: blind-evidence override, stored decision
def test_blind_override_stores_the_risk_of_every_test(toy_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _engine(toy_repo) as eng:
        _edit_source(toy_repo)
        monkeypatch.setattr(ChangeContext, "without_runtime_evidence",
                            property(lambda self: {"src/shop/price.py": "no test runner configured"}))
        d = eng.select()
        stored = eng.store.decision(eng.store.last_decision()["id"])
        assert stored["decision"] == "abstain" and set(stored["selected"]) == set(eng.store.scores(stored["id"]))
        recal = eng.ledger.state(eng.cfg.alpha).recalibrator
        assert stored["residual_risk"] == pytest.approx(residual_risk(eng.store.scores(stored["id"]),
                                                                      set(stored["selected"]), recal))
        assert stored["residual_risk"] == pytest.approx(d.residual_risk)
        assert stored["risk_before"] == pytest.approx(d.risk_before)
        # the reason keeps decide()'s sentence (risk_before vs target) and states the risk that was stored
        risk = [r for r in stored["reasons"] if r.startswith("estimated residual risk")]
        assert len(risk) == 1 and f"{d.risk_before:.1%}" in risk[0] and "target" in risk[0]
        assert f"running every test instead (estimated residual risk {stored['residual_risk']:.1%})" in risk[0]


def test_stored_decision_matches_the_returned_one(toy_repo: Path) -> None:
    with _engine(toy_repo) as eng:
        _edit_source(toy_repo)
        d = eng.select()
        stored = eng.store.decision(eng.store.last_decision()["id"])
        assert stored["decision"] == d.decision and set(stored["selected"]) == d.selected
        assert stored["residual_risk"] == pytest.approx(d.residual_risk)
        assert stored["risk_before"] == pytest.approx(d.risk_before)
        assert stored["reasons"] == d.reasons


# ----------------------------------------------------------------------------------- E3: change that edits tests only
def test_test_only_change_is_stored_and_teaches_no_calibration(toy_repo: Path) -> None:
    with _engine(toy_repo) as eng:
        t = toy_repo / "tests/test_price.py"
        t.write_text(t.read_text() + "\ndef test_more():\n    assert True\n")
        d = eng.select()
        assert d.mode == "no-source-change" and d.selected == {"tests/test_price.py"}
        last = eng.store.last_decision()
        assert last is not None and last["mode"] == "no-source-change" and last["selected"] == ["tests/test_price.py"]
        calib, recal = len(eng.store.calibration()), len(eng.store.recal_points())
        out = eng.learn()
        assert out["missed"] == [] and out["affected"] == ["tests/test_price.py"]
        assert eng.store.has_outcome(last["id"])
        assert (len(eng.store.calibration()), len(eng.store.recal_points())) == (calib, recal)
        assert eng.explain()["mode"] == "no-source-change"
        assert eng.store.counts()["labelled_decisions"] == 0   # taught calibration nothing, so not counted


def test_learn_refuses_a_test_only_decision_once_source_changed(toy_repo: Path) -> None:
    with _engine(toy_repo) as eng:
        t = toy_repo / "tests/test_price.py"
        t.write_text(t.read_text() + "\ndef test_more():\n    assert True\n")
        eng.select()
        _edit_source(toy_repo)                       # source edited after select, before learn
        with pytest.raises(RuntimeError, match="select` again"):
            eng.learn()
        assert not eng.store.has_outcome(eng.store.last_decision()["id"])


def test_learn_refuses_a_test_only_decision_once_another_test_changed(toy_repo: Path) -> None:
    with _engine(toy_repo) as eng:
        t = toy_repo / "tests/test_price.py"
        t.write_text(t.read_text() + "\ndef test_more():\n    assert True\n")
        eng.select()
        n = toy_repo / "tests/test_names.py"
        n.write_text(n.read_text() + "\ndef test_other():\n    assert True\n")
        with pytest.raises(RuntimeError, match="select` again"):
            eng.learn()


def test_learn_refuses_a_test_only_decision_once_a_selected_test_was_edited_again(toy_repo: Path) -> None:
    with _engine(toy_repo) as eng:
        t = toy_repo / "tests/test_price.py"
        t.write_text(t.read_text() + "\ndef test_more():\n    assert True\n")
        d = eng.select()
        assert d.selected == {"tests/test_price.py"} and d.extras["changed_tests"]["files"].keys() == d.selected
        t.write_text(t.read_text() + "\ndef test_again():\n    assert False\n")      # edited after select
        with pytest.raises(RuntimeError, match="select` again"):
            eng.learn()
        assert not eng.store.has_outcome(eng.store.last_decision()["id"])


def test_digests_are_kept_only_for_a_change_that_edits_only_tests(toy_repo: Path) -> None:
    with _engine(toy_repo) as eng:
        _edit_source(toy_repo)
        d = eng.select()
        assert d.mode != "no-source-change" and "files" not in d.extras["changed_tests"]


def test_learn_says_so_when_the_test_only_change_was_reverted(toy_repo: Path) -> None:
    with _engine(toy_repo) as eng:
        t = toy_repo / "tests/test_price.py"
        original = t.read_text()
        t.write_text(original + "\ndef test_more():\n    assert True\n")
        eng.select()
        t.write_text(original)
        with pytest.raises(RuntimeError, match="reverted"):
            eng.learn()
        assert not eng.store.has_outcome(eng.store.last_decision()["id"])


def test_learn_accepts_a_test_only_decision_when_the_tests_are_as_selected(toy_repo: Path) -> None:
    with _engine(toy_repo) as eng:
        t = toy_repo / "tests/test_price.py"
        t.write_text(t.read_text() + "\ndef test_more():\n    assert True\n")
        eng.select()
        assert eng.learn()["missed"] == []


@pytest.mark.parametrize("another_test", [False, True])
def test_a_test_only_decision_stored_before_the_section_is_still_checked_by_name(
        toy_repo: Path, another_test: bool) -> None:
    with _engine(toy_repo) as eng:
        t = toy_repo / "tests/test_price.py"
        t.write_text(t.read_text() + "\ndef test_more():\n    assert True\n")
        eng.select()
        eng.store.con.execute("update decision set extras = '{}' where id = (select max(id) from decision)")
        if another_test:                                      # a test file the decision did not see
            n = toy_repo / "tests/test_names.py"
            n.write_text(n.read_text() + "\ndef test_other():\n    assert True\n")
            with pytest.raises(RuntimeError, match="select` again"):
                eng.learn()
        else:
            assert eng.learn()["missed"] == []                # same files: accepted without digests


def test_a_clean_tree_stores_no_decision(toy_repo: Path) -> None:
    with _engine(toy_repo) as eng:
        _edit_source(toy_repo)
        eng.select()
        real = eng.store.last_decision()["id"]
        subprocess.run(["git", "checkout", "--", "."], cwd=toy_repo, check=True)
        assert eng.select().mode == "no-source-change"
        assert eng.store.last_decision()["id"] == real      # nothing stored for a clean tree
        # ... and run/learn refuse that older decision instead of using it for a tree it does not describe
        assert "no source change" in (eng.stale_decision(eng.store.last_decision()) or "")
        with pytest.raises(RuntimeError, match="no source change"):
            eng.learn()
        assert eng.store.decision(real)["missed"] is None   # stays without an outcome
    with pytest.raises(SystemExit, match="no source change"):
        main(["-C", str(toy_repo), "run"])


def test_other_source_edits_do_not_make_a_decision_stale(toy_repo: Path) -> None:
    # learn runs nightly or after merge, with other commits on top of the selected change: not refused
    with _engine(toy_repo) as eng:
        _edit_source(toy_repo)
        eng.select()
        last = eng.store.last_decision()
        assert eng.stale_decision(last) is None
        n = toy_repo / "src/shop/names.py"
        n.write_text(n.read_text().replace("name.title()", "name.title() + ''"))
        assert eng.stale_decision(last) is None


def test_run_without_the_decisions_base_still_runs(toy_repo: Path, monkeypatch, capsys) -> None:
    with _engine(toy_repo) as eng:
        _edit_source(toy_repo)
        eng.select()
    monkeypatch.setattr(Engine, "change", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("not in this repository")))
    assert main(["-C", str(toy_repo), "run"]) in (0, 1)
    assert "test file(s)" in capsys.readouterr().out


# ----------------------------------------------------------------------------------------------- E4: report sections
def test_report_sections_round_trip(toy_repo: Path) -> None:
    with _engine(toy_repo) as eng:
        _edit_source(toy_repo)
        d = eng.select()
        assert d.extras, "the toy change should produce report sections"
        stored = eng.store.decision(eng.store.last_decision()["id"])
        assert stored["extras"] == json.loads(json.dumps(store_db.finite_json(d.extras)))
        assert eng.explain()["extras"] == stored["extras"]


def test_extras_with_non_finite_numbers_are_stored_as_null(tmp_path: Path) -> None:
    with Store(tmp_path / "s.db") as s:
        did = s.save_decision(base="b" * 40, mode="calibrated", decision="proceed", selected=[],
                              extras={"x": {"v": math.inf, "w": [math.nan, 1.0], "tags": {"b", "a"}}})
        assert s.decision(did)["extras"] == {"x": {"v": None, "w": [None, 1.0], "tags": ["a", "b"]}}
        did = s.save_decision(base="b" * 40, mode="calibrated", decision="proceed", selected=[],
                              extras={"y": {"p": Path("src/a.py"), "f": frozenset({10, 2})}})
        assert s.decision(did)["extras"] == {"y": {"p": "src/a.py", "f": [2, 10]}}   # numbers in number order
        assert "extras" not in s.decisions()[0] or s.decisions()[0]["extras"] == {}   # listings skip the sections


class _Scalar:
    """Stands in for a numpy scalar: json cannot write it, `.item()` gives the Python value."""

    def __init__(self, v: object) -> None:
        self.v = v

    def item(self) -> object:
        return self.v

    def __float__(self) -> float:
        return float(self.v)  # type: ignore[arg-type]


def test_extras_keep_integer_and_bool_scalars(tmp_path: Path) -> None:
    with Store(tmp_path / "s.db") as s:
        did = s.save_decision(base="b" * 40, mode="calibrated", decision="proceed", selected=[],
                              extras={"x": {"n": _Scalar(5), "ok": _Scalar(True), "r": _Scalar(0.5)}})
        extras = s.decision(did)["extras"]
        assert extras == {"x": {"n": 5, "ok": True, "r": 0.5}}
        assert extras["x"]["ok"] is True and type(extras["x"]["n"]) is int


def test_damaged_extras_do_not_hide_the_decision(tmp_path: Path) -> None:
    with Store(tmp_path / "s.db") as s:
        did = s.save_decision(base="b" * 40, mode="calibrated", decision="proceed", selected=["t"],
                              extras={"x": {"summary": "ok"}})
        s.con.execute("update decision set extras='{not json' where id=?", (did,))
        d = s.decision(did)
        assert d is not None and d["decision"] == "proceed" and d["selected"] == ["t"] and d["extras"] == {}


# ---------------------------------------------------------------------------------------------------- migration 0005
def test_migration_0005_keeps_existing_decisions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "old.db"
    every = store_db._migrations()
    monkeypatch.setattr(store_db, "_migrations", lambda: [m for m in every if m[0] < "0005"])
    with Store(path) as s:
        ids = [s.save_decision(base="b" * 40, mode="calibrated", alpha=0.1, residual_risk=0.02, decision="proceed",
                               selected=["tests/a.py", "tests/b.py"], reasons=["r1", "r2"],
                               scores={"tests/a.py": 0.3, "tests/c.py": 0.1}) for _ in range(3)]
        s.save_outcome(ids[0], False)
        s.add_calibration(0.3, ids[0])
        # an orphan row from before (foreign keys off at the time) must not stop the migration
        s.con.execute("pragma foreign_keys = off")
        s.con.execute("insert into decision_outcome values (999, 0, 0)")
        s.con.execute("pragma foreign_keys = on")
        before = {t: s.con.execute(f"select count(*) from {t}").fetchone()[0]  # noqa: S608 (constant names)
                  for t in ("decision", "decision_selection", "decision_reason", "decision_score", "decision_outcome",
                            "calibration_point")}
    monkeypatch.setattr(store_db, "_migrations", lambda: every)
    with Store(path) as s:
        after = {t: s.con.execute(f"select count(*) from {t}").fetchone()[0] for t in before}  # noqa: S608
        assert after == before
        assert s.con.execute("pragma foreign_keys").fetchone()[0] == 1
        assert {r[0] for r in s.con.execute("pragma foreign_key_check")} == {"decision_outcome"}   # only the old orphan
        assert [d["id"] for d in s.decisions()] == sorted(ids, reverse=True)
        assert s.decision(ids[1])["reasons"] == ["r1", "r2"] and s.decision(ids[1])["risk_before"] is None
        assert len(s.labelled()) == 1
        # deleting a decision still cascades to its child rows (the rebuilt table keeps the references)
        s.con.execute("delete from decision where id=?", (ids[2],))
        assert s.con.execute("select count(*) from decision_selection where decision_id=?", (ids[2],)).fetchone()[0] == 0
        # the new mode is allowed, other modes are still refused
        assert s.save_decision(base="b" * 40, mode="no-source-change", decision="proceed", selected=[]) > 0
        with pytest.raises(sqlite3.IntegrityError):
            s.save_decision(base="b" * 40, mode="whatever", decision="proceed", selected=[])
