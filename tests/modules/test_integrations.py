import json
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from ely.core.scope import reset_scope, set_scope
from ely.core.store import Store
from modules.studio.video.plugin import VideoPlugin
from plugins.gamesmith.plugin import GameSmith
from plugins.imagine.plugin import Imagine


@pytest.mark.skipif(
    not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="FFmpeg"
)
def test_video_tool(tmp_path):
    plugin = VideoPlugin()
    plugin.setup(SimpleNamespace(home=tmp_path))
    video = plugin.inbox / "blue.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=160x120:d=0.6",
            "-c:v",
            "mpeg4",
            str(video),
        ],
        check=True,
    )
    plugin.video_edit("import", "blue.mp4")
    state = json.loads(plugin.video_edit("split", index=0, seconds=0.25))
    assert len(state["clips"]) == 2
    assert Path(plugin.video_edit("preview")).stat().st_size > 100
    with pytest.raises(ValueError):
        plugin.video_edit("import", "../projects")


def test_games(tmp_path, monkeypatch):
    folder = tmp_path / "steamapps"
    folder.mkdir()
    (folder / "appmanifest_10.acf").write_text('"appid" "10"\n"name" "Harbour"')
    monkeypatch.setattr("plugins.gamesmith.plugin.steam", lambda path: tmp_path)
    monkeypatch.setattr("plugins.gamesmith.plugin.compatibility", lambda path: False)
    client = GameSmith()
    ctx = SimpleNamespace(cfg=SimpleNamespace(raw_sections={}))
    with pytest.raises(ValueError):
        client.setup(ctx)
    client.teardown()
    monkeypatch.setattr("plugins.gamesmith.plugin.compatibility", lambda path: True)
    client.setup(ctx)
    assert json.loads(client.steam_games("har")) == {"10": "Harbour"}


def test_imagine_flow(tmp_path, monkeypatch):
    store = Store(tmp_path / "test.db")
    ctx = SimpleNamespace(store=store, cfg=SimpleNamespace(raw_sections={}))
    client = Imagine()

    def submit(url, data, **kwargs):
        assert url.endswith("/prompt")
        assert data["prompt"]["1"]["inputs"]["ckpt_name"] == "example"
        assert data["prompt"]["2"]["inputs"]["text"] == "forest"
        return {"prompt_id": "picture"}

    def read(url, **kwargs):
        if "/object_info/" in url:
            return {
                "CheckpointLoaderSimple": {
                    "input": {"required": {"ckpt_name": [["example"]]}}
                }
            }
        return {"picture": {"outputs": {"7": {"images": [{"filename": "forest.png"}]}}}}

    monkeypatch.setattr(
        "ely.dependencies.get_json", lambda *a, **kw: {"system": {}, "devices": []}
    )
    monkeypatch.setattr("plugins.imagine.plugin.get_json", read)
    monkeypatch.setattr("plugins.imagine.plugin.post_json", submit)
    client.setup(ctx)
    assert client.imagine("forest") == "picture"
    assert json.loads(client.imagine_status("picture"))["files"] == ["forest.png"]
    token = set_scope("guest")
    try:
        with pytest.raises(ValueError):
            client.imagine_status("picture")
    finally:
        reset_scope(token)
        store.db.close()
