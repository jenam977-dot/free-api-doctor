# Free API Doctor

[![CI](https://github.com/jenam977-dot/free-api-doctor/actions/workflows/ci.yml/badge.svg)](https://github.com/jenam977-dot/free-api-doctor/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![PyPI](https://img.shields.io/pypi/v/free-api-doctor.svg)](https://pypi.org/project/free-api-doctor/)

**Which of your free AI APIs actually work right now?**

One command checks every OpenAI-compatible provider you have a key for —
model list, a real chat ping, latency — and tells you plainly what is
working, what is rate-limited, and what key is dead.

```
$ free-api-doctor
PROVIDER         STATUS   MODELS  CHAT   LATENCY    DETAIL
groq             OK       18      yes    412ms      llama-3.3-70b-versatile
openrouter       OK       312     yes    890ms      openrouter/free
cerebras         FAIL     0       no     -          rate_limit: HTTP 429: ...
my-gateway       FAIL     0       no     -          auth: HTTP 401: ...

2/4 providers working
```

Built from real pain: running a self-hosted multi-provider LLM gateway
where "the gateway is down" usually meant one provider's key or quota
died. Companion to
[llm-gateway-doctor](https://github.com/jenam977-dot/llm-gateway-doctor),
which deep-checks a single gateway.

## Install

```bash
pip install free-api-doctor
# or without a permanent install: pipx run free-api-doctor
```


Zero dependencies. Python ≥ 3.10 (TOML config needs 3.11+; JSON works everywhere).

## Use

Set the keys you have — known providers are auto-detected:

```bash
export GROQ_API_KEY=...        # also OPENROUTER_, OPENAI_, TOGETHER_,
export OPENROUTER_API_KEY=...  # MISTRAL_, DEEPSEEK_, CEREBRAS_,
free-api-doctor                # SAMBANOVA_, GEMINI_
```

Or list any OpenAI-compatible endpoints in a config file
(keys stay in environment variables, never in the file):

```bash
free-api-doctor --env-file .env           # keys already in a .env file
free-api-doctor --config providers.toml   # see examples/providers.toml
free-api-doctor --provider mine=https://llm.example.com/v1
```

Options:

| Flag | Meaning |
|---|---|
| `--format json\|markdown` | machine-readable / paste-into-issue output |
| `--no-chat` | only check `/models` (no token spend) |
| `--model NAME` | ping this model instead of the first listed |
| `--timeout SECONDS` | per-request timeout (default 15) |
| `--strict` | exit 1 unless **every** provider is OK (CI/cron) |
| `--env-file PATH` | read keys from a `.env` file (repeatable; real environment wins, values never printed) |

Exit code is 0 when at least one provider works, 1 when none do
(or with `--strict`, when any fails), 2 when no providers are configured.

## What it checks

For each provider, in parallel:

1. `GET /models` — reachable? key accepted? how many models?
2. `POST /chat/completions` — 1-token ping on the configured/first model.
3. Latency of the chat call, and a plain-English error class on failure:
   `auth`, `rate_limit`, `server`, `client`, `network`, `timeout`,
   `bad_response`.

API keys are read from the environment and **never printed** in any output.

## Develop

```bash
python -m pytest tests/ -q
PYTHONPATH=src python -m free_api_doctor.cli --help
```

## Contributing

Issues and pull requests welcome. Good first contributions: a new check/rule with a test, a provider preset, or a docs fix. Run the test suite before opening a PR (see Develop above, where present).

## License

MIT © Manas Jena
