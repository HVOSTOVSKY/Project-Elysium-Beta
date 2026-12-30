"""Bind the assistant's game tools to one saved campaign per conversation."""

import json
import uuid
from functools import wraps

from ely.core.scope import current_scope, current_session
from ely.kernel import Risk, tool

from .campaigns import text
from .saving import decode_world, json_write, saving


class Selection:
    def setup_selection(self):
        self.db.execute("""CREATE TABLE IF NOT EXISTS gm_selection(
            scope TEXT NOT NULL, session TEXT NOT NULL, campaign TEXT NOT NULL,
            created REAL NOT NULL, PRIMARY KEY(scope,session))""")
        self.db.execute("""CREATE TRIGGER IF NOT EXISTS gm_clear_selection
            AFTER DELETE ON gm_campaign BEGIN
            DELETE FROM gm_selection WHERE scope=OLD.scope AND campaign=OLD.campaign;
            END""")

    def selected_campaign(self):
        if not current_session():
            return ""
        row = self.db.execute(
            """SELECT s.campaign,s.created,CAST(c.world AS BLOB),c.revision FROM gm_selection s
               JOIN gm_campaign c USING(scope,campaign)
               WHERE s.scope=? AND s.session=?""",
            (current_scope(), current_session()),
        ).fetchone()
        if not row:
            return ""
        key, created, raw, turn = row
        _, state = decode_world(raw, turn)
        return key if state and created == state.get("created_at", 0) else ""

    @tool(
        "Select an exact key from gm_list for this chat session. Ask before switching. "
        "An empty string clears the selection. This never makes a move.",
        risk=Risk.WRITE,
        core=True,
    )
    def gm_select(self, campaign: str) -> str:
        result = self._select_campaign(campaign)
        if campaign and "campaign" in json.loads(result):
            self._offer_sheets()
        return result

    def _offer_sheets(self):
        if bus := getattr(self.ctx, "bus", None):
            bus.emit(
                "tools.activate",
                names=["gm_sheet", "gm_sheet_show", "gm_create", "gm_hero"],
                scope=current_scope(),
                session=current_session(),
            )

    @json_write
    def _select_campaign(self, campaign):
        scope, session = current_scope(), current_session()
        if not session:
            return text({"error": "session_required"})
        with saving(self.db, "gm.select"):
            source, state = self._read_snapshot(campaign) if campaign != "" else (None, None)
            if state is None and source is not None:
                # Keep this bookmark dormant, but never redirect the next move to another game.
                self.db.execute(
                    "DELETE FROM gm_selection WHERE scope=? AND session=? AND campaign<>?",
                    (scope, session, campaign),
                )
                return text({"error": "invalid"})
            self.db.execute(
                "DELETE FROM gm_selection WHERE scope=? AND session=?", (scope, session)
            )
            if campaign != "":
                if not state or state.get("mode") != "open":
                    return text({"error": "missing"})
                self.db.execute(
                    "INSERT INTO gm_selection VALUES(?,?,?,?)",
                    (scope, session, campaign, state.get("created_at", 0)),
                )
            from .recap import visible

            summary = visible(self, campaign, state) if campaign else {}
            return text({"campaign": campaign, **summary})

    def install_session_calls(self):
        from .classic import ClassicParty

        for key, method in vars(ClassicParty).items():
            if hasattr(method, "__ely_tool__"):
                setattr(self, "session_" + key, self._session_tool(method))

    def _session_tool(self, method):
        @wraps(method)
        def run(*args, **kwargs):
            # Python callers using the old registry may still supply an explicit key.
            if "campaign" in kwargs and method.__name__ != "gm_roll":
                return getattr(self, method.__name__)(*args, **kwargs)
            result = self._invoke_selected(method, args, kwargs)
            if method.__name__ == "gm_party" and "campaign" in json.loads(result):
                self._offer_sheets()
            return result

        return run

    @json_write
    def _invoke_selected(self, method, args, kwargs):
        if not current_session() and method.__name__ != "gm_roll":
            return text({"error": "session_required"})
        with saving(self.db, "gm.session_call"), self.db.savepoint():
            key = self.selected_campaign()
            if method.__name__ == "gm_party":
                title = args[0] if args else kwargs.get("title", "")
                if title:
                    return self._open_party(key, title, args, kwargs)
            if not key and method.__name__ == "gm_roll":
                return self.gm_roll(*args, **kwargs)
            if not key:
                return text({"error": "select_campaign"})
            return method(self.for_campaign(key), *args, **kwargs)

    def _open_party(self, previous, title, args, kwargs):
        if not title.strip():
            return text({"error": "invalid"})
        if previous and self._read(previous).get("title") == title.strip():
            return text({"error": "exists"})
        key = uuid.uuid4().hex
        result = self.for_campaign(key).gm_party(*args, **kwargs)
        data = json.loads(result)
        if "error" in data:
            return result
        self.db.execute(
            "INSERT OR REPLACE INTO gm_selection VALUES(?,?,?,?)",
            (current_scope(), current_session(), key, data["created_at"]),
        )
        return text({**data, "campaign": key})
