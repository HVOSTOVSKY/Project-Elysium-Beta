import sys

from gamesmith import sessions


def test_child_session_records_exit_and_duration(tmp_path):
    game = {"root": str(tmp_path), "name": "Test", "engine": "test", "run": "native"}
    log = tmp_path / "game.log"
    started = []
    sessions.run(game, [sys.executable, "-c", "raise SystemExit(3)"], {}, str(log),
                 lambda pid, note: started.append((pid, note)))
    row, = sessions.history()
    assert started[0][0] > 0
    assert row["name"] == "Test"
    assert row["exit_code"] == 3
    assert row["duration_seconds"] >= 0
    assert sessions.latest_log(game["root"]) == str(log)
    assert sessions.history(active=True) == []


def test_model_release_precedes_launch_and_lock_is_released(tmp_path, monkeypatch):
    from ely.core.heavy import try_lock

    monkeypatch.setenv("GAMESMITH_ELYSIUM_HOME", str(tmp_path))
    lock = tmp_path / "heavy.lock"
    lock.touch()
    calls = []
    def release():
        calls.append("model")
        with lock.open("r+") as fh:
            import pytest
            with pytest.raises(BlockingIOError):
                try_lock(fh)
        return "VRAM"
    monkeypatch.setenv('GAMESMITH_ELYSIUM_PORT', '8770')
    monkeypatch.setattr(sessions, "_release_model", release)
    game = {"root": str(tmp_path), "name": "Test", "engine": "test", "run": "native"}
    sessions.run(game, [sys.executable, "-c", "pass"], {}, str(tmp_path / "game.log"),
                 lambda pid, note: calls.append(note))
    assert calls == ["model", "VRAM"]
    with lock.open("r+") as fh:
        try_lock(fh)


def test_native_session_outlives_launcher(tmp_path):
    done = tmp_path / "done"
    worker = (
        "import pathlib, time; time.sleep(.35); "
        f"pathlib.Path({str(done)!r}).touch()"
    )
    launcher = "import subprocess; " + (
        f"subprocess.Popen({[sys.executable, '-c', worker]!r}, start_new_session=True)"
    )
    game = {"root": str(tmp_path), "name": "Detached", "engine": "test", "run": "native"}
    def started(pid, note):
        active, = sessions.history(active=True, query="DETACHED")
        assert active["state"] == "starting"
        assert active["name"] == "Detached"

    sessions.run(game, [sys.executable, "-c", launcher], {}, str(tmp_path / "game.log"),
                 started)
    assert done.exists()
    assert sessions.history()[0]["state"] == "ended"


def test_monitor_keeps_elysium_lease_and_links_real_session_to_note(tmp_path, monkeypatch):
    import json
    import threading
    import time
    from http.server import BaseHTTPRequestHandler, HTTPServer

    import pytest

    from ely.core.heavy import try_lock

    requests = []

    class Bridge(BaseHTTPRequestHandler):
        def do_POST(self):
            size = int(self.headers['Content-Length'])
            requests.append((self.path, json.loads(self.rfile.read(size))))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"ok":true,"result":"VRAM free"}')

    with HTTPServer(('127.0.0.1', 0), Bridge) as bridge:
        threading.Thread(target=bridge.handle_request, daemon=True).start()
        monkeypatch.setenv('GAMESMITH_ELYSIUM_HOME', str(tmp_path))
        monkeypatch.setenv('GAMESMITH_ELYSIUM_PORT', str(bridge.server_port))
        game = {'root': str(tmp_path), 'name': 'Fixture', 'run': 'native', 'engine': 'test'}
        done = tmp_path / 'exit'
        argv = [sys.executable, '-c',
                f'import time,pathlib; p=pathlib.Path({str(done)!r}); '
                'end=time.monotonic()+8\nwhile not p.exists() and time.monotonic()<end: time.sleep(.04)']
        try:
            _, note = sessions.launch(game, argv, {}, str(tmp_path / 'game.log'))
            assert note == 'VRAM free' and requests == [('/api/control', {'action': 'model_game_release'})]
            deadline = time.monotonic() + 3
            while sessions.history()[0]['state'] == 'starting' and time.monotonic() < deadline:
                time.sleep(.04)
            active, = sessions.history(active=True)
            sessions.add_note(game, 'Reached the marker')
            assert sessions.notes()[0]['session_id'] == active['id']
            with (tmp_path / 'heavy.lock').open('r+') as lock, pytest.raises(BlockingIOError):
                try_lock(lock)
        finally:
            done.touch()
        deadline = time.monotonic() + 5
        while sessions.history(active=True) and time.monotonic() < deadline:
            time.sleep(.04)
        assert sessions.history()[0]['state'] == 'ended'
        with (tmp_path / 'heavy.lock').open('r+') as lock:
            for _ in range(30):
                try:
                    try_lock(lock)
                    break
                except BlockingIOError:
                    time.sleep(.04)
            else:
                pytest.fail('Монитор не отпустил VRAM после выхода из игры')
