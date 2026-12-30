"""Exercise outgoing messages through the installed panel and Telegram plugin."""

from threading import Event
from unittest.mock import Mock

import pytest
from test_telegram_shared_history import linked as linked
from test_workstation_port import wait_for_web_reply

from ely.core.initiative import OPENER
from ely.core.llm import Reply


@pytest.mark.parametrize("two_way", [False, True])
def test_reconnecting_same_owner_drops_old_progress_files_and_answer(
    linked, tmp_path, two_way
):
    transport, panel, model = linked
    tg = transport.rich
    if not two_way:
        tg.tg.owner_work_chat = ""
    tg.attachments = True
    tg.bot.send_file = Mock()
    assert panel.set_unified(True)["unified"]
    report = tmp_path / "exports" / "mix.json"
    report.parent.mkdir(exist_ok=True)
    report.write_text("{}")

    disconnected, resume, reconnected = Event(), Event(), Event()

    def reconnect(*args, **kwargs):
        assert not panel.set_unified(False)["unified"]
        disconnected.set()
        assert resume.wait(12)
        assert panel.set_unified(True)["unified"]
        reconnected.set()
        panel._agent.notify(
            "work_progress", {"work_id": 7, "sequence": 1, "text": "Old"}
        )
        panel.app.bus.emit("media.ready", paths=[str(report)], scope="tg:72")
        return Reply(content="Private mix", finish="stop")

    model.side_effect = reconnect
    job = panel.chat_send("Old question")["job"]
    try:
        assert disconnected.wait(12)
        with pytest.raises(ValueError, match="нет такого хода"):
            panel.chat_job(job)
    finally:
        resume.set()
    assert reconnected.wait(12)
    result = wait_for_web_reply(panel, job)
    assert result["text"] == "Private mix"
    assert not tg.bot.send_file.called
    assert not tg.bot.send.called
    model.side_effect = None
    wait_for_web_reply(panel, panel.chat_send("New question")["job"])
    assert [c.args for c in tg.bot.send.call_args_list] == [
        (72, "🖥 New question"),
        (72, "Filed"),
    ]


def test_panel_keeps_local_preview_links_out_of_telegram(linked):
    transport, panel, model = linked
    panel.set_unified(True)

    def output(*args, **kwargs):
        root = panel._out_dir()
        root.mkdir(parents=True, exist_ok=True)
        image = root / "sample.png"
        image.write_bytes(b"sample")
        panel.app.bus.emit("media.ready", paths=[str(image)], scope="tg:72")
        return Reply(content="Picture ready", finish="stop")

    model.side_effect = output
    result = wait_for_web_reply(panel, panel.initiate(OPENER + "]"))
    assert "/img/sample.png" in result["text"]
    assert [c.args for c in transport.rich.bot.send.call_args_list] == [
        (72, "Picture ready")
    ]


def test_disconnect_during_question_blocks_following_answer(linked):
    transport, panel, model = linked
    panel.set_unified(True)

    def relink(*args, **kwargs):
        panel.set_unified(False)
        panel.set_unified(True)
        return {"message_id": 22}

    transport.rich.bot.send.side_effect = relink
    wait_for_web_reply(panel, panel.chat_send("One question")["job"])
    assert [c.args for c in transport.rich.bot.send.call_args_list] == [
        (72, "🖥 One question")
    ]


def test_current_job_keeps_files_progress_and_one_answer(linked, tmp_path):
    transport, panel, model = linked
    tg = transport.rich
    tg.attachments = True
    tg.bot.send_file = Mock()
    assert panel.set_unified(True)["unified"]
    report = tmp_path / "exports" / "mix.json"
    report.parent.mkdir(exist_ok=True)
    report.write_text("{}")

    def reply(*args, **kwargs):
        panel._agent.notify(
            "work_progress", {"work_id": 8, "sequence": 1, "text": "Rendering"}
        )
        for _ in range(2):
            panel.app.bus.emit("media.ready", paths=[str(report)], scope="tg:72")
        return Reply(content="Mix ready", finish="stop")

    model.side_effect = reply
    result = wait_for_web_reply(panel, panel.chat_send("My track")["job"])
    assert "_mirror_epoch" not in result
    tg.bot.send_file.assert_called_once_with(72, report)
    assert [c.args for c in tg.bot.send.call_args_list] == [
        (72, "Rendering"),
        (72, "🖥 My track"),
        (72, "Mix ready"),
    ]
