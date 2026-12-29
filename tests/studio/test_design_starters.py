"""Verify that new studio projects include self-contained layouts."""

from html.parser import HTMLParser

from modules.studio.design import starters, studio


class Elements(HTMLParser):
    def __init__(self, kind: str) -> None:
        super().__init__()
        self.nodes: list[tuple[str, dict[str, str | None]]] = []
        self.feed(starters.starter('Пример"><img src=x>', kind))
        self.close()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.nodes.append((tag, dict(attrs)))


def test_starters_keep_titles_inert_and_navigation_local() -> None:
    for kind in starters.KINDS:
        nodes = Elements(kind).nodes
        assert all(tag != "img" for tag, _ in nodes)
        ids = [attrs["id"] for _, attrs in nodes if "id" in attrs]
        assert len(ids) == len(set(ids))
        for tag, attrs in nodes:
            if tag == "a":
                link = attrs.get("href") or ""
                assert link.startswith("#") and link[1:] in ids, (kind, link)
        assert not studio.audit(starters.starter("Пример", kind))


def test_deck_touch_and_keyboard_controls() -> None:
    nodes = Elements("deck").nodes
    assert len([tag for tag, _ in nodes if tag == "button"]) >= 2
    assert any(attrs.get("aria-live") == "polite" for _, attrs in nodes)


def test_form_error_references_visible_explanation() -> None:
    nodes = Elements("component").nodes
    hints = [attrs.get("aria-describedby") for tag, attrs in nodes
             if tag == "input" and attrs.get("aria-invalid") == "true"]
    assert len(hints) == 1 and hints[0]
    assert any(attrs.get("id") == hints[0] for _, attrs in nodes)
