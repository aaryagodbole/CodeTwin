"""Dashboard actions: review, weakcheck and ask (POST endpoints that run the same code as the CLI)."""
import json
from pathlib import Path

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from codetwin.cli import main
from codetwin.engine import Engine
from codetwin.risk.replay import ALPHAS
from codetwin.server.app import create_app


def _changed(toy_repo: Path) -> TestClient:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
    p = toy_repo / "src/shop/price.py"
    p.write_text(p.read_text().replace('i["price"]', 'i["price"] * 1'))
    return TestClient(create_app(toy_repo))


def test_review_action_matches_the_cli_shape(toy_repo: Path) -> None:
    c = _changed(toy_repo)
    r = c.post("/api/review", json={})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["decision"] in ("proceed", "abstain") and 0 <= d["residual_risk"] <= 1
    assert d["changed"] == {"src/shop/price.py": 1} and isinstance(d["reasons"], list)
    assert set(d["counts"]) == {"critical", "high", "medium", "low", "info"}
    assert all({"rule", "severity", "title", "message"} <= set(f) for f in d["findings"])
    with Engine(toy_repo) as eng:                       # like `codetwin review`, the selection is stored
        assert eng.store.last_decision() is not None
    assert c.post("/api/review", json={"base": "no-such-commit"}).status_code == 400


def test_weakcheck_action_names_the_changed_function(toy_repo: Path) -> None:
    c = _changed(toy_repo)
    r = c.post("/api/weakcheck", json={})
    assert r.status_code == 200, r.text
    d = r.json()
    fns = {f["name"]: f for f in d["functions"]}
    assert "total" in fns and fns["total"]["file"] == "src/shop/price.py"
    assert fns["total"]["status"] in ("checked", "unchecked", "untested", "error")
    assert d["unchecked"] == sum(f["status"] == "unchecked" for f in d["functions"])


def test_ask_without_a_key_is_503_and_never_calls_out(toy_repo: Path, monkeypatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    c = _changed(toy_repo)
    r = c.post("/api/ask", json={"question": "why?", "page": "Overview"})
    assert r.status_code == 503 and "GROQ_API_KEY" in r.json()["detail"]
    assert c.post("/api/ask", json={"question": ""}).status_code == 422


def test_ask_sends_the_page_evidence_and_returns_the_answer(toy_repo: Path, monkeypatch) -> None:
    import httpx

    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": " Two tests ran. "}}]})

    from codetwin.llm import providers
    real = providers.client_from_config

    def fake(cfg):
        client = real(cfg)
        client.env = {"GROQ_API_KEY": "test-key"}
        client.transport = httpx.MockTransport(handler)
        return client

    monkeypatch.setattr(providers, "client_from_config", fake)
    monkeypatch.setattr("codetwin.llm.client_from_config", fake)
    c = _changed(toy_repo)
    r = c.post("/api/ask", json={"question": "How many tests?", "page": "Decision #1",
                                 "context": {"selected": ["tests/test_price.py"]},
                                 "history": [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]})
    assert r.status_code == 200, r.text
    assert r.json()["answer"] == "Two tests ran." and r.json()["provider"] == "groq"
    msgs = seen["body"]["messages"]
    assert msgs[0]["role"] == "system" and "only the evidence" in msgs[0]["content"]
    assert "tests/test_price.py" in msgs[1]["content"] and "Decision #1" in msgs[1]["content"]
    assert [m["role"] for m in msgs[2:]] == ["user", "assistant", "user"] and msgs[-1]["content"] == "How many tests?"


def test_file_explorer_serves_only_analysed_files(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
    c = TestClient(create_app(toy_repo))
    d = c.get("/api/file", params={"path": "src/shop/price.py"}).json()
    assert d["kind"] == "source" and d["lines"] and "def total" in "\n".join(d["lines"])
    total = next(s for s in d["symbols"] if s["name"] == "total")
    assert total["start"] <= total["end"] and total["tests"], total          # a recorded test runs it
    assert any(u["type"] == "runtime" for u in d["used_by"])                 # ... and shows up as using the file
    t = c.get("/api/file", params={"path": total["tests"][0]}).json()
    assert t["kind"] == "test" and "src/shop/price.py" in t["runs"]
    for bad in ("../outside.txt", "/etc/passwd", ".codetwin.toml", "src/shop/nope.py"):
        assert c.get("/api/file", params={"path": bad}).status_code == 404, bad


def test_api_survives_parallel_requests(toy_repo: Path) -> None:
    """The dashboard loads several endpoints at once; each request's store may be closed on another thread."""
    from concurrent.futures import ThreadPoolExecutor
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
    c = TestClient(create_app(toy_repo), raise_server_exceptions=True)
    paths = ["/api/summary", "/api/decisions", "/api/calibration", "/api/heatmap", "/api/map"] * 4
    with ThreadPoolExecutor(8) as pool:
        codes = list(pool.map(lambda p: c.get(p).status_code, paths))
    assert codes == [200] * len(paths)


def test_store_can_close_on_another_thread(tmp_path: Path) -> None:
    from concurrent.futures import ThreadPoolExecutor

    from codetwin.store.db import Store
    st = Store(tmp_path / "s.db")
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(st.close).result()                  # re-raises the worker's error, if any


def test_heatmap_counts_tested_functions_and_skips_tests(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
    files = {f["path"]: f for f in TestClient(create_app(toy_repo)).get("/api/heatmap").json()["files"]}
    assert files and not any("/test" in p or p.startswith("tests/") for p in files)
    price = files["src/shop/price.py"]
    assert price["lines"] > 0 and price["functions"] >= 1
    assert 0 < price["tested_functions"] <= price["functions"] and price["tests"] >= 1


def test_hotspots_count_commits_per_source_file(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
    d = TestClient(create_app(toy_repo)).get("/api/hotspots").json()
    files = {f["path"]: f for f in d["files"]}
    assert d["commits"] >= 1 and files["src/shop/price.py"]["changes"] >= 1
    assert all(0 <= f["tested_functions"] <= f["functions"] for f in files.values())


def test_replay_reports_a_labelled_change(toy_repo: Path) -> None:
    c = _changed(toy_repo)
    with Engine(toy_repo) as eng:
        eng.select()
        eng.learn()
    d = c.get("/api/replay").json()
    [a] = d["actual"]
    assert a["total"] >= a["ran"] >= 1 and a["missed"] is False
    assert [p["alpha"] for p in d["curve"]] == list(ALPHAS)
    assert all(p["changes"] == 1 and 0 < p["run_share"] <= 1 for p in d["curve"])


def test_hotspots_list_files_that_change_together(toy_repo: Path) -> None:
    import subprocess
    main(["-C", str(toy_repo), "init"])
    for i in range(3):
        for f in ("src/shop/price.py", "src/shop/names.py"):
            p = toy_repo / f
            p.write_text(p.read_text() + f"\n# {i}\n")
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", f"c{i}"], cwd=toy_repo,
                       check=True)
    with Engine(toy_repo) as eng:
        eng.record()
    pairs = TestClient(create_app(toy_repo)).get("/api/hotspots").json()["coupled"]
    assert {(p["file"], p["partner"]) for p in pairs} == {("src/shop/names.py", "src/shop/price.py")}
    assert pairs[0]["together"] >= 3 and pairs[0]["confidence"] == 1.0


def test_a_base_that_looks_like_a_git_option_is_refused(toy_repo: Path) -> None:
    c = _changed(toy_repo)
    target = toy_repo / "owned.txt"
    assert c.get("/api/crossrepo", params={"base": f"--output={target}"}).status_code == 400
    assert c.post("/api/review", json={"base": "--output=x"}).status_code == 400
    assert c.post("/api/weakcheck", json={"base": "-p"}).status_code == 400
    assert not target.exists()


def test_coupled_pairs_show_the_stronger_direction() -> None:
    from codetwin.server.app import _coupled
    commits = [{"a.py", "b.py"}] * 4 + [{"a.py"}] * 4             # b -> a: 4 of 4; a -> b: 4 of 8
    [p] = _coupled({"a.py", "b.py"}, commits)
    assert (p["file"], p["partner"], p["confidence"]) == ("b.py", "a.py", 1.0)


def test_check_my_change_flow(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
    c = TestClient(create_app(toy_repo))
    assert c.get("/api/change").json()["files"] == []
    applied = c.post("/api/sample-change", json={"action": "apply"}).json()
    assert applied["path"].startswith("src/shop/")
    assert c.post("/api/sample-change", json={"action": "apply"}).status_code == 409      # only one at a time
    ch = c.get("/api/change").json()
    assert [f["path"] for f in ch["files"]] == [applied["path"]] and ch["sample"]["function"] == applied["function"]
    sel = c.post("/api/select").json()
    assert sel["decision"] in ("proceed", "abstain") and 1 <= len(sel["selected"]) <= sel["total"]
    ran = c.post("/api/run", json={"tests": sel["selected"]}).json()
    assert ran["passed"] and {r["test"] for r in ran["results"]} == set(sel["selected"])
    assert c.post("/api/run", json={"tests": ["../outside.py"]}).status_code == 400   # only the project's tests
    assert c.post("/api/sample-change", json={"action": "undo"}).status_code == 200
    assert c.get("/api/change").json()["files"] == []


def test_sample_undo_never_discards_later_edits(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
    c = TestClient(create_app(toy_repo))
    path = toy_repo / c.post("/api/sample-change", json={"action": "apply"}).json()["path"]
    path.write_text(path.read_text() + "\n# my own edit\n")
    r = c.post("/api/sample-change", json={"action": "undo"})
    assert r.status_code == 409 and "# my own edit" in path.read_text()


def test_sample_line_goes_after_a_docstring_and_skips_one_line_functions() -> None:
    from codetwin.lang.python import _insertion
    doc = 'def f(x):\n    """Say it."""\n    return x\n'
    assert _insertion(doc, "f") == (3, "    ")                   # after the docstring, so __doc__ stays
    assert _insertion('def f(x):\n    """Only a docstring."""\n', "f") == (3, "    ")
    assert _insertion('def f(x):\n    """One.\n\n    Two.\n    """\n    return x\n', "f") == (6, "    ")
    assert _insertion("def f(x):\n    return x\n", "f") == (2, "    ")
    assert _insertion("async def f(x):\n    return x\n", "f") == (2, "    ")
    assert _insertion("def f(x): return x\n", "f") is None         # no line of its own
    assert _insertion("def g(x):\n    return x\n", "f") is None     # not found
    assert _insertion("def f(:\n", "f") is None                    # does not parse


def test_sample_change_keeps_the_docstring_and_the_file_valid(toy_repo: Path) -> None:
    import ast
    import subprocess
    price = toy_repo / "src/shop/price.py"
    price.write_text(price.read_text().replace("    return sum", '    """Add up the prices."""\n    return sum', 1))
    subprocess.run(["git", "-C", str(toy_repo), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "docstring"], check=True)
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
    c = TestClient(create_app(toy_repo))
    applied = c.post("/api/sample-change", json={"action": "apply"}).json()
    assert applied["path"].endswith(".py")
    after = ast.parse((toy_repo / applied["path"]).read_text())                      # still valid Python
    original = ast.parse(subprocess.run(["git", "-C", str(toy_repo), "show", f"HEAD:{applied['path']}"],
                                        check=True, capture_output=True, text=True).stdout)

    def docs(tree: ast.Module) -> dict:
        return {n.name: ast.get_docstring(n) for n in tree.body if isinstance(n, ast.FunctionDef)}
    assert docs(after) == docs(original)                                             # no __doc__ changed


def test_select_returns_no_id_when_it_stored_no_decision(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
    c = TestClient(create_app(toy_repo))
    with Engine(toy_repo) as eng:
        before = (eng.store.last_decision() or {}).get("id")
    first = c.post("/api/select").json()                           # a clean tree: nothing new to judge
    assert first["id"] is None or first["id"] > (before or 0)      # never an older decision's id
    p = toy_repo / "src/shop/price.py"
    p.write_text(p.read_text().replace('i["price"]', 'i["price"] * 1'))
    second = c.post("/api/select").json()
    with Engine(toy_repo) as eng:
        assert second["id"] == eng.store.last_decision()["id"] and second["id"] != before


def test_run_keeps_the_projects_pytest_options_like_the_cli(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
    c = TestClient(create_app(toy_repo))
    test = "tests/test_price.py"
    assert c.post("/api/run", json={"tests": [test]}).json()["passed"] is True
    (toy_repo / "pytest.ini").write_text("[pytest]\naddopts = -k no_such_test\n")      # selects nothing: a failed run
    api = c.post("/api/run", json={"tests": [test]}).json()
    assert api["passed"] == (main(["-C", str(toy_repo), "run", test]) == 0) is False   # the CLI agrees; options kept


def test_run_accepts_a_selection_of_more_than_500_files() -> None:
    from codetwin.server.app import RunRequest
    assert len(RunRequest(tests=[f"tests/test_{i}.py" for i in range(1200)]).tests) == 1200


def test_sample_is_refused_where_the_line_would_break_the_signature_or_decorator() -> None:
    import ast

    from codetwin.lang.python import _with_sample
    ok = _with_sample('def f(a):\n    """Doc."""\n    return a\n', "f")
    assert ok is not None and ast.parse(ok[0])
    assert _with_sample("def f(a,\n      b): return a\n", "f") is None                 # inside a signature
    assert _with_sample("import functools\n@functools.cache\ndef f(): return 1\n", "f") is None   # after a decorator
    assert _with_sample('def f(a):\n    """Doc."""', "f") is not None                  # no newline at the end of file


def test_sample_apply_and_undo_keep_crlf_bytes(toy_repo: Path) -> None:
    import subprocess
    price = toy_repo / "src/shop/price.py"
    price.write_bytes(price.read_bytes().replace(b"\n", b"\r\n"))
    subprocess.run(["git", "-C", str(toy_repo), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qam", "crlf"], check=True)
    original = price.read_bytes()
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
    c = TestClient(create_app(toy_repo))
    path = toy_repo / c.post("/api/sample-change", json={"action": "apply"}).json()["path"]
    if path == price:
        assert b"\r\n" in path.read_bytes() and b"\n" not in path.read_bytes().replace(b"\r\n", b"")
    assert c.post("/api/sample-change", json={"action": "undo"}).status_code == 200
    assert price.read_bytes() == original                                                # exact bytes back


def test_a_failed_state_write_leaves_the_source_unchanged(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
        state_file = Path(eng.cfg.state_dir) / "sample_change.json"
    state_file.mkdir(parents=True, exist_ok=True)                 # a directory where the undo record belongs
    before = {p: p.read_bytes() for p in (toy_repo / "src").rglob("*.py")}
    r = TestClient(create_app(toy_repo), raise_server_exceptions=False).post("/api/sample-change", json={"action": "apply"})
    assert r.status_code >= 400
    assert {p: p.read_bytes() for p in (toy_repo / "src").rglob("*.py")} == before


def test_a_tests_only_change_counts_every_candidate_test(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
        every = len(eng.change().tests)
    t = toy_repo / "tests/test_price.py"
    t.write_text(t.read_text() + "\n# touched\n")
    sel = TestClient(create_app(toy_repo)).post("/api/select").json()
    assert sel["total"] == every and every >= 2                  # not "1 of 1": the whole suite is the candidate set
    assert sel["seconds_all"] >= sel["seconds_selected"]


def test_run_without_a_runner_is_a_400_with_the_message(toy_repo: Path, monkeypatch) -> None:
    from codetwin.server import workflow

    def no_runner(eng, tests, timeout=600):
        raise RuntimeError("no test runner preset matched this project; set [runner] test_command")
    monkeypatch.setattr(workflow, "run_tests", no_runner)
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
    r = TestClient(create_app(toy_repo)).post("/api/run", json={"tests": ["tests/test_price.py"]})
    assert r.status_code == 400 and "test_command" in r.json()["detail"]


def test_run_reports_a_status_per_file_and_stops_at_the_deadline(toy_repo: Path, monkeypatch) -> None:
    from codetwin.server import workflow
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
    c = TestClient(create_app(toy_repo))
    ran = c.post("/api/run", json={"tests": ["tests/test_price.py"]}).json()
    assert ran["complete"] is True and ran["results"][0]["status"] == "passed" and ran["passed"] is True
    monkeypatch.setattr(workflow, "RUN_DEADLINE", 0)                   # no time left: nothing is started
    late = c.post("/api/run", json={"tests": ["tests/test_price.py"]}).json()
    assert late["complete"] is False and late["passed"] is False
    assert [r["status"] for r in late["results"]] == ["not_run"]


def test_status_tells_a_timeout_from_a_failure() -> None:
    from codetwin.server.workflow import _status
    assert _status(True, 1.0, 600) == "passed"
    assert _status(False, 3.0, 600) == "failed"
    assert _status(False, 600.0, 600) == "timeout"
    assert _status(False, 599.0, 600) == "failed"  # near the limit is not the limit
    assert _status(False, 1.2, 1) == "timeout"           # a shortened limit is a limit too


def test_a_corrupt_sample_record_does_not_break_the_page(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
        state_file = Path(eng.cfg.state_dir) / "sample_change.json"
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text('{"path": "src/sh')                                    # cut off by a crash
    c = TestClient(create_app(toy_repo))
    r = c.get("/api/change")
    assert r.status_code == 200 and r.json()["sample"] is None
    assert c.post("/api/sample-change", json={"action": "undo"}).status_code == 409   # a message, not a 500


def test_a_run_and_a_sample_change_never_overlap(toy_repo: Path) -> None:
    from codetwin.server import workflow
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
    c = TestClient(create_app(toy_repo))
    assert workflow._BUSY.acquire(blocking=False)                   # a run (or a sample change) is in progress
    try:
        busy_run = c.post("/api/run", json={"tests": ["tests/test_price.py"]})
        busy_sample = c.post("/api/sample-change", json={"action": "apply"})
    finally:
        workflow._BUSY.release()
    assert busy_run.status_code == 409 and "in progress" in busy_run.json()["detail"]
    assert busy_sample.status_code == 409
    assert c.post("/api/run", json={"tests": ["tests/test_price.py"]}).status_code == 200      # free again


def test_a_file_that_is_not_utf8_does_not_stop_the_sample(toy_repo: Path, monkeypatch) -> None:
    import subprocess

    from codetwin.server import workflow
    (toy_repo / "src/shop/odd.py").write_bytes(b"# caf\xe9\ndef f():\n    return 1\n")      # Latin-1, not UTF-8
    ident = ["-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run(["git", "-C", str(toy_repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(toy_repo), *ident, "commit", "-qm", "odd"], check=True)
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
        real = workflow._targets(eng)
    monkeypatch.setattr(workflow, "_targets", lambda eng: [(1, "src/shop/odd.py", "f"), *real])
    r = TestClient(create_app(toy_repo)).post("/api/sample-change", json={"action": "apply"})
    assert r.status_code == 200 and r.json()["path"] != "src/shop/odd.py"


def test_lines_changed_is_the_larger_side_of_the_hunks() -> None:
    from codetwin.evidence.model import FileDiff
    from codetwin.server.workflow import _changed_lines
    assert _changed_lines(FileDiff("M", "a.py", hunks=[(1, 10, 1, 3)])) == 10        # 10 removed, 3 added
    assert _changed_lines(FileDiff("M", "a.py", hunks=[(1, 2, 1, 5), (20, 0, 22, 1)])) == 6
    assert _changed_lines(FileDiff("A", "a.py", new=[1, 2, 3])) == 3                 # no hunks: the added lines


def test_a_damaged_sample_record_gets_a_message_not_a_500(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
        state_file = Path(eng.cfg.state_dir) / "sample_change.json"
    state_file.parent.mkdir(parents=True, exist_ok=True)
    state_file.write_text('{"path": "src/shop/price.py", "function": "total", "line": 2}')      # no before, no after_sha
    r = TestClient(create_app(toy_repo), raise_server_exceptions=False).post("/api/sample-change", json={"action": "undo"})
    assert r.status_code == 409 and "cannot be read" in r.json()["detail"]


def test_run_refuses_a_file_that_is_gone_from_the_tree(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
    (toy_repo / "tests/test_price.py").unlink()                                 # recorded at the base, deleted now
    r = TestClient(create_app(toy_repo)).post("/api/run", json={"tests": ["tests/test_price.py"]})
    assert r.status_code == 400 and "not in the working tree" in r.json()["detail"]


def test_select_turns_a_value_error_into_a_message(toy_repo: Path, monkeypatch) -> None:
    from codetwin.server import workflow

    def broken(eng):
        raise ValueError("the recorded run is unusable")
    monkeypatch.setattr(workflow, "select_for_change", broken)
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
    r = TestClient(create_app(toy_repo), raise_server_exceptions=False).post("/api/select")
    assert r.status_code == 400 and "unusable" in r.json()["detail"]


def test_a_sample_the_person_reverted_by_hand_does_not_get_stuck(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
        state_file = Path(eng.cfg.state_dir) / "sample_change.json"
    c = TestClient(create_app(toy_repo))
    first = c.post("/api/sample-change", json={"action": "apply"}).json()
    path = toy_repo / first["path"]
    before = json.loads(state_file.read_text())["before"]
    path.write_bytes(before.encode("utf-8"))                      # git checkout / editor undo: the line is gone
    again = c.post("/api/sample-change", json={"action": "apply"})   # not "already applied"
    assert again.status_code == 200 and "CodeTwin sample change" in path.read_text()
    path.write_bytes(before.encode("utf-8"))
    undo = c.post("/api/sample-change", json={"action": "undo"})     # nothing to restore, record cleared
    assert undo.status_code == 200 and not state_file.exists()


def test_a_browser_page_from_another_origin_cannot_post(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    c = TestClient(create_app(toy_repo))
    bad = c.post("/api/select", headers={"Origin": "http://evil.example"})
    assert bad.status_code == 403
    ok = c.post("/api/select", headers={"Origin": "http://localhost:8000", "Host": "localhost:8000"})   # its own page
    assert ok.status_code != 403
    dev = c.post("/api/select", headers={"Origin": "http://localhost:3000"})
    assert dev.status_code != 403


def test_a_made_up_host_name_cannot_pass_the_origin_check(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    c = TestClient(create_app(toy_repo))
    rebound = c.post("/api/select", headers={"Origin": "http://evil.example:8000", "Host": "evil.example:8000"})
    assert rebound.status_code == 403                      # same Origin and Host, but a name, not an address
    by_ip = c.post("/api/select", headers={"Origin": "http://127.0.0.1:8000", "Host": "127.0.0.1:8000"})
    assert by_ip.status_code != 403


def test_select_waits_for_nothing_it_refuses_while_a_run_is_busy(toy_repo: Path) -> None:
    from codetwin.server import workflow
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
    c = TestClient(create_app(toy_repo))
    with workflow._exclusive():
        r = c.post("/api/select")
    assert r.status_code == 409


def test_a_runner_that_breaks_keeps_the_results_so_far(toy_repo: Path, monkeypatch) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
        tests = sorted(eng.tests_now())[:2]
    if len(tests) < 2:
        pytest.skip("toy repo has one test file")
    from codetwin.lang.python import Python
    calls = {"n": 0}

    def flaky(self, root, files, timeout, cap=None):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("runner died")
        return True
    monkeypatch.setattr(Python, "run_all", flaky, raising=False)
    r = TestClient(create_app(toy_repo)).post("/api/run", json={"tests": tests})
    assert r.status_code == 200
    body = r.json()
    assert [x["status"] for x in body["results"]] == ["passed", "failed"] and body["complete"] is True


def test_ipv6_and_trusted_names_pass_the_origin_check(toy_repo: Path) -> None:
    from codetwin.server.app import _is_local_host
    assert _is_local_host("[::1]:8000") and _is_local_host("127.0.0.1:8000") and _is_local_host("localhost")
    assert not _is_local_host("devbox.local:8000") and not _is_local_host("evil.example")
    main(["-C", str(toy_repo), "init"])
    hdr = {"Origin": "http://devbox.local:8000", "Host": "devbox.local:8000"}
    assert TestClient(create_app(toy_repo)).post("/api/select", headers=hdr).status_code == 403
    assert TestClient(create_app(toy_repo, allowed_hosts=("devbox.local",))).post("/api/select", headers=hdr).status_code != 403
    other = {"Origin": "http://evil.example", "Host": "devbox.local:8000"}      # Origin must still equal Host
    assert TestClient(create_app(toy_repo, allowed_hosts=("devbox.local",))).post("/api/select", headers=other).status_code == 403


def test_a_runner_that_cannot_start_says_so_instead_of_failing_every_test(toy_repo: Path, monkeypatch) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
    from codetwin.lang.python import Python

    def dead(self, root, files, timeout, cap=None):
        raise RuntimeError("no test runner configured")
    monkeypatch.setattr(Python, "run_all", dead, raising=False)
    r = TestClient(create_app(toy_repo)).post("/api/run", json={"tests": ["tests/test_price.py"]})
    assert r.status_code == 400 and "no test runner configured" in r.json()["detail"]


def test_one_deleted_test_does_not_stop_the_others(toy_repo: Path) -> None:
    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        eng.record()
        tests = sorted(eng.tests_now())
    from codetwin.server import workflow
    with Engine(toy_repo) as eng:
        real = eng.tests_now
        eng.tests_now = lambda: [*real(), "tests/test_gone.py"]          # still known, no longer on disk
        out = workflow.run_tests(eng, [tests[0], "tests/test_gone.py"])
    assert [r["status"] for r in out["results"]] == ["passed", "missing"] and out["complete"] is False


def test_a_failed_source_write_leaves_the_file_whole(tmp_path: Path, monkeypatch) -> None:
    import os

    from codetwin.server.workflow import _write_atomic
    f = tmp_path / "a.py"
    f.write_text("x = 1\n")

    def broken(*_):
        raise OSError("disk full")
    monkeypatch.setattr(os, "replace", broken)
    with pytest.raises(OSError):
        _write_atomic(f, b"x = 2\n")
    assert f.read_text() == "x = 1\n" and list(tmp_path.iterdir()) == [f]

def test_a_configured_timeout_does_not_outlast_the_request_deadline(toy_repo: Path,
                                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    """`[runner] timeout` may shorten or lengthen one file's limit, never past the caller's cap (#133)."""
    from codetwin.lang.generic import Generic

    seen: list[int] = []
    monkeypatch.setattr(Generic, "_require_runner", lambda self, t: None)
    monkeypatch.setattr(Generic, "_run_files", lambda self, work, tests, limit: seen.append(limit) or {})
    ad = Generic.__new__(Generic)
    ad.opts = {"timeout": 900}
    ad.run_all(toy_repo, ["t"], 600, cap=30)
    ad.run_all(toy_repo, ["t"], 600)
    assert seen == [30, 900]
