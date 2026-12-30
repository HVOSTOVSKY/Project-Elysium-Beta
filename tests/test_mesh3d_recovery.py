"""Verify gallery recovery and geometry using disposable outputs."""

import json
import struct
from pathlib import Path

import pytest

from modules.studio.mesh3d.studio import Studio, verify_glb


def triangle(indices=(0, 1, 2), code=5125, stride=12, coords=(0, 0, 0)):
    packed = b"".join(
        struct.pack("<3f", *point).ljust(stride, b"\xff")
        for point in (coords, (1, 0, 0), (0, 1, 0))
    )
    stream = struct.pack("<3" + {5121: "B", 5123: "H", 5125: "I"}[code], *indices)
    binary = packed + stream
    spec = {
        "asset": {"version": "2.0"},
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "accessors": [
            {"count": 3, "componentType": 5126, "type": "VEC3", "bufferView": 0},
            {"count": 3, "componentType": code, "type": "SCALAR", "bufferView": 1},
        ],
        "bufferViews": [
            {"buffer": 0, "byteLength": len(packed), "byteStride": stride},
            {"buffer": 0, "byteOffset": len(packed), "byteLength": len(stream)},
        ],
        "buffers": [{"byteLength": len(binary)}],
    }
    doc = json.dumps(spec).encode()
    doc += b" " * (-len(doc) % 4)
    binary += b"\0" * (-len(binary) % 4)
    header = struct.pack(
        "<4sIIII", b"glTF", 2, len(doc) + len(binary) + 28, len(doc), 0x4E4F534A
    )
    return header + doc + struct.pack("<II", len(binary), 0x004E4942) + binary


def gallery(home, engine):
    uid = "5a" * 8
    root = home / "mesh3d"
    model = root / "exports" / f"{engine}-{uid}.glb"
    model.parent.mkdir(parents=True)
    preview = root / "jobs" / uid / "preview.png"
    preview.parent.mkdir(parents=True)
    preview.touch()
    receipt = root / "latest.json"
    receipt.write_text(
        json.dumps(
            {
                "engine": engine.lower(),
                "id": uid,
                "phase": "done",
                "busy": False,
                "triangles": 1,
                "result": "previous.glb",
                "status": "ready",
                "seed": 42,
                "preview": "previous.png",
            }
        )
    )
    return model, preview, receipt


@pytest.mark.parametrize("engine", ["Pixal3D", "TRELLIS"])
@pytest.mark.parametrize("problem", ["truncated", "missing", "wrong-count"])
def test_reopen_requires_a_complete_matching_export(tmp_path, engine, problem):
    model, preview, receipt = gallery(tmp_path, engine)
    if problem == "truncated":
        model.write_bytes(triangle()[:-1])
    elif problem == "wrong-count":
        model.write_bytes(triangle())
        receipt.write_text(
            json.dumps({**json.loads(receipt.read_text()), "triangles": 9})
        )
    before = receipt.read_bytes()
    state = Studio(tmp_path).handle({"action": "state"})
    assert state["phase"] != "done" and state["error"]
    assert not state["busy"] and not state["result"] and not state.get("preview")
    assert receipt.read_bytes() == before
    model.write_bytes(triangle())
    receipt.write_text(json.dumps({**json.loads(receipt.read_text()), "triangles": 1}))
    restored = Studio(tmp_path).handle({"action": "state"})
    assert restored["phase"] == "done" and restored["seed"] == 42
    assert Path(restored["result"]) == model and Path(restored["preview"]) == preview


@pytest.mark.parametrize("code", [5121, 5123, 5125])
@pytest.mark.parametrize("stride", [12, 16])
def test_geometry_indices_are_checked_against_vertex_count(tmp_path, code, stride):
    path = tmp_path / "output.glb"
    path.write_bytes(triangle(code=code, stride=stride))
    assert verify_glb(path) == 1
    previous = path.stat().st_size
    path.write_bytes(triangle(indices=(0, 1, 3), code=code, stride=stride))
    assert path.stat().st_size == previous
    with pytest.raises(ValueError):
        verify_glb(path)


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")])
def test_geometry_rejects_nonfinite_positions(tmp_path, value):
    path = tmp_path / "output.glb"
    path.write_bytes(triangle(coords=(1, value, 0), stride=16))
    with pytest.raises(ValueError):
        verify_glb(path)


def test_geometry_failure_keeps_previous_export_on_restart(tmp_path, monkeypatch):
    model, _, receipt = gallery(tmp_path, "TRELLIS")
    model.write_bytes(triangle())
    before = receipt.read_bytes()
    studio = Studio(tmp_path)
    monkeypatch.setattr(studio, "command", lambda config: ["fixture"])

    def broken(folder, command):
        (folder / "model.glb").write_bytes(triangle(indices=(1, 2, 900)))

    monkeypatch.setattr(studio, "execute", broken)
    try:
        studio.handle({"action": "generate", "engine": "trellis", "prompt": "A lamp"})
        studio.thread.join(timeout=5)
        state = studio.handle({"action": "state"})
        assert not state["busy"] and state["phase"] == "error" and not state["result"]
        assert receipt.read_bytes() == before
        assert list(model.parent.iterdir()) == [model]
        assert Studio(tmp_path).handle({"action": "state"})["result"] == str(model)
    finally:
        studio.close()


def test_studio_verifies_only_when_needed_and_detects_replaced_model(
    tmp_path, monkeypatch
):
    from unittest.mock import Mock

    model, _, _ = gallery(tmp_path, "Pixal3D")
    model.write_bytes(triangle())
    verify = Mock(wraps=verify_glb)
    monkeypatch.setattr(Studio.__module__ + ".verify_glb", verify)
    studio = Studio(tmp_path)
    verify.assert_not_called()
    for _ in range(3):
        assert studio.handle({"action": "state"})["result"] == str(model)
    verify.assert_called_once_with(model)
    replacement = tmp_path / "other.glb"
    replacement.write_bytes(triangle(indices=(0, 1, 4)))
    replacement.replace(model)
    broken = studio.handle({"action": "state"})
    assert broken["error"] and not broken["result"] and not broken.get("preview")
    model.write_bytes(triangle())
    restored = studio.handle({"action": "state"})
    assert not restored["error"] and restored["result"] == str(model)
    model.unlink()
    assert not studio.handle({"action": "state"})["result"]


@pytest.mark.parametrize(
    "problem",
    [
        '"seconds":NaN',
        '"seconds":1e999',
        '"status":"other"',
        '"seed":"yesterday"',
        "link",
    ],
)
def test_bad_receipt_cannot_break_status_or_supply_a_foreign_result(tmp_path, problem):
    model, _, receipt = gallery(tmp_path, "TRELLIS")
    model.write_bytes(triangle())
    if problem == "link":
        foreign = tmp_path / "other.json"
        receipt.rename(foreign)
        receipt.symlink_to(foreign)
    elif problem.startswith('"seed"'):
        receipt.write_text(receipt.read_text().replace('"seed": 42', problem))
    else:
        receipt.write_text(receipt.read_text()[:-1] + ", " + problem + "}")
    before = receipt.read_bytes()
    state = Studio(tmp_path).handle({"action": "state"})
    json.dumps(state, allow_nan=False, ensure_ascii=False).encode()
    assert state["error"] and not state["result"] and not state.get("preview")
    assert receipt.read_bytes() == before


def test_receipt_restores_only_current_profile_fields(tmp_path):
    model, preview, receipt = gallery(tmp_path, "Pixal3D")
    model.write_bytes(triangle())
    data = json.loads(receipt.read_text())
    data["old_project"] = "previous-profile"
    data.pop("triangles")
    receipt.write_text(json.dumps(data))
    state = Studio(tmp_path).handle({"action": "state"})
    assert not state["error"] and "old_project" not in state
    assert state["triangles"] == 1 and state["seed"] == 42
    assert state["result"] == str(model) and state["preview"] == str(preview)
