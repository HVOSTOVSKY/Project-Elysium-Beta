"""Private, read-only knowledge overview and explicit connectivity check."""

from sqlite3 import Error as DatabaseError


def available(manager, user):
    channel = manager.channel
    job = channel.active_turn.get()
    return bool(
        job
        and job.authorized
        and job.thread is None
        and str(job.chat_id) == user
        and channel._owner() == user
        and channel.role_of(user) == "admin"
        and not channel._stopping()
        and manager.plugin("research")
    )


def overview(menu, manager, check):
    labels = menu.t
    menu.replay_text = labels["research"]
    web = manager.plugin("web")
    lines = [f"**{labels['research']}**"]
    if not web:
        lines.append(labels["search_disabled"])
    elif check:
        try:
            hits = web.search(labels["probe_query"], limit=3)
            lines.append(
                labels["search_hits"].format(len(hits))
                if hits
                else labels["search_empty"]
            )
        except (OSError, RuntimeError, ValueError):
            lines.append(labels["search_failed"])
    else:
        lines.append(labels["search_idle"])

    try:
        store = manager.store()
        count = store.kb_count()
        recent = store.kb_list(limit=5)
    except (DatabaseError, OSError, RuntimeError):
        lines.append(labels["library_failed"])
    else:
        lines.extend(("", labels["documents"].format(count)))
        for doc in recent:
            title = " ".join(doc["title"].split()).replace("`", "′")[:80]
            lines.append(f"• `{title}`")

    if not available(manager, menu.user):
        menu.back()
        return menu.ui["denied"]
    if web:
        lines.extend(("", labels["research_example"]))
        menu.row(menu.link("check_search"))
    menu.row(menu.link("research", label=menu.labels["btn_refresh"]))
    menu.back()
    return "\n".join(lines)
