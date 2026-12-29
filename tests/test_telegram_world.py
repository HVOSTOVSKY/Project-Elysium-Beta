"""Build a free campaign through Telegram messages, callbacks and replies."""

import json
from contextlib import closing, contextmanager
from types import SimpleNamespace

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.channels import Transport
from ely.conversation import Conversations
from ely.core.llm import LLM
from ely.core.scope import reset_scope, set_scope
from ely.i18n import pack


@pytest.fixture
def client(tmp_path, monkeypatch, request):
    desktop = getattr(request, "param", None) == "desktop"
    cfg = prepare(
        tmp_path, monkeypatch, "telegram gm" + (" local_web miniapp" if desktop else "")
    )
    if desktop:
        cfg.telegram.admin_chats = ["72", "73"]
    sent, updates = [], []
    monkeypatch.setattr(LLM, "chat", lambda *a, **k: pytest.fail("unexpected model"))
    monkeypatch.setattr(
        LLM, "chat_json", lambda *a, **k: pytest.fail("unexpected planner")
    )

    def api(method, url, headers, data):
        if url.endswith("getUpdates"):
            return {"ok": True, "result": updates}
        if url.endswith("sendRichMessage"):
            raise OSError("HTTP 400")
        if url.endswith("sendMessage"):
            sent.append(data)
            return {"ok": True, "result": {"message_id": len(sent)}}
        return {"ok": True}

    @contextmanager
    def open_client(lang="en"):
        cfg.locale = lang
        with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
            transport = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", api)
            gm = app.registry.plugins["gm"].instance

            def buttons():
                return {
                    b["text"]: b["callback_data"]
                    for row in sent[-1]["reply_markup"]["inline_keyboard"]
                    for b in row
                }

            def send(label="", *, text="", reply=0, callback="", user=72):
                event = len(sent) + 1
                msg = {
                    "chat": {"id": user, "type": "private"},
                    "message_id": 100 + event,
                }
                if label or callback:
                    payload = {
                        "callback_query": {
                            "id": str(event),
                            "from": {"id": user},
                            "message": msg,
                            "data": callback or buttons()[label],
                        }
                    }
                else:
                    payload = {
                        "message": {
                            **msg,
                            "from": {"id": user},
                            "text": text or "/game",
                            "reply_to_message": {
                                "message_id": reply,
                                "from": {"is_bot": True},
                            },
                        }
                    }
                updates[:] = [{"update_id": event, **payload}]
                transport.poll()
                assert len(sent) == event
                assert "/gm" not in sent[-1]["text"]
                return sent[-1]["text"]

            def field(label, value):
                send(label)
                return send(text=value, reply=len(sent))

            token = set_scope("telegram:72")
            try:
                yield SimpleNamespace(
                    t=pack(lang)["game"],
                    send=send,
                    field=field,
                    buttons=buttons,
                    app=app,
                    gm=gm,
                    number=lambda: len(sent),
                    worlds=lambda: json.loads(gm.gm_list())["parties"],
                )
            finally:
                reset_scope(token)

    return open_client


def enter(ui):
    ui.send()
    t = ui.t["builder"]
    return ui.send(t["open"])


@pytest.mark.parametrize("lang", ["ru", "en", "zh", "ja"])
def test_make_world_and_resume_with_no_commands(client, lang):
    with client(lang) as ui:
        enter(ui)
        b = ui.t["builder"]
        ui.field(b["title"], "Fog")
        ui.field(b["world"], "Old Pier")
        ui.send(b["premise"])
        prompt = ui.number()
    with client(lang) as ui:
        assert "Old Pier" in ui.send(text="Find the ferry", reply=prompt)
        old = ui.buttons()[b["hero"]]
        assert ui.t["stale"] in ui.send(callback=old, user=73)
        assert "Old Pier" not in ui.send(user=73)
        assert "Old Pier" in enter(ui)
        assert ui.t["stale"] in ui.send(text="Overwrite", reply=prompt)
        enter(ui)
        ui.field(b["hero"], "Kai, pilot")
        ui.field(b["tone"], "Noir")
        ui.field(b["era"], "1924")
        ui.field(b["objective"], "Return the map")
        ui.send(b["map_free"])
        ui.send(b["people"])
        ui.send(b["counts"]["few"])
        ui.send(b["style"])
        ui.send(b["styles"]["cinema"])
        ui.send(b["themes"])
        ui.send(b["topics"]["trade"])
        ui.send(b["topics"]["crime"])
        summary = ui.send(b["done"])
        assert "Return the map" in summary and b["topics"]["trade"] in summary
        assert not ui.worlds()
        start = ui.buttons()[b["start"]]
        assert "Kai" in ui.send(callback=start)
        assert ui.t["btn_refresh"] in ui.buttons()
        assert ui.t["stale"] in ui.send(callback=start)
        (row,) = ui.worlds()
        key = row["key"]
    with client(lang) as ui:
        state = ui.gm._read(key)
        assert state["name"] == "Kai" and state["hero"] == "Kai, pilot"
        assert state["title"] == "Fog" and state["world"] == "Old Pier"
        assert state["era"] == "1924" and state["tone"] == "Noir"
        assert state["objective"] == "Return the map" and not state["freeplay"]
        assert not state["map_free"] and len(state["npcs"]) == 3
        assert state["themes"] == ["trade", "crime"]
        assert "cinematic" in state["directions"]
        assert state["premise"] == "Find the ferry"
        assert "Old Pier" not in enter(ui)


def test_remove_draft_invalidates_prompt_and_does_not_create_party(client):
    with client() as ui:
        enter(ui)
        b = ui.t["builder"]
        ui.send(b["title"])
        prompt = ui.number()
        assert b["invalid"] in ui.send(text="x" * 121, reply=prompt)
        ui.send(b["title"])
        prompt = ui.number()
        ui.send(b["done"])
        discard = ui.buttons()[b["discard"]]
        ui.send(callback=discard)
        ui.send(b["confirm_discard"])
        assert ui.t["stale"] in ui.send(text="Old title", reply=prompt)
        assert "Old title" not in enter(ui)
        assert b["required"] in ui.send(b["start"])
        assert not ui.worlds()


def test_suggestion_is_explicit_editable_and_separate_from_character(
    client, monkeypatch
):
    with client() as ui:
        enter(ui)
        b = ui.t["builder"]
        ui.field(b["title"], "Fog")
        ui.field(b["hero"], "Private Hero")
        assert b["share"] in ui.send(b["suggest"])
        calls = []

        def plan(messages, schema, **kw):
            calls.append(messages)
            assert "Private Hero" not in str(messages)
            assert "Fog" in str(messages)
            return (
                {}
                if len(calls) == 1
                else {"world": "Docks", "premise": "Find the pilot"}
            )

        monkeypatch.setattr(ui.app.llm, "chat_json", plan)
        assert b["unavailable"] in ui.send(b["confirm"])
        ui.send(b["suggest"])
        confirm = ui.buttons()[b["confirm"]]
        assert "Find the pilot" in ui.send(callback=confirm)
        assert not ui.worlds()
        assert ui.t["stale"] in ui.send(callback=confirm)
        assert len(calls) == 2
        enter(ui)
        ui.send(b["suggest"])
        ui.send(b["confirm"])
        assert "Find the pilot" in ui.send(b["accept"])
        ui.field(b["premise"], "Get aboard")
        ui.send(b["hero"])
        ui.send(b["clear"])
        assert "1/5" in ui.send(b["start"])
        (row,) = ui.worlds()
        state = ui.gm._read(row["key"])
        assert state["premise"] == "Get aboard" and state["world"] == "Docks"
        assert state["awaiting_hero"] and state["freeplay"]


def test_prompt_invalidates_other_buttons_and_keeps_old_world_on_rejection(client):
    with client() as ui:
        enter(ui)
        b = ui.t["builder"]
        ui.field(b["world"], "Docks")
        ui.field(b["premise"], "Search the waterfront")
        start = ui.buttons()[b["start"]]
        ui.send(b["world"])
        prompt = ui.number()
        assert ui.t["stale"] in ui.send(callback=start)
        assert not ui.worlds()
        assert "Docks" in ui.send(text="x" * 801, reply=prompt)
        ui.send(b["suggest"])
        confirm = ui.buttons()[b["confirm"]]
        ui.send(b["done"])
        assert ui.t["stale"] in ui.send(callback=confirm)


def test_discard_during_generation_does_not_revive_draft(client, monkeypatch):
    with client() as ui:
        enter(ui)
        b = ui.t["builder"]
        ui.field(b["title"], "Old draft")
        ui.send(b["suggest"])

        def cancel_in_flight(*args, **kwargs):
            db = ui.app.store.db
            assert not db.in_transaction
            with db.transaction():
                db.execute("DELETE FROM telegram_world_drafts WHERE sender='72'")
            return {"world": "Deleted", "premise": "Late suggestion"}

        monkeypatch.setattr(ui.app.llm, "chat_json", cancel_in_flight)
        assert ui.t["stale"] in ui.send(b["confirm"])
        assert "Old draft" not in enter(ui)
        assert not ui.worlds()


@pytest.mark.parametrize("client", ["desktop"], indirect=True)
def test_builder_to_desktop_and_back(client):
    from test_workstation_port import query

    from ely.workstation import backend

    with client() as ui:
        enter(ui)
        b = ui.t["builder"]
        ui.field(b["world"], "Docks")
        ui.field(b["premise"], "Signal the ferry")
        ui.field(b["hero"], "Kai, Pilot")
        ui.send(b["start"])
        initial = ui.buttons()[ui.t["btn_clock"]]
        (row,) = ui.worlds()
    with client() as ui, backend(ui.app) as env:
        base = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
        headers = {"Origin": base, "X-Elysium-Key": env["ELY_WORKSTATION_KEY"]}
        (linked,) = query(base, "/api/game/parties", headers)["parties"]
        assert "Docks" in linked["title"] and linked["key"] != row["key"]
        move = {"party": linked["key"], "revision": 0, "text": "work"}
        assert query(base, "/api/game/say", headers, move)["revision"] == 1
        assert ui.t["stale"] in ui.send(callback=initial)
        ui.send()
        ui.send(next(label for label in ui.buttons() if "Kai" in label))
        ui.send(ui.t["btn_clock"])
        ui.send(ui.t["clock_short"])
        state = query(base, "/api/game/state?party=" + linked["key"], headers)
        assert state["revision"] == 2 and state["minute"] == 15
        web = ui.app.registry.plugins["local_web"].instance
        assert (
            web.telegram_g_state({"user": {"id": 72}}, {"party": row["key"]})[
                "revision"
            ]
            == 2
        )
        assert (
            web.telegram_g_state({"user": {"id": 73}}, {"party": row["key"]})["error"]
            == "missing"
        )


def test_whole_idea_requires_consent_and_validates_model_choices(client, monkeypatch):
    idea = "An archivist in 1924 follows a missing ferry. A tense investigation."
    with client() as ui:
        ui.send(text="/start")
        ui.send(ui.t["btn_game"])
        b = ui.t["builder"]
        ui.send(b["open"])
        ui.field(b["title"], "Prior draft")
        ui.field(b["hero"], "Private Hero")
        assert b["idea_share"] in ui.field(b["idea"], idea)
        assert not ui.worlds()
        calls = []

        def plan(messages, schema, **kwargs):
            calls.append(json.loads(messages[-1]["content"]))
            assert calls[-1] == {"idea": idea}
            assert "trade" in schema["properties"]["themes"]["items"]["enum"]
            return {
                "title": "Fog",
                "world": "Docks",
                "era": "1924",
                "tone": "Noir",
                "hero": "Kai, archivist",
                "premise": "The pier is empty",
                "objective": "Find the ferry",
                "people": "few",
                "style": "thriller",
                "themes": ["crime", "trade"] if len(calls) > 1 else ["invalid-theme"],
            }

        monkeypatch.setattr(ui.app.llm, "chat_json", plan)
        assert b["unavailable"] in ui.send(b["confirm"])
        assert "Prior draft" in enter(ui)
        assert idea in ui.send(b["idea"])
        ui.send(text=idea, reply=ui.number())
        preview = ui.send(b["confirm"])
        assert "Kai" in preview and b["topics"]["crime"] in preview
        assert not ui.worlds()
        ui.send(b["done"])
        assert "Prior draft" in enter(ui)
        ui.field(b["idea"], idea)
        ui.send(b["confirm"])
        assert "1924" in ui.send(b["accept"])
        ui.field(b["world"], "Harbor")
        ui.send(b["start"])
        (row,) = ui.worlds()
        state = ui.gm._read(row["key"])
        assert state["world"] == "Harbor" and state["name"] == "Kai"
        assert state["style"] == "thriller" and state["themes"] == ["crime", "trade"]
        assert not state["freeplay"] and state["objective"] == "Find the ferry"
        assert idea not in str(state) and "Private Hero" not in str(state)


@pytest.mark.parametrize(
    ("locale", "first", "job", "last"),
    [
        ("en", "Ray", "Courier", "Adele"),
        ("ja", "レイ", "配達員", "アデル"),
        ("zh", "雷", "信使", "阿黛尔"),
        ("ru", "Рэй", "Курьер", "Адель"),
    ],
)
def test_cast_keeps_its_language_when_changing_client_language(
    client, locale, first, job, last
):
    with client(locale) as ui:
        enter(ui)
        b = ui.t["builder"]
        ui.field(b["world"], "Docks")
        ui.field(b["premise"], "Wait for the ferry")
        ui.field(b["hero"], "Kai")
        ui.send(b["people"])
        ui.send(b["counts"]["few"])
        ui.send(b["start"])
        (row,) = ui.worlds()
        key = row["key"]
        original = ui.gm._read(key)["npcs"]
        assert original[first]["role"] == job
    with client("ru" if locale != "ru" else "ja") as ui:
        ui.gm.panel_action(key, 0, "people_mode", {"value": "town"})
        people = ui.gm._read(key)["npcs"]
        assert len(people) == 6 and last in people
        assert original[first]["role"] == people[first]["role"]


def test_localized_builder_tracks_all_available_choices():
    from plugins.gm import guidance

    for lang in ("en", "ru", "ja", "zh"):
        labels = pack(lang)["game"]["builder"]
        for group, options in (
            ("styles", guidance.PRESETS),
            ("counts", guidance.PEOPLE),
            ("topics", guidance.THEMES),
        ):
            assert labels[group].keys() == options.keys()
            assert len(set(labels[group].values())) == len(options)


def test_private_recovery_and_theme_buttons_survive_restart(client):
    with client() as ui:
        gm = ui.gm
        gm.gm_create("pier", "Port", "An expedition to the north", "Jo", title="Pier")
        gm.panel_action("pier", 0, "records", {"text":"fact: scale Jo: Focus 42. Jo learned a new recipe."})
        ui.send()
        ui.send(next(label for label in ui.buttons() if "Pier" in label))
        label = next(label for label in ui.buttons() if "Expedition" in label)
        other = ui.buttons()[label]
        ui.send(label)
        assert json.loads(gm.gm_state("pier"))["themes"] == ["expedition"]
        assert not any("Expedition" in label for label in ui.buttons())
        assert ui.t["stale"] in ui.send(callback=other)
        ui.send(ui.t["btn_refresh"])
        ui.send(ui.t["btn_profile"])
        report = ui.send("Review history")
        assert "focus" in report and "42" in report and "recipe" in report
        apply = ui.buttons()["Restore all heroes"]
    with client() as ui:
        assert "Meters +1" in ui.send(callback=apply)
        state = json.loads(ui.gm.gm_state("pier"))
        assert state["scales"] == {"focus":42}
        assert not state["habits"][0]["on"]
        assert ui.t["stale"] in ui.send(callback=apply)
        assert json.loads(ui.gm.gm_state("pier")) == state


@pytest.mark.parametrize("client", ["desktop"], indirect=True)
def test_roster_moves_between_bot_miniapp_and_desktop_after_restart(client):
    from threading import Thread

    from test_workstation_port import auth, query

    from ely.workstation import backend

    with client() as ui:
        enter(ui)
        b = ui.t["builder"]
        ui.field(b["world"], "Estuary")
        ui.field(b["premise"], "Board the ferry")
        ui.field(b["hero"], "Kai")
        ui.send(b["start"])
        old = ui.buttons()[ui.t["btn_roster"]]
        (row,) = ui.worlds()
        key = row["key"]
        with backend(ui.app), ui.app.registry.services["miniapp"].make(0) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/telegram/api/"
                move = {"party": key, "revision": 0, "action": "hero_add",
                        "name": "Mira", "role": "Pilot", "player": "Second", "hp": 14}
                assert query(url, "game_action", auth(72), move)["revision"] == 1
                assert "Estuary" not in str(query(url, "game", auth(73)))
            finally:
                server.shutdown()
                worker.join(5)
        assert ui.t["stale"] in ui.send(callback=old)
        ui.send()
        ui.send(next(label for label in ui.buttons() if "Kai" in label))
        ui.send(ui.t["btn_roster"])
        ui.send("Mira · 14 HP")
        assert "Mira" in ui.send(ui.t["btn_sit"])
    with client() as ui, backend(ui.app) as env:
        ui.send(text="wait 15 min")
        base = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
        headers = {"Origin": base, "X-Elysium-Key": env["ELY_WORKSTATION_KEY"]}
        (party,) = query(base, "/api/game/parties", headers)["parties"]
        state = query(base, "/api/game/state?party=" + party["key"], headers)
        assert state["revision"] == 2
        assert state["history"][-1]["actor"] == "Mira"
        move = {"party": party["key"], "revision": 2, "hero": "Kai", "text": "work"}
        assert query(base, "/api/game/say", headers, move)["revision"] == 3
        ui.send(text="wait 15 min")
        panel = ui.app.registry.channels["local_web"]
        result = panel.telegram_game({"user": {"id": 72}}, key)
        assert result["revision"] == 4
        assert [r["actor"] for r in result["history"][-3:]] == ["Mira", "Kai", "Mira"]
