"""Check ACE-Music settings, file handling and GPU memory management in the studio."""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import pytest

from ely.studio.runtime import interpreter
from modules.studio.music.ace import AceGenerator

# One quarter note at 96 ticks per beat, with distinct pitches for the two exporters.
SCORE_MIDI = bytes.fromhex("4d546864000000060000000100604d54726b0000000c00903c6060803c0000ff2f00")
CPU_MIDI = bytes.fromhex("4d546864000000060000000100604d54726b0000000c00903e6060803e0000ff2f00")


class Models:
    def __init__(self) -> None:
        self.current = "chat-default"
        self.calls: list[str] = []

    def release_vram(self) -> str:
        self.calls.append("chat-stop")
        return "остановлена"

    def model_start(self, profile: str) -> str:
        self.calls.append(f"chat-start:{profile}")
        return "поднята"


class Service:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def start(self) -> None:
        self.calls.append("ace-start")

    def stop(self) -> None:
        self.calls.append("ace-stop")


class Transport:
    def __init__(self, failed: bool = False) -> None:
        self.failed = failed
        self.cover_ready = True
        self.calls: list[tuple[str, str, dict | None]] = []
        self.timeouts: list[float] = []

    def upload(self, path: Path, workspace: str) -> dict:
        self.calls.append(("UPLOAD", str(path), {"workspace": workspace}))
        return {"id": "c" * 32, "status": "complete"}

    def call(self, method: str, path: str, body: dict | None = None, raw: bool = False,
             timeout: float = 180):
        self.calls.append((method, path, body))
        self.timeouts.append(timeout)
        if method == "POST" and path == "/api/sessions":
            self.request = body
            music = (body or {}).get("music", True)
            return {"id": "a" * 32, "status": "running",
                    "options": {"seed": 42, "duration": 30, "music": music}}
        if method == "POST" and path.endswith("/retake"):
            return {"id": "b" * 32, "status": "running",
                    "options": {"seed": 43, "duration": 60}}
        if method == "GET" and path == "/api/cover":
            return {"ready": self.cover_ready}
        if method == "POST" and path == "/api/cover/setup":
            self.cover_ready = True
            return {"ready": True}
        if method == "POST" and path.endswith("/score"):
            return {"abc": "X:1\nM:4/4\nK:Am\nCDEF|", "seconds": 30.0}
        if method == "GET" and path.endswith("/events?since=0"):
            if self.failed:
                return {"status": "failed", "events": [
                    {"seq": 1, "event": "error", "message": "модель сломалась"}]}
            events = [{"seq": 1, "event": "audio", "end": 30 * 48000},
                      {"seq": 2, "event": "metadata", "metadata": {
                          "bpm": 110, "keyscale": "F# minor", "timesignature": 4,
                          "language": "ru"}}]
            if getattr(self, "request", {}).get("music") is False:
                events.append({"seq": 3, "event": "abc_final",
                               "text": "X:1\nM:4/4\nK:F#min\nCDEF|"})
            return {"status": "complete", "events": events}
        if method == "GET" and "/pcm?" in path:
            assert raw
            return b"\0" * 16
        if method == "GET" and path.endswith("/mp3"):
            assert raw
            return b"ID3-test-song"
        if method == "GET" and path.endswith("/flac"):
            assert raw
            return b"fLaC-test-song"
        if method == "POST" and path == "/api/shutdown":
            return {"shutting_down": True}
        raise AssertionError((method, path))


class Stemmer:
    def __init__(self, home: Path) -> None:
        self.home = home

    def separate(self, ident: str, master: Path) -> list[dict]:
        folder = self.home / "music" / "generations" / "stems" / "htdemucs" / ident
        folder.mkdir(parents=True)
        rows = []
        for name in ("vocals", "drums", "bass", "other"):
            path = folder / f"{name}.wav"
            path.write_bytes(b"RIFF" + name.encode())
            rows.append({"name": name, "path": str(path),
                         "url": f"/music/stems/{ident}/{name}.wav"})
        return rows


def generator(tmp_path: Path, failed: bool = False):
    models, service, transport = Models(), Service(), Transport(failed)
    engine = AceGenerator(tmp_path, logging.getLogger("test.ace"), models=models,
                          service=service, transport=transport, stemmer=Stemmer(tmp_path), pause=0.0)
    return engine, models, service, transport


def test_service_loop_depth_has_enough_kv_cache(tmp_path: Path, monkeypatch) -> None:
    import subprocess

    from modules.studio.music.ace import AceService

    calls = []

    def run(args, **kwargs):
        calls.append(args)
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr("modules.studio.music.ace.subprocess.run", run)
    AceService(tmp_path, logging.getLogger("test.service"), binary=Path(sys.executable)).start()
    assert "--loop-depth" in calls[0] and calls[0][calls[0].index("--loop-depth") + 1] == "3"
    assert "--kv-cache-memory-bytes" in calls[0]
    assert int(calls[0][calls[0].index("--kv-cache-memory-bytes") + 1]) >= 600_000_000


def test_generation_keeps_options_file_and_restores_chat(tmp_path: Path) -> None:
    engine, models, service, transport = generator(tmp_path)
    job = engine.start({"caption": "Synthwave, female vocal", "lyrics": "[Verse]\nСвет",
                        "duration": 30, "seed": 42, "bpm": 110, "abc": True}, background=False)
    assert job["status"] == "complete"
    assert job["seconds"] == 30
    assert Path(job["file"]).read_bytes() == b"fLaC-test-song"
    assert Path(job["file"]).suffix == ".flac"
    assert Path(job["url"].removeprefix("/music/")).name == job["id"] + ".mp3"
    assert (tmp_path / "music" / "generations" / (job["id"] + ".mp3")).read_bytes() == b"ID3-test-song"
    assert job["keyscale"] == "F# minor" and job["timesignature"] == 4
    assert job["score"].startswith("X:1")
    request = next(body for method, path, body in transport.calls
                   if method == "POST" and path == "/api/sessions")
    assert request == {"caption": "Synthwave, female vocal", "lyrics": "[Verse]\nСвет",
                       "duration": 30, "seed": 42, "bpm": 110, "abc": True,
                       "workspace": "elysium"}
    assert any("/pcm?" in path for _method, path, _body in transport.calls)
    assert service.calls == ["ace-start", "ace-stop"]
    assert models.calls == ["chat-stop", "chat-start:chat-default"]
    assert engine.list()[0]["id"] == job["id"]


def test_saved_generation_can_be_reloaded_after_restart(tmp_path: Path) -> None:
    engine, _models, _service, _transport = generator(tmp_path)
    source = engine.start({"caption": "Synthwave", "abc": True}, background=False)
    restored, _models, _service, _transport = generator(tmp_path)
    job = restored.get(source["id"])
    assert job["session"] == source["session"]
    assert job["score"].startswith("X:1")
    with pytest.raises(ValueError, match="нет такой генерации"):
        restored.get("../ely")


def test_score_only_and_advanced_controls(tmp_path: Path) -> None:
    engine, _models, _service, transport = generator(tmp_path)
    job = engine.start({"caption": "Chamber waltz", "duration": 45,
                        "keyscale": "F# minor", "timesignature": 3,
                        "steps": 32, "cfg_scale": 1.0, "redo": 12,
                        "sampler": "euler16", "abc": True, "music": False}, background=False)
    assert job["status"] == "complete" and not job["file"]
    assert job["score"].startswith("X:1")
    request = next(body for method, path, body in transport.calls
                   if method == "POST" and path == "/api/sessions")
    assert request["keyscale"] == "F# minor" and request["timesignature"] == 3
    assert request["steps"] == 32 and request["cfg_scale"] == 1.0
    assert request["redo"] == 12 and request["sampler"] == "euler16"
    assert request["music"] is False


def test_retake_keeps_source_and_regenerates_tail(tmp_path: Path) -> None:
    engine, _models, _service, transport = generator(tmp_path)
    source = engine.start({"caption": "Synthwave", "duration": 30}, background=False)
    job = engine.retake(source["id"], seconds=25, seed=43, background=False)
    assert job["status"] == "complete" and job["source"] == source["id"]
    assert job["retake_seconds"] == 25
    call = next(call for call in transport.calls if call[1].endswith("/retake"))
    assert call[1] == f"/api/sessions/{source['session']}/retake"
    assert call[2] == {"seconds": 25, "seed": 43}


def test_midi_export_uses_official_score_cli(tmp_path: Path, monkeypatch) -> None:
    import subprocess

    engine, _models, service, _transport = generator(tmp_path)
    source = engine.start({"caption": "Synthwave", "abc": True}, background=False)

    def run(args, **kwargs):
        Path(args[-1]).write_bytes(SCORE_MIDI)
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr("modules.studio.music.ace.subprocess.run", run)
    job = engine.export_midi(source["id"])
    assert Path(job["midi"]).read_bytes() == SCORE_MIDI
    assert job["midi_url"].endswith(".mid")
    assert service.calls == ["ace-start", "ace-stop", "ace-start", "ace-stop"]


def test_chat_tool_generates_and_delivers_preview(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from modules.studio.music.plugin import MusicPlugin

    plugin = MusicPlugin.__new__(MusicPlugin)
    master = tmp_path / "song.flac"
    master.write_bytes(b"fLaC")
    (tmp_path / "song.mp3").write_bytes(b"ID3")
    plugin.ace = SimpleNamespace(start=lambda data, background, scope: {
        "id": "ace1", "status": "complete", "file": str(master), "midi": ""})
    plugin._ace_ready = lambda: None
    sent = []
    plugin._send = lambda path: sent.append(path) or "отправлено"
    result = plugin.music_ace("generate", caption="Warm synthwave", keyscale="A minor")
    assert "ACE complete: ace1" in result and "отправлено" in result
    assert sent == [tmp_path / "song.mp3"]


def test_stems_are_four_real_wav_files_and_restore_chat(tmp_path: Path) -> None:
    from modules.studio.music.panel import PanelMixin

    engine, models, _service, _transport = generator(tmp_path)
    source = engine.start({"caption": "Synthwave"}, background=False)
    job = engine.separate_stems(source["id"], background=False)
    assert job["stem_status"] == "complete" and len(job["stems"]) == 4
    assert all(Path(row["path"]).read_bytes().startswith(b"RIFF") for row in job["stems"])
    assert models.calls == ["chat-stop", "chat-start:chat-default", "chat-stop", "chat-start:chat-default"]
    panel = PanelMixin()
    panel.home = tmp_path
    got = panel.file_bytes(f"stems/{source['id']}/vocals.wav")
    assert got and got[1] == "audio/wav"


def test_demucs_uses_source_stem_for_output_folder(tmp_path: Path, monkeypatch) -> None:
    import subprocess

    from modules.studio.music.stems import StemSeparator

    master = tmp_path / "source.flac"
    master.write_bytes(b"fLaC")

    def run(args, **kwargs):
        folder = Path(args[args.index("-o") + 1]) / "htdemucs" / "source"
        folder.mkdir(parents=True)
        for name in ("vocals", "drums", "bass", "other"):
            (folder / f"{name}.wav").write_bytes(b"RIFF")
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr("modules.studio.music.stems.subprocess.run", run)
    rows = StemSeparator(tmp_path, logging.getLogger("test.stems"), binary=Path(sys.executable)).separate("ace" + "1" * 20, master)
    assert len(rows) == 4 and all(Path(row["path"]).is_file() for row in rows)
    assert all("/ace" + "1" * 20 + "/" in row["url"] for row in rows)


def test_midi_transcribes_missing_score_and_uses_install_timeout(tmp_path: Path, monkeypatch) -> None:
    import subprocess

    engine, _models, _service, transport = generator(tmp_path)
    source = engine.start({"caption": "Synthwave", "abc": False}, background=False)
    assert not source["score"]
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        Path(args[-1]).write_bytes(SCORE_MIDI)
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr("modules.studio.music.ace.subprocess.run", run)
    job = engine.export_midi(source["id"])
    assert job["score"].startswith("X:1")
    score_call = next(call for call in transport.calls if call[1].endswith("/score"))
    assert score_call[2] == {"install": True}
    assert 1800 in transport.timeouts
    assert calls


def test_midi_falls_back_to_cpu_transcription_on_cuda_oom(tmp_path: Path, monkeypatch) -> None:
    engine, _models, _service, transport = generator(tmp_path)
    source = engine.start({"caption": "Synthwave", "abc": False}, background=False)
    original = transport.call

    def call(method, path, body=None, **kwargs):
        if method == "POST" and path.endswith("/score"):
            from modules.studio.music.ace import AceError
            raise AceError("ACE HTTP 502: CUDA out of memory")
        return original(method, path, body, **kwargs)

    transport.call = call

    def cpu(_self, audio, out):
        assert audio == Path(source["file"])
        out.mkdir(parents=True, exist_ok=True)
        midi = out / "transcription.mid"
        midi.write_bytes(CPU_MIDI)
        return {"abc": "X:1\nK:Am\nCDEF|", "seconds": 30.0, "midi": str(midi)}

    monkeypatch.setattr("modules.studio.music.cover.CoverSetup.transcribe_cpu", cpu)
    job = engine.export_midi(source["id"])
    assert Path(job["midi"]).read_bytes() == CPU_MIDI
    assert job["score"].startswith("X:1")


@pytest.mark.parametrize("action", ["score", "midi", "cover"])
def test_transcription_uses_selected_profile(tmp_path: Path, monkeypatch, action) -> None:
    from modules.studio.music.ace import AceError
    from modules.studio.music.cover import CoverSetup

    home = tmp_path / "selected"
    monkeypatch.setenv("ELY_HOME", str(tmp_path / "other"))
    monkeypatch.delenv("ELY_SHEETSAGE2", raising=False)
    engine, _, _, transport = generator(home)
    source = engine.start({"caption": "Synthwave", "abc": False}, background=False)
    transport.cover_ready = False
    seen = []

    def intercept(setup):
        seen.append(setup.folder)
        raise AceError("stopped before installation")

    monkeypatch.setattr(CoverSetup, "_install", intercept)
    if action == "score":
        with pytest.raises(AceError, match="stopped before installation"):
            engine.export_midi(source["id"])
    elif action == "midi":
        engine._run_midi(source["id"], audio=True)
    else:
        engine.cover(source["id"], "Jazz", options={"from_audio": True}, background=False)
    assert seen == [home / "engines/sheetsage2"]


def test_cover_setup_is_registered_before_transcription(tmp_path: Path, monkeypatch) -> None:
    import subprocess

    engine, _models, _service, transport = generator(tmp_path)
    source = engine.start({"caption": "Synthwave", "abc": False}, background=False)
    transport.cover_ready = False
    folder = tmp_path / "cover-engine"
    (folder / "SheetSage2").mkdir(parents=True)
    (folder / "SheetSage2" / "infer.py").write_text("")
    (folder / "MERT-v2-FullSong").mkdir()
    (folder / "MERT-v2-FullSong" / "weights.safetensors").write_bytes(b"weights")
    interpreter(folder / ".venv").parent.mkdir(parents=True)
    interpreter(folder / ".venv").write_text("")
    (folder / ".venv" / ".elysium-ready").touch()
    monkeypatch.setenv("ELY_SHEETSAGE2", str(folder))
    monkeypatch.setattr("modules.studio.music.cover.shutil.which", lambda _: None)

    def run(args, **kwargs):
        Path(args[-1]).write_bytes(SCORE_MIDI)
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr("modules.studio.music.ace.subprocess.run", run)
    job = engine.export_midi(source["id"])
    assert job["score"].startswith("X:1")
    setup = next(call for call in transport.calls if call[1] == "/api/cover/setup")
    assert setup[2] == {"folder": str(folder)}


def test_cover_uses_current_form_options(tmp_path: Path) -> None:
    engine, _models, _service, transport = generator(tmp_path)
    source = engine.start({"caption": "Original", "duration": 30}, background=False)
    job = engine.cover(source["id"], "Dark jazz", options={
        "lyrics": "[Chorus]\nНовый текст", "bpm": 140, "keyscale": "D minor",
        "timesignature": 3, "steps": 32, "redo": 16, "sampler": "euler16"}, background=False)
    assert job["status"] == "complete"
    request = next(body for method, path, body in transport.calls
                   if method == "POST" and path == "/api/sessions" and body.get("score"))
    assert request["lyrics"] == "[Chorus]\nНовый текст" and request["bpm"] == 140
    assert request["keyscale"] == "D minor" and request["timesignature"] == 3
    assert request["steps"] == 32 and request["redo"] == 16
    assert request["sampler"] == "euler16"


def test_uploaded_reference_becomes_cover_with_transcribed_score(tmp_path: Path) -> None:
    engine, _models, service, transport = generator(tmp_path)
    reference = tmp_path / "reference.flac"
    reference.write_bytes(b"fLaC")
    uploaded = engine.upload(reference, background=False)
    assert uploaded["session"] == "c" * 32 and uploaded["file"] == str(reference)
    job = engine.cover(uploaded["id"], "String quartet, gentle waltz", background=False)
    assert job["status"] == "complete" and job["source"] == uploaded["id"]
    request = next(body for method, path, body in transport.calls
                   if method == "POST" and path == "/api/sessions" and body.get("score"))
    assert request["caption"] == "String quartet, gentle waltz"
    assert request["score"].startswith("X:1") and request["duration"] == 30.0
    assert service.calls == ["ace-start", "ace-stop", "ace-start", "ace-stop"]


def test_prompt_helper_returns_ace_caption_and_lyrics(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from modules.studio.music.panel import PanelMixin

    class LLM:
        def chat_json(self, messages, schema, **kwargs):
            assert "ACE-Music Flash" in messages[0]["content"]
            assert "40–90" in messages[-1]["content"]
            return {"caption": "Warm synthwave, analog pads, gentle drums",
                    "lyrics": "[Chorus]\nМы снова здесь\nМы снова здесь"}

    panel = PanelMixin()
    panel.app = SimpleNamespace(llm=LLM())
    got = panel._p_ace_prompt({"kind": "caption", "caption": "тёплый синтвейв",
                               "lyrics": "[Chorus]\nМы снова здесь"})
    assert got["caption"].startswith("Warm synthwave")
    assert got["lyrics"] == "[Chorus]\nМы снова здесь"


def test_prompt_helper_accepts_wish_and_new_mode(tmp_path: Path) -> None:
    from types import SimpleNamespace

    from modules.studio.music.panel import PanelMixin

    class LLM:
        def chat_json(self, messages, schema, **kwargs):
            text = messages[-1]["content"]
            if "Режим: новый вариант" in text:
                assert "больше аналогового баса" in text
                assert "новый" in text
            return {"caption": "Analog synthwave, deep bass", "lyrics": ""}

    panel = PanelMixin()
    panel.app = SimpleNamespace(llm=LLM())
    got = panel._p_ace_prompt({"kind": "caption", "mode": "new",
                               "ask": "больше аналогового баса"})
    assert got["caption"].startswith("Analog synthwave")
    got = panel._p_ace_prompt({"kind": "lyrics", "caption": "исходный стиль",
                               "ask": "новый куплет"})
    assert got["caption"] == "исходный стиль"


def test_failure_still_frees_ace_and_restores_chat(tmp_path: Path) -> None:
    engine, models, service, _transport = generator(tmp_path, failed=True)
    job = engine.start({"caption": "Ambient", "duration": 10}, background=False)
    assert job["status"] == "failed"
    assert "модель сломалась" in job["error"]
    assert service.calls == ["ace-start", "ace-stop"]
    assert models.calls == ["chat-stop", "chat-start:chat-default"]


def test_generated_mp3_is_served_from_music_folder(tmp_path: Path) -> None:
    from modules.studio.music.panel import PanelMixin

    folder = tmp_path / "music" / "generations"
    folder.mkdir(parents=True)
    (folder / "ace00000000000000000000.mp3").write_bytes(b"ID3-test-song")
    panel = PanelMixin()
    panel.home = tmp_path
    assert panel.file_bytes("ace00000000000000000000.mp3") == (b"ID3-test-song", "audio/mpeg")
    assert panel.file_bytes("../ace00000000000000000000.mp3") is None


def test_generation_input_is_bounded(tmp_path: Path) -> None:
    engine, _models, _service, _transport = generator(tmp_path)
    assert engine.request({"caption": "Ambient"})["abc"] is False
    with pytest.raises(ValueError, match="описание"):
        engine.start({"caption": " "})
    with pytest.raises(ValueError, match="4096"):
        engine.start({"caption": "x" * 4097})
    with pytest.raises(ValueError, match="600"):
        engine.start({"caption": "Ambient", "duration": 601})
    with pytest.raises(ValueError, match="redo"):
        engine.start({"caption": "Ambient", "redo": 2})
    with pytest.raises(ValueError, match="CFG scale"):
        engine.start({"caption": "Ambient", "cfg_scale": 2.0})


def test_generation_leaves_unmanaged_chat_running(tmp_path: Path) -> None:
    engine, models, service, _ = generator(tmp_path)
    models.local_controls = lambda: False
    job = engine.start({"caption": "Ambient", "duration": 30}, background=False)
    assert job["status"] == "complete"
    assert models.calls == []
    assert service.calls == ["ace-start", "ace-stop"]


@pytest.mark.parametrize("fault", ["no-output", "empty", "partial", "exit", "timeout", "cpu"])
def test_failed_midi_export_preserves_previous_file_and_can_retry(tmp_path, monkeypatch, fault):
    import subprocess

    from modules.studio.music.ace import AceError

    engine, _, service, _ = generator(tmp_path)
    song = engine.start({"caption": "Harbour", "abc": fault != "cpu"}, background=False)
    ident = song["id"]
    existing = engine.folder / f"{ident}.mid"
    existing.write_bytes(CPU_MIDI)
    original = Path(song["file"]).read_bytes()
    baseline = set(engine.folder.iterdir())
    if fault == "cpu":
        partial = tmp_path / "partial.mid"
        partial.write_bytes(b"MThd")
        monkeypatch.setattr(engine, "_transcribe", lambda *_: {"midi": str(partial), "abc": "X:1"})

    def fail(args, **kwargs):
        if fault != "no-output":
            Path(args[-1]).write_bytes(b"" if fault == "empty" else b"MThd")
        if fault == "timeout":
            raise subprocess.TimeoutExpired(args, 1)
        return subprocess.CompletedProcess(args, int(fault == "exit"), "", "failed")

    monkeypatch.setattr("modules.studio.music.ace.subprocess.run", fail)
    with pytest.raises((AceError, subprocess.TimeoutExpired)):
        engine.export_midi(ident)
    assert existing.read_bytes() == CPU_MIDI
    assert set(engine.folder.iterdir()) == baseline
    assert Path(song["file"]).read_bytes() == original
    assert not engine.get(ident).get("midi")
    assert engine.get(ident).get("score") == song.get("score")
    assert service.calls[-1] == "ace-stop"

    def succeed(args, **kwargs):
        assert existing.read_bytes() == CPU_MIDI
        Path(args[-1]).write_bytes(SCORE_MIDI)
        return subprocess.CompletedProcess(args, 0)

    if fault == "cpu":
        partial.write_bytes(SCORE_MIDI)
    monkeypatch.setattr("modules.studio.music.ace.subprocess.run", succeed)
    result = engine.export_midi(ident)
    assert Path(result["midi"]) == existing
    assert existing.read_bytes() == SCORE_MIDI
    restarted = generator(tmp_path)[0]
    assert restarted.export_midi(ident)["midi"] == str(existing)
    assert set(engine.folder.iterdir()) == baseline


def test_unreadable_cached_score_is_not_returned_as_a_success(tmp_path, monkeypatch):
    import subprocess

    engine, _, _, _ = generator(tmp_path)
    song = engine.start({"caption": "Dawn", "abc": True}, background=False)
    ident = song["id"]
    existing = engine.folder / f"{ident}.mid"
    existing.write_bytes(b"MThd")
    engine._update(ident, midi=str(existing))

    def succeed(args, **kwargs):
        Path(args[-1]).write_bytes(SCORE_MIDI)
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr("modules.studio.music.ace.subprocess.run", succeed)
    engine.export_midi(ident)
    assert existing.read_bytes() == SCORE_MIDI
