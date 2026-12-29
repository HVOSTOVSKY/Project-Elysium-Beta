"""The desktop service should only start input helpers for actual input."""

from types import SimpleNamespace
from unittest.mock import Mock

from modules.integrations.desktop import plugin, touch


def test_loading_the_desktop_plugin_does_not_start_input(tmp_path, monkeypatch):
    ensure = Mock()
    monkeypatch.setattr(touch.Touch, "ensure", ensure)
    desktop = plugin.DesktopPlugin()
    desktop.setup(
        SimpleNamespace(
            cfg=SimpleNamespace(paths=SimpleNamespace(home=tmp_path)),
            log=Mock(),
        )
    )
    assert desktop.enabled
    ensure.assert_not_called()


def test_input_starts_the_service_without_changing_autostart(tmp_path, monkeypatch):
    socket = tmp_path / "socket"
    monkeypatch.setattr(touch, "SOCKET", socket)
    start = Mock(side_effect=lambda *a, **kw: socket.touch())
    monkeypatch.setattr(touch.subprocess, "run", start)
    device = touch.Touch(run=Mock(return_value=""), spawn=Mock())
    device.click()
    device.click()
    assert device.run.call_count == 2
    assert start.call_count == 1
    assert start.call_args.args[0] == ["systemctl", "--user", "start", "ydotool"]
    device.spawn.assert_not_called()
