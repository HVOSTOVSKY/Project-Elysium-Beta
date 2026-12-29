"""Chat-local drawing preferences and owner controls for the installed engines."""

from hashlib import sha256
from html import escape, unescape
from pathlib import Path

from . import comparisons
from .settings import Settings

AUTO = "auto"
ASPECTS = ("авто", "16:9", "9:16", "1:1", "2:1", "3:2", "2:3", "4:5")
OPTIONS = {
    "draw_sampler": ("ddrk", "comfy"),
    "draw_quality": ("balanced", "fast", "best"),
    "draw_character": ("neutral", "sharp", "smooth"),
}
PAGE_SIZE = 8


def choice(text, action):
    return {"text": text, "callback_data": action}


def identity(entry):
    data = (entry.name, entry.path, entry.sha256, entry.title)
    return sha256(repr(data).encode()).hexdigest()[:32]


class Drawing(Settings):
    def draw_setting(self, scope, key, default=None):
        return self.scoped(scope, key, None) or self.setting(key, default)

    def draw_format(self, scope):
        buttons = [
            choice(
                self.nav["draw_auto"] if aspect == "авто" else aspect,
                "set:draw_aspect:" + aspect.replace(":", "x"),
            )
            for aspect in ASPECTS
        ]
        return self.nav["draw_format_help"], [
            buttons[:3],
            buttons[3:6],
            buttons[6:],
            [choice(self.nav["draw"], "nav:draw")],
        ]

    def draw(self, scope):
        t = self.nav
        aspect = self.draw_setting(scope, "draw_aspect", "авто")
        if aspect == "авто":
            aspect = t["draw_auto"]
        lines = [t["draw"], f"{t['draw_format']} · <b>{escape(str(aspect))}</b>"]
        rows = [[choice(t["draw_format"], "nav:draw_format")]]
        if self._is_admin(scope) and self.plugin("imagegen"):
            studio = self.plugin("imagegen")
            backend = self.setting("draw_backend", getattr(studio, "default_backend", "comfy"))
            default = getattr(studio, "default_checkpoint", "") if backend == "imagine" else ""
            model = self.draw_setting(scope, "draw_model", default or AUTO)
            if model in (AUTO, "авто"):
                model = t["draw_auto"]
            lines.extend(
                [
                    t["draw_global"]
                    + " · "
                    + ("Imagine" if backend == "imagine" else "ComfyUI"),
                    t["draw_models"] + " · " + escape(str(model)[:100]),
                ]
            )
            rows.append(
                [
                    choice("ComfyUI", "set:draw_backend:comfy"),
                    choice("Imagine", "set:draw_backend:imagine"),
                ]
            )
            rows.append(
                [
                    choice(t["draw_models"], "nav:draw_models"),
                    choice(t["draw_sampler"], "nav:draw_sampler"),
                ]
            )
            rows.append([choice(t["blind"], "nav:draw_ablate")])
        return "\n".join(lines), rows

    def draw_ablate(self, scope):
        return comparisons.overview(self, scope)

    def _draw_choices(self):
        entries = self.plugin("imagegen").registry.models()
        return sorted(
            (m for m in entries if Path(m.path).is_file()),
            key=lambda m: m.name.casefold(),
        )

    def draw_models(self, scope, page=0):
        if not self._is_admin(scope):
            raise PermissionError
        models = self._draw_choices()
        count = max(1, (len(models) + PAGE_SIZE - 1) // PAGE_SIZE)
        page = min(max(0, page), count - 1)
        rows = [[choice(self.nav["draw_auto"], f"set:draw_model:{AUTO}")]]
        for item in models[page * PAGE_SIZE : (page + 1) * PAGE_SIZE]:
            rows.append(
                [choice(item.title or item.name, "set:draw_model:" + identity(item))]
            )
        moves = []
        if page:
            moves.append(choice("←", f"nav:draw_models:{page - 1}"))
        if page + 1 < count:
            moves.append(choice("→", f"nav:draw_models:{page + 1}"))
        if moves:
            rows.append(moves)
        rows.append([choice(self.nav["draw"], "nav:draw")])
        title = self.nav["draw_models"] if models else self.nav["draw_empty"]
        return f"{title} · {page + 1}/{count}", rows

    def draw_sampler(self, scope):
        if not self._is_admin(scope):
            raise PermissionError
        labels = self.nav
        rows = []
        lines = [labels["draw_sampler_help"]]
        for key, values in OPTIONS.items():
            current = self.draw_setting(scope, key, values[0])
            rows.append(
                [
                    choice(labels["draw_" + value], f"set:{key}:{value}")
                    for value in values
                ]
            )
            lines.append(labels[key] + " · " + labels.get("draw_" + str(current), "—"))
        rows.append([choice(labels["draw"], "nav:draw")])
        return "\n".join(lines), rows

    def apply_setting(self, key, value, scope):
        if not key.startswith("draw_"):
            return super().apply_setting(key, value, scope)
        if not self.plugin("comfyui"):
            raise ValueError
        if key == "draw_aspect":
            value = value.replace("x", ":")
            if value not in ASPECTS:
                raise ValueError
        elif not self._is_admin(scope) or not self.plugin("imagegen"):
            raise PermissionError
        elif key == "draw_backend" and value in ("comfy", "imagine"):
            self.set_setting(key, value)
            return value, "draw"
        elif key == "draw_model":
            if value != AUTO:
                models = self._draw_choices()
                item = next((m for m in models if identity(m) == value), None)
                if not item:
                    raise ValueError
                value = item.name
        elif value not in OPTIONS.get(key, ()):
            raise ValueError
        changed_model = (
            key == "draw_model" and self.draw_setting(scope, key, "auto") != value
        )
        self.store().set_user_setting(scope, key, value)
        if changed_model:
            frame = self.plugin("imagegen").last_frame(scope)
            if frame is not None:
                frame.update(reference="", denoise=0.0, seed=0, mask="")
        return value, "draw_sampler" if key in OPTIONS else "draw"

    def drawing(self, screen, command):
        scope = "telegram:" + screen.user
        action, key, value = (command.split(":") + [""])[:3]
        try:
            if not self.plugin("comfyui"):
                raise ValueError
            if action == "set" and key.startswith("draw_"):
                _, key = self.apply_setting(key, value, scope)
            if action == "act" and key in ("ab_next", "ab_vote", "ab_sum"):
                text, rows = comparisons.compare(self, key, value, scope)
            elif key == "draw_ablate":
                text, rows = self.draw_ablate(scope)
            elif key == "draw":
                text, rows = self.draw(scope)
            elif key == "draw_format":
                text, rows = self.draw_format(scope)
            elif key == "draw_models" and self.plugin("imagegen"):
                text, rows = self.draw_models(scope, int(value or 0))
            elif key == "draw_sampler" and self.plugin("imagegen"):
                text, rows = self.draw_sampler(scope)
            else:
                raise ValueError
        except PermissionError:
            screen.back()
            return screen.ui["denied"]
        except (OSError, ValueError, KeyError, TypeError):
            screen.back()
            return screen.labels["stale"]
        for row in rows:
            screen.row(
                *(screen.link("draw", b["callback_data"], label=b["text"]) for b in row)
            )
        screen.back()
        return unescape(text.replace("<b>", "").replace("</b>", ""))
