"""Run the profile's eSpeak NG library in an isolated process for one utterance."""

import ctypes as c
import os
import sys
import wave
from pathlib import Path

SYNCHRONOUS = 2
UTF8 = 1


def synthesize(voice, text, output):
    from espeakng_loader import get_data_path, get_library_path

    lib = c.CDLL(get_library_path())
    lib.espeak_Initialize.argtypes = [c.c_int, c.c_int, c.c_char_p, c.c_int]
    lib.espeak_SetVoiceByName.argtypes = [c.c_char_p]
    lib.espeak_Synth.argtypes = [
        c.c_char_p,
        c.c_size_t,
        c.c_uint,
        c.c_int,
        c.c_uint,
        c.c_uint,
        c.c_void_p,
        c.c_void_p,
    ]
    rate = lib.espeak_Initialize(
        SYNCHRONOUS, 0, os.fsencode(Path(get_data_path()).parent), 0
    )
    if not 8000 <= rate <= 96000 or lib.espeak_SetVoiceByName(voice.encode("ascii")):
        raise RuntimeError("Unable to load speech voice")
    blocks = []
    samples = 0
    maximum = rate * 1800

    callback = c.CFUNCTYPE(c.c_int, c.POINTER(c.c_short), c.c_int, c.c_void_p)

    @callback
    def feed(buf, count, _event):
        nonlocal samples
        if buf and count > 0:
            samples += count
            if samples > maximum:
                return 1
            blocks.append(c.string_at(buf, count * 2))
        return 0

    lib.espeak_SetSynthCallback.argtypes = [callback]
    lib.espeak_SetSynthCallback.restype = None
    lib.espeak_SetSynthCallback(feed)
    if (
        not text
        or len(text) > 40000
        or b"\0" in text
        or lib.espeak_Synth(text, len(text) + 1, 0, 1, 0, UTF8, None, None)
    ):
        raise ValueError("Speech synthesis failed")
    if lib.espeak_Synchronize() or not 0 < samples <= maximum:
        raise ValueError("Invalid speech length")
    with wave.open(str(output), "wb") as stream:
        stream.setparams((1, 2, rate, 0, "NONE", ""))
        for chunk in blocks:
            stream.writeframesraw(chunk)


if __name__ == "__main__":
    profile = Path(__file__).resolve().parents[2]
    deps = profile / "deps"
    if (profile / "ely.toml").is_file() and deps.is_dir() and not deps.is_symlink():
        sys.path.insert(0, str(deps))
    synthesize(sys.argv[1], sys.stdin.buffer.read(40001), sys.argv[2])
