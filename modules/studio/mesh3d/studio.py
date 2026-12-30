"""Queue mesh jobs and keep model dependencies in a separate process."""

from __future__ import annotations

import json
import math
import os
import re
import secrets
import shutil
import struct
import subprocess
import sys
import threading
import time
from array import array
from pathlib import Path

from ely.core.heavy import heavy_job
from ely.studio.runtime import stop_worker

from .quality import controls

VIEWS = ("front", "left", "back", "right")


def options(data):
    seed = str(data.get("seed", "")).strip() or str(secrets.randbits(31))
    if (
        not seed.isascii()
        or not seed.isdecimal()
        or len(seed) > 10
        or int(seed) >= 2**32
    ):
        raise ValueError("Enter an integer seed from 0 to 4294967295")
    engine = data.get("engine", "pixal3d")
    if engine == "trellis":
        if "views" in data or "resolution" in data:
            raise ValueError("TRELLIS accepts only a prompt and seed")
        prompt = data.get("prompt")
        if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 1000:
            raise ValueError("Enter a description of up to 1000 characters")
        return {"engine": engine, "prompt": prompt.strip(), "seed": int(seed), **controls(data)}
    if engine != "pixal3d" or "prompt" in data:
        raise ValueError("Choose images for Pixal3D or text for TRELLIS")

    from PIL import Image

    views = data.get("views")
    if not isinstance(views, dict) or not views.get("front") or set(views) - set(VIEWS):
        raise ValueError("Add the front view first. Left, back and right are optional.")
    files = {}
    for name in VIEWS:
        if name not in views:
            continue
        path = Path(str(views[name]))
        if (
            not path.is_absolute()
            or path.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}
            or not path.is_file()
            or path.stat().st_size > 32 << 20
        ):
            raise ValueError("Choose a local PNG, JPEG or WebP up to 32 MiB")
        try:
            with Image.open(path, formats=["PNG", "JPEG", "WEBP"]) as image:
                if image.width * image.height > 24000000 or min(image.size) < 48:
                    raise ValueError(
                        "Each side must be at least 48 px. Maximum area is 24 MP."
                    )
                image.verify()
        except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
            raise ValueError(f"Cannot read the {name} view") from exc
        files[name] = str(path)
    size = data.get("resolution", 512)
    if size not in (512, 1024):
        raise ValueError("Choose a grid of 512 or 1024")
    return {"views": files, "seed": int(seed), "resolution": int(size), **controls(data)}


def _components(file, start, items, stride, width, code):
    """Read bounded chunks of little-endian values, excluding interleaved fields."""
    file.seek(start)
    while items:
        chunk = min(items, (1 << 20) // stride)
        size = chunk * stride if chunk < items else (chunk - 1) * stride + width
        block = file.read(size)
        if len(block) != size:
            raise ValueError("Incomplete GLB geometry")
        if stride != width:
            block = b"".join(block[p : p + width] for p in range(0, size, stride))
        values = array(code, block)
        if sys.byteorder != "little":
            values.byteswap()
        yield values
        items -= chunk


def _triangles(file, doc, size):
    base = file.tell()
    if len(doc["buffers"]) != 1 or "uri" in doc["buffers"][0]:
        raise ValueError("Expected a self-contained GLB")
    length = doc["buffers"][0]["byteLength"]
    if type(length) is not int or not 0 < length <= size:
        raise ValueError("Invalid GLB buffer size")
    for view in doc["bufferViews"]:
        pos, span = view.get("byteOffset", 0), view["byteLength"]
        if (
            view["buffer"] != 0
            or type(pos) is not int
            or type(span) is not int
            or pos < 0
            or span <= 0
            or pos + span > length
        ):
            raise ValueError("GLB buffer out of bounds")

    def accessor(index, kind, formats):
        if type(index) is not int or index < 0:
            raise ValueError("Invalid accessor")
        info = doc["accessors"][index]
        slot = info["bufferView"]
        if type(slot) is not int or slot < 0 or info["type"] != kind:
            raise ValueError("Invalid geometry accessor")
        view = doc["bufferViews"][slot]
        width, code = formats[info["componentType"]]
        stride = view.get("byteStride", width)
        offset, items = info.get("byteOffset", 0), info["count"]
        if (
            type(items) is not int
            or items <= 0
            or type(stride) is not int
            or not width <= stride <= 252
            or type(offset) is not int
            or offset < 0
            or offset + stride * (items - 1) + width > view["byteLength"]
        ):
            raise ValueError("Invalid accessor range")
        start = base + view.get("byteOffset", 0) + offset
        return items, _components(file, start, items, stride, width, code)

    count = 0
    checked = set()
    for mesh in doc["meshes"]:
        for p in mesh["primitives"]:
            positions = p["attributes"]["POSITION"]
            vertices, coords = accessor(positions, "VEC3", {5126: (12, "f")})
            indices, faces = accessor(
                p["indices"], "SCALAR", {5121: (1, "B"), 5123: (2, "H"), 5125: (4, "I")}
            )
            if vertices < 3 or indices % 3 or p.get("mode", 4) != 4:
                raise ValueError("Expected an indexed triangle mesh")
            if positions not in checked:
                for values in coords:
                    if not all(map(math.isfinite, values)):
                        raise ValueError("Non-finite vertex position")
                checked.add(positions)
            for values in faces:
                if max(values) >= vertices:
                    raise ValueError("Triangle references a missing vertex")
            count += indices // 3
    if not count:
        raise ValueError("Empty mesh")
    return count


def verify_glb(path):
    """Validate an indexed mesh before accepting it as a completed job."""
    try:
        with path.open("rb") as file:
            magic, version, size, length, kind = struct.unpack("<4sIIII", file.read(20))
            if (
                (magic, version, kind) != (b"glTF", 2, 0x4E4F534A)
                or length > 16 << 20
                or size != os.fstat(file.fileno()).st_size
            ):
                raise ValueError("Invalid GLB header")
            doc = json.loads(file.read(length), object_pairs_hook=_unique_fields)
            n, kind = struct.unpack("<II", file.read(8))
            if kind != 0x004E4942 or file.tell() + n != size or not n:
                raise ValueError("Invalid geometry buffer")
            return _triangles(file, doc, n)
    except (
        struct.error,
        AttributeError,
        IndexError,
        KeyError,
        TypeError,
        RecursionError,
        OverflowError,
        json.JSONDecodeError,
    ) as exc:
        raise ValueError("Invalid GLB file") from exc


def _unique_fields(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return data


def _receipt(path):
    if path.is_symlink():
        raise ValueError("Redirected mesh receipt")
    last = json.loads(
        path.read_text(encoding="utf-8"), object_pairs_hook=_unique_fields
    )
    if not isinstance(last, dict) or last.get("phase") != "done":
        raise ValueError("Invalid mesh receipt")
    uid = last["id"]
    if not isinstance(uid, str) or not re.fullmatch("[0-9a-f]{16}", uid):
        raise ValueError("Invalid job ID")
    seed = last.get("seed", 0)
    if type(seed) is not int or not 0 <= seed < 2**32:
        raise ValueError("Invalid mesh seed")
    seconds = last.get("seconds", 0)
    if type(seconds) not in (int, float) or not 0 <= seconds < math.inf:
        raise ValueError("Invalid mesh timing")
    size = last.get("resolution")
    if size is not None and (type(size) is not int or size <= 0):
        raise ValueError("Invalid mesh resolution")
    status = last.get("status", "")
    if not isinstance(status, str):
        raise ValueError("Invalid mesh status")
    status.encode("utf-8")
    return last


class Studio:
    def __init__(self, home, settings=None):
        self.home = Path(home)
        self.root = self.home / "mesh3d"
        settings = settings or {}
        self.engine = (
            Path(settings.get("pixal3d") or self.home / "engines/pixal3d")
            .expanduser()
            .absolute()
        )
        self.trellis = (
            Path(settings.get("trellis") or self.home / "engines/trellis-text")
            .expanduser()
            .absolute()
        )
        self.closed = False
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.thread = None
        self._verified = None
        self.state = self._empty_state()

    @staticmethod
    def _empty_state():
        return {
            "busy": False,
            "phase": "idle",
            "error": "",
            "result": "",
            "status": "Choose a generator",
        }

    @staticmethod
    def _stamp(path):
        meta = path.stat()
        return (
            path,
            meta.st_dev,
            meta.st_ino,
            meta.st_size,
            meta.st_mtime_ns,
            meta.st_ctime_ns,
        )

    def _restore(self):
        """Resolve paths in the active profile and reuse only an unchanged mesh."""
        self.state = self._empty_state()
        receipt = self.root / "latest.json"
        if receipt.is_file():
            try:
                last = _receipt(receipt)
                uid = last["id"]
                engine = {"pixal3d": "Pixal3D", "trellis": "TRELLIS"}[last["engine"]]
                output = self.root / "exports" / f"{engine}-{uid}.glb"
                base = self.root.resolve()
                if (
                    not output.is_file()
                    or output.resolve() != base / "exports" / output.name
                ):
                    raise ValueError("Missing mesh export")
                stamp = self._stamp(output)
                if self._verified is None or self._verified[0] != stamp:
                    count = verify_glb(output)
                    if stamp != self._stamp(output):
                        raise ValueError("Mesh changed during verification")
                    self._verified = stamp, count
                else:
                    count = self._verified[1]
                expected = last.get("triangles", count)
                if type(expected) is not int or expected != count:
                    raise ValueError("Mesh does not match its receipt")
                restored = {
                    name: last[name]
                    for name in (
                        "id",
                        "engine",
                        "phase",
                        "resolution",
                        "seconds",
                        "status",
                        "seed",
                    )
                    if name in last
                }
                preview = self.root / "jobs" / uid / "preview.png"
                if (
                    preview.is_file()
                    and preview.resolve() == base / "jobs" / uid / "preview.png"
                ):
                    restored["preview"] = str(preview)
                self.state.update(restored, result=str(output), triangles=count)
            except (OSError, ValueError, KeyError, TypeError, RuntimeError):
                self.state["error"] = "Could not restore the last result"

    def command(self, job):
        root = self.trellis if job.get("engine") == "trellis" else self.engine
        python = root / "runtime/bin/python"
        if python.is_file() and not os.access(python, os.X_OK):
            engine = "TRELLIS" if job.get("engine") == "trellis" else "Pixal3D"
            raise ValueError(f"{engine} interpreter is not executable: {python}")

        if job.get("engine") == "trellis":
            for file in (
                "runtime/bin/python",
                "inference/trellis/models/structured_latent_flow.py",
                "inference/trellis/representations/mesh/flexicubes/flexicubes.py",
                "weights/pipeline.json",
                "weights/clip/model.safetensors",
                *(
                    f"weights/ckpts/{name}.{ext}"
                    for name in (
                        "ss_flow_txt_dit_XL_16l8_fp16",
                        "slat_flow_txt_dit_XL_64l8p2_fp16",
                        "ss_dec_conv3d_16l8_fp16",
                        "slat_dec_mesh_swin8_B_64l8m256c_fp16",
                    )
                    for ext in ("json", "safetensors")
                ),
            ):
                if not (root / file).is_file():
                    raise ValueError(f"TRELLIS is incomplete. Missing {file}")
            return [
                str(root / "runtime/bin/python"),
                "-u",
                str(Path(__file__).with_name("trellis_worker.py").resolve()),
                str(root),
            ]
        models = [
            "ss_flow_img_dit_1_3B_64_bf16_mv",
            "ss_dec_conv3d_16l8_fp16",
            "slat_flow_img2shape_dit_1_3B_512_bf16_mv",
            "shape_dec_next_dc_f16c32_fp16",
        ]
        if job["resolution"] == 1024:
            models.append("slat_flow_img2shape_dit_1_3B_1024_bf16_mv")
        for file in (
            "runtime/bin/python",
            "naf-src/src/model/naf.py",
            "weights/naf.pth",
            "weights/dino/config.json",
            "weights/dino/model.safetensors",
            *(
                f"weights/ckpts/{model}.{ext}"
                for model in models
                for ext in ("json", "safetensors")
            ),
            "upstream/pixal3d/__init__.py",
            "weights/pipeline_mv.json",
        ):
            if not (self.engine / file).is_file():
                raise ValueError(f"Pixal3D is incomplete. Missing {file}")
        script = Path(__file__).with_name("worker.py").resolve()
        return [
            str(self.engine / "runtime/bin/python"),
            "-u",
            str(script),
            str(self.engine),
        ]

    def _available(self, engine, resolution=512):
        """Check the same runtime and model files as launch without starting a worker."""
        try:
            self.command({"engine": engine, "resolution": resolution})
        except (OSError, ValueError):
            return False
        return True

    def handle(self, data):
        if not isinstance(data, dict):
            raise ValueError("Expected a studio request")
        action = data.get("action")
        with self.lock:
            if action == "generate":
                if self.closed:
                    raise ValueError("Studio is closed")
                if self.state["busy"]:
                    raise ValueError("A job is already running")
                config = options(data)
                uid = secrets.token_hex(8)
                worker = threading.Thread(
                    target=self.run, args=(config, uid), daemon=True, name="mesh3d"
                )
                previous = self.state
                self.stop.clear()
                self.state = {
                    "id": uid,
                    "busy": True,
                    "phase": "running",
                    "engine": config.get("engine", "pixal3d"),
                    "status": "Preparing text"
                    if "prompt" in config
                    else "Preparing images",
                    "error": "",
                    "result": "",
                    "seed": config["seed"],
                    "resolution": config.get("resolution"),
                }
                try:
                    worker.start()
                except Exception:
                    self.state = previous
                    raise
                self.thread = worker
            elif action == "cancel":
                if (
                    not self.state["busy"]
                    or self.state["phase"] != "running"
                    or not data.get("id")
                    or data["id"] != self.state["id"]
                ):
                    raise ValueError("Job changed or already finished")
                self.stop.set()
                self.state["status"] = "Stopping…"
            elif action != "state":
                raise ValueError("Unknown studio action")
            if action == "state" and self.state["phase"] in ("idle", "done"):
                self._restore()
            pixal = self._available("pixal3d")
            return dict(
                self.state,
                installed=True,
                trellis_available=self._available("trellis"),
                pixal_available=pixal,
                pixal_high_available=pixal and self._available("pixal3d", 1024),
            )

    def close(self):
        with self.lock:
            self.closed = True
            self.stop.set()
            worker = self.thread
        if worker and worker is not threading.current_thread():
            worker.join(timeout=8)

    def execute(self, folder, command):
        env = dict(
            os.environ,
            HF_HUB_OFFLINE="1",
            PYTHONNOUSERSITE="1",
            ATTN_BACKEND="sdpa",
            SPARSE_CONV_BACKEND="none",
            SPARSE_ATTN_BACKEND="sdpa",
            PYTORCH_ALLOC_CONF="expandable_segments:True",
        )
        for variable in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV"):
            env.pop(variable, None)
        start = time.monotonic()
        progress = folder / "progress.txt"
        with (
            (folder / "run.log").open("wb") as log,
            subprocess.Popen(
                command,
                cwd=folder,
                env=env,
                stdout=log,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                start_new_session=True,
            ) as proc,
        ):
            try:
                while proc.poll() is None:
                    if self.stop.wait(0.4):
                        return
                    if time.monotonic() - start > 3600:
                        raise TimeoutError("Generation timed out after one hour")
                    if progress.is_file():
                        msg = progress.read_text().strip()[:200]
                        if msg:
                            with self.lock:
                                if not self.stop.is_set():
                                    self.state["status"] = msg
                if proc.returncode != 0:
                    error = folder / "error.txt"
                    raise ValueError(
                        error.read_text()[:360]
                        if error.is_file()
                        else f"Worker exited with code {proc.returncode}. See {folder}/run.log"
                    )
            finally:
                if proc.poll() is None:
                    stop_worker(proc)
                    proc.wait()

    def run(self, config, uid):
        folder = self.root / "jobs" / uid
        started = time.monotonic()
        final = {"phase": "cancelled", "status": "Cancelled"}
        try:
            if self.stop.is_set():
                return
            label = "TRELLIS" if config.get("engine") == "trellis" else "Pixal3D"
            with heavy_job(self.home, label):
                command = self.command(config)
                if self.stop.is_set():
                    return
                folder.mkdir(mode=0o700, parents=True)
                for name, source in config.get("views", {}).items():
                    dest = name + Path(source).suffix.lower()
                    shutil.copyfile(source, folder / dest)
                    config["views"][name] = dest
                (folder / "request.json").write_text(json.dumps(config))
                if self.stop.is_set():
                    return
                self.execute(folder, command)
                if not self.stop.is_set():
                    path = folder / "model.glb"
                    if not path.is_file():
                        raise ValueError("Worker returned no GLB")
                    count = verify_glb(path)
                    out = self.root / "exports"
                    out.mkdir(exist_ok=True)
                    target = out / f"{label}-{uid}.glb"
                    with self.lock:
                        if not self.stop.is_set():
                            path.replace(target)
                            seconds = round(time.monotonic() - started, 1)
                            final = {
                                "phase": "done",
                                "result": str(target),
                                "triangles": count,
                                "seconds": seconds,
                                "status": f"{count:,} triangles · {seconds} s".replace(
                                    ",", " "
                                ),
                            }
                            if (folder / "preview.png").is_file():
                                final["preview"] = str(folder / "preview.png")
                            receipt = dict(self.state, **final)
                            receipt["busy"] = False
                            temp = folder / "receipt.json"
                            temp.write_text(json.dumps(receipt))
                            temp.replace(self.root / "latest.json")
                            self.state.update(final)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            final = {
                "phase": "error",
                "status": "Generation stopped",
                "error": str(exc),
            }
        finally:
            with self.lock:
                if self.stop.is_set() and self.state["phase"] != "done":
                    final = {"phase": "cancelled", "status": "Cancelled"}
                self.state.update(final, busy=False)
