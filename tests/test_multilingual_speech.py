"""End-to-end speech boundaries between installed modules and presentation clients."""

import hashlib
import re
import sys
import wave
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from ely.install import install
from modules.communications.local_web.avatar import chunks_for_voice
from modules.communications.telegram.preview import Preview
from plugins.stt.plugin import Speech
from plugins.tts.advanced import TTSPlugin, speakable, zonos_parts
from plugins.tts.moods import mood_key, split_moods
from plugins.tts.plugin import Voice
from tools.package_modules import package


@pytest.mark.parametrize("locale", ["en", "ru", "ja", "zh"])
def test_recognizer_payload(tmp_path, locale):
    optional = {"worker.py", "split.py", "checkpoints.py"}
    with ZipFile(package("stt", tmp_path / "local", locale=locale)) as z:
        assert optional.intersection(p.removeprefix("stt/") for p in z.namelist()) == (
            optional if locale == "ru" else set()
        )
    z = package("stt", tmp_path / "catalog")
    root = tmp_path / "profile"
    install(z, hashlib.sha256(z.read_bytes()).hexdigest(), root, locale=locale)
    assert (root / "plugins/stt/plugin.py").exists()
    for name in optional:
        assert (root / "plugins/stt" / name).exists() == (locale == "ru")


@pytest.mark.parametrize("locale", ["en", "ru", "ja", "zh"])
def test_local_model_directory_and_network_policy(tmp_path, monkeypatch, locale):
    folder = tmp_path / "local-whisper"
    folder.mkdir()
    for file in ("model.bin", "config.json", "tokenizer.json"):
        (folder / file).write_bytes(b"model")
    options = {"download": False, "model": str(folder)}
    cfg = SimpleNamespace(locale=locale, raw_sections={"stt": options})
    speech = Speech()
    speech.setup(SimpleNamespace(home=tmp_path, cfg=cfg))
    assert speech.weights()
    calls = []

    def load(model, **kwargs):
        calls.append((model, kwargs))
        return SimpleNamespace(
            transcribe=lambda *a, **kw: ([SimpleNamespace(text="OK")], None)
        )

    monkeypatch.setitem(
        sys.modules, "faster_whisper", SimpleNamespace(WhisperModel=load)
    )
    source = tmp_path / "audio.wav"
    with wave.open(str(source), "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        wav.writeframes(bytes(3200))
    assert speech.transcribe(source) == "OK"
    assert calls[0][0] == str(folder)
    assert calls[0][1]["local_files_only"] is True
    speech.teardown()
    options["model"] = "small"
    wrong = speech.cache / "models--Systran--faster-whisper-tiny/snapshots/snapshot"
    wrong.mkdir(parents=True)
    (wrong / "model.bin").touch()
    assert not speech.weights()


@pytest.mark.parametrize(
    ("mark", "choices", "mood", "line"),
    [
        ("[ЗАПИСИ]", "Варианты действий:", "нежно", "Корабль пришёл."),
        ("[RECORDS]", "Choices:", "gently", "The ship arrived."),
        ("【記録】", "選択肢：", "優しく", "船が着いた。"),
        ("［记录］", "选项：", "轻柔", "船到了。"),
    ],
)
def test_private_records_stay_out_of_audio_and_drafts(
    tmp_path, mark, choices, mood, line
):
    body = f"{line}\n**{choices}** Stay | Run\n{mark}\n[радостно] hidden"
    assert speakable(body) == line
    assert chunks_for_voice(body) == [line]
    assert mood_key(mood) == "нежно"
    assert split_moods(f"[{mood}]{line}") == [("нежно", line)]
    captured = []
    service = TTSPlugin()
    service.app = None
    service.out = tmp_path
    service.cosy = SimpleNamespace(speak=lambda text, path, **kw: captured.append(text))
    service.speak_reply(f"[{mood}]{body}")
    assert captured == [line]
    voice = Voice()
    voice.advanced = service
    assert voice.mood_segments(f"[{mood}]{body}") == [("нежно", line)]
    draft = Preview.__new__(Preview)
    draft.job = SimpleNamespace(chat_id=1)
    draft.last = ""
    draft.message_id = draft.draft_id = None
    draft.allowed = lambda: True
    draft.bot = SimpleNamespace(
        draft=lambda chat, key, text, **kw: captured.append(text)
    )
    draft.update(line * 15 + mark + "hidden")
    assert captured[-1] == line * 15 + " ▍"


@pytest.mark.parametrize(
    "text",
    [
        "夜が明けた。今日は快晴！" * 360 + "完。",
        "雨停了，我们出发吧。" * 370 + "终。",
        "A" * 4100 + "Z",
        "Тихий вечер. " * 300 + "Последнее слово.",
    ],
)
def test_no_truncation_or_oversize_requests(text):
    for parts, first, rest in [
        (chunks_for_voice(text), 110, 230),
        (zonos_parts(text), 300, 300),
    ]:
        assert parts and len(parts[0]) <= first
        assert all(0 < len(part) <= rest for part in parts[1:])
        assert re.sub(r"\s", "", "".join(parts)) == re.sub(r"\s", "", text)


def test_original_speech_contract():
    line = "Ты входишь в оранжерею. **Пахнет** землёй 🌿 — https://x.ru\nВарианты: уйти | остаться\n[ЗАПИСИ]\nсекрет"
    assert speakable(line) == "Ты входишь в оранжерею. Пахнет землёй —"
    assert zonos_parts("Первое. Второе! Третье?") == ["Первое. Второе! Третье?"]
    assert not chunks_for_voice("```code```")


@pytest.mark.parametrize(
    ("lang", "voice_name", "mood", "recorded"),
    [
        ("en", "Eliza", "Calm", "Saved"),
        ("ru", "Элиза", "Спокойно", "записано"),
        ("ja", "エリザ", "穏やか", "保存"),
        ("zh", "伊莉莎", "平静", "保存"),
    ],
)
def test_localized_studio_and_status(
    lang, voice_name, mood, recorded, tmp_path, monkeypatch
):
    from modules.communications.local_web.voice_studio import VoiceStudioMixin
    from plugins.tts import advanced

    profile = SimpleNamespace(cfg=SimpleNamespace(locale=lang))
    service = TTSPlugin()
    service.ctx = profile
    service.voice = advanced.DEFAULT_VOICE
    service.usable = lambda key: True
    service.ready = lambda: True
    service.clones = lambda: False
    service.out = tmp_path / "speech"
    service.speak_reply = lambda *a, **kw: tmp_path / "clip.ogg"
    monkeypatch.setattr(advanced, "_audio_duration", lambda path: 2.5)
    assert recorded in service.say_aloud("OK", send=False)
    assert voice_name in service.voices()[0][1]
    assert len(service.moods()) == 14
    assert dict(service.moods())["спокойно"] == mood
    panel = VoiceStudioMixin()
    panel.ctx = profile
    panel.app = SimpleNamespace(registry=SimpleNamespace(services={"tts": service}))
    panel._cosy = SimpleNamespace(available=lambda: False, device=lambda: "cpu")
    catalog = panel.voice_studio({"action": "voices"})
    for engine in catalog["engines"]:
        assert bool(re.search("[А-Яа-яЁё]", engine["note"])) == (lang == "ru")


def test_studio_rejects_overflow_instead_of_rendering_a_prefix():
    from modules.communications.local_web.voice_studio import (
        TEXT_LIMIT,
        VoiceStudioMixin,
    )

    panel = VoiceStudioMixin()
    panel._tts = lambda: SimpleNamespace()
    with pytest.raises(ValueError, match=str(TEXT_LIMIT)):
        panel._vs_say({"text": "A" * (TEXT_LIMIT + 1)})


def test_cosyvoice_uses_the_requested_delivery(tmp_path):
    calls = []
    engine = TTSPlugin()
    engine.out = tmp_path
    engine.app = None
    engine.cosy = SimpleNamespace(
        speak=lambda text, path, **kw: calls.append((text, kw))
    )
    engine.speak_reply("[耳语]这边。", mood="angry")
    assert calls == [("这边。", {"mood": "шёпотом"})]


def test_zonos_fallback_receives_mood_boundaries():
    calls = []
    service = Voice()
    service.advanced = SimpleNamespace(cosy=SimpleNamespace(available=lambda: False))
    service.speak = lambda text, **kw: calls.append(text)
    service.speak_reply("[gentle]Hello! [happy]Good to see you.")
    assert calls == ["[gentle]Hello! [happy]Good to see you."]


def test_offline_health_requires_the_selected_model(tmp_path, monkeypatch):
    monkeypatch.setattr("importlib.util.find_spec", lambda name: object())
    speech = Speech()
    cfg = SimpleNamespace(
        locale="en", raw_sections={"stt": {"download": False, "model": "tiny"}}
    )
    speech.setup(SimpleNamespace(home=tmp_path, cfg=cfg))
    model = speech.cache / "custom-snapshot"

    def cached(name, *, local_files_only, cache_dir):
        assert name == "tiny" and local_files_only and str(speech.cache) == cache_dir
        if not model.exists():
            raise FileNotFoundError()
        return str(model)

    monkeypatch.setitem(
        sys.modules, "faster_whisper", SimpleNamespace(download_model=cached)
    )
    assert not speech.health()[0]
    assert not speech.ready()
    model.mkdir(parents=True)
    (model / "model.bin").write_bytes(b"sample")
    (model / "config.json").write_bytes(b"{}")
    assert not speech.ready()
    (model / "tokenizer.json").write_bytes(b"{}")
    assert speech.health()[0]


@pytest.mark.parametrize(
    ("locale", "needed"), [("en", False), ("ru", False), ("ja", True), ("zh", False)]
)
def test_selected_reading_dictionary(tmp_path, monkeypatch, locale, needed):
    import install as installer

    selected = []
    monkeypatch.setattr(
        installer, "probe", lambda key, *_: key not in {"speech_engine", "janome"}
    )
    monkeypatch.setattr(
        installer,
        "provision",
        lambda a, names, requirements, text: (
            selected.extend(requirements) or tmp_path / "run.py"
        ),
    )
    args = [
        "--home",
        str(tmp_path / "new"),
        "--yes",
        "--locale",
        locale,
        "--model",
        "test",
        "--channels",
        "web",
        "--modules",
        "tts",
        "--basic-tts",
        "--fetch",
    ]
    assert installer.main(args) == 0
    assert ("Janome==0.5.0" in selected) == needed
    assert "espeakng-loader==0.2.4" in selected


def test_readings_only_for_japanese_espeak(tmp_path, monkeypatch):
    import wave

    spoken = []

    def run(command, **kwargs):
        spoken.append(kwargs["input"].decode())
        flag = "-w" if "-w" in command else "--output_file"
        with wave.open(command[command.index(flag) + 1], "wb") as f:
            f.setparams((1, 2, 16000, 0, "NONE", "test"))
            f.writeframes(bytes(16))

    tokens = [
        SimpleNamespace(surface="船", phonetic="フネ"),
        SimpleNamespace(surface="！", phonetic="*"),
    ]
    tokenizer = SimpleNamespace(tokenize=lambda text: tokens)
    monkeypatch.setitem(
        sys.modules, "janome.tokenizer", SimpleNamespace(Tokenizer=lambda: tokenizer)
    )
    monkeypatch.setattr("subprocess.run", run)
    model = tmp_path / "test.onnx"
    model.touch()
    for locale, engine in [("ja", "espeak-ng"), ("zh", "espeak-ng"), ("ja", "piper")]:
        config = {"engine": engine, "model": str(model)}
        voice = Voice()
        voice.setup(
            SimpleNamespace(
                home=tmp_path,
                cfg=SimpleNamespace(locale=locale, raw_sections={"tts": config}),
            )
        )
        voice.synthesize("船！")
    assert spoken == ["フネ！", "船！", "船！"]


def test_missing_tokenizer_cannot_trigger_online_fallback(tmp_path, monkeypatch):
    from plugins.stt.plugin import STTError

    (tmp_path / "model.bin").write_bytes(b"model")
    (tmp_path / "config.json").write_text("{}")
    source = tmp_path / "recording.wav"
    source.touch()
    opts = {"download": False, "model": str(tmp_path)}
    cfg = SimpleNamespace(locale="ja", raw_sections={"stt": opts})
    speech = Speech()
    speech.setup(SimpleNamespace(home=tmp_path, cfg=cfg))
    monkeypatch.setitem(
        sys.modules,
        "faster_whisper",
        SimpleNamespace(
            WhisperModel=lambda *a, **kw: pytest.fail(
                "Must reject incomplete offline snapshots before loading"
            )
        ),
    )
    with pytest.raises(STTError, match="tokenizer"):
        speech.transcribe(source)


def test_cosyvoice_uses_its_own_python_packages(tmp_path, monkeypatch):
    import json
    import subprocess

    from plugins.tts import cosyvoice

    probe = tmp_path / "cosyvoice_worker.py"
    probe.write_text(
        "import json, sys\n"
        "from importlib.util import find_spec\n"
        "print(json.dumps([find_spec('studio_only_package') is None, "
        "sys.flags.utf8_mode, sys.flags.dont_write_bytecode]))\n"
    )
    libs = tmp_path / "profile-deps"
    libs.mkdir()
    (libs / "studio_only_package.py").touch()
    monkeypatch.setenv("PYTHONPATH", str(libs))
    monkeypatch.setattr(cosyvoice, "__file__", str(tmp_path / "cosyvoice.py"))
    service = cosyvoice.CosyVoiceEngine(
        tmp_path, None, options={"cosy_python": sys.executable}
    )
    command = service._start_worker("cpu").argv()
    assert "--cpu" in command and "--cpu" not in service._start_worker("gpu").argv()
    assert json.loads(subprocess.check_output(command, cwd=tmp_path)) == [True, 1, 1]
