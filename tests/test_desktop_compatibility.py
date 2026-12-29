"""Compatibility between installed profiles and earlier studio providers."""

import os
from types import SimpleNamespace

from ely.kernel import config
from modules.communications.local_web.stickers import StickerMixin
from modules.communications.local_web.unified import UnifiedMixin
from modules.communications.local_web.voice_studio import VoiceStudioMixin


def test_explicit_environment_load_is_separate_from_profile(tmp_path, monkeypatch):
    path = tmp_path / ".env"
    path.write_text(
        "=empty\nELY_BAD=val\x00ue\nELY_BAD\x00KEY=yes\nPATH=bad\n"
        "ELY_EXISTING=changed\nELY_TEST_LABEL='good'\nELY_TEST_LABEL=last",
        encoding="utf-8",
    )
    monkeypatch.setenv("ELY_EXISTING", "original")
    monkeypatch.delenv("ELY_TEST_LABEL", raising=False)
    env = config.profile_environment(path)
    assert env["ELY_TEST_LABEL"] == "good" and "ELY_TEST_LABEL" not in os.environ
    assert "ELY_BAD" not in env and "ELY_BAD\x00KEY" not in env
    previous = os.environ.get("PATH")
    try:
        config._load_env(path)
        assert os.environ["ELY_EXISTING"] == "original"
        assert os.environ["ELY_TEST_LABEL"] == "good"
        assert os.environ.get("PATH") == previous
    finally:
        os.environ.pop("ELY_TEST_LABEL", None)


def test_voice_provider_without_explicit_engine(tmp_path):
    studio = VoiceStudioMixin()
    provider = SimpleNamespace(
        ready=lambda: True, voices=lambda: [], out=tmp_path / "tts"
    )
    studio.app = SimpleNamespace(registry=SimpleNamespace(services={"tts": provider}))
    studio._cosy = SimpleNamespace(available=lambda: False, device=lambda: "cpu")
    for name in ("zonos", "custom"):
        if name == "custom":
            provider.engine = name
        data = studio.voice_studio({"action": "voices"})
        assert data["current_engine"] == data["engines"][0]["key"] == name


def test_sticker_catalog_accepts_service_without_implicit_delivery():
    calls = []
    service = SimpleNamespace(
        tg=SimpleNamespace(admin_chats=["72"]),
        bot=SimpleNamespace(sticker=lambda *args: calls.append(args)),
        active_sticker_pack=lambda: SimpleNamespace(
            rows=[{"file_id": "demo", "emotion": "hello"}]
        ),
        sticker_words=lambda text: set(text.split()),
    )
    class Panel(StickerMixin, UnifiedMixin):
        pass

    registry = SimpleNamespace(services={"telegram": service}, plugins={})
    panel = Panel()
    panel.app = SimpleNamespace(
        registry=registry,
        store=SimpleNamespace(user_setting=lambda scope, key, default: default),
    )
    assert panel.sticker_catalog({})["items"][0]["id"] == "demo"
    assert panel.owner_scope() == "web:local"
    epoch = panel.mirror_epoch()
    assert panel.shared_destination("tg:72", epoch=epoch) is None
    panel._mirror_sticker_to_tg("demo", panel.owner_scope(), epoch)
    panel._mirror_sticker_to_tg("demo", "tg:72", epoch)
    assert not calls
    registry.channels = {"telegram": object()}
    assert panel._telegram() is registry.channels["telegram"]


def test_missing_optional_skills_returns_action_error():
    import pytest

    from modules.communications.local_web.telegram_api import TelegramMixin

    panel = SimpleNamespace(app=SimpleNamespace(registry=SimpleNamespace(plugins={})))
    for action in ("skill_drop", "skill_promote"):
        with pytest.raises(ValueError, match="навыков"):
            TelegramMixin.telegram_action(
                panel, {"user": {"id": 7}, "owner": True}, {"action": action, "id": "x"}
            )
