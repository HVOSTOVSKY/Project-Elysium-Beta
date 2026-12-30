"""Screen reading and disk usage belong to the selected profile."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from modules.integrations.desktop import senses


@pytest.mark.parametrize("call", ["ocr", "ocr_words"])
def test_each_reader_uses_its_own_language_data(tmp_path, monkeypatch, call):
    other = tmp_path / "Other"
    active = tmp_path / "Локальный профиль"
    monkeypatch.setenv("ELY_HOME", str(other))
    calls = []

    def capture(args):
        calls.append(args)
        return ""

    reader = senses.Senses(home=active, run=capture)
    image = tmp_path / "screen.png"
    local = active / "engines" / "tessdata"
    remote = other / "engines" / "tessdata"
    local.mkdir(parents=True)
    remote.mkdir(parents=True)
    getattr(reader, call)(image)
    assert calls[-1][3:5] == ["--tessdata-dir", str(local)]
    getattr(senses.Senses(run=capture), call)(image)
    assert calls[-1][3:5] == ["--tessdata-dir", str(remote)]
    local.rmdir()
    getattr(reader, call)(image)
    assert "--tessdata-dir" not in calls[-1]


@pytest.mark.skipif(not Path("/proc/loadavg").is_file(), reason="Linux status reader")
def test_disk_status_tracks_home_instead_of_import_environment(tmp_path, monkeypatch):
    selected = tmp_path / "Архив 事業"
    reader = senses.Senses(home=selected, run=lambda args: "")
    monkeypatch.setattr(reader, "resource_usage", lambda: {})
    visits = []

    def usage(folder):
        visits.append(Path(folder))
        return SimpleNamespace(total=10 * 2**30, used=8 * 2**30, free=2 * 2**30)

    monkeypatch.setattr(senses.shutil, "disk_usage", usage)
    assert reader.pc()["disks"] == {str(selected): {"used_pct": 80, "free_gb": 2}}
    assert visits == [selected]


def test_locate_without_a_system_tsv_preset(tmp_path):
    data = tmp_path / "engines/tessdata"
    data.mkdir(parents=True)
    for lang in ("eng", "rus"):
        (data / f"{lang}.traineddata").touch()

    def run(args):
        assert args[args.index("--tessdata-dir") + 1] == str(data)
        if ("-c", "tessedit_create_tsv=1") not in zip(args, args[1:], strict=False):
            return "Открыть\n"
        return ("level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\t"
                "left\ttop\twidth\theight\tconf\ttext\n"
                "5\t1\t1\t1\t1\t1\t300\t220\t80\t30\t95\tОткрыть\n")

    reader = senses.Senses(run=run, home=tmp_path)
    assert reader.locate(tmp_path / "screen.png", "Открыть") == (340, 235)
