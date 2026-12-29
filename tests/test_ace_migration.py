"""Run the offline conversion against isolated profile copies and reopen the Mini App."""

import base64
import json
import subprocess
import sys
from contextlib import closing

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.core.file_lock import acquire
from ely.core.scope import reset_scope, set_scope

TRACK = "ace" + "b" * 20


def record(folder, ident=TRACK, scope="tg:72", **options):
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / f"{ident}.flac"
    file.write_bytes(b"master")
    file.with_suffix(".mp3").write_bytes(b"preview")
    job = {
        "id": ident,
        "scope": scope,
        "file": str(file),
        "status": "complete",
        "caption": "Paper birds",
        "created": 1,
    }
    job.update(options)
    file.with_suffix(".json").write_text(json.dumps(job), encoding="utf-8")
    return file.with_suffix(".json")


def run(profile, *args, chat="72"):
    return subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "tools/migrate_ace.py",
            "--profile",
            str(profile),
            "--chat-id",
            chat,
            *args,
        ],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )


def test_old_library_can_be_previewed_transferred_and_restored(tmp_path, monkeypatch):
    cfg = prepare(tmp_path, monkeypatch, "telegram music local_web")
    folder = tmp_path / "music" / "generations"
    meta = record(folder)
    original = meta.read_bytes()
    other = record(folder, "ace" + "c" * 20, "tg:73")
    topic = record(folder, "ace" + "d" * 20, "tg:72#t2")

    def library(expected):
        with closing(App(cfg)) as app:
            panel = app.registry.channels["local_web"]
            auth = {"role": "guest", "owner": False, "user": {"id": 72}}

            def api(action):
                return panel.telegram_call(
                    "POST", "music", auth, {"action": action, "id": TRACK}
                )

            code, items = api("list")
            assert code == 200 and [j["id"] for j in items["tracks"]] == (
                [TRACK] if expected else []
            )
            code, data = api("play")
            assert code == (200 if expected else 403)
            if expected:
                assert base64.b64decode(data["audio"]) == b"preview"
                token = set_scope("telegram:72")
                try:
                    jobs = json.loads(
                        app.registry.plugins["music"].instance.music_ace("list")
                    )
                    assert [x["id"] for x in jobs] == [TRACK]
                finally:
                    reset_scope(token)
            auth["user"]["id"] = 73
            assert api("play")[0] == 403

    library(False)
    preview = run(tmp_path)
    assert preview.returncode == 0 and TRACK in preview.stdout
    assert other.stem not in preview.stdout and topic.stem not in preview.stdout
    assert meta.read_bytes() == original
    applied = run(tmp_path, "--apply", TRACK)
    assert applied.returncode == 0, applied.stderr
    assert json.loads(meta.read_bytes()) == dict(
        json.loads(original), scope="telegram:72"
    )
    assert json.loads(other.read_bytes())["scope"] == "tg:73"
    assert json.loads(topic.read_bytes())["scope"] == "tg:72#t2"
    library(True)
    assert run(tmp_path, "--restore", TRACK).returncode == 0
    assert meta.read_bytes() == original
    library(False)


@pytest.mark.parametrize(
    "change",
    [
        "other",
        "incomplete",
        "link",
        "directory",
        "lock",
        "conflict",
        "wrong_id",
        "reference",
        "running",
    ],
)
def test_migration_refuses_ambiguous_or_changed_files(tmp_path, change):
    folder = tmp_path / "music" / "generations"
    meta = record(folder)
    data = json.loads(meta.read_bytes())
    if change == "lock":
        with (tmp_path / "clients.lock").open("a") as lock:
            acquire(lock)
            assert run(tmp_path, "--apply", TRACK).returncode != 0
            assert data == json.loads(meta.read_bytes())
            return
    if change == "conflict":
        assert run(tmp_path, "--apply", TRACK).returncode == 0
        changed = dict(json.loads(meta.read_bytes()), caption="Edit")
        meta.write_text(json.dumps(changed))
        assert run(tmp_path, "--restore", TRACK).returncode != 0
        assert json.loads(meta.read_bytes()) == changed
        return
    if change == "other":
        data["scope"] = "tg:73"
    elif change == "link":
        outside = tmp_path / "outside"
        meta.rename(outside)
        meta.symlink_to(outside)
    elif change == "directory":
        folder.rename(tmp_path / "elsewhere")
        folder.symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    elif change == "wrong_id":
        data["id"] = "ace" + "e" * 20
    elif change == "reference":
        data["operation"] = "upload"
    elif change == "running":
        data["stem_status"] = "running"
    else:
        data["status"] = "queued"
    meta.write_text(json.dumps(data))
    assert run(tmp_path, "--apply", TRACK).returncode != 0
    assert json.loads(meta.read_bytes()) == data


def test_reopened_library_streams_decodable_audio(tmp_path, monkeypatch):
    import shutil

    executable = shutil.which("ffmpeg")
    if not executable:
        pytest.skip("Audio roundtrip requires ffmpeg")
    cfg = prepare(tmp_path, monkeypatch, "music local_web telegram")
    path = record(tmp_path / "music" / "generations")
    master, preview = path.with_suffix(".flac"), path.with_suffix(".mp3")
    cmd = [executable, "-v", "error", "-nostdin", "-y"]
    subprocess.run(
        [
            *cmd,
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=523:duration=0.4",
            str(master),
            str(preview),
        ],
        check=True,
        timeout=15,
    )
    audio = (master.read_bytes(), preview.read_bytes())
    assert run(tmp_path, "--apply", TRACK).returncode == 0
    with closing(App(cfg)) as app:
        web = app.registry.channels["local_web"]
        code, result = web.telegram_call(
            "POST", "music", {"user": {"id": 72}}, {"action": "play", "id": TRACK}
        )
        assert code == 200
        streamed = base64.b64decode(result["audio"], validate=True)
        assert audio == (master.read_bytes(), streamed)
        pcm = subprocess.run(
            [*cmd, "-i", "pipe:0", "-f", "s16le", "pipe:1"],
            input=streamed,
            capture_output=True,
            check=True,
            timeout=15,
        )
        assert len(pcm.stdout) > 24000 and any(pcm.stdout)


def test_soft_playback_after_migration_keeps_originals_private(tmp_path, monkeypatch):
    import shutil

    executable = shutil.which("ffmpeg")
    if not executable:
        pytest.skip("Soft preview requires ffmpeg")
    cfg = prepare(tmp_path, monkeypatch, "music local_web telegram")
    meta = record(tmp_path / "music" / "generations")
    master, preview = meta.with_suffix(".flac"), meta.with_suffix(".mp3")
    soft = meta.with_suffix(".soft.mp3")
    cmd = [executable, "-v", "error", "-nostdin", "-y"]
    subprocess.run(
        [
            *cmd,
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=8000:duration=1:sample_rate=48000",
            str(master),
            str(preview),
        ],
        check=True,
        timeout=15,
    )
    originals = (master.read_bytes(), preview.read_bytes())

    def play(user):
        return web.telegram_call(
            "POST",
            "music",
            {"user": {"id": user}},
            {"action": "play", "id": TRACK, "soft": True},
        )

    with closing(App(cfg)) as app:
        web = app.registry.channels["local_web"]
        assert play(72)[0] == 403
        assert not soft.exists()
    assert run(tmp_path, "--apply", TRACK).returncode == 0
    with closing(App(cfg)) as app:
        web = app.registry.channels["local_web"]
        assert play(73)[0] == 403
        assert not soft.exists()
        status, audio = play(72)
        assert status == 200
        stream = base64.b64decode(audio["audio"], validate=True)
        assert len(stream) > 30000 and stream == soft.read_bytes()
        assert stream != originals[1]
        assert play(73)[0] == 403
        pcm = subprocess.run(
            [*cmd, "-i", "pipe:0", "-f", "s16le", "pipe:1"],
            input=stream,
            capture_output=True,
            check=True,
            timeout=15,
        ).stdout
        assert len(pcm) >= 96000 and any(pcm)
    assert originals == (master.read_bytes(), preview.read_bytes())
