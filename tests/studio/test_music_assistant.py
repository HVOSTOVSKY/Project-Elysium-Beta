"""Exercise the studio route with only the model call replaced."""

import pytest

from modules.communications.local_web.workshop import WorkshopMixin
from modules.studio.music.panel import PanelMixin
from modules.studio.music.studio_assistant import propose


@pytest.mark.parametrize("locale,language", [
    ("ru", "Russian"), ("en", "English"), ("ja", "Japanese"), ("zh", "Simplified Chinese"),
])
def test_native_route_gives_model_the_patch_context_and_never_writes(locale, language):
    from types import SimpleNamespace

    calls = []

    class Model:
        def chat_json(self, messages, schema, **kwargs):
            calls.append((messages, schema, kwargs))
            return {"summary": "Быстрый плук", "params": {"cut": 460.0}}

    class Panel:
        app = type("App", (), {"llm": Model()})()
        music_action = WorkshopMixin.music_action

        def _plug(self, name):
            assert name == "music"
            panel = PanelMixin()
            panel.ctx = SimpleNamespace(cfg=SimpleNamespace(locale=locale))
            return panel

    data = {"action": "studio_proposal", "mode": "sound", "prompt": "круглый плук",
            "context": {"instrument": "Сейрен", "controls": [["cut", "Фильтр", 20, 18000, 600]]}}
    assert Panel().music_action(data)["params"] == {"cut": 460.0}
    assert len(calls) == 1
    messages, schema, options = calls[0]
    assert "круглый плук" in messages[1]["content"] and "Сейрен" in messages[1]["content"]
    assert f"in one short sentence in {language}." in messages[0]["content"]
    assert schema["required"] == ["summary", "params"]
    assert schema["properties"]["params"]["properties"]["cut"]["maximum"] == 18000
    assert 0 < options["max_tokens"] <= 1800


def test_studio_rejects_out_of_range_patch_even_without_server_grammar():
    class Model:
        def chat_json(self, *_args, **_kwargs):
            return {"summary": "Поднять", "params": {"cut": 20000}}

    with pytest.raises(ValueError, match="диапазон"):
        propose(Model(), {"mode": "sound", "prompt": "ярче",
                          "context": {"controls": [["cut", "Фильтр", 20, 18000, 600]]}})


def test_studio_rejects_unrecognized_mode_and_non_object_response():
    class Model:
        def chat_json(self, *_args, **_kwargs):
            return None

    with pytest.raises(ValueError, match="режим"):
        propose(Model(), {"mode": "wrong"})
    with pytest.raises(ValueError, match="не вернула"):
        propose(Model(), {"mode": "midi", "prompt": "придумай мелодию",
                          "context": {"duration": 16, "notes": []}})


def test_midi_uses_ticks_for_generation_and_returns_beats_to_editor():
    class Model:
        def chat_json(self, messages, schema, **_kwargs):
            assert '"duration_ticks":384' in messages[1]["content"]
            assert '"notes":[[60,96,96,98]]' in messages[1]["content"]
            assert len(schema["properties"]["notes"]["items"]["items"]) == 4
            return {"summary": "Ответ", "notes": [[64, 144, 48, 112]]}

    got = propose(Model(), {"mode": "midi", "prompt": "поменяй мелодию",
                           "context": {"duration": 4, "notes": [
                               {"pitch": 60, "start": 1, "dur": 1, "vel": 98}]}})
    assert got["notes"] == [{"pitch": 64, "start": 1.5, "dur": 0.5, "vel": 112}]


def test_master_prompt_uses_integer_measurements_for_reliable_model_bounds():
    class Model:
        def chat_json(self, messages, schema, **_kwargs):
            assert '"lufs":-18.2' in messages[1]["content"]
            assert schema["properties"]["tone"]["properties"]["width"]["minimum"] == 75
            return {"summary": "Умеренный верх",
                    "tone": {"lo": 3, "mid": 0, "hi": -15, "width": 94, "glue": 0}}

    got = propose(Model(), {"mode": "master", "prompt": "чуть уже", "context": {"lufs": -18.2}})
    assert got["tone"] == {"lo": 0.3, "mid": 0, "hi": -1.5, "width": 0.94, "glue": 0}


@pytest.mark.parametrize("selection,valid", [([1, 0], True), ([0, 0], False), ([2], False), ([True], False)])
def test_arrangement_only_accepts_distinct_clips_from_the_selected_range(selection, valid):
    class Model:
        def chat_json(self, messages, schema, **_kwargs):
            assert "Ритм" in messages[1]["content"]
            assert schema["properties"]["clips"]["items"]["maximum"] == 1
            return {"summary": "Взять ритм", "clips": selection}

    data = {"mode": "arrange", "prompt": "возьми ритм",
            "context": {"clips": [[0, "Ритм", 1, 0, 4], [1, "Бас", 2, 0, 4]]}}
    if valid:
        assert propose(Model(), data)["clips"] == selection
    else:
        with pytest.raises(ValueError, match="список клипов"):
            propose(Model(), data)


@pytest.mark.parametrize("ratio, valid", [(3, True), (18, False), (True, False)])
def test_vocal_model_only_controls_bounded_insert_parameters(ratio, valid):
    class Model:
        def chat_json(self, messages, schema, **_kwargs):
            assert "vocal insert" in messages[0]["content"]
            assert schema["properties"]["vocal"]["properties"]["ratio"]["maximum"] == 5
            return {"summary": "Смягчить атаки", "vocal": {"ratio": ratio}}

    data = {"mode": "vocal", "prompt": "сгладь пики", "context": {"settings": [2]}}
    if valid:
        assert propose(Model(), data)["vocal"] == {"ratio": 3}
    else:
        with pytest.raises(ValueError, match="диапазон"):
            propose(Model(), data)


@pytest.mark.parametrize("track", [1, 42])
def test_project_command_uses_current_tracks_and_rejects_unknown_targets(track):
    class Model:
        def chat_json(self, messages, schema, **_kwargs):
            assert "Бас" in messages[1]["content"] and "на 3 дБ" in messages[1]["content"]
            assert "mix" in schema["properties"]["command"]["properties"]["action"]["enum"]
            return {"summary": "Убавлю бас", "command": {"action": "mix", "target": -1,
                    "changes": [{"track": track, "gain_db": -30}]}}

    data = {"mode": "command", "prompt": "убавь бас на 3 дБ", "context": {
        "tracks": [{"id": 0, "name": "Лид"}, {"id": 1, "name": "Бас"}], "inserts": []}}
    if track == 1:
        assert propose(Model(), data)["command"]["changes"] == [{"track": 1, "gain_db": -30}]
    else:
        with pytest.raises(ValueError, match="канал"):
            propose(Model(), data)


@pytest.mark.parametrize("routes, ok", [
    ([{"kind": "sidechain", "from": 1, "to": 2}], True),
    ([{"kind": "group", "from": 1, "to": 1}], False),
    ([{"kind": "send", "from": 1, "to": 9, "level_pct": 40}], False),
    ([], False),
])
def test_route_command_checks_inserts(routes, ok):
    class Model:
        def chat_json(self, messages, schema, **_kwargs):
            assert "route" in schema["properties"]["command"]["properties"]["action"]["enum"]
            return {"summary": "Сайдчейн", "command": {"action": "route", "target": -1, "changes": [], "routes": routes}}

    data = {"mode": "command", "prompt": "пусть бас приседает от бочки", "context": {
        "tracks": [{"id": 0, "name": "Бочка"}], "inserts": [{"id": 1, "name": "Бочка"}, {"id": 2, "name": "Бас"}]}}
    if ok:
        assert propose(Model(), data)["command"]["routes"] == routes
    else:
        with pytest.raises(ValueError):
            propose(Model(), data)


def test_find_command_keeps_the_query():
    class Model:
        def chat_json(self, messages, schema, **_kwargs):
            return {"summary": "Ищу", "command": {"action": "find", "target": -1, "changes": [],
                    "query": {"text": "мрачный пэд", "bpm": 0, "key": "Am", "kind": "sample"}}}

    data = {"mode": "command", "prompt": "найди мрачный пэд в ля миноре", "context": {"tracks": [], "inserts": []}}
    assert propose(Model(), data)["command"]["query"]["key"] == "Am"


def test_producer_calls_are_validated():
    good = [{"tool": "build_drum_kit", "query": "dark trap"},
            {"tool": "write_melody_or_chords", "track": 1, "bar": 1, "bars": 4,
             "steps": [{"degree": 1, "step": 0, "dur": 4}, {"degree": 3, "step": 0, "dur": 4}]},
            {"tool": "done"}]

    class Model:
        def __init__(self, calls):
            self.calls = calls

        def chat_json(self, messages, schema, **_kwargs):
            assert "write_drum_pattern" in schema["properties"]["calls"]["items"]["properties"]["tool"]["enum"]
            assert "scale degrees" in messages[0]["content"]
            return {"summary": "Собираю трек", "calls": self.calls}

    data = {"mode": "producer", "prompt": "мрачный трэп 143", "context": {"tracks": [{"id": 0, "name": "Кит"}]}}
    assert propose(Model(good), data)["calls"][0]["tool"] == "build_drum_kit"
    for bad in ([{"tool": "rm_rf"}], [{"tool": "write_melody_or_chords", "steps": [{"degree": 9, "step": 0, "dur": 1}]}],
                [{"tool": "write_drum_pattern", "hits": [{"piece": "cowbell", "step": 0}]}]):
        with pytest.raises(ValueError):
            propose(Model(bad), data)


def test_proposal_requires_an_active_plugin_context():
    from modules.studio.music.plugin import MusicPlugin

    plugin = MusicPlugin()
    with pytest.raises(RuntimeError, match="initialized"):
        plugin.studio_proposal({"mode": "sound"}, None)


def test_finished_export_keeps_its_path_when_studio_has_stopped(tmp_path):
    from modules.studio.music.plugin import MusicPlugin

    plugin = MusicPlugin()
    plugin.teardown()
    path = tmp_path / "score.mid"
    assert str(path) in plugin._send(path)
