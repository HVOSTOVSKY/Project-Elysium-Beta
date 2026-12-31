"""Check drawing context across chats, profile restarts and partial cache damage."""

import json
import logging
import time
from types import SimpleNamespace

import pytest

from modules.studio.imagegen import intent
from modules.studio.imagegen.plugin import ImagegenPlugin


def open_studio(home):
    cfg = SimpleNamespace(paths=SimpleNamespace(home=home), imagegen={}, comfyui={})
    studio = ImagegenPlugin()
    studio.setup(SimpleNamespace(cfg=cfg, log=logging.getLogger("recent"), store=None))
    return studio


@pytest.mark.parametrize("bad", [None, {}, [], "yesterday", 10**350, "inf", "NaN", "later"])
def test_one_bad_stamp_does_not_block_drawing_or_forget_other_chats(tmp_path, bad):
    home = tmp_path / "Профиль 東京"
    path = home / "imagegen/drawn.json"
    path.parent.mkdir(parents=True)
    now = time.time()
    if bad == "later":
        bad = now + 86400
    stamps = {"web-local": now - 20, "telegram:2": bad, "telegram:3": str(now - 30),
              "telegram:4": now - intent.RECENT_DRAW_SEC}
    path.write_text(json.dumps(stamps), encoding="utf-8")
    original = path.read_bytes()
    studio = open_studio(home)
    try:
        assert path.read_bytes() == original
        for scope in ("web-local", "telegram:3", "telegram:4", "telegram:5"):
            studio.remember_request({"scope": scope, "text": "Сделай фон чуть светлее"})
            assert (studio.draw_refusal(scope) is None) == (scope in {"web-local", "telegram:3"})
        studio.remember_request({"scope": "telegram:2", "text": "Нарисуй маяк у моря"})
        assert studio.draw_refusal("telegram:2") is None
        assert studio._drawn == {"web-local": now - 20, "telegram:3": now - 30}
    finally:
        studio.teardown()


@pytest.mark.parametrize("payload", [b"[]", b"null", b'{"one":', b"\xff", b"[" * 4000 + b"]" * 4000])
def test_broken_cache_does_not_disable_imagine(tmp_path, payload):
    path = tmp_path / "imagegen/drawn.json"
    path.parent.mkdir()
    path.write_bytes(payload)
    studio = open_studio(tmp_path)
    try:
        assert not studio._drawn
        assert path.read_bytes() == payload
    finally:
        studio.teardown()


def test_writers_keep_other_chats_but_not_expired_or_foreign_stamps(tmp_path):
    profile = tmp_path / "one"
    recent = profile / "imagegen/drawn.json"
    recent.parent.mkdir(parents=True)
    old = time.time() - intent.RECENT_DRAW_SEC - 100
    recent.write_text(json.dumps({"expired": old}), encoding="utf-8")
    first = open_studio(profile)
    second = open_studio(profile)
    other = open_studio(tmp_path / "two")
    try:
        for studio, scope in ((first, "web-local"), (other, "other"), (second, "telegram:2")):
            studio.remember_drawing({"source": "imagine", "scope": scope})
        second.remember_drawing({"source": "video", "scope": "video"})
        assert json.loads(recent.read_bytes()) == {
            "web-local": first._drawn["web-local"],
            "telegram:2": second._drawn["telegram:2"],
        }
        reopened = open_studio(profile)
        try:
            assert reopened._drawn == json.loads(recent.read_bytes())
            assert set(other._drawn) == {"other"}
        finally:
            reopened.teardown()
    finally:
        first.teardown()
        second.teardown()
        other.teardown()


def test_failed_drawing_cache_replace_preserves_last_file(tmp_path, monkeypatch):
    from pathlib import Path

    path = tmp_path / "imagegen/drawn.json"
    studio = open_studio(tmp_path)
    try:
        studio.remember_drawing({"source": "imagine", "scope": "old"})
        saved = path.read_bytes()
        replace = Path.replace

        def fail(source, target):
            if target == path:
                raise OSError("volume full")
            return replace(source, target)

        with monkeypatch.context() as patch:
            patch.setattr(Path, "replace", fail)
            studio.remember_request({"scope": "new", "text": "Нарисуй маяк у моря"})
            studio.remember_drawing({"source": "imagine", "scope": "new"})
        assert path.read_bytes() == saved
        assert "already produced" in studio.draw_refusal("new")
        assert not list(path.parent.glob(".saving-*"))
        studio.remember_drawing({"source": "imagine", "scope": "next"})
        assert set(json.loads(path.read_bytes())) == {"old", "new", "next"}
    finally:
        studio.teardown()


def test_disk_read_error_during_merge_keeps_unseen_chats(tmp_path, monkeypatch):
    from pathlib import Path

    studio = open_studio(tmp_path)
    path = tmp_path / "imagegen/drawn.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"elsewhere": time.time()}), encoding="utf-8")
    saved = path.read_bytes()
    read = Path.read_text

    def fail(file, *args, **kwargs):
        if file == path:
            raise PermissionError("drive temporarily offline")
        return read(file, *args, **kwargs)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(Path, "read_text", fail)
            studio.remember_drawing({"source": "imagine", "scope": "here"})
            cold = open_studio(tmp_path)
            cold.teardown()
        assert path.read_bytes() == saved
        studio.remember_drawing({"source": "imagine", "scope": "again"})
        assert set(json.loads(path.read_bytes())) == {"here", "elsewhere", "again"}
    finally:
        studio.teardown()


def test_clock_rollback_cannot_block_new_requests_or_allow_unrelated_edits(tmp_path, monkeypatch):
    from modules.studio.imagegen import plugin

    now = time.time()
    clock = SimpleNamespace(time=lambda: now)
    monkeypatch.setattr(plugin, "time", clock)
    studio = open_studio(tmp_path)
    try:
        scope = "web-local"
        studio.remember_request({"scope": scope, "text": "Нарисуй маяк"})
        studio.remember_drawing({"source": "imagine", "scope": scope})
        assert "already produced" in studio.draw_refusal(scope)
        now -= 120
        studio.remember_request({"scope": scope, "text": "Нарисуй горы"})
        assert studio.draw_refusal(scope) is None
        studio.remember_request({"scope": scope, "text": "Сделай светлее"})
        assert "not asked" in studio.draw_refusal(scope)
    finally:
        studio.teardown()
