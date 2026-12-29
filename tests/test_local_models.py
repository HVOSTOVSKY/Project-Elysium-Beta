"""Run the offline model tools on tiny inputs with no network or external weights."""

import subprocess
import sys
from pathlib import Path

import pytest


def model(path, depth, offset, *, skip=None):
    gguf = pytest.importorskip("gguf")
    np = pytest.importorskip("numpy")
    writer = gguf.GGUFWriter(path, arch="llama")
    try:
        writer.add_block_count(depth)
        writer.add_embedding_length(8)
        writer.add_head_count(2)
        writer.add_head_count_kv(2)
        writer.add_feed_forward_length(16)
        writer.add_token_list(["one", "two"])
        if depth > 2:
            writer.add_uint32("llama.nextn_predict_layers", depth - 2)
        for i in range(depth):
            if i != skip:
                writer.add_tensor(
                    f"blk.{i}.weight", np.full((8, 8), offset + i, dtype=np.float32)
                )
        writer.write_header_to_file()
        writer.write_kv_data_to_file()
        writer.write_tensors_to_file()
    finally:
        writer.close()


def test_graft_copies_only_predictor_blocks(tmp_path):
    gguf = pytest.importorskip("gguf")
    target, donor, out = [tmp_path / f"{n}.gguf" for n in ("source", "donor", "out")]
    model(target, 2, 10)
    model(donor, 4, 20)
    cmd = [sys.executable, "tools/mtp_graft.py", str(target), str(donor), str(out)]
    run = subprocess.run(cmd, capture_output=True)
    assert run.returncode == 0, run.stderr
    with out.open("rb") as f:
        before = f.read()
    result = gguf.GGUFReader(out)
    assert [float(t.data[0, 0]) for t in result.tensors] == [10, 11, 22, 23]
    assert result.get_field("llama.block_count").contents() == 4
    assert subprocess.run(cmd, capture_output=True).returncode != 0
    assert out.read_bytes() == before


def test_missing_base_block_is_rejected(tmp_path):
    target, donor, out = [tmp_path / f"{n}.gguf" for n in ("source", "donor", "out")]
    model(target, 2, 10, skip=1)
    model(donor, 4, 20)
    cmd = [sys.executable, "tools/mtp_graft.py", str(target), str(donor), str(out)]
    assert subprocess.run(cmd, capture_output=True).returncode != 0
    assert set(tmp_path.iterdir()) == {target, donor}


def test_voice_rejects_reference_as_output(tmp_path, monkeypatch):
    from tools import cosyvoice_smoke as tool

    clip = tmp_path / "ref.wav"
    clip.write_bytes(b"source")
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setattr(
        sys,
        "argv",
        ["voice", "--model", "test", "--reference", str(clip), "--out", str(clip)],
    )
    from types import SimpleNamespace

    import numpy as np

    model = SimpleNamespace(
        sample_rate=24000,
        inference_zero_shot=lambda *a, **kw: [{"tts_speech": np.ones((1, 8))}],
    )
    monkeypatch.setitem(
        sys.modules,
        "torch",
        SimpleNamespace(
            set_num_threads=lambda n: None,
            cat=lambda rows, dim: np.concatenate(rows, axis=dim),
        ),
    )
    monkeypatch.setitem(
        sys.modules,
        "torchaudio",
        SimpleNamespace(save=lambda path, *a: Path(path).write_bytes(b"render")),
    )
    monkeypatch.setitem(
        sys.modules, "soundfile", SimpleNamespace(read=lambda path: (np.ones(8), 24000))
    )
    monkeypatch.setitem(
        sys.modules,
        "cosyvoice.cli.cosyvoice",
        SimpleNamespace(AutoModel=lambda **kw: model),
    )
    with pytest.raises(ValueError, match="reference"):
        tool.main()
    assert clip.read_bytes() == b"source"
