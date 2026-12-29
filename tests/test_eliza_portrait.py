"""Eliza's desktop, web and messaging portraits."""

import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_portraits():
    face = (ROOT / "desktop/app/assets/eliza-face.png").read_bytes()
    assert face == (ROOT / "modules/communications/local_web/static/eliza-face.png").read_bytes()
    telegram = (ROOT / "docs/branding/eliza-telegram.png").read_bytes()
    assert face != telegram
    for data in (face, telegram):
        assert data.startswith(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR")
        width, height = struct.unpack_from(">II", data, 16)
        assert 512 <= width == height <= 2048


if __name__ == "__main__":
    test_portraits()
