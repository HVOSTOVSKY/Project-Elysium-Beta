"""Independent, explicitly configured endpoints for each inference role."""

import re
from dataclasses import replace
from urllib.parse import urlsplit

LOCAL = {"127.0.0.1", "localhost", "::1"}


def endpoint(url: str) -> str:
    if not isinstance(url, str):
        raise ValueError("Expected a base URL")
    parts = urlsplit(url)
    if (parts.scheme not in {"http", "https"} or not parts.hostname
            or parts.username is not None or parts.password is not None
            or parts.query or parts.fragment or parts.port == 0
            or any(c.isspace() or c == chr(92) for c in url)):
        raise ValueError("Expected a base URL without credentials, query or fragment")
    if parts.scheme == "http" and parts.hostname not in LOCAL:
        raise ValueError("Remote servers require HTTPS")
    return url.rstrip("/") if parts.path.strip("/") else url.rstrip("/") + "/v1"


ENGINES = {
    "llama.cpp": "http://127.0.0.1:8080/v1",
    "ollama": "http://127.0.0.1:11434/v1",
    "lmstudio": "http://127.0.0.1:1234/v1",
    "vllm": "http://127.0.0.1:8000/v1",
    "tabbyapi": "http://127.0.0.1:5000/v1",
    "compatible": "",
    "openai": "https://api.openai.com/v1",
    "openrouter": "https://openrouter.ai/api/v1",
    "anthropic": "https://api.anthropic.com/v1",
}
ROLES = ("chat", "code", "fast", "vision")


def local_model_endpoint(address):
    """The local launcher binds one IPv4 loopback port and serves /v1."""
    try:
        url = urlsplit(address)
        return bool(
            url.scheme == "http"
            and url.hostname in ("localhost", "127.0.0.1")
            and url.port
            and url.path.rstrip("/") == "/v1"
            and url.username is None
            and url.password is None
            and not (url.query or url.fragment)
        )
    except ValueError:
        return False


def managed_server(model):
    """Process controls are only available for the native local server."""
    return (
        getattr(model, "protocol", "native") == "native"
        and getattr(model, "api_key", "") in ("", "none")
        and local_model_endpoint(getattr(model, "base_url", ""))
    )


def role_model(base, spec, env):
    if not isinstance(spec, dict) or set(spec) - {
        "provider",
        "url",
        "model",
        "key_env",
        "context",
        "max_tokens",
    }:
        raise ValueError(
            "Use provider, url, model, key_env, context or max_tokens in roles"
        )
    engine = spec.get("provider", "compatible")
    model = spec.get("model")
    if (
        not isinstance(engine, str) or engine not in ENGINES
        or not isinstance(model, str)
        or not model.strip()
        or not model.isprintable()
    ):
        raise ValueError("Invalid provider or model")
    url = endpoint(spec.get("url", ENGINES[engine]))
    key = spec.get("key_env")
    if key is not None and (
        not isinstance(key, str) or not re.fullmatch(r"ELY_[A-Z0-9_]+", key) or not env.get(key)
    ):
        raise ValueError("Missing ELY_ credential for role")
    if not key and engine in ("anthropic", "openai", "openrouter"):
        raise ValueError("Configure key_env for cloud providers")
    ctx = spec.get("context", base.ctx)
    if type(ctx) is not int or ctx < 1024:
        raise ValueError("Invalid context")
    cap = spec.get("max_tokens", min(base.max_tokens, ctx // 2))
    if type(cap) is not int or not 0 < cap < ctx:
        raise ValueError("Invalid output token budget")
    protocol = {"llama.cpp": "native", "anthropic": "anthropic"}.get(
        engine, "compatible"
    )
    return replace(
        base,
        name=model,
        base_url=url,
        api_key=env[key] if key else "",
        ctx=ctx,
        max_tokens=cap,
        protocol=protocol,
    )


def configure(cfg, roles, env):
    if not isinstance(roles, dict) or set(roles) - set(ROLES):
        raise ValueError("Invalid model role")
    cfg.roles = {role: role_model(cfg.model, spec, env) for role, spec in roles.items()}
    cfg.model = cfg.roles.get("chat", cfg.model)
