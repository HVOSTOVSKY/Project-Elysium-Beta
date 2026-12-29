"""Keep studio JSON independent of the desktop locale and third-party log output."""

import json
import os
import subprocess
import sys
import threading
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

from modules.studio.music import native, vst
from modules.studio.music.piece import ELY, Note, Piece, Track


@pytest.mark.parametrize("operation", ["render", "catalog"])
def test_desktop_protocol_with_ascii_locale(tmp_path, operation):
    binary = os.environ.get("ELYSIUM_TEST_DAW_BINARY")
    if not binary:
        pytest.skip("Set ELYSIUM_TEST_DAW_BINARY for the desktop integration tests")
    env = dict(os.environ, LC_ALL="C", PYTHONCOERCECLOCALE="0", PYTHONUTF8="0",
               PYTHONPATH=os.pathsep.join(sys.path), ELY_HOME=str(tmp_path))
    result = subprocess.run(
        [sys.executable, "-X", "utf8=0", __file__, operation, str(Path(binary).resolve())],
        cwd=tmp_path, env=env, capture_output=True, timeout=320,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", "replace")
    if operation == "render":
        with wave.open(str(tmp_path / "song.wav")) as audio:
            assert audio.getnchannels() == 2
            assert audio.getframerate() == 48000
            assert any(audio.readframes(audio.getnframes()))
    else:
        catalog = json.loads((tmp_path / "catalog.json").read_bytes())
        assert catalog["sirin"] and catalog["razlom"] and catalog["orfey"]


@pytest.fixture
def host(tmp_path, monkeypatch):
    script = tmp_path / "host.py"
    monkeypatch.setattr(vst, "HOST", script)
    rack = vst.VstRack(tmp_path)
    rack.python = Path(sys.executable)

    def call(code):
        script.write_text("import sys, json, os\n" + code, encoding="utf-8")
        return rack.call({"op": "params", "query": "Срез 音"}, timeout=10)

    return call


def test_vst_text_is_independent_of_console(host, monkeypatch):
    monkeypatch.setenv("PYTHONIOENCODING", "ascii:strict")
    got = host('print(json.dumps({"ok": True, "name": json.load(sys.stdin)["query"]}, ensure_ascii=False))')
    assert got["name"] == "Срез 音"
    assert os.environ["PYTHONIOENCODING"] == "ascii:strict"


@pytest.mark.parametrize("stream", [1, 2])
def test_vst_ignores_non_utf8_diagnostics(host, stream):
    got = host(f"os.write({stream}, b'plugin: \\xff\\n')\n" + 'print(\'{"ok":true,"params":[2]}\')')
    assert got["params"] == [2]


def test_vst_preserves_json_line_separator(host):
    name = "Громкость\u2028音\u0085dB"
    answer = json.dumps({"ok": True, "name": name}, ensure_ascii=False).encode("utf-8")
    assert host(f"os.write(1, {answer!r})")["name"] == name


def test_vst_reports_host_exit_even_with_damaged_stderr(host):
    with pytest.raises(ValueError, match="19.*fatal"):
        host("os.write(2, b'fatal: \\xff')\nprint('{\"ok\":true}')\nsys.exit(19)")


def test_vst_does_not_repair_invalid_response(host):
    with pytest.raises(ValueError):
        host("""os.write(1, b'{"ok":true,"name":"\\xff"}')""")


def test_editor_receives_json_with_incompatible_console(tmp_path, monkeypatch):
    rack = vst.VstRack(tmp_path)
    rack.python = Path(sys.executable)
    plugin = tmp_path / "Свирель.vst3"
    monkeypatch.setattr(rack, "find", lambda name: (name, plugin))
    script = tmp_path / "editor.py"
    script.write_text(
        "import json, sys, pathlib\n"
        "task = json.load(sys.stdin)\n"
        "pathlib.Path(task['save']).write_text(task['plugin'], encoding='utf-8')\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(vst, "HOST", script)
    monkeypatch.setenv("PYTHONIOENCODING", "utf-16")
    finished = threading.Event()

    def finish(child):
        child.wait()
        finished.set()

    monkeypatch.setattr(vst, "_wait_editor", finish)
    rack.editor(SimpleNamespace(id="dawn"), SimpleNamespace(name="海", vst={"plugin": plugin.stem}))
    assert finished.wait(10)
    assert rack.state_path("dawn", "海").read_text(encoding="utf-8") == str(plugin)


if __name__ == "__main__":
    operation, program = sys.argv[1:]
    home = Path.cwd()
    if operation == "render":
        lead = Track("Мелодия 春", instrument=ELY, ely={"id": "sirin", "params": {}, "preset": ""},
                     notes=[Note(62, 0, 0.25)])
        native.render(Path(program), Piece("song", "Ночь 海", tracks=[lead]), home, home / "song.wav")
    else:
        data = native.forge_catalog(Path(program), home=home)
        (home / "catalog.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
