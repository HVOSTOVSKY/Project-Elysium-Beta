"""Build standalone module archives or a language-specific installation payload."""

import argparse
import hashlib
import json
import sys
import tomllib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1] / "modules"


def package(name: str, output: Path, *, locale: str | None = None) -> Path:
    if locale is not None:
        from ely.i18n import includes_asset

    matches = [p.parent for p in ROOT.glob("*/*/plugin.toml") if p.parent.name == name]
    matches.extend(p.parent for p in (ROOT.parent/"plugins").glob("*/plugin.toml") if p.parent.name == name)
    if len(matches) != 1:
        raise ValueError(f"Unknown or ambiguous module: {name}")
    directory = matches[0]
    manifest = tomllib.loads((directory / "plugin.toml").read_text(encoding="utf-8"))
    if manifest["name"] != name or not (directory / "plugin.py").is_file():
        raise ValueError(f"Invalid module: {name}")
    if name == "tts":
        from ely.install import VOICE_FILES

        if not all((directory / path).is_file() for path in VOICE_FILES):
            raise ValueError("Incomplete Eliza voice references")
    output.mkdir(exist_ok=True, parents=True)
    target = output / f"{name}.zip"
    with ZipFile(target, "x") as archive:
        paths = [(p, p.relative_to(directory).as_posix()) for p in directory.rglob("*")]
        if name == "gamesmith":
            launcher = ROOT.parent / "gamesmith"
            assets = ("LICENSE", "assets/gamesmith.svg", "overlay/compat.js", "overlay/menu.js",
                      "overlay/gamesmith.gd", "overlay/gamesmith.rpy")
            for filename in ("__main__.py", "ui.py", "cli.py", *assets):
                if not (launcher / filename).is_file():
                    raise ValueError(f"Incomplete GameSmith launcher: {filename}")
            paths.extend((p, "app/gamesmith/" + p.relative_to(launcher).as_posix())
                         for p in [*launcher.glob("*.py"), *(launcher / f for f in assets)])
        if name == "skills":
            assets = ROOT.parent / "bundled_skills"
            if not (assets / "gm-system-dev/SKILL.md").is_file():
                raise ValueError("Missing bundled skills")
            paths.extend((p, "bundled/" + p.relative_to(assets).as_posix())
                         for p in assets.rglob("*"))
        if name == "design":
            assets = ROOT.parent / "bundled_skills/presentation-design"
            if not (assets / "lib/compositions.html").is_file():
                raise ValueError("Missing presentation library")
            paths.extend((p, "presentation/" + p.relative_to(assets).as_posix())
                         for p in assets.rglob("*") if p.name != "SKILL.md")
        for path, rel in sorted(paths, key=lambda pair: pair[1]):
            if path.is_symlink():
                raise ValueError(f"Unexpected link: {rel}")
            if "__pycache__" in path.parts or path.is_dir():
                continue
            instrument = name == "music" and (path.suffix == ".dsp" or path.name == "ely.lib")
            instrument |= name == "imagegen" and rel == "vendor/ddrk_omega/DDRK.LICENSE"
            instrument |= name == "tts" and rel in VOICE_FILES
            instrument |= name == "gamesmith" and rel.removeprefix("app/gamesmith/") in assets
            instrument |= path.name in {
                "music": {"templates.json"},
                "design": {"deck.cjs"},
                "verify": {"eslint.config.mjs", "mypy.default.ini", "ruff.default.toml", "словарь.txt"},
            }.get(name, set())
            instrument |= ((name == "skills" and rel.startswith("bundled/"))
                           or (name == "design" and rel.startswith("presentation/"))) and (
                               path.suffix in {".html", ".md", ".css", ".js", ".mjs"})
            instrument |= name in {"local_web", "miniapp"} and rel.startswith("static/") and (
                path.suffix in {".js", ".css", ".html", ".woff2", ".txt", ".png", ".LICENSE"}
                or path.name == "LICENSE")
            if not path.is_file() or (not instrument and path.suffix not in {".toml", ".py"}):
                raise ValueError(f"Unexpected file: {path.name}")
            if locale is not None and not includes_asset(name, rel, locale):
                continue
            entry = ZipInfo(f"{name}/{rel}")
            archive.writestr(entry, path.read_bytes(), compress_type=ZIP_DEFLATED)
    return target


def build_catalog(modules, output, with_vcsl=False):
    if __name__ == "__main__":
        sys.path.insert(0, str(ROOT.parent / "src"))
    from ely.i18n import LANGUAGES, includes_asset
    from ely.install import payload_digest

    output.mkdir(exist_ok=True, parents=True)
    entries = {}
    for module in dict.fromkeys(modules):
        result = package(module, output)
        digest = hashlib.sha256(result.read_bytes()).hexdigest()
        with ZipFile(result) as archive:
            meta = tomllib.loads(archive.read(f"{module}/plugin.toml").decode())
            files = {path.removeprefix(module + "/"): hashlib.sha256(archive.read(path)).hexdigest()
                     for path in archive.namelist()}
        installed = {
            locale: payload_digest({path: digest for path, digest in files.items()
                                    if includes_asset(module, path, locale)})
            for locale in LANGUAGES
        }
        entries[module] = {"version": meta["version"], "requires": meta.get("requires", []),
                           "installed_sha256": installed,
                           "size": result.stat().st_size, "sha256": digest}
    version = tomllib.loads((ROOT.parent / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    resources = []
    if with_vcsl:
        resources.append("vcsl")
        for filename in ("files.json", "instruments.json"):
            metadata = ROOT.parent / "resources/daw/vcsl" / filename
            with (output / ("vcsl-" + filename)).open("xb") as target:
                target.write(metadata.read_bytes())
    doc = {"core": version, "modules": entries, "resources": resources}
    graph = tomllib.loads((ROOT.parent / "distribution/modules.toml").read_text(encoding="utf8"))

    def plugin(key):
        return graph["modules"][key].get("plugin", key)

    standard = [plugin(key) for group in graph["standard"].values() for key in group]
    if set(standard) <= entries.keys():
        defaults = graph["defaults"]
        doc["standard"] = {
            "modules": standard,
            "disabled": [plugin(key) for key in defaults["opt_in"]],
            "services": defaults["services"],
            "channels": {
                channel: {"modules": [plugin(key) for key in info["modules"]],
                          "services": info.get("services", [])}
                for channel, info in defaults["channels"].items()
            },
        }
    catalog = output / "catalog.json"
    with catalog.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(doc, stream, indent=2, sort_keys=True)
    return entries


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("modules", nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--with-vcsl", action="store_true", help="Include optional VCSL metadata")
    args = parser.parse_args()
    entries = build_catalog(args.modules, args.output, args.with_vcsl)
    for module, info in entries.items():
        print(info["sha256"], module + ".zip")
    catalog = args.output / "catalog.json"
    print(hashlib.sha256(catalog.read_bytes()).hexdigest(), catalog.name)
