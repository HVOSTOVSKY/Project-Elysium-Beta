"""Everyday assistance using shared storage and Telegram."""

from __future__ import annotations

import re
import threading
from datetime import datetime, timedelta

from ely.core.scope import current_scope
from ely.i18n import pack
from ely.kernel import Context, Manifest, Plugin, Risk, hook, tool

WEEKDAYS = {
    "понедельник": 0, "понедельникe": 0, "понедельнике": 0,
    "вторник": 1, "вторникe": 1, "вторнике": 1,
    "среду": 2, "среда": 2,
    "четверг": 3, "четвергe": 3, "четверге": 3,
    "пятницу": 4, "пятница": 4,
    "субботу": 5, "суббота": 5,
    "воскресенье": 6,
}
REMINDER = re.compile(r"^\s*напомни(?:\s+мне)?\b", re.I)
QUESTION = re.compile(r"^\s*спроси\s+меня\b", re.I)
RECURRING = re.compile(
    r"\b(?:ежедневно|еженедельно|ежемесячно|ежечасно|ежегодно|"
    r"(?<!на )кажд(?:ый|ое|ую|ые)\s+(?:\d+\s+)?(?:день|дня|дней|утро|вечер|час\w*|"
    r"минут\w*|недел\w*|месяц\w*|год|понедельник|вторник|среду|четверг|пятницу|субботу|воскресенье)|"
    r"по\s+(?:будням|выходным|утрам|вечерам|понедельникам|вторникам|средам|четвергам|"
    r"пятницам|субботам|воскресеньям)|раз\s+в\s+(?:день|неделю|месяц|год|час))\b", re.I)
REPEATED_TIME = re.compile(r"\b(?:every|daily|weekly|monthly|weekdays|weekends)\b|毎|每", re.I)
DAY_CLOCK = re.compile(
    r"(?P<day>today|tomorrow|сегодня|завтра|明日|今日|明天|今天)"
    r"(?:\s+(?:at|в)\s+|の|\s*)(?P<hour>\d{1,2}):(?P<minute>\d{2})"
)
DELAY = re.compile(r"in\s+(\d+)\s+(minutes?|hours?|days?)")
DELAY_CJK = re.compile(r"(\d+)\s*(分|時間|日)後|(\d+)\s*(分钟|小时|天)后")
TODAY = re.compile(r"^\s*что\s+у\s+меня\s+на\s+сегодня\??\s*$", re.I)
CANCEL = re.compile(r"^\s*отмени\s+последн(?:ее|юю)\s*$", re.I)
FORGET = re.compile(r"^\s*забудь(?:\s+(?:это|обещание))?[.!]?\s*$", re.I)
NOTE = re.compile(r"^\s*(?:заметка|мысль|запиши\s+(?:мысль|заметку))\s*[:—-]\s*(.+)$", re.I)
PROMISE = re.compile(
    r"(?:\bнадо\s+будет\b|\bзавтра\s+(?:доделаю|сделаю|проверю|гляну|"
    r"посмотрю|закончу)\b|\bпотом\s+(?:доделаю|сделаю|проверю|гляну|"
    r"посмотрю|закончу)\b)(.{2,})", re.I)

class DailyPlugin(Plugin):
    manifest = Manifest(name="daily", version="0.1.0",
                        provides=["service:daily", "hook:turn.start"])

    def setup(self, ctx: Context) -> None:
        self.ctx = ctx
        self.store = ctx.store
        self.log = ctx.log
        self.app = None
        raw = getattr(ctx.cfg, "daily", None) or {}
        self.enabled = bool(raw.get("enabled", True))
        self.evening_time = str(raw.get("evening_time", "20:30"))
        self.promise_after_days = max(1, int(raw.get("promise_after_days", 1)))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if not self.enabled:
            return
        self._thread = threading.Thread(target=self._loop, daemon=True, name="daily")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def teardown(self) -> None:
        self.stop()

    def health(self) -> tuple[bool, str]:
        return True, "напоминания включены" if self.enabled else "выключены"

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                self.log.exception("обход напоминаний упал")
            self._stop.wait(30)

    @hook("turn.start", priority=5)
    def intercept(self, ev) -> None:
        if not self.enabled:
            return
        text = str(ev.get("text") or "").strip()
        scope = str(ev.get("scope") or "default")
        now = datetime.now().astimezone()
        reply: str | None = None

        if (REMINDER.match(text) or QUESTION.match(text)) and RECURRING.search(text):
            return
        if TODAY.match(text):
            reply = self.today(scope, now)
        elif CANCEL.match(text):
            item = self.store.daily_cancel_latest(scope, ("reminder", "question"))
            reply = (f"Отменила: {item['text']}" if item else
                     "На очереди нет напоминаний.")
        elif FORGET.match(text):
            item = self.store.daily_cancel_latest(scope, ("promise",))
            reply = ("Забыла и больше не напомню." if item else
                     "Нет обещания, которое ждёт напоминания.")
        elif match := NOTE.match(text):
            self.store.daily_add(scope, "note", match.group(1))
            reply = ""
        elif REMINDER.match(text):
            try:
                due = self.parse_time(text, now, scope)
                payload = self._payload(text, question=False)
                self.store.daily_add(scope, "reminder", payload, due.timestamp())
                reply = f"Поставила на {due.strftime('%d.%m в %H:%M')}: {payload}"
            except ValueError as error:
                reply = f"Не поняла время: {error}"
        elif QUESTION.match(text):
            try:
                due = self.parse_time(text, now, scope)
                payload = self._payload(text, question=True)
                self.store.daily_add(scope, "question", payload, due.timestamp())
                reply = f"Спрошу {due.strftime('%d.%m в %H:%M')}: {payload}"
            except ValueError as error:
                reply = f"Не поняла время: {error}"
        else:
            self._catch_promise(scope, text, now)

        if reply is not None:
            ev.cancel("daily:handled")
            ev.data["reply"] = reply

    def parse_time(self, text: str, now: datetime | None = None,
                   scope: str = "default") -> datetime:
        local = now is None
        now = now or datetime.now().astimezone()
        low = text.strip().lower().replace("ё", "е")
        invalid = pack(self._require_context().cfg.locale)["daily"]["invalid_time"]

        def wall_clock(value):
            if local:
                civil = value.replace(tzinfo=None)
                try:
                    value = civil.astimezone()
                    if datetime.fromtimestamp(value.timestamp()) != civil:
                        raise ValueError(invalid)
                except (ValueError, OSError, OverflowError):
                    raise ValueError(invalid) from None
            if value <= now:
                raise ValueError(invalid)
            return value

        if re.fullmatch(r"\d{4}-\d\d-\d\d[ t]\d\d:\d\d", low):
            try:
                date = datetime.fromisoformat(low).replace(tzinfo=now.tzinfo)
            except ValueError:
                raise ValueError(invalid) from None
            return wall_clock(date)
        clock = DAY_CLOCK.fullmatch(low)
        if clock:
            try:
                target = now.replace(hour=int(clock["hour"]), minute=int(clock["minute"]),
                                     second=0, microsecond=0)
                if clock["day"] in {"tomorrow", "завтра", "明日", "明天"}:
                    target += timedelta(days=1)
            except (OverflowError, ValueError):
                raise ValueError(invalid) from None
            return wall_clock(target)
        relative = (
            DELAY.fullmatch(low) or DELAY_CJK.fullmatch(low)
            or re.search(r"\bчерез\s+(\d+)\s*(минут\w*|час\w*|д(?:ень|ня|ней))", low)
        )
        if relative:
            number, unit = (part for part in relative.groups() if part)
            value = int(number)
            if value <= 0:
                raise ValueError(invalid)
            try:
                delta = (timedelta(minutes=value) if unit.startswith(("минут", "minute", "分")) else
                         timedelta(hours=value) if unit.startswith(("час", "hour", "時間", "小时")) else
                         timedelta(days=value))
                target = (now + delta).replace(second=0, microsecond=0)
                return target.astimezone() if local else target
            except OverflowError:
                raise ValueError(invalid) from None

        configured = str(self.store.user_setting("global", "daily_time", "")
                         or self.store.user_setting(
                             scope, "evening_time", self.evening_time))
        if "вечер" in low:
            hour, minute = self._hhmm(configured)
        elif "утр" in low:
            hour, minute = 9, 0
        else:
            clock = re.search(r"\bв\s+(\d{1,2})(?::(\d{2}))?\b", low)
            if not clock:
                raise ValueError(invalid)
            hour, minute = int(clock.group(1)), int(clock.group(2) or 0)
            if not (0 <= hour < 24 and 0 <= minute < 60):
                raise ValueError(invalid)

        target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if "завтра" in low:
            target += timedelta(days=1)
            return wall_clock(target)
        for word, weekday in WEEKDAYS.items():
            if re.search(rf"\b{re.escape(word)}\b", low):
                days = (weekday - now.weekday()) % 7
                if days == 0 and target <= now:
                    days = 7
                return wall_clock(target + timedelta(days=days))
        if target <= now:
            if re.search(r"\bсегодня\b", low):
                raise ValueError(invalid)
            target += timedelta(days=1)
        return wall_clock(target)

    @staticmethod
    def _hhmm(value: str) -> tuple[int, int]:
        try:
            hour, minute = (int(part) for part in value.split(":", 1))
            if 0 <= hour < 24 and 0 <= minute < 60:
                return hour, minute
        except (ValueError, AttributeError):
            pass
        return 20, 30

    @staticmethod
    def _payload(text: str, *, question: bool) -> str:
        if question and "," in text:
            payload = text.split(",", 1)[1].strip()
        else:
            payload = (QUESTION if question else REMINDER).sub("", text, count=1)
            payload = re.sub(
                r"\b(?:через\s+\d+\s*(?:минут\w*|час\w*|д(?:ень|ня|ней))|"
                r"сегодня|завтра|в\s+(?:понедельник\w*|вторник\w*|сред\w*|"
                r"четверг\w*|пятниц\w*|суббот\w*|воскресень\w*)|"
                r"утром|вечером|в\s+\d{1,2}(?::\d{2})?)\b", "", payload,
                flags=re.I)
            payload = payload.strip(" ,.—-")
        if not payload:
            return "Напоминание" if not question else "Как прошло?"
        if question:
            payload = payload[0].upper() + payload[1:]
            if not payload.endswith("?"):
                payload += "?"
        return payload

    def _catch_promise(self, scope: str, text: str, now: datetime) -> None:
        if len(text) > 500 or text.endswith("?") or REMINDER.match(text):
            return
        match = PROMISE.search(text)
        if not match:
            return
        if not self.store.user_setting("global", "daily_promises", True):
            return
        promise = " ".join(match.group(0).strip(" .,—-").split())

        after = self.store.user_setting("global", "daily_promise_days",
                                        self.promise_after_days)
        try:
            after = max(1, min(30, int(after)))
        except (TypeError, ValueError):
            after = self.promise_after_days
        due = (now + timedelta(days=after)).replace(
            hour=12, minute=0, second=0, microsecond=0)
        self.store.daily_add(scope, "promise", promise, due.timestamp())

    def _notice(self, item):
        if item["kind"] == "question":
            return item["text"]
        return pack(self._require_context().cfg.locale)["daily"][item["kind"]].format(text=item["text"])

    def local_reminders(self, ack):
        if not self.enabled:
            return []
        now = datetime.now().timestamp()
        with self.store.db.transaction("local reminders"):
            for key in ack:
                self.store.db.execute(
                    "UPDATE daily_items SET notified=?,status=CASE WHEN kind='promise' "
                    "THEN 'reminded' ELSE 'sent' END WHERE id=? AND scope='default' "
                    "AND kind IN ('promise','reminder','question') AND status='pending' "
                    "AND due>0 AND due<=?", (now, key, now))
            rows = self.store.daily_due(now, scope="default")
        return [{"id": item["id"], "text": self._notice(item)} for item in rows[:20]]

    def tick(self, now: datetime | None = None) -> None:
        if self.ctx is None or self._stop.is_set():
            return
        now = now or datetime.now().astimezone()
        for item in self.store.daily_due(now.timestamp()):
            if self._notify(item["scope"], self._notice(item)):
                status = "reminded" if item["kind"] == "promise" else "sent"
                self.store.daily_mark(int(item["id"]), status)
        self._evening(now)

    def _notify(self, scope: str, text: str) -> bool:
        tg = self.app.registry.channels.get("telegram") if self.app else None
        if not tg:
            return False
        try:
            if self.ctx is None or self._stop.is_set():
                return False
            return tg.send_scheduled(scope, text)
        except Exception as error:
            self.log.warning("Напоминание не доставлено (%s)", type(error).__name__)
            return False

    def _evening(self, now: datetime) -> None:
        for user in self.store.users():
            scope = str(user.get("scope") or "")
            if not scope.startswith(("tg:", "telegram:")):
                continue
            enabled = self.store.user_setting(scope, "evening_enabled", True)
            at = str(self.store.user_setting(scope, "evening_time", self.evening_time))
            hour, minute = self._hhmm(at)
            day = now.date().isoformat()
            if (not enabled or (now.hour, now.minute) < (hour, minute) or
                    self.store.daily_delivered(scope, "evening", day)):
                continue

            if (self._guest(scope) and self.store.user_setting(
                    scope, "evening_enabled", None) is not True):
                continue
            text = self.evening_summary(scope, now, quiet_if_empty=True)
            if text and not self._notify(scope, text):
                continue
            self.store.daily_mark_delivered(scope, "evening", day)
            for note in self.store.daily_items(scope, kind="note", status="pending"):
                self.store.daily_mark(int(note["id"]), "sent")

    def today(self, scope: str, now: datetime | None = None) -> str:
        now = now or datetime.now().astimezone()
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        end = start + timedelta(days=1)
        items = self.store.daily_items(
            scope, status="pending", since=start.timestamp(), until=end.timestamp())
        timed = [item for item in items if item["kind"] in {"reminder", "question"}]
        if not timed:
            return "На сегодня ничего не поставлено."
        return "На сегодня:\n" + "\n".join(
            f"· {datetime.fromtimestamp(item['due']).strftime('%H:%M')} — {item['text']}"
            for item in timed)

    def _guest(self, scope: str) -> bool:

        tg = self.app.registry.channels.get("telegram") if self.app else None
        chat = scope.partition(":")[2].split("#")[0]
        if tg is None or not chat.lstrip("-").isdigit():
            return False
        try:
            return tg.role_of(int(chat)) == "guest"
        except Exception as error:                       # noqa: BLE001
            self.log.warning("роль для вечернего итога не определилась: %s",
                             error)
            return False

    def evening_summary(self, scope: str, now: datetime | None = None,
                        quiet_if_empty: bool = False) -> str:

        now = now or datetime.now().astimezone()
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        tomorrow = start + timedelta(days=1)
        after = tomorrow + timedelta(days=1)
        sent = self.store.daily_items(scope, status="sent", limit=200)
        done = sum(1 for item in sent if item["notified"] >= start.timestamp())
        pending = self.store.daily_items(scope, kind="promise", status="pending", limit=3)
        next_items = self.store.daily_items(
            scope, status="pending", since=tomorrow.timestamp(), until=after.timestamp())
        notes = self.store.daily_items(scope, kind="note", status="pending", limit=6)
        if quiet_if_empty and not (done or pending or next_items or notes):
            return ""
        lines = [f"Вечерний итог: сегодня сработало {done} напоминаний."]
        lines.append("Перенеслось: " + ("; ".join(i["text"] for i in pending[:2])
                                       if pending else "ничего не тяну за тобой"))
        lines.append("Завтра: " + ("; ".join(i["text"] for i in next_items[:3])
                                  if next_items else "пока пусто"))
        lines.append("Заметки: " + ("; ".join(i["text"] for i in notes)
                                   if notes else "нет новых"))
        return "\n".join(lines)

    @tool("Schedule a one-time reminder in the current chat. Use a future local YYYY-MM-DD HH:MM, "
          "tomorrow at HH:MM or in N minutes. Use schedule_add for recurrence.",
          risk=Risk.WRITE)
    def reminder_add(self, when: str, text: str) -> str:
        labels = pack(self._require_context().cfg.locale)["daily"]
        if RECURRING.search(when) or REPEATED_TIME.search(when):
            return labels["repeat"]
        scope = current_scope()
        due = self.parse_time(when, scope=scope)
        self.store.daily_add(scope, "reminder", text, due.timestamp())
        return labels["scheduled"].format(time=due.strftime("%Y-%m-%d %H:%M"))

    @tool("List upcoming reminders for the current chat.")
    def reminder_list(self) -> str:
        scope = current_scope()
        items = [row for kind in ("reminder", "question")
                 for row in self.store.daily_items(scope, kind=kind, limit=30)]
        ordered = sorted(items, key=lambda row: (row["due"], row["id"]))[:30]
        return "\n".join(f"{datetime.fromtimestamp(row['due']):%d.%m.%Y %H:%M} "
                         f"#{row['id']} — {row['text']}" for row in ordered) or pack(self._require_context().cfg.locale)["daily"]["empty"]


    @tool("List daily routines and their schedules.")
    def daily_list(self) -> str:
        return self.today(current_scope())

    @tool("Cancel the most recent reminder in this chat.", risk=Risk.WRITE)
    def reminder_cancel_last(self) -> str:
        item = self.store.daily_cancel_latest(current_scope(), ("reminder", "question"))
        labels = pack(self._require_context().cfg.locale)["daily"]
        return labels["cancelled"].format(text=item["text"]) if item else labels["empty"]

    @tool("Enable or disable the evening summary and set the local delivery time.",
          risk=Risk.WRITE)
    def evening_setup(self, time_value: str, enabled: bool = True) -> str:
        if self._hhmm(time_value) == (20, 30) and time_value != "20:30":
            return "время в формате ЧЧ:ММ"
        scope = current_scope()
        self.store.set_user_setting(scope, "evening_time", time_value)
        self.store.set_user_setting(scope, "evening_enabled", enabled)
        return f"вечерний итог {'включён' if enabled else 'выключен'}, время {time_value}"
