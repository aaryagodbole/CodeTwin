"""Regression tests for the findings on the dev -> main release (#135)."""
from __future__ import annotations

import math
import subprocess
from pathlib import Path

import pytest

from codetwin import views
from codetwin.crossrepo.sources import Source, url_problem


@pytest.mark.parametrize("value", [math.inf, -math.inf, math.nan])
def test_non_finite_numbers_become_null(value: float) -> None:
    assert views.decision_row({"threshold": value})["threshold"] is None


@pytest.mark.parametrize("url", ["ssh://[bad", "https://", "ssh:///repo.git", "https://host:notaport/r.git"])
def test_malformed_repository_urls_are_refused(url: str) -> None:
    assert url_problem(url)


def test_cached_copy_is_available_only_for_the_url_it_was_cloned_from(tmp_path: Path) -> None:
    copy = tmp_path / "web"
    copy.mkdir()
    url = "https://example.com/acme/web.git"
    src = Source("web", copy, url=url)
    assert not src.available                                   # a folder that is not a clone
    subprocess.run(["git", "init", "-q", str(copy)], check=True)
    subprocess.run(["git", "-C", str(copy), "remote", "add", "origin", url], check=True)
    assert src.available
    assert not Source("web", copy, url="https://example.com/acme/other.git").available
    assert Source("web", copy).available                       # a path entry needs no clone
    second = "https://example.com/acme/second.git"
    subprocess.run(["git", "-C", str(copy), "remote", "set-url", "--add", "origin", second], check=True)
    assert src.available and not Source("web", copy, url=second).available      # git fetches from the first url


def _client(base_url: str, seen: list[str], fallback: str = "", **env: str):
    httpx = pytest.importorskip("httpx")         # an optional extra ([server] or [llm])
    from codetwin.llm.providers import LLMClient, Settings

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json={"choices": []})

    settings = Settings(provider="custom", fallback=fallback, model="m", base_url=base_url)
    return LLMClient(settings, env={"CODETWIN_LLM_API_KEY": "test-key", **env}, transport=httpx.MockTransport(handler))


def test_api_key_is_not_sent_over_plain_http() -> None:
    seen: list[str] = []
    client = _client("http://llm.example.com/v1", seen, fallback="gemini", GEMINI_API_KEY="test-key")
    from codetwin.llm.providers import LLMError

    with pytest.raises(LLMError, match="without TLS"):
        client.chat([])
    assert seen == []                                          # nothing sent, not even to the fallback
    assert client.available() == []


@pytest.mark.parametrize(("base_url", "trusted"), [("http://localhost:8000/v1", False), ("https://llm.example.com/v1", True)])
def test_a_key_for_localhost_does_not_go_through_an_environment_proxy(
        base_url: str, trusted: bool, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _client(base_url, [])
    import httpx

    made: list[bool] = []
    real = httpx.Client

    def spy(**kw):
        made.append(kw["trust_env"])
        return real(**kw)

    monkeypatch.setattr(httpx, "Client", spy)
    client.chat([])
    assert made == [trusted]


@pytest.mark.parametrize("base_url", ["https://llm.example.com/v1", "http://localhost:8000/v1", "http://127.0.0.1:8000/v1"])
def test_api_key_is_sent_over_https_and_to_localhost(base_url: str) -> None:
    seen: list[str] = []
    _client(base_url, seen).chat([])
    assert len(seen) == 1


@pytest.mark.parametrize(("ok", "incomplete"), [(None, True), (False, False), (True, False)])
def test_a_timed_out_test_file_makes_the_run_incomplete(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                       ok: bool | None, incomplete: bool) -> None:
    from codetwin.lang.generic import Generic

    lang = object.__new__(Generic)
    lang.root, lang.opts = tmp_path, {}

    class _Runner:
        def parallel_safe(self) -> bool:
            return True

    monkeypatch.setattr(Generic, "runner_for", lambda self, *a, **k: _Runner())
    monkeypatch.setattr(Generic, "project_dir", lambda self, t: "")
    monkeypatch.setattr(Generic, "_setup", lambda self, *a: None)
    monkeypatch.setattr(Generic, "is_test", lambda self, f: False)
    monkeypatch.setattr(Generic, "_run_one", lambda self, t, *a: (t, 0.1, ok, {"src/a": {1}}))
    assert lang.run_suite("a" * 40, ["t1"]).incomplete is incomplete


def test_a_hanging_setup_command_gives_an_incomplete_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from codetwin.lang.generic import Generic

    lang = object.__new__(Generic)
    lang.root, lang.opts = tmp_path, {}

    def hang(self: Generic, *a: object) -> None:
        raise subprocess.TimeoutExpired("setup", 1)

    monkeypatch.setattr(Generic, "runner_for", lambda self, *a, **k: object())
    monkeypatch.setattr(Generic, "project_dir", lambda self, t: "")
    monkeypatch.setattr(Generic, "_setup", hang)
    run = lang.run_suite("a" * 40, ["t1"])
    assert run.incomplete and "setup command" in run.notes[0]
    assert run.unrun == ["t1"] and run.failing == []


def test_sync_git_commands_ignore_an_inherited_repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from codetwin.crossrepo.sources import _git

    mine, other = tmp_path / "mine", tmp_path / "other"
    for d in (mine, other):
        subprocess.run(["git", "init", "-q", str(d)], check=True)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    out = _git(["rev-parse", "--show-toplevel"], cwd=mine)
    assert Path(out.stdout.strip()).resolve() == mine.resolve()
