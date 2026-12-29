"""Desktop and standalone preview commands must both refresh the same output."""

import subprocess
from pathlib import Path

import pytest

from modules.studio.design.plugin import render_png


@pytest.mark.parametrize(
    ("setting", "command", "extra"),
    [
        ("ELY_STUDIO", "--render-design", []),
        ("ELYSIUM_DESKTOP_RENDERER", "--dz-render", ["1"]),
    ],
)
def test_preview_refresh_and_failed_retry(
    tmp_path, monkeypatch, setting, command, extra
):
    monkeypatch.setenv("ELY_HOME", str(tmp_path))
    monkeypatch.delenv("ELYSIUM_DESKTOP_RENDERER", raising=False)
    monkeypatch.setenv(setting, "custom path")
    src, dst = tmp_path / "doc.json", tmp_path / "preview.png"
    src.write_text("{}", encoding="utf-8")
    dst.write_bytes(b"old")
    payload = b"\x89PNG\r\n\x1a\nupdated\0\0\0\0IEND\xaeB`\x82"

    def renderer(args, **kwargs):
        assert args[:3] == ["custom path", command, str(src)]
        assert args[4:] == extra
        preview = Path(args[3])
        assert not preview.exists()
        preview.write_bytes(payload)

    monkeypatch.setattr(subprocess, "run", renderer)
    assert render_png(str(src), str(dst))
    assert dst.read_bytes() == payload
    original = payload
    payload = b"\x89PNG\r\n\x1a\nbroken"
    assert not render_png(str(src), str(dst))
    assert dst.read_bytes() == original
    assert set(tmp_path.iterdir()) == {src, dst}


@pytest.mark.parametrize("failure", ["missing", "timeout", "invalid", "no_width"])
def test_deck_uses_existing_runtime_and_discards_partial_frames(tmp_path, monkeypatch, failure):
    import os
    from types import SimpleNamespace

    from modules.studio.design import deck

    source = tmp_path / "sandbox" / "deck.html"
    source.parent.mkdir()
    source.write_text("<html></html>")
    home = tmp_path / "design"
    saved = home / "slides-previous" / "1440-1.png"
    saved.parent.mkdir(parents=True)
    saved.write_bytes(b"kept")
    paths = [str(tmp_path / "custom path"), str(tmp_path / "second")]
    monkeypatch.setenv("NODE_PATH", os.pathsep.join(paths))
    monkeypatch.setattr(deck.shutil, "which", lambda name: name)
    seen = []

    def capture(args, **kw):
        seen.extend(kw["env"]["NODE_PATH"].split(os.pathsep))
        (kw["cwd"] / "1440-1.png").write_bytes(b"unfinished")
        if failure == "timeout":
            raise subprocess.TimeoutExpired(args, timeout=100)
        if failure == "no_width":
            row = b'{"frames": ["1.png", "2.png"], "notes": []}'
            return SimpleNamespace(returncode=0, stdout=b"[" + row + b"," + row + b"]")
        if failure == "invalid":
            return SimpleNamespace(returncode=0, stdout=b"[]")
        return SimpleNamespace(returncode=1, stderr=(
            b"Error: Cannot find module 'playwright-core'\nRequire stack:\n - local-path"
        ))

    monkeypatch.setattr(deck.subprocess, "run", capture)
    plugin = SimpleNamespace(home=home)
    if failure == "timeout":
        with pytest.raises(subprocess.TimeoutExpired):
            deck.inspect_deck(plugin, "deck.html", 0)
    else:
        result = deck.inspect_deck(plugin, "deck.html", 0)
        if failure == "missing":
            assert "playwright-core" in result and "NODE_PATH" in result
            assert "Require stack" not in result and "local-path" not in result
        else:
            assert "SHA256" not in result and result
    assert seen == [str(home / "runtime/node_modules"), *paths]
    assert os.environ["NODE_PATH"] == os.pathsep.join(paths)
    assert list(home.iterdir()) == [saved.parent]
    assert saved.read_bytes() == b"kept"
