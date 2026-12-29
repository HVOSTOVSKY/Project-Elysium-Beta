"""Read the native instrument catalog from the build used for desktop rendering."""

import math
import os
import subprocess
from pathlib import Path

from . import native
from .faust import Instruments, _show


class ForgeBank(Instruments):
    def __init__(self, home, devices):
        super().__init__(home)
        self.user_presets = self.home / "music" / "presets-forge"
        self.devices = devices

    def ids(self):
        return sorted(self.devices)

    def meta(self, iid):
        if iid not in self.devices:
            raise ValueError(f"нет инструмента Forge «{iid}»")
        return {
            "key": "forge",
            "id": iid,
            "kind": "Forge",
            "description": "Нативный синтезатор",
            **self.devices[iid],
        }

    def find(self, name):
        return super().find(
            {"сайрен": "sirin", "seiren": "sirin", "tartar": "razlom"}.get(
                name.strip().casefold(), name
            )
        )

    def presets(self, iid):
        factory = self.meta(iid)["presets"]
        return {
            **factory,
            **{
                f"Мои · {name}": params
                for name, params in self._user_bank(iid).items()
            },
        }

    def value(self, param, raw):
        for value, label in param.get("menu", []):
            if str(raw).strip().casefold() == label.casefold():
                return float(value)
        try:
            value = float(str(raw).replace(",", "."))
        except ValueError:
            raise ValueError(f"Проверь значение для {param['id']}") from None
        if (
            not math.isfinite(value)
            or not param["min"] <= value <= param["max"]
            or param.get("menu")
            and not value.is_integer()
        ):
            raise ValueError(f"Проверь диапазон ручки {param['id']}")
        return value

    def save_preset(self, iid, name, params):
        specs = {row["id"]: row for row in self.meta(iid)["params"]}
        if not params:
            raise ValueError("нет параметров для сохранения")
        for key, value in params.items():
            if (
                key not in specs
                or type(value) not in (float, int)
                or not math.isfinite(value)
                or (specs[key].get("menu") and value != int(value))
                or not specs[key]["min"] - 1e-6 <= value <= specs[key]["max"] + 1e-6
            ):
                raise ValueError(f"проверь параметр Forge «{key}»")
        return "Мои · " + super().save_preset(
            iid, (name or "").removeprefix("Мои · "), params
        )

    def describe(self, iid, params=None, query=""):
        rows = [p for p in self.meta(iid)["params"] if not p.get("hidden")]
        groups = list(dict.fromkeys(p["group"] for p in rows))
        text = ["Группы (фильтр values) — " + ", ".join(groups)]
        for p in rows:
            key = p["id"]
            label = f"{p['group']} {key} {p['name']}"
            if query.casefold() not in label.casefold():
                continue
            val = (params or {}).get(key, p["default"])
            span = f"{p['min']}…{p['max']}"
            if query and p.get("menu"):
                span = ", ".join(f"{v}={n}" for v, n in p["menu"])[:250]
            text.append(f"{label} = {_show(p, val)} ({span})")
            if len(text) >= 70:
                text.append("Уточни группу или id в values.")
                break
        return "\n".join(text)

def for_plugin(plugin):
    if hasattr(plugin, "_forge"):
        return plugin._forge
    if not hasattr(plugin, "home"):
        return plugin.ely
    override = os.environ.get("ELYSIUM_DESKTOP_RENDERER")
    binary = Path(override).expanduser() if override else native.installed(plugin.home)
    if not binary:
        return plugin.ely
    try:
        plugin._forge = ForgeBank(plugin.home, native.forge_catalog(binary, home=plugin.home))
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise ValueError(
            f"Не удалось открыть банк Forge. Проверь сборку десктопа: {error}"
        ) from error
    return plugin._forge
