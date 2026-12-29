"""Recover assignments through the regular queues and acknowledgements."""
from __future__ import annotations

import threading
import time

from ely.core.announcements import pending_tool
from ely.core.personal import owner_scopes, private_chat
from ely.i18n import pack


def owner_panel(app, scope):
    if app is None:
        return None
    entry = app.registry.plugins.get("local_web")
    panel = getattr(entry, "instance", None)
    if not panel or panel.role != "admin" or panel.owner_scope() != scope:
        return None
    return panel


def owner_queue(app, scope):
    if not scope or scope != private_chat(app, "owner_work_chat"):
        return None
    channel = app.registry.channels.get("telegram")
    inbox = getattr(channel, "work_queue", None)
    room = scope.removeprefix("telegram:")
    if inbox and inbox.work_allowed(room):
        return inbox
    return None


def telegram_session(app, user_id):
    inbox = owner_queue(app, f"telegram:{user_id}")
    return inbox.work_session(str(user_id)) if inbox else None


def telegram_queue(app, row):
    if row.get("work_origin") != "telegram":
        return None
    inbox = owner_queue(app, row.get("scope"))
    if inbox and row["work_session"] == inbox.work_session(row["scope"].removeprefix("telegram:")):
        return inbox
    return None


class Recovery:
    def __init__(self, plugin):
        self.plugin = plugin
        self.queued = set()

        self.startup = {r['id']: (r['work_token'], r['work_lease']) for r in plugin.work.db.execute(
            "SELECT * FROM goals WHERE status='active' AND work_session<>''")}
        self.stop_event = threading.Event()

    def tick(self):
        if self.stop_event.is_set():
            return
        plug = self.plugin
        live = {s['id'] for s in plug._work_turns.values()}
        owners = owner_scopes(plug.app)
        rows = plug.work.db.execute("SELECT * FROM goals WHERE status='active' AND work_session<>''").fetchall()
        for raw in rows:
            if self.stop_event.is_set():
                return
            row = dict(raw)
            original = self.startup.get(row['id'])
            if original is None or original != (row['work_token'], row['work_lease']):
                continue
            if row['id'] in live or row['id'] in self.queued:
                continue
            if row["work_origin"] == "local":
                if row["work_session"] == row["scope"] == "default":
                    with plug.work.db.transaction("recover interrupted local work"):
                        plug.work.db.execute(
                            "UPDATE goals SET status=?, work_token='', work_lease=0 "
                            "WHERE id=? AND status='active' AND work_token=? AND work_lease=?",
                            ("blocked" if row["work_pending"] else "paused", row["id"], *original),
                        )
                continue
            if row["work_origin"] == "telegram":
                if not telegram_queue(plug.app, row) or self.stop_event.is_set():
                    continue
            elif row['work_session'] == 'web-local':
                if not owner_panel(plug.app, row['scope']) or self.stop_event.is_set():
                    continue
                if row['work_origin'] == '' and row['scope'] == 'web:local':
                    with plug.work.db.transaction('restore legacy panel origin'):
                        updated = plug.work.db.execute(
                            "UPDATE goals SET work_origin='web' WHERE id=? AND status='active' "
                            "AND work_session='web-local' AND scope='web:local' AND work_origin='' "
                            "AND work_token=? AND work_lease=? AND work_pending=?",
                            (row['id'], *original, row['work_pending']),
                        ).rowcount
                    if not updated:
                        continue
                    row['work_origin'] = 'web'
                if row['work_origin'] != 'web':
                    continue
            elif row['scope'] not in owners:
                continue
            if row['work_origin'] != 'telegram' and row['work_session'] not in ('web-local', row['scope']):
                continue
            if row.get('work_pending'):
                self.block_pending(row)
                continue

            with plug.work.db.transaction('восстановить только старую аренду'):
                changed = plug.work.db.execute("UPDATE goals SET work_token='',work_lease=0 WHERE id=? "
                    "AND status='active' AND work_token=? AND work_lease=? AND work_pending='' "
                    "AND work_session=? AND scope=? AND work_origin=?",
                    (row['id'], *original, row['work_session'], row['scope'], row['work_origin'])).rowcount
            if not changed:
                continue
            self.startup[row['id']] = ('', 0)
            if self.route(row):
                self.queued.add(row['id'])

    def block_pending(self, row):
        if self.stop_event.is_set():
            return
        plug = self.plugin
        pending = row["work_pending"]
        if not pending:
            return
        text = pack(plug.work.locale)["work"]["interrupted_action"].format(
            number=row["id"], action=pending_tool(pending))
        with plug.work.db.transaction("record interrupted assignment"):
            changed = plug.work.db.execute(
                "UPDATE goals SET status='blocked',note=?,work_token='',work_lease=0,updated=? "
                "WHERE id=? AND status='active' AND work_token=? AND work_lease=? AND work_pending=? "
                "AND work_session=? AND scope=? AND work_origin=?",
                (text[:1000], time.time(), row["id"], row["work_token"], row["work_lease"],
                 pending, row["work_session"], row["scope"], row["work_origin"]),
            ).rowcount
            if not changed:
                return
            payload = {"history_scope": row["scope"]} if row["work_session"] == "web-local" else None
            plug.store.log(row["work_session"], "assistant", text, payload=payload)
        queue = telegram_queue(plug.app, row)
        if queue and not self.stop_event.is_set():
            queue.enqueue_work(row, text, notice=True)

    def route(self, row: dict) -> bool:
        if self.stop_event.is_set():
            return False
        app = self.plugin.app
        text = (f"Продолжи сохранённое поручение #{row['id']}: {row['title']}. "
                "После перезапуска сначала проверь текущее состояние файлов и выполненные действия; "
                "не повторяй запись или отправку, пока не проверишь её результат. Читай goal_status.")
        if row.get('work_origin') != 'telegram' and row['work_session'] == 'web-local':
            web = owner_panel(app, row['scope'])
            if web is None or self.stop_event.is_set():
                return False
            return not web.chat_send(text, recover_work_id=row['id']).get('blocked')
        queue = telegram_queue(app, row)
        return bool(queue and not self.stop_event.is_set() and queue.enqueue_work(row, text))

    def run(self):
        while not self.stop_event.wait(5):
            try:
                self.tick()
            except Exception:
                self.plugin.log.exception('поручение пока не восстановилось')

    def start(self):
        threading.Thread(target=self.run, daemon=True, name='work-recovery').start()

    def stop(self):
        self.stop_event.set()
