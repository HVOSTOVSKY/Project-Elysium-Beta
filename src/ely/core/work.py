"""Keep trusted tasks running while they continue to make measurable progress."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

_input = ContextVar('work_input', default=('', 0, ''))


@contextmanager
def input_context(origin: str, recover_work_id: int = 0, *, job_id: str = ""):

    token = _input.set((origin, recover_work_id, job_id))
    try:
        yield
    finally:
        _input.reset(token)


def input_destination() -> tuple[str, str]:
    origin, _, job_id = _input.get()
    return origin, job_id


def input_metadata() -> dict:
    origin, key, _ = _input.get()
    return {'work_origin': origin, 'recover_work_id': key}


def stop_loop(agent, turn, reason: str) -> None:
    if active(agent):
        agent.abort.set()
        turn.stopped, turn.text = reason, reason


def finalize(agent) -> bool:

    with agent._notes_lock:
        if agent._notes:
            return False
        if active(agent):
            agent._emit('work.completed', session=agent.session_id, scope=agent.scope)
        agent._accepting_notes = False
        return True


def active(agent) -> bool:
    return bool(getattr(agent, '_work_id', 0))


def progress(agent, event) -> None:
    data = event.get('work_progress') if event else None
    if isinstance(data, dict) and data.get('text'):
        agent.notify('work_progress', data)


def record_progress(target: dict, data: dict) -> bool:
    work_id, sequence = int(data.get('work_id') or 0), int(data.get('sequence') or 0)
    if not work_id or not sequence or not str(data.get('text') or '').strip():
        return False
    marks = target.setdefault('progress_marks', {})
    if sequence <= marks.get(work_id, 0):
        return False
    marks[work_id] = sequence
    target.setdefault('progress', []).append(dict(data))
    return True


_tool_progress = ContextVar('tool_progress', default=None)


@contextmanager
def tool_progress(agent):
    token = _tool_progress.set(agent)
    try:
        yield
    finally:
        _tool_progress.reset(token)


def report_stage(data):
    agent = _tool_progress.get()
    if agent and data:
        agent.notify('work_progress', data)


def cancelled():
    agent = _tool_progress.get()
    return bool(agent and agent.abort.is_set())
