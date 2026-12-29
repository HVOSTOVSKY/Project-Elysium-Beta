"""Verify the delivery policy at the point where data leaves the profile."""

import wave
from threading import Event
from unittest.mock import Mock

import pytest
from test_telegram_delivery import channel as channel


def audio(root):
    path = root / "speech" / ("b" * 32 + ".wav")
    path.parent.mkdir(exist_ok=True)
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", ""))
        stream.writeframes(b"\0\0" * 4000)
    return path


def test_revoked_while_rendering(channel, tmp_path):
    rendered = Event()
    service = Mock(out=tmp_path / "speech")

    def speak(text):
        result = audio(tmp_path)
        channel.tg.attachments = False
        rendered.set()
        return result

    service.speak_reply = speak
    channel._speak_back(72, "Good morning", asked=True, service=service)
    assert rendered.wait(3)
    with channel._speaking:
        channel.bot.send_file.assert_not_called()


@pytest.mark.parametrize("kind", ["file", "image", "album", "automatic"])
def test_revoke_before_export(channel, tmp_path, kind):
    root = tmp_path / "exports"
    root.mkdir(exist_ok=True)
    a, b = [root / name for name in ("one.png", "two.png")]
    a.write_bytes(b"picture")
    b.write_bytes(b"second")
    channel.tg.attachments = False
    if kind == "automatic":
        event = channel.app.bus.emit(
            "media.ready", scope="telegram:72", paths=[str(a)], force=True
        )
        assert not event.get("delivered")
    else:
        with pytest.raises(PermissionError):
            if kind == "file":
                channel.send_file(str(a))
            elif kind == "image":
                channel.tell_owner("Art", str(a))
            else:
                channel.send_media_group(f"{a}\n{b}")
    channel.bot.send_file.assert_not_called()
    channel.bot.media_group.assert_not_called()
    channel.tg.attachments = True
    assert channel.send_file(str(a)) == "OK"


def test_revoke_during_panel_delivery(channel, tmp_path):
    channel.tg.enabled = channel.notifications = True
    first = audio(tmp_path)
    second = first.with_name("sample.wav")
    second.write_bytes(first.read_bytes())

    def block(*args):
        channel.tg.attachments = False

    channel.bot.send_file.side_effect = block
    with pytest.raises(PermissionError):
        channel.panel_notice({"files": [str(first), str(second)]})
    assert channel.bot.send_file.call_count == 1


def test_revoke_during_notice_formatting(channel):
    channel.tg.enabled = channel.notifications = True

    def cancel(ev):
        channel.tg.notifications = False

    channel.app.bus.on("message.out", cancel)
    assert not channel.system_notice("Update", 72)
    channel.bot.send.assert_not_called()


def test_owner_mode_changes_immediately(channel):
    assert channel._allowed(73)
    channel.tg.owner_only = True
    assert not channel._allowed(73)
    assert channel._allowed(72)


def test_local_wav_is_delivered_as_voice_in_the_same_topic(channel, tmp_path):
    path = audio(tmp_path)
    received = []

    def upload(chat, file, **options):
        received.append((chat, file.read_bytes()[:4], options))

    channel.bot.send_file.side_effect = upload
    event = channel.app.bus.emit(
        "media.ready", scope="telegram:72#t7", source="tts", paths=[str(path)]
    )
    assert event.get("delivered") == 1
    assert received == [(72, b"OggS", {"thread": 7})]
    assert path.read_bytes()[:4] == b"RIFF"
    assert channel._was_sent(72, path, thread=7)


def test_revoke_during_audio_conversion_keeps_retry_available(channel, tmp_path, monkeypatch):
    import subprocess

    original = subprocess.run

    def revoke(*args, **kwargs):
        result = original(*args, **kwargs)
        channel.tg.attachments = False
        return result

    path = audio(tmp_path)

    def attempt():
        event = channel.app.bus.emit(
            "media.ready", scope="telegram:72", source="tts", paths=[str(path)]
        )
        return event.get("delivered")

    with monkeypatch.context() as context:
        context.setattr(subprocess, "run", revoke)
        assert not attempt()
    channel.bot.send_file.assert_not_called()
    assert not channel._was_sent(72, path)
    channel.tg.attachments = True
    assert attempt() == 1
    assert not attempt()
    channel.bot.send_file.assert_called_once()
