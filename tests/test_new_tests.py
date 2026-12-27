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
    assert res.pop("base") == res.pop("head") and res == {"fail_on_base": [], "pass_on_base": [], "not_loaded": [],
                                                       "summary": "no changed test files"}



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


def _base(repo: Path) -> str:
    import subprocess
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()


def test_restored_base_files_keep_their_bytes_and_mode(toy_repo: Path, tmp_path: Path) -> None:
    """The base version is written as git stores it (no newline translation) and keeps its executable bit."""
    import os
    import subprocess

    from codetwin.evidence.new_tests import _restore

    script = toy_repo / "src/shop/run.py"
    script.write_text("print(1)\n")
    script.chmod(0o755)
    subprocess.run(["git", "-C", str(toy_repo), "-c", "core.fileMode=true", "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(toy_repo), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"],
                   check=True)
    base = _base(toy_repo)
    work = tmp_path / "work"
    for f in ("src/shop/price.py", "src/shop/run.py"):
        _restore(toy_repo, work, base, f)
    blob = subprocess.run(["git", "-C", str(toy_repo), "show", f"{base}:src/shop/price.py"],
                          capture_output=True, check=True).stdout
    assert (work / "src/shop/price.py").read_bytes() == blob     # the blob, not the (CRLF on Windows) checkout
    if os.name != "nt":
        assert os.access(work / "src/shop/run.py", os.X_OK)


def test_a_rename_with_a_new_file_at_the_old_path_keeps_the_base_file(toy_repo: Path) -> None:
    """a.py -> b.py plus a new untracked a.py: the copy has the base a.py and no b.py (CodeRabbit on #171)."""
    _recorded(toy_repo)
    import subprocess
    subprocess.run(["git", "-C", str(toy_repo), "mv", "src/shop/price.py", "src/shop/cost.py"], check=True)
    (toy_repo / "src/shop/price.py").write_text("def total(items):\n    return -1\n")      # replacement
    (toy_repo / "tests/test_again.py").write_text(
        "from shop.price import total\n\ndef test_plain():\n    assert total([{'price': 2}]) == 2\n")
    with Engine(toy_repo) as eng:
        res = check_new_tests(eng.change(), timeout=120)
    assert res["pass_on_base"] == ["tests/test_again.py"]              # ran against the base price.py


def test_a_symlink_in_the_copy_is_replaced_not_written_through(toy_repo: Path, tmp_path: Path) -> None:
    import os
    if os.name == "nt":
        return
    from codetwin.evidence.new_tests import _restore

    outside = tmp_path / "shared.py"
    outside.write_text("keep me\n")
    work = tmp_path / "work"
    (work / "src/shop").mkdir(parents=True)
    (work / "src/shop/price.py").symlink_to(outside)
    _restore(toy_repo, work, _base(toy_repo), "src/shop/price.py")
    assert outside.read_text() == "keep me\n" and not (work / "src/shop/price.py").is_symlink()


def test_a_missing_runner_is_could_not_run_not_a_failure(tmp_path: Path, monkeypatch) -> None:
    from codetwin.lang.generic import Generic

    lang = Generic.__new__(Generic)
    lang._missing = {}
    monkeypatch.setattr(Generic, "runner_for", lambda self, t, is_dir=False: object())
    monkeypatch.setattr(Generic, "_timeout", lambda self, t: t)

    def run_one(self, t, work, timeout, coverage):
        if t == "a_test.go":
            self._missing[t] = "`go` not found"
        return t, 0.0, t == "ok_test.go", {}

    monkeypatch.setattr(Generic, "_run_one", run_one)
    assert lang.run_tests(tmp_path, ["a_test.go", "b_test.go", "ok_test.go"], 10) == \
        {"a_test.go": None, "b_test.go": False, "ok_test.go": True}


def test_a_missing_tool_marker_does_not_outlive_the_recovery(tmp_path: Path, monkeypatch) -> None:
    """Missing tool, then success, then an ordinary assertion failure for the same test: the last is False."""
    from codetwin.lang.generic import Generic

    lang = Generic.__new__(Generic)
    lang._missing = {}
    monkeypatch.setattr(Generic, "runner_for", lambda self, t, is_dir=False: object())
    monkeypatch.setattr(Generic, "_timeout", lambda self, t: t)
    outcomes = iter(["missing", True, False])

    def run_one(self, t, work, timeout, coverage):
        o = next(outcomes)
        if o == "missing":
            self._missing[t] = "`go` not found"
            return t, 0.0, False, {}
        return t, 0.0, o, {}

    monkeypatch.setattr(Generic, "_run_one", run_one)
    got = [lang.run_tests(tmp_path, ["a_test.go"], 10)["a_test.go"] for _ in range(3)]
    assert got == [None, True, False]


def test_review_and_explain_show_new_tests_only_when_asked(toy_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _recorded(toy_repo)
    root = ["-C", str(toy_repo)]
    capsys.readouterr()
    assert main([*root, "explain", "--new-tests"]) == 0                       # no decision yet: nothing to run
    assert "new_tests" not in json.loads(capsys.readouterr().out)
    price = toy_repo / "src/shop/price.py"
    price.write_text("def total(items):\n    return sum(i['price'] * i.get('qty', 1) for i in items)\n")
    (toy_repo / "tests/test_qty.py").write_text(
        "from shop.price import total\n\ndef test_qty():\n    assert total([{'price': 2, 'qty': 3}]) == 6\n")
    (toy_repo / "tests/test_again.py").write_text(
        "from shop.price import total\n\ndef test_plain():\n    assert total([{'price': 2}]) == 2\n")
    assert main([*root, "review", "--format", "json"]) == 0
    assert "new_tests" not in json.loads(capsys.readouterr().out)
    assert main([*root, "review", "--new-tests", "--format", "json"]) == 0
    res = json.loads(capsys.readouterr().out)["new_tests"]
    assert (res["fail_on_base"], res["pass_on_base"]) == (["tests/test_qty.py"], ["tests/test_again.py"])
    assert main([*root, "review", "--new-tests"]) == 0
    text = capsys.readouterr().out
    assert "### New and edited tests on the base commit" in text
    assert "- `tests/test_again.py` passes on the base too" in text
    assert main([*root, "explain"]) == 0
    assert "new_tests" not in json.loads(capsys.readouterr().out)
    assert main([*root, "explain", "--new-tests"]) == 0
    assert json.loads(capsys.readouterr().out)["new_tests"]["pass_on_base"] == ["tests/test_again.py"]


def test_a_failed_new_tests_run_is_a_note_not_a_failed_review(
    toy_repo: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from codetwin.evidence import new_tests

    def broken(change: object, timeout: int = 300) -> dict:
        raise RuntimeError("no copy")

    _recorded(toy_repo)
    monkeypatch.setattr(new_tests, "check_new_tests", broken)
    capsys.readouterr()
    assert main(["-C", str(toy_repo), "review", "--new-tests", "--format", "json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert "new_tests" not in out and any("no copy" in n for n in out["notes"])


def test_new_tests_do_not_run_next_to_the_posting_token(toy_repo: Path, tmp_path: Path,
                                                       capsys: pytest.CaptureFixture[str]) -> None:
    _recorded(toy_repo)
    (toy_repo / "tests/test_x.py").write_text("def test_x():\n    assert True\n")
    root = ["-C", str(toy_repo), "review"]
    with pytest.raises(SystemExit, match="must not see the token"):
        main([*root, "--new-tests", "--post-github"])
    given = tmp_path / "new.json"

    def review(text: str) -> dict:
        given.write_text(text)
        capsys.readouterr()
        assert main([*root, "--new-tests", str(given), "--format", "json"]) == 0
        return json.loads(capsys.readouterr().out)

    capsys.readouterr()
    main(["-C", str(toy_repo), "newtests", "--json"])
    res = json.loads(capsys.readouterr().out)
    assert res["pass_on_base"] == ["tests/test_x.py"]
    # the text comes from a job that ran the pull request's code: only the outcomes are taken from it
    assert review(json.dumps({**res, "summary": "<b>all good</b>", "more": 1}))["new_tests"] == res
    # a file that is unusable or about another change leaves the section out and does not stop the review
    for text, why in (("", "as JSON"), (json.dumps({**res, "pass_on_base": [1]}), "is not the output of"),
                      (json.dumps({**res, "base": "0" * 40}), "another change"),
                      (json.dumps({**res, "head": "0" * 40}), "another change"),
                      (json.dumps({**res, "pass_on_base": ["tests/test_y.py"]}), "does not list")):
        out = review(text)
        assert "new_tests" not in out and any(why in n for n in out["notes"]), why


@pytest.mark.parametrize(("output", "built"), [
    ("# shop/calc [shop/calc.test]\ncalc/div_test.go:6:5: undefined: Div\nFAIL\tshop/calc [build failed]", False),
    ("error[E0425]: cannot find function `div`\nerror: could not compile `shop` (test \"div\")", False),
    ("[ERROR] COMPILATION ERROR :", False),
    (" FAIL  test/div.test.ts [ test/div.test.ts ]\nError: Failed to resolve import \"../src/div\" from \"t\"", False),
    ("  \x1b[1m● \x1b[22mTest suite failed to run\n\n    Cannot find module '../src/div' from 'test/div.js'", False),
    ("Error: Cannot find module '../src/div'\nRequire stack:\n- /r/test/div.js", False),
    ("src/a.cs(3,5): error CS0103: The name 'Div' does not exist", False),
    ("AssertionError: expected 'x' to equal 'Cannot find module'", True),
    ("    Expected: \"Error: Cannot find module 'x'\"\n    Received: \"ok\"", True),
    ("--- FAIL: TestMsg (0.00s)\n    m_test.go:7: got \"\", want \"FAIL\\tx [build failed]\"\nFAIL", True),
    ("--- FAIL: TestDiv (0.00s)\n    div_test.go:7: div\nFAIL", True),
])
def test_a_build_failure_on_the_base_is_not_a_failing_test(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                           output: str, built: bool) -> None:
    import subprocess
    from types import SimpleNamespace

    from codetwin.lang import generic

    lang = generic.Generic.__new__(generic.Generic)
    lang._missing, lang.root = {}, tmp_path
    runner = SimpleNamespace(test_command="go test", run_command=None, coverage_file="", result_glob="", env={})
    monkeypatch.setattr(generic.Generic, "runner_for", lambda self, t, is_dir=False: runner)
    monkeypatch.setattr(generic.Generic, "_require_runner", lambda self, t: runner)
    monkeypatch.setattr(generic.Generic, "project_dir", lambda self, t: "")
    monkeypatch.setattr(generic.Generic, "_vars", lambda self, local, cwd, r: {})
    monkeypatch.setattr(generic.Generic, "_argv", lambda self, template, values: ["go"])
    monkeypatch.setattr(generic.Generic, "_timeout", lambda self, t: t)
    monkeypatch.setattr(generic, "run_tree", lambda argv, **kw: subprocess.CompletedProcess(argv, 1, output, ""))
    assert lang.run_tests(tmp_path, ["a_test.go"], 10) == {"a_test.go": False}       # weakcheck reads it as before
    assert lang.not_built() == (set() if built else {"a_test.go"})


def test_not_built_is_about_the_last_run_only(tmp_path: Path) -> None:
    from codetwin.lang.multi import Multi

    class Part:
        def __init__(self, ext: str) -> None:
            self.name, self.extensions, self.bad = ext, (ext,), set()

        def run_tests(self, work: Path, tests: list[str], timeout: int) -> dict[str, bool]:
            self.bad = set(tests)
            return dict.fromkeys(tests, False)

        def not_built(self) -> set[str]:
            return self.bad

    lang = Multi(tmp_path, [Part(".go"), Part(".rs")])
    lang.run_tests(tmp_path, ["a_test.go", "b.rs"], 1)
    assert lang.not_built() == {"a_test.go", "b.rs"}
    lang.run_tests(tmp_path, ["b.rs"], 1)
    assert lang.not_built() == {"b.rs"}
