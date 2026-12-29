"""Load ely.toml and merge nested configuration sections recursively."""

from __future__ import annotations

import logging
import os
import tomllib
from collections.abc import Container
from copy import deepcopy
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import get_args, get_origin, get_type_hints

from .. import hardware
from ..paths import profile_home, resolve_paths

log = logging.getLogger("ely.config")


DEFAULT_PRESETS: dict = {
        "chat": {"temperature": 0.65, "top_p": 0.95, "top_k": 20,
                 "min_p": 0.05, "presence_penalty": 0.2, "thinking": False},
        "code": {"temperature": 1.0, "top_p": 0.95, "top_k": 20,
                 "min_p": 0.0, "presence_penalty": 0.0, "thinking": True},
        "exact": {"temperature": 0.3, "top_p": 0.80, "top_k": 20,
                  "thinking": False},


        "craft": {"temperature": 0.9, "top_p": 0.95, "top_k": 40,
                  "min_p": 0.0, "thinking": False},


    "game": {"temperature": 0.8, "top_p": 0.95, "top_k": 40,
             "min_p": 0.05, "presence_penalty": 0.2,
             "dry_multiplier": 0.8, "dry_base": 1.75,
             "dry_allowed_length": 3, "dry_penalty_last_n": 4096,


             "max_tokens": 3000,
             "thinking": False,
             "thinking_budget_tokens": 256},
}


_PRESET_OPTIONS = {key for row in DEFAULT_PRESETS.values() for key in row} | {
    "chat_template_kwargs", "enable_thinking", "reasoning_effort", "reasoning_budget_tokens",
    "repetition_penalty",
    "repeat_penalty", "frequency_penalty", "stop", "seed", "parallel_tool_calls",
}


def _preset_overrides(section: str, rows: dict) -> dict:
    presets = {}
    for name, options in rows.items():
        path = f"{section}.presets.{name}"
        if not isinstance(options, dict):
            log.warning("%s пропущен, ожидается таблица параметров", path)
            continue
        for key in options:
            if key not in _PRESET_OPTIONS:
                log.warning("неизвестный ключ конфига %s.%s сохранён, поддержка зависит от движка",
                            path, key)
        presets[name] = options
    return presets


@dataclass
class ModelCfg:
    base_url: str = "http://127.0.0.1:8000/v1"
    name: str = "Eliza"
    api_key: str = field(default="", repr=False)
    protocol: str = "native"
    ctx: int = 4096
    max_tokens: int = 4096
    timeout: float = 900.0
    connect_timeout: float = 10.0
    read_timeout: float = 300.0


    presets: dict = field(default_factory=lambda: deepcopy(DEFAULT_PRESETS))
    default_preset: str = "chat"

    vision: bool = True


@dataclass
class AgentCfg:
    max_turns: int = 40


    max_tool_calls: int = 60
    compact_at: float = 0.65
    keep_last: int = 8
    keep_first: int = 2


    keep_user_turns: int = 6
    tail_share: float = 0.35
    keep_tool_results: int = 6


    resume_last: int = 30
    parallel_tools: bool = True
    tool_timeout: float = 900.0
    turn_timeout: float = 1200.0


    tool_result_threshold: int = 20000
    tool_result_preview: int = 900


@dataclass
class PathsCfg:
    home: Path = field(default_factory=profile_home)
    skills: Path = field(default_factory=lambda: profile_home() / "skills")
    knowledge: Path = field(default_factory=lambda: profile_home() / "knowledge")
    db: Path = field(default_factory=lambda: profile_home() / "ely.db")
    soul: Path = field(default_factory=lambda: profile_home() / "SOUL.md")
    workdir: Path = field(default_factory=lambda: profile_home() / "workspace")
    scratch: Path = field(default_factory=lambda: profile_home() / "scratch")


@dataclass
class SafetyCfg:

    approvals: str = "manual"
    redact_secrets: bool = True

    forbidden: list[str] = field(default_factory=lambda: [
        r"\brm\s+-rf\s+/(?:\s|$)",
        r"\bmkfs\b",
        r":\(\)\{.*\};:",
        r"\bdd\s+.*of=/dev/(sd|nvme|vd)",
        r">\s*/dev/(sd|nvme|vd)",
    ])

    dangerous: list[str] = field(default_factory=lambda: [
        r"\brm\s+-[rf]", r"\bgit\s+(reset\s+--hard|clean\s+-[fx]|push\s+--force)",
        r"\b(shutdown|reboot|systemctl\s+(stop|disable))", r"\bchmod\s+-R",
        r"\b(pacman|apt|dnf|pip|npm)\s+(-S|install|remove|uninstall)",
        r"\bdocker\s+(rm|rmi|system\s+prune)", r"\btruncate\b", r"\bmv\s+.*\s+/",
        r"\bcurl\b.*\|\s*(ba)?sh",
    ])

    protected: list[str] = field(default_factory=lambda: [
        "/etc", "/usr", "/boot", "/sys", "/proc",
        str(profile_home() / "ely.toml"), str(profile_home() / ".env"),
    ])


@dataclass
class TelegramCfg:
    enabled: bool = False
    token: str = field(default="", repr=False)
    allowed_chats: list[str] = field(default_factory=list)
    game_groups: dict[str, list[str]] = field(default_factory=dict)


    admin_chats: list[str] = field(default_factory=list)
    lesson_chat: str = ""
    mood_chat: str = ""
    owner_work_chat: str = ""
    computer_chat: str = ""

    moderator_chats: list[str] = field(default_factory=list)
    poll_timeout: int = 50

    stickers: dict[str, str] = field(default_factory=dict)
    webapp_url: str = ""


    warm_on_up: bool = True


    owner_only: bool = False
    notifications: bool = False
    attachments: bool = False


@dataclass
class MemoryCfg:
    enabled: bool = True
    fact_budget: int = 3000
    auto_extract: bool = False
    recall_timeout: float = 5.0
    recall_limit: int = 5


    sense_floor: float | None = None


    sense_gap: float | None = None
    persona_interval: int = 50
    scene_batch: int = 5


    embed_url: str = ""


    embed_model: str = ""


    embed_idle: float = 600.0


    digest_profile: str = ""


@dataclass
class PluginsCfg:
    dirs: list[str] = field(default_factory=lambda: [str(profile_home() / "plugins")])
    disabled: list[str] = field(default_factory=list)


@dataclass
class ModelProfile:

    gguf: str = ""
    alias: str = "Eliza"
    ctx: int = 4096
    ngl: int = 0
    threads: int = 1
    extra_args: list[str] = field(default_factory=list)
    mmproj: str = ""

    n_cpu_moe: int = 0


    chat_template: str = ""


    thinking: dict = field(default_factory=lambda: {
        "on": {"enable_thinking": True},
        "off": {"enable_thinking": False},
    })


    sampling: dict = field(default_factory=dict)


    presets: dict = field(default_factory=dict)


    min_answer_tokens: int = 0


    proofread: bool = False


    speculative: str = ""


def configured_profile(name: str, profiles: Container[str]) -> str:
    if not isinstance(name, str) or not name:
        return ""
    if name in profiles:
        return name
    renamed = {"gemma4": "gemma4gm", "dense38": "inkling2"}.get(name)
    return renamed if renamed and renamed in profiles else ""


def _plugin_names(cfg) -> set[str]:

    names: set[str] = set()
    dirs = list(getattr(cfg.plugins, "dirs", []) or [])


    for folder in dirs:
        try:
            items = list(Path(folder).expanduser().iterdir())
        except OSError:
            continue
        for item in items:
            if not item.is_dir() or item.name.startswith((".", "_")):
                continue
            names.add(item.name)


            try:
                data = tomllib.loads(
                    (item / "plugin.toml").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            names.add(str(data.get("name", "")) or item.name)
            for gives in data.get("provides", []) or []:
                names.add(str(gives).split(":", 1)[-1])
    return names - {""}


def classic_bundle(home: Path) -> Path | None:
    """Trust only the plugin tree shipped next to this running copy of the kernel."""
    package = home / "app"
    if Path(__file__).resolve() != package / "ely/kernel/config.py":
        return None
    folder = package / "plugins"
    if folder.is_symlink() or not folder.is_dir():
        raise ValueError("Missing or redirected application plugins")
    return folder


def _legacy_defaults(raw: dict, env: dict[str, str]) -> None:
    """Supply omitted settings in an explicitly selected classic profile, in memory only."""
    for key in ("model", "profiles", "plugins", "tts", "stt"):
        if key in raw and not isinstance(raw[key], dict):
            raise ValueError(f"Expected a [{key}] section")
    raw.setdefault("locale", "ru")
    model = raw.setdefault("model", {})
    model.setdefault("ctx", 40960)
    model.setdefault("max_tokens", 4096)
    for profile in raw.get("profiles", {}).values():
        if not isinstance(profile, dict):
            raise ValueError("Expected a model profile section")
        profile.setdefault("ctx", 40960)
        profile.setdefault("ngl", 99)
        profile.setdefault("threads", 8)

    disabled = raw.setdefault("plugins", {}).setdefault("disabled", [])
    if not isinstance(disabled, list):
        raise ValueError("Expected a list of disabled plugins")
    for name in ("tts", "stt"):
        if name not in raw or name in disabled:
            continue
        section = raw[name]
        if type(section.get("enabled", True)) is not bool:
            raise ValueError(f"Expected boolean {name}.enabled")
        if not section.get("enabled", True):
            disabled.append(name)
        elif name == "tts":
            section.setdefault("engine", "zonos")
        else:
            if env.get("ELY_LOCALE", raw["locale"]) == "ru":
                section.setdefault("engine", "gigaam")
            section.setdefault("download", False)


@dataclass
class Config:
    roles: dict = field(default_factory=dict, repr=False)
    locale: str = "en"
    environment: dict = field(default_factory=dict, repr=False)
    model: ModelCfg = field(default_factory=ModelCfg)
    agent: AgentCfg = field(default_factory=AgentCfg)
    paths: PathsCfg = field(default_factory=PathsCfg)
    safety: SafetyCfg = field(default_factory=SafetyCfg)
    telegram: TelegramCfg = field(default_factory=TelegramCfg)
    memory: MemoryCfg = field(default_factory=MemoryCfg)
    plugins: PluginsCfg = field(default_factory=PluginsCfg)
    profiles: dict = field(default_factory=dict)


    router: dict = field(default_factory=dict)
    web: dict = field(default_factory=dict)
    watchdog: dict = field(default_factory=dict)
    comfyui: dict = field(default_factory=dict)
    scheduler: dict = field(default_factory=dict)
    daily: dict = field(default_factory=dict)
    rss: dict = field(default_factory=dict)
    mcp: dict = field(default_factory=dict)
    webui: dict = field(default_factory=dict)
    raw_sections: dict = field(default_factory=dict, repr=False)
    legacy_profile: bool = field(default=False, init=False)

    @classmethod
    def load(cls, path: Path | None = None) -> Config:
        layout = resolve_paths()
        explicit = path is not None
        path = path or (layout.config / "ely.toml")
        profile_root = path.resolve().parent if explicit else layout.data
        raw: dict = {}
        env = profile_environment(path.parent / ".env")
        legacy_profile = False
        if path.exists():
            raw = tomllib.loads(path.read_text(encoding="utf-8"))
            legacy_profile = os.environ.get("ELY_LEGACY_PROFILE") == "1"
            if legacy_profile:
                _legacy_defaults(raw, env)

        def merge(base: dict, overlay: dict) -> dict:
            result = deepcopy(base)
            for key, value in (overlay or {}).items():
                if (isinstance(value, dict) and
                        isinstance(result.get(key), dict)):
                    result[key] = merge(result[key], value)
                else:
                    result[key] = deepcopy(value)
            return result


        OPEN_SECTIONS = {"telegram.game_groups", "telegram.stickers", "imagegen", "codemap",
                         "scheduler"}


        OPEN_DICTS = {"thinking", "sampling"}

        def warn_unknown(path: str, user: dict, defaults: dict) -> None:
            if path in OPEN_SECTIONS:
                return
            for key, value in (user or {}).items():
                dotted = f"{path}.{key}" if path else key
                if key not in defaults:
                    log.warning("неизвестный ключ конфига %s сохранён и будет применён",
                                dotted)
                elif isinstance(value, dict) and isinstance(defaults[key], dict):
                    warn_unknown(dotted, value, defaults[key])

        def coerce_ids(value, annotation):

            if get_origin(annotation) is list and get_args(annotation) == (str,) \
                    and isinstance(value, list):
                return [str(x) if isinstance(x, int) and not isinstance(x, bool)
                        else x for x in value]
            return value

        def valid_type(value, annotation) -> bool:
            origin = get_origin(annotation)
            args = get_args(annotation)
            if origin is list:
                return (isinstance(value, list) and
                        (not args or all(valid_type(item, args[0]) for item in value)))
            if origin is dict:
                return (isinstance(value, dict) and
                        (len(args) != 2 or all(valid_type(k, args[0]) and
                                               valid_type(v, args[1])
                                               for k, v in value.items())))
            if annotation is float:
                return isinstance(value, (int, float)) and not isinstance(value, bool)
            if annotation is int:
                return isinstance(value, int) and not isinstance(value, bool)
            if annotation in (str, bool, Path, list, dict):
                return isinstance(value, annotation)
            return True

        def validate_range(dc, key: str, value, dotted: str) -> None:
            positive = {
                ModelCfg: {"ctx", "max_tokens", "timeout", "connect_timeout",
                           "read_timeout"},
                AgentCfg: {"max_turns", "max_tool_calls", "tool_timeout",
                           "turn_timeout", "keep_user_turns", "resume_last"},
                TelegramCfg: {"poll_timeout"},
                MemoryCfg: {"recall_timeout", "persona_interval", "scene_batch"},
                ModelProfile: {"ctx", "threads"},
            }
            nonnegative = {
                AgentCfg: {"keep_last", "keep_first", "tool_result_threshold",
                           "tool_result_preview", "keep_tool_results"},
                MemoryCfg: {"fact_budget", "recall_limit"},
                ModelProfile: {"ngl", "n_cpu_moe"},
            }
            if key in positive.get(dc, set()) and value <= 0:
                raise ValueError(f"{dotted}: значение должно быть больше нуля")
            if key in nonnegative.get(dc, set()) and value < 0:
                raise ValueError(f"{dotted}: значение не может быть отрицательным")
            if dc is AgentCfg and key == "compact_at" and not 0 < value <= 1:
                raise ValueError(f"{dotted}: ожидается доля от 0 до 1")

        def build(dc, data: dict, section: str):
            default = dc()
            known = {f.name: f for f in fields(dc)}
            hints = get_type_hints(dc)
            kwargs = {}
            extras = {}
            for k, v in (data or {}).items():
                if k not in known:
                    extras[k] = deepcopy(v)
                    log.warning(
                        "неизвестный ключ конфига %s.%s сохранён и будет применён",
                        section, k)
                    continue
                default_value = getattr(default, k)
                if isinstance(v, dict) and isinstance(default_value, dict):
                    if k == "presets" and dc in (ModelCfg, ModelProfile):
                        v = merge(default_value, _preset_overrides(section, v))
                    elif k in OPEN_DICTS:
                        v = deepcopy(v)
                    else:
                        warn_unknown(f"{section}.{k}", v, default_value)
                        v = merge(default_value, v)
                if known[k].name in {"home", "skills", "knowledge", "db",
                                     "soul", "workdir", "scratch"}:
                    if not isinstance(v, str):
                        raise TypeError(f"{section}.{k}: ожидается путь строкой")
                    v = Path(v).expanduser()
                annotation = hints.get(k)
                if annotation is not None:
                    v = coerce_ids(v, annotation)
                if annotation is not None and not valid_type(v, annotation):
                    raise TypeError(
                        f"{section}.{k}: неверный тип {type(v).__name__}")


                validate_range(dc, k, v, f"{section}.{k}")
                kwargs[k] = v
            result = dc(**kwargs)
            for key, value in extras.items():
                setattr(result, key, value)
            return result

        model_raw = dict(raw.get("model") or {})
        if "vision" not in model_raw and isinstance(raw.get("vision"), dict):


            model_raw["vision"] = raw["vision"].get("enabled", True)
        # Probing devices can spawn several processes. A fully specified profile needs none.
        tuning = None

        def with_defaults(values, *, profile=False):
            nonlocal tuning
            if "ctx" not in values or (profile and "threads" not in values):
                if tuning is None:
                    tuning = hardware.detect()
                values = dict(values)
                values.setdefault("ctx", tuning.context)
                if profile:
                    values.setdefault("threads", tuning.threads)
            return values

        model_raw = with_defaults(model_raw)
        if isinstance(model_raw["ctx"], int):
            model_raw.setdefault("max_tokens", max(1, min(4096, model_raw["ctx"] // 2)))
        paths = dict(raw.get("paths", {}))
        root = Path(paths.get("home", profile_root)).expanduser()
        if not root.is_absolute():
            root = profile_root / root
        root = root.resolve()
        paths["home"] = str(root)
        for key, default_path in {"skills":"skills", "knowledge":"knowledge", "db":"ely.db",
                            "soul":"SOUL.md","workdir":"workspace","scratch":"scratch"}.items():
            paths[key] = str(root / Path(paths.get(key, default_path)).expanduser())
        plugins = dict(raw.get("plugins", {}))
        if "dirs" not in plugins:
            folder = root / "plugins"
            shared = os.environ.get("ELY_PLUGIN_DIR")
            if shared and not folder.exists() and not folder.is_symlink():
                folder = Path(shared).expanduser()
                if not folder.is_absolute() or not folder.is_dir():
                    raise ValueError("ELY_PLUGIN_DIR must be an existing absolute directory")
            plugins["dirs"] = [str(folder)]
            if legacy_profile and (bundle := classic_bundle(root)) and folder != bundle:
                plugins["dirs"].insert(0, str(bundle))
        cfg = cls(
            model=build(ModelCfg, model_raw, "model"),
            agent=build(AgentCfg, raw.get("agent", {}), "agent"),
            paths=build(PathsCfg, paths, "paths"),
            safety=build(SafetyCfg, raw.get("safety", {}), "safety"),
            telegram=build(TelegramCfg, raw.get("telegram", {}), "telegram"),
            memory=build(MemoryCfg, raw.get("memory", {}), "memory"),
            plugins=build(PluginsCfg, plugins, "plugins"),
        )
        core_sections = {"roles", "locale", "model", "agent", "paths", "safety", "telegram",
                         "memory", "plugins", "profiles", "vision"}
        plugin_sections = set(raw) - core_sections
        cfg.raw_sections = {name: value for name, value in raw.items()
                            if name in plugin_sections and isinstance(value, dict)}
        for name, value in cfg.raw_sections.items():
            setattr(cfg, name, value)
            if name not in {"clients", "matrix", "discord", "comfyui", "services", "webui", "identity"} and name not in _plugin_names(cfg):
                log.warning("неизвестная секция конфига [%s] передана плагинам как есть",
                            name)
        cfg.profiles = {
            name: build(ModelProfile, with_defaults(prof, profile=True), f"profiles.{name}")
            for name, prof in (raw.get("profiles") or {}).items()
        }

        cfg.legacy_profile = legacy_profile

        cfg.telegram.token = env.get("ELY_TELEGRAM_TOKEN", cfg.telegram.token)


        from ..providers import configure
        cfg.environment = env
        cfg.locale = env.get("ELY_LOCALE",raw.get("locale","en"))
        if cfg.locale not in ("en","ru","zh","ja"):
            raise ValueError("Unknown language")
        configure(cfg, raw.get("roles",{}), env)
        if "chat" not in cfg.roles:
            if env.get("ELY_MODEL_URL"):
                from ..connect import endpoint
                cfg.model.base_url = endpoint(env["ELY_MODEL_URL"])
                cfg.model.api_key = env.get("ELY_API_KEY", "")
                cfg.model.protocol = "compatible"
            else:
                from ..connect import apply_connection
                apply_connection(cfg.model, profile_root / "connection.json", env)
            cfg.model.name = env.get("ELY_MODEL_NAME", cfg.model.name)
        for p in (cfg.paths.home, cfg.paths.skills, cfg.paths.knowledge, cfg.paths.workdir, cfg.paths.scratch):
            p.mkdir(parents=True, exist_ok=True)
        return cfg


def profile_environment(path: Path | None = None) -> dict[str, str]:
    path = path or resolve_paths().config / ".env"
    values = {key: value for key, value in os.environ.items() if key.startswith("ELY_")}
    _load_env(path, values)
    return values


def _load_env(path: Path, target=None) -> None:
    """Explicit legacy calls populate the process. Config.load supplies a private mapping."""
    values = os.environ if target is None else target
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key.startswith("ELY_") and "\x00" not in line:
            values.setdefault(key, value.strip().strip("'\""))
