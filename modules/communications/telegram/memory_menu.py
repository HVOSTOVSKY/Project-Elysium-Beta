"""Private memory pages backed by the delivery journal."""

from .game import PrivateMenu


class MemoryMenu(PrivateMenu):
    prefix = "mem"

    def review(self, app, ui):
        memory = getattr(app.registry.plugins.get("memory"), "instance", None)
        if not hasattr(memory, "review"):
            return ui["offline"]
        self.ui = ui
        self.admin = app.registry.channels["telegram"].role_of(self.user) == "admin"
        topic = self.ids[0].partition("#t")[2]
        scope = "telegram:" + self.user + ("#t" + topic if topic else "")
        self.data = memory.review(scope)
        kind, offset, notice = "", 0, ""
        if self.callback:
            button = self.resolve()
            if not button:
                return self._stale()
            _, action, kind, revision, offset = button
            if action != "open" and kind == "candidates" and not self.admin:
                return self._stale()
            if action == "open" and kind == "overview":
                return self._screen(kind, 0)
            if kind not in self.data.queues:
                return self._stale()
            if action in ("batch_yes", "batch_no", "remove", "close"):
                return self._preview(action, kind, revision, offset)
            if action != "open":
                if action not in (
                    "yes",
                    "no",
                    "apply_yes",
                    "apply_no",
                    "erase",
                    "finish",
                    "select",
                ):
                    return self._stale()
                first, digest = revision
                if not self.data.decide(
                    kind,
                    first,
                    digest,
                    keep=action in ("yes", "apply_yes", "select"),
                    batch=action in ("apply_yes", "apply_no"),
                ):
                    return self._stale()
                notice = ui["ready"] + "\n\n"
                if kind != "conflicts":
                    offset = 0
        return notice + self._screen(kind, offset)

    def _button(self, label, action, kind, revision=None, offset=0):
        return self.button(action, kind, revision, offset, caption=label)

    def _stale(self):
        self.row(self._button(self.ui["memory_refresh"], "open", "claims"))
        return self.ui["memory_stale"]

    @staticmethod
    def _text(row):
        title = f"{row['entity']} · {row['slot']}\n" if "entity" in row else ""
        quote = str(row.get("quote") or "").strip()
        return title + row["value"] + (f"\n«{quote}»" if quote else "")

    def _preview(self, action, kind, revision, offset):
        first, digest = revision
        if action.startswith("batch"):
            rows = self.data.items(kind, limit=self.data.batch_size)
            next_action = "apply_yes" if action == "batch_yes" else "apply_no"
            title = self.ui[
                "memory_group_yes" if action == "batch_yes" else "memory_group_no"
            ]
        else:
            rows = self.data.items(kind, offset)
            next_action = "erase" if action == "remove" else "finish"
            title = self.ui["memory_delete" if action == "remove" else "memory_close"]
        if (
            not rows
            or rows[0]["id"] != first
            or self.data.revision(kind, rows) != digest
        ):
            return self._stale()
        self.row(
            self._button(self.ui["memory_apply"], next_action, kind, revision, offset),
            self._button(self.ui["memory_cancel"], "open", kind, offset=offset),
        )
        lines = [f"{i}. {self._text(row)}" for i, row in enumerate(rows, 1)]
        return title + "\n\n" + "\n\n".join(lines)

    def _screen(self, kind, offset):
        with self.db.transaction("memory.view"):
            counts = self.data.counts()
            if kind != "overview" and not counts.get(kind):
                kind = next(
                    (k for k in ("claims", "candidates", "conflicts") if counts[k]), ""
                )
                offset = 0
            if kind == "overview" or not kind:
                kind = "overview"
                preview, indexed = self.data.overview()
                rows = []
            else:
                offset = min(max(offset, 0), counts[kind] - 1)
                rows = self.data.items(kind, offset, limit=self.data.batch_size)
                if not rows:
                    return self._stale()
                if kind == "conflicts":
                    rows = self.data.conflict(rows[0])
                    offset = self.data.conflict_offset(rows[0])
        ui = self.ui
        if kind == "overview":
            lines = [
                ui["memory_overview"],
                ui["memory_confirmed"].format(count=counts["known"] + counts["facts"]),
                ui["memory_waiting"].format(count=counts["claims"] + counts["candidates"]),
            ]
            if counts["conflicts"]:
                lines.append(ui["memory_disputed"].format(count=counts["conflicts"]))
            lines.append(ui["memory_search_off"] if indexed is None else
                         ui["memory_indexed"].format(count=indexed))
            if preview:
                lines.append("")
                for value in preview:
                    value = " ".join(value.split())
                    lines.append("• " + (value[:149] + "…" if len(value) > 150 else value))
            elif not any(counts.values()):
                lines.append(ui["memory_empty"])
            text = "\n".join(lines)
        else:
            row = rows[0]
            token = [row["id"], self.data.revision(kind, [row])]
            label = ui["memory_" + kind]
            text = f"{label} · {offset + 1}/{counts[kind]}\n\n" + self._text(row)
            step = 1
            if kind == "candidates" and not self.admin:
                text = ui["memory_owner_review"] + "\n" + text
            elif kind in ("claims", "candidates"):
                text = ui["memory_review"] + "\n" + text
                self.row(
                    self._button(ui["memory_yes"], "yes", kind, token),
                    self._button(ui["memory_no"], "no", kind, token),
                )
                if offset == 0 and len(rows) > 1:
                    batch = [row["id"], self.data.revision(kind, rows)]
                    self.row(
                        self._button(ui["memory_group_yes"], "batch_yes", kind, batch),
                        self._button(ui["memory_group_no"], "batch_no", kind, batch),
                    )
            elif kind == "conflicts":
                step = len(rows)
                digest = self.data.revision(kind, rows)
                text = (
                    label
                    + "\n\n"
                    + "\n\n".join(
                        f"{i}. {self._text(option)}" for i, option in enumerate(rows, 1)
                    )
                )
                for start in range(0, len(rows), 4):
                    self.row(
                        *(
                            self._button(
                                f"✓ {i}", "select", kind, [option["id"], digest]
                            )
                            for i, option in enumerate(
                                rows[start : start + 4], start + 1
                            )
                        )
                    )
            elif kind == "facts":
                self.row(
                    self._button(ui["memory_remove"], "remove", kind, token, offset)
                )
            elif kind == "notes":
                self.row(self._button(ui["memory_close"], "close", kind, token, offset))
            moves = []
            if offset:
                target = offset - 1
                moves.append(
                    self._button(ui["memory_prev"], "open", kind, offset=target)
                )
            if offset + step < counts[kind]:
                moves.append(
                    self._button(ui["memory_next"], "open", kind, offset=offset + step)
                )
            if moves:
                self.row(*moves)
        links = [
            self._button(ui["memory_" + key], "open", key)
            for key, count in counts.items()
            if count and key != kind
        ]
        for index in range(0, len(links), 2):
            self.row(*links[index : index + 2])
        label = ui["memory_refresh"] if kind == "overview" else ui["memory_overview"]
        self.row(self._button(label, "open", "overview"))
        return text
