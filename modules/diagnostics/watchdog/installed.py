"""Check installed modules without importing their code or touching a live database."""

import json
import os
import sys
import tomllib
from pathlib import Path


def check(root):
    failures = []
    modules = skills = scripts = 0
    if not root.is_dir() or root.is_symlink():
        raise ValueError("plugins")
    for module in sorted(root.iterdir()):
        if module.name.startswith((".", "_")) or not module.is_dir():
            continue
        name = module.name
        if module.is_symlink():
            failures.append(f"{name}: symlink")
            continue
        modules += 1
        manifest = module / "plugin.toml"
        try:
            if (
                manifest.is_symlink()
                or tomllib.loads(manifest.read_text(encoding="utf8"))["name"] != name
            ):
                raise ValueError(name)
            if not (module / "plugin.py").is_file():
                failures.append(f"{name}/plugin.py")
        except (OSError, KeyError, ValueError):
            failures.append(f"{name}/plugin.toml")
        for script in sorted(module.rglob("*.py")):
            label = script.relative_to(root).as_posix()
            try:
                if script.is_symlink():
                    raise ValueError(label)
                compile(script.read_bytes(), label, "exec")
                scripts += 1
            except (OSError, ValueError, SyntaxError) as exc:
                failures.append(f"{label} · {type(exc).__name__}")
        if name == "skills":
            bundled = module / "bundled"
            if bundled.is_symlink() or not bundled.is_dir():
                failures.append("skills/bundled")
                continue
            for path in sorted(bundled.glob("*/SKILL.md")):
                if path.is_symlink() or path.parent.is_symlink():
                    failures.append("skills/bundled · symlink")
                    continue
                parts = path.read_text(encoding="utf8").split("---", 2)
                if (
                    len(parts) < 3
                    or f"name: {path.parent.name}" not in parts[1].splitlines()
                    or not parts[2].strip()
                ):
                    failures.append(path.relative_to(root).as_posix())
                else:
                    skills += 1
            if not skills:
                failures.append("skills/bundled · empty")
    if not modules:
        failures.append("plugins · empty")
    return {"modules": modules, "scripts": scripts, "skills": skills, "failed": failures}


def exercise():
    from ely.core.store import Store
    from ely.i18n import LANGUAGES, pack

    for lang in LANGUAGES:
        if not pack(lang)["ui"]["main_menu"]:
            raise ValueError("locale")
    path = Path("test.sqlite")
    store = Store(path)
    try:
        store.set_user_setting("test", "example", 7)
    finally:
        store.db.close()
    reopened = Store(path)
    try:
        if reopened.user_setting("test", "example") != 7:
            raise ValueError("store")
    finally:
        reopened.db.close()


if __name__ == "__main__":
    os.environ["ELY_HOME"] = str(Path.cwd())
    sys.path.insert(0, sys.argv[1])
    result = check(Path(sys.argv[2]))
    try:
        exercise()
    except Exception as error:
        result["failed"].append(f"core · {type(error).__name__}")
    print(json.dumps(result))
