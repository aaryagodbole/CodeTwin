"""`codetwin newtests` / `check_new_tests` (#124): new tests run on the base commit."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from codetwin.cli import main
from codetwin.engine import Engine
from codetwin.evidence.new_tests import check_new_tests


def _recorded(repo: Path) -> None:
    main(["-C", str(repo), "init"])
    main(["-C", str(repo), "record"])


def test_a_new_test_of_new_behaviour_fails_on_the_base_and_an_old_one_passes(
    toy_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _recorded(toy_repo)
    price = toy_repo / "src/shop/price.py"
    price.write_text("def total(items):\n    return sum(i['price'] * i.get('qty', 1) for i in items)\n")
    (toy_repo / "tests/test_qty.py").write_text(
        "from shop.price import total\n\ndef test_qty():\n    assert total([{'price': 2, 'qty': 3}]) == 6\n")
    (toy_repo / "tests/test_again.py").write_text(
        "from shop.price import total\n\ndef test_plain():\n    assert total([{'price': 2}]) == 2\n")
    (toy_repo / "src/shop/extra.py").write_text("def gift():\n    return 0\n")    # added source: removed for base
    (toy_repo / "tests/test_gift.py").write_text("from shop.extra import gift\n\ndef test_gift():\n    assert gift() == 0\n")
    with Engine(toy_repo) as eng:
        res = check_new_tests(eng.change(), timeout=120)
    assert res["fail_on_base"] == ["tests/test_qty.py"]
    assert res["pass_on_base"] == ["tests/test_again.py"]
    assert res["not_loaded"] == ["tests/test_gift.py"]          # imports a module the change adds
    assert price.read_text().startswith("def total(items):\n    return sum(i['price'] * ")   # the tree is untouched
    capsys.readouterr()
    assert main(["-C", str(toy_repo), "newtests", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["fail_on_base"] == ["tests/test_qty.py"]


def test_a_change_without_test_files_runs_nothing(toy_repo: Path) -> None:
    _recorded(toy_repo)
    p = toy_repo / "src/shop/price.py"
    p.write_text(p.read_text().replace('i["price"]', 'i["price"] * 1'))
    with Engine(toy_repo) as eng:
        res = check_new_tests(eng.change())
    assert res == {"fail_on_base": [], "pass_on_base": [], "not_loaded": [], "summary": "no changed test files"}


def test_verify_change_adds_new_tests_only_when_asked(toy_repo: Path) -> None:
    from codetwin.mcp_tools import verify_change

    class FakeMCP:
        def tool(self):
            return lambda fn: setattr(self, fn.__name__, fn) or fn

    _recorded(toy_repo)
    (toy_repo / "tests/test_again.py").write_text(
        "from shop.price import total\n\ndef test_plain():\n    assert total([{'price': 2}]) == 2\n")
    mcp = FakeMCP()
    verify_change.register(mcp, str(toy_repo))
    assert "new_tests" not in mcp.verify_change()
    out = mcp.verify_change(check_new_tests=True)
    assert out["new_tests"]["pass_on_base"] == ["tests/test_again.py"] and out["decision"] in ("proceed", "run_more")


def test_restored_base_files_keep_their_bytes(toy_repo: Path, tmp_path: Path) -> None:
    """The base version is written as git stores it (no newline translation), and a renamed file is undone."""
    from types import SimpleNamespace

    from codetwin.evidence.new_tests import _restore

    work = tmp_path / "work"
    (work / "src/shop").mkdir(parents=True)
    (work / "src/shop/cost.py").write_text("moved\n")
    base = __import__("subprocess").run(["git", "-C", str(toy_repo), "rev-parse", "HEAD"], capture_output=True,
                                        text=True, check=True).stdout.strip()
    _restore(toy_repo, work, base, "src/shop/cost.py", SimpleNamespace(status="R", old_path="src/shop/price.py"))
    assert not (work / "src/shop/cost.py").exists()
    blob = __import__("subprocess").run(["git", "-C", str(toy_repo), "show", f"{base}:src/shop/price.py"],
                                        capture_output=True, check=True).stdout
    assert (work / "src/shop/price.py").read_bytes() == blob     # the blob, not the (CRLF on Windows) checkout
