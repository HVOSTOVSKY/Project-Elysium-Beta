"""Exercise the identity a user gets from the public download."""

import hashlib
import json
import struct
import wave
from contextlib import closing
from pathlib import Path
from zipfile import ZipFile

import pytest

import install as installer
from distribution.components import Plan
from ely.app import App
from ely.i18n import LANGUAGES
from ely.install import install, static_asset
from ely.kernel import Config
from tools.package_modules import package

ROOT = Path(installer.__file__).parent
VOICE = {
    "eliza-anime/anime_5_studio_24k.wav": "d99e073304bfd77e527809dca4426ba4221f1393474a43ddf329a56561dae2f8",
    "zonos/eliza-studio.embedding.npy": "6a0a24b7b3dcc97649506d49aa47e33752afb1d193df69978b0556dfb4cc30ec",
    "zonos/eliza-studio.codes.npy": "e150e1d6f6b76ad71bd8fd8a6a0c81ec1991a7d1451a2d9ba6d2d0e22838ac04",
}


def fresh(home, locale):
    args = [
        "--home",
        str(home),
        "--locale",
        locale,
        "--modules",
        "core",
        "--channels",
        "web",
        "--model",
        "fixture",
        "--yes",
    ]
    assert installer.main([*args, "--dry-run"]) == 0
    assert not home.exists()
    assert installer.main(args) == 0


@pytest.mark.parametrize("locale", LANGUAGES)
def test_localized_identity_without_speech(tmp_path, locale):
    home = tmp_path / "profile"
    fresh(home, locale)
    source = ROOT if locale == "en" else ROOT / "resources/eliza" / locale
    soul = (home / "SOUL.md").read_text(encoding="utf8")
    assert soul == (source / "SOUL.md").read_text(encoding="utf8")
    assert {"ru": "асфодель", "en": "asphodel", "ja": "アスフォデル", "zh": "日光兰"}[
        locale
    ] in soul
    with closing(App(Config.load(home / "ely.toml"))) as app:
        assert soul.strip() in app.prompt.build_parts("default", "admin")[0]
        assert soul.strip() not in app.prompt.build_parts("telegram:7", "guest")[0]
        (home / "SOUL.md").write_text("My private note", encoding="utf8")
        assert "My private note" in app.prompt.build_parts("default", "admin")[0]
        assert "My private note" not in app.prompt.build_parts("telegram:7", "guest")[0]
    assert not (home / "plugins/tts").exists()
    assert not (home / "models/voices").exists()


def test_advanced_tts_has_no_demo_override(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    args = installer.options(
        ["--home", str(tmp_path / "profile"), "--yes", "--model", "fixture"]
    )
    plan = Plan(args, ["tts"])
    assert plan.sections["tts"]["engine"] == "zonos"
    assert "cosy_sample" not in plan.sections["tts"]
    assert "voices" not in plan.sections["tts"]
    assert not any(path.suffix in {".npy", ".wav"} for path, _ in plan.downloads)


def test_speech_module_contains_only_approved_voice(tmp_path):
    archive = package("tts", tmp_path)
    home = tmp_path / "profile"
    install(
        archive, hashlib.sha256(archive.read_bytes()).hexdigest(), home, locale="en"
    )
    voices = home / "plugins/tts/voices"
    with ZipFile(archive) as z:
        assert {p for p in z.namelist() if p.startswith("tts/voices/")} == {
            "tts/voices/" + key for key in [*VOICE, "LICENSE"]
        }
    for key, digest in VOICE.items():
        assert hashlib.sha256((voices / key).read_bytes()).hexdigest() == digest
    with wave.open(str(voices / "eliza-anime/anime_5_studio_24k.wav")) as sample:
        assert (sample.getframerate(), sample.getnchannels()) == (24000, 1)
    assert not static_asset("tts", "voices/zonos/custom.npy")
    assert not static_asset("tts", "voices/private.wav")
    assert not static_asset("other", "voices/zonos/eliza-studio.codes.npy")


def test_avatar_and_legacy_update(tmp_path):
    home = tmp_path / "legacy"
    fresh(home, "ja")
    model = home / "avatar/eliza.vrm"
    terms = home / "avatar/LICENSE"
    soul = home / "SOUL.md"
    raw = model.read_bytes()
    assert (
        hashlib.sha256(raw).hexdigest()
        == "f48b6526967ed863e73386e7ba514ec6512badfd757583de6b8d0fc32189fe9a"
    )
    magic, version, length, size, kind = struct.unpack("<4sIII4s", raw[:20])
    assert (magic, version, length, kind) == (b"glTF", 2, len(raw), b"JSON")
    data = json.loads(raw[20 : 20 + size])
    meta = data["extensions"]["VRM"]["meta"]
    for field in ("otherLicenseUrl", "otherPermissionUrl"):
        assert meta[field] == (
            "https://github.com/HVOSTOVSKY/Project-Elysium-Beta/"
            "blob/main/resources/eliza/avatar/LICENSE"
        )
    assert meta["allowedUserName"] == "Everyone"
    assert meta["licenseName"] == "Other"
    assert meta["commercialUssageName"] == "Disallow"
    assert meta["otherLicenseUrl"].endswith("/resources/eliza/avatar/LICENSE")
    assert terms.read_bytes() == (ROOT / "resources/eliza/avatar/LICENSE").read_bytes()
    assert len(data["meshes"]) == 24 and len(data["images"]) == 26
    assert all("uri" not in item for item in data["images"] + data["buffers"])
    original = soul.read_bytes()
    for p in (model, terms, soul):
        p.unlink()
    (home / "avatar").rmdir()
    args = ["--home", str(home), "--yes", "--update"]
    assert installer.main([*args, "--dry-run"]) == 0
    assert not model.exists() and not soul.exists()
    assert installer.main(args) == 0
    assert soul.read_bytes() == original and model.read_bytes() == raw
    soul.write_text("Personal", encoding="utf8")
    model.write_bytes(b"custom")
    assert installer.main(args) == 0
    assert soul.read_bytes() == b"Personal" and model.read_bytes() == b"custom"
    assert installer.main([*args[:-1], "--rollback"]) == 0
    assert soul.read_bytes() == b"Personal" and model.read_bytes() == b"custom"


@pytest.mark.skipif(not hasattr(Path, "symlink_to"), reason="Requires symlinks")
def test_update_leaves_redirected_assets_alone(tmp_path):
    home, other = tmp_path / "home", tmp_path / "another"
    fresh(home, "ru")
    (home / "avatar").rename(other)
    (other / "eliza.vrm").unlink()
    (home / "SOUL.md").unlink()
    try:
        (home / "avatar").symlink_to(other, target_is_directory=True)
        (home / "SOUL.md").symlink_to(other / "absent")
    except OSError:
        pytest.skip("symlinks not available")
    assert installer.main(["--home", str(home), "--yes", "--update"]) == 0
    assert not (other / "eliza.vrm").exists() and not (other / "absent").exists()


def test_only_exact_demo_recordings_are_migrated(tmp_path, monkeypatch):
    from plugins.tts import references
    from plugins.tts.cosyvoice import DEFAULT_PROMPT, CosyVoiceEngine

    for rel in references.DEMO:
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"demo")
        monkeypatch.setitem(
            references.DEMO, rel, (4, hashlib.sha256(b"demo").hexdigest())
        )
    sample = tmp_path / "asset/zero_shot_prompt.wav"
    settings = {
        "cosy_sample": str(sample),
        "cosy_root": str(tmp_path),
        "voices": str(tmp_path),
    }

    def engine():
        return CosyVoiceEngine(tmp_path, None, options=settings)

    assert engine().reference.is_relative_to(references.BUNDLED)
    assert engine().prompt == DEFAULT_PROMPT
    assert references.zonos_folder(tmp_path, settings) == references.BUNDLED
    settings["cosy_prompt"] = "my text"
    assert engine().reference == sample and engine().prompt == "my text"
    del settings["cosy_prompt"]
    sample.write_bytes(b"mine")
    (tmp_path / "zonos/eliza.codes.npy").write_bytes(b"mine")
    assert engine().reference == sample
    assert references.zonos_folder(tmp_path, settings) == tmp_path
    folder = tmp_path / "models/voices"
    for name in VOICE:
        ref = folder / name
        ref.parent.mkdir(parents=True, exist_ok=True)
        ref.write_bytes(b"my voice")
    assert references.zonos_folder(tmp_path, {}) == folder
    assert (
        CosyVoiceEngine(tmp_path, None).reference
        == folder / "eliza-anime/anime_5_studio_24k.wav"
    )
