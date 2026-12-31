from codetwin.cli import main
from codetwin.engine import Engine
from codetwin.evidence.model import FileFacts
from codetwin.evidence.model import TestRun as Run
from codetwin.kg import build, from_engine
from codetwin.kg.unreached import unreached


def _graph(extra=None, run=True, history=()):
    static = {
        "src/used.py": FileFacts(deps=[], symbols=[["f", "function", 1, 3]]),
        "src/app.py": FileFacts(deps=["src/used.py"], symbols=[["g", "function", 1, 2]]),
        "src/orphan.py": FileFacts(symbols=[["old", "function", 1, 4], ["Old", "class", 6, 9], ["Old.m", "method", 7, 9]]),
        "src/__init__.py": FileFacts(),
        "tests/test_app.py": FileFacts(deps=["src/app.py"]),
    }
    static.update(extra or {})
    r = Run("abc", durations={"tests/test_app.py": 0.1},
            covered={"tests/test_app.py": {"src/app.py": [1, 2], "src/used.py": [1]}})
    return build(static, r if run else None, history, is_test=lambda p: p.startswith("tests/"))


def test_only_a_file_without_any_link_is_a_candidate() -> None:
    out = unreached(_graph())
    assert out["usable"]
    assert [c["file"] for c in out["candidates"]] == ["src/orphan.py"]
    c = out["candidates"][0]
    assert c["symbols"] == ["Old", "Old.m", "old"] and "imports" in c["checked"] and "loads_by_name" in c["checked"]
    assert out["tests_in_run"] == 1 and out["history_commits"] == 0       # how much evidence stands behind the list
    # __init__.py is imported or covered in real projects: only a file that would be listed is "excluded"
    assert [e["file"] for e in out["excluded"]] == ["src/__init__.py"]
    used = {"src/pkg/__init__.py": FileFacts(), "src/pkg/m.py": FileFacts(deps=["src/pkg/__init__.py"])}
    assert all(e["file"] != "src/pkg/__init__.py" for e in unreached(_graph(used))["excluded"])


def test_each_link_keeps_a_file_off_the_list() -> None:
    # committed together with another file, or imported by one, keeps it off the list
    h = [["src/orphan.py", "src/used.py"]] * 2
    assert unreached(_graph(history=h))["candidates"] == []
    imp = {"src/other.py": FileFacts(deps=["src/orphan.py"])}
    assert "src/orphan.py" not in [c["file"] for c in unreached(_graph(imp))["candidates"]]


def test_a_dynamic_call_blocks_listing() -> None:
    # getattr with a computed name inside the file itself
    own = {"src/orphan.py": FileFacts(symbols=[["old", "function", 1, 4]], dynamic=["getattr-dynamic"], dyn_lines=[2])}
    assert unreached(_graph(own))["candidates"] == []
    # a module loaded by a computed name anywhere in the project could be this file
    loader = {"src/plugins.py": FileFacts(deps=["src/used.py"], dynamic=["import_module"], dyn_lines=[3])}
    out = unreached(_graph(loader))
    assert out["candidates"] == [] and out["loaders"] == ["src/plugins.py"]
    assert out["held_back_by_loaders"] == ["src/orphan.py"]            # visible, not silently dropped
    # an exec in a test file loads no project module
    helper = {"tests/helper.py": FileFacts(dynamic=["exec"], dyn_lines=[1])}
    assert [c["file"] for c in unreached(_graph(helper))["candidates"]] == ["src/orphan.py"]
    # a computed getattr elsewhere cannot load a module, so the orphan stays listed
    attr = {"src/attr.py": FileFacts(deps=["src/used.py"], dynamic=["getattr-dynamic"], dyn_lines=[3])}
    assert [c["file"] for c in unreached(_graph(attr))["candidates"]] == ["src/orphan.py"]   # attr.py has its own unresolved call


def test_every_unknown_kind_blocks_except_the_known_safe_one() -> None:
    for kind in ("dynamic-import", "plugin", "unparsed", "unresolved-import"):
        loader = {"src/plugins.py": FileFacts(deps=["src/used.py"], dynamic=[kind], dyn_lines=[3])}
        out = unreached(_graph(loader))
        assert out["candidates"] == [] and out["held_back_by_loaders"] == ["src/orphan.py"], kind


def test_a_language_without_coverage_is_held_back() -> None:
    # the only covered files are .py: a TypeScript file nothing links to has no runtime evidence either way
    ts = {"src/a.ts": FileFacts(symbols=[["f", "function", 1, 2]])}
    out = unreached(_graph(ts))
    assert [c["file"] for c in out["candidates"]] == ["src/orphan.py"]
    assert out["held_back_no_runtime"] == ["src/a.ts"]


def test_test_classified_entry_points_are_excluded() -> None:
    out = unreached(_graph({"tests/conftest.py": FileFacts()}))
    assert "tests/conftest.py" in [e["file"] for e in out["excluded"]]


def test_no_run_means_no_candidates() -> None:
    out = unreached(_graph(run=False))
    assert not out["usable"] and out["candidates"] == [] and "no complete recorded run" in out["reason"]
    bad = _graph()
    bad.has_run = False
    assert unreached(bad)["candidates"] == []


def test_incomplete_run_is_not_evidence() -> None:
    static = {"src/a.py": FileFacts(symbols=[["f", "function", 1, 2]])}
    kg = build(static, Run("abc", covered={"tests/t.py": {}}, returncode="timeout"))
    assert not kg.has_run and not unreached(kg)["usable"]


def test_cli_on_a_recorded_repository(toy_repo, capsys) -> None:
    import json
    (toy_repo / "src" / "shop" / "legacy.py").write_text("def gone():\n    return 1\n")
    for cmd in (["add", "-A"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "legacy"]):
        import subprocess
        subprocess.run(["git", *cmd], cwd=toy_repo, check=True, capture_output=True)
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
        assert from_engine(eng).has_run
    capsys.readouterr()
    assert main(["-C", str(toy_repo), "kg", "unreached"]) == 0
    out = json.loads(capsys.readouterr().out)
    files = [c["file"] for c in out["candidates"]]
    assert files == ["src/shop/legacy.py"]
