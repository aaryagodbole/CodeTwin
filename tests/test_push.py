"""`codetwin push`: what a report contains (and never contains), and how it is sent."""
import json
import math
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from codetwin import push, report
from codetwin.cli import main
from codetwin.engine import Engine


def _decide(toy_repo: Path, capsys: pytest.CaptureFixture[str]) -> dict:
    main(["-C", str(toy_repo), "init"])
    main(["-C", str(toy_repo), "record"])
    p = toy_repo / "src/shop/price.py"
    p.write_text(p.read_text().replace('i["price"]', 'i["price"] * 1'))
    capsys.readouterr()
    main(["-C", str(toy_repo), "select", "--json"])
    return json.loads(capsys.readouterr().out)


def test_report_holds_ids_and_numbers_never_code(toy_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    decision = _decide(toy_repo, capsys)
    with Engine(toy_repo) as eng:
        body = push.build_report(eng, decision, env={}, repository="acme/shop")
    assert body["schema"] == "codetwin.report/v1" and body["repository"] == "acme/shop"
    assert body["run"]["source"] == "cli" and body["run"]["id"].startswith("cli-") and body["run"]["attempt"] == 1
    assert set(body["decision"]["sections"]) <= report.publishable()
    assert {"contracts", "cross_repo"}.isdisjoint(body["decision"]["sections"])   # not opted in
    ids = {t["id"] for t in body["decision"]["tests"]}
    assert set(body["decision"]["selected"]) <= ids and all(t["score"] is not None for t in body["decision"]["tests"])
    text = json.dumps(body)
    for f in ["src/shop/price.py", "tests/test_price.py"]:          # no line of any source or test file
        for line in (toy_repo / f).read_text().splitlines():
            if len(line.strip()) > 12:
                assert line.strip() not in text, line


def test_github_actions_identity_comes_from_the_environment(
    toy_repo: Path, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    decision = _decide(toy_repo, capsys)
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": {"number": 63}}))
    env = {"GITHUB_ACTIONS": "true", "GITHUB_SHA": "c" * 40, "GITHUB_RUN_ID": "777", "GITHUB_RUN_ATTEMPT": "2",
           "GITHUB_REPOSITORY": "acme/shop", "GITHUB_REF": "refs/pull/63/merge", "GITHUB_EVENT_PATH": str(event)}
    with Engine(toy_repo) as eng:
        body = push.build_report(eng, decision, env=env)
    assert body["run"] == {"source": "github-actions", "id": "777", "attempt": 2}
    assert body["commit"]["head"] == "c" * 40 and body["commit"]["pull_request"] == 63


def test_dry_run_prints_and_sends_nothing(toy_repo: Path, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    decision = _decide(toy_repo, capsys)
    f = tmp_path / "d.json"
    f.write_text(json.dumps(decision))
    assert main(["-C", str(toy_repo), "push", "--decision", str(f), "--dry-run", "--repository", "acme/shop"]) == 0
    assert json.loads(capsys.readouterr().out)["decision"]["decision"] == decision["decision"]


def test_https_only_except_localhost() -> None:
    assert push.check_server("https://api.example.com/") == "https://api.example.com"
    assert push.check_server("http://localhost:8080") == "http://localhost:8080"
    for bad in ["http://api.example.com", "ftp://x", "file:///etc/passwd"]:
        with pytest.raises(push.PushError):
            push.check_server(bad)


class _Server:
    """A local HTTP server recording requests; answers with a fixed status and JSON body."""

    def __init__(self, status=201, body=b'{"id": 5, "created": true}'):
        seen = self.seen = []

        class H(BaseHTTPRequestHandler):
            def _reply(self):
                n = int(self.headers.get("content-length") or 0)
                seen.append((self.command, self.path, dict(self.headers), self.rfile.read(n)))
                self.send_response(status)
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = _reply

            def log_message(self, *a):
                pass

        self.httpd = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://localhost:{self.httpd.server_port}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()


def test_send_posts_json_with_the_token() -> None:
    srv = _Server()
    try:
        res = push.send(srv.url, {"schema": "codetwin.report/v1"}, "ctp_abc")
    finally:
        srv.close()
    method, path, headers, body = srv.seen[0]
    assert (method, path, res) == ("POST", "/api/v1/reports", {"status": 201, "id": 5, "created": True})
    assert headers["Authorization"] == "Bearer ctp_abc" and json.loads(body) == {"schema": "codetwin.report/v1"}


def test_refused_upload_fails_unless_best_effort(
    toy_repo: Path, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    decision = _decide(toy_repo, capsys)
    f = tmp_path / "d.json"
    f.write_text(json.dumps(decision))
    srv = _Server(status=403, body=b'{"detail": "not registered"}')
    try:
        base = ["-C", str(toy_repo), "push", "--decision", str(f), "--server", srv.url, "--token", "ctp_x",
                "--repository", "acme/shop"]
        assert main(base) == 1
        assert main([*base, "--best-effort"]) == 0
    finally:
        srv.close()
    assert "upload refused (403)" in capsys.readouterr().err


def test_github_oidc_token_is_requested_with_our_audience() -> None:
    srv = _Server(status=200, body=b'{"value": "jwt.from.github"}')
    try:
        tok = push.github_oidc_token({"ACTIONS_ID_TOKEN_REQUEST_URL": f"{srv.url}/token?x=1",
                                      "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "req-token"})
    finally:
        srv.close()
    _, path, headers, _ = srv.seen[0]
    assert tok == "jwt.from.github" and path == "/token?x=1&audience=codetwin-cloud"
    assert headers["Authorization"] == "bearer req-token"
    with pytest.raises(push.PushError, match="id-token: write"):
        push.github_oidc_token({})


def test_cli_run_id_follows_the_decision_not_the_local_database(
    toy_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two clones both have decision 1; different decisions must not share a run id (the cloud dedups on it)."""
    decision = _decide(toy_repo, capsys)
    other = {**decision, "decision": "abstain" if decision["decision"] == "proceed" else "proceed"}
    with Engine(toy_repo) as eng:
        a = push.build_report(eng, decision, env={}, repository="acme/shop")["run"]["id"]
        again = push.build_report(eng, decision, env={}, repository="acme/shop")["run"]["id"]
        b = push.build_report(eng, other, env={}, repository="acme/shop")["run"]["id"]
    assert a == again and a != b


def test_scores_come_only_from_the_same_stored_decision(toy_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A different decision that selects the same tests must not get the stored decision's scores and alpha."""
    decision = _decide(toy_repo, capsys)
    other = {**decision, "mode": "fallback"}
    with Engine(toy_repo) as eng:
        same = push.build_report(eng, decision, env={}, repository="acme/shop")["decision"]
        diff = push.build_report(eng, other, env={}, repository="acme/shop")["decision"]
    assert any(t["score"] is not None for t in same["tests"])
    assert diff["alpha"] is None and all(t["score"] is None for t in diff["tests"])


def test_malformed_decision_json_is_a_push_error(
    toy_repo: Path, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    decision = _decide(toy_repo, capsys)
    for bad in [{**decision, "selected": None}, {**decision, "residual_risk": "high"}, [1, 2]]:
        f = tmp_path / "bad.json"
        f.write_text(json.dumps(bad), encoding="utf-8")
        base = ["-C", str(toy_repo), "push", "--decision", str(f), "--dry-run", "--repository", "acme/shop"]
        assert main(base) == 1
        assert main([*base, "--best-effort"]) == 0
        assert "codetwin push" in capsys.readouterr().err


@pytest.mark.parametrize("body", [b"null", b"[]", b'{"id": "x", "created": true}'])
def test_unexpected_upload_answers_are_push_errors(body: bytes) -> None:
    srv = _Server(status=200, body=body)
    try:
        with pytest.raises(push.PushError):
            push.send(srv.url, {"schema": "codetwin.report/v1"}, "ctp_abc")
    finally:
        srv.close()


def test_a_truncated_answer_is_a_push_error() -> None:
    """The server promises more bytes than it sends (http.client.IncompleteRead is not an OSError)."""
    class Short(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("content-length") or 0))
            self.send_response(201)
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b'{"id": 1')

        def log_message(self, *a):
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Short)
    threading.Thread(target=httpd.handle_request, daemon=True).start()
    try:
        with pytest.raises(push.PushError):
            push.send(f"http://localhost:{httpd.server_port}", {"schema": "codetwin.report/v1"}, "ctp_abc")
    finally:
        httpd.server_close()


def test_redirects_are_not_followed_with_the_token() -> None:
    """A redirect could send the bearer token over plain HTTP or to another origin."""
    target = _Server()
    redirect = _Server(status=302, body=b"")
    redirect_to = f"{target.url}/elsewhere"

    class R(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("content-length") or 0))
            self.send_response(302)
            self.send_header("Location", redirect_to)
            self.end_headers()

        def log_message(self, *a):
            pass

    redirect.close()
    httpd = HTTPServer(("127.0.0.1", 0), R)
    threading.Thread(target=httpd.handle_request, daemon=True).start()
    try:
        with pytest.raises(push.PushError, match="redirect"):
            push.send(f"http://localhost:{httpd.server_port}", {"schema": "codetwin.report/v1"}, "ctp_secret")
    finally:
        httpd.server_close()
        target.close()
    assert not target.seen, "the token followed the redirect"


def test_best_effort_survives_any_error(toy_repo: Path, capsys: pytest.CaptureFixture[str], tmp_path: Path,
                                        monkeypatch: pytest.MonkeyPatch) -> None:
    decision = _decide(toy_repo, capsys)
    f = tmp_path / "d.json"
    f.write_text(json.dumps(decision), encoding="utf-8")

    def broken(*a, **k):
        raise RuntimeError("database is locked")
    monkeypatch.setattr(push, "build_report", broken)
    from codetwin.commands import push as push_cmd
    monkeypatch.setattr(push_cmd, "build_report", broken)
    base = ["-C", str(toy_repo), "push", "--decision", str(f), "--dry-run", "--repository", "acme/shop"]
    assert main([*base, "--best-effort"]) == 0
    assert "database is locked" in capsys.readouterr().err


def test_nulls_and_non_finite_numbers_never_crash_or_reach_the_body(toy_repo: Path,
                                                                     capsys: pytest.CaptureFixture[str]) -> None:
    decision = _decide(toy_repo, capsys)
    odd = {**decision, "reasons": None, "schema": None,
           "extras": {"changed_files": {"summary": "x", "weight": float("nan"), "big": float("inf")}}}
    with Engine(toy_repo) as eng:
        body = push.build_report(eng, odd, env={}, repository="acme/shop")
    assert body["decision"]["reasons"] == [] and body["engine"]["output_schema"] >= 1
    text = json.dumps(body, allow_nan=False)      # raises if any NaN or Infinity is left
    assert "NaN" not in text and "Infinity" not in text


def test_failed_sections_are_not_published(toy_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A failed section's error text may quote source code; it never leaves the machine."""
    decision = _decide(toy_repo, capsys)
    failed = {**decision, "extras": {**decision.get("extras", {}),
                                     "changed_files": {"error": "SyntaxError: def secret(): ...",
                                                       "summary": "section failed: def secret(): ..."}}}
    with Engine(toy_repo) as eng:
        body = push.build_report(eng, failed, env={}, repository="acme/shop")
    assert "changed_files" not in body["decision"]["sections"]
    assert "secret" not in json.dumps(body)


def test_large_suites_stay_under_the_upload_limit(toy_repo: Path, capsys: pytest.CaptureFixture[str],
                                                  monkeypatch: pytest.MonkeyPatch) -> None:
    decision = _decide(toy_repo, capsys)
    with Engine(toy_repo) as eng:
        many = {f"tests/test_{i:05d}.py": i / 10000 for i in range(5000)}
        monkeypatch.setattr(eng.store, "scores", lambda _id: many)
        body = push.build_report(eng, decision, env={}, repository="acme/shop")
    assert len(json.dumps(body)) < 256 * 1024
    assert set(decision["selected"]) <= {t["id"] for t in body["decision"]["tests"]}
    assert "tests/test_04999.py" in {t["id"] for t in body["decision"]["tests"]}      # highest score kept


def test_odd_event_payloads_and_missing_run_id(toy_repo: Path, capsys: pytest.CaptureFixture[str],
                                               tmp_path: Path) -> None:
    decision = _decide(toy_repo, capsys)
    event = tmp_path / "event.json"
    env = {"GITHUB_ACTIONS": "true", "GITHUB_SHA": "c" * 40, "GITHUB_RUN_ID": "7", "GITHUB_REPOSITORY": "acme/shop",
           "GITHUB_EVENT_PATH": str(event)}
    with Engine(toy_repo) as eng:
        for payload in ['{"pull_request": {"number": null}}', '[1, 2]', '{"pull_request": "x"}']:
            event.write_text(payload, encoding="utf-8")
            assert push.build_report(eng, decision, env=env)["commit"]["pull_request"] is None
        with pytest.raises(push.PushError, match="GITHUB_RUN_ID"):
            push.build_report(eng, decision, env={**env, "GITHUB_RUN_ID": ""})


def test_fit_drops_rows_but_never_the_selection() -> None:
    """An abstention selects every test; on a big suite the rows go before the selection is ever cut."""
    sel = [f"tests/test_{i:05d}.py" for i in range(3000)]
    body = {"schema": "codetwin.report/v1", "decision": {
        "selected": sel, "tests": [{"id": t, "selected": True, "score": 0.5, "seconds": 0.1} for t in sel]}}
    small = push.fit(body)
    assert small["decision"]["selected"] == sel and len(json.dumps(small)) <= push.MAX_REPORT_BYTES
    huge = {"schema": "codetwin.report/v1", "decision": {"selected": [f"tests/{'x' * 80}_{i}.py" for i in range(5000)],
                                                         "tests": []}}
    with pytest.raises(push.PushError, match="too large"):
        push.fit(huge)


def test_reasons_and_mode_fit_the_report_format(toy_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    decision = _decide(toy_repo, capsys)
    many = {**decision, "reasons": [f"unknown link {i}" for i in range(450)], "mode": None}
    with Engine(toy_repo) as eng:
        d = push.build_report(eng, many, env={}, repository="acme/shop")["decision"]
    assert len(d["reasons"]) == push.MAX_REASONS and d["reasons"][-1] == "... and 251 more"
    assert d["mode"] == ""


def test_a_refusal_with_a_cut_off_body_is_still_a_push_error() -> None:
    class Short(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers.get("content-length") or 0))
            self.send_response(503)
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b"partial")

        def log_message(self, *a: object) -> None:
            pass

    httpd = HTTPServer(("127.0.0.1", 0), Short)
    threading.Thread(target=httpd.handle_request, daemon=True).start()
    try:
        with pytest.raises(push.PushError, match="refused \\(503\\)"):
            push.send(f"http://localhost:{httpd.server_port}", {"schema": "codetwin.report/v1"}, "ctp_abc")
    finally:
        httpd.server_close()


def test_fit_drops_sections_before_giving_up() -> None:
    body = {"schema": "codetwin.report/v1", "decision": {"selected": ["tests/test_a.py"], "tests": [], "reasons": [],
            "sections": {"changed_symbols": {"symbols": [f"pkg.mod.sym_{i}" for i in range(20000)]},
                         "changed_files": {"files": ["src/a.py"]}}}}
    small = push.fit(body)
    assert "changed_symbols" not in small["decision"]["sections"]
    assert small["decision"]["sections"] == {"changed_files": {"files": ["src/a.py"]}}


@pytest.mark.parametrize(("url", "name"), [("git@github.com:acme/shop.git", "acme/shop"),
                                           ("https://github.com/acme/shop", "acme/shop"),
                                           ("git@gitlab.com:group/sub/name.git", None)])
def test_repository_name_from_origin(tmp_path: Path, url: str, name: str | None) -> None:
    import subprocess
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", url], check=True)
    if name:
        assert push.repository_name(tmp_path, {}) == name
    else:
        with pytest.raises(push.PushError, match="--repository"):
            push.repository_name(tmp_path, {})


def test_out_of_range_risk_is_refused() -> None:
    base = {"decision": "proceed", "residual_risk": 0.1, "selected": []}
    for bad in [{**base, "residual_risk": 7}, {**base, "threshold": True}]:
        with pytest.raises(push.PushError):
            push.validate_decision(bad)


def test_report_carries_the_level_and_the_recorded_run(toy_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The cloud shows alpha_t, test_files and suite_seconds like `codetwin serve` does (#77), so the report
    carries them, and only for the same stored decision."""
    decision = _decide(toy_repo, capsys)
    with Engine(toy_repo) as eng:
        stored = eng.store.decisions(limit=1)[0]
        run = eng.store.get_run(stored["base"])
        same = push.build_report(eng, decision, env={}, repository="acme/shop")["decision"]
        other = push.build_report(eng, {**decision, "mode": "fallback"}, env={}, repository="acme/shop")["decision"]
    assert same["alpha_t"] == stored["alpha_t"] and same["test_files"] == len(run.durations) > 0
    assert same["suite_seconds"] == run.wall
    assert other["alpha_t"] is None and other["test_files"] is None and other["suite_seconds"] is None


def test_report_clamps_the_adaptive_level() -> None:
    """The stored adaptive level drifts past 0 or 1 after many misses or none; the cloud accepts only [0, 1]."""
    assert push._level(-0.008) == 0.0 and push._level(1.3) == 1.0 and push._level(0.07) == 0.07
    assert push._level(None) is None and push._level(math.inf) is None


def test_report_counts_traced_test_without_timing(toy_repo: Path) -> None:
    """`build_report` uses `views.run_numbers()` so traced tests with no duration match the local API count."""
    from codetwin import views
    from codetwin.cli import main
    from codetwin.evidence import model

    main(["-C", str(toy_repo), "init"])
    sha = "a" * 40
    with Engine(toy_repo) as eng:
        eng.store.save_run(model.TestRun(
            sha=sha,
            durations={"tests/test_price.py": 0.2},
            covered={"tests/test_price.py": {"src/shop/price.py": [1]},
                     "tests/test_traced_only.py": {"src/shop/price.py": [2]}},
            wall=0.5,
        ))
        eng.store.save_decision(
            base=sha, mode="calibrated", alpha=0.05, alpha_t=0.05, threshold=0.5,
            residual_risk=0.01, decision="proceed", selected=["tests/test_price.py"], reasons=[],
        )
        decision = {
            "decision": "proceed", "residual_risk": 0.01,
            "selected": ["tests/test_price.py"], "mode": "calibrated", "threshold": 0.5, "reasons": [],
        }
        uploaded = push.build_report(eng, decision, env={}, repository="acme/shop")["decision"]
        assert uploaded["test_files"] == views.summary(eng)["test_files"] == 2


def test_push_sends_new_skipped_failures_after_learn_and_excludes_base_and_selected(
    toy_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`learn()` stores new failures in missed (affected, unselected) tests only; `push` sends them."""
    from codetwin.evidence import model

    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        base_sha = eng.head()
        # Base run already had a failing case in test_price.py (excluded later as pre-existing).
        eng.store.save_run(model.TestRun(
            sha=base_sha,
            durations={"tests/test_price.py": 0.1, "tests/test_names.py": 0.1},
            covered={
                "tests/test_price.py": {"src/shop/price.py": [1, 2]},
                "tests/test_names.py": {"src/shop/names.py": [1, 2]},
            },
            failing=["tests/test_price.py::test_old_base_fail"],
            wall=0.2,
        ))
        eng.store.save_static(base_sha, eng.facts_now())

    (toy_repo / "src/shop/price.py").write_text("def total(items):\n    return 999\n")
    (toy_repo / "src/shop/names.py").write_text("def label(name):\n    return name.upper()\n")

    # Decision selected only tests/test_names.py, skipping affected tests/test_price.py.
    decision = {
        "decision": "proceed", "residual_risk": 0.02, "mode": "calibrated", "threshold": 0.5,
        "selected": ["tests/test_names.py"], "reasons": [],
    }
    with Engine(toy_repo) as eng:
        eng.store.save_decision(
            base=base_sha, mode="calibrated", alpha=0.1, alpha_t=0.1, threshold=0.5,
            residual_risk=0.02, decision="proceed", selected=["tests/test_names.py"],
            scores={"tests/test_names.py": 0.9, "tests/test_price.py": 0.1}, reasons=[],
        )
        # Before learn: outcome is None.
        assert push.build_report(eng, decision, env={}, repository="acme/shop")["outcome"] is None

        # Simulate learn's full run: base failure repeats, selected test fails, unaffected skipped fails,
        # and skipped affected test_price has one new failure.
        monkeypatch.setattr(eng.lang, "run_suite", lambda _sha: model.TestRun(
            sha="working-tree",
            covered={
                "tests/test_price.py": {"src/shop/price.py": [1, 2]},
                "tests/test_names.py": {"src/shop/names.py": [1, 2]},
            },
            failing=[
                "tests/test_price.py::test_old_base_fail",
                "tests/test_price.py::test_new_miss_fail",
                "tests/test_names.py::test_selected_fail",
                "tests/test_other.py::test_unaffected_fail",
            ],
        ))
        out = eng.learn()
        assert out["missed"] == ["tests/test_price.py"]
        rep = push.build_report(eng, decision, env={}, repository="acme/shop")
        assert rep["outcome"] == {"missed": True, "failing": ["tests/test_price.py::test_new_miss_fail"]}


def test_push_miss_with_no_failure_and_no_miss_give_empty_failing(
    toy_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from codetwin.evidence import model

    main(["-C", str(toy_repo), "init"])
    main(["-C", str(toy_repo), "record"])
    (toy_repo / "src/shop/price.py").write_text("def total(items):\n    return sum(i['price'] for i in items) * 1\n")

    # 1) Miss where skipped affected test still passed -> missed=True, failing=[]
    decision = {
        "decision": "proceed", "residual_risk": 0.02, "mode": "calibrated", "threshold": 0.5,
        "selected": ["tests/test_names.py"], "reasons": [],
    }
    with Engine(toy_repo) as eng:
        base_sha = eng.store.latest_run_sha()
        assert base_sha is not None
        eng.store.save_decision(
            base=base_sha, mode="calibrated", alpha=0.1, alpha_t=0.1, threshold=0.5,
            residual_risk=0.02, decision="proceed", selected=["tests/test_names.py"],
            scores={"tests/test_names.py": 0.9, "tests/test_price.py": 0.1}, reasons=[],
        )
        out = eng.learn()
        assert out["missed"] == ["tests/test_price.py"]
        assert push.build_report(eng, decision, env={}, repository="acme/shop")["outcome"] == {
            "missed": True, "failing": [],
        }

    # 2) No miss (all affected tests selected), even if a selected test fails -> missed=False, failing=[]
    decision_all = {**decision, "selected": ["tests/test_names.py", "tests/test_price.py"]}
    with Engine(toy_repo) as eng:
        eng.store.save_decision(
            base=base_sha, mode="calibrated", alpha=0.1, alpha_t=0.1, threshold=0.5,
            residual_risk=0.02, decision="proceed", selected=["tests/test_names.py", "tests/test_price.py"],
            scores={"tests/test_names.py": 0.9, "tests/test_price.py": 0.8}, reasons=[],
        )
        monkeypatch.setattr(eng.lang, "run_suite", lambda _sha: model.TestRun(
            sha="working-tree",
            covered={"tests/test_price.py": {"src/shop/price.py": [1, 2]}},
            failing=["tests/test_price.py::test_selected_fail"],
        ))
        out = eng.learn()
        assert out["missed"] == []
        assert push.build_report(eng, decision_all, env={}, repository="acme/shop")["outcome"] == {
            "missed": False, "failing": [],
        }


def test_push_caps_failing_at_limit_and_second_push_attaches_outcome(toy_repo: Path) -> None:
    """Real pytest failure via `learn()` and >500 cap; second push sends the same run id with `outcome`."""
    main(["-C", str(toy_repo), "init"])
    main(["-C", str(toy_repo), "record"])
    # Break price.py so real `pytest` fails in skipped tests/test_price.py.
    (toy_repo / "src/shop/price.py").write_text("def total(items):\n    return 0\n")

    with Engine(toy_repo) as eng:
        base_sha = eng.store.latest_run_sha()
        assert base_sha is not None
        did = eng.store.save_decision(
            base=base_sha, mode="calibrated", alpha=0.1, alpha_t=0.1, threshold=0.5,
            residual_risk=0.02, decision="proceed", selected=["tests/test_names.py"],
            scores={"tests/test_names.py": 0.9, "tests/test_price.py": 0.1}, reasons=[],
        )
    decision = {
        "decision": "proceed", "residual_risk": 0.02, "mode": "calibrated", "threshold": 0.5,
        "selected": ["tests/test_names.py"], "reasons": [],
    }
    env = {"GITHUB_ACTIONS": "true", "GITHUB_SHA": "d" * 40, "GITHUB_RUN_ID": "888", "GITHUB_RUN_ATTEMPT": "1",
           "GITHUB_REPOSITORY": "acme/shop", "GITHUB_REF": "refs/pull/82/merge"}

    srv = _Server()
    try:
        with Engine(toy_repo) as eng:
            first = push.build_report(eng, decision, env=env)
            assert first["outcome"] is None
            push.send(srv.url, first, "ctp_tok")

            eng.learn()
            second = push.build_report(eng, decision, env=env)
            assert second["outcome"] is not None and second["outcome"]["missed"] is True
            assert len(second["outcome"]["failing"]) == 1
            assert second["outcome"]["failing"][0].startswith("tests/test_price.py::")
            assert second["run"] == first["run"] and second["commit"]["head"] == first["commit"]["head"]
            push.send(srv.url, second, "ctp_tok")

            # Verify >500 failing cases are capped in build_report.
            eng.store.save_outcome(did, True, failing=[f"tests/test_price.py::t{i}" for i in range(600)])
            capped = push.build_report(eng, decision, env=env)
            assert len(capped["outcome"]["failing"]) == push.MAX_OUTCOME_FAILING == 500
    finally:
        srv.close()

    assert len(srv.seen) == 2
    assert json.loads(srv.seen[0][3])["outcome"] is None
    assert json.loads(srv.seen[1][3])["outcome"]["missed"] is True
    assert json.loads(srv.seen[1][3])["run"] == json.loads(srv.seen[0][3])["run"]


def test_action_learn_input_and_outcome_step() -> None:
    """action.yml exposes `learn` (default false) and runs `learn` + second `push` after tests when enabled."""
    import yaml

    action_path = Path(__file__).resolve().parents[1] / "action" / "action.yml"
    data = yaml.safe_load(action_path.read_text(encoding="utf-8"))
    learn_in = data["inputs"]["learn"]
    assert learn_in["default"] == "false"
    assert "full" in learn_in["description"].lower()

    steps = data["runs"]["steps"]
    names = [s.get("name") for s in steps]
    upload_idx = names.index("Upload the decision report")
    run_idx = names.index("Run selected tests")
    learn_idx = names.index("Learn outcome and upload to cloud")
    assert upload_idx < run_idx < learn_idx

    step = steps[learn_idx]
    cond = step["if"]
    assert "!cancelled()" in cond and "inputs.learn == 'true'" in cond and "inputs.upload == 'true'" in cond
    assert "codetwin learn" in step["run"]
    assert "codetwin push --decision codetwin-decision.json --best-effort" in step["run"]
    assert "::warning" in step["run"]
    warn_step = steps[names.index("Warn if learn is set without upload")]
    assert "inputs.learn == 'true'" in warn_step["if"] and "inputs.upload != 'true'" in warn_step["if"]
    assert "::warning" in warn_step["run"]


def test_learn_matches_nested_runner_test_ids(
    toy_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test IDs containing `::` (e.g. Rust `src/a.rs::tests`) still match `src/a.rs::tests::failed`."""
    from codetwin.evidence import model

    main(["-C", str(toy_repo), "init"])
    with Engine(toy_repo) as eng:
        base_sha = eng.head()
        eng.store.save_run(model.TestRun(
            sha=base_sha,
            durations={"tests/test_names.py": 0.1, "tests/test_price.py::unit": 0.1},
            covered={
                "tests/test_names.py": {"src/shop/names.py": [1, 2]},
                "tests/test_price.py::unit": {"src/shop/price.py": [1, 2]},
            },
            wall=0.2,
        ))
        eng.store.save_static(base_sha, eng.facts_now())

    (toy_repo / "src/shop/price.py").write_text("def total(items):\n    return 0\n")
    decision = {
        "decision": "proceed", "residual_risk": 0.02, "mode": "calibrated", "threshold": 0.5,
        "selected": ["tests/test_names.py"], "reasons": [],
    }
    with Engine(toy_repo) as eng:
        eng.store.save_decision(
            base=base_sha, mode="calibrated", alpha=0.1, alpha_t=0.1, threshold=0.5,
            residual_risk=0.02, decision="proceed", selected=["tests/test_names.py"],
            scores={"tests/test_names.py": 0.9, "tests/test_price.py::unit": 0.1}, reasons=[],
        )
        monkeypatch.setattr(eng.lang, "run_suite", lambda _sha: model.TestRun(
            sha="working-tree",
            covered={
                "tests/test_price.py::unit": {"src/shop/price.py": [1, 2]},
                "tests/test_price.py::other": {"src/shop/names.py": [1, 2]},
            },
            failing=["tests/test_price.py::unit::failed", "tests/test_price.py::other::failed"],
        ))
        out = eng.learn()
        assert out["missed"] == ["tests/test_price.py::unit"]
        assert push.build_report(eng, decision, env={}, repository="acme/shop")["outcome"] == {
            "missed": True, "failing": ["tests/test_price.py::unit::failed"],
        }


def test_fit_trims_long_outcome_failing_to_byte_budget() -> None:
    """Long parameterized failing IDs trim after unselected rows so selected rows and sections stay intact."""
    long_failing = [f"tests/test_param.py::test_case_{i}_{'x' * 700}" for i in range(500)]
    body = {
        "schema": "codetwin.report/v1",
        "decision": {
            "selected": ["tests/test_a.py"],
            "tests": [
                {"id": "tests/test_a.py", "selected": True, "score": 0.9, "seconds": 0.1},
                {"id": "tests/test_b.py", "selected": False, "score": 0.1, "seconds": 0.1},
            ],
            "reasons": [],
            "sections": {"changed_files": {"summary": "1 file changed", "files": ["src/a.py"]}},
        },
        "outcome": {"missed": True, "failing": long_failing},
    }
    shrunk = push.fit(body)
    assert len(json.dumps(shrunk, allow_nan=False).encode()) <= push.MAX_REPORT_BYTES
    assert shrunk["decision"]["selected"] == ["tests/test_a.py"]
    assert [t["id"] for t in shrunk["decision"]["tests"]] == ["tests/test_a.py"]
    assert shrunk["decision"]["sections"] == {"changed_files": {"summary": "1 file changed", "files": ["src/a.py"]}}
    assert shrunk["outcome"]["missed"] is True
    assert 0 < len(shrunk["outcome"]["failing"]) < 500


def _refusal(*locs: tuple[str, ...], kind: str = "extra_forbidden") -> push.PushError:
    answer = json.dumps({"detail": [{"type": kind, "loc": list(loc), "msg": "Extra inputs are not permitted"}
                                    for loc in locs]})
    return push.PushError("upload refused (422): ...", status=422, answer=answer)


def test_an_older_cloud_gets_the_report_without_the_fields_it_does_not_know(monkeypatch: pytest.MonkeyPatch) -> None:
    """A cloud before 0.3 refuses alpha_t, test_files and suite_seconds: push sends once more without them (#110)."""
    sent: list[dict] = []

    def fake_send(server: str, body: dict, token: str, timeout: float = 20) -> dict:
        sent.append(body)
        if len(sent) == 1:
            raise _refusal(("decision", "alpha_t"), ("decision", "suite_seconds"))
        return {"id": 9, "created": True, "status": 201}

    monkeypatch.setattr(push, "send", fake_send)
    body = {"decision": {"decision": "proceed", "alpha_t": 0.1, "suite_seconds": 3.0, "test_files": 2}}
    res, dropped = push.send_compatible("https://cloud.example", body, "tok")
    assert res["id"] == 9 and dropped == ["decision.alpha_t", "decision.suite_seconds"]
    assert sent[1]["decision"] == {"decision": "proceed", "test_files": 2} and "alpha_t" in body["decision"]


@pytest.mark.parametrize("err", [
    _refusal(("decision", "selected")),                                  # a field that is not optional
    _refusal(("decision", "alpha_t"), kind="float_parsing"),             # a bad value, not an unknown field
    _refusal(("decision", "alpha_t"), ("decision", "mode")),             # optional plus something else
    push.PushError("upload refused (403): no", status=403, answer='{"detail": "forbidden"}'),
    push.PushError("upload refused (422): not json", status=422, answer="<html>"),
])
def test_other_refusals_are_not_retried(monkeypatch: pytest.MonkeyPatch, err: push.PushError) -> None:
    calls: list[int] = []

    def fake_send(*_a, **_k) -> dict:
        calls.append(1)
        raise err

    monkeypatch.setattr(push, "send", fake_send)
    with pytest.raises(push.PushError):
        push.send_compatible("https://cloud.example", {"decision": {"alpha_t": 0.1}}, "tok")
    assert len(calls) == 1


def test_a_body_prefixed_location_is_understood_too(monkeypatch: pytest.MonkeyPatch) -> None:
    sent: list[dict] = []

    def fake_send(server: str, body: dict, token: str, timeout: float = 20) -> dict:
        sent.append(body)
        if len(sent) == 1:
            raise _refusal(("body", "decision", "alpha_t"))
        return {"id": 1, "created": True}

    monkeypatch.setattr(push, "send", fake_send)
    assert push.send_compatible("https://cloud.example", {"decision": {"alpha_t": 0.1}}, "tok")[1] == \
        ["decision.alpha_t"]


def test_each_job_of_a_workflow_run_names_itself(toy_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Two jobs (or matrix legs) of one run send different `run.job`, so the cloud stores both (#79)."""
    decision = _decide(toy_repo, capsys)
    env = {"GITHUB_ACTIONS": "true", "GITHUB_SHA": "c" * 40, "GITHUB_RUN_ID": "777", "GITHUB_RUN_ATTEMPT": "1",
           "GITHUB_REPOSITORY": "acme/shop", "GITHUB_JOB": "test"}
    with Engine(toy_repo) as eng:
        plain = push.build_report(eng, decision, env=env)["run"]
        leg = push.build_report(eng, decision, env={**env, "CODETWIN_JOB": "test-1"})["run"]
        odd = push.build_report(eng, decision, env={**env, "CODETWIN_JOB": "test (3.12, ubuntu)\n" + "x" * 200})["run"]
        local = push.build_report(eng, decision, env={"GITHUB_JOB": "test"}, repository="acme/shop")["run"]
    assert plain["job"] == "test" and leg["job"] == "test-1" and plain["id"] == leg["id"]
    assert odd["job"].startswith("test -3.12- ubuntu-") and len(odd["job"]) == 100     # the cloud's limit and charset
    assert "job" not in local                                                        # only in Actions


def _commit_all(repo: Path, msg: str) -> str:
    import subprocess
    run = ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run([*run, "add", "-A"], check=True, capture_output=True)
    subprocess.run([*run, "commit", "-qm", msg], check=True, capture_output=True)
    return subprocess.run([*run, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()


def test_push_names_the_commit_select_evaluated_and_marks_a_dirty_tree(
    toy_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A commit made after `select` does not get the decision; uncommitted edits are marked dirty (#81)."""
    decision = _decide(toy_repo, capsys)                      # uncommitted edit of price.py
    with Engine(toy_repo) as eng:
        evaluated = eng.head()
        stored = eng.store.decision(eng.store.decisions(limit=1)[0]["id"])
        assert stored is not None and stored["head"] == evaluated and stored["head_dirty"] is True
    later = _commit_all(toy_repo, "commit the change after select")
    assert later != evaluated
    with Engine(toy_repo) as eng:
        body = push.build_report(eng, decision, env={}, repository="acme/shop")
    assert body["commit"]["head"] == evaluated and body["commit"]["dirty"] is True

    # Select on the committed change (clean tree): the head is the new commit and no `dirty` key is sent.
    capsys.readouterr()
    main(["-C", str(toy_repo), "select", "--json"])
    clean = json.loads(capsys.readouterr().out)
    (toy_repo / "NOTES.txt").write_text("later\n")
    _commit_all(toy_repo, "another commit after select")
    with Engine(toy_repo) as eng:
        body = push.build_report(eng, clean, env={}, repository="acme/shop")
    assert body["commit"]["head"] == later and "dirty" not in body["commit"]


def test_a_change_to_tests_only_is_reported_with_its_base(toy_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """`no-source-change` decisions are stored, so their report names the base (#81)."""
    main(["-C", str(toy_repo), "init"])
    main(["-C", str(toy_repo), "record"])
    t = toy_repo / "tests/test_price.py"
    t.write_text(t.read_text() + "\n\ndef test_extra():\n    assert True\n")
    capsys.readouterr()
    main(["-C", str(toy_repo), "select", "--json"])
    decision = json.loads(capsys.readouterr().out)
    assert decision["mode"] == "no-source-change"
    with Engine(toy_repo) as eng:
        base = eng.store.latest_run_sha()
        body = push.build_report(eng, decision, env={}, repository="acme/shop")
    assert base is not None and body["commit"]["base"] == base


def test_sections_are_cleaned_with_the_store_s_helper() -> None:
    """One helper for the store and push (#98): non-finite numbers become null, sets become sorted lists."""
    from codetwin.store.db import finite_json

    assert finite_json({"a": float("nan"), "b": {3, 1}, "c": [float("inf"), 2.5], 1: (1,)}) == \
        {"a": None, "b": [1, 3], "c": [None, 2.5], "1": [1]}


def test_an_older_decision_file_uploads_its_own_stored_decision(
    toy_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two selects of the same change store two decisions with the same values: each file names its own (#80)."""
    first = _decide(toy_repo, capsys)
    main(["-C", str(toy_repo), "select", "--json"])
    second = json.loads(capsys.readouterr().out)
    assert isinstance(first["decision_id"], int) and second["decision_id"] == first["decision_id"] + 1
    with Engine(toy_repo) as eng:
        eng.store.save_outcome(second["decision_id"], True)       # only the newer decision is labelled
        old = push.build_report(eng, first, env={}, repository="acme/shop")
        new = push.build_report(eng, second, env={}, repository="acme/shop")
        assert old["outcome"] is None and new["outcome"] == {"missed": True, "failing": []}
        assert any(t["score"] is not None for t in old["decision"]["tests"])     # its own scores
        # A file from before 0.3 (no decision_id) can only match the newest stored decision, as before.
        legacy = {k: v for k, v in first.items() if k != "decision_id"}
        assert push.build_report(eng, legacy, env={}, repository="acme/shop")["outcome"] == new["outcome"]
        # An id the store does not have, or a stored decision that no longer matches the file: none.
        for gone in ({**first, "decision_id": 999}, {**first, "decision_id": None},
                     {**first, "decision_id": second["decision_id"], "mode": "fallback"}):
            body = push.build_report(eng, gone, env={}, repository="acme/shop")
            assert body["outcome"] is None and body["decision"]["alpha"] is None


def test_decision_id_must_be_an_integer_or_null(toy_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    decision = _decide(toy_repo, capsys)
    with Engine(toy_repo) as eng:
        for bad in ("1", True, 1.5):
            with pytest.raises(push.PushError, match="decision_id"):
                push.build_report(eng, {**decision, "decision_id": bad}, env={}, repository="acme/shop")


def test_decision_ids_out_of_sqlite_range_match_nothing(toy_repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    decision = _decide(toy_repo, capsys)
    with Engine(toy_repo) as eng:
        for did in (2 ** 63, -1, 0):
            body = push.build_report(eng, {**decision, "decision_id": did}, env={}, repository="acme/shop")
            assert body["decision"]["alpha"] is None and body["outcome"] is None


def test_two_stored_decisions_with_the_same_values_get_two_cli_run_ids(
    toy_repo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The cloud deduplicates on the run id: the second decision must not count as a retry of the first."""
    first = _decide(toy_repo, capsys)
    main(["-C", str(toy_repo), "select", "--json"])
    second = json.loads(capsys.readouterr().out)
    legacy = {k: v for k, v in first.items() if k != "decision_id"}
    with Engine(toy_repo) as eng:
        ids = [push.build_report(eng, d, env={}, repository="acme/shop")["run"]["id"] for d in (first, second, first)]
        old = push.build_report(eng, legacy, env={}, repository="acme/shop")["run"]["id"]
        unstored = push.build_report(eng, {**legacy, "decision_id": None}, env={}, repository="acme/shop")["run"]["id"]
    assert ids[0] != ids[1] and ids[0] == ids[2]          # retries of one file stay one report
    assert old == unstored                                # no id: the hash of the values, as before


def test_run_timing_matches_the_full_run(tmp_path) -> None:
    from codetwin import views
    from codetwin.evidence.model import TestRun
    from codetwin.store.db import Store
    run = TestRun("c" * 40, durations={"t/a.py": 0.5, "t/b.py": 1.0}, wall=2.0,
                  covered={"t/a.py": {"src/x.py": [1, 2]}, "t/c.py": {}})
    with Store(tmp_path / "s.db") as st:
        st.save_run(run)
        full = st.get_run(run.sha)
        timing = st.run_timing(run.sha)
        assert timing is not None and timing["durations"] == full.durations
        assert views.run_numbers(timing) == views.run_numbers(full)
        assert st.run_timing("d" * 40) is None


def test_push_does_not_build_an_engine(toy_repo, monkeypatch, capsys, tmp_path) -> None:
    import json as _json

    from codetwin import engine as engmod
    main(["-C", str(toy_repo), "init"])
    main(["-C", str(toy_repo), "record"])
    p = toy_repo / "src/shop/price.py"
    p.write_text(p.read_text().replace('i["price"]', 'i["price"] * 1'))
    capsys.readouterr()
    main(["-C", str(toy_repo), "select", "--json"])
    d = tmp_path / "d.json"
    d.write_text(capsys.readouterr().out)
    monkeypatch.setattr(engmod.Engine, "__init__", lambda *a, **k: (_ for _ in ()).throw(AssertionError("Engine built")))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)      # CI sets it: this test is about a local push
    assert main(["-C", str(toy_repo), "push", "--decision", str(d), "--dry-run", "--repository", "acme/shop"]) == 0
    body = _json.loads(capsys.readouterr().out)
    assert body["run"]["source"] == "cli" and body["decision"]["tests"]
