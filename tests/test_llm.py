import json

import pytest

pytest.importorskip("httpx")  # an optional extra ([server] or [llm]): skip without it

import httpx

from codetwin import config
from codetwin.cli import main
from codetwin.llm import LLMClient, LLMNotConfigured, LLMRateLimited, Settings, settings_from_config


def _ok(model):
    return {"choices": [{"message": {"role": "assistant", "content": "ok"}}], "model": model}


def test_defaults_and_config(toy_repo):
    main(["-C", str(toy_repo), "init"])
    s = settings_from_config(config.load(toy_repo))          # the template has an [llm] section
    assert (s.provider, s.fallback) == ("groq", "gemini")
    chain = [(p.name, m) for p, m in s.chain()]
    assert chain == [("groq", "openai/gpt-oss-120b"), ("gemini", "gemini-3.8-flash")]
    path = toy_repo / ".codetwin.toml"
    path.write_text(path.read_text().replace('provider = "groq"', 'provider = "nonesuch"'))
    with pytest.raises(ValueError, match="unknown provider"):
        settings_from_config(config.load(toy_repo))


def test_no_key_means_switched_off():
    c = LLMClient(Settings(), env={})
    assert c.status()["enabled"] is False
    with pytest.raises(LLMNotConfigured, match="GROQ_API_KEY or GEMINI_API_KEY"):
        c.chat([{"role": "user", "content": "hi"}])


def test_request_shape_and_fallback_on_rate_limit():
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        seen.append((req.url.host, req.headers.get("authorization"), body["model"], "tools" in body))
        if req.url.host == "api.groq.com":
            return httpx.Response(429, json={"error": "rate limit"})
        return httpx.Response(200, json=_ok(body["model"]))

    c = LLMClient(Settings(), env={"GROQ_API_KEY": "g", "GEMINI_API_KEY": "m"},
                  transport=httpx.MockTransport(handler))
    tools = [{"type": "function", "function": {"name": "get_graph", "parameters": {"type": "object"}}}]
    r = c.chat([{"role": "user", "content": "hi"}], tools=tools)
    assert r["codetwin_provider"] == "gemini" and r["codetwin_model"] == "gemini-3.8-flash"
    assert seen == [("api.groq.com", "Bearer g", "openai/gpt-oss-120b", True),
                    ("generativelanguage.googleapis.com", "Bearer m", "gemini-3.8-flash", True)]


def test_only_fallback_key_and_rate_limit_everywhere():
    c = LLMClient(Settings(), env={"GEMINI_API_KEY": "m"},
                  transport=httpx.MockTransport(lambda req: httpx.Response(429)))
    assert [p.name for p, _ in c.available()] == ["gemini"]
    with pytest.raises(LLMRateLimited):
        c.chat([{"role": "user", "content": "hi"}])


def test_cli_status(toy_repo, capsys, monkeypatch):
    main(["-C", str(toy_repo), "init"])
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    capsys.readouterr()
    assert main(["-C", str(toy_repo), "llm", "--json"]) == 0
    st = json.loads(capsys.readouterr().out)
    assert st["enabled"] and [p["has_key"] for p in st["providers"]] == [False, True]


def _cfg(tmp_path, llm: str):
    (tmp_path / ".codetwin.toml").write_text(f"[llm]\n{llm}\n")
    return config.load(tmp_path)


def test_any_openai_compatible_model(tmp_path):
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        seen.append((str(req.url), req.headers.get("authorization"), body["model"]))
        return httpx.Response(200, json=_ok(body["model"]))
    cfg = _cfg(tmp_path, 'provider = "custom"\nfallback = ""\nbase_url = "https://gw.local/v1/"\nmodel = "my-model"')
    s = settings_from_config(cfg, env={})
    r = LLMClient(s, env={"CODETWIN_LLM_API_KEY": "k"}, transport=httpx.MockTransport(handler)).chat(
        [{"role": "user", "content": "hi"}])
    assert r["codetwin_provider"] == "custom"
    # a local Ollama needs no key and sends no Authorization header; the environment overrides the file
    s = settings_from_config(cfg, env={"CODETWIN_LLM_PROVIDER": "ollama", "CODETWIN_LLM_MODEL": "llama3.2"})
    c = LLMClient(s, env={}, transport=httpx.MockTransport(handler))
    assert c.status()["enabled"] and c.chat([{"role": "user", "content": "hi"}])["codetwin_model"] == "llama3.2"
    assert seen == [("https://gw.local/v1/chat/completions", "Bearer k", "my-model"),
                    ("http://localhost:11434/v1/chat/completions", None, "llama3.2")]


def test_a_key_for_another_provider_is_detected(tmp_path):
    c = LLMClient(settings_from_config(_cfg(tmp_path, 'provider = "groq"'), env={}), env={"OPENROUTER_API_KEY": "o"},
                  transport=httpx.MockTransport(lambda req: httpx.Response(200, json=_ok("openrouter/auto"))))
    assert [(p.name, m) for p, m in c.available()] == [("openrouter", "openrouter/auto")]
    st = c.status()
    assert st["enabled"] and st["providers"][-1]["detected"] and "OPENROUTER_API_KEY" not in st["other_keys"]


def test_missing_model_and_base_url_are_explained(tmp_path):
    with pytest.raises(ValueError, match="base_url"):
        settings_from_config(_cfg(tmp_path, 'provider = "custom"'), env={})
    s = settings_from_config(_cfg(tmp_path, 'provider = "openai"\nfallback = ""'), env={})
    with pytest.raises(LLMNotConfigured, match="no model set for openai"):
        LLMClient(s, env={"OPENAI_API_KEY": "x"}).chat([{"role": "user", "content": "hi"}])


def test_any_provider_error_falls_back():
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "api.groq.com":
            return httpx.Response(401, json={"error": "invalid key"})
        return httpx.Response(200, json=_ok("gemini-3.8-flash"))
    c = LLMClient(Settings(), env={"GROQ_API_KEY": "bad", "GEMINI_API_KEY": "m"}, transport=httpx.MockTransport(handler))
    assert c.chat([{"role": "user", "content": "hi"}])["codetwin_provider"] == "gemini"


def test_fallback_model_is_configurable(tmp_path):
    s = settings_from_config(_cfg(tmp_path, 'fallback_model = "gemini-pro-latest"'), env={})
    assert [(p.name, m) for p, m in s.chain()] == [("groq", "openai/gpt-oss-120b"), ("gemini", "gemini-pro-latest")]


def test_low_reasoning_effort_only_where_supported(tmp_path):
    bodies = []

    def handler(req: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(req.content))
        return httpx.Response(200, json=_ok("m"))
    LLMClient(Settings(), env={"GROQ_API_KEY": "g"}, transport=httpx.MockTransport(handler)).chat(
        [{"role": "user", "content": "hi"}], reasoning="low")
    s = settings_from_config(_cfg(tmp_path, 'provider = "ollama"\nmodel = "llama3.2"'), env={})
    LLMClient(s, env={}, transport=httpx.MockTransport(handler)).chat([{"role": "user", "content": "hi"}], reasoning="low")
    assert bodies[0]["reasoning_effort"] == "low" and "reasoning_effort" not in bodies[1]
