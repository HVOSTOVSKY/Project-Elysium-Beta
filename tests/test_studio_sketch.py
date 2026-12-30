"""Exercise studio job transitions, worker loss and damaged media."""

import json
import shutil
import wave
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from modules.studio.design.creative import cover, layout
from modules.studio.design.docs import Docs
from modules.studio.studios import creative
from modules.studio.studios.catalog import describe
from modules.studio.studios.plugin import StudiosPlugin
from modules.studio.video.creative import timeline
from modules.studio.video.studio import _project

PORTRAIT = (
    Path(__file__).parents[1] / "modules/communications/local_web/static/eliza-face.png"
)


@pytest.fixture
def sketch(tmp_path, monkeypatch):
    events, saved, movies = [], [], []
    studios = StudiosPlugin()
    studios.setup(
        NS(
            cfg=NS(paths=NS(home=tmp_path)),
            bus=NS(emit=lambda topic, **kw: events.append((topic, kw))),
        )
    )
    source = tmp_path / "drawing.png"
    shutil.copyfile(PORTRAIT, source)

    def render(_binary, _piece, _home, dest):
        with wave.open(str(dest), "wb") as out:
            out.setparams((2, 2, 8000, 0, "NONE", ""))
            out.writeframes(native.signal * 8000 * 8)

    def probe(path):
        movie = path.suffix == ".mp4"
        return {
            "kind": "video" if movie else "audio",
            "sound": True,
            "length": 16,
            "path": str(path),
            "start": 0,
            "offset": 0,
        }

    def export(project, dest, *_args):
        movies.append(project)
        dest.write_bytes(b"test")

    native = NS(
        executable=lambda home: PORTRAIT,
        forge_catalog=lambda _, *, home: {},
        render=render,
        signal=b"\x00\x40" * 2 + b"\x00\xc0" * 2,
    )
    design = NS(docs=Docs(tmp_path / "design"), sketch_api=lambda: (cover, layout))
    music = NS(
        shelf=NS(save=lambda piece, expect: saved.append(piece)),
        sketch_api=lambda: (native, lambda key, *_args: NS(id=key)),
    )
    video = NS(sketch_api=lambda: (timeline, _project, probe, export))
    studios._plugin = {"music": music, "design": design, "video": video}.__getitem__
    monkeypatch.setattr(
        creative, "paint", lambda _b, _d, png, *, home: shutil.copyfile(PORTRAIT, png)
    )
    cfg = {
        "title": "Облако",
        "style": "pulse",
        "bpm": 120,
        "seed": 6,
        "subject": "",
        "feedback": "",
        "narration": "",
        "video": True,
    }
    job = creative.Session(studios, "a" * 32, cfg, describe("imagine", source))
    return NS(
        job=job,
        source=source,
        native=native,
        movies=movies,
        saved=saved,
        outcomes=lambda: [
            (data["domain"], data["status"])
            for topic, data in events
            if topic == "creative.finished"
        ],
    )


def test_changed_reference_after_score_is_not_a_second_music_outcome(sketch):
    sketch.source.write_bytes(b"changed")
    sketch.job.run()
    assert sketch.outcomes() == [("music", "validated"), ("design", "failed")]
    assert sketch.job.info["status"] == "failed"
    assert sketch.job.info["validated"] == ["music"]
    assert sketch.saved and not sketch.movies


def test_silent_score_never_reaches_shelf_or_memory(sketch):
    sketch.native.signal = bytes(8)
    sketch.job.run()
    assert sketch.outcomes() == [("music", "failed")]
    assert not sketch.saved and not sketch.movies


def test_partial_stereo_frame_never_reaches_shelf(sketch):
    render = sketch.native.render

    def truncate(*args):
        render(*args)
        path = args[-1]
        path.write_bytes(path.read_bytes()[:-1])

    sketch.native.render = truncate
    sketch.job.run()
    assert sketch.outcomes() == [("music", "failed")]
    assert not sketch.saved


def test_story_keeps_reference_and_freezes_approved_cover(sketch):
    sketch.job.run()
    assert sketch.job.info["status"] == "complete"
    folder = sketch.job.folder
    shots = []
    for i in (1, 2):
        doc = json.loads((folder / f"shot{i}.json").read_text())
        children = doc["pages"][0]["frames"][0]["children"]
        art = [c for c in children if c["kind"] == "image"]
        assert len(art) == 1
        node = art[0]
        assert (folder / "assets" / node["image"]).read_bytes() == PORTRAIT.read_bytes()
        assert node["x"] <= 0 and node["y"] <= 0
        assert node["w"] + node["x"] >= 1080 and node["h"] + node["y"] >= 1080
        shots.append((node["x"], node["y"], node["w"]))
    assert shots[0] != shots[1]
    paths = [Path(c["path"]) for c in sketch.movies[0]["clips"] if c["kind"] == "image"]
    assert paths[0] == paths[-1] and paths[0].parent == folder
    assert paths[0].read_bytes() == PORTRAIT.read_bytes()
    assert sketch.job.info["validated"] == ["music", "design", "video"]


def test_transparent_portrait_keeps_top_and_has_editable_backdrop():
    image = Path(__file__).parents[1] / "desktop/app/assets/icon-256.png"
    for phase in (0, 2, 4):
        frame = {"children": []}
        layout("Ветер", "dusk", 110, 42, frame, image, phase)
        nodes = frame["children"]
        art = next(n for n in nodes if n["id"] == "art")
        assert art["y"] == 0
        assert any(n["kind"] == "path" for n in nodes[: nodes.index(art)])
        assert len(nodes) == len({n["id"] for n in nodes})


def test_interrupted_worker_is_detected_even_if_parent_is_alive(tmp_path):
    import subprocess
    import sys
    from concurrent.futures import ThreadPoolExecutor

    script = """
import sys
sys.path.insert(0, sys.argv[2])
import time
from pathlib import Path
from types import SimpleNamespace as NS
from modules.studio.studios.plugin import StudiosPlugin
from modules.studio.studios.creative import Session

def work(session):
    session.write(stage="video", status="working", validated=["music", "design"])
    print(session.info["id"], flush=True)
    time.sleep(90)

Session.build = work
plugin = StudiosPlugin()
plugin.setup(NS(cfg=NS(paths=NS(home=Path(sys.argv[1])))))
plugin.studio_sketch("Незавершённый", video=True)
time.sleep(90)
"""
    studio = StudiosPlugin()
    studio.setup(NS(cfg=NS(paths=NS(home=tmp_path))))
    with subprocess.Popen(
        [
            sys.executable,
            "-c",
            script,
            str(tmp_path),
            str(Path(__file__).resolve().parents[1] / "src"),
        ],
        text=True,
        stdout=subprocess.PIPE,
    ) as worker:
        with ThreadPoolExecutor(max_workers=1) as reader:
            try:
                job = reader.submit(worker.stdout.readline).result(timeout=15).strip()
                assert (
                    json.loads(studio.studio_sketch_status(job))["status"] == "working"
                )
            finally:
                worker.terminate()
                worker.wait(timeout=10)
    result = json.loads(studio.studio_sketch_status(job))
    assert result["status"] == "failed"
    assert result["stage"] == "video" and result["validated"] == ["music", "design"]
    assert "прерван" in result["error"].lower()


def test_pending_session_is_not_considered_interrupted(tmp_path, monkeypatch):
    from ely.core.creative import creative as queue

    studio = StudiosPlugin()
    studio.setup(NS(cfg=NS(paths=NS(home=tmp_path))))
    pending = []
    monkeypatch.setattr(queue, "submit", lambda *args: pending.append(args[-1]))
    job = json.loads(studio.studio_sketch("Проба"))["id"]
    assert json.loads(studio.studio_sketch_status(job))["status"] == "queued"
    task = pending.pop()
    monkeypatch.setattr(
        task.__self__, "build", lambda: task.__self__.write(status="complete")
    )
    task()
    assert json.loads(studio.studio_sketch_status(job))["status"] == "complete"


@pytest.fixture
def broken_jpeg(tmp_path):
    from PIL import Image

    path = tmp_path / "incomplete.jpg"
    Image.new("RGB", (96, 96), "teal").save(path)
    path.write_bytes(path.read_bytes()[:-32])
    with Image.open(path) as image:
        image.verify()
    with Image.open(path) as image, pytest.raises(OSError):
        image.load()
    return path


def test_unreadable_pixels_cannot_be_published_as_art(sketch, broken_jpeg):
    job = sketch.job
    plugin = job.s._plugin
    generator = NS(sketch_api=lambda: (lambda *_: {}, lambda *_: broken_jpeg))
    job.s._plugin = lambda name: generator if name == "imagegen" else plugin(name)
    job.config["subject"] = "Цветные линии"
    job.run()
    assert sketch.outcomes() == [("music", "validated"), ("art", "failed")]
    assert job.info["validated"] == ["music"]
    assert "document" not in job.info and not sketch.movies


def test_unreadable_pixels_cannot_be_imported_into_design(sketch, broken_jpeg):
    studios = sketch.job.s
    asset = describe("imagine", broken_jpeg)
    with pytest.raises(ValueError, match="изображение"):
        studios._design(asset, studios._plugin("design"))


def test_reopen_sketch_in_copied_profile(sketch, tmp_path):
    from modules.studio.video.studio import Studio

    sketch.job.run()
    assert sketch.job.info["status"] == "complete"
    key = sketch.job.info["project"]
    copy = tmp_path.with_name("Вторая студия")
    shutil.copytree(tmp_path, copy)
    project = copy / "video/projects" / (key + ".json")
    original = project.read_bytes()
    editor = Studio(copy)
    doc = editor.load(key)
    assert project.read_bytes() == original
    for item in [*doc["clips"], doc["story"]["track"]]:
        path = Path(item["path"])
        assert path.is_relative_to(copy) and path.is_file()
    editor.commit(doc)
    assert Studio(copy).p == doc
    assert str(tmp_path) not in project.read_text()
