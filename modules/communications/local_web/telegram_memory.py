"""Memory cards visible to the authenticated Mini App user."""

import hashlib

ACTIONS = {
    "claims": ("claim_keep", "claim_drop"),
    "candidates": ("candidate_approve", "candidate_reject"),
    "conflicts": ("conflict_choose",),
    "facts": ("fact_delete",),
    "notes": ("note_close",),
    "known": (),
}
KINDS = {action: kind for kind, actions in ACTIONS.items() for action in actions}


class TelegramMemory:
    def __init__(self, app, auth):
        self.store = app.store
        self.plugin = getattr(app.registry.plugins.get("memory"), "instance", None)
        self.owner = bool(auth.get("owner"))
        self.scope = f"telegram:{int(auth['user']['id'])}"
        self.scopes = {self.scope}
        if self.owner:
            telegram = app.registry.channels["telegram"]
            self.scopes.update(f"telegram:{chat}" for chat in telegram._audience())
            self.scopes.update(
                u["scope"]
                for u in self.store.users()
                if u["scope"] and u["scope"] != "общее"
            )

    def _facts(self, scope):
        for fact in self.store.facts(scope=scope, include_global=False):
            revision = hashlib.sha256(
                repr((fact.scope, fact.id, fact.text, fact.tags, fact.updated)).encode()
            ).hexdigest()
            yield {
                "id": fact.id,
                "text": fact.text,
                "detail": scope,
                "scope": scope,
                "revision": revision,
                "actions": ACTIONS["facts"],
            }

    def cards(self):
        out = {
            key: [] for key in ("facts", "candidates", "conflicts", "notes", "known")
        }
        for scope in sorted(
            self.scopes, key=lambda value: (value != self.scope, value)
        ):
            if self.plugin is None:
                out["facts"].extend(self._facts(scope))
                continue
            review = self.plugin.review(scope)
            for kind in review.queues:
                if kind in {"notes", "known"} and scope != self.scope:
                    continue
                group = "candidates" if kind == "claims" else kind
                with self.store.db.transaction("memory.cards"):
                    revisions = {}
                    for row in review.items(kind, limit=200):
                        title = (
                            f"{row['entity']} · {row['slot']} — "
                            if "entity" in row
                            else ""
                        )
                        detail = [scope] if self.owner else []
                        if row.get("quote") and (self.owner or kind != "candidates"):
                            detail.append(str(row["quote"])[:160])
                        card = {
                            "id": row["id"],
                            "scope": scope,
                            "text": title + row["value"],
                            "detail": " · ".join(detail),
                        }
                        if ACTIONS[kind] and (self.owner or kind == "facts"):
                            card["actions"] = ACTIONS[kind]
                            if kind == "conflicts":
                                slot = row["entity_id"], row["slot"]
                                if slot not in revisions:
                                    revisions[slot] = review.revision(
                                        kind, review.conflict(row)
                                    )
                                card["revision"] = revisions[slot]
                            else:
                                card["revision"] = review.revision(kind, [row])
                        out[group].append(card)
        return out

    def decide(self, data):
        action = data["action"]
        kind = KINDS[action]
        scope = str(data.get("scope") or "")
        if (
            scope not in self.scopes
            or (not self.owner and kind != "facts")
            or (kind == "notes" and scope != self.scope)
        ):
            raise PermissionError("Нет доступа к записи")
        key = int(str(data.get("id") or ""))
        revision = str(data.get("revision") or "")
        if self.plugin is not None:
            if self.plugin.review(scope).decide(
                kind,
                key,
                revision,
                keep=action in ("claim_keep", "candidate_approve", "conflict_choose"),
            ):
                return {"ok": True}
        elif kind == "facts":
            with self.store.db.transaction("memory.delete"), self.store.db.savepoint():
                if any(
                    x["id"] == key and x["revision"] == revision
                    for x in self._facts(scope)
                ):
                    self.store.delete_fact(key)
                    return {"ok": True}
        raise ValueError("Запись изменилась. Обновите список.")
