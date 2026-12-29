"""Private hero edits and party direction through installed Telegram polling."""

import json

import pytest
from test_telegram_sheet import populate, select
from test_telegram_topics import bot as bot

from ely.core.scope import reset_scope, set_scope


def current(c):
    token = set_scope("telegram:72#t7")
    try:
        gm = c.app.registry.plugins["gm"].instance
        return json.loads(gm.gm_state("crew"))
    finally:
        reset_scope(token)


def press(c, label):
    assert all(len(key.encode()) <= 64 for key in c.buttons().values())
    text = c.tap(label, room=72)
    assert "/gm" not in text
    assert len(text) <= 1900
    return text


def master(c, name):
    select(c)
    press(c, c.t["btn_profile"])
    lines = c.app.registry.plugins["gm"].instance.lines
    labels = lines["master_labels"]
    caption = ("⚙ " if name == "party" else "") + labels[name]
    assert caption in c.buttons()
    press(c, caption)
    return labels, lines["master"]


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_telegram_master_hero(bot, lang):
    with bot() as c:
        populate(c)
        c.cfg.locale = lang
    with bot() as c:
        c.fallback = lang in ("ja", "ru")
        labels, options = master(c, "race")
        press(c, labels["ancestry_signs"])
        wings = options["signs"]["крылья"]
        old = c.buttons()[wings]
        press(c, wings)
        assert "✓ " + wings in c.buttons()
        assert c.t["stale"] in c.send(button=old, room=72)
        labels, options = master(c, "race")
        press(c, labels["ancestry_fields"])
        assert c.t["sheet_reply"] in press(c, options["features"]["голос"])
        prompt = len(c.sent)
    with bot() as c:
        assert not c.send("Other", room=72, reply=prompt, thread=8)
        page = c.send("Quiet <voice>", room=72, reply=prompt)
        assert "Quiet" in page and "<voice>" not in page
        assert c.t["stale"] in c.send("Late", room=72, reply=prompt)
        labels, options = master(c, "race")
        press(c, labels["transform"])
        press(c, labels["three_days"])
        press(c, options["ancestry"]["elf"])
        assert "1/3" in press(c, labels["advance"])
        press(c, labels["pause"])
        assert labels["resume"] in c.buttons()
        state = current(c)
        jo = state["heroes"]["Jo"]
        assert not state.get("signs") and not state.get("transition")
        assert jo["signs"] == ["крылья"] and jo["features"]["голос"] == "Quiet <voice>"
        assert jo["transition"]["stage"] == 1 and jo["transition"]["pace"] == 3
        assert jo["transition"]["paused"]
        press(c, labels["resume"])
        assert "0/3" in press(c, labels["back_stage"])
        press(c, labels["revert"])
        assert "transition" not in current(c)["heroes"]["Jo"]
        press(c, labels["transform"])
        press(c, labels["instant_change"])
        press(c, options["ancestry"]["elf"])
        assert current(c)["heroes"]["Jo"]["race"] == "elf"
        press(c, labels["previous"])
        assert current(c)["heroes"]["Jo"]["race"] == "human"
        press(c, labels["ancestry_fields"])
        press(c, options["features"]["голос"])
        c.send("-", room=72, reply=len(c.sent))
        assert not current(c)["heroes"]["Jo"].get("features")


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_telegram_master_party(bot, lang):
    with bot() as c:
        populate(c)
        c.cfg.locale = lang
    with bot() as c:
        labels, options = master(c, "party")
        press(c, labels["era"])
        press(c, options["eras"]["фэнтези"])
        press(c, labels["style"])
        siege = options["presets"]["siege"]
        if siege not in c.buttons():
            press(c, c.t["btn_more"])
        press(c, siege)
        assert set(current(c)["directions"]) == {
            "pressure",
            "brief",
            "survival",
            "morals",
        }
        assert current(c)["era"] == "фэнтези"
        press(c, options["groups"]["voice"])
        press(c, "✓ " + options["styles"]["brief"])
        assert "brief" not in current(c)["directions"]
        press(c, labels["party"])
        press(c, labels["topics"])
        topic, caption = next(
            iter(c.app.registry.plugins["gm"].instance.lines["topics"].items())
        )
        press(c, caption)
        assert topic in current(c)["themes"]
        press(c, labels["party"])
        press(c, labels["default_style"])
        assert current(c)["directions"]
        press(c, c.t["sheet_cancel"])
        assert current(c)["directions"]
        press(c, labels["default_style"])
        assert c.t["btn_choose"] not in c.buttons()
        confirm = c.app.registry.plugins["gm"].instance.lines["practice"]["confirm"]
        assert options["reset"] in press(c, confirm)
        assert not current(c)["directions"] and current(c)["era"] == "фэнтези"
        assert topic in current(c)["themes"]


def test_telegram_master_previous_focus_and_topic_are_stale(bot):
    with bot() as c:
        rev = populate(c)
        labels, options = master(c, "race")
        press(c, labels["ancestry_signs"])
        callback = c.buttons()[options["signs"]["крылья"]]
        c.send(button=callback, room=72, thread=8)
        c.send(button=callback, room=-1007)
        assert current(c)["revision"] == rev
        select(c)
        press(c, c.t["btn_roster"])
        press(c, next(name for name in c.buttons() if "Kit" in name))
        assert c.t["stale"] in c.send(button=callback, room=72)
        assert current(c)["revision"] == rev


def test_telegram_master_pacing_and_pagination(bot):
    with bot() as c:
        populate(c)
        labels, options = master(c, "party")
        gm = c.app.registry.plugins["gm"].instance
        topics = list(gm.lines["topics"].items())
        for key, name in options["groups"].items():
            press(c, name)
            assert labels["one_day"] not in c.buttons()
            assert labels["party"] in c.buttons(), key
            press(c, labels["party"])
        press(c, labels["topics"])
        press(c, c.t["btn_more"])
        key, caption = topics[6]
        press(c, caption)
        assert key in current(c)["themes"]
        assert "✓ " + caption in c.buttons()
        press(c, "✓ " + caption)
        assert key not in current(c)["themes"]
        press(c, c.t["btn_back"])
        assert topics[0][1] in c.buttons()
        press(c, labels["party"])
        press(c, labels["cast"])
        labels_cast = options["people"]
        press(c, next(label for label in labels_cast.values() if label in c.buttons()))
        assert current(c)["population"] != "none"
        master(c, "race")
        press(c, labels["transform"])
        assert labels["one_day"] in c.buttons()


def test_telegram_master_cancel_retires_confirmation_and_preserves_style(bot):
    with bot() as c:
        populate(c)
        labels, options = master(c, "party")
        press(c, labels["style"])
        press(c, next(iter(options["presets"].values())))
        previous = current(c)
        press(c, labels["default_style"])
        confirm = c.app.registry.plugins["gm"].instance.lines["practice"]["confirm"]
        expired = c.buttons()[confirm]
        press(c, c.t["sheet_cancel"])
    with bot() as c:
        assert c.t["stale"] in c.send(button=expired, room=72)
        assert current(c)["directions"] == previous["directions"]
        assert current(c)["revision"] == previous["revision"]


def test_telegram_master_rejects_field_reply_after_focus_change(bot):
    with bot() as c:
        rev = populate(c)
        labels, options = master(c, "race")
        press(c, labels["ancestry_fields"])
        press(c, options["features"]["голос"])
        prompt = len(c.sent)
        select(c)
        press(c, c.t["btn_roster"])
        press(c, next(name for name in c.buttons() if "Kit" in name))
        assert c.t["stale"] in c.send("Wrong hero", room=72, reply=prompt)
        assert current(c)["revision"] == rev


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_telegram_master_sheet_readback(bot, lang):
    with bot() as c:
        n = populate(c)
        c.cfg.locale = lang
        token = set_scope("telegram:72#t7")
        try:
            gm = c.app.registry.plugins["gm"].instance
            for data in [
                {"op": "raceentry", "value": "крылья"},
                {"op": "racefield", "field": "голос", "value": "Bright <voice>"},
                {"op": "racetf", "value": "elf", "pace": "медленно"},
                {"op": "racectl", "value": "+1"},
                {"op": "racectl", "value": "пауза"},
            ]:
                n = gm.panel_action("crew", n, "edit", {"hero": "Jo", **data})[
                    "revision"
                ]
        finally:
            reset_scope(token)
    with bot() as c:
        c.fallback = lang in {"en", "zh"}
        select(c)
        lines = c.app.registry.plugins["gm"].instance.lines
        labels = lines["master_labels"]
        options = lines["master"]
        start = len(c.sent)
        press(c, c.t["btn_profile"])
        chunks = [
            r.get("text") or r["rich_message"]["markdown"] for r in c.sent[start:]
        ]
        assert all(len(text) <= 1900 for text in chunks)
        sheet = "\n".join(chunks)
        assert options["signs"]["крылья"] in sheet and "Bright" in sheet
        assert "<voice>" not in sheet and options["features"]["голос"] in sheet
        assert options["ancestry"]["elf"] in sheet and "1/3" in sheet
        assert labels["three_days"] in sheet and "⏸" in sheet
        assert ("<details>" in sheet) != c.fallback
        press(c, c.t["btn_roster"])
        press(c, next(k for k in c.buttons() if "Kit" in k))
        assert "Bright" not in press(c, c.t["btn_profile"])
        assert current(c)["revision"] == n


@pytest.mark.parametrize("lang", ["en", "ru", "ja", "zh"])
def test_telegram_master_currency(bot, lang):
    with bot() as c:
        populate(c)
        c.cfg.locale = lang
    with bot() as c:
        labels, options = master(c, "party")
        before = current(c)
        press(c, labels["currency"])
        press(c, "JPY")
        assert current(c)["economy"]["unit"] == "JPY"
        assert current(c)["coins"] == before["coins"]
        press(c, labels["era"])
        press(c, options["eras"]["старина"])
        assert labels["currency"] not in c.buttons()
