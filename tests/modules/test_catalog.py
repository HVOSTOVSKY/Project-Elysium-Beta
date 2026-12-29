"""Check selective loading and validation of the module catalog."""
import hashlib
import io
import json
from zipfile import ZipFile

import pytest

from ely import __version__
from ely.catalog import select

URL = "https://example.org/releases/catalog.json"


@pytest.fixture
def repo(monkeypatch):
    assets = {}
    requests = []
    entries = {}

    def add(name, requires=()):
        body = io.BytesIO()
        with ZipFile(body, "w") as archive:
            archive.writestr(f"{name}/plugin.toml", f'name="{name}"\nversion="1"\nrequires={json.dumps(requires)}')
            archive.writestr(f"{name}/plugin.py", "raise RuntimeError('no imports')")
        data = body.getvalue()
        assets[name + ".zip"] = data
        entries[name] = {"version": "1", "requires": list(requires), "size": len(data),
                         "sha256": hashlib.sha256(data).hexdigest()}

    def publish():
        data = json.dumps({"core": __version__, "modules": entries}).encode()
        assets["catalog.json"] = data
        return hashlib.sha256(data).hexdigest()

    def get(url, limit):
        assert url.startswith("https://example.org/releases/")
        key = url.split("/")[-1]
        requests.append(key)
        return assets[key]

    monkeypatch.setattr("ely.catalog.download", get)
    add("base")
    add("demo", ["base"])
    add("extra")
    return assets, requests, add, publish


def test_select(repo, tmp_path):
    _, calls, _, publish = repo
    digest = publish()
    select(URL, digest, ["demo", "demo"], tmp_path, dry_run=True)
    assert calls == ["catalog.json"]
    assert not (tmp_path / "plugins").exists()
    select(URL, digest, ["demo", "demo"], tmp_path)
    assert calls[1:] == ["catalog.json", "base.zip", "demo.zip"]
    assert {p.name for p in (tmp_path / "plugins").iterdir()} == {"base", "demo"}
    with pytest.raises(FileExistsError):
        select(URL, digest, ["demo"], tmp_path)
    assert calls[-1] == "catalog.json"


def test_invalid_catalog(repo, tmp_path):
    _, calls, add, publish = repo
    publish()
    with pytest.raises(ValueError):
        select(URL, "0" * 64, ["demo"], tmp_path)
    for requirement in ("demo", "absent", "../bad"):
        add("base", [requirement])
        with pytest.raises(ValueError):
            select(URL, publish(), ["demo"], tmp_path)
    assert set(calls) == {"catalog.json"}


def test_corrupt_download(repo, tmp_path):
    assets, _, _, publish = repo
    assets["demo.zip"] = bytes(len(assets["demo.zip"]))
    with pytest.raises(ValueError):
        select(URL, publish(), ["demo"], tmp_path)
    assert not (tmp_path / "plugins").exists()


def test_list_local(repo, tmp_path, capsys):
    assets, calls, _, publish = repo
    path = tmp_path / "catalog.json"
    digest = publish()
    path.write_bytes(assets[path.name])
    select(str(path), digest, [], tmp_path)
    assert "demo" in capsys.readouterr().out
    assert not calls


def test_installed_dependency_is_reused(repo, tmp_path):
    _, calls, _, publish = repo
    digest = publish()
    select(URL, digest, ["base"], tmp_path)
    calls.clear()
    select(URL, digest, ["demo"], tmp_path)
    assert calls == ["catalog.json", "demo.zip"]


def test_incompatible_dependency(repo, tmp_path):
    _, calls, _, publish = repo
    digest = publish()
    select(URL, digest, ["base"], tmp_path)
    manifest = tmp_path / "plugins/base/plugin.toml"
    manifest.write_text('name="base"\nversion="2"')
    calls.clear()
    with pytest.raises(ValueError, match="incompatible"):
        select(URL, digest, ["demo"], tmp_path)
    assert calls == ["catalog.json"]


def test_reject_non_https(repo, tmp_path):
    from ely.catalog import SecureRedirect

    _, calls, _, publish = repo
    with pytest.raises(ValueError, match="HTTPS"):
        select("http://example.org/catalog.json", publish(), ["base"], tmp_path)
    assert not calls
    with pytest.raises(ValueError, match="HTTPS"):
        SecureRedirect().redirect_request(None, None, 302, "", {}, "http://example.org/base.zip")


def test_local_selection(repo, tmp_path):
    assets, calls, _, publish = repo
    digest = publish()
    for name, data in assets.items():
        (tmp_path / name).write_bytes(data)
    select(str(tmp_path / "catalog.json"), digest, ["demo"], tmp_path)
    assert not calls
    assert {p.name for p in (tmp_path / "plugins").iterdir()} == {"base", "demo"}


def test_vcsl_choice(repo, tmp_path, capsys, monkeypatch):
    assets, calls, _, publish = repo
    publish()
    catalog = json.loads(assets["catalog.json"])
    catalog["resources"] = ["vcsl"]
    data = json.dumps(catalog).encode()
    assets["catalog.json"] = data
    digest = hashlib.sha256(data).hexdigest()
    select(URL, digest, [], tmp_path, dry_run=True, vcsl=True)
    assert "6148878308" in capsys.readouterr().out
    assert calls == ["catalog.json"]
    assert not list(tmp_path.iterdir())
    select(URL, digest, ["extra"], tmp_path)
    assert calls[-2:] == ["catalog.json", "extra.zip"]
    (tmp_path / "music/samples/VCSL").mkdir(parents=True)
    with pytest.raises(FileExistsError):
        select(URL, digest, ["demo"], tmp_path, vcsl=True)
    assert calls[-1] == "catalog.json"


def test_absent_resource(repo, tmp_path):
    _, calls, _, publish = repo
    with pytest.raises(ValueError, match="VCSL"):
        select(URL, publish(), [], tmp_path, vcsl=True)
    assert calls == ["catalog.json"]


def test_resource_failure_leaves_modules_uninstalled(repo, tmp_path):
    assets, calls, _, publish = repo
    publish()
    catalog = json.loads(assets["catalog.json"])
    catalog["resources"] = ["vcsl"]
    data = json.dumps(catalog).encode()
    assets["catalog.json"] = data
    assets["vcsl-files.json"] = b"{}"
    with pytest.raises(ValueError, match="manifest mismatch"):
        select(URL, hashlib.sha256(data).hexdigest(), ["base"], tmp_path, vcsl=True)
    assert calls == ["catalog.json", "base.zip", "vcsl-files.json"]
    assert not list(tmp_path.iterdir())


def test_low_disk_never_downloads(repo, tmp_path, monkeypatch):
    from types import SimpleNamespace

    assets, calls, _, publish = repo
    publish()
    catalog = json.loads(assets["catalog.json"])
    catalog["resources"] = ["vcsl"]
    data = json.dumps(catalog).encode()
    assets["catalog.json"] = data
    monkeypatch.setattr("ely.studio.samples.shutil.disk_usage", lambda path: SimpleNamespace(free=128))
    with pytest.raises(OSError, match="Insufficient space"):
        select(URL, hashlib.sha256(data).hexdigest(), ["base"], tmp_path, vcsl=True)
    assert calls == ["catalog.json"]
    assert not list(tmp_path.iterdir())


def test_standard_rejects_unprotected_access_and_detects_edits(repo, tmp_path, monkeypatch):
    assets, calls, _, publish = repo
    publish()
    doc = json.loads(assets["catalog.json"])
    doc["standard"] = {
        "modules": ["base", "demo"], "disabled": ["demo"], "services": ["base"],
        "channels": {"telegram": {"modules": ["extra"], "services": []}},
    }
    raw = json.dumps(doc).encode()
    assets["catalog.json"] = raw
    digest = hashlib.sha256(raw).hexdigest()
    config = tmp_path / "config"
    config.mkdir()
    path = config / "ely.toml"
    data = tmp_path / "data"

    def upgrade():
        select(URL, digest, ["standard"], data, config_dir=config)

    import tomllib

    ambiguous = "[other]\ndisabled=[]\n[plugins]\ndisabled=[]\n"
    path.write_text(ambiguous)
    with pytest.raises(ValueError, match="disabled"):
        upgrade()
    assert path.read_text() == ambiguous
    assert calls == ["catalog.json"]
    assert not (data / "plugins").exists()

    path.write_text("[plugins]\ndisabled=[]\n")
    clean = tmp_path / "clean"
    select(URL, digest, ["standard"], clean, config_dir=config)
    assert (clean / "plugins" / "demo" / "plugin.py").exists()
    assert tomllib.loads(path.read_text())["plugins"]["disabled"] == ["demo"]
    path.write_text('[clients]\nenabled=["telegram"]\n')
    from ely import catalog
    fetch = catalog.download

    def change(url, limit):
        if url.endswith("/extra.zip"):
            path.write_text("# edited")
        return fetch(url, limit)

    monkeypatch.setattr(catalog, "download", change)
    with pytest.raises(FileExistsError, match="changed"):
        upgrade()
    assert path.read_text() == "# edited"
    assert not list((data / "plugins").glob("*"))
    assert not (data / "ely.toml").exists()


def test_standard_rolls_back_when_a_module_cannot_be_moved(repo, tmp_path, monkeypatch):
    from pathlib import Path
    assets, _, _, publish = repo
    publish()
    doc = json.loads(assets["catalog.json"])
    doc["standard"] = {
        "modules": ["base", "demo"], "disabled": ["demo"], "services": [], "channels": {},
    }
    assets["catalog.json"] = json.dumps(doc).encode()
    digest = hashlib.sha256(assets["catalog.json"]).hexdigest()
    move = Path.rename
    config = tmp_path / "ely.toml"
    config.write_bytes(b'# keep\n')
    root = tmp_path / "plugins"

    def fail(src, dest):
        if dest == root / "demo":
            raise OSError("disk")
        return move(src, dest)

    monkeypatch.setattr(Path, "rename", fail)
    with pytest.raises(OSError, match="disk"):
        select(URL, digest, ["standard"], tmp_path)
    assert not list(root.glob("*"))
    assert config.read_bytes() == b'# keep\n'


def test_install_stops_when_a_dependency_disappears_during_staging(repo, tmp_path, monkeypatch):
    from ely import catalog

    *_, publish = repo
    digest = publish()
    select(URL, digest, ["base"], tmp_path)
    root = tmp_path / "plugins"
    install = catalog.install

    def move_dependency(*args, **kwargs):
        folder = install(*args, **kwargs)
        (root / "base").rename(tmp_path / "backup")
        return folder

    monkeypatch.setattr(catalog, "install", move_dependency)
    with pytest.raises(ValueError, match="dependencies changed"):
        select(URL, digest, ["demo"], tmp_path)
    assert not (root / "demo").exists()
    assert (tmp_path / "backup/plugin.py").is_file()
