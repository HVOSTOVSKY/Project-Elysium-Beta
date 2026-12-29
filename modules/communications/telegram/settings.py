"""Preferences shared by the Telegram Mini App and the active profile."""

from ely.kernel import flags


class Settings:
    FLAG_SYSTEMS = (
        ("affect", "Эмоции", "Эмоциональные реакции"),
        ("habits", "Привычки", "Наблюдение за привычками"),
        ("tom", "Контекст", "Модель собеседника"),
    )

    def __init__(self, channel, store):
        self.channel = channel
        self._store = store

    def store(self):
        return self._store

    def plugin(self, name):
        return getattr(self.channel.app.registry.plugins.get(name), "instance", None)

    def plugin_flag(self, key):
        plugin = self.plugin(key)
        return bool(plugin and plugin.flag("enabled", True))

    def scoped(self, scope, key, default=None):
        return self.store().user_setting(scope, key, default)

    def setting(self, key, default=None):
        return self.scoped("global", key, default)

    def set_setting(self, key, value):
        self.store().set_user_setting("global", key, value)

    def _is_admin(self, scope):
        return self.channel._owner() == scope.partition(":")[2]

    def apply_setting(self, key, value, scope):
        chat = scope.split(":", 1)[1]
        if key == "morning_time":
            self.store().briefing_set(chat, deliver_at=value, enabled=1)
        elif key == "morning_toggle":
            self.store().briefing_set(
                chat, enabled=int(not self.store().briefing(chat).get("enabled"))
            )
        elif key == "daily_time":
            self.store().set_user_setting(scope, "evening_time", value)
        elif key in {"daily_evening", "longread"}:
            setting = "evening_enabled" if key == "daily_evening" else "auto_telegraph"
            self.store().set_user_setting(
                scope, setting, not self.scoped(scope, setting, key == "daily_evening")
            )
        elif not self._is_admin(scope):
            raise PermissionError("Owner required")
        elif (
            key == "flag"
            and value in {f[0] for f in self.FLAG_SYSTEMS}
            and self.plugin(value)
        ):
            flags.set_value(self.store(), value, "enabled", not self.plugin_flag(value))
        elif key in {
            "progress",
            "stream",
            "voice_reply",
            "daily_promises",
            "digest_swap",
            "morning_raise",
        }:
            setting = key + "_model" if key in {"digest_swap", "morning_raise"} else key
            target = (
                value
                if type(value) is bool
                else not self.setting(setting, key != "digest_swap")
            )
            self.set_setting(setting, target)
        elif key == "router_mode" and self.plugin("router"):
            self.plugin("router").mode = value
            self.set_setting(key, value)
        else:
            raise ValueError("Измените эту настройку в профиле")
        return "Сохранено", (
            "morning"
            if key.startswith("morning_")
            else "daily"
            if key.startswith("daily_")
            else "settings"
        )
