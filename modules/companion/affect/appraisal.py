"""Track emotional causes and shared context for the owner."""
from __future__ import annotations

import time
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ely.app import App
    from ely.core.store import Store
    from ely.kernel import Context

from ely.core.personal import owner_scopes, private_chat
from ely.core.store import is_game_session
from ely.kernel import hook


class Appraisal:
    if TYPE_CHECKING:
        app: App | None
        store: Store
        ctx: Context | None
        enabled: bool
        _last: dict[str, dict]
        snapshot: Callable[..., dict]
        _shift: Callable[..., dict]

    @hook('creative.appraised', priority=50)
    def on_creative_appraised(self, ev) -> None:
        if ev.get('scope') == 'will' and ev.get('status') in ('validated', 'failed'):
            self.appraise('default', str(ev.get('id') or ''), ev.get('status'),
                          str(ev.get('summary') or 'творческая сессия'), confidence=.7)

    def setup_appraisal(self) -> None:
        self.store.db.executescript('''
        CREATE TABLE IF NOT EXISTS affect_events (
            scope TEXT NOT NULL, id TEXT NOT NULL, kind TEXT NOT NULL, cause TEXT NOT NULL,
            confidence REAL NOT NULL, created REAL NOT NULL, PRIMARY KEY(scope,id));
        CREATE TABLE IF NOT EXISTS affect_migrations (scope TEXT PRIMARY KEY);
        ''')
        self._migrated_scopes: set[str] = set()

    def canonical_scope(self, scope: str) -> str:
        app = getattr(self, "app", None)
        owners = owner_scopes(app)
        if app is not None and (chat := private_chat(app, "mood_chat")):
            registry = app.registry
            channel = getattr(registry, "channels", {}).get("telegram")
            active = getattr(registry.plugins.get("telegram"), "instance", None)
            if channel is not None and channel is active:
                prefix = getattr(channel, "private_scope_prefix", "telegram")
                if prefix in ("telegram", "tg"):
                    owners.add(f"{prefix}:{chat.removeprefix('telegram:')}")
        if scope not in owners:
            return scope
        unseen = owners - self._migrated_scopes
        if unseen:
            with self.store.db.transaction('общая личная эмоция'):
                for alias in sorted(unseen):
                    if not self.store.db.execute('SELECT 1 FROM affect_migrations WHERE scope=?', (alias,)).fetchone():
                        old, primary = self.store.mood(alias), self.store.mood('default')


                        if old['updated'] > primary['updated']:
                            self.store.mood_set('default', **old)
                            self._last.pop('default', None)
                        self.store.db.execute('INSERT INTO affect_migrations(scope) VALUES (?)', (alias,))
            self._migrated_scopes.update(unseen)
        return 'default'

    def appraise(self, scope: str, event_id: str, kind: str, cause: str, *,
                 confidence: float = 1.0, feeling: float = 0.0) -> dict:
        if not self.enabled or not event_id or kind not in ('validated', 'failed', 'owner_feedback', 'recall'):
            return self.snapshot(scope)
        scope = self.canonical_scope(scope)
        confidence = max(0., min(1., float(confidence)))
        amount = {'validated': .12, 'failed': -.10, 'owner_feedback': -.08,
                  'recall': .04 * max(-1., min(1., feeling))}[kind] * confidence
        now = time.time()
        with self.store.db.transaction('эмоциональная оценка события'):
            inserted = self.store.db.execute(
                'INSERT OR IGNORE INTO affect_events(scope,id,kind,cause,confidence,created) VALUES (?,?,?,?,?,?)',
                (scope, event_id, kind, cause[:200], confidence, now)).rowcount
            if not inserted:
                return self.snapshot(scope)
            snap = self._shift(scope, {'valence': amount, 'arousal': abs(amount) / 3}, cause[:200], now,
                               announce=False)
        ctx = self.ctx
        if ctx is not None:
            ctx.bus.emit('affect.changed', scope=scope, **snap)
        return snap

    def shift_turn(self, ev, phase: str, scope: str, delta: dict, cause: str) -> None:
        turn_id = str(ev.get('turn_id') or '')
        if not turn_id:
            self._shift(scope, delta, cause)
            return
        scope = self.canonical_scope(scope)
        with self.store.db.transaction('однократная эмоция хода'):
            inserted = self.store.db.execute(
                'INSERT OR IGNORE INTO affect_events VALUES (?,?,?,?,?,?)',
                (scope, f"turn:{ev.get('session')}:{turn_id}:{phase}", phase, cause[:200], 1., time.time())).rowcount
            if inserted:
                self._shift(scope, delta, cause, announce=False)
        if inserted:
            ctx = self.ctx
            if ctx is not None:
                ctx.bus.emit('affect.changed', scope=scope, **self.snapshot(scope))

    @hook('learning.outcome', priority=50)
    def on_learning_outcome(self, ev) -> None:
        scope = str(ev.get('scope') or '')
        if scope == 'will':
            scope = 'default'
        if self.canonical_scope(scope) != 'default':
            return
        summary = ev.get('summary') if scope in owner_scopes(self.app) else None
        self.appraise('default', str(ev.get('id') or ''), str(ev.get('status') or ''),
                      str(summary or 'результат проверки'))

    @hook('memory.recalled', priority=50)
    def on_memory_recalled(self, ev) -> None:


        scope = str(ev.get('scope') or '')
        if self.canonical_scope(scope) != 'default':
            return
        self.appraise('default', f"episode:{ev.get('episode_id')}", 'recall', 'вспомнила значимый эпизод',
                      confidence=.6, feeling=float(ev.get('valence') or 0.0))

    @staticmethod
    def ordinary_turn(ev) -> bool:
        session = str(ev.get('session') or '')
        scope = str(ev.get('scope') or 'default')
        return (not is_game_session(session) and scope not in ('will', 'desktop:imagine')
                and not session.startswith(('will-', 'digest-', 'warm-')))
