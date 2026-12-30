"""Exercise the shared storyboard through both client boundaries."""
import json
from contextlib import nullcontext
from types import SimpleNamespace as NS

import pytest

from modules.communications.local_web.telegram_studio import TelegramStudio
from modules.studio.imagegen.comics import batch
from modules.studio.imagegen.studio import StudioMixin


@pytest.fixture
def setup(tmp_path, monkeypatch):
    from PIL import Image

    tasks, calls, frames = [], [], []
    studio = StudioMixin()
    models = [NS(name="one", title="Blue", base="SDXL 1.0"), NS(name="two", title="Blue", base="MOSS Image")]
    studio.registry = NS(models=lambda: models)
    studio._setting = lambda *args: ""
    studio._entry_of = lambda key: next((m for m in models if m.name == key), None)
    studio._runtime_problem = lambda: ""
    studio._models_service = lambda: None
    loan = nullcontext()
    loan.taken = False
    monkeypatch.setattr(batch, "VramLoan", lambda *a, **kw: loan)
    monkeypatch.setattr(batch.creative, "submit", lambda key, kind, scope, run, cancel: tasks.append(run))

    def chat(messages, schema, **opts):
        count = schema["properties"]["panels"]["minItems"]
        calls.append((messages, count))
        return {"title": "Ключ", "place": "Library", "cast": "A | long coat",
                "panels": [{"shot": "Door", "actors": "A", "line": "Здесь", "change": ""}] * count}

    studio.ctx = NS(cfg=NS(paths=NS(home=tmp_path)), llm=NS(chat_json=chat))

    def draw(*args, **kwargs):
        frames.append((kwargs, batch.SCENE.get()))
        dest = tmp_path / f"frame{len(frames)}.png"
        Image.new("RGB", (64, 80), "#9881ba").save(dest)
        return str(dest), ""

    studio._draw_in = draw

    def call(op, **data):
        return studio.imagine_api({"action": "comic_space", "op": op, **data})

    return NS(tasks=tasks, calls=calls, frames=frames, studio=studio, call=call)


def test_resume_after_timeout_and_single_panel_conflict(setup, tmp_path):
    s = setup
    original = s.studio.ctx.llm.chat_json

    def slow(*args, **kw):
        if s.calls:
            raise RuntimeError("Model request deadline exceeded")
        return original(*args, **kw)

    s.studio.ctx.llm.chat_json = slow
    key = s.call("create", idea="Ключ", count=7, per=3, style="Manhwa", model="one")["key"]
    assert not s.calls
    s.tasks.pop()()
    first = s.call("open", key=key)
    assert 0 < first["planned"] < 7 and not first["busy"]
    assert "врем" in first["note"].lower()
    s.studio.ctx.llm.chat_json = original
    s.call("continue", key=key, rev=first["rev"])
    s.tasks.pop()()
    b = s.call("open", key=key)
    assert b["planned"] == 7 and sum(n for _, n in s.calls) == 7
    assert all(1 <= n <= 3 for _, n in s.calls)
    assert "Door" in str(s.calls[-1][0])
    assert b["model"] == "one" and len(b["frames"]) == 7
    updated = s.call("save", key=key, rev=b["rev"], slot=0, shot="Entrance", line="Сюда")
    assert updated["frames"][0]["line"] == "Сюда"
    assert "error" in s.call("save", key=key, rev=b["rev"], slot=0, shot="Stale")
    assert (tmp_path / "comics" / key / "book.json").exists()
    assert s.call("shelf")["books"][0]["key"] == key


@pytest.mark.parametrize("model", ["one", "two"])
def test_render_uses_chosen_model_and_saves_without_polling(setup, tmp_path, model):
    s = setup
    key = s.call("create", idea="Ключ", count=2, model=model)["key"]
    s.tasks.pop()()
    rev = s.call("open", key=key)["rev"]
    s.call("render", key=key, rev=rev)
    assert s.call("open", key=key)["busy"]
    assert "error" in s.call("render", key=key, rev=rev)
    s.tasks.pop()()
    book = json.loads((tmp_path / "comics" / key / "book.json").read_text())
    assert s.call("open", key=key)["note"] == ""
    assert len(s.frames) == 2
    assert all(f["model"] == model for f, _ in s.frames)
    assert bool(s.frames[1][1]) == (model == "two")
    assert all(p["src"] for page in book["pages"] for p in page if p["kind"] == "panel")
    assert s.call("preview", key=key, slot=1)["jpeg"].startswith("/9j/")
    assert "error" in s.call("render", key=key, rev=book["rev"], model="missing")


def test_private_comics(setup, tmp_path):
    s = setup
    web = TelegramStudio()
    web._imagine_call = s.studio.imagine_api
    task = {"action": "comic_space", "op": "shelf", "_scope": "", "path": "/tmp/other"}
    assert "error" in s.studio.imagine_api(dict(task, _scope="tg:22"))
    with pytest.raises(PermissionError):
        web.telegram_studio({"owner": False}, task)
    result = web.telegram_studio({"owner": True}, task)
    assert len(result["models"]) == 2
    assert "error" in s.call("open", key="../private")
    assert "error" in s.call("create", idea=" ", count=1)
    assert not s.tasks


def test_queued_stop_restart_and_sheet(setup):
    s = setup
    key = s.call("create", idea="Station", count=4, per=2)["key"]
    assert s.call("stop", key=key)["busy"]
    s.tasks.pop()()
    assert not s.calls
    s.studio._jobs.clear()
    s.studio._comic_books.clear()
    draft = s.call("open", key=key)
    assert not draft["busy"] and not draft["planned"]
    s.call("continue", key=key, rev=draft["rev"])
    s.tasks.pop()()
    rev = s.call("open", key=key)["rev"]
    assert "error" in s.call("render", key=key, rev=rev)
    assert "error" in s.call("save", key=key, rev=rev, line="No slot")
    assert "error" in s.call("render", key=key, rev=rev, model="one", slot=40)
    b = s.call("open", key=key)
    assert b["model"] == "" and b["rev"] == rev
    saved = s.call("save", key=key, rev=rev, slot=2, model="one", line="Тик-так")
    assert saved["frames"][2]["line"] == "Тик-так"
    sheet = s.call("sheet", key=key, slot=3)
    assert sheet["jpeg"].startswith("/9j/")
    assert [v["line"] for v in sheet["bubbles"]] == ["Тик-так", "Здесь"]
    s.studio.registry.models().pop(0)
    assert "error" in s.call("render", key=key, rev=saved["rev"])
    assert not s.tasks


@pytest.mark.parametrize("failure", ["timeout", "truncated", "missing_panels"])
def test_single_retry_preserves_progress_and_cast(setup, failure):
    s = setup
    original = s.studio.ctx.llm.chat_json
    attempted = []

    def slow(messages, schema, **opts):
        attempted.append(schema["properties"]["panels"]["minItems"])
        if len(attempted) == 1:
            if failure == "truncated":
                return None
            if failure == "missing_panels":
                return {"panels": []}
            raise TimeoutError
        result = original(messages, schema, **opts)
        result.pop("cast")
        return result

    s.studio.ctx.llm.chat_json = slow
    key = s.call("create", idea="Лестница", count=3, per=3, model="one")["key"]
    s.tasks.pop()()
    book = s.call("open", key=key)
    assert attempted == [3, 1, 1, 1]
    assert book["planned"] == 3
    s.call("render", key=key, rev=book["rev"], slot=1)
    s.tasks.pop()()
    assert s.call("open", key=key)["done"] == 1


def test_comic_client_labels_match_the_loaded_profile():
    import tomllib
    from pathlib import Path

    from ely.i18n import LANGUAGES, pack

    for lang in LANGUAGES:
        desktop = tomllib.loads((Path(__file__).resolve().parents[1] / "locales" / f"{lang}.toml").read_text("utf8"))
        labels = pack(lang)["mini"]
        keys = {name for name in desktop["workstation"] if name.startswith("comic_")}
        assert {"comic_tab", "comic_plan", "comic_continue", "comic_discard"} <= keys
        for name in keys:
            assert labels[name] == desktop["mini"][name] and labels[name].strip()


def test_drawing_resumes_after_interruption_without_replacing_first_frame(setup):
    s = setup
    key = s.call("create", idea="Ключ", count=3, model="two")["key"]
    s.tasks.pop()()
    draw = s.studio._draw_in

    def interrupted(*args, **kwargs):
        if s.frames:
            return "", "offline"
        return draw(*args, **kwargs)

    s.studio._draw_in = interrupted
    s.call("render", key=key, rev=s.call("open", key=key)["rev"])
    s.tasks.pop()()
    first = s.call("open", key=key)
    assert not first["busy"] and first["done"] == 1 and first["note"]
    s.studio._draw_in = draw
    s.studio._jobs.clear()
    s.studio._comic_books.clear()
    s.call("render", key=key, rev=first["rev"])
    s.tasks.pop()()
    assert s.call("open", key=key)["done"] == 3
    assert len(s.frames) == 3
    assert s.frames[1][1][0][0].endswith(".png")


def test_advanced_editor_rejects_incomplete_draft(setup, tmp_path):
    pytest.importorskip("PySide6")
    from modules.studio.imagegen.comics.book import Store
    from modules.studio.imagegen.comics.work import Workshop

    s = setup
    key = s.call("create", idea="Ключ", count=6)["key"]
    store = Store(tmp_path / "comics" / key)
    before = store.path.read_bytes()
    editor = Workshop()
    with pytest.raises(ValueError, match="раскадровк"):
        editor.load(store)
    assert store.path.read_bytes() == before


@pytest.mark.parametrize("change", ["drop_page", "copy_page", "add_page"])
def test_reopen_after_changing_pages_in_layers(setup, tmp_path, monkeypatch, change):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtWidgets import QApplication

    from modules.studio.imagegen.comics.editor import Editor

    s = setup
    key = s.call("create", idea="Вокзал", model="one", count=4, per=2)["key"]
    s.tasks.pop()()
    before = s.call("open", key=key)
    monkeypatch.setenv("ELY_COMIC_BOOK", key)
    app = QApplication.instance() or QApplication([])
    editor = Editor(tmp_path / "comics")
    try:
        assert app and editor.db.root.name == key
        getattr(editor, change)()
    finally:
        editor.close()
    current = s.call("open", key=key)
    expected = {"drop_page": 2, "copy_page": 6, "add_page": 5}[change]
    assert current["planned"] == current["count"] == expected
    assert s.call("shelf")["books"][0]["count"] == expected
    assert "error" in s.call("save", key=key, slot=0, rev=before["rev"], line="Старая версия")
    assert not s.call("save", key=key, slot=2 if change == "add_page" else 0,
                      rev=current["rev"], shot="Station").get("error")


def test_hidden_panel_is_not_a_drawing_target(setup, tmp_path):
    from modules.studio.imagegen.comics.book import Store

    s = setup
    key = s.call("create", idea="Ключ", model="one", count=3, per=3)["key"]
    s.tasks.pop()()
    store = Store(tmp_path / "comics" / key)
    book = store.read()
    first, second = book["pages"][0][:2]
    first["hidden"] = True
    store.save(book)
    current = s.call("open", key=key)
    assert current["planned"] == current["count"] == 2
    assert current["frames"][0]["id"] == second["id"]
    changed = s.call("save", key=key, rev=current["rev"], slot=0, shot="Open door", line="Вход")
    s.call("render", key=key, rev=changed["rev"], slot=0)
    s.tasks.pop()()
    first, second = store.read()["pages"][0][:2]
    assert first["hidden"] and not first["src"] and first["shot"] == "Door"
    assert second["src"] and second["shot"] == "Open door"
    assert s.call("sheet", key=key, slot=0)["bubbles"][0]["line"] == "Вход"
    assert s.call("preview", key=key, slot=0)["jpeg"]
