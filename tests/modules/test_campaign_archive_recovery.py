"""Archive gaps must not hide older public events or repeat a cursor."""

import json
import shutil

import pytest
from test_campaign_resume import open_party


@pytest.fixture(scope="module")
def voyage(tmp_path_factory):
    directory = tmp_path_factory.mktemp("voyage")
    with open_party(directory) as (gm, _):
        gm.gm_create("bay", "Port", "Pilot", "Iris")
        for turn in range(1, 91):
            action = "gm_note" if turn == 3 else f"Row {turn}"
            result = gm._resolve_turn(
                "bay", "look", turn - 1, player_text=action, narrate=False
            )
            assert json.loads(result)["revision"] == turn
        assert gm.db.execute("SELECT count(*) FROM gm_journal").fetchone()[0] == 30
    return directory / "party.db"


def replace(gm, turn, entry):
    assert (
        gm.db.execute(
            "UPDATE gm_journal SET entry=? WHERE scope='default' AND campaign='bay' AND turn=?",
            (entry, turn),
        ).rowcount
        == 1
    )


def rows(gm):
    return [
        tuple(r)
        for r in gm.db.execute(
            "SELECT turn, CAST(entry AS BLOB) FROM gm_journal ORDER BY turn"
        )
    ]


@pytest.mark.parametrize("raw", ["{", "[]", "null", b"\xff", "[" * 2000, "{}"])
def test_gaps_larger_than_a_page_preserve_older_events_across_restart(
    tmp_path, voyage, raw
):
    shutil.copyfile(voyage, tmp_path / "party.db")
    with open_party(tmp_path) as (gm, _):
        for turn in range(9, 29):
            replace(gm, turn, raw)
        gm.db.commit()
        before = rows(gm)
    with open_party(tmp_path) as (gm, _):
        page = gm.journal_page("bay", 38, 90)
        assert [r["turn"] for r in page["entries"]] == [
            *range(37, 28, -1),
            *range(8, 2, -1),
        ]
        last = page["entries"][-1]
        assert last["action"] == "gm_note" and last["spoken"]
        assert page["before"] == 3
        final = gm.journal_page("bay", page["before"], 90)
        assert [r["turn"] for r in final["entries"]] == [2, 1]
        assert final["before"] == 0
        assert rows(gm) == before


@pytest.mark.parametrize(
    "change",
    [
        {"turn": 300},
        {"turn": 21.0},
        {"turn": 20},
        {"action": ["bad"]},
        {"action": "gm_note"},
        {"text": {}},
        {"actor": ["Kai"]},
    ],
)
def test_only_well_formed_public_rows_can_advance_a_cursor(tmp_path, voyage, change):
    shutil.copyfile(voyage, tmp_path / "party.db")
    with open_party(tmp_path) as (gm, _):
        replace(
            gm,
            21,
            json.dumps({"turn": 21, "action": "look", "text": "unavailable"} | change),
        )
        gm.db.commit()
        page = gm.journal_page("bay", 36, 90)
        assert [r["turn"] for r in page["entries"]] == [*range(35, 21, -1), 20]
        assert "unavailable" not in str(page) and page["before"] == 20


def test_hidden_rows_at_end_do_not_create_an_empty_page(tmp_path, voyage):
    shutil.copyfile(voyage, tmp_path / "party.db")
    with open_party(tmp_path) as (gm, _):
        replace(gm, 1, json.dumps({"turn": 1, "action": "gm_note", "text": "private"}))
        gm.db.commit()
        page = gm.journal_page("bay", 17, 90)
        assert len(page["entries"]) == 15
        assert page["before"] == 0
        assert gm.journal_page("bay", 2, 90)["entries"] == []
        assert gm.journal_page("bay", 2, 89) == {"error": "stale"}


def test_old_entry_cannot_supply_a_panel_caption(tmp_path, voyage):
    shutil.copyfile(voyage, tmp_path / "party.db")
    with open_party(tmp_path) as (gm, _):
        entry = {
            "turn": 1,
            "action": "look",
            "text": "The pier",
            "caption": "obsolete title",
        }
        replace(gm, 1, json.dumps(entry))
        gm.db.commit()
        page = gm.journal_page("bay", 2, 90)
        assert page["entries"] == [{"turn": 1, "action": "look", "text": "The pier"}]


@pytest.mark.parametrize(
    "change",
    [
        {"action": "Go \ud800"},
        {"text": "\udfff"},
        {"actor": "Iris\ud800"},
    ],
)
def test_unencodable_entry_cannot_block_older_pages(tmp_path, voyage, change):
    shutil.copyfile(voyage, tmp_path / "party.db")
    with open_party(tmp_path) as (gm, _):
        replace(
            gm, 21, json.dumps({"turn": 21, "action": "look", "text": "Pier"} | change)
        )
        replace(
            gm,
            20,
            json.dumps(
                {"turn": 20, "action": "Sail 🚢", "text": "港", "actor": "Ирис"}
            ),
        )
        gm.db.commit()
        before = rows(gm)
    with open_party(tmp_path) as (gm, web):
        page = web.game_journal("bay", 36, 90)
        json.dumps(page, ensure_ascii=False).encode("utf-8")
        assert [r["turn"] for r in page["entries"]] == [*range(35, 21, -1), 20]
        assert page["entries"][-1] == {
            "turn": 20,
            "action": "Sail 🚢",
            "text": "港",
            "actor": "Ирис",
        }
        assert page["before"] == 20
        assert web.game_journal("bay", 20, 90)["entries"][0]["turn"] == 19
        assert rows(gm) == before


@pytest.mark.parametrize(
    "action,detail,label",
    [
        ("gm_hero", {"name": "Jo\ud800"}, "roster"),
        ("gm_turn", ["Jo\udc00"], "order_updated"),
        ("gm_place", {"Pier\udfff": {}}, "gm_place"),
    ],
)
def test_invalid_embedded_name_keeps_event_and_sheet_readable(
    tmp_path, voyage, action, detail, label
):
    shutil.copyfile(voyage, tmp_path / "party.db")
    query = "SELECT CAST(world AS BLOB) FROM gm_campaign WHERE campaign='bay'"
    with open_party(tmp_path) as (gm, _):
        world = json.loads(gm.db.execute(query).fetchone()[0])
        world["last"] = json.dumps(detail)
        row = {"action": action, "text": world["last"]}
        world["history"][-1] = {"turn": 90, **row}
        original = json.dumps(world)
        gm.db.execute(
            "UPDATE gm_campaign SET world=? WHERE campaign='bay'", (original,)
        )
        replace(gm, 21, json.dumps({"turn": 21, **row}))
        gm.db.commit()
        archive = rows(gm)
    with open_party(tmp_path) as (gm, web):
        sheet = web.game_state("bay")
        chat = web.game_history("bay")
        card = json.loads(gm.gm_state("bay"))
        for view in (sheet, chat, card):
            assert "error" not in view
            json.dumps(view, ensure_ascii=False).encode("utf-8")
        fallback = gm.lines["panel"]["timeline"][label]
        for turn in (90, 21):
            page = web.game_journal("bay", turn + 1, 90)
            assert page["entries"][0]["turn"] == turn
            assert page["entries"][0]["text"] == fallback
        assert gm.db.execute(query).fetchone()[0] == original.encode()
        assert rows(gm) == archive


def test_unicode_names_and_literal_player_text_survive_archive_gaps(tmp_path, voyage):
    shutil.copyfile(voyage, tmp_path / "party.db")
    with open_party(tmp_path) as (gm, web):
        name = "Jo 🚢"
        detail = json.dumps({"name": name})
        for turn in range(3, 27):
            replace(
                gm, turn, json.dumps({"turn": turn, "action": "look", "text": "\udfff"})
            )
        player = {"turn": 2, "action": "gm_hero", "text": r"literal \ud800"}
        replace(gm, 2, json.dumps({"minute": 30, **player}))
        replace(gm, 1, json.dumps({"turn": 1, "action": "gm_hero", "text": detail}))
        gm.db.commit()
        page = web.game_journal("bay", 27, 90)
        assert page["before"] == 0
        reply, update = page["entries"]
        assert reply == player
        assert update["turn"] == 1
        assert update["text"] == gm.lines["panel"]["timeline"]["roster_name"].format(
            name=name
        )
