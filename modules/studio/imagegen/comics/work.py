"""Coordinate editing, undo, generation, review and export."""
import copy
import secrets
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from .book import Store, export, panels, record, request
from .dialogs import api, creation, manual, repair, small
from .labels import tr
from .planning import series
from .story import board


class Done(QObject):
    ready = Signal(object, object)


class Workshop:
    def prepare(self):
        self.pending = None
        self.waiting = False
        self.done = Done(self)
        self.done.ready.connect(self.received)
        self.follow = False
        self.checked = set()
        self.snapshots = []
        self.redos = []

    def busy(self, msg=""):
        self.waiting = bool(msg)
        self.tabs.setDisabled(self.waiting)
        self.top.setDisabled(self.waiting)
        self.side.setDisabled(self.waiting)
        self.view.setInteractive(not self.waiting)
        self.stop.setEnabled(bool(self.pending))
        if self.pending and not msg:
            self.top.setDisabled(True)
            self.side.setDisabled(True)
            self.tabs.setDisabled(True)
            self.view.setInteractive(False)
        if msg:
            self.status.setText(tr(msg))

    def async_call(self, label, work, then):
        self.busy(label)
        def run():
            try:
                result = work()
            except Exception as error:
                self.done.ready.emit(None, str(error))
            else:
                self.done.ready.emit(then, result)
        threading.Thread(target=run, daemon=True).start()

    def received(self, fn, value):
        if fn is None:
            self.busy()
            self.status.setText(tr("Ошибка") + " · " + value[:170])
            self.stop.setEnabled(bool(self.pending))
            return
        self.busy()
        self.guard(lambda: fn(value))

    def new_book(self):
        cfg = creation(self)
        if not cfg:
            return
        raw, mode, fmt, count, per, auto, direct, floating, hero, desc, ref, look = cfg
        def create(plan):
            data = board(plan, fmt, per, direct=direct, floating=floating)
            data["idea"] = raw
            data["model"] = self.model.currentText() if self.model.currentText() != tr("Авто") else ""
            db = Store(self.home / secrets.token_hex(7))
            if hero:
                card = data["cast"].setdefault(hero, {"refs": [], "lora": "", "desc": ""})
                card["desc"] = desc or card["desc"]
                if ref:
                    card["refs"] = [db.keep(ref)]
            if look:
                data["style_ref"] = db.keep(look)
            db.save(data)
            self.load(db)
            if auto:
                self.generate("all")
        if mode == 2:
            create(manual(raw))
        else:
            options = {"idea": raw, "script": mode == 1, "count": count, "direct": direct,
                       "per": per, "style": fmt, "cast": f"{hero} | {desc}" if hero else ""}
            self.async_call("Элиза пишет раскадровку…",
                            lambda: series(lambda d: api("comic_plan", **d), options), create)

    def load(self, db):
        data = db.read()
        if "plan" in data.get("space", {}):
            raise ValueError("Сначала завершите раскадровку в Imagine Comics")
        self.db, self.book = db, data
        self.page = 0
        self.selected = self.first()
        self.snapshots.clear()
        self.redos.clear()
        self.pending = data.get("pending")
        self.render()
        self.status.setText(tr("Открыта версия") + " " + str(data["rev"]))
        if self.pending:
            self.poll()

    def save(self):
        self.db.save(self.book)
        self.status.setText(tr("Сохранено   ·   версия") + " " + str(self.book["rev"]))

    def remember(self):
        self.snapshots.append(copy.deepcopy(self.book))
        self.snapshots = self.snapshots[-35:]
        self.redos.clear()

    def restore(self, data):
        data["rev"] = self.book["rev"]
        data.pop("pending", None)
        self.book = data
        self.page = min(self.page, len(data["pages"])-1)
        self.changed()

    def undo(self, redo=False):
        src, dst = (self.redos, self.snapshots) if redo else (self.snapshots, self.redos)
        if src:
            dst.append(copy.deepcopy(self.book))
            self.restore(src.pop())

    def history(self):
        folder = self.db.root / "history"
        options = [p.stem for p in sorted(folder.glob("*.json"), reverse=True)]
        if not options:
            return self.status.setText(tr("Нет более ранних версий"))
        choice, ok = QInputDialog.getItem(self, tr("Версии"), tr("Восстановить версию"), options, 0, False)
        if ok:
            self.remember()
            self.restore(self.db.read(folder / (choice + ".json")))
        return None

    def choose_project(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Открыть книгу"), str(self.home), tr("Книга (book.json)"))
        if path:
            self.load(Store(Path(path).parent))

    def publish(self):
        self.apply()
        choice, ok = QInputDialog.getItem(self, tr("Экспорт главы"), tr("Формат"),
                                          ["PDF", "CBZ", "PNG", "WebP", tr("ZIP · проект со слоями")], 0, False)
        if ok:
            ext = choice.split()[0].lower()
            folder = self.db.root / "exports"
            folder.mkdir(exist_ok=True)
            path = folder / f"chapter-{self.book['rev']}.{ext}"
            if ext in ("png", "webp"):
                path = folder / f"chapter-{self.book['rev']}-{ext}.{ext}"
            result = export(self.db, self.book, path)
            self.status.setText(tr("Экспорт") + " · " + result.name)
            self.open_dir(result.parent)

    def generate(self, group, override=None):
        if self.pending:
            return self.poll()
        targets = [self.current()] if group == "one" else [
            p for p in panels(self.book) if not p["src"] and not p["hidden"] and
            (group == "all" or p in self.rows())]
        if not targets:
            return self.status.setText(tr("Пустых панелей нет. Для новой версии выбери один кадр."))
        if any(p["kind"] != "panel" for p in targets):
            raise ValueError("Выбери панель в списке слоёв")
        if group == "one":
            self.checked.clear()
        if self.confirm.isChecked():
            targets = targets[:1]
        review = self.review.isChecked()
        if review:
            targets = targets[:1]
        queued = {p["id"]: i for i, p in enumerate(targets[:120])}
        from ..style_ref import family
        bases = getattr(self, "model_bases", {})
        chosen = self.book["model"]
        if not chosen and bases and any(p.get("mode") == "scene" for p in targets):
            chosen = next((k for k, v in bases.items() if family(v) == "moss"), next(iter(bases)))
        frames = []
        for panel in targets[:120]:
            if panel.get("mode") == "scene" and chosen in bases and family(bases[chosen]) != "moss":
                panel = dict(panel, mode="none")
            frames.append(override or request(dict(self.book, model=chosen), panel, self.db, queued))
        if any(not p["shot"].strip() for p in targets):
            raise ValueError("Заполни описание пустых кадров")
        if group == "one" and not override and targets[0]["src"]:
            frames[0]["seed"] = secrets.randbelow(2**30)+1
        def started(data):
            self.remember()
            self.pending = {"job": data["job"], "ids": [p["id"] for p in targets[:120]],
                                "frames": frames, "done": 0, "review": review, "group": group}
            self.book["pending"] = self.pending
            self.save()
            self.poll()
        self.async_call("Передаю кадры в Imagine…", lambda: api("comic_batch", frames=frames), started)
        return None

    def poll(self):
        if not self.pending:
            return
        task = self.pending
        count = len(task["ids"])
        self.async_call(f"Imagine   ·   {task['done']}/{count}   ·   {tr(task.get('stage', ''))}",
                        lambda: api("job", job=task["job"]), self.progress)

    def progress(self, info):
        task = self.pending
        lookup = {p["id"]: p for p in panels(self.book)}
        paths = info["paths"]
        for i in range(task["done"], len(paths)):
            if task.get("training"):
                card = self.book["cast"][task["training"]]
                card["lora"] = Path(paths[i]).name + ":0.7"
            else:
                p = lookup[task["ids"][i]]
                record(self.db, p, paths[i], task["frames"][i])
                self.selected = p["id"]
                self.page = next(n for n, page in enumerate(self.book["pages"]) if p in page)
            task["done"] = i+1
            self.save()
            self.render()
        if info["state"] == "идёт":
            task["stage"] = info.get("text") or ("В очереди" if info.get("position") else "Идёт генерация")
            self.busy(f"Imagine   ·   {task['done']}/{len(task['ids'])}   ·   {tr(task['stage'])}")
            QTimer.singleShot(2300, self.poll)
            return
        self.pending = None
        self.busy()
        self.book.pop("pending", None)
        self.save()
        self.stop.setEnabled(False)
        self.status.setText(f"{tr(info['state']).capitalize()} · {len(paths)}   {info.get('text', '')[:160]}")
        if info["state"] != "готово" or task.get("training"):
            return
        if task["review"]:
            self.judge(lookup[task["ids"][0]], task["group"])
        elif task["group"] != "one" and not self.confirm.isChecked() and len(paths) == 120:
            self.generate(task["group"])

    def cancel(self):
        if not self.pending:
            return
        if not self.waiting:
            if QMessageBox.question(self, "Отключиться", "Убрать потерянную задачу из проекта? "
                                    "Готовые кадры останутся в галерее.") == QMessageBox.Yes:
                self.pending = None
                self.book.pop("pending", None)
                self.save()
                self.busy()
            return
        try:
            api("comic_stop", job=self.pending["job"])
            self.pending["stage"] = "Остановка после текущего кадра"
            self.pending["review"] = False
        except OSError as exc:
            self.status.setText(str(exc))

    def judge(self, panel, group="one"):
        opts = request(self.book, panel, self.db)
        if not panel["src"]:
            raise ValueError("Сначала нарисуй кадр")
        refs = opts.get("scene_refs", opts.get("references", []))
        imgs = [small(path) for path in refs[:3]]
        imgs.append(small(self.db.asset(panel["src"])))
        def done(v):
            panel.update(note=f"{v['score']}/5 · {v['note']}", fix=v.get("fix", ""))
            self.changed()
            self.status.setText(panel["note"])
            if v["score"] < 4 and v.get("fix") and group != "one" and panel["id"] not in self.checked:
                self.checked.add(panel["id"])
                opts.update(prompt=opts["prompt"] + ". " + v["fix"], seed=secrets.randbelow(2**30)+1)
                self.generate("one", opts)
            elif group != "one" and not self.confirm.isChecked() and v["score"] >= 4:
                self.generate(group)
        self.async_call("Элиза сравнивает кадр с образцами…",
                        lambda: api("comic_review", idea=opts["prompt"], images=imgs), done)

    def fix(self):
        p = self.current()
        if p["kind"] != "panel" or not p["src"]:
            raise ValueError("Выбери готовую панель")
        ref = self.db.asset(p["src"])
        path = self.db.root / ("mask-" + secrets.token_hex(5) + ".png")
        prompt = repair(self, ref, p["fix"] if p.get("fix") else p["shot"], path)
        if prompt:
            self.generate("one", {"prompt": prompt, "model": self.book["model"], "reference": str(ref),
                                      "mask": str(path), "denoise": .62, "seed": secrets.randbelow(2**30)+1})

    def train(self):
        row = self.cast.currentItem()
        if not row or self.model.currentText() in ("", tr("Авто")):
            raise ValueError("Выбери героя и базовую модель во вкладке «Генерация»")
        from PySide6.QtCore import Qt
        name = row.data(Qt.UserRole)
        card = self.book["cast"][name]
        if len(set(card["refs"])) < 3:
            raise ValueError("Нужно 3–24 разных образца в паспорте героя")
        steps, ok = QInputDialog.getInt(self, "Обучение LoRA · эксперимент",
                                        "Число шагов. На 8 ГБ памяти возможна нехватка VRAM.\n"
                                        "Обучение занимает очередь до окончания всех шагов.", 40, 1, 500)
        if ok:
            args = {"model": self.model.currentText(), "caption": name + ", " + card["desc"],
                        "refs": [str(self.db.asset(p)) for p in card["refs"]], "steps": steps}
            def started(data):
                self.pending = {"training": name, "job": data["job"], "ids": [name], "done": 0}
                self.book["pending"] = self.pending
                self.save()
                self.poll()
            self.async_call("Подготовка к обучению…", lambda: api("comic_train", **args), started)
