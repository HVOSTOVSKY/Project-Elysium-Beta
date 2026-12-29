"""Compare contact relationships across the journal, controls and restored turns."""

import pytest
from test_campaign_employment import act, opened, restore, view


def start(gm):
    for who in ("Ada West", "Bo", "Ren", "Nia"):
        gm.gm_npc("bay", who)


def write(gm, text, hero="Kai"):
    return gm.panel_action(
        "bay", view(gm, hero)["revision"], "records", {"text": text, "hero": hero}
    )


def graph(gm, hero="Kai"):
    state = view(gm, hero)
    return gm.panel_view(state, state)["edit"]["contacts"]


def test_drop_source_preserves_incoming_edges_and_other_heroes(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        start(gm)
        act(gm, "npc_link Ada|Bo|friend")
        act(gm, "npc_link Ada|Bo|friend", "Kai")
        act(gm, "npc_link Ada|Ren|colleague", "Kai")
        act(gm, "npc_link Nia|Ada|boss", "Kai")
        act(gm, "npc_unlink Ada|", "Kai", reject=True)
        result = act(gm, "npc_unlink Ada", "Kai")
        assert set(result["simulation"]["ties"]) == {"Nia"}
        assert "Bo" in view(gm)["simulation"]["ties"]
        act(gm, "npc_unlink Ada", "Kai", reject=True)
        gm.rewind("bay", result["revision"], steps=1)
        assert len(view(gm, "Kai")["simulation"]["ties"]["Ada West"]) == 2


@pytest.mark.parametrize(
    "lang,key,role,cold",
    [
        ("ru", "Связь", "друг", "холодно"),
        ("en", "Connection", "friend", "cold"),
        ("ja", "人間関係", "友人", "冷淡"),
        ("zh", "人际关系", "朋友", "冷淡"),
    ],
)
def test_contact_records_and_editor(tmp_path, lang, key, role, cold):
    restore(tmp_path, [])
    with opened(tmp_path, lang) as gm:
        start(gm)
        write(gm, f"{key} Kai：Ada — Bo {role} {cold}\nСвязь Kai: Ada — Ren соперник")
        assert view(gm)["simulation"]["ties"] == {}
        card = graph(gm)
        assert len(card["edges"]) == 2
        assert card["edges"][0]["warmth"] == -2
        assert card["edges"][0]["role"] == "friend"
        assert card["rivals"] == ["Ada West → Ren"]
        assert graph(gm, "Iris")["edges"] == []
        write(gm, f"{key} Kai: Bo — Ada -")
        assert len(graph(gm)["edges"]) == 1
        write(gm, f"{key}: Ada — -")
        assert not graph(gm)["edges"]
        write(gm, "Связь Ada West: мать/дочь по договору")
        assert "Ada West" in view(gm, "Kai")["kinship"]


def edit(gm, hero="Kai", **op):
    return gm.panel_action(
        "bay",
        view(gm, hero)["revision"],
        "edit",
        {"op": "contacts", "hero": hero, **op},
    )


def test_record_batch_rolls_back_and_hidden_graph_stays_out_of_other_views(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        start(gm)
        write(gm, "Связь Kai: Bo — Ren подруга")
        assert "Kai" not in view(gm)["ledger"].get("связи", {})
        assert view(gm, "Kai")["simulation"]["ties"]["Ren"][0]["кем"] == "подруга"
        before = view(gm, "Kai")
        for bad in (
            "Связь Kai: Ada — Bo друг\nСвязь Kai: Bo — Missing друг",
            "Связь Iris: Bo — Ren -",
            "Связь Kai: Bo — Bo друг",
            "Связь Kai: Bo — Ren сосед странно",
        ):
            with pytest.raises(ValueError):
                write(gm, bad)
            assert view(gm, "Kai") == before
        gm.panel_action(
            "bay", before["revision"], "system_toggle", {"name": "reputation"}
        )
        s = view(gm, "Kai")
        assert "contacts" not in gm.panel_view(s, s)["edit"]
        assert "связи" not in s["ledger"]
        with pytest.raises(ValueError):
            write(gm, "Связь Kai: Bo — -")
        with pytest.raises(ValueError):
            edit(gm, value="clear", confirm=True)
        gm.panel_action("bay", s["revision"], "system_toggle", {"name": "reputation"})
        assert len(graph(gm)["edges"]) == 1


def test_previewed_pair_and_clear_are_exact_and_reversible(tmp_path):
    restore(tmp_path, [])
    with opened(tmp_path) as gm:
        start(gm)
        act(gm, "npc_link Ada|Bo|neighbor")
        edit(gm, value="add", left="Ren", right="Bo", role="boss")
        edit(gm, value="add", left="Bo", right="Ren", role="enemy")
        edit(gm, value="add", left="Ren", right="Nia", role="rival")
        assert "Ren → Nia" in graph(gm)["rivals"]
        before = view(gm, "Kai")
        for op in (
            {"value": "drop", "left": "Ren"},
            {"value": "clear"},
            {"value": "clear", "confirm": 1},
            {"value": "remove", "left": "Ren", "right": "Bo"},
            {
                "value": "add",
                "left": "Bo",
                "right": "Ren",
                "role": "enemy",
                "warmth": False,
            },
        ):
            with pytest.raises(ValueError):
                edit(gm, **op)
            assert view(gm, "Kai") == before
        edit(gm, value="remove", left="Ren", right="Bo", confirm=True)
        assert {r["role"] for r in graph(gm)["edges"]} == {"enemy", "rival"}
        assert "Ren → Bo" in graph(gm)["rivals"]
        with pytest.raises(ValueError):
            gm.panel_action(
                "bay",
                before["revision"],
                "edit",
                {
                    "op": "contacts",
                    "hero": "Kai",
                    "value": "clear",
                    "confirm": True,
                },
            )
        after = edit(gm, value="clear", confirm=True)
    with opened(tmp_path) as gm:
        assert not graph(gm)["edges"] and len(graph(gm, "Iris")["edges"]) == 1
        gm.rewind("bay", after["revision"], steps=1)
        assert len(graph(gm)["edges"]) == 2
