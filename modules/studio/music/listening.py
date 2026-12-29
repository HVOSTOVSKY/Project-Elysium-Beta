"""Make a listening copy while preserving the master, MIDI and Demucs input."""
import subprocess
import tempfile
import threading
from functools import lru_cache
from pathlib import Path

SOFT = ('adynamicequalizer=mode=cutabove:threshold=0.023:dfrequency=8500:dqfactor=0.8:'
        'tftype=highshelf:tfrequency=6800:tqfactor=0.7:attack=6:release=100:ratio=2:range=3')
_lock = threading.Lock()

def soft_preview(master: Path) -> Path:
    target = master.with_suffix('.soft.mp3')
    with _lock:
        if master.is_symlink() or not master.is_file() or target.is_symlink():
            raise ValueError('Недоступен исходный трек')
        if target.is_file() and target.stat().st_mtime_ns >= master.stat().st_mtime_ns:
            return target
        try:
            with tempfile.TemporaryDirectory(dir=target.parent) as folder:
                temp = Path(folder) / target.name
                subprocess.run(['ffmpeg', '-nostdin', '-loglevel', 'error', '-i', str(master),
                                '-map', '0:a:0', '-af', SOFT, '-c:a', 'libmp3lame',
                                '-b:a', '320k', str(temp)], capture_output=True, check=True, timeout=180)
                temp.replace(target)
        except (OSError, subprocess.SubprocessError) as error:
            raise ValueError('Обработка недоступна. Попробуй оригинал.') from error
    return target

def measure(path: Path) -> dict:
    """Measure peak, mean level and energy above 7 kHz across both channels."""
    if path.is_symlink() or not path.is_file():
        raise ValueError("Запись недоступна")
    with _lock:
        return _meter(str(path), path.stat().st_mtime_ns)

@lru_cache(maxsize=48)
def _meter(filename, revision):
    import math

    import numpy as np

    info = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'a:0',
                           '-show_entries', 'stream=channels', '-of', 'csv=p=0', filename],
                          capture_output=True, text=True, timeout=15)
    channels = 1 if info.stdout.strip() == '1' else 2
    peaks, levels, highs = [], [], []
    window = np.hanning(4800).astype('f')
    cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-i', filename, '-t', '600',
           '-ac', str(channels), '-ar', '48000', '-f', 'f32le', '-']
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        assert proc.stdout
        while raw := proc.stdout.read(4800 * 4 * channels):
            frames = np.frombuffer(raw, dtype='<f4').reshape(-1, channels)
            peaks.append(float(np.abs(frames).max()))
            levels.append(float(np.mean(frames**2)))
            if len(frames) == len(window):
                power = np.abs(np.fft.rfft(frames * window[:, None], axis=0))**2
                highs.append((float(power[700:].sum()), float(power.sum())))
    if proc.returncode or not peaks or not all(map(math.isfinite, levels)):
        raise ValueError("Не удалось измерить звук")

    def db(power):
        return round(10 * math.log10(max(power, 1e-12)), 1)

    return {'peak': db(max(peaks)**2), 'rms': db(sum(levels)/len(levels)),
            'high': db(sum(x for x, _ in highs)/max(sum(y for _, y in highs), 1e-12)),
            'wave': [round(max(peaks[i*len(peaks)//96:(i+1)*len(peaks)//96+1]), 3) for i in range(96)]}
