"""A reference can arrive before the edit instruction in a Telegram conversation."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from ely.core.scope import current_scope
from ely.core.vision import photo_set
from test_telegram_attachments import conversation  # noqa: F401


def editor(conversation, monkeypatch, locale="en", vision=True):
    c = conversation(locale, "telegram comfyui imagegen")
    from plugins.imagegen.registry import Entry

    app = c.chat.app
    app.cfg.model.vision = vision
    image = app.registry.plugins["imagegen"].instance
    model = app.cfg.paths.home / "fixture.safetensors"
    model.touch()
    monkeypatch.setattr(
        image.registry, "entries",
        [Entry(path=str(model), name=model.name, title="Test", kind="checkpoints")],
    )
    c.rendered, c.paths = [], []

    def render(**options):
        paths = list(map(Path, options["references"]))
        c.paths.extend(paths)
        c.rendered.append((current_scope(), [p.read_bytes() for p in paths]))
        return "Edited"

    def agent(**settings):
        def ask(text, **kwargs):
            c.calls.append((current_scope(), settings["role"], text))
            if photo_set(app.registry, current_scope()):
                return SimpleNamespace(text=app.registry.tools["imagine"].fn(
                    edit=True, prompt="Change the background"
                ))
            return SimpleNamespace(text="OK")

        return SimpleNamespace(ask=ask, close=lambda: None)

    monkeypatch.setattr(image, "imagine_draw", render)
    monkeypatch.setattr(app, "agent", agent)
    c.inputs.update(private_a=b"\xff\xd8\xffone\xff\xd9", private_b=b"\xff\xd8\xfftwo\xff\xd9")
    return c


@pytest.mark.parametrize("locale,edit", [
    ("ru", "Убери фон"), ("en", "Remove the background"), ("ja", "背景を消して"), ("zh", "去掉背景"),
])
def test_later_edit_reopens_only_current_photo(conversation, monkeypatch, locale, edit):
    c = editor(conversation, monkeypatch, locale)
    c.event(1, photo=[{"file_id": "private_a"}], caption="Original caption")
    c.transport.poll()
    assert len(c.images) == 1 and not any(path.exists() for path in c.files)
    c.event(2, text=edit)
    c.transport.poll()
    c.transport.poll()
    assert c.rendered == [("telegram:72", [c.inputs["private_a"]])]
    assert c.calls[-1][:2] == ("telegram:72", "guest")
    prompt = c.calls[-1][2]
    assert edit in prompt and "private_a" not in prompt and "Original caption" not in prompt
    assert not any(path.exists() for path in c.files + c.paths)
    assert not photo_set(c.chat.app.registry, "telegram:72")
    assert len(c.images) == 1 and len(c.sent) == 2


def test_album_then_edit_in_same_poll_without_vision(conversation, monkeypatch):
    c = editor(conversation, monkeypatch, vision=False)
    for idx, key in [(2, "private_b"), (1, "private_a")]:
        c.event(3 - idx, document={"file_id": key, "file_name": "pic.jpg"},
                media_group_id="images", message_thread_id=4)
        c.updates[-1]["message"]["message_id"] = idx
    c.event(3, user=73, text="Remove the background", message_thread_id=4)
    c.event(4, text="Remove the background", message_thread_id=5)
    c.event(5, text="Merge the photos", message_thread_id=4)
    c.transport.poll()
    assert c.rendered == [("telegram:72#t4", [c.inputs["private_a"], c.inputs["private_b"]])]
    assert len(c.files) == 2 and not c.images
    assert "edit=True" in c.calls[-1][-1]
    assert not any(p.exists() for p in c.files + c.paths)


def test_explicit_reply_uses_the_selected_source(conversation, monkeypatch):
    c = editor(conversation, monkeypatch)
    c.event(1, photo=[{"file_id": "private_a"}])
    c.event(2, photo=[{"file_id": "private_b"}])
    c.event(3, text="Remove the background", reply_to_message=c.updates[0]["message"])
    c.transport.poll()
    assert c.rendered == [("telegram:72", [c.inputs["private_a"]])]


@pytest.mark.parametrize("text", [
    "Don't remove the background", "The photo editor can remove the background",
    "Remove the background noise from this recording", "Добавь встречу в календарь",
    "Не убирай фон", "背景を消してみました", "请不要去掉背景", "请解释怎么去掉背景",
])
def test_unrelated_or_negative_text_never_refetches_files(conversation, monkeypatch, text):
    c = editor(conversation, monkeypatch, vision=False)
    c.event(1, photo=[{"file_id": "private_a"}])
    c.event(2, text=text)
    c.transport.poll()
    assert not c.files and not c.rendered


@pytest.mark.parametrize("mode", ["forward", "stop", "other-topic", "unrelated", "wrong-user", "expired"])
def test_no_implicit_fallback_to_a_different_source(conversation, monkeypatch, mode):
    c = editor(conversation, monkeypatch, vision=False)
    c.event(1, photo=[{"file_id": "private_a"}])
    parent = c.updates[0]["message"]
    c.transport.poll()
    extra = {}
    if mode == "forward":
        extra["forward_origin"] = {"type": "channel"}
    elif mode == "stop":
        c.event(2, text="/stop")
        extra["reply_to_message"] = parent
    elif mode == "unrelated":
        c.event(2, text="Hi")
    elif mode == "wrong-user":
        extra["reply_to_message"] = {**parent, "from": {"id": 73}}
    elif mode == "other-topic":
        extra.update(reply_to_message=parent, message_thread_id=17)
    else:
        monkeypatch.setattr(c.transport.inbox.photos.sources[-1], "expires", 0)
        extra["reply_to_message"] = parent
    c.event(3, text="Remove the background", **extra)
    c.transport.poll()
    assert not c.files and not c.rendered
    if mode in ("stop", "expired"):
        assert c.chat.ui["reference_expired"] in str(c.sent[-1])
        assert not c.transport.inbox.photos.sources


@pytest.mark.parametrize("locale,edit", [
    ("ru", "Замени фон на фотографии"),
    ("en", "Please remove the background from this photo"),
    ("ja", "この写真の背景を消して、眼鏡は残して"),
    ("zh", "请去掉这张照片的背景，保留眼镜"),
])
def test_edit_with_preservation_request(conversation, monkeypatch, locale, edit):
    c = editor(conversation, monkeypatch, locale, vision=False)
    c.event(1, photo=[{"file_id": "private_a"}])
    c.event(2, text=edit)
    c.transport.poll()
    assert c.rendered == [("telegram:72", [c.inputs["private_a"]])]


def test_explicit_photo_is_preferred_to_later_generated_file(conversation, monkeypatch, tmp_path):
    import os

    c = editor(conversation, monkeypatch, vision=False)
    later = tmp_path / "other.jpg"
    later.write_bytes(b"other")
    os.utime(later, (2_000_000_000, 2_000_000_000))
    image = c.chat.app.registry.plugins["imagegen"].instance
    monkeypatch.setattr(image, "last_drawn", lambda scope: str(later))
    c.event(1, photo=[{"file_id": "private_a"}])
    c.event(2, text="Remove the background", reply_to_message=c.updates[0]["message"])
    c.transport.poll()
    assert c.rendered == [("telegram:72", [c.inputs["private_a"]])]


def test_agent_edits_only_selected_album_after_vision_turn(conversation, monkeypatch):
    from ely.app import App
    from ely.core.llm import Reply, ToolCall

    c = editor(conversation, monkeypatch)
    app = c.chat.app
    monkeypatch.setattr(app, "model_for", App.model_for.__get__(app))
    monkeypatch.setattr(app, "agent", App.agent.__get__(app))
    monkeypatch.setattr(app.llm, "count", lambda text: (len(text) + 2) // 3)
    replies = iter([
        Reply(content="Two landscapes."),
        Reply(tool_calls=[ToolCall("apply", "imagine", dict(
            edit=True, prompt="Combine Image 1 with Image 2"
        ))]),
        Reply(content="Done."),
    ])
    dialogs = []

    def model(messages, **kwargs):
        dialogs.append(str(messages))
        return next(replies)

    monkeypatch.setattr(app.llm, "chat", model)
    for mid, handle in enumerate(("private_a", "private_b"), 1):
        c.event(mid, user=73, photo=[{"file_id": handle}], media_group_id="pair")
    c.event(3, user=73, text="Merge the photos", reply_to_message=c.updates[1]["message"])
    c.transport.poll()
    c.transport.poll()
    assert len(dialogs) == 3, (len(dialogs), c.sent)
    assert c.rendered == [("telegram:73", [c.inputs["private_a"], c.inputs["private_b"]])]
    assert "data:image/" in dialogs[0] and "data:image/" not in str(dialogs[1:])
    assert "private_a" not in str(dialogs) and "private_b" not in str(dialogs)
    assert not any(p.exists() for p in c.files + c.paths)
    assert "Edited" in dialogs[-1]
    assert len(c.sent) == 2


@pytest.mark.parametrize("text", [
    "Убери фоновый шум из записи", "Merge these two tables",
    "去掉背景音乐", "背景を消してみました", "Отредактируй мой текст",
])
def test_ambiguous_operations_do_not_select_a_photo(conversation, monkeypatch, text):
    c = editor(conversation, monkeypatch, vision=False)
    c.event(1, photo=[{"file_id": "private_a"}])
    c.event(2, text=text)
    c.transport.poll()
    assert not c.files and not c.rendered


def test_redownload_failure_cannot_use_partial_album(conversation, monkeypatch):
    c = editor(conversation, monkeypatch, vision=False)
    for mid, handle in enumerate(("private_a", "private_b"), 1):
        c.event(mid, user=73, photo=[{"file_id": handle}], media_group_id="pair")
    c.transport.poll()
    assert not c.files
    c.inputs["private_b"] = b"not an image"
    c.event(3, user=73, text="Merge the photos")
    c.transport.poll()
    assert len(c.files) == 2 and not c.rendered and not c.calls
    assert c.chat.ui["attachment_error"] in str(c.sent[-1])
    assert not any(p.exists() for p in c.files)
