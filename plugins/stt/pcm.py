"""Bounded local FFmpeg decoding shared by whisper.cpp and GigaAM."""

import subprocess

RATE = 16000
FORMATS = "ogg,wav,mp3,mp4,mov,matroska,webm,flac,aac,opus,3gp,m4a,3g2,mj2"


def decode(path, limit, timeout=90):
    audio = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            "-format_whitelist",
            FORMATS,
            "-protocol_whitelist",
            "file,pipe",
            "-i",
            str(path),
            "-af",
            "asetpts=N/SR/TB",
            "-t",
            str(limit + 1),
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(RATE),
            "-f",
            "s16le",
            "pipe:1",
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=timeout,
        check=True,
    ).stdout
    if len(audio) > 2 * limit * RATE:
        raise ValueError("Audio duration limit exceeded")
    return audio
