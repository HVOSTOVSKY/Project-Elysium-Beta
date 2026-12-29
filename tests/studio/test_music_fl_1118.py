"""Check that desktop FL project fields survive a save."""


from modules.studio.music.piece import Piece


def _piece() -> Piece:
    return Piece.from_json({
        "id": "t", "title": "т", "tempo": 120, "meter": [4, 4],
        "tracks": [{"name": "Бочка", "instrument": "сэмплер", "insert": 2, "cut": 1,
                    "cut_by": 1, "group": "Ударные", "sampler": {"reverse": True}}],
        "patterns": [{"id": 1, "name": "A", "beats": 4, "notes": [
            {"track": 0, "pitch": 36, "start": 0, "dur": 0.25, "vel": 100},
            {"track": 0, "pitch": 36, "start": 1, "dur": 0.25, "vel": 100},
            {"track": 0, "pitch": 36, "start": 3, "dur": 0.25, "vel": 100}]}],
        "clips": [
            {"pattern": 1, "start": 0, "lane": 0},
            {"pattern": 1, "start": 8, "lane": 1, "offset": 1, "beats": 2},
            {"pattern": 1, "start": 16, "lane": 2},
            {"auto": {"target": "ins:2:vol", "points": [[0, 0], [4, 1]]}, "start": 0, "lane": 3, "beats": 4},
        ],
        "mixer": {"inserts": [{"name": "Бочка", "vol": 0.7, "fx": [{"type": "comp", "on": True, "mix": 1}]}]},
        "playlist": {"tracks": [{"name": "Бит"}, {}, {"name": "Тихо", "mute": True}]},
        "rack": {"swing": 0.3},
    })


def test_fields_survive_roundtrip():
    p = Piece.from_json(_piece().to_json())
    t = p.tracks[0]
    assert (t.insert, t.cut, t.cut_by, t.group) == (2, 1, 1, "Ударные")
    assert t.sampler == {"reverse": True}
    assert p.mixer["inserts"][0]["fx"][0]["type"] == "comp"
    assert p.playlist["tracks"][2]["mute"] is True
    assert p.rack["swing"] == 0.3


def test_clip_window_and_muted_lane():
    song = _piece().song()
    starts = sorted(n.start for n in song.tracks[0].notes)

    assert starts == [0, 1, 3, 8]
    assert not any("auto" in c for c in song.clips)


def test_to_fl_like_midi_import():

    from modules.studio.music.piece import Note, Track
    p = Piece(id="k", title="Кукла", tempo=160, tracks=[
        Track(name="Гитара", notes=[Note(60, 0, 1), Note(62, 7, 1)]),
        Track(name="Бас", notes=[Note(40, 16, 2)]),
        Track(name="Пусто"),
    ])
    assert p.to_fl() == 2
    assert all(not t.notes for t in p.tracks)
    assert [t.insert for t in p.tracks] == [1, 2, 3]
    assert [x["name"] for x in p.mixer["inserts"]] == ["Гитара", "Бас", "Пусто"]
    g, b = p.patterns
    assert (g["name"], g["beats"]) == ("Гитара", 8)

    assert b["notes"][0]["start"] == 0 and b["notes"][0]["track"] == 1
    assert [(c["pattern"], c["start"], c["lane"]) for c in p.clips] == [(1, 0, 0), (2, 16, 1)]
    assert p.playlist["tracks"][1]["name"] == "Бас"
    starts = sorted(n.start for t in p.song().tracks for n in t.notes)
    assert starts == [0, 7, 16], "звучит так же, как до раскладки"
    assert p.to_fl() == 0, "второй раз раскладывать нечего"


def test_midi_notes_for_piano_roll(tmp_path):

    import base64

    from modules.studio.music import midi, panel
    from modules.studio.music.piece import Note, Track
    src = Piece(id="m", title="m", tempo=100, tracks=[Track(name="Лид", notes=[Note(64, 0, 1), Note(67, 1, 0.5)])])
    path = midi.write(src, tmp_path / "m.mid")
    cls = next(v for v in vars(panel).values() if isinstance(v, type) and hasattr(v, "_p_midi_notes"))
    got = cls._p_midi_notes(None, {"data": base64.b64encode(path.read_bytes()).decode()})
    assert [n["pitch"] for n in got["tracks"][0]["notes"]] == [64, 67]
    assert [n["start"] for n in got["tracks"][0]["notes"]] == [0, 1]


def test_pattern_auto_length():

    p = Piece.from_json({"id": "a", "title": "a", "meter": [4, 4], "tracks": [{"name": "Синт"}],
                         "patterns": [{"id": 1, "beats": 0, "notes": [
                             {"track": 0, "pitch": 60, "start": 5, "dur": 1, "vel": 90}]}],
                         "clips": [{"pattern": 1, "start": 0, "lane": 0}]})
    assert p.clip_beats(p.clips[0]) == 8
    assert [n.start for n in p.song().tracks[0].notes] == [5]


def test_native_patch_is_shared_with_eliza(tmp_path, monkeypatch):
    from modules.studio.music.faust import Instruments
    from modules.studio.music.panel import PanelMixin

    panel = PanelMixin()
    panel.ely = Instruments(tmp_path)
    monkeypatch.setattr(panel.ely, "meta", lambda _: {"params": [{"id": "a_warp"}]})
    data = {"id": "sirin", "name": "Мой бас", "params": {"a_warp": -0.42}}
    saved = panel.panel_action({"action": "ely_preset_save", **data})
    listed = panel.panel_action({"action": "ely_presets", "id": "sirin"})["presets"]
    assert listed[saved["name"]] == {"a_warp": -0.42}


    assert "Фазовый бас" not in listed
    eliza = Instruments(tmp_path)
    assert eliza.preset("sirin", "мой бас") == ("Мой бас", {"a_warp": -0.42})


def test_eliza_writes_native_automation_clip(monkeypatch, tmp_path):
    import json

    from modules.studio.music.faust import Instruments
    from modules.studio.music.plugin import MusicPlugin

    project = _piece()
    track = project.tracks[0]
    track.instrument = "элизиум"
    track.ely = {"id": "sirin", "params": {}}
    music = MusicPlugin()
    music.ely = Instruments(tmp_path)
    monkeypatch.setattr(music.ely, "meta",
                        lambda _: {"params": [{"id": "f_cut", "menu": [], "min": 20, "max": 18000}]})
    monkeypatch.setattr(music, "_load", lambda _: project)
    saves = []
    monkeypatch.setattr(music, "_save", lambda piece, expect: saves.append((piece, expect)))
    music.music_clip("automate", "т", bar=2, lane=4, track=track.name,
                     control="f_cut", points="4=0.8; 0=0.2")
    assert saves[0][1] == project.updated
    clip = Piece.from_json(json.loads(json.dumps(project.to_json()))).clips[-1]
    assert clip == {"start": 4.0, "lane": 4, "beats": 4.0,
                    "auto": {"target": "ely:0:sirin:f_cut", "points": [[0.0, 0.2], [4.0, 0.8]]}}


def test_midi_overlapping_retriggers_preserve_velocity_and_timing(tmp_path):
    from modules.studio.music import midi
    from modules.studio.music.piece import Note, Track

    notes = [
        Note(60, 0, 1, 71),
        Note(60, 0.5, 1, 95),
        Note(60, 1.5, 0.25, 106),
        Note(60, 1.5, 0.25, 82),
    ]
    piece = Piece("retrigger", "Retrigger", tracks=[Track("Keys", notes=notes)])
    reread = midi.read(midi.write(piece, tmp_path / "overlap.mid"))
    assert reread.tracks[0].notes == notes
