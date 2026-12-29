"""Game journal drafts must stay in the selected desktop profile."""

import io
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from gamesmith import elysium, suggest


def installed(tmp_path, monkeypatch):
    module = tmp_path / "plugins/gamesmith/app/gamesmith/elysium.py"
    module.parent.mkdir(parents=True)
    module.touch()
    (tmp_path / "run.py").touch()
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/elysium-desktop").touch(mode=0o700)
    monkeypatch.setattr(elysium, "__file__", str(module))
    monkeypatch.setenv("GAMESMITH_HOME", str(tmp_path / "gamesmith"))
    monkeypatch.setenv("GAMESMITH_ELYSIUM_HOME", str(tmp_path))
    monkeypatch.setenv("ELY_HOME", str(tmp_path))
    monkeypatch.setattr(elysium, "_deliver_draft", Mock(side_effect=AssertionError("global socket")))
    monkeypatch.setattr(elysium, "_desktop", Mock(side_effect=AssertionError("global executable")))


def test_profile_launcher_is_private(tmp_path, monkeypatch):
    installed(tmp_path, monkeypatch)
    monkeypatch.setenv("GAMESMITH_HINT_KEY", "test")
    monkeypatch.setenv("ELY_WORKSTATION_KEY", "test")
    pipe = Mock()
    pipe.__enter__ = Mock(return_value=pipe)
    pipe.__exit__ = Mock(return_value=False)
    proc = Mock(stdin=pipe)
    proc.wait.return_value = 0
    start = Mock(return_value=proc)
    monkeypatch.setattr(elysium.subprocess, "Popen", start)
    elysium.open_draft("Я здесь 🌳")
    assert start.call_args.args[0] == [sys.executable, "-I", "-B", str(tmp_path / "run.py"), "gamesmith", "draft"]
    env = start.call_args.kwargs["env"]
    assert "GAMESMITH_HINT_KEY" not in env and "ELY_WORKSTATION_KEY" not in env
    pipe.write.assert_called_once_with("Я здесь 🌳".encode())


@pytest.mark.parametrize("case", ["no-client", "no-launcher", "other-profile", "missing-env"])
def test_profile_cannot_fall_back_to_global(tmp_path, monkeypatch, case):
    installed(tmp_path, monkeypatch)
    if case == "no-client":
        (tmp_path / "bin/elysium-desktop").unlink()
    elif case == "no-launcher":
        (tmp_path / "run.py").unlink()
    elif case == "other-profile":
        monkeypatch.setenv("ELY_HOME", str(tmp_path / "other"))
    else:
        monkeypatch.delenv("GAMESMITH_ELYSIUM_HOME")
    with pytest.raises(RuntimeError):
        elysium.open_draft("Private")


def test_failed_launch_requires_explicit_copy(qt_app, monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    from gamesmith import journal

    monkeypatch.setattr(journal.K, "run_task", Mock(side_effect=RuntimeError("Unavailable")))
    clip = qt_app.clipboard()
    clip.setText("Existing")
    panel = journal.GameJournal({"name": "City", "root": "/city"}, None)
    panel.input.setPlainText("Test note")
    panel.draft(True)
    assert clip.text() == "Existing"
    assert panel.input.toPlainText() == "Test note"
    panel.copy_button.click()
    assert "Test note" in clip.text()
    panel.input.clear()
    panel.close()


@pytest.mark.parametrize("raw", [b" ", b"x" * 16385, b"\xff"])
def test_invalid_draft_rejected_before_start(monkeypatch, raw):
    from plugins.gamesmith import cli

    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(raw)))
    assert cli.main(["draft"]) == 1


@pytest.mark.parametrize("lang,title,hint,minutes,calm,action,reason", [
    ("ru", "Игровой журнал", "без спойлеров", "2 мин", "спокойное", "драйв", "запускал"),
    ("en", "Game journal", "spoiler", "2 min", "calm story", "action", "played"),
    ("ja", "ゲーム日誌", "ネタバレ", "2分", "のんびり", "アクション", "未プレイ"),
    ("zh", "游戏日志", "剧透", "2分", "轻松", "动作", "玩过"),
])
def test_local_journal_language(qt_app, monkeypatch, lang, title, hint, minutes, calm, action, reason):
    pytest.importorskip("PySide6.QtWidgets")
    from gamesmith import journal

    monkeypatch.setenv("GAMESMITH_LOCALE", lang)
    games = [dict(name="A", engine="unity", root="/one"), dict(name="B", engine="renpy", root="/two")]
    panel = journal.GameJournal(games[0], None)
    assert panel.windowTitle() == title
    history = [dict(state="ended", duration_seconds=121)]
    draft = elysium.discussion(games[0], [{"text": "Ω"}], history, hints=True)
    assert hint in draft and minutes in draft and "Ω" in draft
    quiet = suggest.suggest(games, [], [], mood=calm)[0]
    assert quiet["name"] == "B" and reason in quiet["why"]
    assert suggest.suggest(games[::-1], [], [], mood=action)[0]["name"] == "A"
    panel.close()


def test_failed_session_and_rejected_draft_keep_error_code(tmp_path, monkeypatch):
    from gamesmith import sessions

    installed(tmp_path, monkeypatch)
    monkeypatch.setenv("GAMESMITH_LOCALE", "en")
    assert "exit code 17" in sessions.describe(dict(state="ended", exit_code=17))
    proc = Mock(stdin=io.BytesIO())
    proc.wait.return_value = 3
    monkeypatch.setattr(elysium.subprocess, "Popen", Mock(return_value=proc))
    with pytest.raises(RuntimeError, match="code 3"):
        elysium.open_draft("Test")


@pytest.mark.skipif(sys.platform != "linux", reason="Linux workstation fixture")
def test_draft_in_installed_profile(tmp_path):
    import os
    import subprocess

    import install

    home = tmp_path / "Journal 家"
    steam = tmp_path / "Steam"
    runtime = steam / "steamapps/common/Proton/proton"
    runtime.parent.mkdir(parents=True)
    runtime.touch(mode=0o700)
    (steam / "steam.sh").touch()
    client = tmp_path / "workstation"
    client.write_text("""#!/usr/bin/env python3
import os, socket, sys
from pathlib import Path
assert sys.argv[1:] == ["--chat-draft-stdin"]
assert os.environ["ELY_WORKSTATION_KEY"]
assert os.environ["ELY_LOCALE"] == "ja"
with socket.create_connection(("127.0.0.1", int(os.environ["ELY_WORKSTATION_PORT"])), timeout=3):
    pass
home = Path(os.environ["ELY_HOME"])
assert home == Path(__file__).resolve().parents[1]
(home / "received").write_bytes(sys.stdin.buffer.read())
""", encoding="utf8")
    client.chmod(0o700)
    assert install.main([
        "--home", str(home), "--yes", "--locale", "ja", "--model", "fixture",
        "--modules", "gamesmith,workstation,local_web,desktop_control",
        "--channels", "workstation", "--workstation-binary", str(client),
        "--steam", str(steam),
    ]) == 0
    text = "Прогресс 🌳\n新しいメモ".encode()
    result = subprocess.run(
        [sys.executable, "-I", "-B", str(home / "run.py"), "gamesmith", "draft"],
        env=dict(os.environ, HOME=str(tmp_path), ELY_HOME=str(tmp_path / "other")),
        input=text, cwd=tmp_path, capture_output=True, timeout=30, check=True,
    )
    assert (home / "received").read_bytes() == text
    assert text not in result.stdout + result.stderr
