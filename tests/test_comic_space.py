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


def test_missing_model_does_not_block_saving_text(setup):
    s = setup
    key = s.call("create", idea="Старая библиотека", count=1, model="one")["key"]
    s.tasks.pop()()
    rev = s.call("open", key=key)["rev"]
    s.studio.registry.models = lambda: []
    edited = s.call("save", key=key, rev=rev, slot=0, model="one", line="Она закрыта.")
    assert "error" not in edited
    assert edited["model"] == "one" and edited["frames"][0]["line"] == "Она закрыта."
    assert "error" in s.call("save", key=key, rev=edited["rev"], model="unknown")
    assert "error" in s.call("render", key=key, rev=edited["rev"])
    assert not s.tasks and not s.frames


@pytest.mark.parametrize("model", ["one", "two"])
def test_missing_frame_after_transfer_can_be_drawn_again(setup, tmp_path, model):
    s = setup
    key = s.call("create", idea="Утро", count=3, per=3, model=model)["key"]
    s.tasks.pop()()
    rev = s.call("open", key=key)["rev"]
    s.call("render", key=key, rev=rev)
    s.tasks.pop()()
    path = tmp_path / "comics" / key / "book.json"
    data = json.loads(path.read_text())
    layers = [p for page in data["pages"] for p in page if p["kind"] == "panel"]
    absent = "assets/" + "0" * 32 + ".png"
    layers[0]["src"] = absent
    path.write_text(json.dumps(data))
    before = path.read_bytes()
    view = s.call("open", key=key)
    assert [f["ready"] for f in view["frames"]] == [False, True, True]
    assert view["done"] == 2 and view["note"]
    assert s.call("sheet", key=key, slot=0)["jpeg"]
    assert path.read_bytes() == before
    assert "error" not in s.call("render", key=key, rev=view["rev"])
    s.tasks.pop()()
    assert len(s.frames) == 4
    final = s.call("open", key=key)
    assert final["done"] == 3 and not final["note"]
    assert s.call("preview", key=key, slot=0)["jpeg"]
    after = json.loads(path.read_text())
    updated = [p for page in after["pages"] for p in page if p["kind"] == "panel"]
    assert updated[1:] == layers[1:]
    assert updated[0]["history"][:-1] == layers[0]["history"]


def test_moss_uses_the_rebuilt_frame_as_a_reference(setup, tmp_path):
    s = setup
    key = s.call("create", idea="Дом у реки", count=2, model="two")["key"]
    s.tasks.pop()()
    s.call("render", key=key, rev=s.call("open", key=key)["rev"], slot=0)
    s.tasks.pop()()
    folder = tmp_path / "comics" / key
    next((folder / "assets").glob("*.png")).unlink()
    view = s.call("open", key=key)
    assert "error" not in s.call("render", key=key, rev=view["rev"])
    s.tasks.pop()()
    assert s.call("open", key=key)["done"] == 2
    assert len(s.frames) == 3 and s.frames[-1][1][0] == [str(tmp_path / "frame2.png")]


def test_lost_picture_is_not_cleared_by_an_unrelated_edit(setup, tmp_path):
    s = setup
    key = s.call("create", idea="Вечер", count=2, model="one")["key"]
    s.tasks.pop()()
    s.call("render", key=key, rev=s.call("open", key=key)["rev"], slot=0)
    s.tasks.pop()()
    folder = tmp_path / "comics" / key
    picture = next((folder / "assets").glob("*.png"))
    backup = picture.read_bytes()
    picture.unlink()
    view = s.call("open", key=key)
    assert not view["done"]
    assert "error" not in s.call("save", key=key, slot=1, line="Погас свет.", rev=view["rev"])
    picture.write_bytes(backup)
    recovered = s.call("open", key=key)
    assert recovered["done"] == 1 and recovered["frames"][0]["ready"]
    assert recovered["frames"][1]["line"] == "Погас свет."
    assert not s.tasks and len(s.frames) == 1


def test_chapters_across_a_single_book(setup, tmp_path):
    s = setup
    key = s.call("create", idea="Дверь", count=18, per=6, model="one")["key"]
    s.tasks.pop()()

    def view():
        return s.call("open", key=key)

    one = view()
    s.call("save", key=key, rev=one["rev"], slot=17, line="Три ключа")
    s.call("render", key=key, rev=view()["rev"], slot=17)
    s.tasks.pop()()
    path = tmp_path / "comics" / key / "book.json"
    first = json.loads(path.read_bytes())
    for number in [2, 3]:
        before = view()
        s.call(
            "chapter",
            key=key,
            rev=before["rev"],
            idea=f"Дверь {number}",
            count=18,
            per=6,
        )
        assert view()["busy"] and view()["count"] == 18 * number
        s.tasks.pop()()
        saved = json.loads(path.read_bytes())
        assert saved["pages"][:3] == first["pages"]
        assert (
            saved["title"] == first["title"]
            and saved["cast"]["A"] == first["cast"]["A"]
        )
        assert "long coat" in str(s.calls[-6][0])
        if number == 2:
            assert "Три ключа" in str(s.calls[-6][0])
        assert "изменилась" in s.call("chapter", key=key, rev=before["rev"], idea="Stale")["error"]
    assert len(s.call("shelf")["books"]) == 1
    assert [ch["slot"] for ch in view()["chapters"]] == [0, 18, 36]
    assert [f["chapter"] for f in view()["frames"]] == [1] * 18 + [2] * 18 + [3] * 18
    assert view()["done"] == 1 and view()["planned"] == 54
    s.call("render", key=key, rev=view()["rev"])
    s.tasks.pop()()
    assert view()["done"] == 54 and len(s.frames) == 54
    assert view()["frames"][-1]["page"] == 9


def test_chapters_can_resume_after_restart(setup, tmp_path):
    s = setup
    key = s.call("create", idea="Start", count=1)["key"]
    s.tasks.pop()()
    first = s.call("open", key=key)
    chat = s.studio.ctx.llm.chat_json

    def interrupted(*args, **kwargs):
        if len(s.calls) >= 2:
            raise TimeoutError()
        return chat(*args, **kwargs)

    s.studio.ctx.llm.chat_json = interrupted
    s.call("chapter", key=key, rev=first["rev"], idea="Winter", count=5)
    s.tasks.pop()()
    s.studio._comic_books.clear()
    s.studio._jobs.clear()
    partial = s.call("open", key=key)
    assert partial["planned"] == 4 and partial["count"] == 6
    assert "error" in s.call("chapter", key=key, rev=partial["rev"], idea="Discard?")
    s.studio.ctx.llm.chat_json = chat
    s.call("continue", key=key, rev=partial["rev"])
    s.tasks.pop()()
    complete = s.call("open", key=key)
    assert complete["planned"] == complete["count"] == 6 and s.calls[-1][1] == 2
    assert first["frames"][0] == complete["frames"][0]
    assert "Winter" in str(s.calls[-1][0])


def test_six_chapters_render_in_two_batches(setup):
    s = setup
    key = s.call("create", idea="A", count=21, model="one")["key"]
    s.tasks.pop()()
    for idx in range(2, 7):
        rev = s.call("open", key=key)["rev"]
        s.call("chapter", key=key, rev=rev, idea=f"Volume {idx}", count=21)
        s.tasks.pop()()
    book = s.call("open", key=key)
    assert book["planned"] == book["count"] == 126
    for count in (120, 126):
        s.call("render", key=key, rev=book["rev"])
        s.tasks.pop()()
        book = s.call("open", key=key)
        assert len(s.frames) == book["done"] == count, book["note"]
    assert len(book["chapters"]) == 6


def test_missing_chapter_boundary_preserves_old_pages(setup, tmp_path):
    s = setup
    key = s.call("create", idea="One", count=3)["key"]
    s.tasks.pop()()
    rev = s.call("open", key=key)["rev"]
    s.call("chapter", key=key, rev=rev, idea="Two", count=3)
    s.tasks.clear()
    s.studio._jobs.clear()
    s.studio._comic_books.clear()
    path = tmp_path / "comics" / key / "book.json"
    saved = json.loads(path.read_bytes())
    del saved["space"]["pending"]
    path.write_text(json.dumps(saved))
    original = path.read_bytes()
    response = s.call("continue", key=key, rev=saved["rev"])
    assert "error" in response
    assert not s.tasks and path.read_bytes() == original


def test_direction_failure_keeps_first_batch_and_restores_only_remaining_panels(setup):
    s = setup
    s.studio.ctx.cfg.locale = "ru"
    calls = []

    def chat(messages, schema, **kwargs):
        calls.append(schema)
        if "panels" in schema["properties"]:
            bad = len(calls) > 1
            row = {"shot": "wide" if bad else "A hand pushes the glass door open at dusk.",
                   "change": "door=opens into the library", "actors": "A",
                   "line": "Maybe теперь?" if bad else "Уже здесь."}
            return {"title": "Ключ", "place": "Library", "cast": "A | long coat",
                    "panels": [dict(row) for _ in range(schema["properties"]["panels"]["minItems"])]}
        if len(calls) == 3:
            return None
        return {"shot_1": "A hand holds a folded map in the deserted hall.",
                "line_1": "Может, сейчас?"}

    s.studio.ctx.llm.chat_json = chat
    key = s.call("create", idea="Ключ", count=4, per=3, model="one")["key"]
    s.tasks.pop()()
    first = s.call("open", key=key)
    assert len(calls) == 3 and first["planned"] == 3 and "реплик" in first["note"]
    s.call("continue", key=key, rev=first["rev"])
    s.tasks.pop()()
    final = s.call("open", key=key)
    assert len(calls) == 5 and final["frames"][:3] == first["frames"]
    assert final["frames"][3]["line"] == "Может, сейчас?"
    s.call("render", key=key, rev=final["rev"])
    s.tasks.pop()()
    assert len(s.frames) == 4
    assert "folded map" in s.frames[-1][0]["prompt"] and "сейчас" not in s.frames[-1][0]["prompt"]


@pytest.mark.parametrize("model", ["two", "sakura"])
def test_reference_anchors_work_with_queue_and_reopening(setup, tmp_path, model):
    from pathlib import Path

    from modules.studio.imagegen import qwen21

    s = setup
    s.studio.registry.models().append(NS(name="sakura", title="Sakura", base=qwen21.BASE))
    shelf = s.call("shelf")
    assert next(m for m in shelf["models"] if m["name"] == model)["scene"]
    key = s.call("create", idea="Туман", count=3, per=3, model=model)["key"]
    s.tasks.pop()()
    opened = s.call("open", key=key)
    s.call("render", key=key, rev=opened["rev"])
    s.tasks.pop()()
    assert len(s.frames) == 3
    assert s.frames[0][1][0] == []
    for frame, scene in s.frames[1:]:
        assert frame["model"] == model
        assert scene[0] == [str(tmp_path / "frame1.png")]
        assert "Image 1" in frame["prompt"] and "A" in frame["prompt"]
        assert "pose" in frame["prompt"]
    opened = s.call("open", key=key)
    s.call("render", key=key, rev=opened["rev"], slot=2)
    s.tasks.pop()()
    assert len(s.frames) == 4 and s.frames[3][1][0]
    assert (tmp_path / "comics" / key) in Path(s.frames[3][1][0][0]).parents


def test_identity_map_does_not_reuse_a_stranger_or_a_hand_detail(tmp_path):
    from modules.studio.imagegen.comics import book, story

    plan = {"cast": "Mina | brown eyes\nKai | short hair\nRio | silver hair", "panels": [
        {"actors": "Rio", "shot": "Rio walks into a room."},
        {"actors": "Mina", "shot": "Close-up of a hand holding a pen."},
        {"actors": "Mina", "shot": "Mina looks at a letter."},
        {"actors": "Kai, Mina", "shot": "Kai wears a new red coat, Mina smiles."},
    ]}
    b = story.board(plan, direct=False)
    b["cast"]["Kai"]["refs"] = ["assets/kai.png"]
    panels = list(book.panels(b))
    opts = book.request(b, dict(panels[-1], mode="scene"), book.Store(tmp_path),
                        {p["id"]: idx for idx, p in enumerate(panels)})
    assert opts["from_frames"] == [2]
    assert opts["scene_refs"] == [str(tmp_path / "assets/kai.png")]
    assert "Image 1: Mina" in opts["prompt"] and "Image 2: Kai" in opts["prompt"]
    assert "Rio" not in opts["prompt"] and "new red coat" in opts["prompt"]


def test_qwen_scene_uses_canvas_and_regular_edit_stays_source_sized(tmp_path, monkeypatch):
    import sys
    from contextlib import nullcontext

    from modules.studio.imagegen import qwen21, reference

    calls = []
    req = NS(base=qwen21.BASE, edit=False, reference="", prompt="test", negative="",
             width=512, height=320, style_refs=[], edit_latent=None)
    refs = [str(tmp_path / "a.png"), str(tmp_path / "b.png")]
    token = batch.SCENE.set((refs, .74))
    try:
        assert not batch.condition(req)
    finally:
        batch.SCENE.reset(token)
    assert req.style_refs == refs
    monkeypatch.setattr(reference, "load_image", lambda path, **kw: calls.append((path, kw)) or path)
    monkeypatch.setitem(sys.modules, "torch", NS(inference_mode=nullcontext))
    monkeypatch.setitem(sys.modules, "comfy_extras", NS())

    def encode(*args, **kwargs):
        assert kwargs["vae"] is vae
        assert list(kwargs["images"].values()) == refs
        return ("pos", "neg", {"samples": NS(shape=(1, 64, 44, 32))})

    vae = object()
    monkeypatch.setitem(sys.modules, "comfy_extras.nodes_qwen", NS(TextEncodeQwenImage21=NS(execute=encode)))
    assert qwen21.encode(None, req, vae) == ("pos", "neg")
    assert calls[0][1]["canvas"] == (512, 320)
    assert (req.width, req.height) == (512, 320) and req.edit_latent is None
    req.edit, req.reference, req.references, req.style_refs = True, refs[0], refs, []
    calls.clear()
    qwen21.encode(None, req, vae)
    assert not calls[0][1].get("canvas") and (req.width, req.height) == (512, 704)
