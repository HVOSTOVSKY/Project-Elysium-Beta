"""Verify a cold plan, consent boundaries and complete local engine reuse."""

import hashlib
import json
import sys
from pathlib import Path

import pytest

import install
from distribution.acquire import FILES
from distribution.components import Plan


def options(home, *extra):
    return install.options(
        [
            "--yes",
            "--home",
            str(home / "profile"),
            "--modules",
            "core",
            "--model",
            "demo",
            *extra,
        ]
    )


def test_studio_opt_in(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.platform", "linux")
    a = options(tmp_path, "--dry-run")
    assert "mesh3d" not in Plan(a, a.modules).sections
    a = options(tmp_path, "--add", "mesh3d", "--dry-run")
    plan = Plan(a, a.modules)
    assert set(plan.sections["mesh3d"]) == {"pixal3d"}
    assert plan.bytes == sum(r[2] for r in FILES["pixal3d"].values())
    assert plan.bytes > 15_000_000_000
    a = options(tmp_path, "--features", "trellis", "--dry-run")
    both = Plan(a, a.modules)
    assert set(both.sections["mesh3d"]) == {"pixal3d", "trellis"}
    assert both.bytes > plan.bytes + 5_000_000_000
    assert not list(tmp_path.iterdir())


def test_skip_linux_dependencies_on_other_platforms(tmp_path, monkeypatch):
    a = options(tmp_path, "--features", "trellis")
    monkeypatch.setattr("sys.platform", "darwin")
    with pytest.raises(ValueError, match="Linux"):
        Plan(a, a.modules)
    assert not list(tmp_path.iterdir())


def test_reuse_needs_complete_verified_engine(tmp_path, monkeypatch):
    monkeypatch.setattr("sys.platform", "linux")
    root = tmp_path / "engines/pixal3d"
    files = {
        "weights/pipeline_mv.json": [
            "https://example.invalid",
            hashlib.sha256(b"{}").hexdigest(),
            2,
        ]
    }
    monkeypatch.setitem(FILES, "pixal3d", files)
    for key in ["runtime/bin/python", "upstream/pixal3d/__init__.py", *files]:
        f = root / key
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"{}")
        f.chmod(0o700)
    a = options(tmp_path, "--add", "mesh3d", "--search-root", str(tmp_path))
    plan = Plan(a, a.modules)
    assert plan.sections["mesh3d"] == {"pixal3d": str(root)}
    assert not plan.downloads and not plan.jobs
    checked = []
    monkeypatch.setattr("distribution.mesh.check_runtime", checked.append)
    plan.run()
    assert checked == [root / "runtime"]
    (root / "weights/pipeline_mv.json").write_text("xx")
    with pytest.raises(ValueError, match="SHA-256"):
        Plan(a, a.modules)


def test_receipt_never_redirects_preview(tmp_path):
    from modules.studio.mesh3d.studio import Studio

    root = tmp_path / "mesh3d"
    root.mkdir()
    path = tmp_path / "outside"
    path.write_text("not a model")
    (root / "latest.json").write_text(
        json.dumps(
            {
                "phase": "done",
                "id": "a" * 16,
                "engine": "pixal3d",
                "result": str(path),
                "preview": str(path),
                "busy": True,
            }
        )
    )
    state = Studio(tmp_path).handle({"action": "state"})
    assert not state["busy"] and not state.get("preview") and not state["result"]


def test_manifest_paths_and_sizes():
    for key in ("pixal3d", "trellis-text"):
        for name, (url, digest, size) in FILES[key].items():
            assert not Path(name).is_absolute() and ".." not in Path(name).parts
            assert (
                url.startswith("https://")
                and len(bytes.fromhex(digest)) == 32
                and size > 0
            )


def test_packaged_studio_api_requires_owner(tmp_path, monkeypatch):
    import urllib.error
    from contextlib import closing

    from test_workstation_port import prepare, query

    from ely.app import App
    from ely.workstation import backend

    cfg = prepare(tmp_path, monkeypatch, "mesh3d local_web")
    cfg.mesh3d = {"pixal3d": str(tmp_path / "assets")}
    with closing(App(cfg)) as app, backend(app) as env:
        url = "http://127.0.0.1:" + env["ELY_WORKSTATION_PORT"]
        route = "/api/mesh3d"
        state = {"action": "state"}
        with pytest.raises(urllib.error.HTTPError) as error:
            query(url, route, {}, state)
        assert error.value.code == 403
        auth = {"Origin": url, "X-Elysium-Key": env["ELY_WORKSTATION_KEY"]}
        result = query(url, route, auth, state)
        assert result["phase"] == "idle" and not result["trellis_available"]
        plugin = app.registry.plugins["mesh3d"].instance
        assert plugin.studio.engine == tmp_path / "assets"


@pytest.mark.skipif(sys.platform != "linux", reason="Linux engine symlinks")
def test_fresh_profile_after_consent(tmp_path, monkeypatch):
    import tomllib

    from distribution import components, mesh

    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setattr(Plan, "available", staticmethod(lambda _: True))
    called = []

    def mock_sources(key, folder, runtime):
        called.append(key)
        mesh.link_runtime(folder, runtime)

    def mock_download(path, record):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"{}")

    monkeypatch.setattr(
        mesh, "create_runtime", lambda path: (called.append("runtime"), path.mkdir())
    )
    monkeypatch.setattr(mesh, "sources", mock_sources)
    monkeypatch.setattr(components, "acquire", mock_download)
    args = [
        "--home",
        str(tmp_path / "profile"),
        "--modules",
        "core",
        "--features",
        "trellis",
        "--model",
        "fixture",
    ]
    assert install.main([*args, "--yes"]) != 0
    assert not called and not list(tmp_path.iterdir())
    monkeypatch.setattr(install, "ask", lambda label, default="": default)
    monkeypatch.setattr(install, "yes", lambda _: False)
    assert install.main([*args, "--fetch"]) != 0
    assert not called and not list(tmp_path.iterdir())
    monkeypatch.setattr(
        install, "yes", lambda label: label == install.pack("en")["setup"]["approve"]
    )
    for key in ("pixal3d", "trellis-text"):
        monkeypatch.setitem(
            FILES,
            key,
            {
                k: [url, hashlib.sha256(b"{}").hexdigest(), 2]
                for k, (url, *_) in FILES[key].items()
            },
        )
    import importlib.util

    original = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util,
        "find_spec",
        lambda name: True if name == "PIL" else original(name),
    )
    assert install.main([*args, "--fetch"]) == 0
    assert called == ["runtime", "pixal3d", "trellis-text"]
    home = tmp_path / "profile"
    assert (home / "plugins/mesh3d/trellis_worker.py").is_file()
    settings = tomllib.loads((home / "ely.toml").read_text())["mesh3d"]
    for name in ("pixal3d", "trellis"):
        target = Path(settings[name])
        assert (target / "runtime").is_dir()
        assert all((target / key).is_file() for key in FILES[target.name])


def test_dry_run_explains_missing_pillow(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(install, "probe", lambda key, args: key != "PIL")
    args = [
        "--home",
        str(tmp_path / "profile"),
        "--modules",
        "mesh3d",
        "--model",
        "fixture",
        "--dry-run",
    ]
    assert install.main(args) == 0
    assert "Pillow>=10" in capsys.readouterr().out
    assert not list(tmp_path.iterdir())
