"""Attach existing local weights without copying them into the profile."""

import struct
import tomllib
from contextlib import closing
from pathlib import Path

import pytest

import install as installer
from ely.app import App
from ely.kernel import Config


def weights(tmp_path, name="one"):
    target = tmp_path / f"{name} 模型.gguf"
    target.write_bytes(struct.pack("<4sIQQ", b"GGUF", 3, 1, 1) + bytes(64))
    return str(target)


def test_installed_profiles_use_existing_files(tmp_path, monkeypatch):
    first, second = weights(tmp_path), weights(tmp_path, "two")
    home = tmp_path / "new"
    base = ["--yes", "--home", str(home)]
    args = [
        "--inference",
        "llama.cpp",
        "--modules",
        "core",
        "--channels",
        "web",
        "--context",
        "8192",
        "--gguf-profile",
        "chat",
        first,
        "--gguf-profile",
        "writer",
        second,
    ]
    assert installer.main([*base, *args, "--dry-run"]) == 0
    assert not home.exists()
    assert installer.main([*base, *args]) == 0
    assert not list(home.rglob("*.gguf"))
    file = home / "ely.toml"
    content = file.read_bytes()
    assert tomllib.loads(content.decode())["roles"]["chat"]["model"] == "chat"
    for step in (None, "--update", "--rollback"):
        if step:
            assert installer.main([*base, step]) == 0
        assert file.read_bytes() == content
        cfg = Config.load(file)
        assert cfg.model.protocol == "native"
        assert cfg.profiles["chat"].gguf == first
        assert cfg.profiles["writer"].gguf == second
        assert cfg.profiles["writer"].alias == "writer"
        assert (
            cfg.profiles["chat"].ctx
            == cfg.profiles["writer"].ctx
            == cfg.model.ctx
            == 8192
        )
        with closing(App(cfg)) as app:
            service = app.registry.plugins["models"].instance
            assert service.local_controls()
            assert not service.current and service.proc is None
            monkeypatch.setattr(service, "alive", lambda: False)
            monkeypatch.setattr(service, "loading", lambda: False)
            assert set(service.profile_panel()[1]) == {"chat", "writer"}


@pytest.mark.parametrize("locale", ["en", "ru", "zh", "ja"])
def test_wizard_registers_multiple_local_models(locale, tmp_path, monkeypatch):
    t = installer.pack(locale)["setup"]
    files = [weights(tmp_path), weights(tmp_path, "two")]
    paths = iter([*files, ""])
    names = iter(["small", "large"])

    def reply(question, default=""):
        if question == t["gguf_path"]:
            return next(paths)
        if question == t["gguf_name"]:
            return next(names)
        return default

    monkeypatch.setattr(installer, "ask", reply)
    monkeypatch.setattr(installer, "yes", lambda _: False)
    options = installer.options(
        [
            "--locale",
            locale,
            "--inference",
            "llama.cpp",
            "--modules",
            "core",
            "--home",
            str(tmp_path / "new"),
        ]
    )
    assert options.gguf_profile == [["small", files[0]], ["large", files[1]]]
    assert "models" in options.modules


@pytest.mark.parametrize(
    "case",
    [
        "absent",
        "bad-header",
        "bad-version",
        "empty",
        "duplicate",
        "invalid-name",
        "external",
        "cloud",
        "auth",
        "bad-port",
        "no-v1",
        "disable",
        "non-native",
        "wrong-alias",
    ],
)
def test_invalid_profile_fails_before_install(case, tmp_path, monkeypatch):
    monkeypatch.setenv("ELY_TEST_KEY", "test")
    home = tmp_path / "empty"
    path = weights(tmp_path)

    if case == "absent":
        Path(path).unlink()
    if case == "bad-header":
        Path(path).write_bytes(b"gguf")
    if case in ("empty", "bad-version"):
        Path(path).write_bytes(
            struct.pack(
                "<4sIQQ",
                b"GGUF",
                9 if case == "bad-version" else 3,
                0 if case == "empty" else 1,
                2,
            )
            + bytes(32)
        )
    args = [
        "--yes",
        "--home",
        str(home),
        "--inference",
        "llama.cpp",
        "--gguf-profile",
        "wrong.name" if case == "invalid-name" else "chat",
        path,
    ]
    args += {
        "duplicate": ["--gguf-profile", "chat", path],
        "external": ["--url", "https://server.invalid/v1"],
        "cloud": ["--role", "chat", "openai", "chat", "-", "ELY_TEST_KEY"],
        "auth": ["--role", "chat", "llama.cpp", "chat", "-", "ELY_TEST_KEY"],
        "bad-port": ["--url", "http://localhost/v1"],
        "no-v1": ["--url", "http://127.0.0.1:8080/other"],
        "disable": ["--without", "models"],
        "non-native": ["--inference", "ollama"],
        "wrong-alias": ["--model", "other"],
    }.get(case, [])
    assert installer.main(args) == 2
    assert not home.exists()
