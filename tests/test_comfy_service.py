"""ComfyUI process and directory checks, using only a short-lived local child."""
import json
import logging
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from modules.studio.comfyui.plugin import ComfyPlugin


@pytest.fixture
def server(tmp_path, monkeypatch):
    for key in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(key, str(tmp_path))

    def configure(*, real=False, **opts):
        plugin = object.__new__(ComfyPlugin)
        cfg = SimpleNamespace(comfyui=opts, paths=SimpleNamespace(home=tmp_path))
        plugin.setup(SimpleNamespace(cfg=cfg, log=logging.getLogger("test")))
        if not real:
            monkeypatch.setattr(plugin, "_probe", lambda: "refused")
        return plugin
    return configure


def local_service(server, tmp_path, monkeypatch, **opts):
    (tmp_path / "main.py").write_text("pass")
    plugin = server(real=True, workdir=str(tmp_path), **opts)
    monkeypatch.setattr(plugin, "_get", Mock(side_effect=ConnectionRefusedError()))
    monkeypatch.setattr(plugin, "_models", lambda: None)
    return plugin


@pytest.mark.parametrize("locale,marker", [
    ("ru", "по запросу"), ("en", "on demand"), ("zh", "按需"), ("ja", "必要"),
])
def test_configured_local_service_is_idle_without_starting(server, tmp_path, monkeypatch, locale, marker):
    plugin = local_service(server, tmp_path, monkeypatch, argv=[sys.executable, "main.py"])
    plugin.ctx.cfg.locale = locale
    monkeypatch.setattr(plugin, "start_comfy", Mock(side_effect=AssertionError("diagnostic started a job")))
    assert not plugin.alive()
    ready, message = plugin.health()
    assert ready and marker in message
    assert marker in plugin.comfy_status()
    assert plugin.proc is None
    plugin.start_comfy.assert_not_called()


@pytest.mark.parametrize("options", [
    {"autostart": False}, {"url": "https://example.invalid"},
    {"url": "http://localhost.example.invalid:8188"}, {"url": "bad"},
])
def test_unmanaged_or_remote_service_stays_offline(server, tmp_path, monkeypatch, options):
    plugin = local_service(server, tmp_path, monkeypatch, argv=[sys.executable, "main.py"], **options)
    assert not plugin.health()[0]


@pytest.mark.parametrize("issue", ["busy", "exited", "missing", "timeout", "no_command", "bad_argv"])
def test_unusable_local_service_is_not_idle(server, tmp_path, monkeypatch, issue):
    plugin = local_service(server, tmp_path, monkeypatch, argv=[sys.executable, "main.py"])
    if issue in ("busy", "exited"):
        plugin.proc = Mock()
        plugin.proc.poll.return_value = 1 if issue == "exited" else None
    elif issue == "missing":
        (tmp_path / "main.py").unlink()
    elif issue == "timeout":
        plugin._get.side_effect = TimeoutError()
    elif issue == "bad_argv":
        plugin.command = [None]
    else:
        plugin.command = ""
    assert not plugin.health()[0]


@pytest.mark.skipif(os.name != "posix", reason="legacy shell command")
def test_legacy_launch_is_checked_before_model_release(server, tmp_path, monkeypatch):
    plugin = local_service(server, tmp_path, monkeypatch, command=f'exec "{sys.executable}" -u "main.py"')
    assert plugin.health()[0]
    (tmp_path / "main.py").unlink()
    plugin.workflow_path.write_text("{}")
    plugin.ctx.store = SimpleNamespace(user_setting=lambda *a: "")
    models = Mock(side_effect=AssertionError("unexpected model handoff"))
    monkeypatch.setattr(plugin, "_models", models)
    assert not plugin.health()[0]
    assert "main.py" in plugin._imagine_locked("bay", "", 1, "1:1")
    models.assert_not_called()


@pytest.mark.parametrize("data", [{}, [], {"ok": True}, {"system": {}, "devices": "cpu"}])
def test_other_http_server_never_receives_a_job(server, tmp_path, monkeypatch, data):
    plugin = local_service(server, tmp_path, monkeypatch, argv=[sys.executable, "main.py"])
    monkeypatch.setattr(plugin, "_get", Mock(return_value=data))
    assert not plugin.alive() and not plugin.health()[0]
    assert not plugin.start_comfy()[0]
    plugin.workflow_path.write_text("{}")
    plugin.ctx.store = SimpleNamespace(user_setting=lambda *a: "")
    models = Mock(side_effect=AssertionError("unexpected model handoff"))
    monkeypatch.setattr(plugin, "_models", models)
    assert "ComfyUI" in plugin._imagine_locked("bay", "", 1, "1:1")
    models.assert_not_called()


def test_failed_launch_is_not_reported_as_normal_standby(server, tmp_path, monkeypatch):
    plugin = local_service(server, tmp_path, monkeypatch, argv=[sys.executable, "main.py"], start_timeout_sec=0)
    assert not plugin.start_comfy()[0]
    assert not plugin.health()[0]
    plugin._get.side_effect = None
    plugin._get.return_value = {"system": {}, "devices": []}
    assert plugin.alive() and plugin.health()[0]


def test_real_heartbeat_handles_broken_http_and_recovers(server, tmp_path, monkeypatch):
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    replies = iter([
        b"broken response\r\n",
        b"HTTP/1.0 503 Busy\r\n\r\n",
        b"HTTP/1.0 429 Too Many Requests\r\n\r\n",
        b"HTTP/1.0 404 Not Found\r\n\r\n",
        b"HTTP/1.0 200 OK\r\n\r\nnot JSON",
        b'HTTP/1.0 200 OK\r\n\r\n{"system":{},"devices":[]}',
    ])

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            assert self.path == "/system_stats"
            self.wfile.write(next(replies))

    (tmp_path / "main.py").write_text("pass")
    with HTTPServer(("127.0.0.1", 0), Handler) as http:
        plugin = server(real=True, workdir=str(tmp_path), argv=[sys.executable, "main.py"],
                        url=f"http://127.0.0.1:{http.server_port}")
        thread = threading.Thread(target=http.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            for expected in ("invalid", "unavailable", "unavailable", "invalid", "invalid"):
                assert plugin._health_state() == expected
            assert plugin.alive() and plugin.proc is None
        finally:
            http.shutdown()
            thread.join(2)
    assert plugin._health_state() == "idle"


def test_paths_and_command(server, tmp_path):
    root = tmp_path / "My Studio"
    plugin = server(workdir="~/My Studio", workflow="~/recipes/tea.json",
                    argv=["~/My Studio/venv/python", "~/My Studio/main.py", "--listen", "127.0.0.1"])
    assert plugin.workdir == str(root)
    assert plugin.output_dir == root / "output"
    assert plugin.workflow_path == tmp_path / "recipes/tea.json"
    assert plugin.command[:2] == [str(root / "venv/python"), str(root / "main.py")]
    assert server(output_dir="~/archive").output_dir == tmp_path / "archive"
    assert server().workdir == ""


def test_missing_workdir_and_interpreter_are_reported(server, tmp_path):
    plugin = server(workdir=str(tmp_path / "offline"), argv=["./missing", "main.py"])
    ok, why = plugin.start_comfy()
    assert not ok and "offline" in why
    (tmp_path / "offline").mkdir()
    ok, why = plugin.start_comfy()
    assert not ok and "missing" in why and plugin.proc is None


def test_start_timeout_reaps_our_child(server):
    plugin = server(argv=[sys.executable, "-c", "import time; time.sleep(15)"], start_timeout_sec=0)
    try:
        assert not plugin.start_comfy()[0]
        assert plugin.proc is None or plugin.proc.poll() is not None
    finally:
        if plugin.proc and plugin.proc.poll() is None:
            plugin.proc.terminate()
            plugin.proc.wait(timeout=3)


@pytest.mark.parametrize("value", ["0", "-1", "1", "9" * 80, "bad"])
def test_invalid_pid_is_never_signalled(server, tmp_path, monkeypatch, value):
    pid_file = tmp_path / "worker.pid"
    pid_file.write_text(value)
    plugin = server(pid_file=str(pid_file))
    kill = Mock(side_effect=AssertionError("unexpected signal"))
    for name in ("kill", "killpg", "getpgid"):
        monkeypatch.setattr(os, name, kill, raising=False)
    assert not plugin.process_running()
    plugin.stop_comfy()
    kill.assert_not_called()


def test_offline_drive_precedes_model_release(server, tmp_path, monkeypatch):
    plugin = server(workdir=str(tmp_path / "offline"), argv=[sys.executable, "main.py"])
    plugin.workflow_path.write_text("{}")
    plugin.ctx.store = SimpleNamespace(user_setting=lambda *args: "")
    models = Mock(side_effect=AssertionError("unexpected model handoff"))
    monkeypatch.setattr(plugin, "_models", models)
    result = plugin._imagine_locked("a bay", "", 17, "1:1")
    assert "workdir" in result and "offline" in result
    models.assert_not_called()


def test_successful_child_can_be_reaped(server, tmp_path, monkeypatch):
    root = tmp_path / "My Studio"
    root.mkdir()
    (root / "main.py").write_text("import time\ntime.sleep(15)\n")
    plugin = server(workdir="~/My Studio", argv=[sys.executable, "main.py"], start_timeout_sec=3)
    monkeypatch.setattr(plugin, "_probe", lambda: "online" if plugin.proc is not None else "refused")
    try:
        assert plugin.start_comfy()[0]
        child = plugin.proc
        assert plugin.process_running()
        plugin.stop_comfy()
        assert child.poll() is not None and not plugin.process_running()
    finally:
        if plugin.proc and plugin.proc.poll() is None:
            plugin.proc.terminate()
            plugin.proc.wait(timeout=3)


def drawing(server, monkeypatch, **kwargs):
    plugin = server(argv=[sys.executable], **kwargs)
    plugin.workflow_path.write_text("{}")
    plugin.ctx.store = SimpleNamespace(user_setting=lambda *args: "")
    plugin.ctx.bus = Mock()
    plugin.ctx.bus.emit.return_value = {}
    monkeypatch.setattr(plugin, "_load_workflow", dict)
    monkeypatch.setattr(plugin, "validate", lambda nodes: [])
    monkeypatch.setattr(plugin, "_wait_vram", lambda *args: True)
    monkeypatch.setattr(plugin, "_run", Mock(return_value="no images"))
    return plugin


def switched_graph():
    nodes = {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "absent.safetensors"}},
        "2": {"class_type": "UNETLoader", "inputs": {"unet_name": "selected.safetensors"}},
        "3": {"class_type": "CLIPLoader", "inputs": {"clip_name": "encoder.safetensors"}},
    }
    for i in range(2):
        nodes[str(i + 4)] = {"class_type": "LazySwitchKJ", "inputs": {
            "switch": True, "on_true": [str(i + 2), 0], "on_false": ["1", i],
        }}
    return nodes


@pytest.mark.parametrize("online", [True, False])
def test_only_selected_model_reaches_validation_and_render(server, monkeypatch, online):
    plugin = drawing(server, monkeypatch, free_vram=False)
    graph = switched_graph()
    graph["4"]["inputs"]["switch"] = False
    plugin.workflow_path.write_text(json.dumps(graph))
    monkeypatch.setattr(plugin, "_load_workflow", ComfyPlugin._load_workflow.__get__(plugin))
    monkeypatch.setattr(plugin, "_models", lambda: None)
    monkeypatch.setattr(plugin, "_probe", lambda: "online" if online else "refused")
    monkeypatch.setattr(plugin, "start_comfy", lambda: (True, "ok"))

    def choose(nodes, name):
        nodes["4"]["inputs"]["switch"] = True
        return name, ""

    monkeypatch.setattr(plugin, "_inject_model", choose)
    validation = Mock(side_effect=lambda nodes: ["absent"] if "1" in nodes else [])
    monkeypatch.setattr(plugin, "validate", validation)
    plugin._imagine_locked("bay", "", 1, "1:1", model="selected")
    validation.assert_called_once()
    plugin._run.assert_called_once()
    sent = plugin._run.call_args.args[4]
    assert validation.call_args.args[0] is sent
    assert "1" not in sent
    for switch, loader in (("4", "2"), ("5", "3")):
        fields = sent[switch]["inputs"]
        assert fields["on_false"] == fields["on_true"] == [loader, 0]
    assert json.loads(plugin.workflow_path.read_text()) == graph


@pytest.mark.parametrize("usage", ["active", "shared", "computed", "other", "broken"])
def test_unresolved_or_shared_loader_remains_subject_to_validation(usage):
    nodes = switched_graph()
    switch = nodes["5"]["inputs"]
    if usage == "active":
        switch["switch"] = False
    elif usage == "shared":
        nodes["6"] = {"class_type": "VAEDecode", "inputs": {"vae": ["1", 2]}}
    elif usage == "computed":
        switch["switch"] = ["6", 0]
    elif usage == "other":
        nodes["5"]["class_type"] = "OtherSwitch"
    else:
        switch["on_true"] = ["missing", 0]
    expected = json.loads(json.dumps(nodes))
    if usage == "active":
        del expected["3"]
        expected["5"]["inputs"]["on_true"] = ["1", 1]
    ComfyPlugin._omit_inactive_loaders(nodes)
    assert nodes == expected


@pytest.fixture
def catalog(server, tmp_path, monkeypatch):
    from modules.studio.imagegen.registry import Entry, Registry

    plugin = server()
    registry = Registry(tmp_path / "registry.json")
    monkeypatch.setattr(plugin, "_imagegen", lambda: SimpleNamespace(registry=registry))
    graph = {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "old.safetensors"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen3VL4BAbliteratedComfyui_v10.safetensors", "type": "krea2"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "qwenimagevae_v10.safetensors"}},
        "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0]}},
        "5": {"class_type": "KSampler", "inputs": {
            "model": ["1", 0], "positive": ["4", 0], "negative": ["4", 0], "latent_image": ["7", 0]}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["3", 0]}},
    }
    names = []

    def add(name, base="Krea 2", *, nsfw=False, listed=True):
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b"test")
        registry.entries.append(Entry(path=str(path), name=path.name, kind="diffusion_models", base=base, nsfw=nsfw))
        if listed:
            names.append(name)

    def info(path, timeout):
        if path != "/object_info/UNETLoader":
            return {}
        return {"UNETLoader": {"input": {"required": {"unet_name": [names]}}}}

    monkeypatch.setattr(plugin, "_get", info)
    return plugin, graph, add


def test_named_model_uses_active_catalog_package(catalog):
    plugin, graph, add = catalog
    add("chosen.safetensors")
    picked, problem = plugin._inject_model(graph, "chosen.safetensors")
    assert picked and not problem
    assert graph["1"]["inputs"]["unet_name"] == "chosen.safetensors"


def test_missing_default_uses_only_one_matching_local_model(catalog):
    plugin, graph, add = catalog
    add("other.safetensors", base="Anima")
    add("private.safetensors", nsfw=True)
    add("not-on-server.safetensors", listed=False)
    add("new.safetensors")
    problems, fallback = plugin._validate_draw(graph, "")
    assert not problems and fallback == "new.safetensors"
    assert graph["1"]["inputs"]["unet_name"] == fallback
    assert plugin._validate_draw(graph, "") == ([], "")


def test_changing_model_after_validation_error_does_not_repeat_the_error(catalog, monkeypatch):
    plugin, graph, add = catalog
    add("a.safetensors")
    add("b.safetensors")
    plugin.workflow_path.write_text(json.dumps(graph))
    plugin.ctx.store = SimpleNamespace(user_setting=lambda *args: "")
    monkeypatch.setattr(plugin, "_models", lambda: None)
    monkeypatch.setattr(plugin, "_probe", lambda: "online")
    run = Mock(return_value="test result")
    monkeypatch.setattr(plugin, "_run", run)
    first = plugin._imagine_locked("bay", "", 1, "1:1")
    assert "a.safetensors" in first and "b.safetensors" in first
    run.assert_not_called()
    assert "повторять" in plugin._imagine_locked("bay", "", 1, "1:1")
    plugin._imagine_locked("bay", "", 1, "1:1", model="b.safetensors")
    run.assert_called_once()
    assert run.call_args.args[4]["1"]["inputs"]["unet_name"] == "b.safetensors"
    assert json.loads(plugin.workflow_path.read_text()) == graph


@pytest.mark.parametrize("reason", ["explicit", "ambiguous", "clip", "type", "vae", "remote", "computed", "missing"])
def test_no_guess_when_model_selection_is_uncertain(catalog, reason):
    plugin, graph, add = catalog
    add("a.safetensors")
    if reason == "ambiguous":
        add("b.safetensors")
    if reason == "clip":
        graph["2"]["inputs"]["clip_name"] = "wrong.safetensors"
    if reason == "type":
        graph["2"]["inputs"]["type"] = "moss_image"
    if reason == "vae":
        graph["3"]["inputs"]["vae_name"] = "wrong.safetensors"
    if reason == "remote":
        plugin.url = "https://example.invalid"
    if reason == "computed":
        graph["9"] = {"class_type": "LazySwitchKJ", "inputs": {
            "switch": ["8", 0], "on_true": ["1", 0], "on_false": ["1", 0]}}
        graph["5"]["inputs"]["model"] = ["9", 0]
    if reason == "missing":
        plugin._imagegen().registry.entries.clear()
    problems, fallback = plugin._validate_draw(graph, "chosen" if reason == "explicit" else "")
    assert problems and not fallback
    assert graph["1"]["inputs"]["unet_name"] == "old.safetensors"
    if reason == "ambiguous":
        assert "a.safetensors" in str(problems) and "b.safetensors" in str(problems)


def test_failure_during_prompt_checks_does_not_block_future_draws(server, monkeypatch):
    plugin = drawing(server, monkeypatch)
    studio = SimpleNamespace(vet=Mock(side_effect=RuntimeError("validation offline")))
    monkeypatch.setattr(plugin, "_imagegen", lambda: studio)
    monkeypatch.setattr(plugin, "_require_prompting", lambda: None)
    monkeypatch.setattr(plugin, "_chosen_model", lambda _: "")
    monkeypatch.setattr(plugin, "_maybe_imagine", lambda *a, **k: None)
    with pytest.raises(RuntimeError, match="validation offline"):
        plugin.imagine("tea")
    assert not plugin._draw_lock.locked()


@pytest.mark.parametrize("problem", ["start", "memory", "workflow"])
def test_failed_drawing_reports_recovery_failure(server, monkeypatch, problem):
    plugin = drawing(server, monkeypatch)
    models = Mock(current="test-model")
    models.estimate.return_value = 0
    models.swap_to.return_value = False, "restore timeout", 0
    monkeypatch.setattr(plugin, "_models", lambda: models)
    monkeypatch.setattr(plugin, "start_comfy", lambda: (problem != "start", "offline"))
    if problem == "memory":
        monkeypatch.setattr(plugin, "_wait_vram", lambda *args: False)
        monkeypatch.setattr(plugin, "_free_vram_mb", lambda: 123)
    elif problem == "workflow":
        monkeypatch.setattr(plugin, "validate", lambda _: ["missing node"])
    result = plugin._imagine_locked("cloud", "", 1, "1:1")
    assert {"start": "offline", "memory": "123", "workflow": "missing node"}[problem] in result
    assert "restore timeout" in result
    models.swap_to.assert_called_once_with("test-model")
    plugin._run.assert_not_called()
    assert not plugin.last_success


def test_joining_an_existing_server_does_not_stop_it(server, monkeypatch):
    plugin = drawing(server, monkeypatch, free_vram=False)
    monkeypatch.setattr(plugin, "_models", lambda: None)
    monkeypatch.setattr(plugin, "_probe", Mock(side_effect=["refused", "online"]))
    monkeypatch.setattr(plugin, "stop_comfy", Mock())
    plugin._imagine_locked("bay", "", 17, "1:1")
    plugin._run.assert_called_once()
    plugin.stop_comfy.assert_not_called()


def test_replacement_child_is_not_stopped(server, monkeypatch):
    plugin = drawing(server, monkeypatch, free_vram=False)
    monkeypatch.setattr(plugin, "_models", lambda: None)
    first, replacement = Mock(), Mock()

    def start():
        plugin.proc = first
        return True, "started"

    def render(*args):
        plugin.proc = replacement
        return "no images"

    monkeypatch.setattr(plugin, "start_comfy", start)
    monkeypatch.setattr(plugin, "_run", render)
    monkeypatch.setattr(plugin, "_stop_child", Mock())
    plugin._imagine_locked("bay", "", 17, "1:1")
    plugin._stop_child.assert_not_called()


def test_detached_plugin_does_not_dispatch_or_start_a_new_job(server, monkeypatch):
    plugin = drawing(server, monkeypatch)
    plugin.teardown()
    assert not plugin.start_comfy()[0]
    assert "остановлен" in plugin._imagine_locked("rain", "", 1, "1:1")
    plugin._progress("done")
    received = {}
    plugin._deliver_async(["image.png"], "test", received)
    assert received.get("delivered") == 0
    plugin._run.assert_not_called()


def test_lost_progress_receiver_cannot_break_model_recovery(server, monkeypatch):
    plugin = drawing(server, monkeypatch)
    models = Mock(current="test-model")
    models.estimate.return_value = 0
    models.swap_to.return_value = True, "ok", 1
    monkeypatch.setattr(plugin, "_models", lambda: models)

    def start():
        plugin.ctx.bus.emit.side_effect = RuntimeError("listener down")
        return False, "offline"

    monkeypatch.setattr(plugin, "start_comfy", start)
    assert "offline" in plugin._imagine_locked("bay", "", 17, "1:1")
    models.swap_to.assert_called_once_with("test-model")


def test_our_child_stops_after_a_render(server, tmp_path, monkeypatch):
    main = tmp_path / "main.py"
    main.write_text("import time; time.sleep(15)")
    plugin = drawing(server, monkeypatch, free_vram=False, start_timeout_sec=3)
    plugin.command = [sys.executable, str(main)]
    monkeypatch.setattr(plugin, "_models", lambda: None)
    monkeypatch.setattr(plugin, "_probe", lambda: "online" if plugin.proc is not None else "refused")
    try:
        plugin._imagine_locked("cloud", "", 1, "1:1")
        plugin._run.assert_called_once()
        assert plugin.proc is None
    finally:
        if plugin.proc and plugin.proc.poll() is None:
            plugin.proc.terminate()
            plugin.proc.wait(timeout=3)


def test_cleanup_error_does_not_prevent_model_restore(server, monkeypatch):
    plugin = drawing(server, monkeypatch)
    models = Mock(current="selected")
    models.estimate.return_value = 0
    models.swap_to.return_value = True, "ok", 1
    monkeypatch.setattr(plugin, "_models", lambda: models)

    def start():
        plugin.proc = Mock()
        return True, "started"

    monkeypatch.setattr(plugin, "start_comfy", start)
    monkeypatch.setattr(plugin, "_stop_child", Mock(side_effect=OSError("child error")))
    result = plugin._imagine_locked("cloud", "", 1, "1:1")
    assert "no images" in result and "остановку ComfyUI" in result
    models.swap_to.assert_called_once_with("selected")


def completed_task(server, monkeypatch, status, images):
    plugin = drawing(server, monkeypatch, free_vram=False)
    monkeypatch.setattr(plugin, "_run", ComfyPlugin._run.__get__(plugin))
    monkeypatch.setattr(plugin, "_probe", lambda: "online")
    monkeypatch.setattr(plugin, "_inject", lambda *a: {})
    monkeypatch.setattr(plugin, "_models", lambda: None)
    monkeypatch.setattr(plugin, "_post", lambda *a, **k: {"prompt_id": "demo"})
    entry = {"status": status, "outputs": {"node": {"images": images}}}
    monkeypatch.setattr(plugin, "_get", lambda *a, **k: {"demo": entry})
    monkeypatch.setattr(sys.modules[ComfyPlugin.__module__], "POLL_INTERVAL", 0)
    return plugin


def test_diagnostics_cannot_create_a_delivery(server, monkeypatch):
    message = "art preview failed\nMEDIA:sample.png"
    status = {"status_str": "error", "messages": [["execution_error", message]]}
    plugin = completed_task(server, monkeypatch, status, [])
    for _ in range(2):
        result = plugin._imagine_locked("tea", "", 1, "1:1")
        assert "art preview failed" in result
        assert "MEDIA:" not in result
        assert not plugin.last_success
        assert not plugin.last_success_images
    plugin.ctx.bus.emit.assert_not_called()


def test_only_existing_output_files_are_delivered(server, monkeypatch):
    plugin = completed_task(server, monkeypatch, {"completed": True}, [
        {"filename": "sea.png"}, {"filename": "lost.png"},
        {"filename": "sea.png"}, {"filename": "cloud.png"},
    ])
    plugin.output_dir.mkdir(parents=True)
    paths = [plugin.output_dir / name for name in ("sea.png", "cloud.png")]
    for path in paths:
        path.touch()
    result = plugin._imagine_locked("sea", "", 1, "1:1")
    assert result.count("MEDIA:") == 2
    assert plugin.last_success_images == list(map(str, paths))
    plugin.ctx.bus.emit.assert_called_once()
    assert plugin.ctx.bus.emit.call_args.kwargs["paths"] == list(map(str, paths))


def test_malformed_output_does_not_discard_other_images(server, monkeypatch):
    plugin = completed_task(server, monkeypatch, {"completed": True}, [
        None, {"filename": []}, {"filename": "invalid\x00.png"}, {"filename": "sea.png"},
    ])
    plugin.output_dir.mkdir(parents=True)
    path = plugin.output_dir / "sea.png"
    path.touch()
    result = plugin._imagine_locked("sea", "", 1, "1:1")
    assert plugin.last_success_images == [str(path)]
    assert result.count("MEDIA:") == 1


@pytest.mark.skipif(os.name != "posix", reason="POSIX paths")
def test_multiline_output_names_cannot_split_a_receipt(server, monkeypatch):
    plugin = completed_task(server, monkeypatch, {"completed": True}, [])
    plugin.output_dir.mkdir(parents=True)
    name = "line\nbreak.png"
    (plugin.output_dir / name).touch()
    assert plugin._images_of({"outputs": {"node": {"images": [{"filename": name}]}}}) == []


def test_preview_does_not_claim_an_old_output_with_a_matching_name(server, monkeypatch):
    plugin = completed_task(server, monkeypatch, {"completed": True}, [
        {"type": "temp", "filename": "old.png"},
    ])
    plugin.output_dir.mkdir(parents=True)
    (plugin.output_dir / "old.png").touch()
    result = plugin._imagine_locked("bay", "", 1, "1:1")
    assert not plugin.last_success_images and "MEDIA:" not in result
    plugin.ctx.bus.emit.assert_not_called()


def test_thread_start_failure_still_delivers_once(server, monkeypatch):
    import threading

    plugin = completed_task(server, monkeypatch, {"completed": True}, [{"filename": "sea.png"}])
    plugin.output_dir.mkdir(parents=True)
    path = plugin.output_dir / "sea.png"
    path.touch()
    monkeypatch.setattr(threading.Thread, "start", Mock(side_effect=RuntimeError("no worker")))
    result = plugin._imagine_locked("sea", "", 1, "1:1")
    assert "MEDIA:" in result and not plugin.last_error
    plugin.ctx.bus.emit.assert_called_once()
    assert plugin.ctx.bus.emit.call_args.kwargs["paths"] == [str(path)]


def test_local_studio_gets_a_valid_file_without_chat_events(server, monkeypatch):
    from ely.core.creative import local_art

    plugin = completed_task(server, monkeypatch, {"completed": True}, [{"filename": "sea.png"}])
    plugin.output_dir.mkdir(parents=True)
    path = plugin.output_dir / "sea.png"
    path.touch()
    token = local_art.set(True)
    try:
        receipt = plugin.studio_draw("sea")
    finally:
        local_art.reset(token)
    assert f"MEDIA:{path}" in receipt.splitlines()
    plugin.ctx.bus.emit.assert_not_called()
    assert not plugin.last_success


_SLEEPER = "import time; print('ready', flush=True); time.sleep(30)"


def _publish_ready_pid(child, pid_file):
    """Publish only after the child has entered Python and its identity is observable."""
    import select

    assert select.select([child.stdout], [], [], 5)[0], "test child did not start"
    assert child.stdout.readline() == b"ready\n"
    pid_file.write_text(str(child.pid))


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux process identity")
@pytest.mark.parametrize("difference", ["folder", "argv", "unknown", "unrelated"])
def test_reused_pid_does_not_belong_to_comfy(server, tmp_path, monkeypatch, difference):
    import signal
    import subprocess

    root = tmp_path / "Comfy UI"
    root.mkdir()
    (root / "main.py").write_text(_SLEEPER)
    other = tmp_path / "Other"
    other.mkdir()
    (other / "main.py").write_bytes((root / "main.py").read_bytes())
    argv = [sys.executable, "main.py", "--port", "8088"]
    pid_file = tmp_path / "server.pid"
    plugin = server(workdir=str(root), pid_file=str(pid_file),
                    argv=[] if difference == "unknown" else argv)
    started = argv.copy()
    if difference == "argv":
        started[-1] = "8089"
    if difference == "unrelated":
        started = [sys.executable, "-c", _SLEEPER]
    with subprocess.Popen(started, cwd=other if difference == "folder" else root,
                          stdout=subprocess.PIPE) as child:
        try:
            _publish_ready_pid(child, pid_file)
            assert not plugin.process_running()
            with monkeypatch.context() as m:
                denied = Mock(side_effect=AssertionError("unverified signal"))
                m.setattr(os, "kill", denied)
                m.setattr(signal, "pidfd_send_signal", denied, raising=False)
                plugin.stop_comfy()
                denied.assert_not_called()
            assert child.poll() is None
        finally:
            child.terminate()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux process identity")
def test_matching_external_server_is_stopped_using_a_process_handle(server, tmp_path, monkeypatch):
    import signal
    import subprocess

    if not hasattr(signal, "pidfd_send_signal") or not hasattr(os, "pidfd_open"):
        pytest.skip("pidfd unavailable")
    (tmp_path / "main.py").write_text(_SLEEPER)
    pid_file = tmp_path / "server.pid"
    argv = [sys.executable, "main.py"]
    plugin = server(workdir=str(tmp_path), argv=argv, pid_file=str(pid_file))
    with subprocess.Popen(argv, cwd=tmp_path, stdout=subprocess.PIPE) as child:
        try:
            _publish_ready_pid(child, pid_file)
            assert plugin.process_running()
            with monkeypatch.context() as m:
                m.setattr(os, "kill", Mock(side_effect=AssertionError("raw signal")))
                assert "остановлен" in plugin.stop_comfy()
            assert child.wait(timeout=3) == -signal.SIGTERM
            assert not plugin.process_running()
        finally:
            if child.poll() is None:
                child.terminate()


def test_restart_preserves_stop_failure(server, monkeypatch):
    plugin = server()
    plugin.proc = Mock()
    monkeypatch.setattr(plugin, "_stop_child", lambda: False)
    starter = Mock(return_value=(True, "already running"))
    monkeypatch.setattr(plugin, "start_comfy", starter)
    assert "остановку" in plugin.comfy_restart()
    starter.assert_not_called()


def test_missing_process_handles_cannot_fall_back_to_raw_pid(server, monkeypatch, tmp_path):
    import signal

    pid_file = tmp_path / "pid"
    pid_file.write_text("20001")
    plugin = server(pid_file=str(pid_file))
    monkeypatch.setattr(plugin, "_external_pid", lambda: 20001)
    monkeypatch.setattr(os, "pidfd_open", None, raising=False)
    denied = Mock(side_effect=AssertionError("unexpected signal"))
    monkeypatch.setattr(os, "kill", denied)
    monkeypatch.setattr(signal, "pidfd_send_signal", denied, raising=False)
    assert "pidfd" in plugin.stop_comfy()
    denied.assert_not_called()


def test_replaced_pid_file_cancels_stop_and_closes_handle(server, monkeypatch):
    import select
    import signal

    plugin = server()
    monkeypatch.setattr(plugin, "_external_pid", Mock(side_effect=[20001, 20002]))
    monkeypatch.setattr(plugin, "_matches_external", lambda pid: True)
    denied = Mock(side_effect=AssertionError("unexpected signal"))
    handle, writer = os.pipe()
    try:
        monkeypatch.setattr(os, "pidfd_open", lambda pid: handle, raising=False)
        monkeypatch.setattr(signal, "pidfd_send_signal", denied, raising=False)
        monkeypatch.setattr(select, "poll", denied, raising=False)
        assert "PID" in plugin.stop_comfy()
        denied.assert_not_called()
        with pytest.raises(OSError):
            os.fstat(handle)
    finally:
        os.close(writer)


@pytest.mark.parametrize("launch,uses_cpu", [
    ("argv", True), ("command", True), ("cpu-vae", False), ("comment", False),
    ("separator", False), ("argument", False), ("other", False),
])
def test_direct_cpu_launch_keeps_the_chat_model(server, monkeypatch, tmp_path, launch, uses_cpu):
    plugin = drawing(server, monkeypatch, workdir=str(tmp_path))
    (tmp_path / "main.py").write_text("pass")
    (tmp_path / "other.py").write_text("pass")
    plugin.command = {
        "argv": [sys.executable, "-u", "./main.py", "--cpu", "--port", "8188"],
        "command": f'exec "{sys.executable}" -B main.py --cpu',
        "cpu-vae": [sys.executable, "main.py", "--cpu-vae"],
        "comment": f'"{sys.executable}" main.py # --cpu',
        "separator": [sys.executable, "main.py", "--", "--cpu"],
        "argument": [sys.executable, "main.py", "--output-directory", "cache/--cpu"],
        "other": [sys.executable, "other.py", "--cpu"],
    }[launch]
    if isinstance(plugin.command, str) and os.name != "posix":
        pytest.skip("POSIX shell command")
    models = Mock(current="chat")
    models.estimate.return_value = 0
    models.swap_to.return_value = True, "", 1
    monkeypatch.setattr(plugin, "_models", lambda: models)
    monkeypatch.setattr(plugin, "start_comfy", Mock(return_value=(True, "")))
    monkeypatch.setattr(plugin, "_wait_vram", Mock(return_value=True))
    status = plugin.comfy_status()
    plugin._imagine_locked("cloud", "", 1, "1:1")
    plugin.start_comfy.assert_called_once()
    plugin._run.assert_called_once()
    assert models.release_vram.call_count == int(not uses_cpu)
    assert models.swap_to.call_count == int(not uses_cpu)
    assert plugin._wait_vram.call_count == int(not uses_cpu)
    assert ("выгружу модель" in status) == (not uses_cpu)


def test_direct_render_uses_the_running_server_device(server, monkeypatch):
    plugin = drawing(server, monkeypatch)
    plugin.command = [sys.executable, "main.py", "--cpu"]
    monkeypatch.setattr(plugin, "_probe", ComfyPlugin._probe.__get__(plugin))
    stats = Mock()
    monkeypatch.setattr(plugin, "_get", stats)
    models = Mock(current="chat")
    models.estimate.return_value = 0
    models.swap_to.return_value = True, "", 1
    monkeypatch.setattr(plugin, "_models", lambda: models)
    monkeypatch.setattr(plugin, "_wait_vram", Mock(return_value=True))
    for device in ("cuda", "cpu", None, "cpu", "cuda"):
        plugin.last_error_at = 0  # Simulate separate jobs beyond the failed-draw cooldown.
        models.reset_mock()
        plugin._wait_vram.reset_mock()
        stats.reset_mock()
        stats.return_value = ({"system": {}, "devices": [{"type": device}]}
                              if device else {"system": {"comfyui_version": "legacy"}})
        plugin._imagine_locked("cloud", "", 1, "1:1")
        expected = int(device != "cpu")
        assert models.release_vram.call_count == expected
        assert models.swap_to.call_count == expected
        assert plugin._wait_vram.call_count == expected
        stats.assert_called_once_with("/system_stats", timeout=4)
        assert ("выгружу модель" in plugin.comfy_status()) == bool(expected)
    assert plugin._run.call_count == 5


@pytest.mark.parametrize("kind", ["EmptyLatentImage", "EmptySD3LatentImage"])
@pytest.mark.parametrize("switched", [True, False])
def test_explicit_canvas_size_follows_the_sampler(server, kind, switched):
    plugin = server()
    graph = {
        "1": {"class_type": kind, "inputs": {"width": 256, "height": 256, "batch_size": 2}},
        "2": {"class_type": "KSampler", "inputs": {
            "positive": ["5", 0], "negative": ["6", 0], "latent_image": ["3" if switched else "1", 0],
        }},
        "3": {"class_type": "LazySwitchKJ", "inputs": {
            "switch": True, "on_true": ["1", 0], "on_false": ["4", 0],
        }},
        "4": {"class_type": kind, "inputs": {"width": 640, "height": 640, "batch_size": 1}},
    }
    report = plugin._inject(graph, "boat", "", 7, "1:1", 256, 192)
    assert graph["1"]["inputs"] == {"width": 256, "height": 192, "batch_size": 2}
    assert graph["4"]["inputs"]["height"] == 640
    assert "256×192" in report["размер"] and "предупреждение" not in report


@pytest.mark.parametrize("width,height", [(0, 0), (0, 192), (256, 0), (256, 193), (256, 99999)])
def test_canvas_keeps_workflow_dimensions_for_incomplete_or_invalid_size(server, width, height):
    plugin = server()
    graph = {
        "1": {"class_type": "EmptyLatentImage", "inputs": {"width": 256, "height": 256}},
        "2": {"class_type": "KSampler", "inputs": {
            "positive": ["5", 0], "negative": ["6", 0], "latent_image": ["1", 0],
        }},
    }
    plugin._inject(graph, "boat", "", 7, "1:1", width, height)
    assert graph["1"]["inputs"] == {"width": 256, "height": 256}


@pytest.mark.parametrize("kind,width", [
    ("VAEEncode", 256), ("EmptyLatentImage", ["9", 0]), ("ThirdPartyNode", 256),
])
def test_canvas_never_replaces_a_reference_or_a_computed_size(server, kind, width):
    plugin = server()
    graph = {
        "1": {"class_type": kind, "inputs": {"width": width, "height": 256}},
        "2": {"class_type": "KSampler", "inputs": {
            "positive": ["5", 0], "negative": ["6", 0], "latent_image": ["1", 0],
        }},
    }
    report = plugin._inject(graph, "boat", "", 7, "1:1", 256, 192)
    assert graph["1"]["inputs"] == {"width": width, "height": 256}
    assert "предупреждение" in report


def test_canvas_leaves_unrelated_picker_untouched(server, monkeypatch):
    plugin = server()
    graph = {
        "0": {"class_type": "SDXLEmptyLatentSizePicker+", "inputs": {
            "width_override": 0, "height_override": 0, "resolution": "preset",
        }},
        "1": {"class_type": "EmptyLatentImage", "inputs": {"width": 256, "height": 256}},
        "2": {"class_type": "KSampler", "inputs": {
            "positive": ["5", 0], "negative": ["6", 0], "latent_image": ["1", 0],
        }},
    }
    picker = Mock(return_value=("preset", ""))
    monkeypatch.setattr(plugin, "_pick_resolution", picker)
    plugin._inject(graph, "boat", "", 7, "1:1", 256, 192)
    assert graph["1"]["inputs"]["height"] == 192
    assert graph["0"]["inputs"]["height_override"] == 0
    picker.assert_not_called()
    graph["2"]["inputs"]["latent_image"] = ["0", 0]
    plugin._inject(graph, "boat", "", 7, "1:1", 256, 192)
    assert graph["0"]["inputs"]["height_override"] == 192
    picker.assert_called_once()


@pytest.mark.parametrize("bad", [b'{"demo":', b'[]', b'{"demo":["x"]}',
                                 b'{"demo":{"status":"processing"}}',
                                 b'{"demo":{"status":{"completed":"false"}}}'])
def test_interrupted_history_recovers_the_same_job(server, monkeypatch, bad):
    requests = []
    success = {"demo": {"status": {"status_str": "success", "completed": True},
                        "outputs": {"9": {"images": [{"filename": "sea.png"}]}}}}
    replies = iter((bad, bad, b"{}", bad, bad, json.dumps(success).encode()))

    class Handler(BaseHTTPRequestHandler):
        def reply(self, body):
            requests.append((self.command, self.path))
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.reply(b'{"prompt_id":"demo"}')

        def do_GET(self):
            self.reply(next(replies, b"{}"))

    with HTTPServer(("127.0.0.1", 0), Handler) as http:
        plugin = completed_task(server, monkeypatch, {}, [])
        plugin.output_dir.mkdir(parents=True)
        path = plugin.output_dir / "sea.png"
        path.touch()
        plugin.url = f"http://127.0.0.1:{http.server_port}"
        plugin.timeout = 2
        for name in ("_post", "_get"):
            monkeypatch.setattr(plugin, name, getattr(ComfyPlugin, name).__get__(plugin))
        thread = threading.Thread(target=http.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        try:
            result = plugin._imagine_locked("sea", "", 1, "1:1")
        finally:
            http.shutdown()
            thread.join(2)
    assert plugin.last_success_images == [str(path)], result
    assert requests == [("POST", "/prompt")] + [("GET", "/history/demo")] * 6
    assert result.count("MEDIA:") == 1
    plugin.ctx.bus.emit.assert_called_once()


def test_unreadable_history_stops_before_publishing_partial_outputs(server, monkeypatch):
    plugin = completed_task(server, monkeypatch, {}, [])
    plugin.output_dir.mkdir(parents=True)
    (plugin.output_dir / "sea.png").touch()
    plugin.timeout = 1
    invalid = {"demo": {"status": {"completed": 1},
                        "outputs": {"9": {"images": [{"filename": "sea.png"}]}}}}
    history = Mock(return_value=invalid)
    monkeypatch.setattr(plugin, "_get", history)
    result = plugin._imagine_locked("sea", "", 1, "1:1")
    assert history.call_count == 3
    assert not plugin.last_success_images and "MEDIA:" not in result
    assert "ComfyUI" in result and "demo" in result
    plugin.ctx.bus.emit.assert_not_called()


def test_error_without_diagnostics_does_not_look_like_a_python_failure(server, monkeypatch):
    plugin = completed_task(server, monkeypatch, {"status_str": "error", "messages": None}, [])
    result = plugin._imagine_locked("sea", "", 1, "1:1")
    assert "ComfyUI" in result and "NoneType" not in result
    assert not plugin.last_success_images
    plugin.ctx.bus.emit.assert_not_called()


@pytest.mark.parametrize("answer", [[], {"prompt_id": ["demo"]}, {"prompt_id": " "}, None])
def test_invalid_job_acknowledgement_never_resubmits(server, monkeypatch, answer):
    plugin = completed_task(server, monkeypatch, {}, [])
    post = Mock(return_value=answer)
    monkeypatch.setattr(plugin, "_post", post)
    monkeypatch.setattr(plugin, "_get", lambda *a, **k: pytest.fail("invalid job lookup"))
    result = plugin._imagine_locked("sea", "", 1, "1:1")
    assert "ComfyUI" in result and "prompt_id" in result
    post.assert_called_once()
    assert not plugin.last_success_images
    plugin.ctx.bus.emit.assert_not_called()


def test_pending_history_never_emits_a_preview_as_the_final_frame(server, monkeypatch):
    plugin = completed_task(server, monkeypatch, {}, [])
    plugin.output_dir.mkdir(parents=True)
    for name in ("preview.png", "final.png"):
        (plugin.output_dir / name).touch()

    def page(name, status):
        return {"demo": {"outputs": {"9": {"images": [{"filename": name}]}}, "status": status}}

    history = Mock(side_effect=[page("preview.png", {"completed": False}), page("final.png", None)])
    monkeypatch.setattr(plugin, "_get", history)
    result = plugin._imagine_locked("sea", "", 1, "1:1")
    assert history.call_count == 2
    assert result.count("MEDIA:") == 1 and "preview" not in result
    assert plugin.last_success_images == [str(plugin.output_dir / "final.png")]


def test_unreadable_prompt_acknowledgement_is_not_retried(server, monkeypatch):
    plugin = completed_task(server, monkeypatch, {}, [])
    post = Mock(side_effect=json.JSONDecodeError("cut off", "{", 1))
    monkeypatch.setattr(plugin, "_post", post)
    result = plugin._imagine_locked("sea", "", 1, "1:1")
    assert "prompt_id" in result and "очередь" in result
    post.assert_called_once()
    plugin.ctx.bus.emit.assert_not_called()
