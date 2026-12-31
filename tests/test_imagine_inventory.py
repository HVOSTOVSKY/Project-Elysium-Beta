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


_FAMILY_KEYS = {
    "Anima": ("blocks.0.mlp.layer1.weight", "llm_adapter.blocks.0.cross_attn.q_proj.weight"),
    "Krea 2": ("txtfusion.projector.weight", "first.weight", "blocks.0.attn.wq.weight"),
    "MOSS Image": ("shared_block_modulation.weight", "layers.0.proj.ffn_up_gate.weight"),
}


def _local_model(path, tensors, label=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    header = {
        key: {"dtype": "F32", "shape": [1], "data_offsets": [4 * i, 4 * i + 4]}
        for i, key in enumerate(tensors)
    }
    if label:
        header["__metadata__"] = {"ss_base_model_version": label}
    raw = json.dumps(header).encode()
    path.write_bytes(len(raw).to_bytes(8, "little") + raw + bytes(4 * len(tensors)))
    return path


@pytest.mark.parametrize("base", list(_FAMILY_KEYS))
@pytest.mark.parametrize("prefix", ["model.diffusion_model.", ""])
def test_explicit_checkpoint_infers_family_offline_across_restarts(tmp_path, lookups, base, prefix):
    from types import SimpleNamespace

    from modules.studio.imagegen.plugin import ImagegenPlugin

    roots = [tmp_path / "a", tmp_path / "b"]
    weight(roots[0] / "checkpoints/night.safetensors", "Pony")
    names = [prefix + key for key in (*_FAMILY_KEYS[base], "t_embedder.0.weight")]
    chosen = _local_model(roots[1] / "diffusion_models/絵/night.safetensors", names)
    cfg = SimpleNamespace(paths=SimpleNamespace(home=tmp_path),
                          imagegen={"roots": roots, "checkpoint": str(chosen)})
    for _ in range(2):
        studio = ImagegenPlugin()
        studio.setup(SimpleNamespace(cfg=cfg, log=logging.getLogger("inventory"), store=None))
        try:
            for action in (None, studio.rescan, studio.rebuild):
                if action:
                    action()
                recipe = plan(studio.registry, studio.default_checkpoint)
                assert recipe.model_path == str(chosen)
                assert recipe.base == base
                chosen_entry = next(e for e in studio.registry.entries if e.path == str(chosen))
                assert "неизвестна базовая модель" not in chosen_entry.gaps
        finally:
            studio.teardown()


def test_old_registry_checkpoint_recovers_only_the_missing_family(tmp_path):
    from modules.studio.imagegen.registry import Entry

    chosen = _local_model(tmp_path / "checkpoints/sea.safetensors",
                          ["model.diffusion_model." + k for k in _FAMILY_KEYS["Anima"]])
    reg = Registry(tmp_path / "index.json")
    reg.entries = [Entry(str(chosen), chosen.name, "checkpoints", base="Other", steps=19, nsfw=True,
                         title="Sea", gaps=["неизвестна базовая модель", "нет примеров"])]
    reg.save()
    before = reg.path.read_bytes()
    assert reg.load() == 1
    assert reg.include_checkpoint([tmp_path], chosen) == chosen.name
    assert len(reg.entries) == 1
    row = reg.entries[0]
    assert (row.base, row.gaps) == ("Anima", ["нет примеров"])
    assert row.steps == 19 and row.nsfw and row.title == "Sea"
    assert reg.path.read_bytes() == before


@pytest.mark.parametrize("case", ["one", "mixed", "cross", "declared", "cached"])
def test_selected_checkpoint_does_not_guess_or_override_known_family(tmp_path, case):
    prefix = "model.diffusion_model."
    keys = [prefix + k for k in _FAMILY_KEYS["Anima"]]
    if case == "one":
        keys.pop()
    if case == "mixed":
        keys.extend(prefix + k for k in _FAMILY_KEYS["Krea 2"])
    if case == "cross":
        keys[-1] = _FAMILY_KEYS["Anima"][-1]
    declared = "Pony" if case == "declared" else ""
    chosen = _local_model(tmp_path / "checkpoints/Anima-Krea2.safetensors", keys, declared)
    reg = Registry(tmp_path / "index.json")
    reg.include_checkpoint([tmp_path], chosen)
    if case == "cached":
        reg.entries[0].base = "Illustrious"
        reg.include_checkpoint([tmp_path], chosen)
    assert reg.entries[0].base == ("Illustrious" if case == "cached" else declared)


@pytest.mark.parametrize("broken", [
    {"gaps": None}, {"gaps": False}, {"gaps": 42}, {"gaps": "missing samples"},
    {"tags": None}, {"tags": [None, 1, "ink"]}, {"triggers": "dawn"},
    {"sizes": [[1], "x", None, [512, 768]]}, {"title": 42},
])
def test_optional_cache_fields_do_not_block_a_selected_weight(tmp_path, broken):
    from modules.studio.imagegen.choose import catalogue

    model = _local_model(tmp_path / "checkpoints/sea.safetensors",
                         ["model.diffusion_model." + k for k in _FAMILY_KEYS["Anima"]])
    reg = Registry(tmp_path / "index.json")
    row = dict(path=str(model), name=model.name, kind="checkpoints", nsfw=True, **broken)
    reg.path.write_text(json.dumps({"entries": [row]}), encoding="utf-8")
    before = reg.path.read_bytes()
    assert reg.load() == 1
    reg.include_checkpoint([tmp_path], model)
    assert plan(reg, model.name).base == "Anima"
    assert not plan(reg, model.name, allow_nsfw=False).model_path
    assert model.name in catalogue(reg)
    entry = reg.entries[0]
    assert entry.gaps == (["missing samples"] if broken.get("gaps") == "missing samples" else [])
    assert entry.triggers == (["dawn"] if "triggers" in broken else [])
    assert entry.sizes == ([[512, 768]] if "sizes" in broken else [])
    assert entry.tags == (["ink"] if broken.get("tags") else [])
    assert reg.path.read_bytes() == before


@pytest.mark.parametrize("base", list(_FAMILY_KEYS))
@pytest.mark.parametrize("prefix", ["model.diffusion_model.", ""])
def test_scan_recognizes_unselected_weights_without_network(tmp_path, lookups, base, prefix):
    root = tmp_path / "Модели"
    keys = [prefix + k for k in (*_FAMILY_KEYS[base], "t_embedder.0.weight")]
    path = _local_model(root / "diffusion_models/夏/plain.safetensors", keys)
    catalog = Catalog(tmp_path, [root])
    for publish in (catalog.rescan, catalog.rebuild, catalog.rescan):
        publish()
        reopened = Registry(catalog.registry.path)
        assert reopened.load() == 1
        recipe = plan(reopened, path.name)
        assert recipe.base == base
        assert recipe.model_path == str(path)
        assert "неизвестна базовая модель" not in reopened.entries[0].gaps
        assert not catalog.default_checkpoint
    assert not lookups


def test_partial_scan_does_not_attribute_replacement_to_previous_digest(tmp_path, lookups):
    root = tmp_path / "models"
    catalog = Catalog(tmp_path, [root])
    folder = root / "checkpoints/local"
    path = _local_model(folder / "z.safetensors", ["model.diffusion_model.unrecognized"])
    catalog.rescan()
    old_digest = catalog.registry.entries[0].sha256
    assert old_digest and not catalog.registry.entries[0].base

    weight(folder / "a.safetensors", "Pony")
    _local_model(path, ["model.diffusion_model." + k for k in _FAMILY_KEYS["Anima"]])
    catalog.rescan(limit=1)
    for entry in catalog.registry.entries:
        if entry.sha256 == old_digest:
            assert not entry.base
    catalog.rescan(limit=1)
    actual = next(e for e in catalog.registry.entries if e.path == str(path))
    assert actual.sha256 != old_digest and actual.base == "Anima"
    assert not lookups


def test_rebuild_rechecks_weight_after_header_inspection(tmp_path, lookups, monkeypatch):
    root = tmp_path / "models"
    catalog = Catalog(tmp_path, [root])
    path = _local_model(root / "checkpoints/local/sky.safetensors",
                        ["model.diffusion_model." + k for k in _FAMILY_KEYS["Anima"]])
    include = Registry.include_checkpoint

    def replace_while_reading(registry, roots, selected):
        name = include(registry, roots, selected)
        _local_model(path, ["model.diffusion_model." + k for k in _FAMILY_KEYS["Krea 2"]])
        return name

    with monkeypatch.context() as change:
        change.setattr(Registry, "include_checkpoint", replace_while_reading)
        catalog.rescan()
    assert not catalog.registry.entries[0].base
    assert "неизвестна базовая модель" in catalog.registry.entries[0].gaps
    (catalog.dir / "hash-cache.json").unlink()
    catalog.rebuild()
    assert not catalog.registry.entries[0].base
    catalog.rescan()
    assert catalog.registry.entries[0].base == "Krea 2"
    assert not lookups


def test_rebuild_without_hash_cache_keeps_order_and_rejects_ambiguous_headers(tmp_path, lookups):
    root, backup = tmp_path / "Я", tmp_path / "A"
    catalog = Catalog(tmp_path, [root, backup])
    keys = {base: ["model.diffusion_model." + k for k in tensors]
            for base, tensors in _FAMILY_KEYS.items()}
    folder = root / "diffusion_models/Лето"
    first = _local_model(folder / "sky.safetensors", keys["Anima"])
    other = _local_model(backup / "checkpoints/夏/sky.safetensors", keys["Krea 2"])
    _local_model(folder / "mixed.safetensors", keys["Krea 2"] + keys["Anima"])
    _local_model(folder / "labeled.safetensors", keys["MOSS Image"], "Pony")
    broken = _local_model(folder / "bad.safetensors", keys["MOSS Image"])
    broken.write_bytes(broken.read_bytes()[:-1])
    _local_model(root / "loras/夏/lora.safetensors", keys["Anima"])
    catalog.rescan()
    (catalog.dir / "hash-cache.json").unlink()
    for preferred, base in ((first, "Anima"), (other, "Krea 2")):
        assert catalog.rebuild() == 6
        recipe = plan(catalog.registry, "sky.safetensors")
        assert (recipe.model_path, recipe.base) == (str(preferred), base)
        by_name = {e.name: e.base for e in catalog.registry.entries}
        assert by_name["labeled.safetensors"] == "Pony"
        for name in ("mixed", "bad", "lora"):
            assert not by_name[name + ".safetensors"]
        catalog.roots.reverse()
    assert not lookups
