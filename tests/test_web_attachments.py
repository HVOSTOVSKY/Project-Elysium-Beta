"""Exercise the local web client through the actual HTTP and conversation boundaries."""

import base64
import io
import json
import threading
import zipfile
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from ely.conversation import Conversations
from ely.core.scope import current_role, current_scope
from ely.core.vision import photo_set
from ely.web import server


def item(name, blob):
    return {"name": name, "data": base64.b64encode(blob).decode("ascii")}


ONE = b"\xff\xd8\xff1\xff\xd9"
TWO = b"\xff\xd8\xff2\xff\xd9"


@contextmanager
def opened(lang="en", *, mini=False, vision=True):
    cfg = SimpleNamespace(locale=lang, model=SimpleNamespace(vision=vision),
                          telegram=SimpleNamespace(token="fixture", allowed_chats=["72"]))
    registry = SimpleNamespace(plugins={}, services={}, tools={"imagine": object()})
    model = Mock()
    model.chat.return_value.content = "Description"
    agent = Mock()
    agent.ask.return_value.text = "Done"
    app = SimpleNamespace(cfg=cfg, registry=registry, agent=lambda **kw: agent,
                          model_for=lambda role: model, llm=model)
    with closing(Conversations(app)) as chat, server(chat, 0, mini=mini) as http:
        worker = threading.Thread(target=http.serve_forever, args=(0.01,))
        worker.start()

        def request(payload=None, *, auth=None, path="/attachments"):
            with closing(HTTPConnection("127.0.0.1", http.server_port, timeout=5)) as conn:
                if payload is None:
                    conn.request("GET", "/")
                else:
                    conn.request("POST", path, json.dumps(payload),
                                 {"Content-Type": "application/json",
                                  "X-Session": http.entry.partition("#")[2] if auth is None else auth})
                response = conn.getresponse()
                data = response.read().decode()
                return response.status, data if payload is None else json.loads(data)["reply"]

        try:
            yield SimpleNamespace(request=request, agent=agent, model=model, chat=chat)
        finally:
            http.shutdown()
            worker.join()


@pytest.mark.parametrize("lang,caption", [
    ("ru", "Объедини фото"), ("en", "Merge the photos"),
    ("ja", "写真を一枚に合成して"), ("zh", "把这些图片合并成一张"),
])
def test_local_web_edit_passes_ordered_sources_for_one_turn_only(lang, caption):
    with opened(lang, vision=False) as w:
        records = []

        def ask(text):
            refs = list(map(Path, photo_set(w.chat.app.registry, "default")))
            records.append((current_scope(), current_role(), refs, [p.read_bytes() for p in refs]))
            return SimpleNamespace(text="Ready")

        w.agent.ask.side_effect = ask
        files = [item("same.jpg", ONE), item("same.jpg", TWO)]
        assert w.request({"text": caption, "files": files}) == (200, "Ready")
        assert len(records) == 1
        scope, role, paths, blobs = records[0]
        assert (scope, role, blobs) == ("default", "admin", [ONE, TWO])
        assert all(not p.exists() for p in paths)
        assert "edit=True" in w.agent.ask.call_args.args[0]
        assert not w.model.chat.called
        assert w.request({"text": "Follow-up"}, path="/ask") == (200, "Ready")
        assert records[-1][2:] == ([], [])


def test_documents_are_extracted_without_paths_or_command_dispatch():
    doc = io.BytesIO()
    with zipfile.ZipFile(doc, "w") as z:
        z.writestr("word/document.xml", "<document><p><t>night sky</t></p></document>")
    with opened() as w:
        files = [item("notes.md", b"/help"), item("test.docx", doc.getvalue())]
        assert w.request({"text": "", "files": files}) == (200, "Done")
        assert w.agent.ask.call_args.args == (w.chat.ui["describe_document"],)
        prompt = w.agent.ask.call_args.kwargs["reference"]
        assert prompt.index("/help") < prompt.index("night sky")
        assert w.chat.ui["document_content"] in prompt
        assert "ely-upload" not in prompt and "base64" not in prompt


def test_image_and_document_analysis_go_to_selected_vision_client():
    with opened() as w:
        w.chat.app.llm = Mock()
        uploads = [item("one.jpeg", ONE), item("two.txt", b"Read me")]
        assert w.request({"text": "Compare", "files": uploads}) == (200, "Description")
        data = w.model.chat.call_args.args[0][-1]["content"]
        assert "Compare" in data[0]["text"] and "Read me" in data[0]["text"]
        assert data[1]["image_url"]["url"].endswith(uploads[0]["data"])
        w.agent.ask.assert_not_called()


@pytest.mark.parametrize("files", [
    None, [], [None], [{"name": "1.txt", "data": "???"}], [item("a.txt", b"a")] * 11,
    [item("one.md", b"OK"), item("two.jpg", b"wrong")], [item("a.txt", b"")],
    [item("../../x.txt", b"test")], [item("x.exe", b"file")], [item("m.png", ONE)],
    [item("test.txt", b"x\x00y")], [item("fake.docx", b"bad")],
])
def test_unreadable_batch_never_calls_either_model(files):
    with opened() as w:
        assert w.request({"text": "Hi", "files": files}) == (400, w.chat.ui["attachment_error"])
        assert not w.agent.ask.called and not w.model.chat.called


def test_local_upload_requires_session_and_is_not_a_mini_app_route():
    payload = {"text": "what?", "files": [item("one.jpg", ONE)]}
    with opened() as w:
        assert w.request(payload, auth="wrong")[0] == 403
        assert not w.agent.ask.called and not w.model.chat.called
    with opened(mini=True) as w:
        assert w.request(payload)[0] == 404
        assert 'type="file"' not in w.request()[1]


def test_main_vision_model_keeps_the_local_conversation():
    with opened() as w:
        assert w.request({"text": "First turn"}, path="/ask") == (200, "Done")
        assert w.request({"text": "", "files": [item("image.jpg", ONE)]}) == (200, "Done")
        assert w.agent.ask.call_count == 2
        assert w.agent.ask.call_args.args[0] == w.chat.ui["describe_photo"]
        assert w.agent.ask.call_args.kwargs["images"][0]["image_url"]["url"].startswith("data:image/jpeg;")
        w.model.chat.assert_not_called()


@pytest.mark.parametrize("locale", ["en", "ru", "ja", "zh"])
def test_local_page_offers_upload_in_profile_language(locale):
    with opened(locale) as w:
        page = w.request()[1]
        assert 'type="file"' in page
        assert w.chat.ui["upload_label"] in page
        assert "/attachments" in page
        assert "@UPLOAD" not in page


def test_vision_off_and_negation_do_not_send_photos_for_editing():
    with opened(vision=False) as w:
        payload = {"text": "Don't remove the background", "files": [item("a.jpg", ONE)]}
        assert w.request(payload) == (200, w.chat.ui["vision_disabled"])
        assert not w.agent.ask.called and not w.model.chat.called


def test_truncated_document_shows_warning_and_stays_within_context():
    with opened() as w:
        files = [item("a.txt", b"a" * 17000), item("b.csv", b"data")]
        assert w.request({"text": "Describe", "files": files}) == (200, "Done")
        text = w.agent.ask.call_args.kwargs["reference"]
        assert len(text) <= 16000 and w.chat.ui["document_cut"] in text
        assert text.endswith("data")


def test_edit_refs_removed_on_model_error():
    with opened() as w:
        paths = []

        def fail(prompt):
            paths.extend(map(Path, photo_set(w.chat.app.registry, "default")))
            raise RuntimeError("private details")

        w.agent.ask.side_effect = fail
        data = {"text": "Remove the background", "files": [item("one.jpg", ONE)]}
        assert w.request(data) == (502, w.chat.ui["error"])
        assert paths and not any(p.exists() for p in paths)


def test_document_text_is_turn_only_and_never_planned_as_an_instruction(tmp_path, monkeypatch):
    from test_workstation_port import prepare

    from ely.app import App
    from ely.core.llm import Reply
    from ely.web_attachments import reply

    cfg = prepare(tmp_path, monkeypatch, "verify goals")
    with closing(App(cfg)) as app, closing(Conversations(app)) as chat:
        requests, dialogs = [], []

        def plan(messages, *args, **kwargs):
            requests.append(str(messages))
            return {"kind": "chat"}

        def model(messages, **kwargs):
            dialogs.append(str(messages))
            return Reply(content="Подтверждаю", finish="stop")

        monkeypatch.setattr(app.llm, "chat_json", plan)
        monkeypatch.setattr(app.llm, "chat", model)
        monkeypatch.setattr(app.llm, "count", lambda s: (len(s) + 2) // 3)
        marker = "SEALED_RECORD_559"
        payload = {"text": "Кратко перескажи", "files": [item("brief.md", marker.encode())]}
        reply(chat, payload)
        assert marker in dialogs[0]
        assert requests and marker not in str(requests)
        assert marker not in str(chat.agents["default"].messages)
        rows = app.store.db.execute("SELECT content FROM messages WHERE session_id='default'")
        assert all(marker not in str(row[0]) for row in rows)
        chat.reply("default", "Другой вопрос", local=True)
        assert len(dialogs) >= 2 and marker not in dialogs[-1]
