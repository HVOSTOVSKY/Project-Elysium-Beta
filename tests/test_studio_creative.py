"""Verify local creative tools against the editors' project formats."""

from types import SimpleNamespace as NS

import pytest

from modules.studio.studios.plugin import StudiosPlugin


def test_arrangement_survives_daw_roundtrip():
    from modules.studio.music.creative import VOICES, arrangement
    from modules.studio.music.piece import Piece

    for style, voices in VOICES.items():
        catalog = {}
        for iid, family in voices:
            catalog.setdefault(iid, {"presets": {}})["presets"][family + " · One"] = {
                "cut": 0.45
            }
        piece = arrangement("piece", "Перигей", style, 128, 42, catalog)
        assert piece.tempo == 128 and len(piece.patterns) >= 4
        played = Piece.from_json(piece.to_json()).song()
        assert all(t.notes and t.ely["params"] for t in played.tracks)
        assert all(
            0 <= n.start < n.end <= 32.001 and 1 <= n.vel <= 127
            for t in played.tracks
            for n in t.notes
        )
        assert played.tracks[0].notes != played.tracks[1].notes
        with pytest.raises(ValueError):
            arrangement("piece", "Перигей", style, 128, 42, {})


def test_voice_and_score_stay_on_timeline():
    from modules.studio.video.creative import timeline
    from modules.studio.video.studio import _project

    score = {
        "length": 12.027,
        "path": "score.wav",
        "kind": "audio",
        "start": 0,
        "offset": 0,
    }
    voice = {**score, "length": 14.01, "path": "voice.ogg"}
    p = timeline("Перигей", "dusk", score, voice, ["a.png", "b.png", "c.png"], 120)
    assert _project(p, p["id"])["title"] == "Перигей"
    frames = sum(s["frames"] for s in p["story"]["shots"])
    assert frames >= 24 * (voice["length"] + 0.5)
    assert sum(
        c["duration"] for c in p["clips"] if c["kind"] == "image"
    ) == pytest.approx(frames / 24)
    assert p["clips"][-1]["duration"] == voice["length"]
    assert p["clips"][-2]["gain"] < p["clips"][-1]["gain"]


def test_studio_tool_is_owner_only(tmp_path):
    from ely.core.scope import reset_role, set_role

    studios = StudiosPlugin()
    studios.setup(NS(cfg=NS(paths=NS(home=tmp_path))))
    token = set_role("guest")
    try:
        assert "владельцу" in studios.studio_sketch("Перигей")
        assert not list(tmp_path.iterdir())
    finally:
        reset_role(token)


def test_cover_and_refinement_keep_reference(tmp_path):
    from modules.studio.design.creative import cover
    from modules.studio.design.docs import Docs
    from modules.studio.imagegen.creative import direction

    docs = Docs(tmp_path)
    d = cover(docs, "Перигей", "dusk", 104, 42)
    assert docs.get(d["id"])["pages"] == d["pages"]
    children = d["pages"][0]["frames"][0]["children"]
    assert any(n.get("text") == "Перигей" for n in children)
    assert len({n["id"] for n in children}) == len(children)
    a = direction("Перигей", "dusk", "moon", 42, "")
    b = direction("Перигей", "dusk", "moon", 42, "less fog")
    assert (
        a["seed"] == b["seed"] and "moon" in b["prompt"] and "less fog" in b["prompt"]
    )
    assert a["prompt"] != b["prompt"]


def test_missing_asset_never_launches_render(tmp_path):
    studios = StudiosPlugin()
    studios.setup(NS(cfg=NS(paths=NS(home=tmp_path))))
    assert "ОШИБКА" in studios.studio_sketch("Перигей", reference="../../a.png")
    assert not list(tmp_path.iterdir())


def test_registry_enqueues_session_despite_creative_module(tmp_path, monkeypatch):
    import json

    from test_workstation_port import prepare

    from ely.app import App

    app = App(
        prepare(
            tmp_path,
            monkeypatch,
            "local_web music video design studios comfyui imagegen",
        )
    )
    try:
        jobs = []
        from ely.core.creative import creative

        monkeypatch.setattr(creative, "submit", lambda *args: jobs.append(args))
        tool = app.registry.tools["studio_sketch"]
        result = json.loads(tool.fn("Перигей"))
        assert len(jobs) == 1
        job, kind, _, work = jobs[0]
        assert job == result["id"] and kind == "studio_sketch" and callable(work)
        assert work.__self__.info["stage"] == "music"
        for name in ("music", "design", "imagegen", "video"):
            api = app.registry.plugins[name].instance.sketch_api()
            assert api and all(item is not None for item in api)
    finally:
        app.close()


def test_local_sketch_does_not_deliver_intermediate_art(tmp_path):
    from ely.core.creative import local_art
    from modules.studio.imagegen.creative import direction, generate

    plan = direction("Перо", "dusk", "bird", 42, "")
    dest = tmp_path / "out" / "cover.png"
    dest.parent.mkdir()
    dest.touch()

    def draw(**kw):
        assert local_art.get()
        return f"файл: {dest}"

    generator = NS(
        dir=tmp_path,
        _scope=lambda: "test",
        image_prompting=lambda *args, **kw: "ok",
        prepared_prompt=lambda: ("bird", ""),
        _prompted={"test": (0, "bird", plan["prompt"])},
        imagine_draw=draw,
    )
    generator._asked = {}
    generator._art_request = lambda: NS(**vars(generator))
    assert generate(generator, None, plan, dest) == dest
    comfy = NS(imagine_art=lambda art, **kw: draw(**kw), output_dir=dest.parent)
    assert generate(generator, comfy, plan) == dest
    assert not local_art.get()
    with pytest.raises(RuntimeError):
        generate(
            generator,
            NS(imagine_art=lambda art, **kw: (_ for _ in ()).throw(RuntimeError())),
            plan,
        )
    assert not local_art.get()
