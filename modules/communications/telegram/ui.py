"""Private Telegram controls for model scheduling and the installed skill library."""

from hashlib import sha256
from html import escape

from ely.i18n import pack

from .comparisons import compare
from .comparisons import item_tag as item_tag
from .drawing import AUTO as AUTO
from .drawing import Drawing

OPTIONS = {
    "morning_raise": ("briefing", "brief_start", True),
    "digest_swap": ("memory", "memory_swap", False),
}
PAGE = 8


def revision(skill):
    return sha256(repr(skill).encode("utf-8")).hexdigest()


def button(label, callback):
    return {"text": label, "callback_data": callback}


class Menu(Drawing):
    def __init__(self, channel):
        super().__init__(channel, getattr(getattr(channel, "ctx", None), "store", None))
        labels = pack(getattr(getattr(channel, "cfg", None), "locale", "ru"))
        self.mini = labels["mini"]
        self.nav = labels["navigation"]

    def _is_admin(self, scope):
        if hasattr(self.channel, "_owner"):
            return super()._is_admin(scope)
        chat = scope.partition(":")[2]
        admins = getattr(getattr(self.channel, "tg", None), "admin_chats", ())
        return bool(
            admins
            and str(admins[0]) == chat
            and chat.isdecimal()
            and self.channel.role_of(int(chat)) == "admin"
        )

    def options(self):
        return [key for key, (plugin, _, _) in OPTIONS.items() if self.plugin(plugin)]

    def option(self, key):
        _, label, default = OPTIONS[key]
        return self.mini[label], bool(self.setting(key + "_model", default))

    def automation(self, screen, action, key, target):
        available = self.options()
        if action == "model_pref":
            if key not in available or type(target) is not bool:
                screen.back()
                return screen.labels["stale"]
            self.apply_setting(key, target, f"telegram:{screen.user}")
        for item in available:
            title, enabled = self.option(item)
            caption = ("✓ " if enabled else "○ ") + title
            screen.row(screen.link("model_pref", item, not enabled, label=caption))
        screen.back()
        return (
            self.mini["settings"]
            + "\n\n"
            + "\n".join(
                self.mini[
                    "memory_swap_hint"
                    if item == "digest_swap"
                    else "brief_start_switch"
                ]
                for item in available
            )
        )

    def _model_card(self, scope, item):
        if not self._is_admin(scope):
            raise PermissionError("Owner required")
        title, enabled = self.option(item)
        state = self.nav["yes" if enabled else "no"]
        if item == "morning_raise" and not enabled:
            state = self.nav["model_idle"]
        return f"<b>{escape(title)}</b>: {state}", [[button(title, f"set:{item}:x")]]

    def morning(self, scope):
        return self._model_card(scope, "morning_raise")

    def settings(self, scope):
        return self._model_card(scope, "digest_swap")

    def daily(self, scope):
        enabled = self.scoped(scope, "evening_enabled", True)
        at = self.scoped(scope, "evening_time", self.plugin("daily").evening_time)
        state = self.nav["enabled" if enabled else "disabled"]
        title = self.nav["evening"]
        return f"{title} · {state} · {at}", [[button(title, "set:daily_evening:x")]]

    def catalog(self, scope):
        if not self._is_admin(scope):
            raise PermissionError("Owner required")
        plugin = self.plugin("skills")
        if not plugin:
            return []
        if library := getattr(plugin, "library", None):
            library.invalidate()
        return sorted(plugin.all(), key=lambda x: (x.stage != "draft", x.name))

    def review(self, screen, action, key, version, page):
        scope = f"telegram:{screen.user}"
        entries = self.catalog(scope)
        notice = ""
        if action != "skills":
            selected = next((entry for entry in entries if entry.name == key), None)
            if not selected or (version and revision(selected) != version):
                notice = self.nav["changed_skill"]
            elif action == "open_skill":
                if selected.stage == "draft":
                    stamp = revision(selected)
                    screen.row(
                        screen.link(
                            "approve_skill", key, stamp, page, self.nav["approve_draft"]
                        ),
                        screen.link(
                            "trash_skill", key, stamp, page, self.nav["delete"]
                        ),
                    )
                screen.row(screen.link("skills", page=page, label=self.mini["skills"]))
                return f"**{key}**\n{selected.description}\n\n{selected.body}"
            elif selected.stage != "draft" or not version:
                notice = self.nav["changed_skill"]
            elif action == "trash_skill":
                screen.row(
                    screen.link(
                        "discard_skill", key, version, page, self.nav["remove"]
                    ),
                    screen.link("open_skill", key, version, page, self.mini["cancel"]),
                )
                return self.nav["trash_skill"].format(key)
            else:
                plugin = self.plugin("skills")
                try:
                    if action == "approve_skill":
                        plugin.library.write(
                            selected, meta={"stage": "tested"}, reason="review"
                        )
                    elif action == "discard_skill" and not plugin.library.trash(
                        selected
                    ):
                        notice = screen.ui["error"]
                except (ValueError, OSError):
                    notice = self.nav["changed_skill"]
                entries = self.catalog(scope)
        pages = max(1, (len(entries) + PAGE - 1) // PAGE)
        page = min(max(0, page), pages - 1)
        visible = entries[page * PAGE : (page + 1) * PAGE]
        for entry in visible:
            screen.row(
                screen.link("open_skill", entry.name, page=page, label=entry.name)
            )
        arrows = [
            screen.link("skills", page=n, label=label)
            for n, label in ((page - 1, "←"), (page + 1, "→"))
            if 0 <= n < pages
        ]
        if arrows:
            screen.row(*arrows)
        screen.back()
        drafts = sum(item.stage == "draft" for item in entries)
        title = f"**{self.mini['skills']}** · {page + 1}/{pages}"
        summary = f"{self.nav['drafts']} · {drafts}   {self.nav['active_skills']} · {len(entries) - drafts}"
        return "\n".join(
            filter(
                None,
                (
                    notice,
                    title,
                    summary,
                    *(
                        f"• {item.name} — {item.short}"
                        for item in visible
                        if item.stage == "draft"
                    ),
                ),
            )
        )

    def skills(self, scope, page="0"):
        entries = self.catalog(scope)
        start = max(0, int(page)) * PAGE
        lines, rows = [self.mini["skills"]], []
        for item in entries[start : start + PAGE]:
            name = item.name
            row = [button(name, f"act:skill_show:{name}")]
            if item.stage == "draft":
                lines.append(f"• <b>{escape(name)}</b> {escape(item.short)}")
                row.extend(
                    [
                        button(self.nav["approve_draft"], f"act:skill_ok:{name}"),
                        button(self.nav["delete"], f"act:skill_drop:{name}"),
                    ]
                )
            else:
                lines.append(escape(name))
            rows.append(row)
        return "\n".join(lines), rows

    def act(self, action, name, chat, scope):
        if scope not in {f"tg:{chat}", f"telegram:{chat}"}:
            raise PermissionError("Chat mismatch")
        if action in ("ab_next", "ab_vote", "ab_sum"):
            if not self._is_admin(scope):
                return self.nav["blind_denied"], "draw"
            try:
                text, rows = compare(self, action, name, scope)
            except (OSError, ValueError, KeyError, TypeError):
                return self.nav["stale"], "draw_ablate"
            self.channel.bot.send(chat, text, keyboard=rows)
            return text, "draw_ablate"
        skill = next((s for s in self.catalog(scope) if s.name == name), None)
        if skill and action == "skill_show":
            return getattr(skill, "body", "") or skill.short, "skills"
        if skill and skill.stage == "draft":
            plugin = self.plugin("skills")
            if action == "skill_ok":
                return plugin.promote(name, "tested"), "skills"
            if action == "skill_drop":
                return plugin.drop(name), "skills"
        return self.nav["changed_skill"], "skills"
