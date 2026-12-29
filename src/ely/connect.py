"""Discover local servers and select a model connection."""

import argparse
import json
import os
import re
import sys
import tomllib
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from .paths import profile_home, resolve_paths
from .providers import LOCAL, endpoint

PORTS = (8000, 8080, 11434, 1234)
LIMIT = 2 * 1024**2


def models(url: str, key: str) -> list[str]:
    parts = urlsplit(endpoint(url))
    if not parts.hostname:
        raise ValueError("Missing server hostname")
    cls = HTTPSConnection if parts.scheme == "https" else HTTPConnection
    conn = cls(parts.hostname, parts.port, timeout=2 if parts.hostname in LOCAL else 10)
    try:
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        conn.request("GET", parts.path + "/models", headers=headers)
        reply = conn.getresponse()
        if reply.status != 200:
            raise ValueError(f"HTTP {reply.status}")
        raw = reply.read(LIMIT + 1)
        if len(raw) > LIMIT:
            raise ValueError("Model list too large")
        doc = json.loads(raw)
        if not isinstance(doc, dict) or not isinstance(doc.get("data"), list):
            raise ValueError("Expected a model list")
        return sorted({row["id"] for row in doc["data"] if isinstance(row, dict)
                       and isinstance(row.get("id"), str) and row["id"].isprintable()
                       and row["id"].strip()})
    finally:
        conn.close()


def apply_connection(cfg, path: Path, env=None) -> None:
    env = os.environ if env is None else env
    if not path.exists():
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("url"), str):
        raise ValueError("Invalid connection file")
    cfg.base_url = endpoint(data["url"])
    cfg.name = data.get("model")
    if not isinstance(cfg.name, str) or not cfg.name.strip():
        raise ValueError("Missing model ID")
    cfg.protocol = "native" if data.get("native") else "compatible"
    cfg.api_key = env.get("ELY_API_KEY", "") if data.get("use_key") else ""
    if data.get("use_key") and not cfg.api_key:
        raise ValueError("Set ELY_API_KEY for this connection")
    if data.get("context") is not None:
        limit = data["context"]
        if type(limit) is not int or limit < 1024:
            raise ValueError("Context must be at least 1024 tokens")
        cfg.ctx = limit
        cfg.max_tokens = min(cfg.max_tokens, limit // 2)


def save(data, replace):
    root = profile_home()
    root.mkdir(parents=True, exist_ok=True)
    path = root / "connection.json"
    with NamedTemporaryFile("w", encoding="utf-8", dir=root, delete=False) as stream:
        temp = Path(stream.name)
        json.dump(data, stream, ensure_ascii=False, indent=2)
    try:
        if replace:
            temp.replace(path)
        else:
            try:
                path.hardlink_to(temp)
            except FileExistsError as error:
                raise ValueError("Connection already exists. Use --replace to change it") from error
    finally:
        temp.unlink(missing_ok=True)
    print("Saved", path)
    config = resolve_paths().config / "ely.toml"
    if config.is_file():
        try:
            with config.open("rb") as stream:
                roles = tomllib.load(stream).get("roles", {})
        except (OSError, ValueError):
            print(f"Could not check model roles in {config}", file=sys.stderr)
        else:
            if isinstance(roles, dict) and "chat" in roles:
                print(f"The active chat still uses [roles.chat] in {config}. "
                      "Edit that role to change providers.", file=sys.stderr)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Find local chat servers or configure an explicit endpoint")
    parser.add_argument("--url", help="API base URL including any provider prefix")
    parser.add_argument("--model", help="Exact model ID")
    parser.add_argument("--manual", action="store_true", help="Skip the model-list request")
    parser.add_argument("--use-key", action="store_true", help="Use ELY_API_KEY only for the explicit URL")
    parser.add_argument("--native", action="store_true", help="Enable native sampling and token counting")
    parser.add_argument("--context", type=int, help="Context window in tokens")
    parser.add_argument("--save", action="store_true")
    parser.add_argument("--replace", action="store_true")
    args = parser.parse_args(argv)
    if args.manual and not (args.url and args.model):
        parser.error("--manual requires --url and --model")
    if args.replace and not args.save:
        parser.error("--replace requires --save")
    if args.context is not None and args.context < 1024:
        parser.error("Context must be at least 1024 tokens")
    key = os.environ.get("ELY_API_KEY", "") if args.use_key else ""
    if args.use_key and (not args.url or not key):
        parser.error("--use-key requires --url and ELY_API_KEY")
    if args.model is not None and (not args.model.strip() or not args.model.isprintable()):
        parser.error("Invalid model ID")
    try:
        urls = [endpoint(args.url)] if args.url else [f"http://127.0.0.1:{p}/v1" for p in PORTS]
        found = []
        for url in urls:
            try:
                names = [args.model] if args.manual else models(url, key)
            except (OSError, ValueError, HTTPException) as error:
                if args.url:
                    parser.error(f"Model list unavailable ({type(error).__name__}). Check the URL or use --manual")
                continue
            for name in names:
                if not args.model or args.model == name:
                    print(url, name)
                    found.append((url, name))
        if not found:
            parser.error("No matching models. Start a local server or specify --url")
        if args.save:
            if len(found) != 1:
                parser.error("Choose one result with --url and --model")
            url, name = found[0]
            save({"url": url, "model": name, "native": args.native, "context": args.context,
                  "use_key": args.use_key}, args.replace)
    except (ValueError, OSError) as error:
        parser.error(str(error))


def miniapp_url(origin: str, *, studio: bool = True) -> str:
    """Convert a public HTTPS origin into the selected Mini App entry point."""
    if not origin:
        return ""
    if not isinstance(origin, str) or not origin.isascii() or not origin.isprintable():
        raise ValueError("Expected an HTTPS origin")
    parts = urlsplit(origin)
    if (
        not origin.startswith("https://")
        or not parts.hostname
        or parts.username is not None
        or len(parts.hostname) > 253
        or any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
               for label in parts.hostname.split("."))
        or parts.netloc.endswith(":")
        or parts.port == 0
        or any(c in origin for c in (" ", "?", "#", "\\", "%"))
        or parts.path not in ("", "/", "/telegram", "/telegram/")
    ):
        raise ValueError("Expected an HTTPS origin without credentials or a custom path")
    return "https://" + parts.netloc + ("/telegram" if studio else "/")
