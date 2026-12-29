"""One-shot hardware readings for the explicitly linked private owner."""

import math
from subprocess import SubprocessError

from ely.core.personal import pinned_chat


def computer_for(manager, user):
    channel = manager.channel
    job = channel.active_turn.get()
    if (
        not job
        or not job.authorized
        or job.thread is not None
        or str(job.chat_id) != user
        or channel._stopping()
        or pinned_chat(channel, "computer_chat") != f"telegram:{user}"
        or channel.role_of(user) != "admin"
        or not channel.tg.token
        or getattr(channel.bot, "token", None) != channel.tg.token
    ):
        return None
    desktop = manager.plugin("desktop")
    if (
        desktop
        and desktop.enabled
        and callable(getattr(desktop.senses, "resource_usage", None))
    ):
        return desktop
    return None


def metrics(desktop, labels):
    try:
        info = desktop.senses.resource_usage()
    except (OSError, RuntimeError, ValueError, KeyError, SubprocessError):
        return labels["no_metrics"]

    def number(value):
        return type(value) in (int, float) and math.isfinite(value)

    rows = []

    def processor(label, busy, temperature):
        values = []
        if number(busy):
            values.append(f"{busy:g}%")
        if number(temperature):
            values.append(f"{temperature:g} °C")
        if values:
            rows.append(label + "  " + " · ".join(values))

    def memory(label, used, total):
        if number(used) and number(total):
            rows.append(f"{label}  {used:g} / {total:g} GiB")

    processor("CPU", info.get("cpu"), info.get("cpu_temp"))
    ram = info.get("ram") or {}
    memory("RAM", ram.get("used_gb"), ram.get("total_gb"))
    gpu = info.get("gpu") or {}
    processor("GPU", gpu.get("busy"), gpu.get("temp"))
    memory("VRAM", gpu.get("vram_gb"), gpu.get("vram_total_gb"))
    if not rows:
        return labels["no_metrics"]
    return f"**{labels['computer']}**\n\n" + "\n".join(rows)
