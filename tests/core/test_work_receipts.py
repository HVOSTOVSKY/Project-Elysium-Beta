"""Keep review, revision and next action consistent across the tool loop."""

import json

import pytest

from ely.core.workstate import WorkState
from ely.i18n import LANGUAGES, pack


def receipt(state, revision="v1", *, review=False, ok=True):
    payload = {"ok": ok, "revision": revision, "reports" if review else "results": [{}]}
    tool = "goal_project_review" if review else "goal_project_check"
    state.observe_tool(tool, {}, json.dumps(payload) + "\n[plan]")


def test_review_tracks_checked_revision():
    state = WorkState(goal="Build slides")
    state.observe_tool("patch", {"path": "deck.html"}, "ok")
    receipt(state)
    receipt(state, review=True, ok=False)
    receipt(state)
    assert state.completion().status == "blocked"
    assert "ревью" in state.factual_report()
    receipt(state, review=True)
    assert state.completion().status == "done"
    receipt(state, "v2")
    assert state.completion().status == "blocked"
    receipt(state)
    assert state.completion().status == "done"
    state.observe_tool("patch", {"path": "deck.html"}, "ok")
    assert state.completion().status != "done"


@pytest.mark.parametrize(
    "text",
    [
        "invalid",
        "null",
        "{}",
        '{"ok":true,"revision":"v1","reports":[]}',
        '{"ok":true,"revision":"v1","reports":"yes"}',
        '{"ok":true,"revision":"v1","reports":[{"complete":false}]}',
    ],
)
def test_no_approval_from_broken_receipt(text):
    state = WorkState()
    receipt(state)
    state.observe_tool("goal_project_review", {}, text)
    assert state.completion().status == "blocked"


def test_next_step_survives_compaction():
    state = WorkState(next_action="Open the file")
    messages = [{"role": "user", "content": "Before"}]
    after = state.before_compaction(messages)
    assert len(messages) == 1 and len(after) == 2
    assert state.next_action in after[-1]["content"]


@pytest.mark.parametrize("language", LANGUAGES)
def test_repeated_approach_and_status_use_active_language(language):
    state = WorkState(locale=language)
    for count in [1, 2]:
        state.observe_tool("shell", {"command": "pytest"}, f"Ошибка {count}")
    labels = pack(language)["work"]
    assert labels["change"] in state.prompt()
    assert labels["facts"] in state.factual_report()
    assert labels["repeat"] in state.factual_report()


@pytest.mark.parametrize("mode", ["approved", "blocked", "changed", "stale"])
def test_review_only_reply_retains_evidence_without_repeating_success(
    tmp_path, monkeypatch, mode
):
    from contextlib import closing

    from ely.app import App
    from ely.kernel.config import Config

    monkeypatch.setenv("ELY_HOME", str(tmp_path))
    (tmp_path / "ely.toml").write_text('locale="ru"\n[plugins]\ndirs=[]\n')
    cfg = Config.load(tmp_path / "ely.toml")
    with closing(App(cfg)) as app, closing(app.agent(scope="default")) as agent:

        def reply(turn, *_args, **_kwargs):
            if mode == "changed":
                agent.work.observe_tool("patch", {"path": "a.py"}, "ok")
            receipt(agent.work)
            receipt(agent.work, review=True, ok=mode != "blocked")
            if mode == "stale":
                receipt(agent.work, "v2")
            turn.text = "Проверила."
            return turn

        monkeypatch.setattr(agent, "_ask_body", reply)
        turn = agent.ask("Проверь проект.")
        if mode == "approved":
            assert turn.text == "Проверила."
            assert agent.work.factual_report() in turn.notes
        else:
            assert agent.work.factual_report() in turn.text
