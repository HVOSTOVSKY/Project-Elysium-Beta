"""Exercise the same asset through tools, panel routes and installed editors."""

import json
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image
from test_workstation_port import prepare

from ely.app import App
from ely.core.scope import reset_role, set_role
from modules.communications.local_web.routes import get_routes, post_routes


@pytest.fixture
def setup(tmp_path, monkeypatch):
    cfg = prepare(
        tmp_path, monkeypatch, "local_web music video design studios comfyui imagegen"
    )
    app = App(cfg)
    try:
        assert {"studio_assets", "studio_transfer"} <= app.registry.tools.keys()
        web = app.registry.plugins["local_web"].instance
        assert web is not None
        yield app, web
    finally:
        app.close()


def picture(tmp_path):
    path = tmp_path / "imagegen" / "out" / "winter.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (96, 64), color="navy").save(path)
    return path


def test_instrument_and_route_share_design_document(setup, tmp_path):
    app, web = setup
    image = picture(tmp_path)
    listing = json.loads(app.registry.tools["studio_assets"].fn("imagine"))
    asset = listing["assets"][0]
    assert str(tmp_path) not in str(asset)
    assert asset["name"] == image.name
    saved = post_routes(web)["/api/studios/transfer"](
        {"id": asset["id"], "target": "design"}
    )
    doc = web.design_doc({"action": "get", "id": saved["document"]})["doc"]
    frame = doc["pages"][0]["frames"][0]
    assert (frame["w"], frame["h"]) == (96, 64)
    node = frame["children"][0]
    assert node["kind"] == "image"
    folder = tmp_path / "design" / "docs" / doc["id"] / "assets"
    assert (folder / node["image"]).read_bytes() == image.read_bytes()
    assert get_routes(web, {})["/api/studios/assets"]()["assets"]


def test_daw_render_survives_move_to_video(setup, tmp_path):
    app, web = setup
    render = tmp_path / "music" / "renders" / "line.wav"
    render.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(render), "wb") as out:
        out.setparams((1, 2, 48000, 0, "NONE", ""))
        out.writeframes(bytes(96000))
    asset = get_routes(web, {"source": ["music"]})["/api/studios/assets"]()["assets"][0]
    transfer = app.registry.tools["studio_transfer"].fn
    result = json.loads(transfer(asset["id"], "video"))
    state = post_routes(web)["/api/video"]({"action": "state"})
    assert state["id"] == result["project"]
    assert state["clips"][0]["kind"] == "audio"
    copy = Path(state["clips"][0]["path"])
    assert copy != render and copy.read_bytes() == render.read_bytes()
    sample = json.loads(transfer(asset["id"], "music"))
    assert (
        app.registry.plugins["music"]
        .instance.library.resolve(sample["sample"])
        .is_file()
    )


def test_exchange_rejects_guests_unknown_and_stale_assets(setup, tmp_path):
    app, web = setup
    image = picture(tmp_path)
    (image.parent / "alias.png").symlink_to(image)
    api = app.registry.plugins["studios"].instance
    catalog = api.assets("imagine")
    assert len(catalog["assets"]) == 1
    key = catalog["assets"][0]["id"]
    token = set_role("guest")
    try:
        with pytest.raises(ValueError):
            api.assets("imagine")
        with pytest.raises(ValueError):
            api.transfer(key, "design")
    finally:
        reset_role(token)
    with pytest.raises(ValueError):
        api.transfer("../ely.toml", "video")
    image.write_bytes(b"new")
    with pytest.raises(ValueError):
        api.transfer(key, "design")
    web.role = "guest"
    with pytest.raises(ValueError):
        get_routes(web, {})["/api/studios/assets"]()


def test_optional_gamesmith_and_reference(setup, tmp_path, monkeypatch):
    app, web = setup
    image = picture(tmp_path)
    api = app.registry.plugins["studios"].instance
    desktop = SimpleNamespace(
        game_panel=lambda view, query: {"cards": [{"header": str(image)}]}
    )
    with monkeypatch.context() as monkeypatch:
        monkeypatch.setitem(
            app.registry.plugins, "desktop", SimpleNamespace(instance=desktop)
        )
        item = api.assets("gamesmith")["assets"][0]
        result = api.transfer(item["id"], "imagine")
        assert Path(result["reference"]).read_bytes() == image.read_bytes()
        monkeypatch.delitem(app.registry.plugins, "design")
        with pytest.raises(ValueError, match="design"):
            api.transfer(item["id"], "design")


def test_export_soundtrack_to_daw(setup, tmp_path):
    import subprocess

    app, web = setup
    folder = tmp_path / "video" / "exports"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "film.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=size=96x64:rate=24",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=220",
            "-t",
            "0.25",
            "-c:v",
            "mpeg4",
            "-c:a",
            "aac",
            str(path),
        ],
        check=True,
        timeout=15,
    )
    asset = web.studio_assets("video")["assets"][0]
    result = web.studio_transfer({"target": "music", "id": asset["id"]})
    music = app.registry.plugins["music"].instance
    samples, rate = music.library.load(result["sample"])
    assert rate == 48000 and samples.shape[1] == 2
    assert samples.max() > 0.01


def test_only_completed_owner_masters_in_catalog(setup, tmp_path):
    app, web = setup
    root = tmp_path / "music" / "generations"
    root.mkdir(exist_ok=True, parents=True)
    for i, attrs in enumerate(
        [{}, {"scope": "tg:123"}, {"operation": "upload"}, {"status": "running"}]
    ):
        ident = "ace" + str(i) * 20
        path = root / f"{ident}.flac"
        path.write_bytes(b"master")
        path.with_suffix(".mp3").write_bytes(b"preview")
        job = {"status": "complete", "file": str(path), "id": ident, **attrs}
        path.with_suffix(".json").write_text(json.dumps(job))
    (root / "upload.wav").write_bytes(b"private")
    (root / "aceinvalid.flac").write_bytes(b"damaged")
    (root / "aceinvalid.json").write_text("[")
    assert [row["name"] for row in web.studio_assets("music")["assets"]] == [
        "ace" + "0" * 20 + ".flac"
    ]


def test_repeat_repairs_copy_with_same_size(setup, tmp_path):
    app, web = setup
    source = picture(tmp_path)
    item = web.studio_assets("imagine")["assets"][0]
    args = {"id": item["id"], "target": "imagine"}
    target = Path(web.studio_transfer(args)["reference"])
    target.write_bytes(bytes(source.stat().st_size))
    assert (
        Path(web.studio_transfer(args)["reference"]).read_bytes() == source.read_bytes()
    )
    with pytest.raises(ValueError, match="тип"):
        web.studio_transfer({"id": item["id"], "target": "invalid"})


def test_scoped_gallery_and_paging(setup, tmp_path):
    app, web = setup
    owner = picture(tmp_path)
    private = owner.with_name("imagine-guest.png")
    private.write_bytes(owner.read_bytes())
    private.with_suffix(".json").write_text('{"scope":"tg:77"}')
    other = owner.with_name("imagine-studio.png")
    other.write_bytes(owner.read_bytes())
    other.with_suffix(".json").write_text('{"scope":"desktop:imagine"}')
    invalid = owner.with_name("imagine-invalid.png")
    invalid.write_bytes(owner.read_bytes())
    invalid.with_suffix(".json").write_text("null")
    tool = app.registry.tools["studio_assets"].fn
    listing = json.loads(tool("imagine"))
    assert {item["name"] for item in listing["assets"]} == {owner.name, other.name}
    query = {"source": ["imagine"], "limit": ["1"], "offset": ["1"]}
    page = get_routes(web, query)["/api/studios/assets"]()
    assert page["total"] == 2 and page["assets"] == listing["assets"][1:]
    assert json.loads(tool("imagine", limit=1, offset=1))["assets"] == page["assets"]
    assert json.loads(tool("imagine", offset=2))["assets"] == []


def test_video_transfer_skips_monitor_and_preserves_undo(setup, tmp_path, monkeypatch):
    _, web = setup
    picture(tmp_path)
    ident = web.studio_assets("imagine")["assets"][0]["id"]
    post = post_routes(web)["/api/video"]
    project = post({"action": "state"})
    video = web._video_studio
    calls = []
    snapshot = video.snapshot

    def watch():
        calls.append("snapshot")
        return snapshot()

    with monkeypatch.context() as patch:
        patch.setattr(video, "snapshot", watch)
        result = web.studio_transfer({"id": ident, "target": "video"})
    assert result["clips"] == 1
    assert result["project"] == project["id"]
    assert calls == []
    assert post({"action": "undo"})["clips"] == []


def test_video_import_rechecks_workspace_after_probe(setup, tmp_path, monkeypatch):
    import sys

    _, web = setup
    picture(tmp_path)
    ident = web.studio_assets("imagine")["assets"][0]["id"]
    post_routes(web)["/api/video"]({"action": "state"})
    video = web._video_studio
    module = sys.modules[type(video).__module__]
    probe = module.probe
    alternate = module.fresh()

    def changed(path):
        result = probe(path)
        video.call({"action": "new"})
        alternate["id"] = video.p["id"]
        return result

    monkeypatch.setattr(module, "probe", changed)
    with pytest.raises(ValueError, match="изменился"):
        web.studio_transfer({"id": ident, "target": "video"})
    assert video.p["id"] == alternate["id"]
    assert video.p["clips"] == []


def test_import_rejects_busy_before_copy(setup, tmp_path):
    _, web = setup
    picture(tmp_path)
    ident = web.studio_assets("imagine")["assets"][0]["id"]
    post_routes(web)["/api/video"]({"action": "state"})
    video = web._video_studio
    video.job = "active"
    try:
        with pytest.raises(ValueError, match="дождись"):
            web.studio_transfer({"id": ident, "target": "video"})
    finally:
        video.job = ""
    assert not list((tmp_path / "video" / "assets").glob("*"))


def test_music_project_browser_does_not_scan_audio_plugins(setup, monkeypatch):
    from modules.studio.music.piece import Piece

    app, web = setup
    music = app.registry.plugins["music"].instance
    saved = music.shelf.save(Piece("night", "Ночной трек", tempo=132.0))

    def expensive():
        raise AssertionError("Список проектов не должен загружать полную панель")

    monkeypatch.setattr(music, "_ace_ready", expensive)
    monkeypatch.setattr(music.presets, "catalog", expensive)
    result = get_routes(web, {"view": ["projects"]})["/api/music"]()
    assert set(result) == {"pieces", "templates"}
    assert result["templates"] and result["pieces"][0]["id"] == saved.id
    assert result["pieces"][0]["tempo"] == 132.0
    with pytest.raises(AssertionError, match="полную панель"):
        get_routes(web, {})["/api/music"]()
