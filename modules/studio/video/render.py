"""Edit non-destructively in seconds and export at 24 fps and 48 kHz."""

import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

IMAGES = {".jpg", ".jpeg", ".webp", ".png"}
MEDIA = IMAGES | {
    ".mp4",
    ".webm",
    ".mkv",
    ".mov",
    ".avi",
    ".m4v",
    ".mp3",
    ".wav",
    ".flac",
    ".m4a",
    ".ogg",
    ".opus",
}
SAFE = [
    "-protocol_whitelist",
    "file",
    "-format_whitelist",
    "mov,matroska,webm,avi,mp3,wav,flac,ogg,image2,png_pipe,jpeg_pipe,webp_pipe",
]

def probe(path):
    path = Path(path).resolve()
    if not path.is_file() or path.suffix.lower() not in MEDIA:
        raise ValueError(f"Файл недоступен или не поддерживается: {path.name}")
    cmd = [
        "ffprobe",
        "-v",
        "error",
        *SAFE,
        "-show_entries",
        "stream=codec_type,duration:stream_disposition=attached_pic:format=duration",
        "-of",
        "json",
        str(path),
    ]
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=20, check=True)
        meta = json.loads(p.stdout)
        streams = meta.get("streams", [])
        video = next(
            (
                s
                for s in streams
                if s["codec_type"] == "video" and not s["disposition"]["attached_pic"]
            ),
            None,
        )
        sound = any(s["codec_type"] == "audio" for s in streams)
        if not video and not sound:
            raise ValueError("Нет видео или звука")
        kind = (
            ("image" if path.suffix.lower() in IMAGES else "video")
            if video
            else "audio"
        )
        length = (
            4.0
            if kind == "image"
            else float((video or {}).get("duration") or meta["format"]["duration"])
        )
        if not 0.04 <= length < 86400:
            raise ValueError("Не удалось определить длину")
    except (subprocess.SubprocessError, KeyError, ValueError) as exc:
        raise ValueError(f"Не удалось прочитать {path.name}") from exc
    return {
        "path": str(path),
        "name": path.name,
        "kind": kind,
        "sound": sound,
        "length": length,
        "start": 0,
        "duration": length,
        "gain": 100,
        "offset": 0,
        "caption": "",
    }

def file_stamp(path: Path) -> tuple[int, int, int, int, int]:
    info = path.stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns

def cache_frame(path: Path, folder: Path, args: list[str], extension: str, timeout: int) -> str:
    """Publish a nonempty file only after FFmpeg exits and the source is verified."""
    try:
        if not path.is_file():
            return ""
        stamp = file_stamp(path)
        key = hashlib.sha256(repr((args, stamp)).encode()).hexdigest()
        dest = folder / (key + extension)
        if not dest.is_symlink() and dest.is_file() and dest.stat().st_size:
            return str(dest)
        with tempfile.TemporaryDirectory(dir=folder, prefix=".preview-") as temp:
            pending = Path(temp) / dest.name
            subprocess.run(
                ["ffmpeg", "-nostdin", "-v", "error", "-y", *SAFE, *args, "-frames:v", "1", str(pending)],
                timeout=timeout, capture_output=True, check=True,
            )
            if file_stamp(path) != stamp:
                return ""
            if pending.is_symlink() or not pending.is_file() or not pending.stat().st_size:
                return ""
            pending.replace(dest)
        return str(dest)
    except (OSError, subprocess.SubprocessError):
        return ""

def thumbnail(clip, folder):
    if clip["kind"] == "audio":
        return ""
    path = Path(clip["path"])
    args = ["-ss", str(clip["start"]), "-i", str(path),
            "-vf", "scale=720:450:force_original_aspect_ratio=decrease"]
    return cache_frame(path, folder, args, ".jpg", 15)

def render(project, out, preview, cancel):
    from .tracks import flatten

    project = flatten(project)
    visuals = [c for c in project["clips"] if c["kind"] != "audio"]
    if len(visuals) <= 12:
        _part(project, out, preview, cancel)
        return

    audio = [c for c in project["clips"] if c["kind"] == "audio"]
    with tempfile.TemporaryDirectory(dir=out.parent) as folder:
        manifest = []
        start = 0
        for i in range(0, len(visuals), 12):
            if cancel.is_set():
                raise ValueError("Остановлено")
            group = visuals[i : i + 12]
            end = start + sum(c["duration"] for c in group)
            for c in audio:
                begin = max(start, c["offset"])
                stop = min(end, c["offset"] + c["duration"])
                if stop > begin:
                    group.append(
                        dict(
                            c,
                            start=c["start"] + begin - c["offset"],
                            offset=begin - start,
                            duration=stop - begin,
                        )
                    )
            path = Path(folder) / f"part{i}.mov"
            _part(dict(project, clips=group), path, preview, cancel, intermediate=True)
            manifest.append(f"file '{path.name}'\nduration {end - start:.9f}\n")
            start = end
        (Path(folder) / "list.txt").write_text("".join(manifest))
        result = Path(folder) / "movie.mp4"
        _execute(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-f",
                "concat",
                "-safe",
                "1",
                "-i",
                "list.txt",
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                "-t",
                str(start),
                str(result),
            ],
            folder,
            cancel,
        )
        result.replace(out)

def _part(project, out, preview, cancel, intermediate=False):
    clips = project["clips"]
    w, h = [(1920, 1080), (1080, 1920), (1080, 1080)][project["format"]]
    if preview:
        w, h = w // 3, h // 3
    args = [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-v",
        "error",
        "-filter_complex_threads",
        "3",
    ]
    graph = []
    visuals = []
    sounds = []
    total = 0
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        for i, c in enumerate(clips):
            d = c["duration"]
            if c["kind"] == "blank":
                graph.append(f"[{i}:v]setsar=1,format=yuv420p[v{i}]")
                args.extend(["-f", "lavfi", "-i", f"color=black:s={w}x{h}:r=24:d={d}"])
                visuals.append(f"[v{i}]")
                total += d
                continue
            image = c["kind"] == "image"
            if not Path(c["path"]).is_file():
                raise ValueError(f"Нет исходника {c['name']}")
            args.extend([*SAFE, "-threads", "2"])
            args.extend(
                ["-loop", "1", "-framerate", "24"]
                if image
                else ["-ss", str(c["start"])]
            )
            args.extend(["-t", str(d), "-i", c["path"]])
            offset = c["offset"] if c["kind"] == "audio" else total
            ramp = min(0.3, d / 3)
            if c["kind"] != "audio":
                chain = f"[{i}:V:0]setpts=PTS-STARTPTS,fps=24,scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,format=yuv420p,tpad=stop_mode=clone:stop_duration=1,trim=duration={d}"
                if c["caption"]:
                    name = f"title{i}.txt"
                    (Path(tmp) / name).write_text(c["caption"])
                    chain += f",drawtext=textfile={name}:expansion=none:fontcolor=white:fontsize={min(w, h) // 20}:x=(w-tw)/2:y=h*0.86-th/2:box=1:boxcolor=black@0.6:boxborderw=6"
                if project["fade"]:
                    chain += f",fade=in:d={ramp},fade=out:st={d - ramp}:d={ramp}"
                graph.append(chain + f"[v{i}]")
                visuals.append(f"[v{i}]")
                total += d
            if c["sound"] and c["gain"] > 0:
                delay = round(offset * 48000)
                graph.append(
                    f"[{i}:a:0]aresample=48000,aformat=channel_layouts=stereo,asetpts=PTS-STARTPTS,volume={c['gain'] / 100},adelay={delay}S:all=1[a{i}]"
                )
                sounds.append(f"[a{i}]")
        if not visuals:
            raise ValueError("Добавь видео или фото")
        graph.append("".join(visuals) + f"concat=n={len(visuals)}:v=1:a=0[v]")
        if sounds:
            graph.append(
                "".join(sounds)
                + f"amix=inputs={len(sounds)}:normalize=0,alimiter=limit=0.95:latency=1,apad,atrim=duration={total}[a]"
            )
        elif intermediate:
            graph.append(f"anullsrc=r=48000:cl=stereo,atrim=duration={total}[a]")
        args += ["-filter_complex", ";".join(graph), "-map", "[v]"]
        if intermediate:
            args += ["-map", "[a]", "-c:a", "pcm_s16le"]
        elif sounds:
            args += ["-map", "[a]", "-c:a", "aac", "-b:a", "192k"]
        target = Path(tmp) / ("render.mov" if intermediate else "render.mp4")
        args += [
            "-c:v",
            "libx264",
            "-threads",
            "4",
            "-preset",
            "ultrafast" if preview else "veryfast",
            "-crf",
            "24" if preview else "18",
            "-movflags",
            "+faststart",
            "-t",
            str(total),
            str(target),
        ]
        _execute(args, tmp, cancel)
        target.replace(out)

def _execute(args, tmp, cancel):
    if cancel.is_set():
        raise ValueError("Остановлено")
    with (
        tempfile.TemporaryFile() as errors,
        subprocess.Popen(args, cwd=tmp, stderr=errors) as proc,
    ):
        while proc.poll() is None:
            if cancel.wait(0.15):
                proc.kill()
                proc.wait()
                raise ValueError("Остановлено")
        if proc.returncode:
            errors.seek(0)
            raise ValueError("FFmpeg: " + errors.read().decode(errors="replace")[-450:])
    if cancel.is_set():
        raise ValueError("Остановлено")
