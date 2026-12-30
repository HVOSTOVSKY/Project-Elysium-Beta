"""Open local games and the owner's Telegram games from the workstation."""

from contextlib import contextmanager
from hashlib import sha256

from ely.core.personal import owner_chat_id
from ely.core.scope import current_role, current_scope, reset_scope, set_scope


def reference(scope, key):
    return "tg-" + sha256(f"{scope}\0{key}".encode()).hexdigest()


def owner_scope(web):
    if web.role != "admin" or current_role() != "admin" or current_scope() != "default":
        return None
    entry = web.app.registry.plugins.get("telegram")
    telegram = entry.instance if entry else None
    owner = owner_chat_id(telegram)
    if owner and telegram.role_of(owner) == "admin":
        return f"telegram:{owner}"
    return None


@contextmanager
def selected(scope):
    token = set_scope(scope)
    try:
        yield
    finally:
        reset_scope(token)


class DesktopGames:
    def __init__(self, web):
        self.web = web

    def parties(self):
        result = self.web.game_parties()
        # An unreadable world has no title. The desktop shows its own translated warning.
        for row in result["parties"]:
            if row.get("unavailable"):
                row["title"] = row["key"]
        scope = owner_scope(self.web)
        if scope and "gm" in self.web.app.registry.plugins:
            result["chats"] = ["Local", "Telegram"]
            with selected(scope):
                for row in self.web.game_parties()["parties"]:
                    result["parties"].append(
                        {
                            **row,
                            "title": "Telegram · " + (row["key"] if row.get("unavailable") else row["title"]),
                            "key": reference(scope, row["key"]),
                        }
                    )
            result["parties"].sort(key=lambda row: row["last"], reverse=True)
        return result

    def start(self, data):
        target = data.get("scope", "")
        if target in ("", "Local"):
            return self.web.gm_start(data)
        scope = owner_scope(self.web)
        if target != "Telegram" or not scope:
            raise ValueError("unavailable chat")
        with selected(scope):
            result = self.web.gm_start(data)
            result["party"] = reference(scope, result["party"])
            return result

    @contextmanager
    def resolve(self, ref):
        if not isinstance(ref, str):
            raise ValueError("invalid party")
        if len(ref) <= 64:
            yield ref
            return
        scope = owner_scope(self.web)
        if scope and ref.startswith("tg-") and len(ref) == 67:
            with selected(scope):
                keys = (
                    self.web._gm()
                    .db.execute(
                        "SELECT campaign FROM gm_campaign WHERE scope=?", (scope,)
                    )
                    .fetchall()
                )
                for (key,) in keys:
                    if reference(scope, key) == ref:
                        yield key
                        return
        raise ValueError("unknown party")

    def state(self, ref, hero, **options):
        with self.resolve(ref) as key:
            result = self.web.game_state(key, hero, **options)
            if result.get("mode") == "open" and "revision" in result:
                revision = result["revision"]
                journal = self.web.game_journal(key, revision + 1, revision)
                if "error" in journal:
                    return journal
                result.update(
                    journal_entries=journal["entries"],
                    journal_before=journal["before"],
                    journal_revision=revision,
                )
            if "revision" in result and "error" not in result:
                result["recent_moves"] = self.web.recent_moves(result)
            if "party" in result:
                result["party"] = ref
            return result

    def journal(self, ref, before, revision):
        with self.resolve(ref) as key:
            return self.web.game_journal(key, before, revision)

    def history(self, ref, after):
        with self.resolve(ref) as key:
            return self.web.game_history(key, after)

    def perform(self, fn, data):
        ref = data.get("party", "")
        with self.resolve(ref) as key:
            if key != ref and type(data.get("revision")) is not int:
                raise ValueError("revision required")
            return fn({**data, "party": key})
