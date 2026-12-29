# GameSmith — чит-меню для Ren'Py. Открывается по F10.

default gs_query = ""

init 100 python in gamesmith:
    import renpy.store as store
    import renpy.exports as renpy
    import types

    VERSION = 1
    section = "vars"
    snapshot = None
    status = ""

    def _q():
        """Строка поиска живёт в обычной переменной игры — так её видит
        поле ввода на экране."""
        return getattr(store, "gs_query", "") or ""

    SKIP_PREFIX = ("_", "config", "gui", "style", "renpy", "persistent",
                   "preferences", "mouse_", "layout", "achievement", "iap",
                   "build", "theme", "audio", "director")
    SKIP_EXACT = {"store", "adv", "nvl", "menu", "narrator", "name_only"}
    SIMPLE = (bool, int, float)

    def _store_dict():
        try:
            return renpy.python.store_dicts["store"].get_changed() or {}
        except Exception:
            pass
        try:
            return dict(renpy.python.store_dicts["store"])
        except Exception:
            return {}

    def interesting():
        """Переменные игры, которые имеет смысл показывать человеку:
        числа, флаги и короткие строки, без внутренностей движка."""
        out = []
        for name, val in _store_dict().items():
            if not isinstance(name, str) or name in SKIP_EXACT:
                continue
            if name.startswith(SKIP_PREFIX):
                continue
            if isinstance(val, SIMPLE):
                out.append((name, val))
            elif isinstance(val, str) and len(val) <= 60:
                out.append((name, val))
        out.sort(key=lambda p: p[0].lower())
        return out

    def filtered():
        rows = interesting()
        q = _q().strip().lower()
        if q:
            rows = [r for r in rows if q in r[0].lower() or q in unicode_safe(r[1]).lower()]
        return rows

    def unicode_safe(v):
        try:
            return str(v)
        except Exception:
            return "?"

    def get(name):
        return _store_dict().get(name)

    def setvar(name, value):
        global status
        try:
            setattr(store, name, value)
            status = u"%s = %s" % (name, unicode_safe(value))
        except Exception as e:
            status = u"не вышло: %s" % e

    def bump(name, delta):
        v = get(name)
        if isinstance(v, bool):
            setvar(name, not v)
        elif isinstance(v, (int, float)):
            setvar(name, type(v)(v + delta))

    def ask_value(name):
        cur = unicode_safe(get(name))
        got = renpy.input(u"Новое значение для %s" % name, default=cur, length=40)
        got = (got or "").strip()
        if not got:
            return
        old = get(name)
        try:
            if isinstance(old, bool):
                setvar(name, got.lower() in ("1", "true", "да", "on"))
            elif isinstance(old, int):
                setvar(name, int(float(got)))
            elif isinstance(old, float):
                setvar(name, float(got))
            else:
                setvar(name, got)
        except Exception as e:
            global status
            status = u"не разобрал значение: %s" % e

    def take_snapshot():
        global snapshot, status
        snapshot = dict(interesting())
        status = u"слепок снят: %d переменных" % len(snapshot)

    def diff():
        """Что изменилось с момента слепка. Быстрый способ найти нужную
        переменную, когда её имя ничего не говорит."""
        if snapshot is None:
            return []
        out = []
        for name, val in interesting():
            was = snapshot.get(name, u"—")
            if was != val:
                out.append((name, was, val))
        return out

    def labels():
        """Метки, на которые можно перепрыгнуть. Служебные прячем."""
        try:
            names = renpy.get_all_labels()
        except Exception:
            return []
        out = []
        for n in names:
            if not isinstance(n, str) or n.startswith("_"):
                continue
            if "." in n:          # внутренние точки входа вида label.body
                continue
            out.append(n)
        out.sort()
        q = _q().strip().lower()
        if q:
            out = [n for n in out if q in n.lower()]
        return out

    def jump_to(label):
        renpy.jump(label)

    def unlock_persistent():
        """Открывает всё, что хранится в persistent как флаг или набор:
        галереи, сцены, концовки."""
        global status
        n = 0
        try:
            d = vars(store.persistent)
        except Exception:
            status = u"не добрался до persistent"
            return
        for k, v in list(d.items()):
            if not isinstance(k, str) or k.startswith("_"):
                continue
            if isinstance(v, bool) and v is False:
                setattr(store.persistent, k, True)
                n += 1
            elif isinstance(v, set) and not v:
                continue
        status = u"открыто флагов: %d" % n


style gs_frame is default
style gs_text is default
style gs_btn is default
style gs_btn_text is default

init -1 python:
    def gs_img(name, border, fallback):
        path = "gamesmith_ui/%s.png" % name
        return Frame(path, border, border) if renpy.loadable(path) else fallback

transform gs_blur:
    blur 18

style gs_frame:
    background gs_img("window", 16, "#0b0d12dd")
    padding (0, 0)

style gs_text:
    color "#e6e8ee"
    size 19

style gs_dim is gs_text:
    color "#8d94a6"
    size 16

style gs_head is gs_text:
    color "#ffffff"
    size 24
    bold True

style gs_btn:
    background gs_img("btn", 9, "#232a38")
    hover_background gs_img("btn_hover", 9, "#303a4e")
    selected_background gs_img("btn_sel", 9, "#3b6cf0")
    padding (13, 7)
    margin (2, 2)

style gs_btn_text:
    color "#dde2ee"
    hover_color "#ffffff"
    selected_color "#ffffff"
    size 17

style gs_nav is gs_btn:
    background None
    hover_background gs_img("nav_hover", 9, "#ffffff0e")
    selected_background gs_img("nav_sel", 9, "#3b6cf055")
    xfill True
    padding (14, 9)


screen gamesmith_hotkey():
    zorder 90
    key "K_F10" action ToggleScreen("gamesmith_menu")

init python:
    if "gamesmith_hotkey" not in config.overlay_screens:
        config.overlay_screens.append("gamesmith_hotkey")


screen gamesmith_menu():
    zorder 100
    modal True
    style_prefix "gs"
    key "K_ESCAPE" action Hide("gamesmith_menu")
    $ gs_zoom = min(1.0, config.screen_width / 1040.0, config.screen_height / 700.0)

    on "show" action Function(renpy.show_layer_at, [gs_blur], layer="master")
    on "hide" action Function(renpy.show_layer_at, [], layer="master")
    on "replaced" action Function(renpy.show_layer_at, [], layer="master")
    add "#05060980"

    frame:
        style "gs_frame"
        at Transform(zoom=gs_zoom)
        background Fixed(gs_img("window", 16, "#0b0d12dd"),
                         (Transform("gamesmith_ui/iso.png", alpha=0.5, xalign=0.5, yalign=0.5)
                          if renpy.loadable("gamesmith_ui/iso.png") else Null()))
        xalign 0.5
        yalign 0.5
        xsize 1000
        ysize 660

        vbox:
            spacing 0

            frame:
                background None
                xfill True
                padding (18, 14)
                hbox:
                    spacing 14
                    text "GameSmith" style "gs_head"
                    text "Ren'Py · F10 / Esc" style "gs_dim" yalign 0.6
                    null width 20
                    textbutton "Закрыть" action Hide("gamesmith_menu") style "gs_btn" text_style "gs_btn_text"

            hbox:
                spacing 0

                frame:
                    background gs_img("side", 14, "#06080c70")
                    xsize 210
                    ysize 560
                    padding (8, 10)
                    vbox:
                        spacing 2
                        for key, label in [("vars", "Переменные"), ("watch", "Что изменилось"),
                                           ("labels", "Перейти по сюжету"), ("unlock", "Открыть всё"),
                                           ]:
                            textbutton label:
                                style "gs_nav"
                                text_style "gs_btn_text"
                                action [SetVariable("gamesmith.section", key),
                                        SetVariable("gs_query", "")]
                                selected gamesmith.section == key

                frame:
                    background None
                    xsize 790
                    ysize 560
                    padding (18, 14)
                    use gamesmith_body


screen gamesmith_body():
    style_prefix "gs"
    vbox:
        spacing 10

        if gamesmith.section == "vars":
            text "Переменные игры" style "gs_head"
            text "Числа, флаги и короткие строки. Внутренности движка скрыты." style "gs_dim"
            use gamesmith_search
            $ rows = gamesmith.filtered()
            text ("Показано: %d" % len(rows)) style "gs_dim"
            viewport:
                ysize 400
                mousewheel True
                scrollbars "vertical"
                vbox:
                    spacing 1
                    for nm, val in rows[:300]:
                        hbox:
                            spacing 8
                            xfill True
                            text nm style "gs_text" xsize 330
                            text gamesmith.unicode_safe(val) style "gs_dim" xsize 170
                            if isinstance(val, bool):
                                textbutton ("ДА" if val else "НЕТ"):
                                    style "gs_btn" text_style "gs_btn_text"
                                    action Function(gamesmith.setvar, nm, not val)
                            elif isinstance(val, (int, float)):
                                textbutton "−10" style "gs_btn" text_style "gs_btn_text" action Function(gamesmith.bump, nm, -10)
                                textbutton "+10" style "gs_btn" text_style "gs_btn_text" action Function(gamesmith.bump, nm, 10)
                                textbutton "+1000" style "gs_btn" text_style "gs_btn_text" action Function(gamesmith.bump, nm, 1000)
                            textbutton "задать…":
                                style "gs_btn" text_style "gs_btn_text"
                                action Function(renpy.invoke_in_new_context, gamesmith.ask_value, nm)

        elif gamesmith.section == "watch":
            text "Что изменилось" style "gs_head"
            text "Сними слепок, поиграй немного и вернись — увидишь, какие переменные дёрнулись. Так находят нужный флаг, не зная его имени." style "gs_dim"
            hbox:
                spacing 8
                textbutton "снять слепок" style "gs_btn" text_style "gs_btn_text" action Function(gamesmith.take_snapshot)
            $ d = gamesmith.diff()
            if gamesmith.snapshot is None:
                text "Слепок ещё не снят." style "gs_dim"
            elif not d:
                text "С момента слепка ничего не поменялось." style "gs_dim"
            else:
                text ("Изменилось: %d" % len(d)) style "gs_dim"
                viewport:
                    ysize 380
                    mousewheel True
                    scrollbars "vertical"
                    vbox:
                        for nm, was, now in d[:200]:
                            hbox:
                                spacing 8
                                xfill True
                                text nm style "gs_text" xsize 330
                                text ("%s → %s" % (gamesmith.unicode_safe(was), gamesmith.unicode_safe(now))) style "gs_dim"

        elif gamesmith.section == "labels":
            text "Перейти по сюжету" style "gs_head"
            text "Прыжок к метке. Учти: это переход, а не загрузка — часть переменных останется как есть." style "gs_dim"
            use gamesmith_search
            $ ls = gamesmith.labels()
            text ("Меток: %d" % len(ls)) style "gs_dim"
            viewport:
                ysize 400
                mousewheel True
                scrollbars "vertical"
                vbox:
                    spacing 1
                    for nm in ls[:300]:
                        hbox:
                            xfill True
                            spacing 8
                            text nm style "gs_text" xsize 560
                            textbutton "перейти":
                                style "gs_btn" text_style "gs_btn_text"
                                action [Hide("gamesmith_menu"), Jump(nm)]

        elif gamesmith.section == "unlock":
            text "Открыть всё" style "gs_head"
            text "Галереи, сцены и концовки в Ren'Py обычно хранятся как флаги в persistent. Кнопка включает все выключенные." style "gs_dim"
            hbox:
                spacing 8
                textbutton "открыть галереи и сцены":
                    style "gs_btn" text_style "gs_btn_text"
                    action Function(gamesmith.unlock_persistent)
            text "Изменения в persistent сохраняются сразу и действуют во всех сохранениях." style "gs_dim"


        if gamesmith.status:
            null height 6
            text gamesmith.status style "gs_dim"


screen gamesmith_search():
    style_prefix "gs"
    hbox:
        spacing 8
        text "Поиск:" style "gs_dim" yalign 0.5
        frame:
            background gs_img("input", 9, "#0a0c12dd")
            padding (11, 7)
            xsize 420
            input:
                value VariableInputValue("gs_query", returnable=False)
                length 40
                color "#e7e9ee"
                size 17
        textbutton "сбросить":
            style "gs_btn" text_style "gs_btn_text"
            action SetVariable("gs_query", "")
