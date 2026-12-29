"""Check VST3 discovery against the desktop's platform and bundle conventions."""

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from ely.studio import runtime
from modules.studio.music.vst import VstRack


def test_windows_profile_and_interpreter(tmp_path, monkeypatch):
    common = tmp_path / "Common Files"
    local = tmp_path / "Данные 音"
    monkeypatch.setenv("CommonProgramFiles", str(common))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(runtime, "os", SimpleNamespace(name="nt"))
    rack = VstRack(tmp_path)
    assert rack.python == tmp_path / "venvs/daw/Scripts/python.exe"
    assert rack.roots == [tmp_path / "music/vst", common / "VST3", local / "Programs/Common/VST3"]
    assert not rack.ready()


def test_windows_missing_folders_do_not_search_current_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("CommonProgramFiles", "relative")
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert VstRack(tmp_path).roots == [tmp_path / "music/vst"]


def test_mac_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    assert VstRack(tmp_path).roots == [
        tmp_path / "music/vst",
        Path.home() / "Library/Audio/Plug-Ins/VST3",
        Path("/Library/Audio/Plug-Ins/VST3"),
    ]


def test_linux_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert VstRack(tmp_path).roots == [
        tmp_path / "music/vst", Path.home() / ".vst3", Path("/usr/lib/vst3"), Path("/usr/local/lib/vst3")
    ]


def test_interpreter_must_be_an_executable_file(tmp_path):
    rack = VstRack(tmp_path)
    rack.python.mkdir(parents=True)
    assert not rack.ready()
    rack.python.rmdir()
    rack.python.touch()
    if os.name != "nt":
        rack.python.chmod(0o600)
        assert not rack.ready()
    rack.python.chmod(0o755)
    assert rack.ready()


def test_plugin_bundle_is_one_instrument(tmp_path):
    rack = VstRack(tmp_path)
    rack.roots = [tmp_path]
    bundle = tmp_path / "Maker" / "Lead.vst3"
    content = bundle / "Contents" / "x86_64-win"
    content.mkdir(parents=True)
    (content / "Processor.vst3").touch()
    assert rack.plugins() == {"Lead": bundle}


def test_user_library_and_mixed_case_suffix(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.delenv("CommonProgramFiles", raising=False)
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    local = tmp_path / "music/vst"
    local.mkdir(parents=True)
    extra = tmp_path / "音"
    extra.mkdir()
    (tmp_path / "music/vst-folders.json").write_text(json.dumps([str(extra)]), encoding="utf-8")
    (extra / "Bass.VsT3").touch()
    (extra / "Lead.vst3").touch()
    (local / "Lead.vst3").touch()
    rack = VstRack(tmp_path)
    assert rack.plugins() == {"Bass": extra / "Bass.VsT3", "Lead": local / "Lead.vst3"}
    assert rack.find("BASS") == ("Bass", extra / "Bass.VsT3")
    with pytest.raises(ValueError):
        rack.find("Unknown")
