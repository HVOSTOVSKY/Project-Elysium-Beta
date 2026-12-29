"""Private profile navigation and revision-bound scheduler controls."""

import re
import secrets
from datetime import datetime

from . import model_menu, research_menu
from .computer import computer_for, metrics
from .game import PrivateMenu
from .pack_menu import available, sticker_menu


def clock(stamp):
    return datetime.fromtimestamp(stamp).strftime("%d.%m %H:%M") if stamp else "—"


def describe(schedule, labels):
    parts = schedule.split()
    if len(parts) == 5:
        minute, hour, day, month, week = parts
        mode = {
            "*": "everyday",
            "1-5": "weekdays",
            "0,6": "weekends",
            "6,0": "weekends",
        }.get(week)
        if mode and day == month == "*" and hour.isdigit() and minute.isdigit():
            return f"{labels[mode]} {hour.zfill(2)}:{minute.zfill(2)}"
    return schedule


class HomeMenu(PrivateMenu):
    prefix = "nav"

    def navigate(self, chat, button, seated, text):
        self.t = chat.labels["navigation"]
        self.ui = chat.ui
        registry = chat.app.registry
        self.admin = registry.channels["telegram"].role_of(self.user) == "admin"
        self.scheduler = registry.services.get("scheduler") if self.admin else None
        if self.callback and not button:
            self.back()
            if self.callback.startswith("nav:nav.table."):
                return self.labels["stale"]
            return self.t["expired_button"]
        _, action, key, version, page = button or (None, "home", "", "", 0)
        if action == "leave":
            removed = self.db.execute(
                "DELETE FROM telegram_tables WHERE channel=? AND sender=? AND campaign=?",
                (self.ids[0], self.user, key),
            ).rowcount
            self.back()
            return self.labels["left_table" if removed else "stale"]
        morning = "briefing" in registry.plugins
        evening = self.admin and "daily" in registry.plugins
        reply = text.strip() if self.callback and text != "/menu" else ""
        channel = registry.channels["telegram"]
        manager = channel.menu
        if action == "computer":
            desktop = computer_for(manager, self.user)
            if desktop is None:
                self.back()
                return self.ui["denied"]
            report = metrics(desktop, self.t)
            if computer_for(manager, self.user) is not desktop:
                self.back()
                return self.ui["denied"]
            self.row(self.link("computer", label=self.labels["btn_refresh"]))
            self.back()
            self.replay_text = self.t["no_metrics"]
            return report
        if action == "draw":
            return manager.drawing(self, key)
        owner = self.admin and channel._owner() == self.user
        if action in ("models", "pick_model", "load_model", "unload_model", "stop_model"):
            return model_menu.show(self, manager, action, key, version, page)
        if action in ("research", "check_search"):
            if not research_menu.available(manager, self.user):
                self.back()
                return self.ui["denied"]
            return research_menu.overview(self, manager, action == "check_search")
        if action in ("sticker_packs", "choose_pack"):
            if not owner:
                self.back()
                return self.ui["denied"]
            return sticker_menu(self, channel, action, key, version, page)
        if action in ("automation", "model_pref", "skills", "open_skill", "approve_skill", "trash_skill", "discard_skill"):
            if not owner:
                self.back()
                return self.ui["denied"]
            if action in ("automation", "model_pref"):
                return manager.automation(self, action, key, version)
            return manager.review(self, action, key, version, page)
        voice = channel.attachments and "tts" in registry.services
        if action == "voice":
            if not voice or key not in ("on", "off"):
                self.back()
                return self.t["expired_button"]
            chat.app.store.set_user_setting(f"telegram:{self.user}", "voice_reply", key == "on")
            action = "home"
        if action == "home":
            if manager.plugin("comfyui"):
                self.row(self.link("draw", "nav:draw"))
            if voice:
                target = "off" if channel.voice_enabled(self.user) else "on"
                self.row(self.link("voice", target, label=self.t["voice_" + target]))
            if "gm" in registry.plugins:
                self.row(self.button("game"))
                if seated:
                    self.token_tag = "table."
                    self.row(self.button("leave", seated))
            if owner:
                if computer_for(manager, self.user) is not None:
                    self.row(self.link("computer"))
                if available(channel._stickers):
                    self.row(self.link("sticker_packs"))
                if model_menu.supervisor(manager, self.user):
                    self.row(self.link("models"))
                if research_menu.available(manager, self.user):
                    self.row(self.link("research"))
                if manager.plugin("skills"):
                    self.row(self.link("skills", label=manager.mini["skills"]))
                if manager.options():
                    self.row(self.link("automation", label=manager.mini["settings"]))
            if self.scheduler or morning or evening:
                self.row(self.link("routine"))
            if "memory" in registry.plugins:
                self.row(self.link("memory", label=self.ui["profile_memory"]))
            return (
                self.ui["main_menu"]
                if self.rows and text != "/help"
                else self.ui["help"]
            )
        if action == "routine":
            if morning:
                self.row(self.link("morning"))
            if evening:
                self.row(self.link("evening"))
            if self.scheduler:
                self.row(self.link("tasks"))
            self.back()
            return self.t["routine"]
        mode = key if action in {"time", "switch"} else action
        if (mode == "morning" and morning) or (mode == "evening" and evening):
            return self.report(chat.app, mode, action, version, reply)
        if not self.scheduler:
            self.back()
            return self.ui["denied"]
        if action in {"add", "everyday", "weekdays", "weekends", "save"}:
            return self.create(action, key, version, reply)
        if action == "tasks":
            return self.tasks(page)
        return self.task(action, key, version, page)

    def link(self, action, key="", version="", page=0, label=""):
        return self.button(action, key, version, page, caption=label or self.t[action])

    def back(self):
        self.row(self.link("home", label=self.ui["main_menu"]))

    def tasks(self, page):
        s = self.scheduler
        tasks = sorted(
            self.scheduler.tasks.copy().values(), key=lambda x: (not x.enabled, x.id)
        )
        if page >= len(tasks):
            page = 0
        text = [f"**{self.t['tasks']}** · {len(tasks)}"]
        for task in tasks[page : page + 8]:
            mark = "⏳" if s.is_running(task.id) else "⏸" if not task.enabled else "▶"
            title = f"{mark} {task.id[:42]}"
            self.row(self.link("task", task.id, s.task_version(task), page, title))
            text.append(f"{title} · {describe(task.schedule, self.t)}")
        if not tasks:
            text.append(self.t["empty"])
        nav = []
        if page:
            nav.append(self.link("tasks", page=page - 8, label=self.labels["btn_back"]))
        if page + 8 < len(tasks):
            nav.append(self.link("tasks", page=page + 8, label=self.labels["btn_more"]))
        if nav:
            self.row(*nav)
        self.row(
            self.link("add"),
            self.link("tasks", page=page, label=self.labels["btn_refresh"]),
        )
        self.back()
        return "\n".join(text)

    def task(self, action, key, version, page):
        s, t = self.scheduler, self.t
        current = s.tasks.get(key)
        if not current or s.task_version(current) != version:
            self.row(self.link("tasks", page=page))
            return t["stale"]
        if action not in ("task", "delete"):
            if not s.control(key, version, action):
                self.row(self.link("tasks", page=page))
                return t["stale"]
            if action == "remove":
                return self.tasks(page)
            version = s.task_version(current)

        def link(name):
            return self.link(name, key, version, page)

        if action == "delete":
            self.row(link("remove"))
            self.row(self.link("task", key, version, page, self.labels["sheet_cancel"]))
            return t["confirm"].format(key)
        running = s.is_running(key)
        if not running:
            self.row(link("run"), link("pause" if current.enabled else "enable"))
        self.row(link("notify"), *([] if running else [link("delete")]))
        self.row(self.link("tasks", page=page))
        due = clock(s.upcoming(current)) if current.enabled else t["paused"]
        lines = [
            f"**{current.id}** · {describe(current.schedule, t)}",
            current.payload[:500],
            f"{t['next']} · {t['running'] if running else due}",
            f"{t['last']} · {clock(current.last_run)} · {current.last_status[:140] or '—'}",
            f"{t['runs']} · {current.runs}",
            f"{t['notify']} · {t.get(current.notify, current.notify)}",
        ]
        if not current.chat_id:
            lines.append(t["nolog"])
        return "\n".join(lines)

    def prompt(self, title):
        self.reply_prefix = self.callback
        self.row(self.link("routine"))
        return self.t[title]

    def report(self, app, mode, action, target, reply):
        store = app.store
        scope = "telegram:" + self.user
        if action == "time" and not re.fullmatch(
            r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", reply
        ):
            return self.prompt("clock")
        if mode == "morning":
            if action == "time":
                store.briefing_set(self.user, deliver_at=reply, enabled=1)
            elif action == "switch":
                store.briefing_set(self.user, enabled=int(target))
            brief = store.briefing(self.user)
            at, enabled = brief.get("deliver_at", "07:00"), bool(brief.get("enabled"))
        else:
            if action == "time":
                store.set_user_setting(scope, "evening_time", reply)
            elif action == "switch":
                store.set_user_setting(scope, "evening_enabled", target)
            default = app.registry.plugins["daily"].instance.evening_time
            at = store.user_setting(scope, "evening_time", default)
            enabled = store.user_setting(scope, "evening_enabled", True)
        self.row(
            self.link("time", mode),
            self.link(
                "switch", mode, not enabled, label=self.t["off" if enabled else "on"]
            ),
        )
        self.row(self.link("routine"))
        return (
            f"**{self.t[mode]}** · {at} · {self.t['active' if enabled else 'paused']}"
        )

    def create(self, action, key, draft, reply):
        days = {"everyday": "*", "weekdays": "1-5", "weekends": "0,6"}
        if action == "add":
            for option in days:
                self.row(self.link(option))
            self.row(self.link("tasks"))
            return self.t["add"]
        if action == "save":
            schedule, payload = draft
            with self.db.transaction():
                consumed = self.db.execute(
                    "DELETE FROM telegram_game_menu WHERE channel=? AND user=? AND token=?",
                    (self.ids[0], self.user, self.callback.split(":")[1]),
                ).rowcount
            if consumed and self.scheduler.create_reminder(
                key, schedule, payload, self.user
            ):
                return self.tasks(0)
            self.row(self.link("tasks"))
            return self.t["stale"]
        match = re.fullmatch(r"([01][0-9]|2[0-3]):([0-5][0-9]) +([^\n]{1,400})", reply)
        if not match:
            return self.prompt("entry")
        hour, minute, payload = match.groups()
        schedule = f"{int(minute)} {int(hour)} * * {days[action]}"
        name = payload[:30] + " · " + secrets.token_hex(3)
        self.row(self.link("save", name, (schedule, payload)))
        self.row(self.link("tasks", label=self.labels["sheet_cancel"]))
        return f"**{describe(schedule, self.t)}**\n{payload}"
