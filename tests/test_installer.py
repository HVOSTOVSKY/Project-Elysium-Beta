import json
import os
import subprocess
import sys

import pytest

import install as installer
from ely import dependencies
from ely.i18n import LANGUAGES


def test_graph():
    assert installer.resolve(["research"]) == ["core", "web_search", "research"]
    assert installer.resolve(["vcsl", "music"]).count("music") == 1
    assert installer.resolve(["vcsl"]).index("music") < installer.resolve(
        ["vcsl"]
    ).index("vcsl")
    assert set(installer.resolve(["miniapp"])) == {"core", "web", "telegram", "miniapp"}
    with pytest.raises(ValueError):
        installer.resolve(["unknown"])
    with pytest.raises(ValueError):
        installer.resolve(["a"], {"a": {"requires": ["b"]}, "b": {"requires": ["a"]}})


@pytest.mark.parametrize("locale", LANGUAGES)
def test_isolated_install_and_reopen(tmp_path, locale):
    folder = tmp_path / "家 Проба"
    args = [
        "--home",
        str(folder),
        "--locale",
        locale,
        "--inference",
        "ollama",
        "--model",
        "local",
        "--channels",
        "web",
        "--modules",
        "will,gm",
        "--yes",
    ]
    assert installer.main([*args, "--dry-run"]) == 0
    assert not folder.exists()
    assert installer.main(args) == 0
    assert (folder / "plugins/gm/voices.toml").exists()
    assert not (folder / "music").exists()
    assert not (folder / "plugins/music").exists()
    assert not (folder / "plugins/traits").exists()

    def run(*args):
        return subprocess.check_output(
            [sys.executable, "-I", "-X", "utf8=0", folder / "run.py", *args],
            cwd=tmp_path,
            encoding="utf8",
            env={**os.environ, "PYTHONUTF8": "1"},
        )

    assert json.loads(run("roles"))["chat"] == "local"
    assert "Iris" in run("ask", "/gm start coast guard Iris")
    assert "Iris" in run("ask", "/gm coast")
    assert installer.main(args) != 0
    assert "Iris" in run("ask", "/gm coast")


@pytest.mark.parametrize(
    "module,check",
    [
        ("imagine", "comfyui"),
        ("gamesmith", "steam"),
        ("gamesmith", "wine_or_proton"),
        ("avatar", "blender"),
        ("video", "ffmpeg"),
        ("video", "ffprobe"),
        ("music", "numpy"),
        ("music", "scipy"),
        ("stt", "whisper"),
        ("tts", "speech_engine"),
    ],
)
def test_missing_blocks(tmp_path, monkeypatch, module, check):
    monkeypatch.setattr(installer, "probe", lambda name, *args: name != check)
    home = tmp_path / "profile"
    assert (
        installer.main(
            [
                "--home",
                str(home),
                "--yes",
                "--modules",
                module,
                "--channels",
                "web",
                "--model",
                "local",
            ]
        )
        != 0
    )
    assert not home.exists()


def test_runtime_probes(tmp_path, monkeypatch):
    monkeypatch.setattr(dependencies, "executable", lambda name: None)
    (tmp_path / "steamapps").mkdir()
    monkeypatch.setattr(sys, "platform", "linux")
    assert not dependencies.steam(tmp_path)
    (tmp_path / "steam.sh").touch()
    assert dependencies.steam(tmp_path) == tmp_path
    assert not dependencies.compatibility(tmp_path)
    binary = tmp_path / "steamapps/common/Proton Experimental/proton"
    binary.parent.mkdir(parents=True)
    binary.touch(mode=0o755)
    if os.name != "nt":
        assert dependencies.compatibility(tmp_path)
    monkeypatch.setattr(sys, "platform", "win32")
    assert dependencies.compatibility(tmp_path)
    monkeypatch.setattr(dependencies, "get_json", lambda *a, **kw: {"ok": True})
    with pytest.raises(ValueError):
        dependencies.comfy("http://127.0.0.1:8188")


def test_branching_profiles(tmp_path, monkeypatch):
    import tomllib

    from distribution.preflight import config

    monkeypatch.setenv("ELY_API_KEY", "test-isolated-value")
    a = installer.options(
        [
            "--yes",
            "--home",
            str(tmp_path / "one"),
            "--inference",
            "hybrid",
            "--provider",
            "anthropic",
            "--model",
            "local",
            "--code-model",
            "remote",
            "--role",
            "fast",
            "lmstudio",
            "quick",
            "-",
            "-",
        ]
    )
    text = config(a, ["web"])
    assert "test-isolated-value" not in text
    roles = tomllib.loads(text)["roles"]
    assert roles["fast"]["model"] == "quick" and roles["chat"]["provider"] == "ollama"
    assert roles["code"]["provider"] == "anthropic"


def test_skip_and_atomic_failure(tmp_path, monkeypatch, capsys):
    home = tmp_path / "one"
    args = [
        "--home",
        str(home),
        "--yes",
        "--modules",
        "imagine,gm", "--external-comfy",
        "--model",
        "local",
        "--skip-unavailable",
    ]
    monkeypatch.setattr(installer, "probe", lambda name, *_: name != "comfyui")

    package = installer.package

    def broken(name, output, *, locale):
        archive = package(name, output, locale=locale)
        if name == "gm":
            archive.write_bytes(archive.read_bytes()[:8])
        return archive

    with monkeypatch.context() as m:
        m.setattr(installer, "package", broken)
        assert installer.main(args) == 2
        assert "BadZipFile" in capsys.readouterr().err
        assert not home.exists() and not list(tmp_path.glob(".ely-install-*"))
    assert installer.main(args) == 0
    assert (home / "plugins/gm").exists() and not (home / "plugins/imagine").exists()


def test_interactive(tmp_path, monkeypatch):
    values = iter(
        ["ja", str(tmp_path / "jp"), "", "", "n", "ollama", "", "fixture", "", "web", "gm", "", "y"]
    )
    monkeypatch.setattr("builtins.input", lambda _: next(values))
    assert installer.main([]) == 0
    for module in ("gm", "memory", "skills", "watchdog", "rss", "goals", "web"):
        assert (tmp_path / "jp/plugins" / module / "plugin.toml").is_file()


def test_installed_web_and_terminal_share_campaign_without_model(tmp_path):
    import threading
    from http.client import HTTPConnection
    from urllib.parse import urlsplit

    home = tmp_path / "offline"
    assert (
        installer.main(
            [
                "--yes",
                "--locale",
                "ja",
                "--home",
                str(home),
                "--modules",
                "gm",
                "--channels",
                "web",
                "--model",
                "local",
            ]
        )
        == 0
    )
    config = home / "ely.toml"
    config.write_text(
        config.read_text(encoding="utf-8").replace(
            "[clients]", "[clients]\nweb_port = 0"
        ),
        encoding="utf-8",
    )
    cmd = [sys.executable, "-I", str(home / "run.py")]
    env = {**os.environ, "PYTHONUTF8": "1"}
    with subprocess.Popen(
        cmd, env=env, cwd=tmp_path, stdout=subprocess.PIPE, encoding="utf-8"
    ) as child:
        timer = threading.Timer(35, child.kill)
        timer.start()
        try:
            url = urlsplit(child.stdout.readline().strip().split()[1])
            assert url.hostname == "127.0.0.1" and url.fragment
            for msg, expected in [
                ("/gm start town scout Iris", "マーラ"),
                ("/gm town patrol", "待ち伏せ"),
            ]:
                client = HTTPConnection(url.hostname, url.port, timeout=10)
                try:
                    client.request(
                        "POST",
                        "/ask",
                        json.dumps({"text": msg}),
                        {"Content-Type": "application/json", "X-Session": url.fragment},
                    )
                    response = client.getresponse()
                    assert response.status == 200
                    assert expected in json.loads(response.read())["reply"]
                finally:
                    client.close()
        finally:
            timer.cancel()
            child.terminate()
            try:
                child.wait(timeout=8)
            except subprocess.TimeoutExpired:
                child.kill()
                raise
    result = subprocess.run(
        [*cmd, "chat"],
        cwd=tmp_path,
        input="/gm town\n/q\n",
        capture_output=True,
        encoding="utf-8",
        env=env,
        check=True,
        timeout=30,
    )
    assert "Iris" in result.stdout and "待ち伏せ" in result.stdout


@pytest.mark.parametrize(
    "platform,extension", [("linux", ""), ("darwin", ""), ("win32", ".exe")]
)
def test_workstation_binary_per_platform(platform, extension, tmp_path, monkeypatch):
    from types import SimpleNamespace

    from ely.workstation import executable_name

    monkeypatch.setattr(sys, "platform", platform)
    binary = tmp_path / ("elysium-desktop" + extension)
    args = SimpleNamespace(workstation_binary=binary)
    assert executable_name() == binary.name
    assert not installer.probe("workstation", args)
    binary.touch()
    assert installer.probe("workstation", args)


def test_fetch_only_for_selected_speech_engines(tmp_path, monkeypatch):
    import tomllib

    selected = []
    monkeypatch.setattr(
        installer,
        "probe",
        lambda name, *_: name not in {"speech_engine", "ffmpeg", "whisper"},
    )

    def capture(a, names, requirements, text):
        selected.append((names, requirements, tomllib.loads(text)))
        return tmp_path / "run.py"

    monkeypatch.setattr(installer, "provision", capture)
    args = [
        "--home",
        str(tmp_path / "new"),
        "--yes",
        "--locale",
        "ru",
        "--channels",
        "web",
        "--model",
        "local",
        "--modules",
        "stt,tts", "--basic-tts",
        "--fetch",
        "--stt",
        "gigaam",
    ]
    assert installer.main(args) == 2 and not selected
    assert installer.main([*args, "--skip-unavailable"]) == 0
    names, requirements, cfg = selected.pop()
    assert "stt" not in names and "tts" in names
    assert requirements == ["espeakng-loader==0.2.4"]
    assert cfg["tts"]["engine"] == "espeak-library" and "stt" not in cfg
    assert (
        installer.main(
            [*(arg for arg in args if arg != "--basic-tts"), "--skip-unavailable", "--tts-model", str(tmp_path / "voice.onnx")]
        )
        == 0
    )
    names, requirements, cfg = selected.pop()
    assert "tts" not in names and not requirements and "tts" not in cfg


def test_local_web_startup_uses_no_reverse_dns(monkeypatch):
    import socket

    from ely.web import LoopbackServer

    def unexpected_lookup(*args):
        pytest.fail("a loopback listener must not wait for DNS")

    monkeypatch.setattr(socket, "getfqdn", unexpected_lookup)
    with LoopbackServer(("127.0.0.1", 0), None) as server:
        assert server.server_name == "127.0.0.1"
        assert server.server_port == server.socket.getsockname()[1] > 0
