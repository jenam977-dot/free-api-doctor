"""Core checks. Standard library only. API keys are never printed."""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field

# Known OpenAI-compatible endpoints, keyed by the env var holding the key.
PRESETS = {
    "OPENAI_API_KEY": ("openai", "https://api.openai.com/v1"),
    "OPENROUTER_API_KEY": ("openrouter", "https://openrouter.ai/api/v1"),
    "GROQ_API_KEY": ("groq", "https://api.groq.com/openai/v1"),
    "TOGETHER_API_KEY": ("together", "https://api.together.xyz/v1"),
    "MISTRAL_API_KEY": ("mistral", "https://api.mistral.ai/v1"),
    "DEEPSEEK_API_KEY": ("deepseek", "https://api.deepseek.com/v1"),
    "CEREBRAS_API_KEY": ("cerebras", "https://api.cerebras.ai/v1"),
    "SAMBANOVA_API_KEY": ("sambanova", "https://api.sambanova.ai/v1"),
    "GEMINI_API_KEY": ("gemini", "https://generativelanguage.googleapis.com/v1beta/openai"),
}


@dataclass
class Provider:
    name: str
    base_url: str
    api_key: str = ""
    model: str = ""  # empty = use first model from /models

    def public(self) -> dict:
        return {"name": self.name, "base_url": self.base_url, "model": self.model}


@dataclass
class Result:
    name: str
    base_url: str
    ok: bool = False
    models_ok: bool = False
    model_count: int = 0
    chat_ok: bool = False
    model_used: str = ""
    latency_ms: float | None = None
    error_class: str = ""
    error: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def classify(status: int | None, exc: Exception | None = None) -> str:
    if exc is not None:
        if isinstance(exc, TimeoutError) or "timed out" in str(exc).lower():
            return "timeout"
        return "network"
    if status in (401, 403):
        return "auth"
    if status == 429:
        return "rate_limit"
    if status and status >= 500:
        return "server"
    if status and status >= 400:
        return "client"
    return ""


def _request(provider: Provider, path: str, payload: dict | None, timeout: float):
    url = provider.base_url.rstrip("/") + path
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    req.add_header("Content-Type", "application/json")
    if provider.api_key:
        req.add_header("Authorization", f"Bearer {provider.api_key}")
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", "replace")
            return resp.status, json.loads(body) if body else {}, (time.perf_counter() - start) * 1000
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:300]
        raise ProviderError(classify(e.code), f"HTTP {e.code}: {body}") from None
    except Exception as e:  # network, timeout, bad JSON
        cls = "bad_response" if isinstance(e, json.JSONDecodeError) else classify(None, e)
        raise ProviderError(cls, str(e)[:300]) from None


class ProviderError(Exception):
    def __init__(self, error_class: str, message: str):
        super().__init__(message)
        self.error_class = error_class


def check_provider(provider: Provider, timeout: float = 15.0, chat: bool = True) -> Result:
    r = Result(name=provider.name, base_url=provider.base_url)
    try:
        _, data, ms = _request(provider, "/models", None, timeout)
        models = [m.get("id", "") for m in data.get("data", []) if isinstance(m, dict)]
        r.models_ok = True
        r.model_count = len(models)
        r.latency_ms = round(ms, 1)
        model = provider.model or (models[0] if models else "")
        r.model_used = model
        if chat and model:
            _, data, ms = _request(
                provider, "/chat/completions",
                {"model": model, "messages": [{"role": "user", "content": "ping"}], "max_tokens": 1},
                timeout,
            )
            if not data.get("choices"):
                raise ProviderError("bad_response", "chat response had no choices")
            r.chat_ok = True
            r.latency_ms = round(ms, 1)
        r.ok = r.models_ok and (r.chat_ok or not chat)
    except ProviderError as e:
        r.error_class, r.error = e.error_class, str(e)
    return r


def load_env_file(path: str) -> dict:
    """Parse a .env file into a dict. Values are never printed or logged.

    Supports KEY=value, export KEY=value, single/double quotes, blank lines
    and # comments. No variable expansion and no shell execution: a value
    like $(cmd) or ${OTHER} stays literal text.
    """
    out: dict = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export "):].lstrip()
            key, sep, value = line.partition("=")
            key = key.strip()
            if not sep or not key or not all(c.isalnum() or c == "_" for c in key):
                continue
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            else:
                # Unquoted value: a trailing " # comment" is not part of it.
                value = value.split(" #", 1)[0].strip()
            out[key] = value
    return out


def providers_from_env(env: dict | None = None) -> list[Provider]:
    env = os.environ if env is None else env
    out = []
    for var, (name, base) in PRESETS.items():
        if env.get(var):
            out.append(Provider(name=name, base_url=base, api_key=env[var]))
    # Generic custom endpoint
    if env.get("FREE_API_DOCTOR_BASE_URL"):
        out.append(Provider(
            name=env.get("FREE_API_DOCTOR_NAME", "custom"),
            base_url=env["FREE_API_DOCTOR_BASE_URL"],
            api_key=env.get("FREE_API_DOCTOR_API_KEY", ""),
            model=env.get("FREE_API_DOCTOR_MODEL", ""),
        ))
    return out


def providers_from_config(path: str, env: dict | None = None) -> list[Provider]:
    """TOML (Python 3.11+) or JSON. api_key_env names an env var; raw keys discouraged."""
    env = os.environ if env is None else env
    with open(path, "rb") as f:
        raw = f.read()
    if path.endswith(".json"):
        data = json.loads(raw)
    else:
        try:
            import tomllib
        except ModuleNotFoundError:
            raise ValueError("TOML config needs Python 3.11+; use JSON on older versions") from None
        data = tomllib.loads(raw.decode())
    out = []
    for entry in data.get("providers", []):
        key = entry.get("api_key", "")
        if entry.get("api_key_env"):
            key = env.get(entry["api_key_env"], "")
        out.append(Provider(
            name=entry["name"], base_url=entry["base_url"],
            api_key=key, model=entry.get("model", ""),
        ))
    return out


def render_table(results: list[Result]) -> str:
    lines = [f"{'PROVIDER':<16} {'STATUS':<8} {'MODELS':<7} {'CHAT':<6} {'LATENCY':<10} DETAIL"]
    for r in results:
        status = "OK" if r.ok else "FAIL"
        latency = f"{r.latency_ms:.0f}ms" if r.latency_ms is not None else "-"
        detail = r.model_used if r.ok else f"{r.error_class}: {r.error}"[:70]
        lines.append(f"{r.name:<16} {status:<8} {r.model_count:<7} {'yes' if r.chat_ok else 'no':<6} {latency:<10} {detail}")
    ok = sum(r.ok for r in results)
    lines.append(f"\n{ok}/{len(results)} providers working")
    return "\n".join(lines)


def render_markdown(results: list[Result]) -> str:
    lines = ["| Provider | Status | Models | Chat | Latency | Detail |",
             "|---|---|---:|---|---|---|"]
    for r in results:
        latency = f"{r.latency_ms:.0f}ms" if r.latency_ms is not None else "-"
        detail = (r.model_used if r.ok else f"{r.error_class}: {r.error}").replace("|", "\\|")[:90]
        lines.append(f"| {r.name} | {'✅ OK' if r.ok else '❌ FAIL'} | {r.model_count} | "
                     f"{'yes' if r.chat_ok else 'no'} | {latency} | {detail} |")
    ok = sum(r.ok for r in results)
    lines.append(f"\n**{ok}/{len(results)} providers working**")
    return "\n".join(lines)


def render_json(results: list[Result]) -> str:
    return json.dumps({
        "ok": sum(r.ok for r in results), "total": len(results),
        "providers": [r.to_dict() for r in results],
    }, indent=2)
