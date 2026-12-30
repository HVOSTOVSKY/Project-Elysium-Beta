"""Exercise a real Imagine catalog against temporary libraries, without network access."""

import json
import logging
from pathlib import Path

import pytest

from modules.studio.imagegen import scan
from modules.studio.imagegen.catalog import CatalogMixin
from modules.studio.imagegen.choose import plan
from modules.studio.imagegen.registry import Registry


class Catalog(CatalogMixin):
    def __init__(self, home, roots):
        self.dir = home / "imagegen"
        self.registry = Registry(self.dir / "registry.json")
        self.log = logging.getLogger("inventory")
        self.roots = [str(root) for root in roots]

    def _roots(self):
        return self.roots


@pytest.fixture
def lookups(monkeypatch):
    calls = []
    monkeypatch.setattr(scan, "PAUSE", 0)
    monkeypatch.setattr(scan, "by_hash", lambda digest: calls.append(digest) or {})
    monkeypatch.setattr(scan, "_get", lambda url: pytest.fail("unexpected network request"))
    return calls


def weight(path, label="Anima"):
    path.parent.mkdir(parents=True, exist_ok=True)
    header = json.dumps({"__metadata__": {"ss_base_model_version": label}}).encode()
    path.write_bytes(len(header).to_bytes(8, "little") + header)
    return path


def test_rescan_discovers_nested_weights_without_sending_new_hashes(tmp_path, lookups):
    a, b = tmp_path / "Кадры", tmp_path / "東京"
    paths = [
        weight(a / "checkpoints/flat.safetensors"),
        weight(a / "checkpoints/ветка/sky.safetensors"),
        weight(b / "loras/夕/色.SFT"),
        weight(b / "text_encoders/ink.sft"),
        weight(a / "vae/paper.SAFETENSORS"),
    ]
    weight(a / "other/not-indexed.sft")
    weight(a / "checkpoints/partial.safetensors.part")
    catalog = Catalog(tmp_path, [a, b, a])
    for _ in range(2):
        catalog.rescan()
        assert catalog.registry.load() == len(paths)
        assert {Path(entry.path) for entry in catalog.registry.entries} == set(paths)
        assert plan(catalog.registry, "sky", []).model_path == str(paths[1])
    assert lookups == [scan.sha256(paths[0], {})]


def test_nested_scan_does_not_follow_redirected_subtrees(tmp_path, lookups):
    root = tmp_path / "library"
    inside = weight(root / "checkpoints/local/ok.safetensors")
    outside = weight(tmp_path / "private/file.safetensors")
    try:
        (inside.parent / "linked.safetensors").symlink_to(outside)
        (inside.parent / "loop").symlink_to(inside.parent, target_is_directory=True)
        (inside.parent / "other").symlink_to(outside.parent, target_is_directory=True)
    except OSError:
        pytest.skip("creating symbolic links requires additional privileges")
    catalog = Catalog(tmp_path, [root])
    catalog.rescan()
    assert [e.path for e in catalog.registry.entries] == [str(inside)]
    assert not lookups


def test_duplicate_name_obeys_configured_order_after_rebuild(tmp_path, lookups):
    a, b = tmp_path / "Z", tmp_path / "A"
    first = weight(a / "checkpoints/light.safetensors")
    second = weight(b / "checkpoints/light.safetensors", "Pony")
    catalog = Catalog(tmp_path, [a, b])
    catalog.rescan()
    assert plan(catalog.registry, first.name).model_path == str(first)
    catalog.roots.reverse()
    assert catalog.rebuild() == 2
    assert plan(catalog.registry, first.name).model_path == str(second)
    assert catalog.registry.load() == 2
    assert plan(catalog.registry, first.name).model_path == str(second)


@pytest.mark.parametrize("phase", ["listed", "reading", "queried"])
def test_interrupted_file_does_not_abort_next_weight(tmp_path, lookups, monkeypatch, phase):
    root = tmp_path / "models"
    flaky = weight(root / "checkpoints/a.safetensors")
    stable = weight(root / "checkpoints/b.safetensors", "Pony")
    catalog = Catalog(tmp_path, [root])
    known_version = scan._version
    read_hash = scan.sha256
    lookup = scan.by_hash
    flaky_hash = read_hash(flaky, {})

    def version(path):
        if path == flaky and phase == "listed":
            raise FileNotFoundError("drive disconnected")
        return known_version(path)

    def digest(path, cache):
        if path == flaky and phase == "reading":
            raise OSError("drive unavailable")
        return read_hash(path, cache)

    def query(value):
        if phase == "queried" and value == flaky_hash:
            flaky.unlink()
        return lookup(value)

    with monkeypatch.context() as transient:
        transient.setattr(scan, "_version", version)
        transient.setattr(scan, "sha256", digest)
        transient.setattr(scan, "by_hash", query)
        catalog.rescan(limit=2 if phase == "queried" else 1)
    assert [e.path for e in catalog.registry.entries] == [str(stable)]
    if not flaky.exists():
        weight(flaky)
    catalog.rescan(limit=1)
    assert {e.path for e in catalog.registry.entries} == {str(stable), str(flaky)}
    assert len((catalog.dir / "raw/files.jsonl").read_bytes().splitlines()) == 2


def test_partial_rescan_prunes_only_enumerated_directories(tmp_path, lookups):
    a, b = tmp_path / "first", tmp_path / "second"
    vanished = weight(a / "loras/sets/v1/ink.safetensors")
    offline = weight(b / "checkpoints/folder/sky.safetensors")
    catalog = Catalog(tmp_path, [a, b])
    catalog.rescan()
    assert catalog.registry.load() == 2
    vanished.unlink()
    b.rename(tmp_path / "offline")
    catalog.rescan()
    assert [e.path for e in catalog.registry.entries] == [str(offline)]
    a.rename(tmp_path / "other")
    (tmp_path / "offline").rename(b)
    catalog.rescan()
    assert [e.path for e in catalog.registry.entries] == [str(offline)]


@pytest.mark.parametrize("tail", [b'{"path":"unfinished', b'{"path":"\xe6\x9d'])
@pytest.mark.parametrize("log", ["files.jsonl", "cards.jsonl"])
def test_resume_after_torn_last_line(tmp_path, lookups, monkeypatch, tail, log):
    models = tmp_path / "models"
    catalog = Catalog(tmp_path, [models])
    raw = catalog.dir / "raw" / log
    raw.parent.mkdir(parents=True)
    raw.write_bytes(tail)
    weight(models / "checkpoints/night.safetensors")
    monkeypatch.setattr(scan, "by_hash", lambda _: {"modelId": 5})
    monkeypatch.setattr(scan, "model_card", lambda _: {"tags": ["verified"]})
    for _ in range(2):
        catalog.rescan()
        assert raw.read_bytes().startswith(tail + b"\n")
        assert len(raw.read_bytes().splitlines()) == 2
        assert catalog.registry.load() == 1
        assert catalog.registry.entries[0].tags == ["verified"]


def test_json_unicode_separator_does_not_split_a_record(tmp_path, lookups, monkeypatch):
    models = tmp_path / "models"
    catalog = Catalog(tmp_path, [models])
    weight(models / "checkpoints/night.safetensors")
    calls = []

    def query(digest):
        calls.append(digest)
        return {"model": {"name": "Dawn\u2028sea"}}

    monkeypatch.setattr(scan, "by_hash", query)
    for _ in range(2):
        catalog.rescan()
        assert catalog.registry.load() == 1
        assert catalog.registry.entries[0].title == "Dawn\u2028sea"
    assert len(calls) == 1


def test_bad_external_card_keeps_locally_readable_weight(tmp_path, lookups, monkeypatch):
    catalog = Catalog(tmp_path, [tmp_path])
    weight(tmp_path / "checkpoints/sky.safetensors")
    monkeypatch.setattr(scan, "by_hash", lambda _: {"modelId": 42})
    monkeypatch.setattr(scan, "model_card", lambda _: [])
    catalog.rescan()
    assert catalog.registry.load() == 1
    assert catalog.registry.entries[0].base == "Anima"


def test_explicit_nested_checkpoint_wins_before_and_after_rescan(tmp_path, lookups):
    from types import SimpleNamespace

    from modules.studio.imagegen.plugin import ImagegenPlugin

    first, second = tmp_path / "a", tmp_path / "b"
    weight(first / "checkpoints/light.safetensors")
    chosen = second / "checkpoints/night/light.safetensors"
    chosen.parent.mkdir(parents=True)
    raw = json.dumps({
        "model.diffusion_model.x": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]}
    }).encode()
    chosen.write_bytes(len(raw).to_bytes(8, "little") + raw + bytes(4))
    roots = [str(first), str(second)]
    Catalog(tmp_path, roots).rescan()
    cfg = SimpleNamespace(
        paths=SimpleNamespace(home=tmp_path), imagegen={"roots": roots, "checkpoint": str(chosen)}
    )
    for _ in range(2):
        studio = ImagegenPlugin()
        studio.setup(SimpleNamespace(cfg=cfg, log=logging.getLogger("inventory"), store=None))
        for action in (None, studio.rescan, studio.rebuild):
            if action:
                action()
            assert studio.default_checkpoint == chosen.name
            assert plan(studio.registry, chosen.name).model_path == str(chosen)


def test_relative_cli_roots_and_duplicate_precedence(tmp_path, lookups, monkeypatch):
    monkeypatch.chdir(tmp_path)
    first = weight(tmp_path / "z/checkpoints/sea.safetensors")
    weight(tmp_path / "a/checkpoints/sea.safetensors", "Pony")
    catalog = Catalog(tmp_path, [])
    catalog.rescan(roots=["z", "a"])
    monkeypatch.chdir(tmp_path.parent)
    assert catalog.registry.load() == 2
    assert plan(catalog.registry, first.name).model_path == str(first)


@pytest.mark.parametrize("replace_old", [True, False])
def test_renamed_weight_keeps_verified_metadata_only_for_the_same_digest_and_kind(
    tmp_path, lookups, monkeypatch, replace_old
):
    library = tmp_path / "models"
    initial = weight(library / "checkpoints/breeze.safetensors", "")
    catalog = Catalog(tmp_path, [library])
    with monkeypatch.context() as first:
        first.setattr(scan, "by_hash", lambda _: {
            "baseModel": "Anima", "modelId": 5, "model": {"nsfw": True, "name": "Breeze"}
        })
        first.setattr(scan, "model_card", lambda _: {"tags": ["landscape"]})
        catalog.rescan()
    renamed = library / "checkpoints/sea/fog.sft"
    renamed.parent.mkdir()
    initial.rename(renamed)
    if replace_old:
        weight(initial, "Pony")
    sibling = weight(library / "checkpoints/hill/fog.sft", "Pony")
    other = weight(library / "loras/sea/fog.sft", "")
    for action in (catalog.rescan, catalog.rebuild):
        action()
        entries = {Path(e.path): e for e in catalog.registry.entries}
        restored = entries[renamed]
        assert restored.base == "Anima" and restored.nsfw
        assert restored.model_id == 5 and restored.tags == ["landscape"]
        assert restored.name == renamed.name
        assert entries[sibling].base == "Pony" and not entries[sibling].model_id
        assert entries[other].sha256 == restored.sha256 and not entries[other].model_id
    assert len(lookups) == int(replace_old)
