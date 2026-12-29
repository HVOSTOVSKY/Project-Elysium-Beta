"""Check environments without Linux-specific modules or graphics."""

import io
import os
import runpy
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from gamesmith import elysium, paths, procwatch, runners, sysprobe


def test_session_without_user_id(monkeypatch):
    monkeypatch.delattr(os, "getuid", raising=False)
    monkeypatch.setenv("GAMESMITH_TEST", "session")
    assert runners.session_env()["GAMESMITH_TEST"] == "session"
    assert sysprobe.running_names() == set()


def test_missing_procfs_does_not_prevent_launch(monkeypatch):
    monkeypatch.delattr(os, "getuid", raising=False)
    module = runpy.run_path(procwatch.__file__)
    assert module["snapshot"]([{"root": "/games/demo"}]) == {}


def test_empty_game_list_does_not_scan_processes(monkeypatch):
    monkeypatch.setattr(os, "listdir", Mock(side_effect=AssertionError("лишний обход")))
    assert procwatch.snapshot([]) == {}


@pytest.mark.parametrize("name", ["managed_mods", "steam_companion"])
def test_optional_services_import_without_fcntl(monkeypatch, name):
    monkeypatch.setitem(sys.modules, "fcntl", None)
    runpy.run_path(str(Path(paths.PKG_DIR) / (name + ".py")))


def test_second_sync_is_skipped_and_other_account_available():
    from gamesmith.steam_companion import _lock

    with _lock("76561197960265729", sync=True) as first:
        with _lock("76561197960265729", sync=True) as second:
            with _lock("76561197960265730", sync=True) as other:
                assert first and not second and other


def test_draft_without_peer_verification_uses_child_only(monkeypatch):
    monkeypatch.delattr(elysium.socket, "SO_PEERCRED", raising=False)
    monkeypatch.setattr(elysium.socket, "socket", Mock(side_effect=AssertionError("непроверенный IPC")))
    monkeypatch.setattr(elysium, "_desktop", lambda: "desktop")
    proc = Mock(stdin=io.BytesIO())
    proc.wait.return_value = 0
    start = Mock(return_value=proc)
    monkeypatch.setattr(elysium.subprocess, "Popen", start)
    elysium.open_draft("Проверка")
    assert start.call_args.args[0] == ["desktop", "--chat-draft-stdin"]
    assert proc.stdin.closed
