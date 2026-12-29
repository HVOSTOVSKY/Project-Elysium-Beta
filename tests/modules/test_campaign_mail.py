"""Reachability, offline delivery and personal mail across shared-world turns."""

import json
from types import SimpleNamespace

import pytest

from ely.conversation import campaign
from ely.core.store import Store
from ely.i18n import pack
from plugins.gm.plugin import GameMaster


@pytest.fixture()
def gm(tmp_path):
    game = GameMaster()
    game.setup(
        SimpleNamespace(
            store=Store(tmp_path / "campaign.db"), cfg=SimpleNamespace(locale="en")
        )
    )
    game.gm_create("bay", "Harbour", "Rescue", "Iris")
    game.gm_npc("bay", "Kai", wants="Find the lamp")
    try:
        yield game
    finally:
        game.db.close()


def read(game, actor="", key="bay"):
    return json.loads(game.actor_state(key, actor))


def act(game, move, actor="", key="bay"):
    old = read(game, actor, key)
    result = json.loads(game._resolve_turn(key, move, old["revision"], hero=actor))
    assert "error" not in result, (move, result)
    return read(game, actor, key)


def reject(game, move, key="bay"):
    before = read(game, key=key)
    assert json.loads(game.gm_act(key, move, before["revision"]))["error"] == "illegal"
    assert read(game, key=key) == before


@pytest.mark.parametrize("device", ["Телефон", "Phone", "コミュニケーター", "智能手机"])
def test_missing_device_defers_delivery_and_retains_old_inbox(gm, device):
    party = gm.for_campaign("bay")
    assert read(gm)["phone"]["send_ok"]
    party.gm_item(device, "Iris")
    act(gm, "message Kai|Where?")
    sent = act(gm, "message Kai|Any news?")
    assert sent["phone"]["waiting"] == 2
    party.gm_item(device, "Iris", True)
    blocked = read(gm)
    assert not blocked["phone"]["recv_ok"] and not blocked["phone"]["send_ok"]
    assert blocked["phone"]["recv_why"] and not blocked["phone"]["inbox"]
    assert "message" not in blocked["actions"]
    assert "Where?" not in campaign(gm, "mail bay", pack("en")["game"])
    assert not json.loads(gm.gm_story("bay")).get("inbox")
    reject(gm, "message Kai|one")
    act(gm, "wait 20m")
    assert len(gm._read("bay")["inbox"]) == 2
    party.gm_item(device, "Iris")
    ret = act(gm, "wait 1m")
    assert [r.get("от") for r in ret["inbox"]] == [None, None, "Kai", "Kai"]
    assert "Harbour" in ret["inbox"][2]["текст"]
    assert "news" in ret["inbox"][3]["текст"]
    assert not ret["outbox"]
    assert act(gm, "wait 20m")["inbox"] == ret["inbox"]


def test_storage_gear_and_second_hero_are_independent(gm):
    table = gm.for_campaign("bay")
    table.gm_hero("B", "Kit")
    table.gm_item("Phone", "Iris", slot="pocket")
    table.gm_item("Smartphone", "Iris")
    act(gm, "store Smartphone")
    assert read(gm)["phone"]["send_ok"]
    gm.gm_wear("bay", "Iris", "Phone", on=False)
    lost = act(gm, "store Phone")
    assert not lost["phone"]["send_ok"] and read(gm, "Kit")["phone"]["send_ok"]
    act(gm, "message Kai|Hello", "Kit")
    act(gm, "wait 20m")
    assert len(read(gm, "Kit")["phone"]["inbox"]) == 2
    assert not read(gm)["phone"]["inbox"]
    restored = act(gm, "retrieve Phone")
    assert restored["phone"]["send_ok"]
    gm.rewind("bay", restored["revision"])
    assert not read(gm)["phone"]["send_ok"]


@pytest.mark.parametrize("origin", ["Трактир", "Castle", "旧村の郵便局", "驿站"])
def test_courier_requires_post_to_send_but_not_to_receive(gm, origin):
    gm.gm_create("fort", origin, "Travel", "Lin", era="old")
    act(gm, "meet Kai|Maps", key="fort")
    sent = act(gm, "message Kai|Where?", key="fort")
    assert sent["phone"]["medium"] == "post"
    away = act(gm, "travel Wilderness", key="fort")
    phone = away["phone"]
    assert not phone["send_ok"] and phone["recv_ok"] and origin in phone["send_why"]
    reject(gm, "message Kai|Help", key="fort")
    arrived = act(gm, "wait 180m", key="fort")
    assert arrived["phone"]["inbox"][-1]["от"] == "Kai"
    gm.gm_place("fort", "Wilderness", "A courier station")
    assert read(gm, key="fort")["phone"]["send_ok"]


def test_change_medium_and_disabled_mailbox(gm):
    def toggle(action, **values):
        gm.panel_action("bay", read(gm)["revision"], action, values)
        return read(gm)

    act(gm, "message Kai|Hello")
    post = toggle("edit", op="medium", value="post")
    assert post["phone"]["recv_ok"] and not post["phone"]["send_ok"]
    assert act(gm, "wait 20m")["phone"]["inbox"][-1]["вид"] == "сообщение"
    terminal = toggle("edit", op="medium", value="terminal")
    assert terminal["phone"]["medium"] == "terminal"
    act(gm, "message Kai|Who?")
    assert act(gm, "wait 2m")["inbox"][-1]["вид"] == "вызов"
    muted = toggle("system_toggle", name="correspondence")
    assert not muted["phone"]["inbox"] and not muted["phone"]["recv_ok"]
    assert toggle("system_toggle", name="correspondence")["phone"]["inbox"]
    assert toggle("edit", op="medium", value="auto")["phone"]["medium"] == "phone"


def test_same_contact_queue_survives_restart_and_rewind(gm, tmp_path):
    first = act(gm, "message Kai|Where?")
    act(gm, "wait 5m")
    second = act(gm, "message Kai|News?")
    assert len(second["outbox"]["Kai"]["following"]) == 1
    gm.db.close()
    gm.setup(
        SimpleNamespace(
            store=Store(tmp_path / "campaign.db"), cfg=SimpleNamespace(locale="en")
        )
    )
    remaining = first["outbox"]["Kai"]["due"] - second["simulation"]["minutes"]
    assert remaining > 0
    partial = act(gm, f"wait {remaining}m")
    assert partial["phone"]["waiting"] == 1
    assert len(partial["inbox"]) == 3
    assert "Harbour" in partial["inbox"][-1]["текст"]
    delivered = act(gm, "wait 10m")
    assert len(delivered["inbox"]) == 4
    assert "news" in delivered["inbox"][-1]["текст"]
    gm.rewind("bay", delivered["revision"])
    assert read(gm)["phone"]["waiting"] == 1
    assert act(gm, "wait 10m")["inbox"] == delivered["inbox"]


@pytest.mark.parametrize("lang", ["en", "ru", "zh", "ja"])
def test_switch_channel_in_chat_and_restore_automatic_choice(gm, lang):
    labels = pack(lang)["game"]
    before = read(gm)
    assert campaign(gm, "medium bay radio", labels) == labels["mail_method"]
    assert before == read(gm)
    assert gm.lines["mail_absent"] in campaign(gm, "medium bay post", labels)
    assert gm.lines["mail_terminal"] in campaign(gm, "medium bay terminal", labels)
    act(gm, "message Kai|Are you there?")
    assert labels["mail_waiting"] in campaign(gm, "mail bay", labels)
    assert gm.lines["mail_phone"] in campaign(gm, "medium bay auto", labels)
