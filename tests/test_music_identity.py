"""Keep Euterpe edits, recovery journals and revisions tied to their original score."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from modules.studio.music.panel import PanelMixin
from modules.studio.music.piece import ConflictError, Piece, Shelf


@pytest.fixture
def panel(tmp_path):
    view = PanelMixin()
    view.home = tmp_path
    view.shelf = Shelf(tmp_path)
    return view


def test_delete_and_recreate_does_not_claim_a_draft_or_history(panel):
    shelf = panel.shelf
    first = panel.panel_action({"action": "new", "title": "Песня"})["id"]
    draft = shelf.load(first).to_json()
    pending = shelf.dir / "pending"
    pending.mkdir()
    journal = pending / f"{first}.json"
    data = json.dumps({"id": first, "piece": draft})
    journal.write_text(data)
    panel.panel_action({"action": "delete", "id": first})
    second = panel.panel_action({"action": "new", "title": "Песня"})["id"]
    assert second != first
    before = shelf.path(second).read_bytes()
    rejected = panel.panel_action({"action": "save", "piece": draft, "expect": draft["updated"]})
    assert rejected.get("saved") is False and not rejected.get("conflict")
    assert "error" not in rejected and rejected["result"]
    assert not shelf.path(first).exists()
    assert shelf.path(second).read_bytes() == before
    assert journal.read_text() == data
    assert len(list((shelf.dir / "trash").glob(f"{first}.*.json"))) == 1


@pytest.mark.parametrize("path", [
    "trash/demo.1234.json", "history/demo.20261012-012345-001.json",
    "pending/demo.json", "pending/demo.2.rejected.json",
])
def test_reserved_ids_match_complete_names(panel, path):
    shelf = panel.shelf
    file = shelf.dir / path
    file.parent.mkdir(parents=True)
    file.touch()
    assert shelf.new_id("Demo") == "demo-2"
    assert shelf.new_id("Dem") == "dem"


@pytest.mark.parametrize("action", ["delete", "rename", "abc", "split"])
def test_late_action_does_not_target_another_score_by_title(panel, action):
    shelf = panel.shelf
    current = shelf.save(Piece("second", "First"))
    assert shelf.find("first").id == current.id
    before = shelf.path(current.id).read_bytes()
    with pytest.raises(ValueError):
        panel.panel_action({"action": action, "id": "first", "title": "Wrong"})
    assert shelf.path(current.id).read_bytes() == before


@pytest.mark.parametrize("expect", [None, "stale", "current"])
def test_old_draft_cannot_be_forced_onto_another_project(panel, expect):
    shelf = panel.shelf
    current = shelf.save(Piece("same", "Current", created=20))
    old = Piece("same", "Old", created=10).to_json()
    before = shelf.path("same").read_bytes()
    rev = {"current": current.updated, "stale": 123, None: None}[expect]
    answer = panel.panel_action({"action": "save", "piece": old, "expect": rev})
    assert answer.get("saved") is False and not answer.get("conflict")
    assert answer["result"] and "error" not in answer
    assert shelf.path("same").read_bytes() == before and not shelf.versions("same")


def test_same_score_can_resolve_a_real_revision_conflict(panel):
    current = panel.shelf.save(Piece("demo", "Current"))
    raw = current.to_json()
    raw["created"] += 0.00000025
    data = {"action": "save", "piece": raw, "expect": current.updated - 1}
    result = panel.panel_action(data)
    assert result["conflict"] and result["current"] == current.updated
    data["expect"] = current.updated
    assert panel.panel_action(data)["saved"]
    assert panel.shelf.load(current.id).created == current.created


def test_legacy_score_without_creation_stamp_remains_editable(panel):
    shelf = panel.shelf
    shelf.dir.mkdir()
    shelf.path("old").write_text('{"id":"old","title":"Old","updated":1}')
    assert panel.panel_action({"action": "save", "piece": {"id": "old", "title": "New"},
                               "expect": 1})["saved"]
    assert shelf.load("old").title == "New"


@pytest.mark.parametrize("wrong", ["created", "id"])
def test_history_cannot_replace_an_unrelated_score(panel, wrong):
    shelf = panel.shelf
    piece = shelf.save(Piece("same", "Active"))
    other = shelf.save(Piece("other", "Other"))
    shelf.history.mkdir()
    foreign = piece.to_json()
    foreign[wrong] = getattr(other, wrong) if wrong == "id" else 10
    (shelf.history / "same.1.json").write_text(json.dumps(foreign))
    before = [shelf.path(x).read_bytes() for x in ("same", "other")]
    with pytest.raises(ValueError):
        panel.panel_action({"action": "history", "id": "same", "version": 1})
    assert before == [shelf.path(x).read_bytes() for x in ("same", "other")]


def test_concurrent_creators_do_not_replace_each_other(panel, monkeypatch):
    gate = Barrier(2)
    allocate = panel.shelf.new_id

    def collide(title):
        name = allocate(title)
        gate.wait(timeout=4)
        return name

    monkeypatch.setattr(panel.shelf, "new_id", collide)

    def create(title):
        try:
            return panel.panel_action({"action": "new", "title": title})["id"]
        except ConflictError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        ids = [key for key in pool.map(create, ("Demo", "DEMO")) if key]
    assert ids and len(set(ids)) == len(ids) == len(panel.shelf.list())
    assert not panel.shelf.versions("demo")


def test_agent_search_does_not_match_an_unrelated_default_slug(panel):
    shelf = panel.shelf
    shelf.save(Piece("пьеса", "夜の海"))
    assert shelf.find("夜の海").id == "пьеса"
    with pytest.raises(ValueError):
        shelf.find("朝の光")


def test_agent_exact_title_beats_a_similar_filename(panel):
    shelf = panel.shelf
    shelf.save(Piece("old", "Quiet Night"))
    shelf.save(Piece("quiet-night", "Renamed"))
    assert shelf.find("Quiet Night").id == "old"
    assert shelf.find("quiet-night").id == "quiet-night"


def test_renamed_copy_cannot_redirect_a_title_edit_to_the_original(panel):
    shelf = panel.shelf
    original = shelf.save(Piece("harbour", "Harbour"))
    live = shelf.path(original.id)
    before = live.read_bytes()
    copy = shelf.path("bay")
    duplicated = dict(original.to_json(), title="Blue bay", tempo=142)
    copy.write_text(json.dumps(duplicated), encoding="utf-8")
    copied = copy.read_bytes()

    with pytest.raises(ValueError):
        shelf.load("bay")
    with pytest.raises(ValueError):
        shelf.find("Blue bay")
    assert [(p["id"], p["title"]) for p in panel.project_list()["pieces"]] == [
        ("harbour", "Harbour")
    ]
    assert shelf.find("Harbour").id == "harbour"
    assert live.read_bytes() == before and copy.read_bytes() == copied
    assert shelf.new_id("Bay") != "bay"


@pytest.mark.parametrize("damage", ["copy", "invalid", "symlink"])
def test_existing_broken_id_is_not_a_search_for_another_score(panel, damage):
    shelf = panel.shelf
    song = shelf.save(Piece("another", "Bay"))
    valid = shelf.path(song.id)
    original = valid.read_bytes()
    assert shelf.find("bay").id == "another"
    broken = shelf.path("bay")
    if damage == "copy":
        broken.write_bytes(original)
    elif damage == "invalid":
        broken.write_bytes(b"{")
    else:
        broken.symlink_to(valid)
    with pytest.raises(ValueError):
        shelf.find("bay")
    assert shelf.find("another").id == "another"
    assert valid.read_bytes() == original
