"""Build a new, self-contained profile from explicitly selected components."""

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
from distribution import components, identity, wizard
from distribution.preflight import LINUX_HEADERS, PYTHON, config, package_command, probe
from ely.i18n import LANGUAGES, pack
from ely.install import install
from ely.paths import profile_home
from ely.providers import ENGINES
from ely.studio import samples
from ely.workstation import executable_name
from tools.package_modules import package
from tools.stamp_build import stamp

CATALOG = tomllib.loads((ROOT / "distribution/modules.toml").read_text(encoding="utf8"))
GRAPH = CATALOG["modules"]
STANDARD = tuple(key for group in CATALOG["standard"].values() for key in group)
DEFAULTS = CATALOG["defaults"]
CLIENTS = ("web", "workstation", "desktop", "telegram", "matrix", "discord", "miniapp")
PLUGINS = set(GRAPH) - set(CLIENTS) - {"core", "vcsl"}


def resolve(keys, graph=None):
    graph = GRAPH if graph is None else graph
    active = set()
    result = []

    def visit(k):
        if k in result:
            return
        if k in active or k not in graph:
            raise ValueError("module " + str(k))
        active.add(k)
        for dep in graph[k]["requires"]:
            visit(dep)
        active.remove(k)
        result.append(k)

    for key in keys:
        visit(key)
    return result


def csv(value):
    return list(dict.fromkeys(v.strip() for v in value.split(",") if v.strip()))


def ask(label, default=""):
    return input(f"{label} [{default}] › ").strip() or default


def yes(label):
    return ask(label, "y/N").casefold() in {"y", "yes", "д", "да", "はい", "是", "好"}


def selection(a):
    keys = [*a.modules, *a.add]
    if getattr(a, "gguf_profile", None):
        keys.append("models")
        if not a.model:
            a.model = a.gguf_profile[0][0]
    a.standard = "standard" in keys
    requested = [key for key in keys if key != "standard"]
    for key in requested:
        if key in CLIENTS and key not in a.channels:
            a.channels.append(key)
    if set(a.without) - set(STANDARD):
        raise ValueError("--without: " + ", ".join(sorted(set(a.without) - set(STANDARD))))
    if a.without and not a.standard:
        raise ValueError("--without requires standard")
    included = [key for key in STANDARD if key not in a.without] if a.standard else []
    services = list(DEFAULTS["services"]) if a.standard else []
    a.channel_modules = {}
    a.channel_services = {}
    if a.standard:
        for channel in resolve(a.channels):
            extra = DEFAULTS["channels"].get(channel, {})
            for key in extra.get("modules", []):
                if key not in requested:
                    a.channel_modules[key] = channel
                    included.append(key)
            for service in extra.get("services", []):
                a.channel_services[service] = channel
                services.append(service)
    explicit = set(resolve(requested))
    if explicit.intersection({"gm", "stt", "tts"}) and "telegram" in resolve(a.channels):
        if "telegram_tools" not in requested:
            a.channel_modules["telegram_tools"] = "telegram"
            included.append("telegram_tools")
    if a.locale != "ru":
        if "voice" in requested:
            raise ValueError("voice checks Russian grammatical gender. Use tts for speech synthesis.")
        included = [key for key in included if key != "voice"]
    a.modules = list(dict.fromkeys([*included, *requested]))
    names = resolve([*a.modules, *a.channels])
    conflict = set(a.without).intersection(names)
    if conflict:
        raise ValueError("Required module: " + ", ".join(sorted(conflict)))
    a.disabled = [
        GRAPH[k].get("plugin", k) for k in DEFAULTS["opt_in"]
        if k in included and k not in explicit
    ]
    a.services = [k for k in services if k in names]
    return names


def options(argv):
    cli = argparse.ArgumentParser(allow_abbrev=False)
    cli.add_argument("--home", type=Path, default=profile_home())
    cli.add_argument("--locale", choices=LANGUAGES, default="en")
    cli.add_argument(
        "--inference",
        choices=[
            "llama.cpp",
            "ollama",
            "lmstudio",
            "vllm",
            "tabbyapi",
            "cloud",
            "hybrid",
        ],
        default="ollama",
    )
    cli.add_argument(
        "--provider",
        choices=["openai", "openrouter", "anthropic", "compatible"],
        default="openrouter",
    )
    cli.add_argument("--model", default="")
    cli.add_argument(
        "--gguf-profile", nargs=2, action="append", default=[], metavar=("NAME", "FILE"),
        help="Register an existing local llama.cpp model without copying it (repeatable)",
    )
    cli.add_argument("--context", type=int, metavar="TOKENS", help="Chat context size (minimum 1024)")
    cli.add_argument(
        "--role-context", nargs=2, action="append", default=[], metavar=("ROLE", "TOKENS"),
        help="Context size for a configured role (repeatable, minimum 1024)",
    )
    cli.add_argument("--features", type=csv, default=[],help="ace,qwen,h3,trellis")
    cli.add_argument("--address",default="")
    cli.add_argument("--personality",default="")
    cli.add_argument("--telegram-owner",default="")
    cli.add_argument(
        "--telegram-game-group", action="append", default=[], metavar="GROUP:PLAYERS",
        help="Allow a GM forum, e.g. --telegram-game-group=-1007:72,73. Repeat for each group.",
    )
    cli.add_argument("--search-root",type=Path,action="append",default=[])
    cli.add_argument("--component-dir",type=Path)
    cli.add_argument("--basic-tts",action="store_true",help="Explicit lightweight speech instead of neural voices")
    cli.add_argument("--external-comfy",action="store_true",help="Use legacy HTTP-only imagine client")
    cli.add_argument("--code-model", default="")
    cli.add_argument(
        "--role",
        action="append",
        nargs=5,
        metavar=("ROLE", "PROVIDER", "MODEL", "URL_OR_DASH", "KEY_ENV_OR_DASH"),
        default=[],
    )
    cli.add_argument("--url", default="")
    cli.add_argument("--cloud-url", default="")
    cli.add_argument("--modules", type=csv, default=["standard"],
                     help="standard or an exact comma-separated selection (core for minimal)")
    cli.add_argument("--add", type=csv, default=[], help="add modules or activate opt-in tools")
    cli.add_argument("--without", type=csv, default=[], help="exclude standard modules")
    cli.add_argument("--channels", type=csv, default=["web"])
    cli.add_argument("--comfyui", default="http://127.0.0.1:8188")
    cli.add_argument("--checkpoint", default="", help="Local Imagine .safetensors path or external ComfyUI checkpoint name")
    cli.add_argument("--steam", type=Path)
    cli.add_argument("--workstation-binary", type=Path)
    cli.add_argument("--desktop-binary", type=Path)
    cli.add_argument("--vcsl-source", type=Path)
    cli.add_argument(
        "--stt",
        choices=["faster-whisper", "whisper.cpp", "gigaam"],
        default="faster-whisper",
    )
    cli.add_argument("--stt-model", default="")
    cli.add_argument("--stt-python", type=Path, help="Existing GigaAM Python environment")
    cli.add_argument("--tts-model", type=Path)
    for name in ("matrix", "discord", "telegram"):
        cli.add_argument("--" + name + "-users", type=csv, default=[])
        if name != "telegram":
            cli.add_argument("--" + name + "-rooms", type=csv, default=[])
    cli.add_argument("--matrix-url", default="")
    publication = cli.add_mutually_exclusive_group()
    publication.add_argument("--origin", default="")
    publication.add_argument(
        "--quick-tunnel", action="store_true",
        help="Expose only the Mini App via a temporary cloudflared URL on each launch",
    )
    for option in [
        "native",
        "fetch",
        "install-tools",
        "setup-comfyui",
        "dry-run",
        "yes",
        "vcsl",
        "skip-unavailable",
    ]:
        cli.add_argument("--" + option, action="store_true")
    maintenance = cli.add_mutually_exclusive_group()
    for action in ("update", "rollback", "recover"):
        maintenance.add_argument(
            "--" + action, action="store_const", const=action, dest="maintenance"
        )
    a = cli.parse_args(argv)
    a.secrets = {}
    if a.maintenance:
        allowed = {"--home", "--locale", "--dry-run", "--yes", "--" + a.maintenance}
        if a.maintenance == "update":
            allowed.add("--workstation-binary")
        for arg in sys.argv[1:] if argv is None else argv:
            if arg.startswith("--") and arg.split("=", 1)[0] not in allowed:
                cli.error(f"--{a.maintenance} cannot change settings or components")
        return a
    if not a.yes and not a.dry_run:
        a.locale = ask("Language · Язык · 言語 · 语言 (en/ru/ja/zh)", a.locale)
        t = pack(a.locale)["setup"]
        a.home = Path(ask(t["profile"], str(a.home)))
        wizard.identity(a, t, ask, yes)
        a.inference = ask(
            t["engine"] + " (llama.cpp/ollama/lmstudio/vllm/tabbyapi/cloud/hybrid)",
            a.inference,
        )
        if a.inference in {"cloud", "hybrid"}:
            a.provider = ask(
                t["provider"] + " (openrouter/openai/anthropic/compatible)", a.provider
            )
            print("ELY_API_KEY")
        default = (
            a.provider
            if a.inference == "cloud"
            else "ollama"
            if a.inference == "hybrid"
            else a.inference
        )
        a.url = ask(t["url"], ENGINES.get(default, "") if a.url in ENGINES.values() else a.url)
        if a.inference == "llama.cpp":
            while path := ask(t["gguf_path"], ""):
                name = ask(t["gguf_name"], f"local{len(a.gguf_profile) + 1}")
                a.gguf_profile.append([name, path])
            if a.gguf_profile and not a.model:
                a.model = a.gguf_profile[0][0]
        a.model = ask(t["model"], a.model)
        window = ask(t["model_window"], str(a.context) if a.context is not None else "")
        a.context = int(window) if window else None
        if a.inference == "hybrid":
            a.cloud_url = ask(t["url"], a.cloud_url or ENGINES.get(a.provider, ""))
            a.code_model = ask(t["code"], a.code_model)
        print(" · ".join(CLIENTS))
        a.channels = csv(ask(t["channels"], ",".join(a.channels)))
        standard = "standard" in a.modules
        print(t["standard" if standard else "exact"])
        if standard:
            print(t["inactive"], ", ".join(DEFAULTS["opt_in"]))
        print(t["optional"], ", ".join(sorted(PLUGINS - set(STANDARD) if standard else PLUGINS)))
        print(t["studios"])
        a.modules = csv(ask(t["modules"], ",".join(a.modules)))
        if standard and not {"standard", "core"}.intersection(a.modules):
            a.modules.insert(0, "standard")
        names = selection(a)
        for name in ("telegram", "discord", "matrix"):
            if name in names:
                print(f"ELY_{name.upper()}_TOKEN")
                for suffix in ("users", "rooms"):
                    if name == "telegram" and suffix == "rooms":
                        continue
                    field = f"{name}_{suffix}"
                    setattr(
                        a,
                        field,
                        csv(
                            ask(
                                t["account" if suffix == "users" else "rooms"],
                                ",".join(getattr(a, field)),
                            )
                        ),
                    )
        wizard.finish(a,t,names,ask,csv)
        if "matrix" in names:
            a.matrix_url = ask("Matrix · " + t["url"], a.matrix_url)
        if "miniapp" in names and not a.quick_tunnel:
            if "miniapp_studio" in names:
                wizard.miniapp(a, t, ask, yes)
            elif not a.origin:
                a.origin = ask("Mini App · HTTPS", "")
        if "imagine" in names:
            a.comfyui = ask("ComfyUI · " + t["url"], a.comfyui)
        if not a.external_comfy and ({"imagine", "imagegen"}.intersection(names) or "qwen" in a.features):
            a.checkpoint = ask(t["checkpoint_select"], a.checkpoint).strip()
        if ("music" in names or "ace" in a.features) and not a.vcsl_source:
            a.vcsl = a.vcsl or yes(t["samples"])
        if "workstation" not in names and {"music", "design"}.intersection(names):
            a.native = a.native or yes(t["native"])
        a.fetch = True
    else:
        selection(a)
    if a.telegram_owner:
        if (not a.telegram_owner.isascii() or not a.telegram_owner.isdigit()
                or a.telegram_owner.startswith("0") or len(a.telegram_owner)>19
                or "telegram" not in resolve(a.channels)):
            raise ValueError("Telegram owner ID")
        if a.telegram_owner not in a.telegram_users:
            a.telegram_users.append(a.telegram_owner)
    a.game_groups = wizard.forum_groups(a)
    components.configure(a)
    if a.vcsl_source or a.vcsl:
        a.modules.append("vcsl")
    if a.quick_tunnel and (
        "miniapp" not in a.channels or "miniapp_studio" not in resolve([*a.modules, *a.channels])
    ):
        raise ValueError("--quick-tunnel requires the Mini App studio channel")
    if not a.channels or set(a.channels) - set(CLIENTS):
        raise ValueError("channels")
    return a


def build(folder, name, stage, a, features=()):
    manifest = (ROOT / "desktop" if folder == "workstation" else ROOT / "native" / folder) / "Cargo.toml"
    cmd = ["cargo", "build", "--locked", "--manifest-path", str(manifest), "--release"]
    if not a.fetch:
        cmd.append("--offline")
    if features:
        cmd.extend(["--no-default-features", "--features", ",".join(features)])
    target = Path(
        os.environ.get("CARGO_TARGET_DIR", manifest.parent / "target")
    ).resolve()
    subprocess.run(cmd, check=True, env={**os.environ, "CARGO_TARGET_DIR": str(target)})
    binary = name + (".exe" if sys.platform == "win32" else "")
    shutil.copy2(target / "release" / binary, stage / "bin" / binary)


def prepare_code(stage):
    for source, dest in [
        (ROOT / "src/ely", stage / "lib/ely"),
        (ROOT / "locales", stage / "lib/ely/locales"),
    ]:
        shutil.copytree(
            source, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
        )
    stamp(ROOT, stage / "lib/ely")
    shutil.copy2(ROOT / "distribution/launcher.py", stage / "run.py")
    shutil.copy2(ROOT / "LICENSE", stage / "LICENSE")


def provision(a, names, requirements, text):
    home = a.home.expanduser().absolute()
    home.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=home.parent, prefix=".ely-install-") as work:
        root = Path(work)
        stage = root / "profile"
        (stage / "bin").mkdir(parents=True)
        stage.chmod(0o700)
        prepare_code(stage)
        identity.prepare(stage, a.locale)
        (stage / "ely.toml").write_text(text, encoding="utf8")
        if a.secrets:
            credentials=stage/"secrets.json"
            with credentials.open("x",encoding="utf8") as stream:
                credentials.chmod(0o600)
                json.dump(a.secrets,stream)
        if requirements:
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "pip",
                    "install",
                    "--target",
                    str(stage / "deps"),
                    *requirements,
                ],
                check=True,
            )
        for name in names:
            if name in PLUGINS:
                archive = package(GRAPH[name].get("plugin", name), root / "archives", locale=a.locale)
                install(
                    archive, hashlib.sha256(archive.read_bytes()).hexdigest(), stage, locale=a.locale
                )
        if "desktop" in names:
            if a.desktop_binary:
                shutil.copy2(
                    a.desktop_binary,
                    stage
                    / "bin"
                    / ("ely-desktop.exe" if os.name == "nt" else "ely-desktop"),
                )
            else:
                build("desktop", "ely-desktop", stage, a)
        if "workstation" in names:
            if a.workstation_binary:
                shutil.copy2(a.workstation_binary, stage / "bin" / executable_name())
            else:
                build("workstation", "elysium-desktop", stage, a)
        if a.native and "workstation" not in names and {"music", "design"}.intersection(names):
            features = [
                f for n, f in [("music", "audio"), ("design", "design")] if n in names
            ]
            build("studio", "ely-studio", stage, a, features)
        check = """import sys,os
from pathlib import Path
root=Path(sys.argv[1])
os.environ['ELY_HOME']=str(root)
sys.path[:0]=[str(root/'lib'),str(root/'deps'),str(root)]
from ely.app import App
app=App()
try:
    if 'music' in sys.argv[2:]:import numpy, scipy.signal
    if 'tts' in sys.argv[2:] and app.cfg.raw_sections['tts']['engine']=='espeak-library':
        voices=app.registry.plugins['tts'].instance
        probe=voices.synthesize(dict(ru="Проверка",en="Hello",ja="船が着いた。",zh="你好")[app.cfg.locale])
        probe.unlink()
    if 'stt' in sys.argv[2:]:
        provider=app.cfg.stt['engine']
        if provider=='faster-whisper':import faster_whisper
        if provider=='gigaam':
            if interpreter := app.cfg.stt.get("python"):
                import subprocess
                subprocess.run([interpreter, "-I", "-B", "-c", "import gigaam, torch"],
                               stdin=subprocess.DEVNULL, check=True, timeout=90)
            else:
                import gigaam
            if app.cfg.stt.get('download') is False:
                status, detail = app.registry.services["stt"].health()
                if not status:
                    raise RuntimeError(detail)
    for name in sys.argv[2:]:
        entry = app.registry.plugins.get(name)
        if entry is None or bool(entry.instance) == (name in app.cfg.plugins.disabled):
            raise RuntimeError(name)
    for name in app.cfg.raw_sections.get("services", {}).get("enabled", []):
        if not callable(getattr(app.registry.services.get(name), "start", None)):
            raise RuntimeError(name)
finally:app.close()
"""
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                check,
                str(stage),
                *(GRAPH[key].get("plugin", key) for key in sorted(set(names) & PLUGINS)),
            ],
            check=True,
            timeout=150,
            env={**os.environ, **a.secrets},
        )
        if "vcsl" in names:
            source = ROOT / "resources/daw/vcsl"
            index = samples.manifest((source / "files.json").read_bytes())
            maps = samples.instruments((source / "instruments.json").read_bytes())
            samples.install(stage, index, a.vcsl_source, maps)
        if home.exists() or home.is_symlink():
            raise FileExistsError(home)
        stage.rename(home)
    return home / "run.py"


def show_selection(t, names, disabled):
    inactive = [key for key in names if GRAPH[key].get("plugin", key) in disabled
                and key in STANDARD]
    for group, members in CATALOG["standard"].items():
        enabled = [key for key in members if key in names and key not in inactive]
        if enabled:
            print(t["group_" + group], "·", ", ".join(enabled))
    extras = [key for key in names if key not in STANDARD]
    if extras:
        print(t["group_extra"], "·", ", ".join(extras))
    if inactive:
        print(t["inactive"], "·", ", ".join(inactive))


def main(argv=None):
    t = pack()["setup"]
    try:
        a = options(argv)
        t = pack(a.locale)["setup"]
        a.home = a.home.expanduser().absolute()
        if a.maintenance:
            from distribution.updates import update

            print(t[a.maintenance], a.home)
            if not a.yes and not a.dry_run and not yes(t["close_first"]):
                return 1
            available = {GRAPH[k].get("plugin", k) for k in PLUGINS}
            for item in update(
                a.home, a.maintenance, available, prepare_code, a.dry_run, a.workstation_binary
            ):
                print(item)
            return 0
        if a.home.exists() or a.home.is_symlink():
            print(t["exists"], file=sys.stderr)
            return 2
        names = resolve(["core", *a.modules, *a.channels])
        print(t["profile"], a.home)
        if "mesh3d" in names and sys.platform != "linux" and a.skip_unavailable:
            names.remove("mesh3d")
            print(t["blocked"], "mesh3d · Linux / NVIDIA CUDA", file=sys.stderr)
        plan = components.Plan(a,names)
        a.components = plan.sections
        plan.describe()
        if "qwen" in a.features:
            print("Qwen Image 2.1 Turbo · Sakura")
        if not a.steam and "gamesmith" in names:
            from ely.dependencies import steam
            a.steam = next((p for p in a.search_root if steam(p)), None)
        text = config(a, names)
        if a.gguf_profile and not shutil.which("llama-server"):
            print(t["gguf_server"], file=sys.stderr)
        missing = {
            name: [
                check for check in GRAPH[name].get("checks", [])
                if not (plan.advanced and check == "speech_engine") and not probe(check, a)
            ]
            for name in names
        }
        builds = {
            client for client in ("workstation", "desktop")
            if client in names and not getattr(a, client + "_binary")
        }
        if a.native and "workstation" not in names:
            builds.update({"design", "music"}.intersection(names))
        for name in builds:
            missing[name].extend(key for key in ("cargo", "c++") if not probe(key, a))
        if sys.platform == "linux" and "workstation" in builds:
            missing["workstation"].extend(
                key for key in ("pkg-config", *LINUX_HEADERS) if not probe(key, a)
            )
        if plan.advanced:
            missing["tts"] = [key for key in ("ffmpeg",) if not probe(key,a)]
        if "tts" in names and a.locale == "ja" and a.basic_tts and not probe("janome", a):
            missing["tts"].append("janome")
        if "stt" in names and a.stt in {"gigaam", "whisper.cpp"} and not probe("ffmpeg", a):
            missing["stt"].append("ffmpeg")
        if (
            "comfyui" in missing.get("imagine", [])
            and not a.dry_run
            and (
                a.setup_comfyui
                or not a.yes
                and a.comfyui.rstrip("/")
                in {"http://127.0.0.1:8188", "http://localhost:8188"}
                and yes(pack(a.locale)["acquire"]["comfy"])
            )
        ):
            from distribution.preflight import install_comfy

            install_comfy(a.comfyui)
            if probe("comfyui", a):
                missing["imagine"].remove("comfyui")
        packages = []
        for module, check, dep in (
            ("music", "numpy", "numpy"),
            ("music", "scipy", "scipy"),
            ("mesh3d", "PIL", "PIL"),
            ("imagegen", "PIL", "PIL"),
            ("imagegen", "PySide6", "PySide6"),
            ("stt", "whisper", a.stt),
            ("tts", "janome", "janome"),
        ):
            if (
                (a.fetch or (a.dry_run and module in {"mesh3d", "imagegen"}))
                and check in missing.get(module, [])
                and dep in PYTHON
                and not (dep == "gigaam" and (a.locale != "ru" or a.stt_python))
            ):
                packages.append((module, PYTHON[dep]))
                missing[module].remove(check)
        if a.fetch and not a.tts_model and "speech_engine" in missing.get("tts", []):
            a.local_speech = True
            packages.append(("tts", "espeakng-loader==0.2.4"))
            missing["tts"].remove("speech_engine")
            text = config(a, names)
        if a.fetch:
            import importlib.util

            for module in names:
                if module not in {"imagegen", "tts", "avatar", "design"}:
                    continue
                if module == "tts" and not plan.advanced:
                    continue
                if module != "imagegen" and importlib.util.find_spec("PIL") is None:
                    packages.append((module, "Pillow>=10"))
                if module != "design" and importlib.util.find_spec("numpy") is None:
                    packages.append((module, PYTHON["numpy"]))
        if "gamesmith" in names and a.fetch:
            for check, requirement in (("psutil", "psutil>=5.9"), ("numpy", "numpy>=1.26"),
                                       ("PySide6", "PySide6-Essentials>=6.7,<7")):
                if not probe(check, a):
                    packages.append(("gamesmith", requirement))
        if "music" in names and a.fetch:
            import importlib.util
            if not importlib.util.find_spec("cbor2"):
                packages.append(("music", "cbor2>=6.3"))
            if sys.version_info < (3, 14) and (not importlib.util.find_spec("backports") or not importlib.util.find_spec("backports.zstd")):
                packages.append(("music", "backports.zstd>=1.0"))
        recommendations = [
            k
            for name in names
            for k in GRAPH[name].get("optional", [])
            if k not in GRAPH or k == "vcsl"
            if not (k.startswith("native_") and ("workstation" in names or a.native))
            if not probe(k, a)
        ]
        if recommendations:
            labels = dict.fromkeys(recommendations)
            native = [key for key in labels if key.startswith("native_")]
            if len(native) == 2:
                for key in native:
                    del labels[key]
                labels["native_both"] = None
            print(t["optional"])
            for key in labels:
                print("  •", t.get("hint_" + key, key))
        tools = set()
        optional_tools = ["faust"] if "faust" in recommendations and (
            a.install_tools or not a.yes and not a.dry_run and yes(t["faust"])) else []
        for checks in [*missing.values(), sorted(plan.tools-{"uv"}), optional_tools]:
            for check in checks:
                if check in LINUX_HEADERS and not a.dry_run and probe(check, a):
                    continue
                key = "ffmpeg" if check == "ffprobe" else check
                if key not in tools and (command := package_command(key)):
                    tools.add(key)
                    print(" ".join(command))
                    if not a.dry_run and (
                        a.install_tools or not a.yes and yes(t["tools"])
                    ):
                        subprocess.run(command, check=True)
        if tools and not a.dry_run:
            missing = {
                k: [v for v in vs if not probe(v, a)] for k, vs in missing.items()
            }
        blocked = {k for k, v in missing.items() if v}
        for key in sorted(blocked):
            print(t["blocked"], key, ", ".join(missing[key]), file=sys.stderr)
        if "imagine" in blocked:
            print("pip install comfy-cli  →  comfy install  →  comfy launch")
        if blocked:
            if not (
                a.skip_unavailable
                or not a.yes
                and not a.dry_run
                and yes(pack(a.locale)["acquire"]["skip"])
            ):
                return 2
            for name in names:
                if a.channel_modules.get(name) in blocked or set(GRAPH[name]["requires"]) & blocked:
                    blocked.add(name)
            names = [n for n in names if n not in blocked]
            if "core" not in names or not set(names) & set(CLIENTS):
                return 2
            a.services = [
                key for key in a.services if key in names and a.channel_services.get(key) not in blocked
            ]
            text = config(a, names)
        show_selection(t, names, a.disabled)
        if a.services:
            print(t["services"], ", ".join(a.services))
        requirements = list(dict.fromkeys(dep for module, dep in packages if module in names))
        if blocked:
            plan = components.Plan(a,names)
            a.components = plan.sections
            text = config(a,names)
        if requirements:
            print("pip", *requirements)
        if a.dry_run:
            return 0
        if (plan.jobs or plan.downloads) and not a.fetch:
            raise ValueError("Approval required · --fetch")
        if not a.yes and not yes(t["approve"] if requirements or plan.jobs or plan.downloads else t["install"]):
            print(t["cancel"])
            return 1
        plan.run()
        path = provision(a, names, requirements, text)
        print(t["done"], f'python "{path}"')
        return 0
    except (
        BadZipFile,
        ValueError,
        OSError,
        RuntimeError,
        EOFError,
        SyntaxError,
        sqlite3.Error,
        subprocess.SubprocessError,
        KeyError,
    ) as error:
        print(
            t["failed"],
            str(error) if isinstance(error, ValueError) else type(error).__name__,
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    sys.exit(main())
