"""Check self-contained models with overlapping buffer references."""

import struct
import subprocess
import sys
from pathlib import Path

import pytest

from tools.eliza_vrm import split, write_glb
from tools.eliza_vrm_sparse import sparse_glb


def fixture(stride=12, *, zero=False, component=5126):
    doc = {
        "asset": {"version": "2.0"},
        "meshes": [{"primitives": [{"targets": [{"POSITION": 0}]}]}],
        "accessors": [
            {"bufferView": 0, "count": 2, "componentType": component, "type": "VEC3"},
            {"bufferView": 1, "count": 2, "componentType": 5126, "type": "VEC3"},
        ],
        "bufferViews": [{"byteStride": stride}, {"byteStride": 16, "target": 34962}],
    }
    vals = bytes(12) if zero else struct.pack("<3f", 1, 2, 3)
    return write_glb(doc, [bytes(stride) + vals + bytes(stride - 12), bytes(32)])


def test_strided_cli_preserves_other_attributes_and_refuses_overwrite(tmp_path):
    src, dst = tmp_path / "поза.vrm", tmp_path / "a.vrm"
    src.write_bytes(fixture(16))
    cmd = [sys.executable, "-I", "tools/eliza_vrm_sparse.py", str(src), str(dst)]
    result = subprocess.run(
        cmd, cwd=Path(__file__).resolve().parents[1], capture_output=True
    )
    assert result.returncode == 0, result.stderr
    data = dst.read_bytes()
    doc, views = split(data)
    kept = doc["bufferViews"][doc["accessors"][1]["bufferView"]]
    assert kept["byteStride"] == 16 and kept["target"] == 34962
    values = doc["accessors"][0]["sparse"]["values"]
    assert views[values["bufferView"]] == struct.pack("<3f", 1, 2, 3)
    assert sparse_glb(data)[0] == data
    assert (
        subprocess.run(
            cmd, cwd=Path(__file__).resolve().parents[1], capture_output=True
        ).returncode
        != 0
    )
    assert dst.read_bytes() == data and src.read_bytes() == fixture(16)


@pytest.mark.parametrize("options", [{"zero": True}, {"component": 5122}])
def test_unconverted_morph_keeps_its_own_data(options):
    source = fixture(**options)
    data, stats = sparse_glb(source)
    assert stats["accessors"] == 0
    assert data == source


def test_detect_truncated_bin_before_rewriting():
    with pytest.raises(ValueError):
        sparse_glb(fixture()[:-1])


def test_reject_out_of_bounds_accessor():
    doc, views = split(fixture())
    doc["accessors"][0]["count"] += 1
    with pytest.raises(ValueError):
        sparse_glb(write_glb(doc, views))
