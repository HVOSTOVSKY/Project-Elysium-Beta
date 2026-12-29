"""Keep V1 magnetic and overlay V2, linking A1 and A2 to their videos until detached."""

from pathlib import Path


def arrange(clips):
    pos = 0
    used = []
    for c in clips:
        if c["kind"] == "audio":
            lane = c.get("audio_lane", 4)
            while "audio_lane" not in c and lane in used:
                lane += 1
            used.append(lane)
            c.update(lane=lane, pos=c["offset"])
        elif c.get("layer"):
            c.update(lane=0, pos=c["offset"])
        else:
            c.update(lane=1, pos=pos)
            pos += c["duration"]
    return max(
        (c["pos"] + c["duration"] for c in clips if c["kind"] != "audio"), default=0
    )

def top(clips, t, muted):
    return next(
        (
            c
            for lane in (0, 1)
            if lane not in muted
            for c in reversed(clips)
            if c["lane"] == lane and c["pos"] <= t < c["pos"] + c["duration"]
        ),
        None,
    )

def flatten(project):
    muted = project.get("muted", [])
    clips = [c.copy() for c in project["clips"]]
    duration = arrange(clips)
    if not any(c["lane"] == 0 for c in clips):
        for c in clips:
            if (2 if c["lane"] == 1 else c["lane"]) in muted:
                c["gain"] = 0
            if c["lane"] == 1 and 1 in muted:
                break
        else:
            return dict(project, clips=clips)
    times = {0, duration}
    sounds = []
    for c in clips:
        lane = c["lane"]
        if lane < 2:
            times.update((c["pos"], c["pos"] + c["duration"]))
            lane = 3 - lane
        if c["sound"] and c["gain"] and lane not in muted:
            sounds.append(dict(c, kind="audio", offset=c["pos"]))
    visual = []
    edges = sorted(times)
    for a, b in zip(edges, edges[1:], strict=False):
        c = top(clips, (a + b) / 2, muted)
        if c is None:
            visual.append({"kind": "blank", "duration": b - a, "sound": False})
        else:
            visual.append(
                dict(c, start=c["start"] + a - c["pos"], duration=b - a, sound=False)
            )
    return dict(project, clips=visual + sounds)

def waveform(c, folder):
    if not c.get("sound"):
        return ""
    from .render import cache_frame

    path = Path(c["path"])
    args = ["-ss", str(c["start"]), "-t", str(c["duration"]), "-i", str(path),
            "-filter_complex", "[0:a:0]aformat=channel_layouts=mono,aresample=4000,"
            "showwavespic=s=960x54:colors=0x70e6ce:scale=sqrt"]
    return cache_frame(path, folder, args, ".png", 20)
