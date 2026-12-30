"""Keep the Imagine gallery usable when a library is moved or partly unavailable."""

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from modules.studio.imagegen.plugin import ImagegenPlugin


@pytest.fixture
def studio(tmp_path):
    plug = ImagegenPlugin()
    plug.dir = tmp_path / "Профиль" / "imagegen"
    plug._out().mkdir(parents=True)
    return plug


def photo(directory, name, *, scope="desktop:imagine", request=None, stamp=100):
    path = directory / name
    path.touch()
    os.utime(path, (stamp, stamp))
    if request is None:
        request = {"prompt": name, "seed": stamp, "model_path": "demo.safetensors"}
    path.with_suffix(".json").write_text(
        json.dumps({"scope": scope, "request": request}), encoding="utf-8"
    )
    return path


def link(path, target):
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip("Symbolic links unavailable")


def page(studio, **fields):
    reply = studio.imagine_api({"action": "gallery", **fields})
    assert "error" not in reply, reply
    return reply


@pytest.mark.parametrize(
    "case", ["missing", "directory", "redirect", "removed", "no_root"]
)
def test_unavailable_item(studio, tmp_path, monkeypatch, case):
    out = studio._out()
    valid = photo(out, "kept.png")
    other = out / "extra.webp"
    if case == "missing":
        link(other, tmp_path / "offline")
    if case == "directory":
        other.mkdir()
    if case == "redirect":
        link(other, photo(tmp_path, "other-profile.png"))
    if case == "removed":
        other.touch()
        original = Path.stat

        def stat(path, *args, **kw):
            if path == other:
                raise FileNotFoundError(path)
            return original(path, *args, **kw)

        monkeypatch.setattr(Path, "stat", stat)
        monkeypatch.setattr(Path, "lstat", lambda p: stat(p, follow_symlinks=False))
    if case == "no_root":
        monkeypatch.chdir(tmp_path)
        photo(tmp_path, "workspace.png")
        monkeypatch.setattr(studio, "_comfy", lambda: SimpleNamespace(output_dir=""))
    reply = page(studio)
    assert reply["total"] == 1
    assert [row["path"] for row in reply["images"]] == [str(valid)]
    assert reply["images"][0]["prompt"] == valid.name


@pytest.mark.parametrize("case", ["list", "loras", "symlink", "deep"])
def test_bad_metadata(studio, tmp_path, case):
    out = studio._out()
    good = photo(out, "ready.png", scope="telegram:72")
    second = photo(out, "other.png", scope="telegram:73", request=["bad"])
    card = second.with_suffix(".json")
    if case == "loras":
        second = photo(out, second.name, scope="telegram:73", request={"loras": 17})
    if case == "symlink":
        card.unlink()
        link(
            card,
            photo(tmp_path, "private.png", scope="telegram:72").with_suffix(".json"),
        )
    if case == "deep":
        card.write_text("[" * 2000 + "]" * 2000, encoding="utf-8")
    rows = page(studio)["images"]
    assert len(rows) == 2
    assert {row["prompt"] for row in rows} == {good.name, ""}
    assert [row["path"] for row in page(studio, _scope="telegram:72")["images"]] == [
        str(good)
    ]
    details = studio.imagine_api({"action": "passport", "path": str(second)})[
        "passport"
    ]
    assert isinstance(details.get("request", {}), dict)
    assert isinstance(details.get("request", {}).get("loras", []), list)
    if case == "symlink":
        assert not details


@pytest.mark.parametrize("alias", [False, True])
def test_shared_directory(studio, tmp_path, monkeypatch, alias):
    out = studio._out()
    comfy_dir = out
    if alias:
        comfy_dir = tmp_path / "comfy-output"
        link(comfy_dir, out)
    monkeypatch.setattr(studio, "_comfy", lambda: SimpleNamespace(output_dir=comfy_dir))
    generated = photo(out, "scene.png", scope="telegram:72", stamp=30)
    desktop = photo(out, "studio.png", stamp=20)
    raw = out / "workflow.png"
    raw.touch()
    os.utime(raw, (10, 10))
    reply = page(studio)
    assert reply["total"] == 3
    assert [row["path"] for row in reply["images"]] == [
        str(generated),
        str(desktop),
        str(raw),
    ]
    assert [row["by"] for row in reply["images"]] == ["чат", "студия", "ComfyUI"]
    assert page(studio, _scope="telegram:72")["images"] == reply["images"][:1]
    assert page(studio, by="ComfyUI")["images"] == reply["images"][2:]
    assert page(studio, by="студия")["images"] == reply["images"][1:2]
    for path in (generated, comfy_dir / generated.name):
        details = studio.imagine_api({"action": "passport", "path": str(path)})
        assert details["passport"]["request"]["prompt"] == generated.name
    assert studio.imagine_api({"action": "passport", "path": str(raw)}) == {
        "passport": {}
    }


def test_page_reads(studio, tmp_path, monkeypatch):
    out = studio._out()
    external = tmp_path / "external"
    external.mkdir()
    monkeypatch.setattr(studio, "_comfy", lambda: SimpleNamespace(output_dir=external))
    pictures = [
        photo(out, f"{n:02d}.png", scope=f"telegram:{72 + n % 2}", stamp=n)
        for n in range(15)
    ]
    other = photo(external, "other.jpg", scope="telegram:72", stamp=15)
    read = studio._passport_of
    opened = []

    def record(path):
        opened.append(path)
        return read(path)

    monkeypatch.setattr(studio, "_passport_of", record)
    reply = page(studio, offset=4, limit=3)
    assert reply["total"] == 16
    assert [r["path"] for r in reply["images"]] == [
        str(pictures[i]) for i in (11, 10, 9)
    ]
    assert opened == [pictures[i] for i in (11, 10, 9)]
    opened.clear()
    assert page(studio, offset=99, limit=3) == {"total": 16, "images": []}
    assert not opened
    mine = page(studio, offset=2, limit=2, _scope="telegram:72")
    assert mine["total"] == 8
    assert [r["path"] for r in mine["images"]] == [str(pictures[i]) for i in (10, 8)]
    assert other not in opened
    assert page(studio, by="ComfyUI")["images"][0]["path"] == str(other)
    assert page(studio, by="чат", offset=5, limit=2)["total"] == 15


@pytest.mark.parametrize(
    "case",
    [
        "copy",
        "move",
        "cached",
        "different_seed",
        "different_prompt",
        "wrong_folder",
        "different_name",
        "album",
        "other_chat",
        "no_metadata",
        "unreadable",
        "truncated",
        "empty_request",
    ],
)
def test_moved_last_drawing(studio, tmp_path, case):
    import shutil

    image = pytest.importorskip("PIL.Image")
    png = pytest.importorskip("PIL.PngImagePlugin")
    scope = "telegram:72"
    old_dir = tmp_path / "old" / "imagegen" / "out"
    old_dir.mkdir(parents=True)
    previous = old_dir / "imagine-703-2.png"
    request = {"prompt": "Harbor", "model_path": "demo.safetensors", "seed": 703}
    info = png.PngInfo()
    if case != "no_metadata":
        info.add_text(
            "elysium", json.dumps({"request": dict(request, edit_latent=None)})
        )
    image.new("RGB", (16, 16), "red").save(previous, pnginfo=info)
    current = studio._out() / previous.name
    shutil.copyfile(previous, current)
    if case == "move":
        previous.unlink()
    if case == "cached":
        studio._last_drawn = {scope: str(previous)}
    if case == "unreadable":
        current.write_bytes(b"unreadable")
    if case == "truncated":
        current.write_bytes(current.read_bytes()[:-16])
    if case == "empty_request":
        request = {}
    if case == "different_seed":
        request["seed"] = 27
    if case == "different_prompt":
        request["prompt"] = "Elsewhere"
    saved = previous
    if case == "wrong_folder":
        saved = tmp_path / "gallery" / previous.name
    if case == "different_name":
        saved = old_dir / "imagine-703.png"
    record = {
        "request": request,
        "path": str(saved),
        "scope": "telegram:73" if case == "other_chat" else scope,
        "local_only": case == "album",
    }
    sidecar = current.with_suffix(".json")
    raw = json.dumps(record)
    sidecar.write_text(raw)
    expected = str(current) if case in ("copy", "move", "cached") else ""
    assert studio.last_drawn(scope) == expected
    assert studio.last_drawn("telegram:99") == ""
    assert sidecar.read_text() == raw
