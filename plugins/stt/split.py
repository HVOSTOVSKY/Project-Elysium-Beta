"""Select quiet boundaries in 20 ms frames without dropping speech."""

import math

FRAME_SEC = 0.02
CHUNK_MAX = 22.0
CHUNK_MIN = 8.0


def cuts(
    energy: list[float],
    frame_sec: float = FRAME_SEC,
    chunk_max: float = CHUNK_MAX,
    chunk_min: float = CHUNK_MIN,
) -> list[int]:
    if not 0 < frame_sec <= chunk_min < chunk_max or not math.isfinite(chunk_max):
        raise ValueError("Invalid segment duration")
    least, most = int(chunk_min / frame_sec), int(chunk_max / frame_sec)
    if most <= least:
        raise ValueError("Invalid frame count")
    if len(energy) <= most:
        return []
    window = min(least, max(1, round(0.2 / frame_sec)))
    sums = [0.0]
    for level in energy:
        if level < 0 or not math.isfinite(level):
            raise ValueError("Invalid audio energy")
        sums.append(sums[-1] + level)
    start = 0
    out = []
    while len(energy) - start > most:
        stop = min(start + most, max(start + least, len(energy) - least))

        def quiet(i):
            left = i - window // 2
            return sums[left + window] - sums[left], -i

        start = min(range(start + least, stop + 1), key=quiet)
        out.append(start)
    return out


def regions(energy):
    """Keep brief pauses in speech and split long silence before windowing."""
    threshold = min(80 * 48**2, max(energy, default=0) * 1e-5)
    begin = last = None
    for i, level in enumerate(energy):
        if level <= threshold:
            continue
        if last is not None and i - last >= 60:
            yield from segments(energy, begin, last)
            begin = None
        if begin is None:
            begin = i
        last = i
    if begin is not None:
        yield from segments(energy, begin, last)


def segments(energy, begin, last):
    start = max(0, begin - 6)
    end = min(len(energy), last + 7)
    indices = [start, *(start + i for i in cuts(energy[start:end])), end]
    yield from zip(indices, indices[1:], strict=False)
