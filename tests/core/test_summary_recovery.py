"""A failed summary must not replace a live conversation with an empty note."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ely.core.context import ContextManager
from ely.core.llm import Reply, ToolCall
from ely.i18n import LANGUAGES, pack
from ely.kernel import Config


@pytest.mark.parametrize("lang", LANGUAGES)
@pytest.mark.parametrize("bad", [
    Reply(content="  ", finish="stop"),
    Reply(content="partial", finish="length"),
    Reply(content="failure", finish="error"),
    Reply(content="not a summary", tool_calls=[ToolCall(id="1", name="recall", args={})]),
    TimeoutError(),
])
def test_incomplete_summary_preserves_original_and_allows_retry(lang, bad):
    chat = Mock(side_effect=[bad, Reply(content="result", finish="stop")])
    cfg = Config(locale=lang)
    cfg.model.ctx = 1024
    manager = ContextManager(SimpleNamespace(count=len, chat=chat), cfg)
    messages = [{"role": "user", "content": f"line {i} " * 32} for i in range(50)]
    snapshot = deepcopy(messages)
    kept, _ = manager.compact(messages)
    assert chat.call_count == 1
    assert kept == snapshot == messages
    compacted, _ = manager.compact(kept)
    assert chat.call_count == 2
    assert compacted[:manager.keep_first] == snapshot[:manager.keep_first]
    assert compacted[-manager.keep_last:] == snapshot[-manager.keep_last:]
    assert compacted[manager.keep_first]["content"] == f'[{pack(lang)["history"]["title"]}]\nresult'
    assert len(compacted) < len(kept)


@pytest.mark.parametrize("success", [False, True])
def test_turn_commits_work_snapshot_only_with_compaction(tmp_path, monkeypatch, success):
    from ely.app import App

    cfg = Config.load(tmp_path / "ely.toml")
    cfg.paths.home = tmp_path
    cfg.paths.db = tmp_path / "ely.db"
    cfg.locale = "en"
    app = App(cfg)
    agent = app.agent()
    marker = "snapshot-for-compaction-only"
    progress = []
    monkeypatch.setattr(app.llm, "chat", lambda *_a, **_kw: Reply(content="Done.", finish="stop"))
    monkeypatch.setattr(app.llm, "count", len)
    monkeypatch.setattr(agent.ctxman, "needs_compaction", lambda _: True)
    monkeypatch.setattr(type(agent.work), "before_compaction",
                        lambda self, messages: [*messages, {"role": "user", "content": marker}])
    monkeypatch.setattr(agent, "notify", lambda name, data: progress.append(name))

    def summarize(messages):
        assert messages[-1]["content"] == marker
        if not success:
            return messages, "summary unavailable"
        return [messages[0], {"role": "user", "content": "Summary."}, messages[-1]], "ok"

    monkeypatch.setattr(agent.ctxman, "compact", summarize)
    try:
        turn = agent.ask("Test")
        assert turn.text == "Done."
        assert turn.compactions == int(success)
        assert ("compacted" in progress) is success
        assert any(msg.get("content") == marker for msg in agent.messages) is success
    finally:
        agent.close()
        app.close()
