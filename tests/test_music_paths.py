"""Exercise the selected profile and explicit engine locations without running a model."""

from pathlib import Path

import pytest

from modules.studio.music import cover, stems


def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("ELY_HOME", str(tmp_path / "other"))
    return tmp_path / "Эвтерпа 日本語"


@pytest.mark.parametrize("source", ["profile", "setting", "argument"])
def test_demucs_in_selected_profile(tmp_path, monkeypatch, source):
    profile = home(tmp_path, monkeypatch)
    monkeypatch.setattr(stems.shutil, "which", lambda _: None)
    monkeypatch.delenv("ELY_DEMUCS", raising=False)
    program = profile / "engines/demucs/bin/demucs"
    if source != "profile":
        program = profile / "custom/bin/demucs"
        monkeypatch.setenv("ELY_DEMUCS", "~/" + program.relative_to(tmp_path).as_posix())
    program.parent.mkdir(parents=True)
    program.touch(mode=0o700)
    binary = None
    if source == "argument":
        monkeypatch.setenv("ELY_DEMUCS", "~/absent")
        binary = Path("~") / program.relative_to(tmp_path)
    engine = stems.StemSeparator(profile, None, binary=binary)
    assert engine.binary == program
    assert engine.available()


def test_sheet_runner_and_assets_under_home(tmp_path, monkeypatch):
    profile = home(tmp_path, monkeypatch)
    engine = profile / "SheetSage2"
    script = profile / "ACE/runner.py"
    script.parent.mkdir(parents=True)
    script.touch()
    song = tmp_path / "source.wav"
    song.touch()
    monkeypatch.setenv("ELY_SHEETSAGE2", "~/" + engine.relative_to(tmp_path).as_posix())
    monkeypatch.setenv("ELY_ACEMUSIC_RUNNER", "~/" + script.relative_to(tmp_path).as_posix())
    setup = cover.CoverSetup()
    result = tmp_path / "result"

    def run(argv, env):
        assert argv[1] == str(script)
        assert argv[argv.index("--root") + 1] == str(engine)
        assert env["CUDA_VISIBLE_DEVICES"] == ""
        (result / "ace-result.json").write_text('{"abc":"C"}', encoding="utf-8")

    monkeypatch.setattr(setup, "_run", run)
    assert setup.transcribe_cpu(song, result)["abc"] == "C"
