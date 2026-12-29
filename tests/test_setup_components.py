"""Selection, local reuse, approval, and integrity of the managed engine store."""

import hashlib
import subprocess
import sys
import tomllib

import pytest

import install as installer


def args(tmp_path):
    return [
        "--home",
        str(tmp_path / "profile"),
        "--modules",
        "core",
        "--model",
        "fixture",
    ]


def test_guided_dry_run_resolves_features_without_side_effects(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setattr(installer, "probe", lambda *a: True)
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **kw: pytest.fail("install in preview")
    )
    assert (
        installer.main(
            [
                *args(tmp_path),
                "--add",
                "tts,imagine",
                "--features",
                "qwen,ace,h3",
                "--dry-run",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    for name in (
        "ZONOS3",
        "CosyVoice3",
        "ACE-Music",
        "Qwen Image 2.1",
        "ComfyUI",
        "DDRK",
        "MiniMax",
        "music",
        "video",
        "imagegen",
    ):
        assert name in out
    assert not list(tmp_path.iterdir())


def test_no_implicit_download_or_silent_speech_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(installer, "probe", lambda *a: True)
    monkeypatch.setattr(
        installer, "provision", lambda *a: pytest.fail("without consent")
    )
    assert installer.main([*args(tmp_path), "--add", "tts", "--yes"]) == 2
    assert not list(tmp_path.iterdir())


def test_owner_preferences_installed_and_scoped(tmp_path):
    assert (
        installer.main(
            [
                *args(tmp_path),
                "--yes",
                "--locale",
                "ru",
                "--address",
                "Ли",
                "--personality",
                'Спокойная "редактор".',
            ]
        )
        == 0
    )
    root = tmp_path / "profile"
    cfg = tomllib.loads((root / "ely.toml").read_text())
    assert cfg["identity"] == {"address": "Ли", "personality": 'Спокойная "редактор".'}
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            """
import os,sys
root=sys.argv[1]
sys.path[:0]=[root+'/lib',root]
os.environ['ELY_HOME']=root
from ely.app import App
from ely.core.prompt import PromptBuilder
app=App()
try:
 p=PromptBuilder(app.cfg,app.store,app.registry)
 assert 'Ли' in p.build() and 'Спокойная' in p.build()
 assert 'Ли' not in p.build('other','guest')
finally:app.close()
""",
            str(root),
        ],
        check=True,
        timeout=25,
    )


def test_reuse_existing_engine_and_model_tree(tmp_path):
    from distribution.components import Plan

    root = tmp_path / "existing" / "ComfyUI"
    for item in [
        "main.py",
        "venv/bin/python",
        "custom_nodes/ComfyUI-GGUF/nodes.py",
        "custom_nodes/ddrk-omega-sampler/ddrk_omega/sampler.py",
    ]:
        f = root / item
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("fixture")
        f.chmod(0o755)
    (root / "models").mkdir()
    a = installer.options(
        [
            *args(tmp_path),
            "--dry-run",
            "--add",
            "imagine",
            "--search-root",
            str(root.parent),
        ]
    )
    plan = Plan(a, installer.resolve(a.modules))
    assert plan.sections["comfyui"]["workdir"] == str(root)
    assert plan.sections["imagegen"]["roots"] == [str(root / "models")]
    assert not plan.jobs
    assert not (tmp_path / "profile").exists()


def test_verify_and_reuse_cached_file(tmp_path):
    from distribution.components import acquire

    file = tmp_path / "model"
    data = b"weight"
    digest = hashlib.sha256(data).hexdigest()
    import io

    def source(url, **kw):
        return io.BytesIO(data)

    with pytest.raises(ValueError):
        acquire(file, ["https://example.org/m", "0" * 64, len(data)], source)
    assert not file.exists()
    record = ["https://example.org/m", digest, len(data)]
    acquire(file, record, source)
    acquire(file, record, lambda *a: pytest.fail("downloaded twice"))
    assert file.read_bytes() == data
    file.write_bytes(b"edited")
    with pytest.raises(ValueError):
        acquire(file, record, source)
    assert file.read_bytes() == b"edited"


def test_only_owner_uses_desktop_address(tmp_path, monkeypatch):
    from contextlib import closing
    from types import SimpleNamespace

    from test_workstation_port import prepare

    from ely.app import App
    from ely.channels import Transport
    from ely.core.prompt import PromptBuilder

    cfg = prepare(tmp_path, monkeypatch, "telegram")
    cfg.identity = {"address": "Marina Desk", "personality": "calm"}
    cfg.telegram.admin_chats = ["72", "73"]
    with closing(App(cfg)) as app:
        names = PromptBuilder(cfg, app.store, app.registry)
        tg = Transport.__new__(Transport)
        tg.chat = SimpleNamespace(app=app)
        tg._allowed = lambda room, user: room == user and room in ("72", "73")
        tg.telegram_name(73, {"id": 73, "username": "BlueSky"})
        tg.telegram_name(73, {"id": 72, "username": "Fake"})
        assert "Marina Desk" in names.build("web:local", "admin")
        assert "Marina Desk" in names.build("telegram:72", "admin")
        assert "Marina Desk" not in names.build("telegram:73", "admin")
        assert "@BlueSky" in names.build("telegram:73", "admin")
        assert "@BlueSky" not in names.build("telegram:72", "admin")
        tg.telegram_name(73, {"id": 73, "first_name": "Iris"})
        assert "Iris" in names.build("telegram:73", "guest")


def test_desktop_greeting_is_private(tmp_path, monkeypatch):
    from contextlib import closing

    from test_workstation_port import prepare

    from ely.app import App

    cfg = prepare(tmp_path, monkeypatch, "local_web")
    cfg.identity = {"address": "Iris Desk"}
    with closing(App(cfg)) as app:
        panel = app.registry.channels["local_web"]
        assert panel.today()["address"] == "Iris Desk"
        panel.role = "guest"
        assert not panel.today()["address"]


def test_skip_does_not_fetch_excluded_engine(tmp_path, monkeypatch):
    from distribution.components import Plan

    a = installer.options([*args(tmp_path), "--dry-run", "--features", "ace,h3"])
    plan = Plan(a, ["core", "web"])
    assert not plan.jobs and not plan.downloads and not plan.sections


def test_detect_existing_ace_without_reinstall(tmp_path, monkeypatch):
    from distribution.components import EXE, Plan

    root = tmp_path / "tools"
    root.mkdir()
    exe = root / ("acemusic" + EXE)
    exe.write_text("existing executable")
    exe.chmod(0o755)
    a = installer.options(
        [*args(tmp_path), "--dry-run", "--features", "ace", "--search-root", str(root)]
    )
    plan = Plan(a, installer.resolve(a.modules))
    assert plan.sections["music"]["ace_binary"] == str(exe)
    assert plan.bytes == 0


def test_reused_studios_pass_paths_to_running_plugins(tmp_path, monkeypatch):
    from pathlib import Path

    from distribution import components
    from distribution.components import EXE, FILES, NODES, OLD_H3, PY

    base = tmp_path / "libraries"
    z = "zonos3/servers/ggml/"
    for relative in [
        "ComfyUI/main.py",
        "ComfyUI/venv/" + PY,
        *["ComfyUI/" + n for n in NODES],
        z + "build/zonos3-server" + EXE,
        *[z + k for k in FILES["zonos"]],
        "CosyVoice/cosyvoice/cli/cosyvoice.py",
        "CosyVoice/third_party/Matcha-TTS/matcha/__init__.py",
        "CosyVoice/third_party/Matcha-TTS/matcha/models/components/flow_matching.py",
        "venvs/cosyvoice/" + PY,
        *["models/tts/Fun-CosyVoice3-0.5B/" + k for k in FILES["cosy"] if k != "config.json"],
        "sd-h3/sd-cli" + EXE,
        "models/" + OLD_H3,
        *["models/" + k for k in list(FILES["h3"])[1:]],
        "bin/acemusic" + EXE,
    ]:
        file = base / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(b"" if file.name == "__init__.py" else b"fixture")
        file.chmod(0o755)
    for key in FILES["qwen"]:
        f = base / "models" / key
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"fixture")
        monkeypatch.setitem(
            FILES["qwen"],
            key,
            ["https://example.org", hashlib.sha256(b"fixture").hexdigest(), 7],
        )
    monkeypatch.setattr(
        components, "acquire", lambda *_: pytest.fail("weight already present")
    )
    commands = []
    monkeypatch.setattr(components, "checked", lambda *a: commands.append(a))
    monkeypatch.setattr(installer, "probe", lambda *args: True)
    import importlib.util

    spec = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda key: (
            True
            if key in ("cbor2", "numpy", "scipy", "PIL", "backports", "backports.zstd")
            else spec(key)
        ),
    )
    assert (
        installer.main(
            [
                *args(tmp_path),
                "--yes",
                "--fetch",
                "--search-root",
                str(base),
                "--add",
                "tts,imagine",
                "--features",
                "qwen,h3,ace",
            ]
        )
        == 0
    )
    profile = tmp_path / "profile"
    assert len(commands) == 2
    assert all(Path(cmd[0]).name == "acemusic" + EXE for cmd in commands)
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            """
import os,sys
from pathlib import Path
root,base=map(Path,sys.argv[1:])
sys.path[:0]=[str(root/'lib'),str(root/'deps'),str(root)]
os.environ["ELY_HOME"]=str(root)
from ely.app import App
app=App()
try:
    lookup=lambda key:app.registry.plugins[key].instance
    voice=lookup("tts")
    assert voice.ready() and voice.advanced.cosy.available()
    engine=voice.advanced
    assert engine.zonos.voice_file("eliza")==root/"plugins/tts/voices/zonos/eliza-studio.embedding.npy"
    assert engine.zonos.codes_for("eliza")
    assert engine.cosy.reference==root/"plugins/tts/voices/eliza-anime/anime_5_studio_24k.wav"
    from plugins.tts.cosyvoice import DEFAULT_PROMPT
    assert engine.cosy.prompt == DEFAULT_PROMPT
    assert Path(lookup("imagegen").comfy_root())==base/"ComfyUI"
    assert Path(lookup("comfyui").workdir)==base/"ComfyUI"
    assert lookup("music").ace.service.binary.parent==base/"bin"
    assert app.cfg.video["h3_models"]==str(base/"models")
finally:app.close()
""",
            str(profile),
            str(base),
        ],
        check=True,
        timeout=45,
    )


def test_interactive_cancellation_makes_no_changes(tmp_path, monkeypatch):
    answers = iter(
        [
            "ru",
            str(tmp_path / "profile"),
            "Ли",
            "Мягкая",
            "n",
            "ollama",
            "",
            "test",
            "",
            "web",
            "tts",
            "",
            "",
            "n",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(installer, "probe", lambda *_: True)
    monkeypatch.setattr(
        installer.components.Plan, "run", lambda *_: pytest.fail("cancelled")
    )
    assert installer.main([]) == 1
    assert not list(tmp_path.iterdir())


def test_private_token_and_owner_do_not_enter_other_users_prompts(
    tmp_path, monkeypatch, capsys
):
    import json
    import os

    monkeypatch.delenv("ELY_TELEGRAM_TOKEN", raising=False)
    answers = iter(
        [
            "ru",
            str(tmp_path / "profile"),
            "Lina",
            "Calm",
            "n",
            "ollama",
            "",
            "test",
            "",
            "web,telegram",
            "core",
            "73",
            "",
            "72",
            "y",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr("getpass.getpass", lambda _: "fixture-secret")
    assert installer.main([]) == 0
    root = tmp_path / "profile"
    cfg = tomllib.loads((root / "ely.toml").read_text())
    assert cfg["telegram"]["admin_chats"] == ["72"]
    assert cfg["telegram"]["allowed_chats"] == ["73", "72"]
    assert "fixture-secret" not in (root / "ely.toml").read_text()
    assert "fixture-secret" not in str(capsys.readouterr())
    assert json.loads((root / "secrets.json").read_text()) == {
        "ELY_TELEGRAM_TOKEN": "fixture-secret"
    }
    if os.name == "posix":
        assert not (root / "secrets.json").stat().st_mode & 0o077


def test_offline_preview_must_detect_corrupt_cached_weights(tmp_path, monkeypatch):
    from distribution.components import FILES, Plan

    root = tmp_path / "cache"
    a = installer.options(
        [
            *args(tmp_path),
            "--features",
            "qwen",
            "--component-dir",
            str(root),
            "--dry-run",
        ]
    )
    for name in FILES["qwen"]:
        path = root / "models" / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(b"wrong")
        monkeypatch.setitem(
            FILES["qwen"],
            name,
            ["https://example.org", hashlib.sha256(b"right").hexdigest(), 5],
        )
    with pytest.raises(ValueError, match="SHA-256"):
        Plan(a, installer.resolve(a.modules))


def test_find_running_models_independently(monkeypatch):
    from http.client import BadStatusLine

    from distribution import wizard
    from ely.providers import ENGINES

    def server(url, key):
        assert not key and url.startswith("http://127.0.0.1")
        if url == ENGINES["ollama"]:
            return ["chat"]
        raise BadStatusLine("offline")

    monkeypatch.setattr(wizard, "models", server)
    assert wizard.discover() == [("ollama", "chat")]


def test_preview_offers_native_build_tools_without_installing(
    tmp_path, monkeypatch, capsys
):
    import shutil

    from distribution.preflight import package_command

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(
        shutil, "which", lambda k: "/bin/apt-get" if k == "apt-get" else None
    )
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("preview"))
    assert (
        installer.main(
            [
                *args(tmp_path),
                "--add",
                "design",
                "--native",
                "--dry-run",
                "--skip-unavailable",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "apt-get install cargo" in out
    assert "apt-get install build-essential" in out
    assert package_command("cargo")[-1] == "cargo"


def test_unusable_ace_is_not_saved_to_profile(tmp_path, monkeypatch):
    from distribution import components

    root = tmp_path / "existing"
    root.mkdir()
    bad = root / ("acemusic" + components.EXE)
    bad.write_bytes(b"placeholder")
    monkeypatch.setattr(components, "executable", lambda path: False)
    monkeypatch.setattr(components.shutil, "which", lambda key: None)
    a = installer.options(
        [*args(tmp_path), "--dry-run", "--features", "ace", "--search-root", str(root)]
    )
    plan = components.Plan(a, installer.resolve(a.modules))
    assert plan.sections["music"]["ace_binary"] == str(plan.store / "ace" / bad.name)


def test_neural_speech_does_not_probe_unselected_engine(tmp_path, monkeypatch):
    def probe(k, a):
        assert k != "speech_engine"
        return True

    monkeypatch.setattr(installer, "probe", probe)
    assert installer.main([*args(tmp_path), "--add", "tts", "--dry-run"]) == 0


@pytest.mark.parametrize("tool", ["alsa", "egl", "xkbcommon", "fontconfig"])
def test_linux_workstation_prepares_only_needed_build_headers(
    tmp_path, monkeypatch, capsys, tool
):
    import shutil

    from distribution import preflight

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(shutil, "which", lambda name: "/bin/" + name)

    def pkg(argv, **kwargs):
        assert argv[1] == "--exists"
        return subprocess.CompletedProcess(argv, int(argv[-1] == tool))

    monkeypatch.setattr(subprocess, "run", pkg)
    assert not preflight.probe(tool, None)
    cli = [
        *args(tmp_path),
        "--channels",
        "workstation",
        "--dry-run",
        "--skip-unavailable",
    ]
    installer.main(cli)
    out = capsys.readouterr().out
    assert "apt-get install " + preflight.PACKAGES["apt-get"][tool] in out
    assert out.count("apt-get install") == 1
    binary = tmp_path / "editor"
    binary.write_bytes(b"fake")
    assert installer.main([*cli, "--workstation-binary", str(binary)]) == 0
    assert "apt-get install" not in capsys.readouterr().out


def test_guided_choices_explain_studios_before_selection_and_skip_redundant_build(
    tmp_path, monkeypatch, capsys
):
    from ely.i18n import pack

    answers = iter(
        [
            "ru",
            str(tmp_path / "demo"),
            "",
            "",
            "n",
            "ollama",
            "",
            "fixture",
            "",
            "workstation",
            "studios",
            "",
            "n",
        ]
    )
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    a = installer.options([])
    assert not a.native and "video" in installer.resolve(a.modules)
    assert "studios" in capsys.readouterr().out
    for locale in ("en", "ja", "ru", "zh"):
        assert "studios" in pack(locale)["setup"]["studios"]


@pytest.mark.parametrize(
    "extra,installed,required",
    [
        ("design", False, True),
        ("studios", False, True),
        ("design,avatar", False, True),
        ("studios", True, False),
        ("video", False, False),
    ],
)
def test_cover_dependency_in_preview(
    tmp_path, monkeypatch, capsys, extra, installed, required
):
    import importlib.util

    spec = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda key: (True if installed else None) if key == "PIL" else spec(key),
    )
    probe = installer.probe
    monkeypatch.setattr(
        installer, "probe", lambda key, opts: probe(key, opts) if key == "PIL" else True
    )
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **kw: pytest.fail("install in preview")
    )
    assert (
        installer.main([*args(tmp_path), "--add", extra, "--fetch", "--dry-run"]) == 0
    )
    result = capsys.readouterr().out
    assert result.count("Pillow>=10") == int(required), result
    assert not (tmp_path / "profile").exists()


@pytest.mark.parametrize("language", ["en", "ru", "ja", "zh"])
def test_workstation_has_both_renderers_in_setup(
    tmp_path, monkeypatch, capsys, language
):
    monkeypatch.setattr(
        installer,
        "probe",
        lambda name, *_: (
            name
            not in {"native_design", "native_audio", "vcsl", "faust", "audio_device"}
        ),
    )
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **kw: pytest.fail("install in preview")
    )
    options = [*args(tmp_path), "--add", "studios", "--locale", language, "--dry-run"]
    assert installer.main([*options, "--channels", "workstation"]) == 0
    full = capsys.readouterr().out
    assert all(
        key not in full
        for key in ("native_audio", "native_design", "audio_device", "--native")
    )
    assert "VCSL" in full and "Faust" in full and "--vcsl" in full
    assert installer.main([*options, "--channels", "web"]) == 0
    web = capsys.readouterr().out
    assert web.count("--native") == 1 and "Forge" in web and "PNG" in web


def test_comics_dependencies_follow_imagine_selection(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(installer, "probe", lambda key, _: key not in {"PIL", "PySide6"})
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: pytest.fail("install in preview"))
    for selected in (False, True):
        choice = ["--add", "imagine"] if selected else []
        assert installer.main([*args(tmp_path), *choice, "--fetch", "--dry-run"]) == 0
        out = capsys.readouterr().out
        for dep in ("PySide6-Essentials>=6.7,<7", "Pillow>=10"):
            assert (dep in out) == selected
    assert not list(tmp_path.iterdir())
