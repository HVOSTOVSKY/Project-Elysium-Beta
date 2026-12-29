"""Speech through the installed private chat and its delivery journal."""

import sys
from contextlib import closing
from threading import Event
from types import SimpleNamespace

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.channels import Transport
from ely.conversation import Conversations


def test_local_recognizer_health(tmp_path):
    from plugins.stt.plugin import Speech

    speech = Speech()
    cfg = SimpleNamespace(
        locale="ru",
        raw_sections={
            "stt": {"engine": "gigaam", "python": sys.executable, "download": False}
        },
    )
    speech.setup(SimpleNamespace(home=tmp_path, cfg=cfg))
    root = tmp_path / "speech" / "gigaam"
    root.mkdir(parents=True)
    assert not speech.health()[0]
    with pytest.raises(RuntimeError, match="не скачаны"):
        speech.transcribe(tmp_path / "missing")
    assert speech.worker._proc is None
    (root / "v3_e2e_rnnt.ckpt").write_bytes(b"weights")
    assert "токенизатор" in speech.health()[1]
    (root / "v3_e2e_rnnt_tokenizer.model").write_bytes(b"tokens")
    assert speech.health()[0]


@pytest.mark.parametrize(
    "request_text,decline",
    [
        ("Ответь голосом", "только текстом"),
        ("Reply by voice", "don't reply by voice"),
        ("音声で答えて", "文字だけで答えて"),
        ("请用语音回复", "不要语音回复"),
    ],
)
def test_voice_intent(request_text, decline):
    from plugins.tts.plugin import asks_voice, skip_voice_reply

    assert asks_voice(request_text)
    assert skip_voice_reply(decline)
    assert not asks_voice(decline)


def test_private_chat_speech_retry(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram stt tts")
    attempts, downloads, questions, spoken, sent = [], [], [], [], []
    done = Event()

    def call(method, url, headers, data):
        attempts.append(data)
        if len(attempts) == 1:
            raise ConnectionRefusedError("offline")
        return {"ok": True, "result": {"message_id": 1}}

    def download(key, root):
        downloads.append(key)
        (root / key).write_bytes(b"recording")
        return root / key

    def ask(text):
        questions.append(text)
        return SimpleNamespace(text="Hello!")

    def speak(text):
        spoken.append(text)
        out = tmp_path / "speech" / "reply.ogg"
        out.parent.mkdir(exist_ok=True)
        out.write_bytes(b"OggS")
        return out

    def send(chat_id, path):
        sent.append((int(chat_id), path.read_bytes()))
        done.set()

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        monkeypatch.setattr(
            app, "agent", lambda **kw: SimpleNamespace(ask=ask, close=lambda: None)
        )
        stt = app.registry.services["stt"]
        tts = app.registry.services["tts"]
        monkeypatch.setattr(stt, "transcribe", lambda path: path.name)
        monkeypatch.setattr(tts, "ready", lambda: True)
        monkeypatch.setattr(tts, "speak_reply", speak)

        def connect():
            channel = Transport(chat, "telegram", {"users": [72]}, "fixture", call)
            channel.rich.attachments = True
            monkeypatch.setattr(channel.rich.bot, "download", download)
            monkeypatch.setattr(channel.rich.bot, "send_file", send)
            return channel

        t = connect()

        def voice(n, label, duration=3):
            t.inbox.accept(
                str(n),
                "72",
                "72",
                None,
                n,
                attachment={
                    "caption": "note",
                    "video_note": {"file_id": label, "duration": duration},
                },
            )
            t.inbox.drain()

        with pytest.raises(OSError):
            voice(1, "hello")
        assert not spoken
        t = connect()
        t.inbox.drain()
        assert done.wait(2)
        assert questions == ["note\n\nhello"]
        done.clear()
        voice(1, "hello")
        voice(2, "too long", stt.max_sec + 1)
        voice(3, "только текстом")
        t.rich.menu.set_setting("voice_reply", False)
        voice(4, "hola")
        assert not done.wait(0.15)
        assert downloads == ["hello", "только текстом", "hola"]
        t.inbox.accept("5", "72", "72", "Ответь голосом", 5)
        t.inbox.drain()
        assert done.wait(2)
        assert sent == [(72, b"OggS")] * 2
        assert spoken == ["Hello!"] * 2
        assert not t.db.execute("SELECT * FROM telegram_voice_replies").fetchall()


def test_personal_voice_toggle(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram tts")
    cfg.telegram.attachments = True
    screen = []

    def call(method, url, headers, data):
        if url.endswith("sendRichMessage"):
            raise OSError("HTTP 400")
        screen.append(data)
        return {"ok": True, "result": {"message_id": len(screen)}}

    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        t = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", call)
        t.deliver(1, "72", "72", "/menu", 1)
        labels = chat.labels["navigation"]
        buttons = screen[-1].get("reply_markup", {}).get("inline_keyboard", [])
        assert buttons
        switch = next(
            b["callback_data"]
            for row in buttons
            for b in row
            if b["text"] == labels["voice_off"]
        )
        t.deliver(2, "73", "73", "/menu", 2, callback=switch)
        assert t.rich.voice_enabled(73)
        t.deliver(3, "72", "72", "/menu", 3, callback=switch)
        assert not t.rich.voice_enabled(72)
        assert t.rich.voice_enabled(73)
        t.deliver(4, "72", "72", "/menu", 4, callback=switch)
        assert not t.rich.voice_enabled(72)


@pytest.mark.parametrize("module", ["stt", "tts", "stt,tts"])
def test_explicit_speech_profile_includes_telegram_inbox(module, monkeypatch):
    import install

    monkeypatch.setenv("ELY_TELEGRAM_TOKEN", "fixture")
    base = ["--yes", "--model", "local", "--modules", module]
    args = install.options([*base, "--channels", "telegram", "--telegram-users", "72"])
    assert args.modules.count("telegram_tools") == 1
    assert args.channel_modules["telegram_tools"] == "telegram"
    assert not args.services
    assert "telegram_tools" not in install.options([*base, "--channels", "web"]).modules
