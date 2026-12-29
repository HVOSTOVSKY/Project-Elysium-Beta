"""Local GigaAM process with a bounded decoder and one JSON response per request."""

import argparse
import importlib
import json
import os
import sys
import time
import wave
from array import array
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__:
    from . import pcm as _pcm
    from . import split as _split
else:
    plugin = Path(__file__).resolve().parent
    profile = plugin.parent.parent
    deps = profile / "deps"
    if (
        (profile / "ely.toml").is_file()
        and deps.is_dir()
        and not deps.is_symlink()
        and "--profile-deps" in sys.argv
    ):
        sys.path.insert(0, str(deps))
    sys.path.insert(0, str(plugin))
    _pcm = importlib.import_module("pcm")
    _split = importlib.import_module("split")

FRAME_SEC, regions = _split.FRAME_SEC, _split.regions

RATE = _pcm.RATE


class IncompleteSpeech(ValueError):
    """An active interval returned no transcript among recognized intervals."""


def _decode(model, clip, pcm):
    with wave.open(str(clip), "wb") as stream:
        stream.setparams((1, 2, RATE, 0, "NONE", ""))
        stream.writeframes(pcm)
    response = model.transcribe(str(clip))
    text = getattr(response, "text", response)
    if not isinstance(text, str):
        raise ValueError("Invalid speech response")
    return text.strip()


def hear(model, path, cache, limit):
    audio = _pcm.decode(path, limit)
    if len(audio) < RATE // 2:
        return ""
    samples = array("h", audio)
    if sys.byteorder != "little":
        samples.byteswap()
    width = int(RATE * FRAME_SEC)
    energy = [
        sum(x * x for x in samples[i : i + width : 4])
        for i in range(0, len(samples), width)
    ]
    result = []
    incomplete = False
    with TemporaryDirectory(dir=cache) as folder:
        clip = Path(folder) / "chunk.wav"
        for first, last in regions(energy):
            start, end = first * width * 2, last * width * 2
            pcm = audio[start:end]
            text = _decode(model, clip, pcm)
            # A short utterance can end before the decoder emits a token.
            if not text and len(audio) <= 4 * RATE * 2:
                text = _decode(model, clip, pcm + bytes(2 * RATE * 800 // 1000))
            if text:
                result.append(text)
            elif end - start >= RATE:
                incomplete = True
    if incomplete and result:
        raise IncompleteSpeech
    return " ".join(result)


def _offline(event, args):
    # Fine-tunes may try to fetch an absent base model through urllib.
    if event in {"urllib.Request", "socket.connect", "socket.getaddrinfo"}:
        raise PermissionError("Offline GigaAM worker")


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--profile-deps", action="store_true")
    cli.add_argument("--model", default="v3_e2e_rnnt")
    cli.add_argument("--cache", type=Path)
    cli.add_argument("--scratch", type=Path)
    cli.add_argument("--offline", action="store_true")
    cli.add_argument("--threads", type=int, default=4)
    cli.add_argument("--limit", type=int, default=900)
    args = cli.parse_args()
    if not 1 <= args.limit <= 7200 or not 1 <= args.threads <= 16:
        cli.error("Expected 1–7200 seconds and 1–16 threads")
    proto = os.fdopen(os.dup(1), "w", encoding="utf8", buffering=1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    sys.stdin.reconfigure(encoding="utf8")
    start = time.monotonic()
    if args.offline:
        sys.addaudithook(_offline)
    if args.scratch is not None:
        args.scratch.mkdir(parents=True, exist_ok=True)
    import torch

    torch.set_num_threads(args.threads)
    import gigaam

    options = {}
    if args.cache is not None:
        if not args.offline:
            args.cache.mkdir(parents=True, exist_ok=True)
        options["download_root"] = str(args.cache)
    if not args.model.endswith(".ckpt") and Path(args.model).is_file():
        raise ValueError("A local file shadows the GigaAM registry name")
    model = gigaam.load_model(args.model, device="cpu", **options)
    model.eval()
    print(
        json.dumps({"ready": True, "load": round(time.monotonic() - start, 2)}),
        file=proto,
    )
    for line in sys.stdin:
        if not line.strip():
            continue
        began = time.monotonic()
        request_id = None
        try:
            request = json.loads(line)
            if not isinstance(request, dict) or type(request.get("id")) is not int:
                raise ValueError("Invalid request")
            request_id = request["id"]
            filename = request.get("path")
            if not isinstance(filename, str) or not filename.strip():
                raise ValueError("Invalid input")
            source = Path(filename).resolve(strict=True)
            if not source.is_file():
                raise ValueError("Invalid input")
            answer = {
                "text": hear(model, source, args.scratch or args.cache, args.limit),
                "sec": round(time.monotonic() - began, 2),
            }
        except IncompleteSpeech:
            answer = {"incomplete": True}
        except Exception as error:
            answer = {"error": type(error).__name__}
        print(json.dumps({"id": request_id, **answer}), file=proto)


if __name__ == "__main__":
    main()
