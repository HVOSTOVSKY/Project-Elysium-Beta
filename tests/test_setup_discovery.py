"""Exercise local runtime selection without installing or downloading engines."""

import hashlib
import os
import venv
from pathlib import Path

import pytest

import install
from distribution.components import FILES, NODES, PY, Plan
from modules.studio.imagegen.worker import venv_python


def _settings(tmp_path, *options):
    return install.options(
        [
            "--home",
            str(tmp_path / "profile"),
            "--modules",
            "core",
            "--model",
            "fixture",
            "--dry-run",
            "--search-root",
            str(tmp_path / "工作 А"),
            "--search-root",
            str(tmp_path / "工作 Б"),
            *options,
        ]
    )


def _file(path, *, runnable=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("fixture")
    path.chmod(0o755 if runnable else 0o644)
    return path


def _engine(root):
    for path in ("main.py", *NODES):
        _file(root / path)
    (root / "models").mkdir()


def _weights(root, feature, monkeypatch):
    for key in FILES[feature]:
        path = _file(root / "models" / key)
        content = path.read_bytes()
        monkeypatch.setitem(
            FILES[feature],
            key,
            ["https://example.org", hashlib.sha256(content).hexdigest(), len(content)],
        )


@pytest.mark.skipif(os.name == "nt", reason="POSIX virtual environments")
@pytest.mark.parametrize(
    "case", ["python3", "dead-first", "preferred-root", "two-envs"]
)
def test_comfy_uses_first_usable_installation_and_worker_python(tmp_path, case):
    options = _settings(tmp_path, "--add", "imagine")
    first, second = (base / "ComfyUI" for base in options.search_root)
    _engine(first)
    target = first
    if case == "dead-first":
        _file(first / "venv" / PY)
        _engine(second)
        target = second
    if case == "preferred-root":
        _engine(second)
        _file(second / "venv" / PY, runnable=True)
    env = target / (".venv" if case in ("preferred-root", "two-envs") else "venv")
    venv.EnvBuilder(with_pip=False, symlinks=True).create(env)
    if case == "two-envs":
        _file(target / "venv/bin/python3", runnable=True)
    if case == "python3":
        (env / PY).unlink()
    expected = env / ("bin/python3" if case == "python3" else PY)
    assert Path(venv_python(str(target))) == expected
    plan = Plan(options, install.resolve(options.modules))
    assert not plan.jobs and not plan.downloads
    launch = plan.sections["comfyui"]
    assert Path(launch["workdir"]) == target
    assert launch["argv"][:2] == [str(expected), str(target / "main.py")]
    assert plan.sections["imagegen"]["comfy_root"] == str(target)
    assert plan.sections["imagegen"]["roots"][0] == str(target / "models")
    assert not plan.store.exists() and not options.home.exists()


@pytest.mark.parametrize("tool", ["ace", "h3", "zonos", "cosy"])
def test_bad_first_copy_does_not_hide_another_studio(tmp_path, monkeypatch, tool):
    from distribution import components

    options = _settings(tmp_path, "--features", "ace,h3")
    first, second = options.search_root
    paths = {
        "ace": ("bin/acemusic" + components.EXE, "music", "ace_binary"),
        "h3": ("sd-h3/sd-cli" + components.EXE, "video", "h3_binary"),
        "zonos": (
            "zonos3/servers/ggml/build/zonos3-server" + components.EXE,
            "tts",
            "zonos_root",
        ),
        "cosy": ("venvs/cosyvoice/" + PY, "tts", "cosy_python"),
    }
    relative, section, field = paths[tool]
    if tool == "zonos":
        for base in (first, second):
            for name in components.FILES["zonos"]:
                _file(base / "zonos3/servers/ggml" / name)
    if tool == "cosy":
        _file(second / "CosyVoice/cosyvoice/cli/cosyvoice.py")
        _file(
            second
            / "CosyVoice/third_party/Matcha-TTS/matcha/models/components/flow_matching.py"
        )
    bad = _file(first / relative)
    good = _file(second / relative, runnable=True)
    if os.name == "nt":
        monkeypatch.setattr(
            components, "executable", lambda path: path != bad and path.is_file()
        )
    expected = good.parents[1] if tool == "zonos" else good
    plan = components.Plan(options, [section])
    assert Path(plan.sections[section][field]) == expected
    if tool == "ace":
        assert plan.bytes == 0
    assert not options.home.exists() and not plan.store.exists()


@pytest.mark.parametrize("nested", ["comfy/ComfyUI", "engines/ComfyUI"])
@pytest.mark.parametrize("feature", ["qwen", "h3"])
def test_local_weights_follow_supported_engine_layout(
    tmp_path, monkeypatch, nested, feature
):
    options = _settings(tmp_path, "--features", feature)
    first, _ = options.search_root
    root = first / nested
    _engine(root)
    _file(root / "venv" / PY, runnable=True)
    _weights(root, feature, monkeypatch)
    plan = Plan(options, install.resolve(options.modules))
    assert not plan.downloads
    if feature == "qwen":
        assert plan.sections["imagegen"]["roots"] == [str(root / "models")]
    else:
        assert plan.sections["video"]["h3_models"] == str(root / "models")
    assert not plan.store.exists()


def test_model_libraries_are_not_masked_by_another_installation(tmp_path):
    options = _settings(tmp_path, "--add", "imagine")
    first, second = options.search_root
    primary = first / "ComfyUI"
    extra = first / "engines/ComfyUI"
    nested = second / "comfy/ComfyUI"
    for item in (primary, extra, nested):
        _engine(item)
    _file(primary / "venv" / PY, runnable=True)
    plan = Plan(options, install.resolve(options.modules))
    assert plan.sections["imagegen"]["roots"] == [
        str(item / "models") for item in (primary, extra, nested)
    ]


@pytest.mark.parametrize("missing", ["main.py", "venv/" + PY, "qwen"])
def test_offline_library_does_not_hide_a_working_runtime(
    tmp_path, monkeypatch, missing
):
    options = _settings(tmp_path, "--features", "qwen")
    first, second = (base / "ComfyUI" for base in options.search_root)
    for root in (first, second):
        _engine(root)
        _file(root / "venv" / PY, runnable=True)
    _weights(second, "qwen", monkeypatch)
    bad = first / missing
    if missing == "qwen":
        bad = first / "models" / next(iter(FILES["qwen"]))
    real_stat = Path.stat

    def stat(path, *args, **kw):
        if path == bad:
            raise PermissionError("unavailable drive")
        return real_stat(path, *args, **kw)

    monkeypatch.setattr(Path, "stat", stat)
    plan = Plan(options, install.resolve(options.modules))
    assert not plan.jobs and not plan.downloads
    assert plan.sections["comfyui"]["workdir"] == str(
        first if missing == "qwen" else second
    )
    assert plan.sections["imagegen"]["roots"][0] == str(second / "models")
