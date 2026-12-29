"""Standalone Steam library and personal game journal."""


def open_window(lib, selection="", play=False):
    import tkinter as tk
    from tkinter import ttk

    from .cli import resolve

    strings = {
        "ru": "Библиотека|Найти игру|Играть|Заметка|Сохранить|Сеансы|мин|Запрос передан Steam|Игры не найдены",
        "en": "Library|Search games|Play|Note|Save|Sessions|min|Launch requested from Steam|No matching games",
        "zh": "游戏库|搜索游戏|开始游戏|笔记|保存|游戏记录|分钟|已向 Steam 发送启动请求|未找到游戏",
        "ja": "ライブラリ|ゲームを検索|プレイ|メモ|保存|セッション|分|Steam に起動を依頼しました|ゲームが見つかりません",
    }
    t = strings.get(lib.locale, strings["en"]).split("|")
    try:
        win = tk.Tk()
    except tk.TclError as e:
        raise RuntimeError("GameSmith requires a desktop display") from e
    win.title("GameSmith")
    win.geometry("920x560")
    win.minsize(690, 410)
    bg, side, ink, dim, accent = "#151321", "#211d32", "#f4efff", "#c5bbdf", "#c7a2ff"
    win.configure(bg=bg)
    win.columnconfigure(1, weight=1)
    win.rowconfigure(0, weight=1)
    left = tk.Frame(win, bg=side, padx=22, pady=24)
    left.grid(row=0, column=0, sticky="nsew")
    right = tk.Frame(win, bg=bg, padx=30, pady=26)
    right.grid(row=0, column=1, sticky="nsew")

    def heading(parent, value, size, color=ink):
        w = tk.Label(
            parent,
            text=value,
            bg=parent["bg"],
            fg=color,
            anchor="w",
            font=("TkDefaultFont", size, "bold"),
        )
        w.pack(fill="x", pady=(0, 10))
        return w

    heading(left, "GameSmith", 20, accent)
    heading(left, t[1], 11, dim)
    search = ttk.Entry(left)
    search.pack(fill="x")
    games = tk.Listbox(
        left,
        bg=side,
        fg=ink,
        width=28,
        highlightthickness=0,
        relief="flat",
        selectbackground=accent,
        selectforeground=bg,
        activestyle="none",
        exportselection=False,
        font=("TkDefaultFont", 12),
    )
    games.pack(fill="both", expand=True, pady=16)
    title = heading(right, t[0], 21)
    description = heading(right, "", 11, dim)
    status = tk.StringVar()
    selected = [None]
    rows = []

    def perform(op, arg=""):
        if selected[0]:
            try:
                lib.control(op, selected[0], arg)
                refresh()
                if op == "note":
                    note.delete(0, tk.END)
                status.set(t[7] if op == "play" else "")
            except (OSError, ValueError) as exc:
                status.set(str(exc))

    ttk.Button(right, text=t[2], command=lambda: perform("play")).pack(
        anchor="w", pady=6
    )
    tk.Label(right, bg=bg, fg=accent, textvariable=status).pack(anchor="w")
    heading(right, t[3], 12)
    bar = tk.Frame(right, bg=bg)
    bar.pack(fill="x")
    note = ttk.Entry(bar)
    note.pack(side="left", fill="x", expand=True)
    ttk.Button(bar, text=t[4], command=lambda: perform("note", note.get())).pack(
        side="left", padx=8
    )
    log = tk.Text(
        right,
        bg=bg,
        fg=dim,
        relief="flat",
        wrap="word",
        padx=5,
        pady=14,
        font=("TkDefaultFont", 12),
    )
    log.pack(fill="both", expand=True)

    def refresh(*_):
        status.set("")
        idx = games.curselection()
        selected[0] = rows[idx[0]]["key"] if idx else None
        log.configure(state="normal")
        log.delete("1.0", tk.END)
        title.configure(text=t[8])
        description.configure(text="")
        if selected[0]:
            info = lib.detail(selected[0])
            title.configure(text=info["name"])
            description.configure(
                text="  ·  ".join(
                    filter(None, (info["engine"], "Steam " + info["appid"]))
                )
            )
            for item in info["notes"]:
                log.insert(tk.END, "•  " + item["text"] + "\n\n")
            log.insert(tk.END, "\n" + t[5] + "\n")
            for session in info["sessions"]:
                log.insert(
                    tk.END, f"{session['state']}   ·   {session['minutes']} {t[6]}\n"
                )
        log.configure(state="disabled")

    def populate(*_):
        rows[:] = lib.cards(search.get())
        games.delete(0, tk.END)
        for card in rows:
            games.insert(tk.END, card["name"])
        if rows:
            games.selection_set(0)
        refresh()

    search.bind("<KeyRelease>", populate)
    games.bind("<<ListboxSelect>>", refresh)
    populate()
    if selection:
        key = resolve(lib, selection)
        idx = next(i for i, row in enumerate(rows) if row["key"] == key)
        games.selection_clear(0, tk.END)
        games.selection_set(idx)
        games.see(idx)
        refresh()
        if play:
            perform("play")
    win.mainloop()
