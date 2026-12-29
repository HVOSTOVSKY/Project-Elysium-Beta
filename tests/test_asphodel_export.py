"""Round trip a synthetic rig through a reordered GLB with no production assets."""

import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pytest

from tools.eliza_vrm import split, write_glb

KEYS = [
    "あ",
    "い",
    "う",
    "え",
    "お",
    "笑い",
    "困る",
    "怒り",
    "びっくり",
    "まばたき",
    "なごみ",
    "ウィンク",
]


def rig():
    nodes = [
        {"name": "face", "mesh": 0},
        {"name": "hip"},
        {"name": "neck"},
        {"name": "fringe"},
        {"name": "tip"},
    ]
    preset = {"aa": {"morphTargetBinds": [{"node": 0, "index": 0, "weight": 1}]}}
    custom = {"hum": {"morphTargetBinds": [{"node": 0, "index": 1, "weight": 0.8}]}}
    vrm = {
        "specVersion": "1.0",
        "meta": {
            "name": "Test",
            "authors": ["Fixture"],
            "licenseUrl": "https://vrm.dev/licenses/1.0/",
        },
        "lookAt": {"type": "bone"},
        "firstPerson": {"meshAnnotations": [{"node": 0, "type": "auto"}]},
        "humanoid": {"humanBones": {"hips": {"node": 1}, "neck": {"node": 2}}},
        "expressions": {"preset": preset, "custom": custom},
    }
    physics = {
        "specVersion": "1.0",
        "colliders": [
            {
                "node": 1,
                "shape": {
                    "capsule": {"radius": 0.1, "offset": [0, 2, 0], "tail": [0, 3, 0]}
                },
            }
        ],
        "colliderGroups": [{"name": "hips", "colliders": [0]}],
        "springs": [
            {
                "name": "bangs",
                "center": 2,
                "joints": [{"node": 3}, {"node": 4}],
                "colliderGroups": [0],
            }
        ],
    }
    src = {
        "asset": {"version": "2.0"},
        "nodes": nodes,
        "scenes": [{"nodes": list(range(len(nodes)))}],
        "meshes": [{"extras": {"targetNames": KEYS}}],
        "bufferViews": [{}],
        "extensions": {"VRMC_vrm": vrm, "VRMC_springBone": physics},
    }
    dst = deepcopy(src)
    dst["nodes"].reverse()
    dst["nodes"][3]["translation"] = [0, 1, 0]
    dst["meshes"][0]["extras"]["targetNames"].reverse()
    dst["materials"] = [
        {"name": "Hair", "pbrMetallicRoughness": {}, "extensions": {"TEST": {}}}
    ]
    dst["extensions"] = {"TEST": {}}
    return src, dst


def test_rebind_complete_rig_without_changing_inputs(tmp_path):
    pytest.importorskip("scipy")
    src, dst = rig()
    original, edited, target = [
        tmp_path / name for name in ("rig.vrm", "改.glb", "out.vrm")
    ]
    original.write_bytes(write_glb(src, [b"data"]))
    edited.write_bytes(write_glb(dst, [b"mesh"]))
    before = original.read_bytes(), edited.read_bytes()
    cmd = [
        sys.executable,
        "-m",
        "tools.asphodel_vrm",
        str(original),
        str(edited),
        str(target),
    ]
    result = subprocess.run(
        cmd, cwd=Path(__file__).resolve().parents[1], capture_output=True
    )
    assert result.returncode == 0, result.stderr
    doc, views = split(target.read_bytes())
    assert views == [b"mesh"]
    assert "TEST" in doc["extensions"]
    vrm = doc["extensions"]["VRMC_vrm"]
    assert vrm["meta"] == src["extensions"]["VRMC_vrm"]["meta"]
    assert vrm["humanoid"]["humanBones"]["hips"]["node"] == 3
    assert vrm["firstPerson"]["meshAnnotations"][0]["node"] == 4
    custom = vrm["expressions"]["custom"]
    assert custom["hum"]["morphTargetBinds"] == [
        {"node": 4, "index": len(KEYS) - 2, "weight": 0.8}
    ]
    assert custom["v_fv"]["morphTargetBinds"][0]["node"] == 4
    assert (
        vrm["expressions"]["preset"]["aa"]["morphTargetBinds"][0]["index"]
        == len(KEYS) - 1
    )
    physics = doc["extensions"]["VRMC_springBone"]
    (spring,) = physics["springs"]
    assert spring["center"] == 2 and [j["node"] for j in spring["joints"]] == [1, 0]
    (collider,) = physics["colliders"]
    assert collider["node"] == 3
    assert collider["shape"]["capsule"]["offset"] == [0, 1, 0]
    assert collider["shape"]["capsule"]["tail"] == [0, 2, 0]
    assert {"TEST", "VRMC_materials_mtoon"} <= doc["materials"][0]["extensions"].keys()
    assert before == (original.read_bytes(), edited.read_bytes())
    previous = target.read_bytes()
    assert subprocess.run(cmd, capture_output=True).returncode != 0
    assert target.read_bytes() == previous


@pytest.mark.parametrize(
    "fault", ["duplicate", "missing", "negative_index", "incomplete", "broken_contact"]
)
def test_malformed_rig_never_writes_a_partial_export(tmp_path, fault):
    pytest.importorskip("scipy")
    from tools.asphodel_vrm import pack

    src, dst = rig()
    if fault == "duplicate":
        dst["nodes"].append({"name": "hip"})
    elif fault == "missing":
        dst["meshes"][0]["extras"]["targetNames"].remove("い")
    elif fault == "negative_index":
        src["extensions"]["VRMC_vrm"]["humanoid"]["humanBones"]["hips"]["node"] = -1
    elif fault == "incomplete":
        dst["nodes"].append({"name": "Petal00_0"})
    else:
        src["extensions"]["VRMC_springBone"]["springs"][0]["colliderGroups"] = [999]

    original, edited, target = [
        tmp_path / name for name in ("rig.vrm", "edited.glb", "out.vrm")
    ]
    original.write_bytes(write_glb(src, [b"data"]))
    edited.write_bytes(write_glb(dst, [b"mesh"]))
    with pytest.raises(ValueError):
        pack(original, edited, target)
    assert not target.exists()


def test_full_skirt_contact_rig_and_hair():
    pytest.importorskip("scipy")
    from tools.asphodel_vrm import assemble

    src, dst = rig()
    for doc in [src, dst]:
        next(node for node in doc["nodes"] if node["name"] == "fringe")["name"] = (
            "Bone_Hair_1"
        )
    physics = src["extensions"]["VRMC_springBone"]
    physics["colliderGroups"] = [{"name": str(i), "colliders": [0]} for i in range(4)]
    for i in range(16):
        for j in range(6):
            dst["scenes"][0]["nodes"].append(len(dst["nodes"]))
            dst["nodes"].append({"name": f"Petal{i:02}_{j}"})
    out = assemble(src, dst)
    chains = out["extensions"]["VRMC_springBone"]["springs"]
    assert len(chains) == 17
    assert all(group["colliderGroups"] == [0, 1, 2, 3] for group in chains[:16])
    assert len({joint["node"] for g in chains[:16] for joint in g["joints"]}) == 96
    assert all(j["stiffness"] == 1.05 for j in chains[-1]["joints"])
