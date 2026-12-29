"""Travel and early shift choice from a seated Telegram player."""

import pytest
from test_game_panels import enter
from test_game_panels import panel as panel


@pytest.mark.parametrize(
    "lang,phrase",
    [
        ("ru", "Еду на работу"),
        ("en", "I'm going to work"),
        ("ja", "出勤します"),
        ("zh", "我去上班"),
    ],
)
def test_commute(panel, lang, phrase, monkeypatch):
    import socket

    def offline(*args):
        raise OSError("offline")

    monkeypatch.setattr(socket.socket, "connect", offline)
    with panel(lang) as ui:
        gm = ui.gm
        gm.ctx.llm = None
        gm.gm_create("bay", "Quay", "Find a pilot", "Iris")
        gm.gm_place("bay", "Quay", ways="Tower @ 10m")
        s = ui.state()
        gm.panel_action(
            "bay",
            s["revision"],
            "records",
            {"text": "job Iris: Guard | 8-16 | 95 | Tower"},
        )
        enter(ui)
        ui.tap(ui.t["btn_sit"])
        msg = ui.tap(reply=phrase)
        assert "Tower" in msg
        current = ui.state()
        card = current["shift_card"]
        cb = ui.buttons()[card["варианты"][0]["label"]]
        assert ui.t["stale"] in ui.tap(callback=cb, user="73")
        assert ui.state() == current
        assert "08:00" in ui.tap(callback=cb)
        assert ui.state()["location"] == "Tower"
        early = ui.buttons()[gm.lines["finance"]["skip_shift"]]
        assert ui.t["stale"] in ui.tap(callback=cb)
        ui.tap(callback=early)
        assert ui.state()["coins"] == s["coins"] + 95 and ui.state()["hour"] == 16
