"""Separate participants' drafts without changing the previous client's schema."""

from ely.core.scope import current_scope


def prefix(scope):
    return scope + "/member/"


def address(menu):
    scope = current_scope()
    if not scope.startswith("forum:"):
        return scope
    forum = getattr(menu, "forum", None)
    if not forum or forum.scope != scope or forum.user != menu.user or not forum.user:
        raise ValueError("Missing forum participant")
    return prefix(scope) + forum.user


def table_address(menu, actor):
    owner = address(menu)
    return owner + "/actor/" + actor if actor else owner


class PanelFocus:
    """Snapshot chosen in one window, independent of the Telegram chat selector."""

    forum = None

    def __init__(self, key, actor, revision, stamp):
        self.key = key
        self.actor = actor
        self.revision = revision
        self.stamp = stamp
        self.scope = current_scope()

    def matches(self, key, actor, state, scope):
        return (
            self.key == key and self.actor == actor
            and self.scope == (current_scope() if scope is None else scope)
            and self.revision == state["turn"]
            and self.stamp == str(state.get("created_at", 0))
            and not state.get("awaiting_hero") and not state.get("ended")
        )
