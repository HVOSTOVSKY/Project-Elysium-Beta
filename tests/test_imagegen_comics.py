"""Exercise Imagine Comics through the desktop, local API and project files."""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_desktop():
    app = ROOT / "desktop/app"
    assert 'root.act("comics"' in (app / "ui/imagine.slint").read_text()
    assert '"comics" =>' in (app / "src/imagine.rs").read_text()


def test_plan():
    from types import SimpleNamespace

    from modules.studio.imagegen.studio import StudioMixin

    def reply(messages, schema, **opts):
        assert "пропал" in str(messages)
        return {"title": "Закладка", "cast": "Eliza", "place": "Library",
                "panels": [{"shot": "Empty book", "line": "Где?", "change": "book=gone", "actors": ""}]}

    studio = StudioMixin()
    studio.ctx = SimpleNamespace(llm=SimpleNamespace(chat_json=reply))
    got = studio.imagine_api({"action": "comic_plan", "idea": "Текст пропал", "count": 1})
    assert got.get("title") == "Закладка"
    assert "error" in studio.imagine_api({"action": "comic_plan", "_scope": "tg:7", "idea": "Текст пропал"})


def test_continuity(tmp_path):
    from modules.studio.imagegen.comics import story

    assert hasattr(story, "board"), "Нет разбивки на страницы и памяти сцен"
    plan = {"title": "Чай", "cast": "Ира | red hat", "place": "home", "panels": [
        {"shot": "A", "line": "Привет", "actors": "Ира", "change": "cup=whole"},
        {"shot": "B", "change": "cup=broken"}, {"shot": "C", "actors": "Ира"}]}
    book = story.board(plan, "Манга", 2)

    from modules.studio.imagegen.comics.book import Store, request

    assert len(book["pages"]) == 2
    assert book["pages"][0][0]["x"] > book["pages"][0][1]["x"]
    assert "broken" not in request(book, book["pages"][0][0])["prompt"]
    last = request(book, book["pages"][1][0])["prompt"]
    assert "broken" in last and "whole" not in last and "red hat" in last
    db = Store(tmp_path)
    db.save(book)
    a, b = db.read(), db.read()
    a["title"] = "Том 2"
    db.save(a)
    with pytest.raises(ValueError):
        db.save(b)
    assert db.read()["title"] == "Том 2"


def test_render(tmp_path, monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    import zipfile

    from modules.studio.imagegen.comics import book, story
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    data = story.board({"panels": [{"shot": "tea", "line": "Кто здесь?"}, {"shot": "Rain"}]}, per_page=1)
    db = book.Store(tmp_path)
    db.save(data)
    assert hasattr(book, "export"), "Нет экспорта главы"
    for ext in ("pdf", "cbz", "webp", "png", "zip"):
        book.export(db, data, tmp_path / ("out." + ext))
    with zipfile.ZipFile(tmp_path / "out.cbz") as f:
        assert f.namelist() == ["001.png", "002.png"]
    assert (tmp_path / "out.pdf").read_bytes().startswith(b"%PDF")
    assert QImage(str(tmp_path / "out/001.webp")).width() == 1200
    assert app


def test_batch():
    import time

    from modules.studio.imagegen.studio import StudioMixin

    class Studio(StudioMixin):
        def _runtime_problem(self):
            return ""

        def _translate(self, text):
            from modules.studio.imagegen.comics.batch import IN_BATCH
            assert not IN_BATCH.get()
            return "one" if text == "Луна" else text

        def _models_service(self):
            return None

        def _draw_in(self, scope, role, **kw):
            if kw["prompt"] == "two":
                assert kw["reference"] == "a.png" and kw["references"] == ["a.png"] and kw["edit"]
                assert "from_frames" not in kw
            return ("a.png", "ok") if kw["prompt"] == "one" else ("", "Сбой")

    f = Studio()
    f._jobs = {}
    d = {"action": "comic_batch", "frames": [{"prompt": p} for p in ("Луна", "two", "three")]}
    d["frames"][1]["from_frames"] = [1]
    assert "error" in f.imagine_api(d)
    d["frames"][1]["from_frames"] = [0]
    assert "error" in f.imagine_api(d | {"_scope": "tg:test"})
    r = f.imagine_api(d)
    assert "job" in r
    for _ in range(60):
        info = f.imagine_api({"action": "job", "job": r["job"]})
        if info["state"] != "идёт":
            break
        time.sleep(.03)
    assert info["state"] == "ошибка" and info["text"] == "Сбой"
    assert info["paths"] == ["a.png"]


def test_window_save(tmp_path, monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    monkeypatch.setenv("ELY_LOCALE", "ru")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from modules.studio.imagegen.comics.editor import Editor

    app = QApplication.instance() or QApplication([])
    window = Editor(tmp_path)
    window.words.setPlainText("Часы на стене")
    window.name.setText("Полночь")
    from PySide6.QtWidgets import QPushButton
    next(w for w in window.findChildren(QPushButton) if w.text() == "Сохранить").click()
    after = window.db.read()
    assert after["pages"][0][0]["shot"] == "Часы на стене"
    assert after["title"] == "Полночь"
    window.close()
    assert app


def test_switch_panel(tmp_path, monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from modules.studio.imagegen.comics.editor import Editor

    app = QApplication.instance() or QApplication([])
    window = Editor(tmp_path)
    window.words.setPlainText("Ветер листает страницы")
    window.layers.setCurrentRow(1)
    window.layers.setCurrentRow(0)
    assert window.words.toPlainText() == "Ветер листает страницы"
    window.close()
    assert app


def test_first_portrait(tmp_path):
    from modules.studio.imagegen.comics.book import Store, panels, request
    from modules.studio.imagegen.comics.story import board

    book = board({"cast": "Элиза | bob", "panels": [
        {"shot": "standing", "actors": "Элиза"}, {"shot": "running", "actors": "Элиза"}]})
    db = Store(tmp_path)
    first, second = panels(book)
    assert request(book, second, db, {first["id"]: 0})["from_frames"] == [0]
    first["src"] = "assets/first.png"
    assert request(book, second, db)["reference"] == str(tmp_path / first["src"])
    assert "reference" not in request(book, first, db)
    first["hidden"] = True
    assert "reference" not in request(book, second, db)
    book["cast"]["Элиза"]["refs"] = ["assets/hero.png"]
    first["hidden"] = False
    assert request(book, second, db)["references"] == [str(tmp_path / "assets/hero.png")]
    second["mode"] = "none"
    assert "reference" not in request(book, second, db)


def test_local_api_uses_current_profile(tmp_path, monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    from contextlib import closing
    from urllib.error import HTTPError

    from test_workstation_port import prepare

    from ely.app import App
    from ely.workstation import backend
    from modules.studio.imagegen.comics.dialogs import api

    cfg = prepare(tmp_path, monkeypatch, "local_web comfyui imagegen")
    cfg.locale = "ja"
    messages = []

    def reply(history, schema, **options):
        messages.extend(history)
        return {"title": "夜", "cast": "", "place": "pier", "panels": [
            {"shot": "Dusk", "line": "月", "change": "", "actors": ""}]}

    with closing(App(cfg)) as app, backend(app) as env:
        monkeypatch.setattr(app.llm, "chat_json", reply)
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        assert api("comic_plan", idea="桟橋", count=1)["title"] == "夜"
        assert "Japanese" in messages[0]["content"]
        with pytest.raises(ValueError):
            api("comic_plan", idea="桟橋", count=1, _scope="tg:2")
        monkeypatch.setenv("ELY_WORKSTATION_KEY", "wrong")
        with pytest.raises(HTTPError) as failure:
            api("comic_plan", idea="桟橋", count=1)
        assert failure.value.code == 403
        assert len(messages) == 2


def test_profile_language_preserves_book_keys(tmp_path, monkeypatch):
    pytest.importorskip("PySide6.QtWidgets")
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QPushButton

    from modules.studio.imagegen.comics.editor import Editor

    app = QApplication.instance() or QApplication([])
    for locale, save in [("en", "Save"), ("ja", "保存"), ("zh", "保存"), ("ru", "Сохранить")]:
        monkeypatch.setenv("ELY_LOCALE", locale)
        editor = Editor(tmp_path)
        try:
            editor.name.setText("月 · Луна")
            editor.words.setPlainText("Moonlight")
            buttons = {b.text(): b for b in editor.findChildren(QPushButton)}
            assert save in buttons
            buttons[save].click()
            saved = editor.status.text()
            editor.load(editor.db)
            opened = editor.status.text()
            if locale != "ru":
                assert "версия" not in saved + opened
            project = editor.db.read()
            assert project["style"] == "Манга"
            assert project["title"] == "月 · Луна"
            assert project["pages"][0][0]["shot"] == "Moonlight"
        finally:
            editor.close()
    assert app


def test_moss_scene_is_scoped_to_one_panel_even_on_failure(tmp_path):
    from types import SimpleNamespace

    from modules.studio.imagegen.comics import batch
    from modules.studio.imagegen.style_ref import style_strength

    ref = tmp_path / "scene.png"
    ref.touch()

    def render(scope, role, **opts):
        assert opts == {"prompt": "New view"}
        assert batch.condition(SimpleNamespace(base="Other"))
        req = SimpleNamespace(base="MOSS Image", edit=False, reference="")
        assert batch.condition(req) == ""
        assert req.style_refs == [str(ref)]
        assert req.style_strength == style_strength(.91)
        assert req.denoise == 1
        raise RuntimeError("cancelled")

    frame = {"prompt": "New view", "scene_refs": [str(ref)], "from_frames": [0], "hold_strength": .91}
    with pytest.raises(RuntimeError, match="cancelled"):
        batch.draw_frame(SimpleNamespace(_draw_in=render), "", frame, [str(ref)])
    assert batch.SCENE.get() is None


def test_manual_example_from_the_bundled_guide(tmp_path):
    pytest.importorskip("PySide6.QtWidgets")
    from modules.studio.imagegen.comics.book import Store, memory, panels, request
    from modules.studio.imagegen.comics.dialogs import manual
    from modules.studio.imagegen.comics.story import board

    text = (ROOT / "bundled_skills/image-prompting/SKILL.md").read_text()
    sample = text.split("```text\n", 1)[1].split("```", 1)[0]
    store = Store(tmp_path)
    store.save(board(manual(sample), per_page=1))
    chapter = store.read()
    first, second, third = panels(chapter)
    assert list(chapter["cast"]) == ["Mina"]
    assert memory(chapter, first) == "ticket: intact"
    assert memory(chapter, second) == "ticket: punched"
    assert memory(chapter, third) == ""
    assert "intact" not in request(chapter, second)["prompt"]
    assert "punched" not in request(chapter, third)["prompt"]
    assert all("Mina" in request(chapter, p)["prompt"] for p in (first, second, third))
    assert [
        item["text"]
        for page in chapter["pages"]
        for item in page
        if item["kind"] == "bubble"
    ] == ["Last ferry?", "All aboard!"]


def test_export_round_trip(tmp_path, monkeypatch):
    import zipfile

    import pytest

    pytest.importorskip("PySide6.QtPdf")

    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QColor, QImage
    from PySide6.QtPdf import QPdfDocument
    from PySide6.QtWidgets import QApplication

    from modules.studio.imagegen.comics import book, story

    app = QApplication.instance() or QApplication([])
    data = story.board({"panels": [{"shot": "one"}, {"shot": "two"}]},
                       style="Digital Manga", per_page=1, direct=False)
    store = book.Store(tmp_path / "source")
    colors = ("#993333", "#337799")
    for i, page in enumerate(data["pages"]):
        image = QImage(100, 100, QImage.Format_RGB32)
        image.fill(QColor(colors[i]))
        original = tmp_path / f"panel-{i}.png"
        assert image.save(str(original))
        page[0]["src"] = store.keep(original)
        page.append(book.item("panel", 0, 0, 1200, 1700, hidden=True, shot="hidden"))
    store.save(data)
    for ext in ("pdf", "png", "webp", "cbz", "zip"):
        book.export(store, data, tmp_path / ("chapter." + ext))
    pdf = QPdfDocument()
    assert pdf.load(str(tmp_path / "chapter.pdf")) == QPdfDocument.Error.None_
    assert pdf.pageCount() == 2
    with zipfile.ZipFile(tmp_path / "chapter.cbz") as cbz:
        for i in range(2):
            name = f"{i + 1:03}"
            images = [pdf.render(i, QSize(1200, 1700)), QImage.fromData(cbz.read(name + ".png"))]
            images += [QImage(str(tmp_path / "chapter" / (name + ext))) for ext in (".png", ".webp")]
            for image in images:
                assert image.size() == QSize(1200, 1700)
                actual = image.pixelColor(600, 850).getRgb()
                expected = QColor(colors[i]).getRgb()
                assert max(abs(a-b) for a, b in zip(actual, expected, strict=True)) < 10
    with zipfile.ZipFile(tmp_path / "chapter.zip") as archive:
        archive.extractall(tmp_path / "restored")
    restored = book.Store(tmp_path / "restored")
    pages = restored.read()["pages"]
    assert len(pages) == 2 and all(page[1]["hidden"] for page in pages)
    assert all(restored.asset(page[0]["src"]).is_file() for page in pages)
    assert app
