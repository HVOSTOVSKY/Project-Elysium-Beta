"""Check factory bank consistency across Faust, the native synth and the server."""
import re
from pathlib import Path

INSTRUMENTS = Path(__file__).resolve().parents[2] / "modules/studio/music"

DEVICES = ("sirin", "sylph", "nyx", "pixel", "razlom", "udar", "kislota", "ansambl")


def test_no_factory_banks_left_on_the_server():

    assert not list(INSTRUMENTS.glob("*.presets.json"))


def test_razlom_has_independent_oscillators_and_cross_modulation():
    program = (INSTRUMENTS / "razlom.dsp").read_text()
    for control in ("a_pos", "b_pos", "b_semi", "b_lvl", "a_pm", "a_ring", "morph_lfo"):
        assert re.search(rf'hslider\("{control}\[', program), control


def test_eliza_sees_honestly_that_there_are_no_factory_presets(tmp_path):
    from modules.studio.music.faust import Instruments
    from modules.studio.music.plugin import MusicPlugin

    music = MusicPlugin()
    music.ely = Instruments(tmp_path)
    assert "пресетов нет" in music.music_instrument("presets", instrument="razlom")


def test_validate_forge_and_export_faust_recipes(tmp_path):
    import json
    import subprocess
    import sys

    script = Path(__file__).resolve().parents[2] / "desktop/tools/native_bank.py"
    cmd = [sys.executable, str(script), "--export-faust", str(tmp_path)]
    check = subprocess.run(cmd, check=True, cwd=tmp_path, capture_output=True)
    assert b"Forge" in check.stdout
    recipes = sorted(tmp_path.glob("*.presets.json"))
    assert len(recipes) == 8
    for path in recipes:
        assert json.loads(path.read_text(encoding="utf8"))
    before = recipes[0].read_bytes()
    subprocess.run(cmd, check=True, cwd=tmp_path, capture_output=True)
    assert recipes[0].read_bytes() == before
    denied = subprocess.run([*cmd[:-1], str(script.parents[2] / "modules/studio/music")],
                            capture_output=True, cwd=tmp_path)
    assert denied.returncode != 0 and "Faust" in denied.stderr.decode("utf8")


def test_bank_export_uses_the_tree_with_the_instruments(tmp_path):
    import shutil
    import subprocess
    import sys

    tools = tmp_path / "desktop/tools"
    tools.mkdir(parents=True)
    desktop = INSTRUMENTS.parents[2] / "desktop"
    for path in (desktop / "tools").glob("native_bank*.py"):
        shutil.copyfile(path, tools / path.name)
    flux = Path("app/src/daw/forge/flux")
    shutil.copytree(desktop / flux, tools.parent / flux)
    library = tmp_path / "modules/studio/music"
    library.mkdir(parents=True)
    (library / "sirin.dsp").write_text("incomplete tree", encoding="utf-8")
    shutil.copyfile(INSTRUMENTS / "ely.lib", library / "ely.lib")
    instruments = tmp_path / "plugins/music/instruments"
    instruments.mkdir(parents=True)
    for name in ("ely.lib", *(f"{key}.dsp" for key in DEVICES)):
        shutil.copyfile(INSTRUMENTS / name, instruments / name)
    args = [sys.executable, str(tools / "native_bank.py"), "--export-faust"]
    out = tmp_path / "recipes"
    subprocess.run([*args, str(out)], check=True, cwd=tools, capture_output=True)
    assert {p.name for p in out.iterdir()} == {f"{key}.presets.json" for key in DEVICES}
    for source in (instruments, library, tools.parent / flux):
        result = subprocess.run([*args, str(source / "exports")], cwd=tools, capture_output=True)
        assert result.returncode != 0 and b"Faust" in result.stderr
        assert not (source / "exports").exists()


def test_soundfont_timeout_uses_synth_and_keeps_partial_wav_private(tmp_path, monkeypatch):
    import logging
    import subprocess

    from modules.studio.music.piece import Note, Piece, Track
    from modules.studio.music.plugin import MusicPlugin

    def stall(args, **kw):
        Path(args[args.index("-F") + 1]).write_bytes(b"partial")
        raise subprocess.TimeoutExpired(args, kw["timeout"])

    music = MusicPlugin()
    music.library = music.vst = None
    music.log = logging.getLogger("test")
    music.soundfont = lambda _: tmp_path / "GeneralUser.sf2"
    monkeypatch.setattr(subprocess, "run", stall)
    piece = Piece("dawn", "Заря", tracks=[Track("Тема", notes=[Note(60, 0, 1)])])
    audio, engine = music._render_legacy(piece, "", tmp_path / "preview.wav", "now")
    assert engine == "встроенный синт" and abs(audio).max() > 0
    assert not list(tmp_path.iterdir())


def test_soundfont_rejects_a_truncated_stream_after_successful_exit(tmp_path, monkeypatch):
    import subprocess
    import wave

    from modules.studio.music.piece import Note, Piece, Track
    from modules.studio.music.soundfont import render_bank

    def render(args, **kw):
        assert kw["env"]["SDL_AUDIODRIVER"] == "dummy"
        assert kw["env"]["ALSA_CONFIG_PATH"] == "/dev/null"
        path = Path(args[args.index("-F") + 1])
        with wave.open(str(path), "wb") as stream:
            stream.setparams((2, 2, 44100, 0, "NONE", ""))
            stream.writeframes(b"\0\x40\0\xc0" * 44100)
        if truncate:
            path.write_bytes(path.read_bytes()[:-4])

    monkeypatch.setattr(subprocess, "run", render)
    piece = Piece("dawn", "Заря", tracks=[Track("Тема", notes=[Note(60, 0, 1)])])
    bank = tmp_path / "bank.sf2"
    truncate = True
    assert render_bank(piece, bank, tmp_path) is None
    truncate = False
    assert render_bank(piece, bank, tmp_path).shape == (44100, 2)
    assert not list(tmp_path.iterdir())
