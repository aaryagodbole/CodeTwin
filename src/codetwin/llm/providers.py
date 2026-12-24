"""Provider table and a small client for OpenAI-compatible chat completions (Groq, Gemini, OpenAI, Anthropic,
OpenRouter, a local Ollama, or any other OpenAI-compatible endpoint as `custom`)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

import httpx


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str              # OpenAI-compatible base, without the trailing /chat/completions
    key_env: str               # environment variable holding the API key; "" for a local server without keys
    default_model: str | None  # None: the model must be set ([llm] model or CODETWIN_LLM_MODEL)
    docs: str


# Every provider speaks the OpenAI chat-completions API, so any model behind one of these (or behind any other
# OpenAI-compatible server, see `custom`) works without provider-specific code.
PROVIDERS: dict[str, Provider] = {
    "groq": Provider("groq", "https://api.groq.com/openai/v1", "GROQ_API_KEY", "openai/gpt-oss-120b",
                     "https://console.groq.com/keys"),
    "gemini": Provider("gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY",
                       "gemini-3.8-flash", "https://aistudio.google.com/apikey"),
    "openai": Provider("openai", "https://api.openai.com/v1", "OPENAI_API_KEY", None,
                       "https://platform.openai.com/api-keys"),
    "anthropic": Provider("anthropic", "https://api.anthropic.com/v1", "ANTHROPIC_API_KEY", "claude-sonnet-5-5",
                          "https://console.anthropic.com/settings/keys"),
    "openrouter": Provider("openrouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY", "openrouter/auto",
                           "https://openrouter.ai/keys"),
    "ollama": Provider("ollama", "http://localhost:11434/v1", "", None, "https://ollama.com/download"),
}
CUSTOM_KEY_ENV = "CODETWIN_LLM_API_KEY"


class LLMError(RuntimeError):
    """The provider returned an error."""


class LLMNotConfigured(LLMError):
    """No provider has an API key; LLM features are switched off, everything else works."""


class LLMRateLimited(LLMError):
    """The provider's free-tier limit was reached (HTTP 429)."""


@dataclass
class Settings:
    provider: str = "groq"
    fallback: str = "gemini"
    model: str | None = None              # override for the main provider
    fallback_model: str | None = None     # override for the fallback provider
    timeout: float = 60.0
    base_url: str | None = None           # provider "custom": any OpenAI-compatible endpoint
    key_env: str = CUSTOM_KEY_ENV         # provider "custom": variable holding its key ("" for none)

    def provider_named(self, name: str) -> Provider:
        if name == "custom":
            if not self.base_url:
                raise ValueError('[llm] provider "custom" needs base_url (or CODETWIN_LLM_BASE_URL)')
            return Provider("custom", self.base_url.rstrip("/"), self.key_env, None, "")
        return PROVIDERS[name]

    def chain(self) -> list[tuple[Provider, str | None]]:
        """Providers to try in order, with the model for each (None: no model configured)."""
        main = self.provider_named(self.provider)
        out = [(main, self.model or main.default_model)]
        if self.fallback and self.fallback != self.provider:
            fb = self.provider_named(self.fallback)
            out.append((fb, self.fallback_model or fb.default_model))
        return out


def settings_from_config(cfg, env: dict[str, str] | None = None) -> Settings:
    """[llm] from .codetwin.toml; CODETWIN_LLM_PROVIDER / _MODEL / _BASE_URL in the environment override it, so a
    model can be switched for one run without editing the file."""
    env = dict(os.environ) if env is None else env
    sec = cfg.section("llm")
    sec = sec if isinstance(sec, dict) else {}
    provider = env.get("CODETWIN_LLM_PROVIDER") or str(sec.get("provider", "groq"))
    base_url = env.get("CODETWIN_LLM_BASE_URL") or sec.get("base_url") or None
    s = Settings(provider=provider.lower(), fallback=str(sec.get("fallback", "gemini")).lower(),
                 model=env.get("CODETWIN_LLM_MODEL") or sec.get("model") or None,
                 fallback_model=env.get("CODETWIN_LLM_FALLBACK_MODEL") or sec.get("fallback_model") or None,
                 timeout=float(sec.get("timeout", 60)),
                 base_url=base_url, key_env=str(sec.get("key_env", CUSTOM_KEY_ENV)))
    known = [*PROVIDERS, "custom"]
    for name in (s.provider, s.fallback):
        if name and name not in known:
            raise ValueError(f"[llm] unknown provider {name!r}; choose one of {', '.join(known)}")
    s.chain()                                   # a custom provider without base_url fails here, not on first use
    return s


@dataclass
class LLMClient:
    settings: Settings
    env: dict[str, str] = field(default_factory=lambda: dict(os.environ))
    transport: httpx.BaseTransport | None = None     # tests inject a mock transport

    def _ready(self, p: Provider, model: str | None) -> bool:
        key = self.env.get(p.key_env) if p.key_env else None
        return bool(model) and (not p.key_env or bool(key)) and (not key or _safe_for_key(p.base_url))

    def _refusal(self) -> str | None:
        """Why the configured provider must not be used at all, or None. Falling back instead would send prompts
        meant for that endpoint to another company's."""
        p = self.settings.provider_named(self.settings.provider)
        if p.key_env and self.env.get(p.key_env) and not _safe_for_key(p.base_url):
            return (f"{p.name}: the API key is not sent to {p.base_url} without TLS; "
                    "use an https:// base_url (http:// is allowed for localhost only)")
        return None

    def available(self) -> list[tuple[Provider, str]]:
        """The configured chain, keeping providers with a model and a key (or no key needed). If none is ready,
        any hosted provider whose key is set, with its default model: exporting e.g. OPENROUTER_API_KEY is enough."""
        if self._refusal():
            return []
        ready = [(p, m) for p, m in self.settings.chain() if m and self._ready(p, m)]
        if ready:
            return ready
        return [(p, p.default_model) for p in PROVIDERS.values()
                if p.key_env and p.default_model and self.env.get(p.key_env)]

    def status(self) -> dict[str, Any]:
        chain = self.settings.chain()
        rows = [{"name": p.name, "model": m, "key_env": p.key_env, "has_key": not p.key_env or bool(self.env.get(p.key_env)),
                 "get_key": p.docs, "needs_model": not m} for p, m in chain]
        used = self.available()
        names = {p.name for p, _ in chain}
        rows += [{"name": p.name, "model": m, "key_env": p.key_env, "has_key": True, "get_key": p.docs,
                  "needs_model": False, "detected": True} for p, m in used if p.name not in names]
        shown = {r["name"] for r in rows}
        return {"providers": rows, "enabled": bool(used),
                "other_keys": [p.key_env for p in PROVIDERS.values() if p.key_env and p.name not in shown]}

    def chat(self, messages: list[dict], tools: list[dict] | None = None, reasoning: str | None = None,
             **extra: Any) -> dict[str, Any]:
        """One chat completion. Tries the provider, then the fallback on a missing key or any failure (rate limit,
        rejected key, unknown model, network); the last provider's error is raised if none answers.
        `reasoning` ("low", "medium", "high") is sent as `reasoning_effort` only to models known to take it (gpt-oss
        on Groq, Gemini): a reasoning model spends tokens thinking before it answers, so a short answer under a
        small max_tokens can come back empty unless the effort is low.
        Returns the OpenAI-format response plus ``codetwin_provider`` and ``codetwin_model``."""
        if refusal := self._refusal():
            raise LLMError(refusal)
        chain = self.available()
        if not chain:
            missing = [p for p, m in self.settings.chain() if not m]
            if missing:
                raise LLMNotConfigured(f"no model set for {missing[0].name}; set [llm] model or CODETWIN_LLM_MODEL")
            names = " or ".join(p.key_env for p, _ in self.settings.chain() if p.key_env)
            raise LLMNotConfigured(f"no LLM API key set; export {names} (or another provider's key, see "
                                   "docs/llm.md) to enable explanations")
        last: LLMError | None = None
        for provider, model in chain:
            body: dict[str, Any] = {"model": model, "messages": messages, **extra}
            if reasoning and _takes_reasoning_effort(provider, model):
                body["reasoning_effort"] = reasoning
            if tools:
                body["tools"] = tools
            key = self.env.get(provider.key_env) if provider.key_env else None
            # a keyed plain-http request is to localhost (_ready): it must not leave through HTTP_PROXY
            direct = bool(key) and provider.base_url.lower().startswith("http://")
            try:
                with httpx.Client(timeout=self.settings.timeout, transport=self.transport,
                                  trust_env=not direct) as http:
                    r = http.post(f"{provider.base_url}/chat/completions", json=body,
                                  headers={"Authorization": f"Bearer {key}"} if key else {})
            except httpx.HTTPError as e:
                last = LLMError(f"{provider.name}: {e}")
                continue
            if r.status_code == 429:
                last = LLMRateLimited(f"{provider.name}: free-tier rate limit reached; try again shortly")
                continue
            if r.status_code >= 400:          # wrong key, unknown model, provider down: try the next one
                last = LLMError(f"{provider.name} returned {r.status_code}: {r.text[:300]}")
                continue
            data = r.json()
            data["codetwin_provider"], data["codetwin_model"] = provider.name, model
            return data
        raise last or LLMError("no provider answered")


def _safe_for_key(base_url: str) -> bool:
    """A bearer key may go over https, or over http to this machine only."""
    try:
        url = httpx.URL(base_url)
    except httpx.InvalidURL:
        return False
    return url.scheme == "https" or (url.scheme == "http" and url.host in ("localhost", "127.0.0.1", "::1"))


def _takes_reasoning_effort(provider: Provider, model: str) -> bool:
    return (provider.name == "groq" and "gpt-oss" in model) or provider.name == "gemini"


def client_from_config(cfg) -> LLMClient:
    return LLMClient(settings_from_config(cfg))
