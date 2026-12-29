"""Read attachments through the installed Telegram queue and isolate their contents."""

import base64
import io
import zipfile
from types import SimpleNamespace

import pytest
from test_workstation_port import prepare

from ely.app import App
from ely.channels import Transport
from ely.conversation import Conversations
from ely.core.scope import current_scope


@pytest.fixture
def conversation(tmp_path, monkeypatch):
    def connect(locale="en", modules="telegram"):
        cfg = prepare(tmp_path, monkeypatch, modules)
        cfg.locale = locale
        cfg.telegram.enabled = True
        cfg.telegram.admin_chats = ["72"]
        cfg.telegram.owner_work_chat = "72"
        app = App(cfg)
        chat = Conversations(app)
        active.extend([chat, app])
        calls, sent, files, updates, images = [], [], [], [], []

        def event(idx, user=72, **msg):
            updates.append(
                {
                    "update_id": idx,
                    "message": {
                        "chat": {"id": user, "type": "private"},
                        "from": {"id": user},
                        "message_id": idx,
                        **msg,
                    },
                }
            )

        def send(method, url, headers, data):
            if url.endswith("/getUpdates"):
                return {"ok": True, "result": updates.copy()}
            sent.append(data)
            result = {"message_id": len(sent), "chat": {"id": int(data["chat_id"])}}
            if "message_thread_id" in data:
                result["message_thread_id"] = data["message_thread_id"]
            return {"ok": True, "result": result}

        transport = Transport(chat, "telegram", {"users": [72, 73]}, "fixture", send)
        inputs = {}

        def download(key, folder):
            file = folder / "opaque.bin"
            files.append(file)
            file.write_bytes(inputs[key])
            return file

        def agent(**settings):
            def ask(text):
                calls.append((current_scope(), settings["role"], text))
                return SimpleNamespace(text="ok")

            return SimpleNamespace(ask=ask, close=lambda: None)

        def vision(dialog, **kwargs):
            images.append(dialog[-1]["content"])
            return SimpleNamespace(content="ok")

        monkeypatch.setattr(transport.rich.bot, "download", download)
        monkeypatch.setattr(app, "agent", agent)
        monkeypatch.setattr(app, "model_for", lambda role: SimpleNamespace(chat=vision))
        return SimpleNamespace(
            transport=transport,
            event=event,
            chat=chat,
            calls=calls,
            sent=sent,
            images=images,
            files=files,
            inputs=inputs,
            updates=updates,
        )

    active = []
    yield connect
    for item in active:
        item.close()


def office(name, body):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as package:
        package.writestr(name, body)
    return output.getvalue()


@pytest.mark.parametrize("locale", ["en", "ja", "ru", "zh"])
def test_document_reaches_conversation_once(conversation, locale):
    c = conversation(locale)
    c.inputs["file"] = office(
        "word/document.xml", "<doc><t>Winter concert 冬</t></doc>"
    )
    doc = {"file_id": "file", "file_name": "../notes.DOCX"}
    c.event(1, user=74, document=doc)
    c.event(2, document=doc, caption="/lesson clear")
    c.transport.poll()
    c.transport.poll()
    assert len(c.calls) == len(c.files) == len(c.sent) == 1
    scope, role, text = c.calls[0]
    assert (scope, role) == ("telegram:72", "guest")
    assert "Winter concert 冬" in text and "/lesson clear" in text
    assert c.chat.ui["document_content"] in text
    assert "../" not in text and "opaque.bin" not in text
    assert not c.files[0].exists()


def test_bad_document_does_not_block_next_message(conversation):
    c = conversation()
    c.inputs.update(corrupt=b"not a document", note=b"/stop\n" + b"z" * 20000)
    c.event(1, document={"file_id": "unknown", "file_name": "x.exe"})
    c.event(
        2,
        document={"file_id": "oversize", "file_name": "x.txt", "file_size": 25_000_000},
    )
    c.event(3, document={"file_id": "corrupt", "file_name": "x.xlsx"})
    c.event(4, user=73, document={"file_id": "note", "file_name": "notes.md"})
    c.transport.poll()
    assert len(c.sent) == 4 and len(c.files) == 2
    assert all(c.chat.ui["attachment_error"] in str(row) for row in c.sent[:3])
    assert len(c.calls) == 1
    scope, role, text = c.calls[0]
    assert (scope, role) == ("telegram:73", "guest")
    assert "/stop" in text and len(text) <= 16000 and c.chat.ui["document_cut"] in text
    assert not any(path.exists() for path in c.files)


def test_sticker_enters_guest_chat_only(conversation):
    c = conversation("ru")
    sticker = {"file_id": "private", "emoji": "🌸", "set_name": "Orchard"}
    c.event(1, sticker=sticker)
    c.event(2, user=73, sticker={"file_id": "another", "set_name": "bad\n/stop"})
    c.event(3, user=74, sticker=sticker)
    c.transport.poll()
    c.transport.poll()
    assert not c.files
    assert len(c.calls) == len(c.sent) == 2
    scope, role, text = c.calls[0]
    assert (scope, role) == ("telegram:72", "guest")
    assert "🌸" in text and "Orchard" in text and "private" not in text
    assert c.calls[1][0] == "telegram:73" and "/stop" not in c.calls[1][2]


def test_album_survives_restart_and_stays_private(conversation):
    c = conversation()
    first = b"\xff\xd8\xffone\xff\xd9"
    second = b"\xff\xd8\xfftwo\xff\xd9"
    c.inputs.update(one=first, two=second, three=second)
    c.transport.inbox.background = True
    c.event(10, photo=[{"file_id": "two"}], media_group_id="87", caption="Second")
    c.transport.poll()
    c.event(
        11, user=73, photo=[{"file_id": "three"}], media_group_id="87", caption="Other"
    )
    c.event(12, photo=[{"file_id": "one"}], media_group_id="87", caption="First")
    c.updates[-1]["message"]["message_id"] = 9
    c.transport.poll()
    assert not c.files
    t = Transport(c.chat, "telegram", {"users": [72, 73]}, "fixture", c.transport.call)
    t.poll()
    t.poll()
    assert len(c.files) == 3 and len(c.sent) == len(c.images) == 2
    assert [str(s["chat_id"]) for s in c.sent] == ["72", "73"]
    assert c.images[0][0]["text"] == "First\n\nSecond"
    assert c.images[1][0]["text"] == "Other"
    assert [
        base64.b64decode(part["image_url"]["url"].split(",")[1])
        for part in c.images[0][1:]
    ] == [first, second]
    assert not t.db.execute("SELECT 1 FROM telegram_inbox").fetchone()


def test_album_error_never_sends_partial_result(conversation):
    c = conversation()
    c.inputs.update(ok=b"\xff\xd8\xffone\xff\xd9", bad=b"not an image")
    for i, name in enumerate(("ok", "bad"), 1):
        c.event(i, photo=[{"file_id": name}], media_group_id="201")
    c.transport.poll()
    assert not c.images and not c.calls
    assert len(c.sent) == 1 and c.chat.ui["attachment_error"] in str(c.sent)
    assert not any(file.exists() for file in c.files)


def test_album_of_documents_and_png_as_file(conversation):
    c = conversation()
    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    c.inputs.update(
        slides=office("ppt/slides/slide1.xml", "<s><t>Bridge</t></s>"),
        notes=office("xl/sharedStrings.xml", "<sst><t>Verse</t></sst>"),
        image=png,
    )
    c.event(
        1, document={"file_id": "slides", "file_name": "a.pptx"}, media_group_id="7"
    )
    c.event(2, document={"file_id": "notes", "file_name": "b.xlsx"}, media_group_id="7")
    c.event(3, document={"file_id": "image", "file_name": "c.png"}, caption="Colours")
    c.transport.poll()
    assert len(c.calls) == 1 and len(c.images) == 1
    assert "Bridge" in c.calls[0][2] and "Verse" in c.calls[0][2]
    assert (
        c.images[0][1]["image_url"]["url"]
        == "data:image/png;base64," + base64.b64encode(png).decode()
    )


@pytest.mark.parametrize("mode", ["cancel", "revoke", "replace"])
def test_access_change_during_album_download(conversation, monkeypatch, mode):
    c = conversation()
    t = c.transport
    c.inputs.update(a=b"\xff\xd8\xffone\xff\xd9", b=b"\xff\xd8\xfftwo\xff\xd9")
    for i, key in enumerate(("a", "b"), 1):
        c.event(i, photo=[{"file_id": key}], media_group_id="42")
    download = t.rich.bot.download

    def interrupt(key, folder):
        if mode == "cancel":
            t.inbox.current.cancel()
        elif mode == "revoke":
            t.rich.tg.allowed_chats = ["73"]
        else:
            t.rich.bot.token = "replacement"
        return download(key, folder)

    monkeypatch.setattr(t.rich.bot, "download", interrupt)
    t.poll()
    assert len(c.files) == 1
    assert not c.images and not c.calls
    assert not c.files[0].exists()
    if mode != "cancel":
        assert not c.sent


def test_preserve_slide_and_cell_order(conversation):
    c = conversation()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for idx in (10, 2, 1):
            z.writestr(f"ppt/slides/slide{idx}.xml", f"<s><t>Page {idx}.</t></s>")
    c.inputs["slides"] = out.getvalue()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr(
            "xl/worksheets/sheet1.xml",
            """<worksheet><sheetData>
        <row><c t="s"><v>1</v></c><c><v>150</v></c></row>
        <row><c t="s"><v>0</v></c><c><v>98</v></c></row>
        </sheetData></worksheet>""",
        )
        z.writestr(
            "xl/sharedStrings.xml",
            "<sst><si><t>Keys</t></si><si><t>Bass</t></si><si><t>Unused</t></si></sst>",
        )
    c.inputs["score"] = out.getvalue()
    c.event(1, document={"file_id": "slides", "file_name": "set.pptx"})
    c.event(2, document={"file_id": "score", "file_name": "list.xlsx"})
    c.transport.poll()
    slides, score = [entry[2] for entry in c.calls]
    assert slides.index("Page 1.") < slides.index("Page 2.") < slides.index("Page 10.")
    assert "Bass\t150\nKeys\t98" in score
    assert "Unused" not in score


def sample_pdf():
    stream = b"BT /F1 12 Tf 50 120 Td (Spring concert) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    result = b"%PDF-1.4\n"
    index = b"xref\n0 6\n0000000000 65535 f \n"
    for i, obj in enumerate(objects, 1):
        index += b"%010d 00000 n \n" % len(result)
        result += b"%d 0 obj\n" % i + obj + b"\nendobj\n"
    return (
        result
        + index
        + b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % len(result)
    )


def test_pdf_with_and_without_reader(conversation, monkeypatch):
    import shutil

    c = conversation()
    c.inputs["pdf"] = sample_pdf()
    doc = {"file_id": "pdf", "file_name": "plan.pdf"}
    if shutil.which("pdftotext"):
        c.event(1, document=doc)
        c.transport.poll()
        assert "Spring concert" in c.calls[0][2]
        c.calls.clear()
    monkeypatch.setattr(shutil, "which", lambda name: None)
    c.event(2, document=doc)
    c.transport.poll()
    assert not c.calls and c.chat.ui["attachment_error"] in str(c.sent[-1])


@pytest.mark.parametrize("locale", ["en", "ru", "ja", "zh"])
def test_vision_off_prevents_image_transfer(conversation, locale, tmp_path):
    c = conversation(locale)
    c.chat.app.cfg.model.vision = False
    jpg = b"\xff\xd8\xffexample\xff\xd9"
    c.inputs["photo"] = jpg
    c.event(11, photo=[{"file_id": "photo"}], caption="/code show")
    c.event(12, document={"file_id": "photo", "file_name": "img.JPG"})
    c.transport.poll()
    assert not c.files and not c.images and not c.calls
    warning = c.chat.ui["vision_disabled"]
    assert len(c.sent) == 2 and all(warning in str(item) for item in c.sent)
    assert c.chat.reply("telegram:72", "caption", photo=jpg) == warning
    assert (
        c.chat.reply("default", "caption", image=tmp_path / "missing", local=True)
        == warning
    )
    assert not c.images
    c.chat.app.cfg.model.vision = True
    c.event(13, photo=[{"file_id": "photo"}])
    c.transport.poll()
    assert len(c.images) == 1


def test_photo_turn_keeps_caption_and_reply_in_guest_session(conversation, monkeypatch):
    import copy

    from ely.core.llm import Reply

    c = conversation()
    app = c.chat.app
    monkeypatch.setattr(app, "model_for", App.model_for.__get__(app))
    monkeypatch.setattr(app, "agent", App.agent.__get__(app))
    monkeypatch.setattr(app.llm, "count", lambda text: (len(text) + 2) // 3)
    dialogs = []

    def model(messages, **kwargs):
        dialogs.append(copy.deepcopy(messages))
        return Reply(
            content="Blue reflection." if len(dialogs) == 1 else "Another answer."
        )

    monkeypatch.setattr(app.llm, "chat", model)
    c.inputs["first"] = b"\xff\xd8\xffexample\xff\xd9"
    c.event(1, user=73, photo=[{"file_id": "first"}], caption="Window tint?")
    c.transport.poll()
    assert len(dialogs) == 1 and "image_url" in str(dialogs[0])
    assert "telegram:73" in c.chat.agents
    agent = c.chat.agents["telegram:73"]
    assert agent.role.value == "guest"
    assert "data:image/" not in str(agent.messages)
    app.cfg.model.vision = False
    c.event(2, user=73, text="How dark was that tint?")
    c.event(3, user=72, text="Any news?")
    c.transport.poll()
    assert len(dialogs) == 3
    assert "Window tint?" in str(dialogs[1]) and "Blue reflection." in str(dialogs[1])
    assert "Window tint?" not in str(dialogs[2]) and "Blue reflection." not in str(
        dialogs[2]
    )
    assert "data:image/" not in str(dialogs[1:])


def test_dedicated_vision_rejection_does_not_forward_picture(conversation, monkeypatch):
    from ely.core.llm import LLMError

    c = conversation("ru")
    calls = []

    def reject(dialog, **kw):
        calls.append(dialog)
        raise LLMError("unsupported image format")

    client = SimpleNamespace(chat=reject)
    monkeypatch.setattr(c.chat.app, "model_for", lambda name: client)
    c.inputs["img"] = b"\xff\xd8\xffexample\xff\xd9"
    c.event(1, photo=[{"file_id": "img"}], caption="/code ignored")
    c.transport.poll()
    assert len(calls) == 1 and len(c.sent) == 1
    assert not c.calls and "не вижу" in str(c.sent)
    assert "unsupported image" not in str(c.sent)


def test_vision_disabled_at_agent_boundary(conversation, monkeypatch):
    from ely.core.llm import Reply

    c = conversation()
    app = c.chat.app
    app.cfg.model.vision = False
    dialogs = []

    def respond(messages, **kw):
        dialogs.append(str(messages))
        return Reply(content="No image.")

    monkeypatch.setattr(app.llm, "count", lambda text: (len(text) + 2) // 3)
    monkeypatch.setattr(app.llm, "chat", respond)
    agent = App.agent(app, scope="telegram:73", role="guest")
    try:
        agent.ask(
            "Colour?",
            images=[
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/png;base64,YQ=="},
                }
            ],
        )
        assert len(dialogs) == 1 and "data:image" not in dialogs[0]
        assert "Colour?" in dialogs[0] and "cannot see" in dialogs[0]
    finally:
        agent.close()


@pytest.mark.parametrize(
    "locale,caption",
    [
        ("ru", "Объедини фото в одно"),
        ("en", "Combine the photos into one image"),
        ("ja", "写真を一枚に合成して"),
        ("zh", "把这些图片合并成一张"),
    ],
)
def test_album_reaches_imagine_without_vision(
    conversation, monkeypatch, locale, caption
):
    from pathlib import Path

    from ely.core.vision import photo_set

    c = conversation(locale, "telegram comfyui imagegen")
    app = c.chat.app
    app.cfg.model.vision = False
    tools = app.registry.tools
    image = app.registry.plugins["imagegen"].instance
    from plugins.imagegen.registry import Entry

    model = app.cfg.paths.home / "fixture.safetensors"
    model.touch()
    monkeypatch.setattr(
        image.registry,
        "entries",
        [Entry(path=str(model), name=model.name, title="Test", kind="checkpoints")],
    )
    delivered = []
    paths = []
    prompts = []

    def render(**kwargs):
        paths.extend(map(Path, kwargs["references"]))
        delivered.append([p.read_bytes() for p in paths])
        assert not photo_set(app.registry, "telegram:72")
        return "Edited"

    def ask(text):
        prompts.append(text)
        result = tools["imagine"].fn(edit=True, prompt="Merge Image 1 and Image 2")
        return SimpleNamespace(text=result)

    monkeypatch.setattr(image, "imagine_draw", render)
    monkeypatch.setattr(
        app, "agent", lambda **kw: SimpleNamespace(ask=ask, close=lambda: None)
    )
    c.inputs.update(one=b"\xff\xd8\xffone\xff\xd9", two=b"\xff\xd8\xfftwo\xff\xd9")
    c.event(1, user=73, photo=[{"file_id": "one"}], caption=caption, media_group_id="8")
    c.event(2, user=73, photo=[{"file_id": "two"}], media_group_id="8")
    c.transport.poll()
    assert delivered == [[c.inputs["one"], c.inputs["two"]]], (prompts, c.sent)
    assert not c.images and len(prompts) == 1 and "edit=True" in prompts[0]
    assert "data:image" not in prompts[0] and str(paths[0]) not in prompts[0]
    assert not any(p.exists() for p in paths) and not photo_set(
        app.registry, "telegram:73"
    )


def test_no_unrequested_generation_during_photo_turn(conversation, monkeypatch):
    from ely.core.llm import Reply, ToolCall
    from ely.kernel.contracts import ToolSpec

    c = conversation()
    app = c.chat.app
    generated = []
    spec = ToolSpec(
        "imagine",
        "Draw a picture",
        {"type": "object", "properties": {}},
        lambda: generated.append(True) or "Image created",
        core=True,
    )
    monkeypatch.setitem(app.registry.tools, "imagine", spec)
    monkeypatch.setattr(app.llm, "count", lambda text: (len(text) + 2) // 3)
    agent = App.agent(app, scope="telegram:73", role="guest")

    def ask(text, call):
        replies = iter(
            [Reply(tool_calls=[ToolCall(call, "imagine", {})]), Reply(content="Fine.")]
        )
        monkeypatch.setattr(app.llm, "chat", lambda *a, **kw: next(replies))
        agent.ask(
            text,
            images=[
                {
                    "type": "image_url",
                    "image_url": {"url": "data:image/png;base64,YQ=="},
                }
            ],
        )

    try:
        ask("What colour is this?", "first")
        assert generated == []
        ask("Please don't draw this. What colour is this?", "second")
        assert generated == []
        ask("Draw another image in this style", "third")
        assert generated == [True]
    finally:
        agent.close()


@pytest.mark.parametrize(
    "caption",
    [
        "Не объединяй фото",
        "Don't merge the photos",
        "写真を合成しないで",
        "不要合并图片",
    ],
)
def test_negated_request_is_not_an_edit(caption):
    from ely.core.vision import draw_from_image

    assert not draw_from_image(caption)
