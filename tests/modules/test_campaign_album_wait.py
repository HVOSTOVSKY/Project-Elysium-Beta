"""Manual album actions must not render a scene before its narration is saved."""

import json
import time
from types import SimpleNamespace

import pytest
from test_campaign_resume import begin, open_party

SAIL = "A blue sail rises above the pier."


def narrate(*args, **kwargs):
    return {"narration": SAIL}


def attach(gm, tmp_path, monkeypatch, jobs, during=None):
    def draw(scope, frames, cancelled, done):
        if during:
            during()
        for frame in frames:
            if cancelled():
                break
            jobs.append(frame)
            out = tmp_path / "imagegen" / "out" / f"{frame['id']}.png"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"test frame")
            done.append((frame, str(out)))

    gm.ctx.home = tmp_path
    studio = SimpleNamespace(draw_album=draw)
    monkeypatch.setattr(gm, "_studio", lambda: studio)
    monkeypatch.setattr(gm, "_allowed", lambda scope: True)
    monkeypatch.setattr(gm, "_wake_album", lambda: None)


def pending(gm, mode="now"):
    begin(gm)
    gm._save_album("bay", {"mode": mode})
    gm.gm_act("bay", "look", 1)
    saved = gm._album("bay")
    assert saved["waiting_turn"] == 2 and "due" not in saved
    return next(f for f in saved["queue"] if not f["who"])


@pytest.mark.parametrize("action", ["portrait", "keyart_draw", "keyart"])
def test_portrait_can_be_drawn_while_scene_waits_across_restart(
    tmp_path, monkeypatch, action
):
    jobs = []
    with open_party(tmp_path) as (gm, _):
        attach(gm, tmp_path, monkeypatch, jobs)
        original = pending(gm, "idle" if action == "keyart" else "now")
        assert "result" in gm.album_action("bay", action, 2, "")
        gm._draw_batch("bay")
        gm._draw_batch("bay")
        assert [job["who"] for job in jobs] == ["Iris"]
        waiting = gm._album("bay")
        assert waiting["waiting_turn"] == 2 and waiting["queue"] == [original]
        assert "due" not in waiting and "lease" not in waiting
        assert "error" in gm.album_action("bay", "keyart_draw", 2, "")
        assert gm._album("bay") == waiting

    with open_party(tmp_path, narrate) as (gm, web):
        attach(gm, tmp_path, monkeypatch, jobs)
        result = web.game_act(
            {"party": "bay", "action": "retry_narration", "revision": 2}
        )
        assert result["revision"] == 2 and result["narration"] == SAIL
        assert "waiting_turn" not in gm._album("bay")
        gm._draw_batch("bay")
        gm._draw_batch("bay")
        assert len(jobs) == 2 and not gm._album("bay")["queue"]
        scene = jobs[1]
        assert (scene["id"], scene["seed"]) == (original["id"], original["seed"])
        assert SAIL in scene["prompt"] and SAIL not in jobs[0]["prompt"]
        assert scene["reference"].endswith(jobs[0]["id"] + ".png")


def test_scene_button_does_not_replace_the_pending_frame(tmp_path, monkeypatch):
    jobs = []
    with open_party(tmp_path) as (gm, _):
        attach(gm, tmp_path, monkeypatch, jobs)
        pending(gm)
        before = gm._album("bay")
        result = gm.album_action("bay", "scene_frame", 2, "")
        gm._draw_batch("bay")
        assert not jobs
        assert result == {"error": gm.lines["album"]["busy"]}
        assert gm._album("bay") == before


def test_narration_arriving_during_portrait_keeps_the_render_lease(
    tmp_path, monkeypatch
):
    jobs, observed = [], []
    with open_party(tmp_path) as (gm, _):

        def during():
            before = gm._album("bay")
            result = json.loads(gm.retry_narration("bay", 2))
            observed.append((before, gm._album("bay"), result))

        attach(gm, tmp_path, monkeypatch, jobs, during)
        original = pending(gm)
        gm.ctx.llm = SimpleNamespace(chat_json=narrate)
        gm.album_action("bay", "portrait", 2, "")
        gm._draw_batch("bay")
        [(before, after, result)] = observed
        assert result["narration"] == SAIL
        assert (
            after["lease"] == before["lease"]
            and after["due"] == before["due"] > time.time()
        )
        assert [job["who"] for job in jobs] == ["Iris"]
        attach(gm, tmp_path, monkeypatch, jobs)
        gm._draw_batch("bay")
        assert len(jobs) == 2 and jobs[1]["id"] == original["id"]
        assert SAIL in jobs[1]["prompt"]
        assert not gm._album("bay")["queue"]


def test_turning_off_removes_only_the_unfinished_scene(tmp_path, monkeypatch):
    jobs = []
    with open_party(tmp_path) as (gm, _):
        attach(gm, tmp_path, monkeypatch, jobs)
        pending(gm)
        gm.album_action("bay", "keyart", 2, "")
        assert gm._album("bay")["mode"] == "off"
        gm.album_action("bay", "keyart", 2, "")
        gm.album_action("bay", "keyart", 2, "")
        gm._draw_batch("bay")
        assert [job["who"] for job in jobs] == ["Iris"]
        assert "error" in gm.album_action("bay", "scene_frame", 2, "")
        gm.ctx.llm = SimpleNamespace(chat_json=narrate)
        assert json.loads(gm.retry_narration("bay", 2))["narration"] == SAIL
        assert not gm._album("bay")["queue"]
        assert "result" in gm.album_action("bay", "scene_frame", 2, "")
        gm._draw_batch("bay")
        assert len(jobs) == 2 and SAIL in jobs[1]["prompt"]


def test_retry_narration_does_not_restart_a_failed_portrait(tmp_path, monkeypatch):
    jobs = []
    with open_party(tmp_path) as (gm, _):
        attach(gm, tmp_path, monkeypatch, jobs)
        pending(gm)
        gm.album_action("bay", "portrait", 2, "")
        gm._studio().draw_album = lambda *args: None
        gm._draw_batch("bay")
        assert gm._album("bay")["failed"]
        gm.ctx.llm = SimpleNamespace(chat_json=narrate)
        assert json.loads(gm.retry_narration("bay", 2))["narration"] == SAIL
        saved = gm._album("bay")
        assert saved["failed"] and "due" not in saved
        assert SAIL in next(f for f in saved["queue"] if not f["who"])["prompt"]
        attach(gm, tmp_path, monkeypatch, jobs)
        gm.album_action("bay", "keyart_draw", 2, "")
        gm._draw_batch("bay")
        assert len(jobs) == 2 and not gm._album("bay")["queue"]


def test_expired_lease_cannot_dispatch_a_waiting_scene(tmp_path, monkeypatch):
    jobs = []
    with open_party(tmp_path) as (gm, _):
        attach(gm, tmp_path, monkeypatch, jobs)
        original = pending(gm)
        data = gm._album("bay")
        data.update(queue=[original], lease="stale", due=1)
        gm.db.execute("UPDATE gm_album SET data=?, due=1", (json.dumps(data),))
        gm._draw_batch("bay")
        saved = gm._album("bay")
        assert not jobs and saved["queue"] == [original]
        assert "due" not in saved and "lease" not in saved and not saved.get("failed")
        assert saved["waiting_turn"] == 2


def test_previous_render_failure_keeps_next_scene_pending(tmp_path, monkeypatch):
    jobs = []
    with open_party(tmp_path) as (gm, _):
        attach(gm, tmp_path, monkeypatch, jobs)
        begin(gm)
        gm._save_album("bay", {"mode": "now"})
        gm._studio().draw_album = lambda *args: None
        gm.album_action("bay", "portrait", 1, "")
        gm._draw_batch("bay")
        assert gm._album("bay")["failed"]
        assert json.loads(gm.gm_act("bay", "look", 1))["scene_retry"]
        queue = gm._album("bay")
        assert queue["failed"] and "due" not in queue
        draft = next(f for f in queue["queue"] if not f["who"])
    with open_party(tmp_path) as (gm, _):
        attach(gm, tmp_path, monkeypatch, jobs)
        assert "result" in gm.album_action("bay", "keyart_draw", 2, "")
        gm._draw_batch("bay")
        assert [f["who"] for f in jobs] == ["Iris"]
        gm.ctx.llm = SimpleNamespace(chat_json=narrate)
        assert json.loads(gm.retry_narration("bay", 2))["narration"] == SAIL
        gm._draw_batch("bay")
        assert len(jobs) == 2 and SAIL in jobs[1]["prompt"]
        assert jobs[1]["id"] == draft["id"] and jobs[1]["seed"] == draft["seed"]


@pytest.mark.parametrize("advance", ["note", "move"])
def test_superseded_draft_only_returns_on_undo(tmp_path, monkeypatch, advance):
    jobs = []
    with open_party(tmp_path) as (gm, _):
        attach(gm, tmp_path, monkeypatch, jobs)
        draft = pending(gm)
        if advance == "note":
            gm.gm_note("bay", "Look for a map")
        else:
            assert json.loads(gm.gm_act("bay", "wait 1", 2))["revision"] == 3
        assert "waiting_turn" not in gm._album("bay")
        assert json.loads(gm.retry_narration("bay", 2))["error"] == "stale"
    with open_party(tmp_path, narrate) as (gm, _):
        attach(gm, tmp_path, monkeypatch, jobs)
        gm._draw_batch("bay")
        assert [job["who"] for job in jobs] == ["Iris"]
        assert "error" in gm.album_action("bay", "keyart_draw", 3, "")
        assert not gm._album("bay")["queue"]
        gm.rewind("bay", 3)
        waiting = gm._album("bay")
        assert waiting["waiting_turn"] == 4
        assert waiting["queue"] == [{**draft, "turn": 4}]
        assert json.loads(gm.retry_narration("bay", 4))["narration"] == SAIL
        gm._draw_batch("bay")
        assert len(jobs) == 2 and jobs[-1]["id"] == draft["id"]
        assert SAIL in jobs[-1]["prompt"]


@pytest.mark.parametrize("recovery", ["manual", "due", "narration", "advance"])
def test_recover_saved_draft_without_wait_marker(tmp_path, monkeypatch, recovery):
    jobs = []
    with open_party(tmp_path) as (gm, _):
        attach(gm, tmp_path, monkeypatch, jobs)
        draft = pending(gm)
        saved = gm._album("bay")
        del saved["waiting_turn"]
        saved["failed"] = recovery != "due"
        if recovery == "due":
            saved["due"] = 1
        with gm.db.transaction("fixture.old_album"):
            gm._save_album("bay", saved)
    with open_party(tmp_path, narrate) as (gm, _):
        attach(gm, tmp_path, monkeypatch, jobs)
        assert gm._album("bay") == saved
        if recovery == "advance":
            gm.gm_note("bay", "New map")
        if recovery == "narration":
            assert json.loads(gm.retry_narration("bay", 2))["narration"] == SAIL
        if recovery != "due":
            revision = 3 if recovery == "advance" else 2
            assert "result" in gm.album_action("bay", "keyart_draw", revision, "")
        gm._draw_batch("bay")
        if recovery == "advance":
            assert [f["who"] for f in jobs] == ["Iris"]
            gm.rewind("bay", 3)
        if recovery != "narration":
            assert [f["who"] for f in jobs] == ["Iris"]
            revision = 4 if recovery == "advance" else 2
            assert json.loads(gm.retry_narration("bay", revision))["narration"] == SAIL
            gm._draw_batch("bay")
        assert len(jobs) == 2 and SAIL in jobs[-1]["prompt"]
        assert jobs[-1]["id"] == draft["id"]


def test_failed_composition_cannot_leave_a_drawable_draft(tmp_path, monkeypatch):
    from plugins.gm import keyart

    def unavailable(*args, **kwargs):
        raise ValueError("composition unavailable")

    jobs = []
    with open_party(tmp_path) as (gm, _):
        attach(gm, tmp_path, monkeypatch, jobs)
        draft = pending(gm)
        gm.ctx.llm = SimpleNamespace(chat_json=narrate)
        with monkeypatch.context() as failed:
            failed.setattr(keyart, "compose_frame", unavailable)
            assert json.loads(gm.retry_narration("bay", 2))["narration"] == SAIL
        assert gm._album("bay")["failed"]
        assert "result" in gm.album_action("bay", "keyart_draw", 2, "")
        gm._draw_batch("bay")
        assert [f["who"] for f in jobs] == ["Iris"]
        assert "result" in gm.album_action("bay", "scene_frame", 2, "")
        gm._draw_batch("bay")
        assert jobs[-1]["id"] != draft["id"] and SAIL in jobs[-1]["prompt"]


@pytest.mark.parametrize("operation", ["expire", "replace", "off", "rewind"])
def test_superseded_frame_lifetime_follows_saved_moves(
    tmp_path, monkeypatch, operation
):
    from plugins.gm.rewind import KEEP_SAVES

    jobs = []
    with open_party(tmp_path) as (gm, _):
        attach(gm, tmp_path, monkeypatch, jobs)
        draft = pending(gm, "idle")
        for number in range(KEEP_SAVES):
            gm.gm_note("bay", f"Map note {number}")
        revision = KEEP_SAVES + 2
        assert len(gm.snapshots("bay", revision)) == KEEP_SAVES
        assert draft["id"] not in {f["id"] for f in gm._album("bay")["queue"]}
        if operation == "expire":
            gm.gm_note("bay", "One more map")
        if operation == "off":
            gm.album_action("bay", "keyart", revision, "")
            gm.album_action("bay", "keyart", revision, "")
            assert gm._album("bay")["mode"] == "off"
        if operation == "replace":
            gm.rewind("bay", revision, replacement="look", steps=KEEP_SAVES)
            revision += 1
            assert draft["id"] not in {f["id"] for f in gm._album("bay")["queue"]}
        if operation in ("expire", "off"):
            assert draft["id"] not in json.dumps(gm._album("bay"))
            return

    with open_party(tmp_path, narrate) as (gm, _):
        attach(gm, tmp_path, monkeypatch, jobs)
        gm.rewind("bay", revision, steps=1 if operation == "replace" else KEEP_SAVES)
        restored = gm._album("bay")
        assert restored["waiting_turn"] == revision + 1
        assert sum(f["id"] == draft["id"] for f in restored["queue"]) == 1
        assert json.loads(gm.retry_narration("bay", revision + 1))["narration"] == SAIL
        assert "result" in gm.album_action("bay", "keyart_draw", revision + 1, "")
        gm._draw_batch("bay")
        assert [f["who"] for f in jobs] == ["Iris", ""]
        assert jobs[-1]["seed"] == draft["seed"] and SAIL in jobs[-1]["prompt"]
