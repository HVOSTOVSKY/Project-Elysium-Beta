"""Recover incremental Matrix gaps in arrival order without importing initial history."""

from urllib.parse import quote, urlencode


def _token(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Missing Matrix cursor")
    return value


def _message(client, room, event):
    if client.stop.is_set():
        raise InterruptedError("Matrix sync interrupted")
    if not isinstance(event, dict) or event.get("type") != "m.room.message":
        return
    if event.get("room_id", room) != room:
        return
    body = event.get("content")
    if not isinstance(body, dict) or body.get("msgtype") != "m.text":
        return
    relation = body.get("m.relates_to")
    if isinstance(relation, dict) and relation.get("rel_type") == "m.replace":
        return
    key, user = event.get("event_id"), event.get("sender")
    if not isinstance(key, str) or not key or not isinstance(user, str):
        return
    client.deliver(key, room, user, body.get("body"))


def _fill(client, room, since, until):
    path = "/rooms/" + quote(room, safe="") + "/messages?"
    seen = set()
    while since != until:
        if client.stop.is_set():
            raise InterruptedError("Matrix sync interrupted")
        if since in seen:
            raise ValueError("Repeated Matrix pagination cursor")
        seen.add(since)
        query = urlencode({"from": since, "to": until, "dir": "f", "limit": 100})
        page = client.api("GET", path + query)
        if not isinstance(page, dict) or not isinstance(page.get("chunk"), list):
            raise ValueError("Missing Matrix page")
        for event in page["chunk"]:
            _message(client, room, event)
        if "end" not in page:
            break
        since = _token(page["end"])


def poll(client):
    last = client.cursor()
    params = {"since": last, "timeout": 8000} if last else {"timeout": 0}
    batch = client.api("GET", "/sync?" + urlencode(params))
    if not isinstance(batch, dict):
        raise ValueError("Invalid Matrix sync")
    next_batch = _token(batch.get("next_batch"))
    if last:
        rooms = batch.get("rooms", {})
        joined = rooms.get("join", {}) if isinstance(rooms, dict) else None
        if not isinstance(joined, dict):
            raise ValueError("Invalid Matrix rooms")
        for room, details in joined.items():
            if room not in client.rooms:
                continue
            if not isinstance(details, dict):
                raise ValueError("Invalid Matrix room")
            if "timeline" not in details:
                continue
            timeline = details["timeline"]
            if not isinstance(timeline, dict) or not isinstance(
                timeline.get("events"), list
            ):
                raise ValueError("Invalid Matrix timeline")
            if timeline.get("limited"):
                _fill(client, room, last, _token(timeline.get("prev_batch")))
            for event in timeline["events"]:
                _message(client, room, event)
    client.save(next_batch)
