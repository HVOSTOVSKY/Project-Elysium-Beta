"""Local Whisper models and recording validation."""

import wave
from itertools import chain
from pathlib import Path

from .pcm import FORMATS, RATE, decode


def missing_asset(folder: Path) -> str:
    for name in ("model.bin", "config.json", "tokenizer.json"):
        path = folder / name
        if not path.is_file() or not path.stat().st_size:
            return name
    return ""


def _native_pcm(path, limit):
    try:
        with wave.open(str(path)) as wav:
            if wav.getparams()[:3] != (1, 2, RATE):
                return False
            frames = wav.getnframes()
            if frames > limit * RATE:
                raise ValueError("Audio duration limit exceeded")
            if not frames:
                raise ValueError("Empty audio")
            wav.setpos(frames - 1)
            if len(wav.readframes(1)) != 2:
                raise ValueError("Incomplete audio")
            return path.stat().st_size == 44 + 2 * frames
    except (EOFError, wave.Error):
        return False


def _frames(media):
    import av

    track = media.streams.audio[0]
    if (
        track.codec_context.name != "aac"
        or "mp4" not in media.format.name.split(",")
        or not track.duration
        or not track.time_base
    ):
        yield from media.decode(audio=0)
        return
    # Some AAC decoders emit a padded final frame. Only its tail can be padding.
    last = None
    played = 0
    for frame in media.decode(audio=0):
        if last is not None:
            played += last.samples
            yield last
        last = frame
    if last is not None:
        remaining = round(track.duration * track.time_base * last.sample_rate) - played
        if 0 < remaining < last.samples and last.format.is_planar:
            data = last.to_ndarray()[:, :remaining].copy()
            cut = av.AudioFrame.from_ndarray(
                data, format=last.format.name, layout=last.layout.name
            )
            cut.sample_rate = last.sample_rate
            last = cut
        yield last


def _from_av(source, stream, limit):
    # Use faster-whisper's own decoder dependency without requiring a system CLI.
    import av

    resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
    options = {"protocol_whitelist": "file,pipe", "format_whitelist": FORMATS}
    with av.open(str(source), mode="r", options=options) as media:
        if not media.streams.audio:
            raise ValueError("Missing audio stream")
        count = 0
        for frame in chain(_frames(media), (None,)):
            if frame is not None:
                frame.pts = None
            for chunk in resampler.resample(frame):
                count += chunk.samples
                if count > limit * RATE:
                    raise ValueError("Audio duration limit exceeded")
                stream.writeframesraw(bytes(chunk.planes[0])[: chunk.samples * 2])


def prepare(source, work, limit, engine, timeout):
    if _native_pcm(source, limit):
        return source
    path = Path(work) / "voice.wav"
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, RATE, 0, "NONE", ""))
        if engine == "whisper.cpp":
            stream.writeframes(decode(source, limit, timeout=min(90, timeout)))
        else:
            _from_av(source, stream, limit)
        if not stream.getnframes():
            raise ValueError("Empty audio")
    return path
