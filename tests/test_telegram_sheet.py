"""Selected character sheets and progress clocks through Telegram polling."""

import json

import pytest
from test_telegram_topics import bot as bot

from ely.core.scope import reset_scope, set_scope


def populate(c, repeats=128):
    gm = c.app.registry.plugins["gm"].instance
    token = set_scope("telegram:72#t7")
    try:
        gm.gm_create("crew", world="Station", hero="Kit")
        gm.gm_hero("crew", "P2", "Jo", "pilot", 13)
        gm.gm_look("crew", "Jo", "Grey eyes. " * 80 + "Scar")
        gm.gm_body("crew", "Jo", "hair", "silver")
        gm.gm_backstory("crew", "Jo", "Long story. " * repeats + "The End.")
        gm.gm_clock("crew", "Storm", 6, 2)
        return json.loads(gm.gm_state("crew"))["revision"]
    finally:
        reset_scope(token)


def select(c):
    c.send(room=72)
    c.tap(next(label for label in c.buttons() if "Kit" in label), room=72)
    c.tap(c.t["btn_roster"], room=72)
    c.tap(next(label for label in c.buttons() if "Jo" in label), room=72)


@pytest.mark.parametrize("plain", [False, True])
@pytest.mark.parametrize("repeats", [128, 166])
def test_long_sheet_after_restart(bot, plain, repeats):
    with bot() as c:
        revision = populate(c, repeats)
        select(c)
        button = c.buttons()[c.t["btn_profile"]]
    with bot() as c:
        c.fallback = plain
        start = len(c.sent)
        c.send(room=72, button=button)
        rows = c.sent[start:]
        parts = [row.get("text") or row["rich_message"]["markdown"] for row in rows]
        assert len(parts) >= 2 and all(len(part) <= 1900 for part in parts)
        assert all("reply_markup" not in row for row in rows[:-1])
        text = "\n".join(parts)
        assert "Jo" in text and "Kit" not in text and "pilot" in text
        assert text.count("Grey eyes.") == 80 and "Scar" in text
        assert "silver" in text and text.count("Long story.") == repeats and "The End." in text
        if plain:
            assert "<details>" not in text and "**" not in text
        else:
            assert text.count("<details>") >= 3 and "**hair**" in text
            for part in parts:
                assert part.count("<details>") == part.count("</details>")
        assert c.t["btn_portrait"] in c.buttons()
        assert "Jo" in c.tap(c.t["btn_refresh"], room=72)
        token = set_scope("telegram:72#t7")
        try:
            gm = c.app.registry.plugins["gm"].instance
            assert json.loads(gm.gm_state("crew"))["revision"] == revision
            gm.gm_clock("crew", "Storm", 6, 1)
        finally:
            reset_scope(token)
        assert c.t["stale"] in c.send(button=button, room=72)


def test_progress_stays_readable_and_paged(bot):
    with bot() as c:
        populate(c)
        token = set_scope("telegram:72#t7")
        try:
            gm = c.app.registry.plugins["gm"].instance
            for i in range(8):
                gm.gm_clock("crew", f"Route {i}", 100, 99)
        finally:
            reset_scope(token)
        select(c)
        first = c.tap(c.t["btn_progress"], room=72)
        assert "Storm" in first and "▰▰▱▱▱▱" in first and "2/6" in first
        assert "Route 7" not in first and "99/100" in first
        assert "▰" * 13 not in first
        last = c.tap(c.t["btn_more"], room=72)
        assert "Route 7" in last and "Storm" not in last
        assert "Storm" in c.tap(c.t["btn_back"], room=72)


def test_sheet_limit_and_markup_inside_fields(bot):
    with bot() as c:
        populate(c)
        token = set_scope("telegram:72#t7")
        try:
            gm = c.app.registry.plugins["gm"].instance
            value = (
                "R&D <details><summary>Test</summary></details>".ljust(899, "x") + "!"
            )
            gm.gm_look("crew", "Jo", value)
            with pytest.raises(ValueError):
                gm.gm_look("crew", "Jo", value + "!")
            assert json.loads(gm.gm_sheet_show("crew", "Jo"))["look"] == value
        finally:
            reset_scope(token)
        select(c)
        start = len(c.sent)
        c.tap(c.t["btn_profile"], room=72)
        text = "\n".join(row["rich_message"]["markdown"] for row in c.sent[start:])
        assert "R&D" in text and "<summary>Test" not in text
        assert text.count("<details>") == text.count("</details>") == 3


def test_injury_profile(bot):
    with bot() as c:
        populate(c)
        token = set_scope("telegram:72#t7")
        try:
            gm = c.app.registry.plugins["gm"].instance
            gm.gm_body("crew", "Jo", "wrist", "fracture")
            gm.gm_body("crew", "Kit", "knee", "sprain")
        finally:
            reset_scope(token)
        select(c)
        start = len(c.sent)
        c.tap(c.t["btn_profile"], room=72)
        parts = [r.get("text") or r["rich_message"]["markdown"] for r in c.sent[start:]]
        text = "\n".join(parts)
        assert "wrist" in text and "fracture" in text and "504:00" in text
        assert "knee" not in text


def test_effect_profile(bot):
    with bot() as c:
        populate(c)
        token = set_scope("telegram:72#t7")
        try:
            gm = c.app.registry.plugins["gm"].instance
            gm.play("crew", "I drink two beers.", gm._read("crew")["turn"], hero="Kit")
            gm.play("crew", "I take Ember.", gm._read("crew")["turn"], hero="Jo")
        finally:
            reset_scope(token)
        select(c)
        start = len(c.sent)
        c.tap(c.t["btn_profile"], room=72)
        parts = [r.get("text") or r["rich_message"]["markdown"] for r in c.sent[start:]]
        text = "\n".join(parts)
        assert gm.lines["effects"]["substance"][0] in text and "01:30" in text
        assert gm.lines["effects"]["alcohol"][1] not in text
