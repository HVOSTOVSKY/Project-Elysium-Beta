"""Render General MIDI tracks with an installed sound bank."""

import logging
import os
import subprocess
import tempfile
import wave
from pathlib import Path

from . import midi
from .synth import read_wav


def render_bank(piece, bank, folder):

    try:
        with tempfile.TemporaryDirectory(dir=folder, prefix=".bank-") as tmp:
            mid = midi.write(piece, Path(tmp) / "score.mid")
            wav = Path(tmp) / "score.wav"

            subprocess.run(
                ["fluidsynth", "-ni", "-g", "0.7", "-r", "44100",
                 "-F", str(wav), str(bank), str(mid)],
                env={**os.environ, "SDL_AUDIODRIVER": "dummy", "ALSA_CONFIG_PATH": os.devnull},
                capture_output=True, check=True, timeout=300,
            )
            with wave.open(str(wav), "rb") as source:
                frames = source.getnframes()
                if not frames or source.getsampwidth() != 2 or source.getframerate() != 44100:
                    raise ValueError("Неверный формат рендера банка")
            audio, _ = read_wav(wav, stereo=True)
            if len(audio) != frames:
                raise ValueError("Рендер банка оборван")
            return audio
    except (subprocess.SubprocessError, OSError, ValueError, EOFError, wave.Error) as error:
        logging.getLogger(__name__).warning(
            "Банк %s не отработал, перехожу на встроенный синтезатор. %s", bank.stem, error
        )
        return None
