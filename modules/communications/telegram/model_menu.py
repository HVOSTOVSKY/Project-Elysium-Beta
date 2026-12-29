"""Private, single-use controls for installed local chat profiles."""

PAGE = 8


def supervisor(manager, user):
    channel = manager.channel
    job = channel.active_turn.get()
    models = manager.plugin("models")
    if (
        job
        and job.authorized
        and job.thread is None
        and str(job.chat_id) == user
        and channel._owner() == user
        and channel.role_of(user) == "admin"
        and not channel._stopping()
        and models
        and models.local_controls()
    ):
        return models
    return None


def display(name):
    return " ".join(name.split()).replace("`", "′")[:60]


def show(menu, manager, action, key, version, page):
    t = menu.t
    menu.replay_text = t["models"]
    models = supervisor(manager, menu.user)
    if not models:
        menu.back()
        return menu.ui["denied"]

    def authorize():
        if supervisor(manager, menu.user) is not models:
            return False
        with menu.db.transaction():
            return bool(menu.consume())

    def refresh():
        menu.row(menu.link("models", page=page, label=menu.labels["btn_refresh"]))
        menu.back()

    if action in ("load_model", "stop_model"):
        result = models.change_profile(key, version, authorize)
        if supervisor(manager, menu.user) is not models:
            menu.back()
            return menu.ui["denied"]
        refresh()
        return t[result].format(display(key))

    panel = models.profile_panel()
    if supervisor(manager, menu.user) is not models:
        menu.back()
        return menu.ui["denied"]
    if not panel:
        refresh()
        return t["model_busy"]
    current, choices, revision = panel
    if action in ("pick_model", "unload_model"):
        if version != revision or key == current or (key and key not in choices):
            refresh()
            return t["model_stale"]
        menu.row(menu.link("load_model" if key else "stop_model", key, revision, page))
        menu.row(menu.link("models", page=page, label=menu.labels["sheet_cancel"]))
        return (
            t["model_confirm"].format(display(key))
            if key
            else t["stop_confirm"].format(display(current))
        )

    names = list(choices)
    if page >= len(names):
        page = 0
    lines = [t["active_model"].format(display(current)) if current else t["model_off"]]
    if not choices:
        lines.append(t["no_weights"])
    for i, name in enumerate(names[page : page + PAGE], start=page + 1):
        title = display(name)
        line = f"{i}. `{title}` · {t['model_context'].format(choices[name])}"
        eta = models.estimate(name)
        if eta:
            line += " · " + t["model_eta"].format(max(1, round(eta)))
        lines.append(line)
        if name != current:
            menu.row(menu.link("pick_model", name, revision, page, f"{i}. {title}"))
    nav = []
    if page:
        nav.append(menu.link("models", page=page - PAGE, label=menu.labels["btn_back"]))
    if page + PAGE < len(names):
        nav.append(menu.link("models", page=page + PAGE, label=menu.labels["btn_more"]))
    if nav:
        menu.row(*nav)
    if current:
        menu.row(menu.link("unload_model", version=revision, page=page))
    refresh()
    return "\n".join(lines)
