# LLM settings (any OpenAI-compatible model)

CodeTwin can use an LLM to **explain** its evidence in plain language (dashboard chat, editor). The LLM
never decides proceed/abstain, never changes the risk number, and its text is never stored as evidence;
those come from the calibrated engine only.

Every provider is reached through the OpenAI-compatible chat API, so any model behind one of them works, and
`custom` takes any other OpenAI-compatible server (vLLM, LM Studio, LiteLLM, Azure, a company gateway).

| Provider | Default model | Key variable | Get a key |
|---|---|---|---|
| `groq` (default) | `openai/gpt-oss-120b` | `GROQ_API_KEY` | https://console.groq.com/keys |
| `gemini` (fallback) | `gemini-3.8-flash` | `GEMINI_API_KEY` | https://aistudio.google.com/apikey |
| `openai` | none: set `model` | `OPENAI_API_KEY` | https://platform.openai.com/api-keys |
| `anthropic` | `claude-sonnet-5-5` | `ANTHROPIC_API_KEY` | https://console.anthropic.com/settings/keys |
| `openrouter` (one key, many models) | `openrouter/auto` | `OPENROUTER_API_KEY` | https://openrouter.ai/keys |
| `ollama` (local, offline, no key) | none: set `model`, e.g. `llama3.2` | none | https://ollama.com/download |
| `custom` | none: set `model` | `CODETWIN_LLM_API_KEY` (or `key_env`) | your server |

If the configured providers have no key, CodeTwin uses any hosted provider above whose key is set, with its
default model: exporting `OPENROUTER_API_KEY` or `ANTHROPIC_API_KEY` alone is enough.

To switch model for one run without editing the file:

```bash
CODETWIN_LLM_PROVIDER=ollama CODETWIN_LLM_MODEL=llama3.2 codetwin serve        # local model, no internet
CODETWIN_LLM_PROVIDER=openrouter CODETWIN_LLM_MODEL=meta-llama/llama-3.3-70b-instruct codetwin serve
CODETWIN_LLM_PROVIDER=custom CODETWIN_LLM_BASE_URL=http://localhost:8000/v1 CODETWIN_LLM_MODEL=my-model codetwin serve
```

## Setup

```bash
export GROQ_API_KEY=...        # and/or
export GEMINI_API_KEY=...
codetwin llm --test            # shows the settings and sends one short request
```

Keys are read from the environment only; never put them in `.codetwin.toml` or commit them
(`.env` files are gitignored; `.env.example` lists the variables). Without any key, LLM features are off and
everything else works.

## Settings (`.codetwin.toml`)

```toml
[llm]
provider = "groq"                # groq | gemini | openai | anthropic | openrouter | ollama | custom
fallback = "gemini"              # tried when the provider has no key or hits its free-tier limit; "" for none
# model = "openai/gpt-oss-120b"  # override the provider's default model (required for openai, ollama, custom)
# fallback_model = "gemini-pro-latest"   # override the fallback provider's default model
# base_url = "http://localhost:8000/v1"   # provider "custom": an OpenAI-compatible endpoint
# key_env = "MY_GATEWAY_KEY"     # provider "custom": variable holding its key ("" for none)
# timeout = 60                   # seconds
```

## Free tiers and privacy

- Free-tier limits are set per account or project by the provider and change over time; check the provider's
  console. When a limit is hit (HTTP 429), CodeTwin tries the fallback provider, then reports the limit.
- What is sent: the question and the evidence the tools return (file paths, test names, line numbers, short
  code context). Groq states it does not train on API data; Gemini's free tier may use content to improve
  Google's products; check the terms of any other provider you choose. For code you are not allowed to share,
  use `ollama` (nothing leaves the machine) or leave the keys unset.
