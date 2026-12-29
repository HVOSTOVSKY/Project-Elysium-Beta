"""Continue ordinary injuries without importing free-form medical history."""

import json
import sqlite3
from contextlib import closing

import pytest
from test_campaign_transfer import prepare
from test_party_health import connect, move

from tools.import_campaign import transfer

NOW = 9 * 1440 + 379


def record(part="кисть", severity=1, *, care=False, start=NOW):
    return {
        "часть": part,
        "тяжесть": severity,
        "с": start,
        "уход": care,
        "что": "private",
    }


def source_db(tmp_path, rows):
    source = prepare(tmp_path)
    world = {
        "здоровье": {
            "Kai": {"травмы": rows, "история": "private"},
            "Neighbour": {"травмы": [record("private", 3)]},
        }
    }
    with closing(sqlite3.connect(source)) as db, db:
        db.execute(
            "UPDATE gm_parties SET world=?, clock=?",
            (json.dumps(world), json.dumps({"day": 10, "minute": 379})),
        )
    return source


def modifier(client, who, stat="body"):
    return json.loads(client._gm().gm_check("port", who, stat))["result"]["modifier"]


@pytest.mark.parametrize("grade,days,price", [(1, 2, 150), (2, 7, 600), (3, 21, 2500)])
@pytest.mark.parametrize("care", [True, False])
def test_injury_expires_on_the_shared_clock(tmp_path, grade, days, price, care):
    span = days * 1440 // (2 if care else 1)
    source = source_db(
        tmp_path, [record("левая кисть", grade, care=care, start=NOW - 10)]
    )
    original = source.read_bytes()
    dest = tmp_path / "game.db"
    assert transfer(source, dest, "p", "port")["active_injuries"] == 0
    preview = transfer(source, dest, "p", "port", with_health=True)
    assert preview["active_injuries"] == 1 and not dest.exists()
    report = transfer(source, dest, "p", "port", with_health=True, apply=True)
    assert report == preview | {"applied": True} and source.read_bytes() == original
    with closing(sqlite3.connect(dest)) as db:
        raw = db.execute("SELECT world FROM gm_campaign").fetchone()[0]
        assert "private" not in raw and "Neighbour" not in raw
    client = connect(dest, "en")
    try:
        patient = client.game_state("port", "Kai")
        assert patient["clinic"]["actions"][0]["price"] == price
        assert patient["hp"] == 10 and not patient["wounds"] and not patient["bleed"]
        assert patient["injuries"][0]["until"] == NOW + span - 10
        assert any("левая кисть" in row for row in patient["hero"]["state"])
        assert (
            modifier(client, "Kai")
            == modifier(client, "Kai", "agility")
            == -min(2, grade)
        )
        assert modifier(client, "Kai", "mind") == modifier(client, "Iris") == 0
    finally:
        client._gm().db.close()


@pytest.mark.parametrize("locale", ["ru", "en", "ja", "zh"])
def test_staggered_recovery_after_restart_and_undo(tmp_path, locale):
    source = source_db(
        tmp_path,
        [
            record("локоть", 2, start=NOW - 7 * 1440 + 1),
            record("плечо", 1, care=True, start=NOW - 1440 + 2),
            record("нос", 1, start=NOW - 2880),
        ],
    )
    dest = tmp_path / "game.db"
    r = transfer(source, dest, "p", "port", with_health=True, apply=True)
    assert r["active_injuries"] == 2
    client = connect(dest, locale)
    try:
        assert modifier(client, "Kai") == -2
        move(client, "Iris", "wait 1m")
    finally:
        client._gm().db.close()
    client = connect(dest, locale)
    try:
        assert modifier(client, "Kai") == -1
        sheet = client.game_state("port", "Kai")
        assert [i["part"] for i in sheet["injuries"]] == ["плечо"]
        assert any("00:01" in row for row in sheet["hero"]["state"])
        move(client, "Iris", "wait 1m")
        after = client.game_state("port", "Kai")
        assert not after["injuries"] and after["hp"] == 10
        client._gm().rewind("port", after["revision"])
        assert modifier(client, "Kai") == -1
        move(client, "Iris", "wait 1m")
        assert modifier(client, "Kai") == 0
    finally:
        client._gm().db.close()


@pytest.mark.parametrize(
    "rows",
    [
        None,
        {},
        [3],
        [record(" ")],
        [record("а" * 61)],
        [record("private\nnotes")],
        [record(start=NOW + 1)],
        [record(start=-1)],
        [record(severity=True)],
        [record(severity=4)],
        [record(care=1)],
        [record()] * 65,
    ],
)
def test_malformed_injuries_fail_before_writing(tmp_path, rows):
    source = source_db(tmp_path, rows)
    dest = tmp_path / "game.db"
    with pytest.raises(ValueError):
        transfer(source, dest, "p", "port", apply=True, with_health=True)
    assert not dest.exists()
    transfer(source, dest, "p", "port", apply=True)
