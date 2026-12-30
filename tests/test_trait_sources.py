"""Keep manual feedback distinguishable from a trait Eliza identified herself."""

import logging
from types import SimpleNamespace

import pytest

from ely.core.store import Store
from ely.kernel.bus import Event
from modules.communications.local_web.plugin import LocalWebPlugin
from modules.companion.traits.plugin import TraitsPlugin

MANUAL = "Люблю рисовать пейзажи акварелью"
DIARY = "Хочу оставлять в музыке больше тишины"


@pytest.fixture
def profile(tmp_path):
    store = Store(tmp_path / "traits.db")
    try:
        plugin = TraitsPlugin()
        cfg = SimpleNamespace(locale="ru", traits={})
        plugin.setup(SimpleNamespace(cfg=cfg, store=store, log=logging.getLogger("traits-test"),
                                     bus=SimpleNamespace(emit=lambda *a, **kw: None)))
        panel = LocalWebPlugin()
        panel.app = SimpleNamespace(store=store)
        yield plugin, panel
    finally:
        store.db.close()


def test_panel_entry_cannot_masquerade_as_self_reflection(profile):
    traits, panel = profile
    panel.traits_action({"action": "add", "text": MANUAL, "origin": "private-panel-note"})
    manual = traits.store.traits("default")[0]
    assert manual["source"] == "panel"
    assert "я сама" not in traits.traits()
    assert "через панель" in traits.traits()

    assert traits.keep(DIARY, "private-diary-note")
    assert traits.traits().count("я сама") == 1
    panel.traits_action({"action": "retire", "id": manual["id"]})
    assert "я сама" not in traits.traits("retired")
    panel.traits_action({"action": "restore", "id": manual["id"]})
    assert "через панель" in traits.traits()


@pytest.mark.parametrize("source", ["panel", "human"])
@pytest.mark.parametrize("locale", ["ru", "en", "ja", "zh"])
def test_only_manual_traits_are_marked_in_owner_context(profile, source, locale):
    traits, _ = profile
    traits.ctx.cfg.locale = locale
    traits.store.trait_add("default", "preference", MANUAL, source=source, origin="private-owner-note")
    assert traits.keep(DIARY, "private-diary-note")
    traits.store.trait_add("guest", "principle", "guest-only")

    def context(role):
        event = Event("prompt.build", {"role": role, "session": "web-local", "scope": "web:local"})
        traits.tell_traits(event)
        return "\n".join(event.data.get("chunks", []))

    text = context("admin")
    assert "[user-provided]" in next(line for line in text.splitlines() if MANUAL in line)
    assert "[user-provided]" not in next(line for line in text.splitlines() if DIARY in line)
    assert "private-" not in text and "guest-only" not in text
    assert context("guest") == ""


def test_unrecognized_provenance_is_not_a_personal_claim(profile):
    traits, _ = profile
    traits.store.trait_add("default", "preference", MANUAL, source="import")
    assert "я сама" not in traits.traits()
    assert "автор не указан" in traits.traits()


def test_trait_note_instructions_only_offer_supported_kinds(profile):
    traits, _ = profile
    description = traits.trait_note.__ely_tool__["description"]
    assert "memory" not in description
    assert "origin" in description
    examples = {"preference": MANUAL, "principle": "Проверяю факты перед спором", "decision": DIARY}
    for kind, text in examples.items():
        assert kind in description
        traits.trait_note(text, kind=kind, origin="разговор в мастерской")
    assert {row["kind"] for row in traits.store.traits("default")} == set(examples)
