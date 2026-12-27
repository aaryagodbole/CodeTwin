"""The Change module: one baseline rule, parsed once, history bounded at the base."""
from __future__ import annotations

from pathlib import Path

import pytest

from codetwin.cli import main
from codetwin.engine import Engine


def _recorded(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    main(["-C", str(toy_repo), "record"])
    p = toy_repo / "src/shop/price.py"
    p.write_text(p.read_text() + "\n# changed\n")


def test_the_working_tree_is_parsed_once_per_change(toy_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _recorded(toy_repo)
    with Engine(toy_repo) as eng:
        calls = []
        real = eng.lang.facts
        monkeypatch.setattr(eng.lang, "facts", lambda: calls.append(1) or real())
        eng.select()                     # features, impact, every report section
        assert len(calls) == 1


def test_selection_and_impact_use_the_same_base(toy_repo: Path) -> None:
    _recorded(toy_repo)
    with Engine(toy_repo) as eng:
        ch = eng.change()
        assert ch.base == eng.store.latest_run_sha() and ch.source_files == ["src/shop/price.py"]
        assert ch.impact().tests


def test_without_a_recording(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        with pytest.raises(RuntimeError, match="no recorded run yet"):
            eng.change()
        ch = eng.change(require_run=False)
        assert ch.base == "HEAD" and ch.prev is None and ch.impact(["src/shop/price.py"]).tests is not None


def test_select_fits_the_recalibration_once(toy_repo: Path, monkeypatch) -> None:
    """The change_risk section uses the recalibrator `select` fitted instead of reading and fitting it again (#102)."""
    from codetwin.risk import residual

    _recorded(toy_repo)
    fits: list[int] = []
    real = residual.Recalibrator.fit
    monkeypatch.setattr(residual.Recalibrator, "fit", lambda self, *a, **k: fits.append(1) or real(self, *a, **k))
    with Engine(toy_repo) as eng:
        d = eng.select()
    assert "q" in d.extras["change_risk"] and len(fits) == 1


def test_the_base_run_is_read_only_when_a_caller_needs_it(toy_repo: Path, monkeypatch) -> None:
    """`change()` checks that the run exists without loading its coverage; `prev` loads it once, on use (#111)."""
    _recorded(toy_repo)
    with Engine(toy_repo) as eng:
        loads: list[str] = []
        real = eng.store.get_run
        monkeypatch.setattr(eng.store, "get_run", lambda sha: loads.append(sha) or real(sha))
        ch = eng.change()
        assert ch.base == eng.recorded_base() and loads == []
        first = ch.prev
        assert first is not None and ch.prev is first and loads == [ch.base]     # the second use loads nothing
        with pytest.raises(RuntimeError, match="no recorded run for"):
            eng.change("0" * 40)
        assert eng.change("0" * 40, require_run=False).prev is None

def test_a_recorded_commit_that_is_gone_asks_for_a_new_recording(toy_repo: Path, monkeypatch) -> None:
    """A squashed and garbage-collected base used to end in a raw `git diff ... failed` (#107)."""
    from codetwin.evidence import diff

    _recorded(toy_repo)
    with Engine(toy_repo) as eng:
        monkeypatch.setattr(diff, "commit_exists", lambda *_: False)
        with pytest.raises(RuntimeError, match="run `codetwin record` again"):
            eng.change()
        assert eng.change(require_run=False).base
        monkeypatch.undo()
        with pytest.raises(RuntimeError, match="is not in this repository"):
            _ = eng.change("0" * 40, require_run=False).diff

