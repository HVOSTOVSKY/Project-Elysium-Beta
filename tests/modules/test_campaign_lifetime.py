"""A shutdown must not replay a paid move or approve a late model result."""

import json
from types import SimpleNamespace

import pytest
from test_campaign_resume import begin, open_party, state


@pytest.mark.parametrize("close_database", [False, True])
def test_shutdown_between_payment_and_narration(tmp_path, close_database):
    with open_party(tmp_path) as (gm, web):
        begin(gm)
        original = state(gm)
        charged = []

        def interrupted(*args, **kwargs):
            charged.append(state(gm))
            gm.teardown()
            if close_database:
                gm.db.close()
            return {"narration": "This reply arrived after shutdown."}

        gm.ctx.llm = SimpleNamespace(chat_json=interrupted)
        result = json.loads(gm.gm_act("bay", "buy", 1))
        assert len(charged) == 1
        assert result["revision"] == 2 and result["scene_retry"]
        assert result["narration_error"] == "offline"
        assert not gm._scenes_running

    with open_party(tmp_path, lambda *a, **kw: {"narration": "The shopkeeper smiles."}) as (gm, web):
        assert state(gm) == charged[0]
        assert charged[0]["coins"] < original["coins"]
        assert "after shutdown" not in gm.gm_state("bay")
        done = json.loads(gm.retry_narration("bay", 2))
        assert done["narration"] == "The shopkeeper smiles."
        for key in ("revision", "coins", "hour", "minute", "bag", "rolls"):
            assert done.get(key) == charged[0].get(key)
        assert json.loads(gm.retry_narration("bay", 2)) == {"error": "stale"}


@pytest.mark.parametrize("change", ["stop", "replace", "same_revision"])
def test_pending_action_belongs_to_the_world_that_was_read(tmp_path, change):
    with open_party(tmp_path) as (gm, web):
        gm.gm_create("bay", "Quay", "Pilot", "Iris")
        seen = []

        def choose(*args, **kwargs):
            if change == "stop":
                gm.teardown()
            elif change == "replace":
                gm.db.execute("DELETE FROM gm_campaign WHERE campaign='bay'")
                gm.gm_create("bay", "Lake", "Fishing", "Jo")
            else:
                gm.db.execute(
                    "UPDATE gm_campaign SET world=json_set(world,'$.weather_note','rain')"
                )
                gm.db.commit()
            seen.append(gm._read_snapshot("bay")[0])
            return {"verb": "buy", "argument": "-"}

        gm.ctx.llm = SimpleNamespace(chat_json=choose)
        result = json.loads(gm.play("bay", "I would like to purchase a ration.", 0))
        assert result == {"error": "offline" if change == "stop" else "stale"}
        assert seen == [gm._read_snapshot("bay")[0]]
        assert gm.db.execute("SELECT count(*) FROM gm_snapshots").fetchone()[0] == 0


def test_generated_party_cannot_be_created_after_shutdown(tmp_path):
    with open_party(tmp_path) as (gm, web):
        def generate(*args, **kwargs):
            gm.teardown()
            return {"world": "Port", "premise": "Lost compass", "hero": "Jo", "tone": "calm"}

        gm.ctx.llm = SimpleNamespace(chat_json=generate)
        assert json.loads(gm.gm_party("bay", idea="A long voyage")) == {"error": "offline"}
        assert not gm._read("bay")


@pytest.mark.parametrize("change", ["stop", "close", "replace", "cancel"])
def test_stream_drops_late_prose(tmp_path, change):
    from threading import Event

    summary = "Far beyond the lanterns of the harbour, a white sail catches the evening light."
    drafts = []
    preview = SimpleNamespace(stop=Event(), update=drafts.append)
    with open_party(tmp_path) as (gm, web):
        gm.gm_create("bay", "Quay", "Pilot", "Iris")

        def interrupted(*args, **kwargs):
            if change == "replace":
                gm.db.execute("DELETE FROM gm_campaign WHERE campaign='bay'")
                gm.gm_create("bay", "Lake", "Fishing", "Jo")
            elif change == "cancel":
                preview.stop.set()
            else:
                gm.teardown()
                if change == "close":
                    gm.db.close()
            kwargs["on_delta"](json.dumps({"narration": summary}))
            return {"narration": summary}

        gm.ctx.llm = SimpleNamespace(chat_json=interrupted)
        reply = json.loads(gm._narrate("bay", preview))
        assert not drafts
        assert reply == {"error": "stale" if change == "replace" else "offline"}


@pytest.mark.parametrize("change", ["stop", "replace", "update"])
def test_read_only_dialogue_requires_the_original_party(tmp_path, change):
    from unittest.mock import Mock

    with open_party(tmp_path) as (gm, web):
        gm.gm_create("bay", "Quay", "Pilot", "Iris")

        def new_agent(session_id, **options):
            def ask(question, preset):
                gm._tables[session_id]["accepted"] = True
                if change == "replace":
                    gm.db.execute("DELETE FROM gm_campaign WHERE campaign='bay'")
                    gm.gm_create("bay", "Lake", "Fishing", "Jo")
                elif change == "stop":
                    gm.teardown()
                else:
                    gm.db.execute("UPDATE gm_campaign SET world=json_set(world,'$.weather_note','rain')")
                return SimpleNamespace(text="A private answer.")

            return SimpleNamespace(ask=ask, close=Mock())

        gm.app = SimpleNamespace(agent=new_agent)
        result = gm.ask_party("bay", "Where am I?")
        assert result == {"error": "offline" if change == "stop" else "stale"}
        assert not gm._tables
        assert not gm.db.execute("SELECT * FROM gm_dialogue").fetchall()


def test_shutdown_during_cast_generation_leaves_no_party(tmp_path):
    with open_party(tmp_path) as (gm, web):
        calls = []

        def cast(messages, schema, **kwargs):
            calls.append("cast")
            gm.teardown()
            return {key: key.replace("_", " ") for key in schema["required"]}

        gm.ctx.llm = SimpleNamespace(chat_json=cast)
        setup = {"people": "few", "themes": [], "conduct": [], "facts": [], "model_cast": True}
        result = json.loads(gm.create_world("bay", "Quay", "The ship is late", "Jo", setup=setup))
        assert calls == ["cast"]
        assert result == {"error": "cast_unavailable"}
        assert not gm._read("bay")


def test_review_thread_can_initiate_shutdown(tmp_path):
    from threading import current_thread

    with open_party(tmp_path) as (gm, web):
        gm.reviews.worker = current_thread()
        gm.teardown()
        assert gm.reviews.closed and gm._album_stop.is_set() and gm.ctx is None
