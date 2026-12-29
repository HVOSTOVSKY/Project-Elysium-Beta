"""Exercise the local mesh studio without launching a model."""

import json
import struct
import sys
import time
from pathlib import Path

import pytest
from PIL import Image

from ely.core.heavy import heavy_job
from modules.studio.mesh3d.studio import Studio, options, verify_glb


def picture(root):
    path = root / "Элиза.png"
    Image.new("RGB", (80, 160), "purple").save(path)
    return str(path)


def wait(studio):
    for _ in range(300):
        state = studio.handle({"action": "state"})
        if not state["busy"]:
            return state
        time.sleep(0.02)
    raise AssertionError("Studio did not release the queue")


def test_order_and_limits(tmp_path):
    front = picture(tmp_path)
    views = {"back": front, "front": front, "right": front}
    result = options({"views": views, "seed": "0", "resolution": 512})
    assert list(result["views"]) == ["front", "back", "right"]
    assert result["seed"] == 0
    for bad in (
        {"views": {}},
        {"views": {"back": front}},
        {"views": {"front": "/etc/passwd"}},
        {"resolution": 1536},
        {"seed": -4},
        {"views": []},
        {"views": {"front": front, "x": front}},
    ):
        with pytest.raises(ValueError):
            options({"views": views, **bad})


def test_corrupt(tmp_path):
    file = tmp_path / "model.glb"
    for data in (
        b"glTF",
        b"glTF" + bytes(80),
        struct.pack("<4sIIII", b"glTF", 2, 24, 4, 0x4E4F534A) + b"{}  ",
    ):
        file.write_bytes(data)
        with pytest.raises(ValueError):
            verify_glb(file)


def test_exclusive_cancel_and_bad_output(tmp_path, monkeypatch):
    studio = Studio(tmp_path)
    request = {"action": "generate", "views": {"front": picture(tmp_path)}}
    monkeypatch.setattr(
        studio,
        "command",
        lambda job: [sys.executable, "-c", "import time;time.sleep(30)"],
    )
    with heavy_job(tmp_path, "busy"):
        studio.handle(request)
        assert "busy" in wait(studio)["error"]
    task = studio.handle(request)
    assert task["busy"] and task["id"]
    with pytest.raises(ValueError):
        studio.handle(request)
    with pytest.raises(ValueError):
        studio.handle({"action": "cancel", "id": "other"})
    studio.handle({"action": "cancel", "id": task["id"]})
    assert wait(studio)["phase"] == "cancelled"
    monkeypatch.setattr(studio, "command", lambda job: [sys.executable, "-c", "pass"])
    studio.handle(request)
    assert wait(studio)["error"]
    assert not list(tmp_path.rglob("*.glb"))


@pytest.mark.parametrize("engine", ["pixal3d", "trellis"])
def test_result_and_reopen(tmp_path, monkeypatch, engine):
    studio = Studio(tmp_path)
    spec = {
        "asset": {"version": "2.0"},
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "accessors": [
            {"count": 3, "componentType": 5126, "type": "VEC3", "bufferView": 0},
            {"count": 3, "componentType": 5125, "type": "SCALAR", "bufferView": 1},
        ],
        "bufferViews": [
            {"buffer": 0, "byteLength": 36},
            {"buffer": 0, "byteOffset": 36, "byteLength": 12},
        ],
        "buffers": [{"byteLength": 48}],
    }
    doc = json.dumps(spec).encode()
    doc += b" " * (-len(doc) % 4)
    data = struct.pack("<4sIIII", b"glTF", 2, len(doc) + 76, len(doc), 0x4E4F534A) + doc
    data += struct.pack("<II9f3I", 48, 0x004E4942, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 1, 2)
    monkeypatch.setattr(
        studio,
        "command",
        lambda job: [
            sys.executable,
            "-c",
            f"from pathlib import Path; Path('model.glb').write_bytes({data!r})",
        ],
    )
    params = (
        {"views": {"front": picture(tmp_path)}}
        if engine == "pixal3d"
        else {"engine": "trellis", "prompt": "a brass lantern"}
    )
    studio.handle({"action": "generate", **params})
    state = wait(studio)
    assert state["phase"] == "done", state
    assert state["engine"] == engine
    assert Path(state["result"]).name.lower().startswith(engine + "-")
    job = tmp_path / "mesh3d" / "jobs" / state["id"]
    config = json.loads((job / "request.json").read_text())
    if engine == "trellis":
        assert config["prompt"] == "a brass lantern" and "views" not in config
    else:
        assert (job / config["views"]["front"]).is_file()
    assert verify_glb(Path(state["result"])) == 1
    assert Studio(tmp_path).handle({"action": "state"})["result"] == state["result"]


def test_unfinished_download_and_invalid_request(tmp_path):
    studio = Studio(tmp_path)
    with pytest.raises(ValueError):
        studio.handle([])
    for name in (
        "runtime/bin/python",
        "upstream/pixal3d/__init__.py",
        "weights/pipeline_mv.json",
    ):
        file = studio.engine / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text("{}")
    with pytest.raises(ValueError, match="Pixal3D"):
        studio.command({"resolution": 512})


def test_route_and_plugin(tmp_path):
    from types import SimpleNamespace

    from modules.communications.local_web.routes import post_routes
    from modules.studio.mesh3d.plugin import MeshPlugin

    plugin = MeshPlugin()
    plugin.setup(
        SimpleNamespace(cfg=SimpleNamespace(paths=SimpleNamespace(home=tmp_path)))
    )

    class App:
        def plugin_of(self, name):
            assert name == "mesh3d"
            return plugin

        def __getattr__(self, name):
            return None

    route = post_routes(App())["/api/mesh3d"]
    assert route({"action": "state"})["phase"] == "idle"
    task = route({"action": "generate", "views": {"front": picture(tmp_path)}})
    assert task["busy"]
    assert "Pixal3D" in wait(plugin.studio)["error"]
    plugin.teardown()


def test_native_text_is_exclusive(tmp_path):
    data = {"engine": "trellis", "prompt": "  a ceramic owl  ", "seed": "0"}
    assert options(data) == {"engine": "trellis", "prompt": "a ceramic owl", "seed": 0}
    for extra in (
        {"engine": "unknown"},
        {"prompt": "  "},
        {"prompt": None},
        {"prompt": "a" * 1001},
        {"views": {"front": picture(tmp_path)}},
        {"seed": "-1"},
        {"resolution": 1024},
    ):
        with pytest.raises(ValueError):
            options({**data, **extra})
    with pytest.raises(ValueError):
        options({"views": {"front": picture(tmp_path)}, "prompt": "a clock"})
    studio = Studio(tmp_path)
    studio.handle({**data, "action": "generate"})
    assert "TRELLIS" in wait(studio)["error"]


def test_invalid_accessor_cannot_escape_buffer_view(tmp_path):
    spec = {
        "asset": {"version": "2.0"},
        "buffers": [{"byteLength": 48}],
        "bufferViews": [
            {"buffer": 0, "byteLength": 36},
            {"buffer": 0, "byteOffset": 36, "byteLength": 12},
        ],
        "accessors": [
            {"count": 3, "componentType": 5126, "type": "VEC3", "bufferView": 0},
            {"count": 6, "componentType": 5125, "type": "SCALAR", "bufferView": 1},
        ],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
    }
    doc = json.dumps(spec).encode()
    doc += b" " * (-len(doc) % 4)
    path = tmp_path / "invalid.glb"
    path.write_bytes(
        struct.pack("<4sIIII", b"glTF", 2, len(doc) + 76, len(doc), 0x4E4F534A)
        + doc
        + struct.pack("<II", 48, 0x004E4942)
        + bytes(48)
    )
    with pytest.raises(ValueError, match="accessor"):
        verify_glb(path)


def test_engine_state_rejects_partial_installations(tmp_path):
    studio = Studio(tmp_path)
    for root, name in [(studio.engine, "pipeline_mv.json"), (studio.trellis, "pipeline.json")]:
        (root / "weights").mkdir(parents=True)
        (root / "weights" / name).write_text("{}")
    state = studio.handle({"action": "state"})
    assert state["installed"] and not state["pixal_available"]
    assert not state["trellis_available"] and not state["pixal_high_available"]
    assert state["phase"] == "idle" and not state["busy"]


@pytest.mark.parametrize("pixal,trellis,high", [(True, False, False), (False, True, False), (True, True, True)])
def test_generator_modes_follow_launch_requirements(tmp_path, monkeypatch, pixal, trellis, high):
    studio = Studio(tmp_path)

    def validate(job):
        ready = trellis if job.get("engine") == "trellis" else high if job["resolution"] == 1024 else pixal
        if not ready:
            raise ValueError("Incomplete engine")
        return ["never-started"]

    monkeypatch.setattr(studio, "command", validate)
    state = studio.handle({"action": "state"})
    assert state["installed"]
    assert (state["pixal_available"], state["trellis_available"], state["pixal_high_available"]) == (pixal, trellis, high)
    assert studio.thread is None
