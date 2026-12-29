"""Manage model-driven channels alongside standard reactions."""

from ely.core.avatar import LAYERS, reaction
from ely.kernel import Risk, tool


def control(layer, description):
    fields = {
        "name": {"type": "string", "enum": list(LAYERS[layer])},
        "duration": {
            "type": "number",
            "minimum": 0.5,
            "maximum": 60,
            "description": "Секунды",
        },
        "intensity": {"type": "number", "minimum": 0, "maximum": 1},
    }
    if layer == "gaze":
        for key in ("x", "y"):
            fields[key] = {"type": "number", "minimum": -1, "maximum": 1}
    return tool(
        description,
        {
            "type": "object",
            "properties": fields,
            "required": ["name"],
            "additionalProperties": False,
        },
        risk=Risk.SAFE,
    )

class Body:
    def _react(self, layer, name, duration, intensity, x=0.0, y=0.0):
        event = reaction(layer, name, duration, intensity, x, y)
        self.ctx.bus.emit("avatar.act", by="tool", **event)
        return f"Передала аватару {layer} {name} на {duration:g} с"

    @control("pose", "Изменить позу и наклон корпуса.")
    def avatar_pose(
        self, name: str, duration: float = 6.0, intensity: float = 1.0
    ) -> str:
        return self._react("pose", name, duration, intensity)

    @control("expression", "Показать выражение лица. Речь и моргание сохраняются.")
    def avatar_expression(
        self, name: str, duration: float = 5.0, intensity: float = 1.0
    ) -> str:
        return self._react("expression", name, duration, intensity)

    @control("gesture", "Однократно выполнить жест из локального банка.")
    def avatar_gesture(
        self, name: str, duration: float = 6.0, intensity: float = 1.0
    ) -> str:
        return self._react("gesture", name, duration, intensity)

    @control("gaze", "Перевести взгляд. Для point x вправо, y вниз, от −1 до 1.")
    def avatar_gaze(
        self,
        name: str,
        duration: float = 4.0,
        intensity: float = 1.0,
        x: float = 0.0,
        y: float = 0.0,
    ) -> str:
        return self._react("gaze", name, duration, intensity, x, y)

    @control("aura", "Подсветить вставки костюма, сохранив цвет асфоделя.")
    def avatar_mood_aura(
        self, name: str, duration: float = 8.0, intensity: float = 1.0
    ) -> str:
        return self._react("aura", name, duration, intensity)

    @control(
        "scene", "Показать занятие аватара без запуска студии или отправки файлов."
    )
    def avatar_scene_action(
        self, name: str, duration: float = 8.0, intensity: float = 1.0
    ) -> str:
        return self._react("scene", name, duration, intensity)
