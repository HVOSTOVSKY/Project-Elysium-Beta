"""Check job queues and cancellation permissions."""
from threading import Event

from ely.core.creative import CreativeQueue


def test_serial_scope_cancel():
    queue = CreativeQueue()
    started, release, done = Event(), Event(), Event()
    seen = []
    queue.submit("a", "voice", "", lambda: (started.set(), release.wait(5)))
    assert started.wait(2)
    try:
        queue.submit("b", "music", "tg:1", lambda: seen.append("b"), lambda: seen.append("cancel"))
        queue.submit("c", "imagine", "tg:2", done.set)
        assert [j["id"] for j in queue.rows({"tg:1"})] == ["b"]
        assert not queue.cancel("b", {"tg:2"})
        assert queue.cancel("b", {"tg:1"})
        assert not queue.cancel("a", {""})
        assert not done.is_set()
    finally:
        release.set()
    assert done.wait(2)
    assert seen == ["cancel"]
