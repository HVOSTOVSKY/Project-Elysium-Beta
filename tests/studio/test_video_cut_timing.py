"""Verify the order of actual frames, including cuts across render batches."""

import subprocess
import threading

import pytest

from modules.studio.video.render import probe, render


@pytest.mark.parametrize(
    "lengths,expected",
    [
        ([1 / 24] * 12, "RGB" * 4),
        ([0.042] * 13, "RGB" * 4 + "R"),
        ([0.1] * 15, "RRGGGBBRRRGGBBRRRGGBBBRRGGBBBRRGGGBB"),
        ([0.25] * 3, "RRRRRRGGGGGGBBBBBB"),
    ],
)
def test_colors_land_on_their_timeline_frames(tmp_path, lengths, expected):
    palette = []
    for color in ("red", "lime", "blue"):
        path = tmp_path / f"{color}.png"
        subprocess.run(
            [
                "ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                f"color={color}:s=32x32", "-frames:v", "1", str(path),
            ],
            check=True,
            timeout=10,
        )
        palette.append(probe(path))
    clips = [dict(palette[i % 3], duration=t) for i, t in enumerate(lengths)]
    path = tmp_path / "sequence.mp4"
    render({"format": 2, "clips": clips, "fade": False}, path, True, threading.Event())
    colors = subprocess.check_output(
        [
            "ffmpeg", "-v", "error", "-i", str(path), "-vf", "scale=1:1,format=rgb24",
            "-fps_mode", "passthrough", "-f", "rawvideo", "-",
        ],
        timeout=15,
    )
    frames = [colors[i:i + 3] for i in range(0, len(colors), 3)]
    assert "".join("RGB"[pixel.index(max(pixel))] for pixel in frames) == expected
    assert probe(path)["length"] == pytest.approx(len(expected) / 24, abs=0.001)
    assert [c["duration"] for c in clips] == lengths


def test_frame_rounding_does_not_shift_attached_audio(tmp_path):
    from array import array

    path = tmp_path / "tone.mp4"
    subprocess.run(
        [
            "ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
            "color=blue:s=48x48:r=24:d=1", "-f", "lavfi", "-i",
            "sine=frequency=1000:sample_rate=48000:duration=1", str(path),
        ],
        check=True,
        timeout=15,
    )
    blank = {"kind": "blank", "duration": 0.1, "sound": False, "gain": 0}
    clips = [blank, dict(probe(path), duration=0.1), blank]
    out = tmp_path / "out.mp4"
    render({"format": 0, "clips": clips, "fade": False}, out, True, threading.Event())
    samples = array("h")
    samples.frombytes(
        subprocess.check_output(
            ["ffmpeg", "-v", "error", "-i", str(out), "-ac", "1", "-ar", "48000", "-f", "s16le", "-"],
            timeout=15,
        )
    )
    # 100 ms starts at sample 4800, while the second frame boundary is sample 4000.
    assert 13500 < len(samples) < 16000
    assert max(map(abs, samples[4120:4560])) < 250
    assert max(map(abs, samples[5100:5600])) > 1500
    assert max(map(abs, samples[9150:9400])) > 1500
    assert max(map(abs, samples[9900:10400])) < 250
