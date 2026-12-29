"""Test the genre library, its API and bit depth for imported WAV files."""
import wave
from concurrent.futures import ThreadPoolExecutor

import pytest

from modules.studio.music.factory_samples import PACK
from modules.studio.music.panel import PanelMixin
from modules.studio.music.samples import Library


def test_factory_pack_is_installed_once_and_lists_valid_samples(tmp_path):
    class Panel(PanelMixin):
        library = Library(tmp_path)

    panel = Panel()
    library = panel.library
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: panel.panel_action({"action": "sample_library"}), range(2)))
    assert results == [{"ready": True}, {"ready": True}]
    waveforms = [row for row in library.tree() if row["path"].startswith(PACK + "/")]
    assert len(waveforms) == 50
    folders = {row["folder"].split("/")[1] for row in waveforms}
    assert folders == {"Чиптюн", "Бростеп и риддим", "Металлстеп", "Нейрофанк", "Хаус и техно"}
    for item in waveforms:
        data, rate = library.load(item["path"])
        assert rate == 44_100
        assert data.shape[1] == 2
        assert 0.15 < float(abs(data).max()) < 0.9
        if "Лупы" in item["folder"]:
            bpm = int(item["name"].split()[-2])
            assert len(data) == round(8 * 60 * rate / bpm)
    sample = library.resolve(waveforms[0]["path"])
    stamp = sample.stat().st_mtime_ns
    library.ensure_resources()
    assert sample.stat().st_mtime_ns == stamp


def test_library_handles_unsigned_pcm_and_ignores_links_outside_root(tmp_path):
    library = Library(tmp_path)
    library.root.mkdir(parents=True)
    path = library.root / "short.wav"
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 1, 8000, 3, "NONE", "not compressed"))
        output.writeframes(bytes([0, 128, 255]))
    audio, _ = library.load(path.name)
    assert list(audio[:, 0]) == [-1.0, 0.0, 127 / 128]
    sibling = library.root.with_name("samples-extra")
    sibling.mkdir()
    foreign = sibling / path.name
    foreign.write_bytes(path.read_bytes())
    (library.root / "link.wav").symlink_to(foreign)
    with pytest.raises(ValueError):
        library.resolve("link.wav")
    with pytest.raises(ValueError):
        library.resolve("../samples-extra/short.wav")
    assert "link.wav" not in {row["path"] for row in library.tree()}
