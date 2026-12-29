"""Stream frames in a separate ComfyUI environment process without a frame directory."""

import json
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np
import torch
from spandrel import ModelLoader


def dimensions(w, h):
    if w <= 0 or h <= 0:
        raise ValueError("Неверный размер кадра")
    if abs(w / h - 16 / 9) < 0.05:
        return 1920, 1080
    if abs(h / w - 16 / 9) < 0.05:
        return 1080, 1920
    scale = min(1920 / max(w, h), 1080 / min(w, h))
    return max(2, round(w * scale / 2) * 2), max(2, round(h * scale / 2) * 2)

@torch.inference_mode()
def detail(model, frame):
    h, w = frame.shape[:2]

    patch = 320
    result = np.empty((h * 4, w * 4, 3), np.uint8)
    for y in range(0, h, patch):
        for x in range(0, w, patch):
            a, b = max(0, y - 24), max(0, x - 24)
            hh, ww = min(h - y, patch), min(w - x, patch)
            tile = frame[a : y + hh + 24, b : x + ww + 24]
            inp = (
                torch.from_numpy(tile.copy()).cuda().half().permute(2, 0, 1)[None] / 255
            )
            out = model(inp)[
                0, :, 4 * (y - a) : 4 * (y - a + hh), 4 * (x - b) : 4 * (x - b + ww)
            ]
            result[4 * y : 4 * (y + hh), 4 * x : 4 * (x + ww)] = (
                out.permute(1, 2, 0).mul(255).round().clamp(0, 255).byte().cpu().numpy()
            )
    return result

def stabilize(base, enhanced, previous, strength):
    h, w = base.shape[:2]
    gray = cv2.cvtColor(base, cv2.COLOR_RGB2GRAY)
    small = cv2.resize(
        gray, (max(1, w // 3), max(1, h // 3)), interpolation=cv2.INTER_AREA
    )
    edges = enhanced.astype(np.float32) - base
    if previous is not None:
        old, old_gray, old_edges = previous
        if cv2.absdiff(small, old).mean() < 24:
            flow = cv2.calcOpticalFlowFarneback(
                small, old, None, 0.5, 3, 15, 3, 5, 1.2, 0
            )
            coords = cv2.resize(flow, (w, h))
            coords[:, :, 0] *= w / small.shape[1]
            coords[:, :, 1] *= h / small.shape[0]
            coords[:, :, 0] += np.arange(w, dtype=np.float32)
            coords[:, :, 1] += np.arange(h, dtype=np.float32)[:, None]

            delta = cv2.absdiff(
                gray, cv2.remap(old_gray, coords, None, cv2.INTER_LINEAR)
            )
            weight = np.clip(1 - delta.astype(np.float32) / 12, 0, 1)[:, :, None] * 0.45
            prior = cv2.remap(old_edges, coords, None, cv2.INTER_LINEAR)
            edges += weight * np.clip(prior - edges, -16, 16)
    return np.clip(base + strength * edges + 0.5, 0, 255).astype(np.uint8), (
        small,
        gray,
        edges,
    )

def process(model, src, dest, strength):
    safe = ["-protocol_whitelist", "file", "-format_whitelist", "mov,matroska,webm,avi"]
    meta = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                *safe,
                "-select_streams",
                "V:0",
                "-show_streams",
                "-of",
                "json",
                src,
            ]
        )
    )["streams"][0]
    w, h = meta["width"], meta["height"]
    if any(int(x.get("rotation", 0)) % 180 for x in meta.get("side_data_list", [])):
        w, h = h, w
    fps = Fraction(
        meta["avg_frame_rate"]
        if meta.get("avg_frame_rate") not in (None, "0/0")
        else meta["r_frame_rate"]
    )
    if not 0 < fps <= 240 or w * h > 2304000:
        raise ValueError("Нужен источник до 1080p и 240 кадров/с")
    W, H = dimensions(w, h)
    if w > W or h > H:
        raise ValueError("Источник уже больше целевого разрешения")
    size = f"{W}x{H}"
    ff = ["ffmpeg", "-nostdin", "-v", "error", "-y"]
    read = [
        *ff,
        *safe,
        "-i",
        src,
        "-map",
        "0:V:0",
        "-vf",
        f"fps={fps}",
        "-pix_fmt",
        "rgb24",
        "-f",
        "rawvideo",
        "-",
    ]
    write = [
        *ff,
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        size,
        "-r",
        str(fps),
        "-i",
        "-",
        *safe,
        "-i",
        src,
        "-map",
        "0:v",
        "-map",
        "1:a:0?",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "15",
        "-threads",
        "3",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(dest),
    ]
    previous = None
    count = 0
    with (
        subprocess.Popen(read, stdout=subprocess.PIPE) as dec,
        subprocess.Popen(write, stdin=subprocess.PIPE) as enc,
    ):
        try:
            while data := dec.stdout.read(w * h * 3):
                if len(data) != w * h * 3:
                    raise ValueError("FFmpeg вернул неполный кадр")
                frame = np.frombuffer(data, np.uint8).reshape(h, w, 3)

                crop_w = min(w, round(h * W / H))
                crop_h = min(h, round(w * H / W))
                left, top = (w - crop_w) // 2, (h - crop_h) // 2
                frame = frame[top : top + crop_h, left : left + crop_w]
                target = detail(model, frame)
                base = cv2.resize(frame, (W, H), interpolation=cv2.INTER_LANCZOS4)
                enhanced = cv2.resize(target, (W, H), interpolation=cv2.INTER_AREA)
                result, previous = stabilize(base, enhanced, previous, strength)
                enc.stdin.write(result.tobytes())
                count += 1
                print(count, flush=True)
            enc.stdin.close()
            if dec.wait() != 0 or enc.wait() != 0 or not count:
                raise ValueError("Ошибка чтения или записи FFmpeg")
        finally:
            for proc in (enc, dec):
                if proc.poll() is None:
                    proc.kill()

def main():
    torch.set_num_threads(2)
    cv2.setNumThreads(2)
    weights, jobs, strength = sys.argv[1:]
    if not torch.cuda.is_available():
        raise ValueError("Недоступна CUDA в окружении ComfyUI")
    state = torch.load(weights, map_location="cpu", weights_only=True)
    model = ModelLoader().load_from_state_dict(state).eval().half().cuda()
    model.model.to(memory_format=torch.channels_last)
    if model.scale != 4:
        raise ValueError("Требуется модель x4")
    del state
    for i, (src, _dest, temp) in enumerate(json.loads(Path(jobs).read_text())):
        print(f"clip {i + 1}", flush=True)
        process(model, src, temp, float(strength))

if __name__ == "__main__":
    main()
