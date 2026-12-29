"""Offer an approved file only to the web job that requested it."""

from ely.core.scope import current_role
from ely.core.work import input_destination


def offer(tg, path: str) -> str:
    origin, job_id = input_destination()
    if origin != "web":
        return ""
    if not job_id or current_role() != "admin":
        return "ОШИБКА: окно разговора недоступно"
    paths = tg.cfg.paths
    try:
        real = (paths.home / path).resolve(strict=True)
        scratch = paths.scratch
        local = (
            not scratch.is_symlink()
            and real.is_relative_to(scratch.resolve())
            and real.is_file()
            and real.stat().st_size <= 50 * 2**20
            and not any(
                p.startswith(".") for p in real.relative_to(scratch.resolve()).parts
            )
        )
        if not local and not tg._owner_file(real, paths.home):
            return "ЗАПРЕЩЕНО: выбери файл экспорта или рабочий файл до 50 МБ"
    except (OSError, RuntimeError, ValueError):
        return "ОШИБКА: файл недоступен"
    event = tg.ctx.bus.emit(
        "file.offer", path=str(real), job_id=job_id, hook_timeout=2.0
    )
    if event.get("delivered"):
        return f"Файл «{real.name}» показан в окне разговора"
    return "ОШИБКА: окно разговора уже не принимает файл"
