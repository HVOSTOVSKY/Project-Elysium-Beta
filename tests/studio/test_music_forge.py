"""Verify the shared Forge bank, Serum import and reloading."""

import json
import struct
import zlib

import pytest

from modules.studio.music.serum import convert


def test_forge_bank(tmp_path):
    from modules.studio.music import native
    from modules.studio.music.faust import Instruments

    params = [
        {
            "id": "tt_fm",
            "name": "FM",
            "min": 0,
            "max": 1,
            "default": 0.1,
            "group": "Growl",
            "menu": [],
            "unit": "",
        }
    ]
    registry = {
        "razlom": {
            "name": "Тартар",
            "params": params,
            "presets": {"Growl · Alloy": {"tt_fm": 0.3}},
        }
    }
    (tmp_path / "app").mkdir()
    (tmp_path / "app/BUILD.json").write_text('{"commit":"bb123456"}')
    bank = Instruments(tmp_path)
    assert hasattr(native, "forge_catalog")
    from modules.studio.music.forge_bank import ForgeBank

    forge = ForgeBank(bank.home, registry)
    assert forge.find("Тартар") == "razlom"
    assert forge.preset("razlom", "Alloy")[1] == {"tt_fm": 0.3}
    name = forge.save_preset("razlom", "My Bass", {"tt_fm": 0.8})
    assert json.loads(
        (tmp_path / "music/presets-forge/razlom/My Bass.json").read_text()
    ) == {"tt_fm": 0.8}
    assert forge.preset("razlom", name)[1] == {"tt_fm": 0.8}
    with pytest.raises(ValueError):
        forge.save_preset("razlom", "Oops", {"typo": 1})


def test_serum_s1():
    from modules.studio.music import panel

    assert hasattr(panel.PanelMixin, "_p_serum")
    block = bytearray(28232)
    struct.pack_into("<228f", block, 0x3460, *([0.5] * 228))
    struct.pack_into("<f", block, 0x3460 + 3 * 4, 0.625)
    payload = zlib.compress(block)
    header = struct.pack(
        ">4sI4sI4sII28sI",
        b"CcnK",
        len(payload) + 52,
        b"FPCh",
        1,
        b"XfsX",
        1,
        1,
        b"Bass",
        len(payload),
    )
    got = convert(header + payload)
    assert got["params"]["a_oct"] == 1 and got["params"]["a_pan"] == 0
    assert got["warnings"]
    for bad in (b"", header + payload[:-1], header.replace(b"XfsX", b"XXXX") + payload):
        with pytest.raises(ValueError):
            convert(bad)


def test_serum_s2():
    cbor2 = pytest.importorskip("cbor2")
    try:
        from compression import zstd
    except ImportError:
        zstd = pytest.importorskip("backports.zstd")

    from modules.studio.music import panel

    assert hasattr(panel.PanelMixin, "_p_serum")
    state = {
        "Oscillator0": {
            "plainParams": {"kParamOctave": -1, "kParamUnison": 4},
            "WTOsc0": {"plainParams": {"kParamTablePos": 256}},
        },
        "Env0": {"plainParams": {"kParamAttack": 0.15}},
        "VoiceFilter0": {"plainParams": {"kParamEnable": 1, "kParamReso": 30}},
    }
    blob = cbor2.dumps(state)
    file = (
        b"XferJson\0"
        + struct.pack("<Q", 2)
        + b"{}"
        + struct.pack("<II", len(blob), 2)
        + zstd.compress(blob)
    )
    params = convert(file)["params"]
    assert (params["a_oct"], params["a_uni"], params["a_pos"]) == (-1, 4, 1)
    assert params["e1_a"] == 0.15 and params["f1_res"] == 0.3
    with pytest.raises(ValueError):
        convert(file[:-2])


def test_forge_chat_and_panel_share_patch_and_reject_bad_menu(tmp_path, monkeypatch):
    from modules.studio.music import native
    from modules.studio.music.faust import Instruments
    from modules.studio.music.piece import Piece
    from modules.studio.music.plugin import MusicPlugin

    plugin = MusicPlugin()
    plugin.home = tmp_path
    plugin.ely = Instruments(tmp_path)
    p = Piece("test", "test")
    monkeypatch.setattr(plugin, "_load", lambda _: p)
    monkeypatch.setattr(plugin, "_save", lambda *_: None)
    monkeypatch.setattr(native, "installed", lambda _: tmp_path / "desktop")
    rows = [
        {
            "id": "tt_table",
            "name": "Table",
            "group": "Sound",
            "menu": [[0, "Growl"], [1, "Metal"]],
            "min": 0,
            "max": 1,
            "default": 0,
            "unit": "",
        },
        {
            "id": "tt_sweep",
            "name": "Wobble",
            "group": "Sound",
            "menu": [],
            "min": 0,
            "max": 1,
            "default": 0,
            "unit": "",
        },
    ]
    monkeypatch.setattr(
        native,
        "forge_catalog",
        lambda _, *, home: {
            "razlom": {
                "name": "Тартар",
                "params": rows,
                "presets": {"Pulse · Lead": {"tt_sweep": 0.4}},
            }
        },
    )
    call = plugin.music_instrument
    call("use", "test", "Bass", instrument="Тартар", preset="Lead")
    call("set", "test", "Bass", values="tt_table=Metal;tt_sweep=0.73")
    call("save", "test", "Bass", name="Wobble")
    library = plugin.panel_action({"action": "ely_presets", "id": "razlom"})["presets"]
    assert library["Мои · Wobble"] == {"tt_table": 1, "tt_sweep": 0.73}
    assert library["Pulse · Lead"] == {"tt_sweep": 0.4}
    call("preset", "test", "Bass", preset="Мои · Wobble")
    assert p.tracks[0].ely["params"] == library["Мои · Wobble"]
    with pytest.raises(ValueError):
        call("set", "test", "Bass", values="tt_table=0.5")
    with pytest.raises(ValueError):
        call("set", "test", "Bass", values="tt_sweep=nan")


def test_studio_templates_roundtrip(tmp_path):
    from modules.studio.music.forge_bank import ForgeBank
    from modules.studio.music.panel import PanelMixin
    from modules.studio.music.piece import Shelf

    studio = PanelMixin()
    studio.shelf = Shelf(tmp_path)
    studio._forge = ForgeBank(tmp_path, {})
    with pytest.raises(ValueError, match="шаблон"):
        studio._p_new({"template": "not-listed", "fl": True})
    assert not studio.shelf.list()
    from modules.studio.music.templates import CATALOG

    assert len(CATALOG) >= 12
    for slug, spec in CATALOG.items():
        for device, sound in spec["sounds"]:
            studio._forge.devices.setdefault(device, {"presets": {}})["presets"][
                sound
            ] = {"fx_out": -1}
        data = {"template": slug, "fl": True, "title": slug}
        piece = studio.shelf.load(studio._p_new(data)["id"])
        assert piece.tempo == spec["tempo"] and piece.bar_len * 4 == spec["steps"]
        assert (
            len(piece.tracks)
            == len(piece.mixer["inserts"])
            == len(piece.playlist["tracks"])
            == 4
        )
        assert all(
            t.insert == i + 1 and t.ely["params"]["fx_out"] == -1
            for i, t in enumerate(piece.tracks)
        )
        assert all(
            0 <= n["start"] < n["start"] + n["dur"] <= pat["beats"] + 1e-8
            and 0 < n["vel"] < 128
            and 0 < n["pitch"] < 128
            for pat in piece.patterns
            for n in pat["notes"]
        )
        assert {c["lane"] for c in piece.clips} == set(range(4))
        assert all(t.notes for t in piece.song().tracks)
        assert (
            max(c["start"] + piece.clip_beats(c) for c in piece.clips)
            == 8 * piece.bar_len
        )
        empty = studio.shelf.load(studio._p_new({**data, "parts_only": True})["id"])
        assert not empty.clips and not any(p["notes"] for p in empty.patterns)
        assert empty.tracks[1].ely == piece.tracks[1].ely
    old = studio.shelf.load(studio._p_new({"fl": True, "tempo": 101})["id"])
    assert old.tempo == 101 and old.tracks[0].instrument == "сэмплер"


def test_studio_midi_exchange(tmp_path):
    from modules.studio.music import midi
    from modules.studio.music.piece import DRUMS, ELY, Note, Piece, Track

    project = Piece("midi", "Clock", tempo=105)
    project.playlist = {
        "markers": [
            {"beat": 4, "tempo": 86, "meter": [6, 8]},
            {"beat": 7, "meter": [7, 8]},
            {"beat": 10.5, "tempo": 260},
        ]
    }
    project.tracks = [
        Track("kit", instrument=ELY, ely={"id": "udar"}, notes=[Note(38, 1, 0.2)])
    ] + [Track(str(i), instrument="бас", notes=[Note(43, i, 0.5)]) for i in range(18)]
    result = midi.read(midi.write(project, tmp_path / "probe.mid"))
    assert result.tracks[0].instrument == DRUMS
    assert [t.name for t in result.tracks] == [t.name for t in project.tracks]
    assert all(t.instrument == "бас" for t in result.tracks[1:])
    assert result.tempo == 105 and result.meter == (4, 4)
    assert [
        {k: v for k, v in mark.items() if k != "name"}
        for mark in result.playlist["markers"]
    ] == project.playlist["markers"]


def test_studio_native_template_audio(tmp_path):
    """Exercise the library, desktop renderer, WAV export and MIDI reimport together."""
    import os
    import sys
    import wave
    from array import array
    from pathlib import Path

    from modules.studio.music import midi, native, piece, templates
    from modules.studio.music.forge_bank import ForgeBank
    from modules.studio.music.panel import PanelMixin

    renderer = os.environ.get("ELYSIUM_TEST_DAW_BINARY")
    if not renderer:
        pytest.skip("Для проверки звука укажи ELYSIUM_TEST_DAW_BINARY")
    binary = Path(renderer).resolve(strict=True)
    studio = PanelMixin()
    studio.shelf = piece.Shelf(tmp_path)
    studio._forge = ForgeBank(tmp_path, native.forge_catalog(binary))
    for name in templates.CATALOG:
        data = studio._p_new({"template": name, "title": name, "fl": True})
        project = studio.shelf.load(data["id"])
        for track in project.tracks:
            assert 0 < track.ely["params"]["fx_color_mix"] <= 1, name
        path = tmp_path / (name + ".wav")
        native.render(binary, project, tmp_path, path)
        with wave.open(str(path)) as wav:
            assert (wav.getnchannels(), wav.getframerate(), wav.getsampwidth()) == (
                2,
                48000,
                2,
            )
            seconds = (project.bar_len * 8 + 2) * 60 / project.tempo
            assert abs(wav.getnframes() / 48000 - seconds) < 0.01, name
            samples = array("h", wav.readframes(wav.getnframes()))
        if sys.byteorder != "little":
            samples.byteswap()
        assert len(samples) == 2 * wav.getnframes(), name
        for side in (0, 1):
            assert 128 < max(map(abs, samples[side::2])) < 32767, name
        song = project.song()
        reread = midi.read(midi.write(song, path.with_suffix(".mid")))
        assert (reread.tempo, reread.meter) == (song.tempo, song.meter), name
        assert [len(t.notes) for t in reread.tracks] == [
            len(t.notes) for t in song.tracks
        ], name


def _s2_file(state):
    cbor2 = pytest.importorskip("cbor2")
    try:
        from compression import zstd
    except ImportError:
        zstd = pytest.importorskip("backports.zstd")

    blob = cbor2.dumps(state)
    return (
        b"XferJson\0"
        + struct.pack("<Q", 2)
        + b"{}"
        + struct.pack("<II", len(blob), 2)
        + zstd.compress(blob)
    )


def test_s2_sources(tmp_path):
    state = {
        "Oscillator0": {"plainParams": {"kParamEnable": 0}},
        "Oscillator2": {
            "plainParams": {"kParamEnable": 1},
            "WTOsc2": {"relativePathToWT": "Shapes.wav"},
        },
        "Macro0": {"plainParams": {"kParamValue": 72}},
        "ModSlot0": {
            "source": [25, 0],
            "destModuleTypeString": "Oscillator",
            "destModuleID": 2,
            "destModuleParamName": "kParamVolume",
            "plainParams": {"kParamAmount": 55},
        },
    }
    p = convert(_s2_file(state))["params"]
    assert p["c_on"] == 1 and p["c_mode"] == 6
    assert p["m1_src"] == 16 and p["m1_dst"] == 42
    assert p["mc1"] == 0.72
    folder = tmp_path / "Tables"
    folder.mkdir()
    (folder / "Shapes.wav").write_bytes(b"table")
    cache = tmp_path / "cache"
    state["ModSlot0"]["source"] = [6, 25]
    result = convert(_s2_file(state), library=tmp_path, cache=cache)
    params = result["params"]
    assert result["linked"] == ["c"] and params["c_linked"] == 1
    assert params["m1_via"] == 16
    key = "".join(f"{params[f's2_id{i}']:05x}" for i in range(4))
    assert (
        json.loads((cache / (key + ".json")).read_bytes())["c"]["path"]
        == "Tables/Shapes.wav"
    )
    assert convert(_s2_file(state), cache=cache)["params"] == params
    (folder / "Shapes.wav").unlink()
    with pytest.raises(ValueError, match="Нет ресурсов"):
        convert(_s2_file(state), cache=cache)


def test_s2_embedded_is_local_and_matrix_uses_all_slots(tmp_path):
    state = {
        "Oscillator0": {"WTOsc0": {"embeddedWTData": [0.25, -0.25] * 1024}},
        "FXRack0": {
            "FX": [
                {"FXDistortion": {"plainParams": {"kParamDrive": 35}}},
                {"FXSplit": {}},
            ]
        },
    }
    for i in range(64):
        state[f"ModSlot{i}"] = {
            "source": [6, 0],
            "destModuleTypeString": "VoiceFilter",
            "destModuleID": 0,
            "destModuleParamName": "kParamFreq",
            "plainParams": {"kParamAmount": 1},
        }
    result = convert(_s2_file(state), cache=tmp_path)
    p = result["params"]
    assert result["linked"] == ["a"] and p["m64_dst"] == 19
    assert p["fx_dist_on"] == 1 and p["fx_dist_drive"] == 0.35
    assert p["fx_dist_align"] == 1
    assert result["skipped_effects"] == ["FXSplit"]
    assert "root" not in json.loads(next(tmp_path.glob("*.json")).read_bytes())
    state["Oscillator0"]["WTOsc0"]["embeddedWTData"] = [1.0]
    with pytest.raises(ValueError, match="таблица"):
        convert(_s2_file(state), cache=tmp_path)


def test_s2_limits_and_sample_types(tmp_path):
    for i, typ in enumerate(("Sample", "MultiSample", "Granular", "Spectral")):
        n = i % 3
        folder, field, name = (
            ("Multisamples", "sfzPathRelative", "instrument.sfz")
            if typ == "MultiSample"
            else ("Samples", "samplePathRelative", "tone.flac")
        )
        path = tmp_path / folder / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"audio")
        state = {"Oscillator0": {"plainParams": {"kParamEnable": 0}}}
        layer = {field: name, "baseNote": 57}
        state[f"Oscillator{n}"] = {
            "plainParams": {"kParamEnable": 1, "kParamType": "kOsc_" + typ},
            f"{typ}Osc{n}": layer,
        }
        cache = tmp_path / "cache"
        result = convert(_s2_file(state), library=tmp_path, cache=cache)
        assert result["linked"] == ["abc"[n]]
        assert result["sources"]["abc"[n]] == typ
        layer[field] = "../../" + name
        with pytest.raises(ValueError, match="ссылка"):
            convert(_s2_file(state), library=tmp_path, cache=cache)


def test_s2_rejects_escaped_symlink(tmp_path):
    folder = tmp_path / "Tables"
    folder.mkdir()
    outside = tmp_path / "outside.wav"
    outside.write_bytes(b"sound")
    (folder / "shape.wav").symlink_to(outside)
    state = {"Oscillator0": {"WTOsc0": {"relativePathToWT": "shape.wav"}}}
    with pytest.raises(ValueError, match="пределы"):
        convert(_s2_file(state), library=tmp_path, cache=tmp_path / "cache")


def test_s2_inverted_via_and_embedded_map(tmp_path):
    folder = tmp_path / "Multisamples" / "Drums"
    folder.mkdir(parents=True)
    (folder / "hat.flac").write_bytes(b"hat")
    layer = {
        "sfzPathRelative": "Drums/kit.sfz",
        "embedded_sfz": "<region> key=61 sample=hat.flac",
    }
    state = {
        "Oscillator0": {
            "plainParams": {"kParamType": "kOsc_MultiSample", "kParamVolume": 0},
            "MultiSampleOsc0": layer,
        },
        "ModSlot0": {
            "source": [6, 25],
            "destModuleTypeString": "Oscillator",
            "destModuleID": 0,
            "destModuleParamName": "kParamVolume",
            "plainParams": {"kParamAmount": 50, "kParamAuxInverted": 1},
        },
    }
    result = convert(_s2_file(state), library=tmp_path, cache=tmp_path / "cache")
    p = result["params"]
    assert result["linked"] == ["a"] and p["m1_amt"] == 0.5 and p["m2_amt"] == -0.5
    assert p["m2_via"] == 16 and "m1_via" not in p
    layer["embedded_sfz"] = "<region> key=61 sample=../../../outside.wav"
    with pytest.raises(ValueError, match="Нет ресурсов"):
        convert(_s2_file(state), library=tmp_path, cache=tmp_path / "cache")


def test_s2_native_resources_roundtrip(tmp_path):
    import math
    import os
    import wave
    from pathlib import Path

    from modules.studio.music import native, piece
    renderer = os.environ.get("ELYSIUM_TEST_DAW_BINARY")
    if not renderer:
        pytest.skip("Для проверки звука укажи ELYSIUM_TEST_DAW_BINARY")
    binary = Path(renderer).resolve(strict=True)
    root = tmp_path / "sounds"
    folder = root / "Tables"
    folder.mkdir(parents=True)
    cache = tmp_path / "music" / "seiren"
    library = piece.Shelf(tmp_path)
    captures = []
    for k in (1, 5):
        name = f"wave-{k}.wav"
        with wave.open(str(folder / name), "wb") as file:
            file.setparams((1, 2, 48000, 0, "NONE", "NONE"))
            file.writeframes(
                struct.pack(
                    "<2048h",
                    *(
                        round(20000 * math.sin(math.tau * k * i / 2048))
                        for i in range(2048)
                    ),
                )
            )
        state = {
            "Oscillator0": {"plainParams": {"kParamEnable": 0}},
            "Oscillator2": {
                "plainParams": {"kParamEnable": 1},
                "WTOsc2": {"relativePathToWT": name},
            },
        }
        params = convert(_s2_file(state), library=root, cache=cache)["params"]
        if k == 5:
            key = "".join(f"{params[f's2_id{i}']:05x}" for i in range(4))
            manifest = cache / (key + ".json")
            data = json.loads(manifest.read_bytes())
            data["root"] = str(folder / "..")
            manifest.write_text(json.dumps(data), encoding="utf8")
        song = piece.Piece(f"patch-{k}", "Таблица")
        song.tracks = [
            piece.Track(
                name="C",
                instrument=piece.ELY,
                ely={"id": "sirin", "params": params, "preset": ""},
                notes=[piece.Note(48, 0, 1, 117)],
            )
        ]
        library.save(song)
        loaded = library.load(song.id)
        assert loaded.tracks[0].ely["params"] == params
        path = tmp_path / f"{k}.wav"
        native.render(binary, loaded, tmp_path, path)
        with wave.open(str(path)) as audio:
            samples = struct.unpack("<24000h", audio.readframes(12000))[::2]
            assert max(samples) > 500
            captures.append(
                sum(a < 0 <= b for a, b in zip(samples, samples[1:], strict=False))
            )
    assert 4 * captures[0] < captures[1] < 6 * captures[0]
    original = manifest.read_bytes()
    data["c"]["path"] = "../5.wav"
    manifest.write_text(json.dumps(data), encoding="utf8")
    with pytest.raises(ValueError, match="Файл вне библиотеки"):
        native.render(binary, loaded, tmp_path, tmp_path / "outside.wav")
    manifest.write_bytes(original)
    (folder / name).unlink()
    with pytest.raises(ValueError, match="Сайрена"):
        native.render(binary, loaded, tmp_path, tmp_path / "missing.wav")


def test_siren_third_oscillator_warp():
    state = {
        "Oscillator0": {"plainParams": {"kParamEnable": 1}},
        "Oscillator2": {"plainParams": {"kParamEnable": 1}},
        "ModSlot0": {
            "source": [6, 25],
            "destModuleTypeString": "Oscillator",
            "destModuleID": 2,
            "destModuleParamName": "kParamWarp",
            "plainParams": {"kParamAmount": 43},
        },
    }
    p = convert(_s2_file(state))["params"]
    assert (p["m1_dst"], p["m1_amt"], p["m1_via"]) == (74, 0.43, 16)


def test_siren_rack_keeps_instances():
    def mod(kind, ix, key, source):
        return {
            "source": [source, 0],
            "destModuleTypeString": kind,
            "destModuleID": ix,
            "destModuleParamName": "kParam" + key,
            "plainParams": {"kParamAmount": 30},
        }

    state = {
        "Oscillator0": {},
        "FXRack0": {
            "FX": [
                {"FXFilter": {}},
                {"FXReverb": {}},
                {"FXReverb": {}},
                {"FXFilter": {"plainParams": {"kParamFreq": 0.21}}},
                {"FXUtils": {"plainParams": {"kParamWidth": 0}}},
            ]
        },
        "FXRack2": {"FX": [{"FXChorus": {}}]},
        "ModSlot0": mod("FXReverb", 2, "Wet", 25),
        "ModSlot1": mod("FXFilter", 3, "Freq", 26),
        "ModSlot2": mod("FXUtils", 4, "Width", 32),
        "ModSlot3": mod("RoutingSlot", 5, "FXBus2Level", 31),
    }
    result = convert(_s2_file(state))
    assert not result["skipped_effects"] and not result["skipped_modulations"]
    p = result["params"]
    assert p["fx_flt_cut"] != p["fx_flt2_cut"]
    assert p["fx_rv2_order"] < p["fx_flt2_order"] < p["fx_ut_order"]
    assert p["fx_ut_width"] == 0 and p["fx3_ch_on"] == 1
    assert [p[f"m{i}_dst"] for i in (1, 2, 3, 4)] == [78, 75, 79, 104]
    state["FXRack0"]["FX"].append({"FXReverb": {}})
    assert convert(_s2_file(state))["params"]["fx_rv3_order"] == 5
    state["FXRack0"]["FX"].append({"FXReverb": {}})
    state["ModSlot4"] = mod("FXReverb", 6, "Wet", 26)
    result = convert(_s2_file(state))
    assert result["skipped_effects"] == ["FXReverb"]
    assert result["skipped_modulations"] == [5]


def test_s2_voice_settings():
    raw = {"MasterVolume": 0.27, "ModWheel": 70, "PolyCount": 8, "Legato": 1}
    g = {"plainParams": {"kParam" + k: v for k, v in raw.items()}}
    state = {"Oscillator0": {}, "Global0": g}
    p = convert(_s2_file(state))["params"]
    assert (p["vol"], p["wheel"], p["poly"], p["legato"]) == (0.27, 0.7, 8, 1)


def test_s2_dual_filter():
    fx = {"FXFilter": {"plainParams": {"kParamType": "LH12", "kParamVar": 50}}}
    p = convert(_s2_file({"Oscillator0": {}, "FXRack0": {"FX": [fx]}}))["params"]
    assert p["fx_flt_type"] == 0 and p["fx_flt_second"] == 3
    assert 632 < p["fx_flt_freq2"] < 633


def test_factory_template_links():
    """Check bank filenames and roles even without a desktop build."""
    from pathlib import Path

    from modules.studio.music.templates import CATALOG

    folder = Path(__file__).resolve().parents[2] / "desktop/app/src/daw/forge/flux"
    names = {}
    for table in folder.glob("*.tsv"):
        rows = table.read_text(encoding="utf-8").splitlines()
        bank = {}
        for line in rows:
            name, raw = line.split("\t")
            assert name.strip() == name and name not in bank
            bank[name] = json.loads(raw)
        names[table.stem] = bank

    for slug, spec in CATALOG.items():
        for device, preset in spec["sounds"]:
            assert preset in names[device], (slug, device, preset)
    for slug in ("tearout", "riddim", "neurofunk", "deathstep"):
        kit, bass, _, answer = CATALOG[slug]["sounds"]
        assert kit[0] == "udar" and bass[0] == answer[0] == "razlom"
        lead, reply = (names["razlom"][sound[1]] for sound in (bass, answer))
        assert lead["tt_core"] != reply["tt_core"]
        assert lead["tt_sub_oct"] == reply["tt_sub_oct"] == 2


def test_factory_patch_user_roundtrip(tmp_path):
    """Verify that Eliza can save a modified copy of a factory sound."""
    import os
    from pathlib import Path

    from modules.studio.music import native
    from modules.studio.music.forge_bank import ForgeBank

    renderer = os.environ.get("ELYSIUM_TEST_DAW_BINARY")
    if not renderer:
        pytest.skip("Для проверки описи укажи ELYSIUM_TEST_DAW_BINARY")
    devices = native.forge_catalog(Path(renderer))
    bank = ForgeBank(tmp_path, devices)
    for iid in bank.ids():
        for name, params in devices[iid]["presets"].items():
            saved = bank.save_preset(iid, "Roundtrip", params)
            assert bank.preset(iid, saved)[1] == params, (iid, name)


def test_siren_parallel_sends_and_path():
    state = {
        "Oscillator0": {},
        "FXRack1": {"FX": [{"FXDelay": {}}, {"FXFlanger": {}}]},
        "FXRack2": {"FX": [{"FXReverb": {}}, {"FXChorus": {}}, {"FXReverb": {}},
                           {"FXDelay": {}}, {"FXHyperD": {}}, {"FXReverb": {}}, {"FXComp": {}}]},
        "RoutingSlot1": {"plainParams": {"kParamFXBus1Level": 49}},
        "Global0": {"plainParams": {"kParamFXBus2Vol": 0.37}},
        "LFO1": {"pathData": {"xVals": [0.8, 0.2], "yVals": [1, 0], "numPoints": 2},
                 "plainParams": {"kParamType": "Path"}},
        "lfoPointModAssignments": [{"busID": 0, "lfoID": 1, "pointID": 1, "target": 1, "lfoType": 1}],
    }
    for i, (src, kind, ix, param) in enumerate([
        (27, "FXDelay", 100, "Feedback"), (27, "RoutingSlot", 2, "FXBus1Level"),
        (28, "RoutingSlot", 5, "FXBus2Level"), (40, "WTOsc", 1, "TablePos"),
        (26, "LFOPointModBus", 0, "Value"),
    ]):
        state[f"ModSlot{i}"] = {"source": [src, 0], "destModuleTypeString": kind,
            "destModuleID": ix, "destModuleParamName": "kParam" + param,
            "plainParams": {"kParamAmount": 50}}
    r = convert(_s2_file(state))
    assert not r["skipped_effects"] and len(r["effects"]) == 9
    assert not r["skipped_modulations"] and r["modulations"] == 5
    p = r["params"]
    assert p["fx2_dl_order"] == 0 and p["fx3_dl_order"] == 3
    assert p["fx3_rv3_order"] == 5 and p["fx3_cmp_order"] == 6
    assert p["send1_1"] == 0.49 and p["send2_gain"] == 0.37
    assert [p[f"m{i}_dst"] for i in (1, 2, 3)] == [106, 94, 104]
    assert p["l2_y1"] == 0.8 and p["l8_y1"] == 0 and p["m4_src"] == 12


def test_siren_delay_chorus_and_point_depth():
    state = {
        "Oscillator0": {},
        "FXRack1": {"FX": [
            {"FXDelay": {"plainParams": {"kParamTimeL": 0.041, "kParamTimeR": 0.038,
                                          "kParamFreq": 2000, "kParamBW": 2, "kParamWet": 100}}},
            {"FXChorus": {"plainParams": {"kParamFeedback": 33, "kParamDelay2": 2.3}}},
        ]},
        "LFO0": {"curveData": {"numPoints": 3, "xVals": [0, 0.5, 1, 1], "yVals": [1, 0, 1, 0]}},
        "lfoPointModAssignments": [{"busID": 2, "lfoID": 0, "pointID": 1, "target": 1, "lfoType": 0}],
        "ModSlot0": {"source": [25, 0], "destModuleTypeString": "LFOPointModBus",
                     "destModuleID": 2, "destModuleParamName": "kParamValue",
                     "plainParams": {"kParamAmount": 30}},
    }
    r = convert(_s2_file(state))
    p = r["params"]
    assert p["fx2_ch_fb"] == 0.33 and p["fx2_ch_delay"] == 2.3
    assert (p["fx2_dl_sec_l"], p["fx2_dl_sec_r"]) == (0.041, 0.038)
    assert p["fx2_dl_hp"] == 1000 and p["fx2_dl_lp"] == 4000
    assert p["fx2_dl_dry"] == 0
    assert p["point2_addr"] == 2 and p["m1_dst"] == 144 and p["l1_n"] == 3
    assert not r["skipped_modulations"]


def test_siren_dual_comp_and_loss_report(tmp_path):
    state = {
        "Oscillator0": {},
        "FXRack0": {"FX": [{"FXComp": {}}, {"FXComp": {"plainParams": {
            "kParamMultiband": 1, "kParamMakeup": 3.0, "kParamWet": 80}}},
            {"FXSplit": {}}]},
    }
    r = convert(_s2_file(state), cache=tmp_path)
    assert r["skipped_effects"] == ["FXSplit"]
    p = r["params"]
    assert p["fx_cmp_on"] == p["fx_ott_on"] == 1
    assert p["fx_cmp_order"] < p["fx_ott_order"]
    assert p["fx_ott_depth"] == 0.8 and p["fx_ott_out"] == 3
    saved = json.loads((tmp_path / "last-import.json").read_text())
    assert saved["skipped_effects"] == r["skipped_effects"]
    assert saved["partial_effects"] and "пропущено" in r["warnings"][0]


def test_profile_renderer_priority(tmp_path, monkeypatch):
    import os

    from modules.studio.music import native

    monkeypatch.setenv("ELY_HOME", str(tmp_path))
    monkeypatch.delenv("ELYSIUM_DESKTOP_RENDERER", raising=False)
    monkeypatch.delenv("ELY_STUDIO", raising=False)
    folder = tmp_path / "bin"
    folder.mkdir()
    suffix = ".exe" if os.name == "nt" else ""
    cli = folder / ("ely-studio" + suffix)
    desktop = folder / ("elysium-desktop" + suffix)
    for path in (cli, desktop):
        path.touch()
        path.chmod(0o755)
        assert native.installed(tmp_path) == path
        assert native.executable() == path
