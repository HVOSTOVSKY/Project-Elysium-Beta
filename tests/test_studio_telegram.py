"""Deliver real studio outputs through an installed channel and a local Telegram double."""

from contextlib import closing
from unittest.mock import Mock

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.core.scope import reset_scope, reset_session, set_scope, set_session

OWNER = "telegram:72"


@pytest.fixture
def studio(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram memory music tts comfyui")
    cfg.telegram.admin_chats = ["72", "73"]
    cfg.telegram.attachments = True
    cfg.raw_sections["tts"] = {"engine": "zonos"}
    cfg.comfyui = {"output_dir": str(tmp_path / "engines" / "ComfyUI" / "output")}
    with closing(App(cfg)) as app:
        tg = app.registry.channels["telegram"]
        tg.bot.upload = Mock(return_value={"message_id": 101})
        scope = set_scope(OWNER)
        session = set_session("song")
        try:
            yield app, tg
        finally:
            reset_session(session)
            reset_scope(scope)


def test_owner_can_receive_midi_and_audio(studio):
    app, tg = studio
    music = app.registry.plugins["music"].instance
    music.music_new("Cadence", abc="C2 E2 G2 c2 |")
    midi = music.music_midi("export", send=True)
    assert "отправлено в чат" in midi
    method, recipient, _, path, _ = tg.bot.upload.call_args.args
    assert (method, recipient) == ("sendDocument", 72)
    assert path.read_bytes().startswith(b"MThd")
    assert "отправлено в чат" in music.music_listen(send=True, engine="синт")
    method, recipient, _, path, _ = tg.bot.upload.call_args.args
    assert recipient == 72 and path.stat().st_size > 100
    assert method == ("sendAudio" if path.suffix == ".mp3" else "sendDocument")
    assert tg.bot.upload.call_count == 2


def test_speech_and_comfyui_return_only_the_selected_outputs(studio, monkeypatch):
    app, tg = studio
    speech = app.registry.plugins["tts"].instance
    path = speech.out / "say-demo.ogg"
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(b"speech")
    monkeypatch.setattr(speech, "speak_reply", lambda *args, **kw: path)
    assert "голосовое отправлено" in speech.say_aloud("Hello", send=True)
    assert tg.bot.upload.call_args.args[:2] == ("sendVoice", 72)
    comfy = app.registry.plugins["comfyui"].instance
    image = comfy.output_dir / "scene" / "draft.png"
    image.parent.mkdir(parents=True, exist_ok=True)
    image.write_bytes(b"picture")
    paths = comfy._images_of(
        {"outputs": {"1": {"images": [{"subfolder": "scene", "filename": image.name}]}}}
    )
    result = {}
    comfy._deliver_async(paths, OWNER, result)
    assert result["delivered"] == 1
    assert tg.bot.upload.call_args.args[:2] == ("sendPhoto", 72)


def test_source_scope_and_extension_are_required_for_studio_outputs(studio, tmp_path):
    app, tg = studio
    for source, filename in [
        ("music", "music/renders/preview.wav"),
        ("music", "music/generations/clip.mp3"),
        ("music", "music/generations/phrase.mid"),
        ("tts", "media/tts/say-phrase.ogg"),
    ]:
        file = tmp_path / filename
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(filename.encode())

        def emit(scope, kind, path=file):
            return app.bus.emit(
                "media.ready",
                scope=scope,
                source=kind,
                paths=[str(path)],
                hook_timeout=5,
            ).get("receipts")

        for invalid in ("desktop:imagine", "telegram:73", "telegram:bad", ""):
            assert not emit(invalid, source)
        assert not emit(OWNER, "unrelated")
        private = file.with_suffix(".json")
        private.write_text("{}")
        assert not emit(OWNER, source, private)
        assert emit(OWNER, source) == [
            {"scope": OWNER, "recipient": 72, "path": str(file)}
        ]
        assert not emit(OWNER, source)
    assert tg.bot.upload.call_count == 4


def test_ace_tool_uses_the_same_private_library_as_the_mini_app(studio, monkeypatch):
    import json

    app, tg = studio
    music = app.registry.plugins["music"].instance
    for ident, scope in (
        ("mine", OWNER),
        ("other", "telegram:73"),
        ("unscoped", ""),
        ("legacy", "tg:72"),
    ):
        music.ace.jobs[ident] = {
            "id": ident,
            "scope": scope,
            "status": "complete",
            "file": ident + ".flac",
        }
    assert [j["id"] for j in json.loads(music.music_ace("list"))] == ["mine"]
    for job in ("other", "unscoped", "legacy"):
        for action in ("status", "midi", "cover", "retake", "stems"):
            with pytest.raises(ValueError, match="Трек недоступен"):
                music.music_ace(action, job_id=job)
    start = Mock(return_value={"id": "queue", "status": "queued"})
    monkeypatch.setattr(music.ace, "start", start)
    music.music_ace("generate", caption="piano")
    assert start.call_args.kwargs["scope"] == OWNER
    token = set_scope("tg:72")
    try:
        assert [j["id"] for j in json.loads(music.music_ace("list"))] == ["legacy"]
    finally:
        reset_scope(token)
    tg.bot.upload.assert_not_called()


def test_background_render_keeps_origin_and_session(studio, monkeypatch, tmp_path):
    from ely.core.scope import current_session
    from ely.core.work import input_context
    from ely.kernel.turnctx import get_turn_id, reset_turn_id, set_turn_id

    app, tg = studio
    comfy = app.registry.plugins["comfyui"].instance
    image = comfy.output_dir / "scene.png"
    image.parent.mkdir(parents=True, exist_ok=True)
    image.write_bytes(b"picture")
    workflow = tmp_path / "graph.json"
    workflow.write_text("{}")
    monkeypatch.setattr(comfy, "workflow_path", workflow)
    monkeypatch.setattr(comfy, "_probe", lambda: "online")
    monkeypatch.setattr(comfy, "_models", lambda: None)
    monkeypatch.setattr(comfy, "_load_workflow", lambda: {})
    monkeypatch.setattr(comfy, "validate", lambda nodes: [])
    monkeypatch.setattr(comfy, "_progress", lambda *_: None)
    monkeypatch.setattr(comfy, "_inject", lambda *_: {})
    monkeypatch.setattr(comfy, "_post", lambda *a, **kw: {"prompt_id": "scene"})
    monkeypatch.setattr(
        comfy, "_get",
        lambda *a, **kw: {"scene": {"outputs": {"saved": {"images": [
            {"type": "output", "filename": image.name}
        ]}}}},
    )
    monkeypatch.setattr(f"{type(comfy).__module__}.POLL_INTERVAL", 0)
    calls = []
    app.bus.on(
        "media.ready",
        lambda ev: calls.append((current_session(), get_turn_id())),
        priority=2,
    )
    token = set_turn_id("setup")
    try:
        with input_context("web", job_id="private-panel"):
            result = comfy._imagine_locked("landscape", "", 11, "1:1")
    finally:
        reset_turn_id(token)
    assert str(image) in result
    tg.bot.upload.assert_not_called()
    assert calls == [("song", "setup")]


def test_learning_tracks_only_the_active_turn_and_all_attachments(studio, tmp_path):
    app, tg = studio
    learning = app.registry.plugins["memory"].instance.learning
    folder = tmp_path / "exports"
    folder.mkdir(exist_ok=True)
    files = [folder / f"{n}.json" for n in range(5)]
    for n, file in enumerate(files):
        file.write_text(str(n))
    app.bus.emit(
        "turn.start",
        scope=OWNER,
        session="song",
        role="admin",
        turn_id="live",
        text="export",
        hook_timeout=5,
    )

    def deliver(tid):
        return app.bus.emit(
            "media.ready",
            paths=list(map(str, files)),
            scope=OWNER,
            source="test",
            session="song",
            turn_id=tid,
            hook_timeout=5,
        )

    deliver("old")
    assert not learning.pending(OWNER)
    tg.forget_media(72)
    event = deliver("live")
    assert event.get("delivered") == 5
    rows = learning.pending(OWNER)
    assert {r["turn_id"] for r in rows} == {"live"}
    assert [r["status"] for r in rows if r["kind"] == "delivery"] == ["validated"]


def test_confirmation_precedes_learning_even_when_upload_is_slow(
    studio, tmp_path, monkeypatch
):
    import time

    from ely.kernel import bus

    app, tg = studio
    folder = tmp_path / "exports"
    folder.mkdir(exist_ok=True)
    path = folder / "report.json"
    path.write_text('{"done":true}')
    learning = app.registry.plugins["memory"].instance.learning
    app.bus.emit(
        "turn.start",
        scope=OWNER,
        session="song",
        role="admin",
        turn_id="live",
        text="export",
        hook_timeout=5,
    )

    def slow(*a, **kw):
        time.sleep(0.08)
        return {"message_id": 123}

    tg.bot.upload.side_effect = slow
    monkeypatch.setattr(bus, "HOOKS_BUDGET", 0.03)
    event = app.bus.emit(
        "media.ready", scope=OWNER, paths=[str(path)], turn_id="live", hook_timeout=0.02
    )
    assert event.get("receipts") == [
        {"scope": OWNER, "recipient": 72, "path": str(path)}
    ]
    assert {r["kind"]: r["status"] for r in learning.pending(OWNER)} == {
        "delivery": "validated",
        "artifact": "validated",
    }


def test_album_and_auto_delivery_share_one_receipt(studio, tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from ely.core.scope import reset_role, set_role

    _, tg = studio
    folder = tmp_path / "exports"
    folder.mkdir(exist_ok=True)
    paths = [folder / f"{n}.png" for n in range(2)]
    for p in paths:
        p.write_bytes(p.name.encode())

    started = Event()
    uploading = Event()
    allow_finish = Event()

    def album(*args):
        uploading.set()
        assert allow_finish.wait(5)

    def manual():
        token = set_role("admin")
        try:
            return tg.send_media_group("\n".join(map(str, paths)))
        finally:
            reset_role(token)

    def automatic():
        started.set()
        tg.on_media_ready({"scope": OWNER, "paths": [str(paths[0])]})

    monkeypatch.setattr(tg.bot, "media_group", album)
    with ThreadPoolExecutor(2) as pool:
        sent = pool.submit(manual)
        try:
            assert uploading.wait(3)
            auto = pool.submit(automatic)
            assert started.wait(3)
            from concurrent.futures import wait

            wait([auto], timeout=0.15)
        finally:
            allow_finish.set()
        assert sent.result() == "OK"
        auto.result()
    tg.bot.upload.assert_not_called()


def test_batch_stops_when_owner_changes(studio, tmp_path):
    _, tg = studio
    folder = tmp_path / "exports"
    folder.mkdir(exist_ok=True)
    paths = [folder / f"{n}.png" for n in range(2)]
    for p in paths:
        p.write_bytes(p.name.encode())

    def transfer(*args):
        tg.tg.admin_chats = ["73", "72"]
        return {"message_id": 101}

    tg.bot.upload.side_effect = transfer
    event = {"scope": OWNER, "paths": list(map(str, paths))}
    tg.on_media_ready(event)
    assert event["delivered"] == 1
    assert tg.bot.upload.call_count == 1


def test_delivery_proof_requires_exact_recipient_and_thread(studio, tmp_path):
    from plugins.memory.learning_checks import delivery_check

    path = tmp_path / "clip"
    scope = "telegram:1#t6"

    def check(recipient, topic=scope, target=scope):
        receipt = {"scope": topic, "recipient": recipient, "path": path}
        return delivery_check(target, [path], [receipt])[0]

    assert check(True, "telegram:1", "telegram:1") == "failed"
    assert check(1) == "validated"
    assert check(1, "telegram:1#t7") == "failed"
    assert check(1, "telegram:1") == "failed"
    assert check(1, target="telegram:1#t0") == "inconclusive"


def test_topic_gets_receipt_only_for_matching_upload(studio, tmp_path):
    _, tg = studio
    folder = tmp_path / "exports"
    folder.mkdir(exist_ok=True)
    path = folder / "poster.png"
    path.write_bytes(b"picture")
    tg.bot.upload.return_value = {"message_id": 12, "message_thread_id": 42}
    event = {"scope": OWNER + "#t42", "paths": [str(path)]}
    tg.on_media_ready(event)
    assert tg.bot.upload.call_args.kwargs == {"thread": 42}
    assert event["receipts"] == [
        {"scope": OWNER + "#t42", "recipient": 72, "path": str(path)}
    ]
