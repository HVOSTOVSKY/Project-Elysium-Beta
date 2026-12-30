"""Keep a score's key and freeze references across editing, history and relocation."""

import json
import os
import subprocess
import wave

import pytest

from modules.studio.music.panel import PanelMixin
from modules.studio.music.piece import Piece, Shelf, Track

NAME = "песня-ch0-123.wav"
LOCAL = f"cache/freeze/{NAME}"


@pytest.fixture
def panel(tmp_path):
    view = PanelMixin()
    view.home = tmp_path
    view.shelf = Shelf(tmp_path)
    view.shelf.save(Piece("песня", "Песня", key="F#m", tracks=[Track("Lead")]), expect=0)
    return view


def save(view, data):
    return view.panel_action({"action": "save", "piece": data, "expect": data["updated"]})


def test_save_unfreeze_restore_and_reject_stale_draft(panel):
    shelf = panel.shelf
    data = shelf.load("песня").to_json()
    assert "key_lock" not in data and "frozen" not in data["tracks"][0]
    data["key_lock"] = True
    data["tracks"][0]["frozen"] = {"path": f"/old/Библиотека/{LOCAL}", "beats": 12.5}
    data["patterns"] = [{"id": 1, "beats": 4, "notes": [
        {"track": 0, "start": 0, "dur": 1, "pitch": 61, "vel": 72},
    ]}]
    data["clips"] = [{"pattern": 1, "start": 0, "lane": 0}]
    assert save(panel, data)["saved"]
    on_disk = json.loads(shelf.path("песня").read_text(encoding="utf-8"))
    frozen = {"path": LOCAL, "beats": 12.5}
    assert on_disk["tracks"][0]["frozen"] == frozen
    assert on_disk["key_lock"] is True
    loaded = Shelf(panel.home).load("песня")
    assert loaded.song().to_json()["tracks"][0]["frozen"] == frozen
    assert loaded.song().tracks[0].notes[0].pitch == 61
    live = loaded.to_json()
    live["key_lock"] = False
    del live["tracks"][0]["frozen"]
    assert save(panel, live)["saved"]
    clean = shelf.load("песня").to_json()
    assert clean["key_lock"] is False and "frozen" not in clean["tracks"][0]
    assert save(panel, data)["conflict"]
    assert panel.panel_action({"action": "history", "id": "песня", "version": 1})["restored"]
    recovered = shelf.load("песня").to_json()
    assert recovered["key_lock"] is True and recovered["key"] == "F#m"
    assert recovered["tracks"][0]["frozen"] == frozen
    assert recovered["patterns"] == data["patterns"] and recovered["clips"] == data["clips"]


def test_legacy_editor_and_abc_do_not_unlock_an_unchanged_key(panel):
    piece = panel.shelf.load("песня").to_json()
    piece["key_lock"] = True
    piece["tracks"][0]["frozen"] = {"path": LOCAL, "beats": 8}
    assert save(panel, piece)["saved"]
    old_client = panel.shelf.load("песня").to_json()
    old_client.pop("key_lock", None)
    assert save(panel, old_client)["saved"]
    loaded = panel.shelf.load("песня")
    assert loaded.to_json().get("key_lock") is True
    panel.panel_action({"action": "abc", "id": "песня", "abc": "X:1\nK:F#m\nCDEF|",
                        "expect": loaded.updated})
    after = panel.shelf.load("песня").to_json()
    assert after["key_lock"] is True and after["key"] == "F#m"
    assert after["tracks"] and all("frozen" not in track for track in after["tracks"])


@pytest.mark.parametrize("path", [LOCAL, f"/old/music/{LOCAL}", "D:\\Audio\\cache\\freeze\\" + NAME])
def test_portable_reference_does_not_depend_on_wav_being_mounted(path):
    frozen = {"path": path, "beats": 8, "other": "/old/private"}
    doc = {"id": "demo", "tracks": [{"name": "Lead", "frozen": frozen}]}
    out = Piece.from_json(doc).to_json()
    assert out["tracks"][0]["frozen"] == {"path": LOCAL, "beats": 8}
    assert frozen["path"] == path


@pytest.mark.parametrize("bad", [
    None, [], "anything", {}, {"path": 123, "beats": 1},
    *({"path": LOCAL, "beats": value} for value in
      [0, -1, True, "4", float("inf"), float("nan"), 10**400]),
    *({"path": path, "beats": 4} for path in
      ["../" + LOCAL, "/old/../" + LOCAL, "/tmp/" + NAME, "cache/freeze/../" + NAME,
       "cache/freeze/demo.wav", "cache/freeze/a-ch1-2.wav.exe", "cache/freeze/a-chx-123.wav"]),
])
def test_invalid_metadata_does_not_disable_notes_or_lock_the_key(bad):
    doc = {"id": "demo", "key_lock": "false", "tracks": [{"name": "Lead", "frozen": bad}]}
    out = Piece.from_json(doc).to_json()
    assert "key_lock" not in out and "frozen" not in out["tracks"][0]


def test_desktop_reads_only_active_cache_and_falls_back_to_live_notes(tmp_path, monkeypatch):
    binary = os.environ.get("ELYSIUM_TEST_DAW_BINARY")
    if not binary:
        pytest.skip("Set ELYSIUM_TEST_DAW_BINARY for desktop renders")
    monkeypatch.delenv("ELY_MUSIC_ROOT", raising=False)
    song = {
        "id": "песня", "tempo": 120, "tracks": [{"name": "Lead", "instrument": "синт"}],
        "patterns": [{"id": 1, "beats": 4, "notes": [
            {"track": 0, "start": 0, "dur": 1, "pitch": 60, "vel": 100},
        ]}],
        "clips": [{"pattern": 1, "start": 0, "lane": 0}],
    }

    def render(home, ref):
        out = home / "bounce.wav"
        out.unlink(missing_ok=True)
        track = song["tracks"][0]
        if ref is None:
            track.pop("frozen", None)
        else:
            track["frozen"] = {"path": str(ref), "beats": 2}
        subprocess.run(
            [binary, "--render-daw", str(out)], check=True, timeout=30,
            input=json.dumps(song).encode(), capture_output=True,
            env=dict(os.environ, ELY_HOME=str(home), XDG_RUNTIME_DIR=str(home)),
        )
        return out.read_bytes()

    old, new = tmp_path / "А", tmp_path / "Б"
    for root, period in [(old, 120), (new, 60)]:
        path = root / "music" / LOCAL
        path.parent.mkdir(parents=True)
        with wave.open(str(path), "wb") as wav:
            wav.setparams((1, 2, 48000, 0, "NONE", ""))
            wav.writeframes((b"\x00\x20" * period + b"\x00\xe0" * period) * (24000 // period))
    first = render(old, old / "music" / LOCAL)
    second = render(new, new / "music" / LOCAL)
    live = render(new, None)
    assert len({first, second, live}) == 3
    assert render(new, old / "music" / LOCAL) == render(new, LOCAL) == second
    target = new / "music" / LOCAL
    target.unlink()
    assert render(new, old / "music" / LOCAL) == live
    target.write_bytes(b"damaged")
    assert render(new, LOCAL) == live
    if os.name == "posix":
        target.unlink()
        target.symlink_to(old / "music" / LOCAL)
        assert render(new, LOCAL) == live
