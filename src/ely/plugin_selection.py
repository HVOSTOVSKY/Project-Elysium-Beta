"""Explicit, offline changes to the plugin selection in a public profile."""

import json
import re
import tomllib
from pathlib import Path

from .kernel.registry import Registry

HEADER = re.compile(r"(?m)^[ \t]*\[[ \t]*plugins[ \t]*\][ \t]*(?:#.*)?\r?$")
ARRAY = re.compile(r"(?m)^[ \t]*disabled[ \t]*=[ \t]*\[(?P<body>(?:[^#\]]|#[^\n]*)*)\]")
TOKEN = re.compile(r"""#[^\n]*|['"]([a-z][a-z0-9_]*)['"]|,""")
ALIASES = {"desktop_control": "desktop", "web_search": "web"}


def patch_exclusions(original, disabled):
    """Preserve other sections, comments, and line endings. Reject ambiguous edits."""
    text = original.decode("utf8")
    expected = tomllib.loads(text)
    section = expected.get("plugins", {})
    old = section.get("disabled", [])
    if old == disabled:
        return original
    newline = "\r\n" if "\r\n" in text else "\n"
    setting = "disabled = " + json.dumps(disabled)
    if "plugins" not in expected:
        result = text + newline + "[plugins]" + newline + setting + newline
    elif "disabled" not in section:
        result = HEADER.sub(
            lambda match: (
                match[0].rstrip("\r")
                + newline
                + setting
                + ("\r" if match[0].endswith("\r") else "")
            ),
            text,
            count=1,
        )
    else:

        def replace(match):
            tokens = list(TOKEN.finditer(match["body"]))
            if [m[1] for m in tokens if m[1]] != old:
                return match[0]
            edits = []
            for i, item in enumerate(tokens):
                if not item[1] or item[1] in disabled:
                    continue
                edits.append(item.span())
                following = next(
                    (t for t in tokens[i + 1 :] if not t[0].startswith("#")), None
                )
                if following and following[0] == ",":
                    edits.append(following.span())
            body = match["body"]
            for a, b in reversed(edits):
                body = body[:a] + body[b:]
            extra = [json.dumps(k) for k in disabled if k not in old]
            if extra:
                body = (
                    ", ".join(extra)
                    + (", " if any(k in disabled for k in old) else "")
                    + body
                )
            return match[0][: match.start("body") - match.start()] + body + "]"

        result = ARRAY.sub(replace, text)
    expected.setdefault("plugins", {})["disabled"] = disabled
    if tomllib.loads(result) != expected:
        raise ValueError("Cannot safely update [plugins].disabled in this TOML layout")
    return result.encode("utf8")


def configure(cfg, config, action, names, dry_run):
    from .catalog import valid_name, write_defaults

    if config.is_symlink() or not config.is_file():
        raise ValueError("Expected a regular ely.toml")
    original = config.read_bytes()
    raw = tomllib.loads(original.decode("utf8"))
    previous = raw.get("plugins", {}).get("disabled", [])
    if (
        not isinstance(previous, list)
        or not all(valid_name(k) for k in previous)
        or previous != cfg.plugins.disabled
    ):
        raise ValueError("Invalid or changed [plugins].disabled")
    dirs = [Path(d).expanduser() for d in cfg.plugins.dirs]
    installed = {}
    for m in Registry(None, dirs).discover():
        if m.name in installed:
            raise ValueError(f"Ambiguous plugin: {m.name}")
        installed[m.name] = m
    targets = list(dict.fromkeys(ALIASES.get(k, k) for k in names))
    for key in targets:
        m = installed.get(key)
        if not valid_name(key) or not m or not (m.path / "plugin.py").is_file():
            raise ValueError(f"Plugin unavailable: {key}")
        if action == "enable" and not m.enabled:
            raise ValueError(f"Disabled by manifest: {key}")
    if action == "enable":
        updated = [k for k in previous if k not in targets]
    else:
        updated = [k for k in targets if k not in previous] + previous

    def check(key, visiting):
        if key in visiting:
            raise ValueError(f"Dependency cycle: {key}")
        for req in installed[key].requires:
            if req not in installed or not installed[req].enabled or req in updated:
                raise ValueError(f"{key} requires {req}")
            check(req, visiting | {key})

    if action == "enable":
        for key in targets:
            check(key, set())
    else:
        for key, m in installed.items():
            if key not in updated and m.enabled:
                for req in m.requires:
                    if req in targets and req not in previous:
                        raise ValueError(f"{key} requires {req}")
    patched = patch_exclusions(original, updated)
    for key in targets:
        print(action, key, *installed[key].permissions)
    if not dry_run and patched != original:
        write_defaults(config, (original, patched))
        print("Restart Elysium", config)
    elif dry_run:
        print("Dry run", config)
