"""Short-lived effects follow the selected hero and the shared campaign clock."""

import json

import pytest
from test_party_health import move
from test_party_health import party as party


def say(client, line, hero="Kit"):
    state = client.game_state("port", hero)
    client.game_say(
        {"party": "port", "hero": hero, "revision": state["revision"], "text": line}
    )
    return client.game_state("port", hero)


def check(client, stat, hero="Kit"):
    return json.loads(client._gm().gm_check("port", hero, stat))["result"]["modifier"]


def wait(client, minutes, who="Kit"):
    move(client, "Iris", f"wait {minutes}m")
    return client.game_state("port", who)


@pytest.mark.parametrize(
    "line",
    [
        "Я выпиваю три бокала вина.",
        "I drink three glasses of wine.",
        "ワインを三杯飲む。",
        "我喝了三杯葡萄酒。",
    ],
)
def test_drink_clock(party, line):
    state = say(party, line)
    assert check(party, "agility") == -2
    assert check(party, "mind") == -2
    assert check(party, "body") == check(party, "mind", "Iris") == 0
    assert state["history"][-1]["action"] == line
    wait(party, 119)
    assert check(party, "agility") == -2
    wait(party, 1)
    assert check(party, "mind") == -1
    wait(party, 120)
    assert check(party, "mind") == 0
    wait(party, 120)
    assert check(party, "agility") == 0
    assert check(party, "mind") == -1
    wait(party, 359)
    assert check(party, "mind") == -1
    wait(party, 1)
    assert check(party, "mind") == 0
    assert not party.game_state("port", "Kit").get("intoxication")


@pytest.mark.parametrize(
    "line",
    [
        "Принимаю искру.",
        "I take Ember.",
        "エンバーを飲む。",
        "我服用火花。",
    ],
)
def test_ember_clock(party, line):
    first = say(party, line)
    assert check(party, "spirit") == check(party, "mind") == -1
    assert check(party, "body") == 0
    assert first["simulation"]["dependence"]["ember"]["толерантность"] == 5
    second = say(party, line)
    assert second["simulation"]["dependence"]["ember"]["толерантность"] == 10
    assert check(party, "spirit") == check(party, "mind") == -2
    assert check(party, "body") == -1
    assert check(party, "agility") == 0
    assert check(party, "spirit", "Iris") == 0
    wait(party, 89)
    assert check(party, "body") == -1
    wait(party, 1)
    assert check(party, "body") == 0 and check(party, "mind") == -1
    wait(party, 90)
    assert check(party, "mind") == 0
    assert not party.game_state("port", "Kit").get("intoxication")


def test_overdose(party):
    for _ in range(3):
        third = say(party, "I take Ember.")
    assert not third.get("injuries")
    fourth = say(party, "I take Ember.")
    assert len(fourth.get("injuries", [])) == 1
    injury = fourth["injuries"][0]
    assert injury["severity"] == 2 and "Overdose" in fourth["last"]
    assert injury["until"] == fourth["simulation"]["minutes"] + 7 * 1440
    assert fourth["intoxication"]["substance"] == third["intoxication"]["substance"]
    assert fourth["needs"]["боль"] == 8
    assert check(party, "body") == -3
    assert not party.game_state("port", "Iris").get("injuries")
    assert say(party, "I take Ember.")["injuries"] == [injury]
    after = wait(party, 270)
    assert not after.get("intoxication") and after["injuries"] == [injury]
    assert check(party, "body") == -2
    move(party, "Kit", "hospital")
    assert not party.game_state("port", "Kit")["injuries"]


def test_separate_clocks_and_sober(party):
    say(party, "Я выпиваю два бокала вина.")
    say(party, "Принимаю искру.")
    assert check(party, "mind") == -2
    assert check(party, "spirit") == -1
    say(party, "I drink two beers.", "Iris")
    move(party, "Kit", "fix", code="sober")
    assert check(party, "mind") == -1
    assert check(party, "agility") == 0
    assert check(party, "mind", "Iris") == -1
    assert (
        party.game_state("port", "Kit")["simulation"]["dependence"]["ember"][
            "толерантность"
        ]
        == 5
    )
    snap = wait(party, 84)
    assert not snap.get("intoxication"), (
        snap.get("intoxication"),
        snap["simulation"]["minutes"],
    )
    assert check(party, "spirit") == 0
    assert check(party, "mind", "Iris") == -1
    wait(party, 36)
    assert check(party, "mind", "Iris") == 0


@pytest.mark.parametrize(
    ("party", "label", "hang", "substance"),
    [
        ("en", "Heavily intoxicated", "Hangover", "Mild effect"),
        ("ru", "Сильное опьянение", "Похмелье", "Слабое действие"),
        ("ja", "泥酔", "二日酔い", "軽い作用"),
        ("zh", "酩酊大醉", "宿醉", "轻微影响"),
    ],
    indirect=["party"],
)
def test_personal_status(party, label, hang, substance):
    immediate = say(party, "I drink three beers.")
    assert any(label in row and "02:00" in row for row in immediate["hero"]["state"])
    assert not party.game_state("port", "Iris")["hero"].get("effect_lines")
    rows = say(party, "I take Ember.")["hero"]["effect_lines"]
    assert any(substance in row and "01:30" in row for row in rows)
    assert any(label in row and "01:54" in row for row in rows)
    state = wait(party, 354)
    assert len(state["hero"]["effect_lines"]) == 1
    assert hang in state["hero"]["effect_lines"][0]
    assert "06:00" in state["hero"]["effect_lines"][0]
    assert not wait(party, 360)["hero"]["effect_lines"]


def legacy(tmp_path, state):
    import sqlite3
    from contextlib import closing

    from test_campaign_transfer import prepare

    source = prepare(tmp_path)
    world = {"здоровье": {"Kai": state, "Absent": {"хмель": {"уровень": 2, "с": 357}}}}
    with closing(sqlite3.connect(source)) as db, db:
        db.execute(
            "UPDATE gm_parties SET world=?,clock=?",
            (json.dumps(world), json.dumps({"day": 1, "minute": 720})),
        )
    return source


def test_legacy_effects(tmp_path):
    from test_party_health import connect

    from tools.import_campaign import transfer

    source = legacy(
        tmp_path,
        {
            "хмель": {"уровень": 3, "с": 600, "пик": 3, "заметки": "private"},
            "вещества": {"уровень": 2, "с": 631, "название": "private"},
        },
    )
    old = source.read_bytes()
    target = tmp_path / "after.db"
    assert transfer(source, target, "p", "port").get("active_effects") == 0
    preview = transfer(source, target, "p", "port", with_health=True)
    assert preview["active_effects"] == 2 and not target.exists()
    result = transfer(source, target, "p", "port", with_health=True, apply=True)
    assert result == preview | {"applied": True} and old == source.read_bytes()
    app = connect(target, "en")
    try:
        state = app.game_state("port", "Kai")
        assert "private" not in json.dumps(state)
        assert state["intoxication"]["alcohol"]["level"] == 2
        assert check(app, "mind", "Kai") == -3
        assert check(app, "mind", "Iris") == 1
        wait(app, 1, "Kai")
        assert check(app, "mind", "Kai") == -2
        wait(app, 239, "Kai")
        assert app.game_state("port", "Kai")["intoxication"] == {"hangover_until": 1320}
        wait(app, 360, "Kai")
        assert check(app, "mind", "Kai") == 0
    finally:
        app._gm().db.close()


def test_will(party):
    say(party, "Принимаю искру.")
    assert check(party, "воля") == -1


@pytest.mark.parametrize(
    "state",
    [
        {"хмель": {"уровень": 3, "пик": 1, "с": 123}},
        {"хмель": {"уровень": True, "с": 600}},
        {"вещества": {"уровень": 4, "с": 600}},
        {"вещества": {"уровень": 2, "с": 721}},
        {"похмелье": -1},
    ],
)
def test_invalid_effects(tmp_path, state):
    from tools.import_campaign import transfer

    target = tmp_path / "after.db"
    with pytest.raises(ValueError):
        transfer(
            legacy(tmp_path, state), target, "p", "port", with_health=True, apply=True
        )
    assert not target.exists()


@pytest.mark.parametrize(
    "line",
    [
        "Я не пью вино.",
        "She drinks beer.",
        "I drink water.",
        "I take medicine.",
        "I take Ember?",
        "我没喝酒。",
        "ワインを飲まない。",
        "Принимаю искру, если разрешат.",
    ],
)
def test_ordinary_speech(line):
    from plugins.gm import effects

    assert effects.spoken(line) is None


def test_long_wait(party):
    say(party, "Я выпиваю три бокала вина.")
    say(party, "Принимаю искру.")
    assert not wait(party, 720).get("intoxication")
    assert check(party, "mind") == 0


@pytest.mark.parametrize("case", ["android", "disabled", "stale", "direct"])
def test_rejected_move(party, case):
    gm = party._gm()
    if case == "android":
        move(party, "Kit", "edit", op="race", value="android")
    if case == "disabled":
        move(party, "Iris", "system_toggle", name="addiction")
    saved = gm._read("port")
    if case == "direct":
        result = gm.gm_act("port", "consume", saved["turn"])
    else:
        revision = saved["turn"] - int(case == "stale")
        result = gm.play("port", "I drink three beers.", revision, hero="Kit")
    assert json.loads(result).get("error") and gm._read("port") == saved
