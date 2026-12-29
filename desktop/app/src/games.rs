
use crate::daemon::Client;
use crate::{AppWindow, GameCheat, GameLine, GameMod, GameTile, Games};
use serde_json::{Value, json};
use slint::{Color, ComponentHandle, Image, Model, ModelRc, SharedString, VecModel};
use std::cell::RefCell;
use std::collections::HashMap;

#[derive(Default)]
struct State {
    cards: Vec<Value>,
    art: HashMap<String, (Image, bool)>,
    loaded: bool,
    loading: bool,
}

thread_local! {
    static CHEAT_BACKEND: RefCell<String> = const { RefCell::new(String::new()) };
    static ST: RefCell<State> = RefCell::new(State::default());
}

fn s(x: impl AsRef<str>) -> SharedString {
    SharedString::from(x.as_ref())
}

fn tint(engine: &str) -> Color {
    let e = engine.to_lowercase();
    let rgb = if e.contains("unity") {
        (0x6c, 0x8c, 0xff)
    } else if e.contains("unreal") {
        (0x9a, 0x7c, 0xff)
    } else if e.contains("rpg maker") {
        (0xe0, 0x8a, 0x6a)
    } else if e.contains("ren'py") || e.contains("renpy") {
        (0xe4, 0x7a, 0xb0)
    } else if e.contains("godot") {
        (0x5c, 0xb8, 0xd8)
    } else if e.contains("gamemaker") {
        (0x7c, 0xd0, 0x9a)
    } else {
        (0xb8, 0x9a, 0xe8)
    };
    Color::from_rgb_u8(rgb.0, rgb.1, rgb.2)
}

fn hours(minutes: i64) -> String {
    match minutes {
        0 => String::new(),
        m if m < 60 => format!("{m} мин"),
        m if m % 60 == 0 => format!("{} ч", m / 60),
        m => format!("{} ч {} мин", m / 60, m % 60),
    }
}

fn run_words(run: &str) -> &'static str {
    match run {
        "steam" => "через Steam",
        "native" => "родная Linux",
        "proton" => "Proton",
        "wine" => "Wine",
        _ => "",
    }
}

fn keep(card: &Value, filter: &str, query: &str) -> bool {
    let steam = !card["appid"].as_str().unwrap_or("").is_empty();
    let ok = match filter {
        "steam" => steam,
        "own" => !steam,
        "recent" => {
            card["last_played"].as_f64().unwrap_or(0.0) > 0.0
                || card["minutes"].as_i64().unwrap_or(0) > 0
        }
        _ => true,
    };
    let q = query.trim().to_lowercase();
    ok && (q.is_empty()
        || format!(
            "{} {}",
            card["name"].as_str().unwrap_or(""),
            card["engine"].as_str().unwrap_or("")
        )
        .to_lowercase()
        .contains(&q))
}

fn engine_of(card: &Value) -> &str {
    let e = card["engine"].as_str().unwrap_or("");
    if e.starts_with("неизвестн") {
        ""
    } else {
        e
    }
}

fn tile(card: &Value, art: Option<&(Image, bool)>) -> GameTile {
    let engine = engine_of(card);
    let run = run_words(card["run"].as_str().unwrap_or(""));
    GameTile {
        key: s(card["key"].as_str().unwrap_or("")),
        name: s(card["name"].as_str().unwrap_or("")),
        sub: s(match (engine.is_empty(), run.is_empty()) {
            (_, true) => engine.to_string(),
            (true, false) => run.to_string(),
            _ => format!("{engine} · {run}"),
        }),
        time: s(hours(card["minutes"].as_i64().unwrap_or(0))),
        img: art.map(|a| a.0.clone()).unwrap_or_default(),
        has_img: art.is_some(),
        icon: art.is_some_and(|a| a.1),
        tint: tint(engine),
    }
}

fn redraw(app: &AppWindow) {
    let g = app.global::<Games>();
    let (filter, query) = (g.get_filter().to_string(), g.get_query().to_string());
    let (tiles, total) = ST.with(|st| {
        let st = st.borrow();
        let tiles: Vec<GameTile> = st
            .cards
            .iter()
            .filter(|c| keep(c, &filter, &query))
            .map(|c| tile(c, st.art.get(c["key"].as_str().unwrap_or(""))))
            .collect();
        (tiles, st.cards.len())
    });
    g.set_note(s(if total == 0 {
        "В библиотеке GameSmith пока пусто — добавь папку с играми в лаунчере.".to_string()
    } else if tiles.len() == total {
        format!("Игр: {total}")
    } else {
        format!("{} из {total}", tiles.len())
    }));
    g.set_tiles(ModelRc::new(VecModel::from(tiles)));
}

pub fn opened(app: &AppWindow, client: &Client) {
    if ST.with(|st| st.borrow().loaded) {
        redraw(app);
    } else {
        load(app, client);
    }
}

fn load(app: &AppWindow, client: &Client) {
    if ST.with(|st| std::mem::replace(&mut st.borrow_mut().loading, true)) {
        return;
    }
    app.global::<Games>()
        .set_note(s("Загружаю библиотеку GameSmith…"));
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let got = client.get("/api/gamesmith?view=cards");
        let _ = weak.upgrade_in_event_loop(move |app| {
            ST.with(|st| st.borrow_mut().loading = false);
            let cards = match got {
                Ok(d) if d.get("error").is_none() => {
                    d["cards"].as_array().cloned().unwrap_or_default()
                }
                Ok(d) => {
                    let why = d["error"].as_str().unwrap_or("?").to_string();
                    return app
                        .global::<Games>()
                        .set_note(s(format!("GameSmith не ответил: {why}")));
                }
                Err(e) => {
                    return app
                        .global::<Games>()
                        .set_note(s(format!("Демон не ответил: {e}")));
                }
            };
            ST.with(|st| {
                let mut st = st.borrow_mut();
                st.cards = cards.clone();
                st.loaded = true;
            });
            redraw(&app);
            crate::game_feed::refresh(&app);
            covers(&app, cards);
        });
    });
}

fn covers(app: &AppWindow, cards: Vec<Value>) {
    let todo: Vec<(String, String, bool)> = ST.with(|st| {
        let st = st.borrow();
        cards
            .iter()
            .filter_map(|c| {
                let key = c["key"].as_str()?.to_string();
                if st.art.contains_key(&key) {
                    return None;
                }
                let capsule = c["capsule"].as_str().unwrap_or("");
                let icon = c["icon"].as_str().unwrap_or("");
                if !capsule.is_empty() {
                    Some((key, capsule.to_string(), false))
                } else if !icon.is_empty() {
                    Some((key, icon.to_string(), true))
                } else {
                    None
                }
            })
            .collect()
    });
    let weak = app.as_weak();
    std::thread::spawn(move || {
        for chunk in todo.chunks(8) {
            let done: Vec<(String, crate::imagine::Pixels, bool)> = chunk
                .iter()
                .filter_map(|(key, path, icon)| {
                    Some((key.clone(), crate::imagine::load(path, 360, 540)?, *icon))
                })
                .collect();
            let _ = weak.upgrade_in_event_loop(move |app| {
                ST.with(|st| {
                    let mut st = st.borrow_mut();
                    for (key, px, icon) in done {
                        st.art.insert(key, (Image::from_rgba8(px), icon));
                    }
                });
                let g = app.global::<Games>();
                let tiles = g.get_tiles();
                ST.with(|st| {
                    let st = st.borrow();
                    for i in 0..tiles.row_count() {
                        let Some(mut t) = tiles.row_data(i) else {
                            continue;
                        };
                        if t.has_img {
                            continue;
                        }
                        if let Some((img, icon)) = st.art.get(t.key.as_str()) {
                            t.img = img.clone();
                            t.has_img = true;
                            t.icon = *icon;
                            tiles.set_row_data(i, t);
                        }
                    }
                });
                crate::game_feed::refresh(&app);
            });
        }
    });
}

fn card_of(key: &str) -> Option<Value> {
    ST.with(|st| {
        st.borrow()
            .cards
            .iter()
            .find(|c| c["key"].as_str() == Some(key))
            .cloned()
    })
}

pub(crate) fn find_card(name: &str, appid: &str) -> Option<(String, Option<(Image, bool)>)> {
    ST.with(|st| {
        let st = st.borrow();
        let c = st
            .cards
            .iter()
            .find(|c| !appid.is_empty() && c["appid"].as_str() == Some(appid))
            .or_else(|| {
                st.cards.iter().find(|c| {
                    !name.is_empty()
                        && c["name"]
                            .as_str()
                            .is_some_and(|n| n.eq_ignore_ascii_case(name))
                })
            })?;
        let key = c["key"].as_str()?.to_string();
        let art = st.art.get(&key).cloned();
        Some((key, art))
    })
}

pub(crate) fn open_card(app: &AppWindow, client: &Client, key: &str) {
    app.set_play_tab(2);
    opened(app, client);
    open_sheet(app, client, key);
}

pub(crate) fn play_card(app: &AppWindow, client: &Client, key: &str) {
    if let Some(c) = card_of(key) {
        let query = match c["appid"].as_str().filter(|a| !a.is_empty()) {
            Some(appid) => format!("steam:{appid}"),
            None => key.to_string(),
        };
        play(app, client, query, false, "ask");
    }
}

pub(crate) fn ensure_cards(app: &AppWindow, client: &Client) {
    if !ST.with(|st| st.borrow().loaded) {
        load(app, client);
    }
}

fn query_of(card: &Value) -> String {
    match card["appid"].as_str().filter(|a| !a.is_empty()) {
        Some(appid) => format!("steam:{appid}"),
        None => card["name"].as_str().unwrap_or("").to_string(),
    }
}

fn facts(c: &Value) -> String {
    let mut rows = vec![format!(
        "Движок: {}{}",
        match engine_of(c) {
            "" => "не определён",
            e => e,
        },
        match run_words(c["run"].as_str().unwrap_or("")) {
            "" => String::new(),
            r => format!(" · запуск: {r}"),
        }
    )];
    let minutes = c["minutes"].as_i64().unwrap_or(0);
    let launches = c["launches"].as_i64().unwrap_or(0);
    rows.push(match (minutes, launches) {
        (0, 0) => "Ещё не запускалась через GameSmith.".to_string(),
        (0, n) => format!("Запусков: {n}"),
        (m, n) => format!("Наиграно: {} · запусков: {n}", hours(m)),
    });
    let (mods, on) = (
        c["mods"].as_i64().unwrap_or(0),
        c["mods_on"].as_i64().unwrap_or(0),
    );
    if mods > 0 {
        rows.push(format!("Модов: {mods}, включено {on}"));
    }
    if let Some(appid) = c["appid"].as_str().filter(|a| !a.is_empty()) {
        rows.push(format!("Steam App ID {appid}"));
    }
    rows.join("\n")
}

fn open_sheet(app: &AppWindow, client: &Client, key: &str) {
    let Some(c) = card_of(key) else { return };
    let g = app.global::<Games>();
    if g.get_s_key().as_str() != key {
        crate::game_mods::reset(app);
        crate::game_mem::reset(app);
        g.set_s_mod_open(s(""));
    }
    g.set_s_key(s(key));
    g.set_s_name(s(c["name"].as_str().unwrap_or("")));
    g.set_s_facts(s(facts(&c)));
    g.set_s_note(s(c["last_note"].as_str().unwrap_or("")));
    g.set_s_tint(tint(c["engine"].as_str().unwrap_or("")));
    g.set_s_protected(c["protected"].as_bool().unwrap_or(false));
    g.set_s_has_hero(false);
    g.set_s_has_logo(false);
    g.set_s_tab(s("about"));
    g.set_s_mods(ModelRc::default());
    g.set_s_launch(ModelRc::default());
    g.set_s_journal(ModelRc::default());
    g.set_s_draft(s(""));
    g.set_s_unity(cheats_tab(c["engine"].as_str().unwrap_or("")));
    g.set_s_cheat_items(ModelRc::default());
    g.set_s_opts(ModelRc::default());
    g.set_s_btns(ModelRc::default());
    g.set_s_cfg_note(s(""));
    g.set_s_cheat_note(s(""));
    let icon = ST.with(|st| {
        st.borrow()
            .art
            .get(key)
            .filter(|a| a.1)
            .map(|a| a.0.clone())
    });
    g.set_s_has_icon(icon.is_some());
    g.set_s_icon(icon.unwrap_or_default());
    g.set_open(true);
    detail(app, client, key.to_string(), "", String::new());
    let hero = c["hero"].as_str().unwrap_or("").to_string();
    let logo = c["logo"].as_str().unwrap_or("").to_string();
    let wanted = key.to_string();
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let hero = (!hero.is_empty())
            .then(|| crate::imagine::load(&hero, 1600, 600))
            .flatten();
        let logo = (!logo.is_empty())
            .then(|| crate::imagine::load(&logo, 800, 400))
            .flatten();
        let _ = weak.upgrade_in_event_loop(move |app| {
            let g = app.global::<Games>();
            if g.get_s_key().as_str() != wanted {
                return; // A different game is already open.
            }
            if let Some(px) = hero {
                g.set_s_hero(Image::from_rgba8(px));
                g.set_s_has_hero(true);
            }
            if let Some(px) = logo {
                g.set_s_logo(Image::from_rgba8(px));
                g.set_s_has_logo(true);
            }
        });
    });
}

fn mod_rows(d: &Value) -> Vec<GameMod> {
    let mods = d["mods"].as_array().cloned().unwrap_or_default();
    let n = mods.len();
    mods.iter()
        .enumerate()
        .map(|(i, m)| {
            let files = m["files"].as_i64().unwrap_or(0);
            let clash = m["conflicts"].as_i64().unwrap_or(0);
            let mut sub = format!("файлов: {files}");
            if clash > 0 {
                sub += &format!(" · пересекается с другими модами: {clash}");
            }
            let issue = m["issue"].as_str().unwrap_or("");
            if !issue.is_empty() {
                sub = format!("не загрузится как лежит · {sub}");
            }
            GameMod {
                id: s(m["id"].as_str().unwrap_or("")),
                name: s(m["name"].as_str().unwrap_or("")),
                on: m["enabled"].as_bool().unwrap_or(false),
                sub: s(sub),
                first: i == 0,
                last: i + 1 == n,
                more: s(mod_more(m, files)),
                issue: !issue.is_empty(),
            }
        })
        .collect()
}

fn mod_more(m: &Value, files: i64) -> String {
    let words = |k: &str| -> Vec<String> {
        m[k].as_array()
            .into_iter()
            .flatten()
            .filter_map(|x| x.as_str().map(str::to_string))
            .collect()
    };
    let mut out = Vec::new();
    if let Some(issue) = m["issue"].as_str().filter(|x| !x.is_empty()) {
        out.push(issue.to_string());
    }
    let clash = words("clash_with");
    if !clash.is_empty() {
        out.push(format!(
            "Делит файлы с: {} — побеждает тот, что ниже в списке.",
            clash.join(", ")
        ));
    }
    let paths = words("paths");
    if !paths.is_empty() {
        let more = files - paths.len() as i64;
        out.push(
            paths.join("\n")
                + &if more > 0 {
                    format!("\n…и ещё {more}")
                } else {
                    String::new()
                },
        );
    }
    out.join("\n")
}

fn launch_rows(d: &Value) -> Vec<GameLine> {
    let warn = d["warnings"]
        .as_array()
        .into_iter()
        .flatten()
        .map(|w| GameLine {
            title: s(w.as_str().unwrap_or("")),
            body: s(""),
            warn: true,
        });
    let plan = d["launch"]
        .as_array()
        .into_iter()
        .flatten()
        .map(|r| GameLine {
            title: s(r["what"].as_str().unwrap_or("")),
            body: s(r["why"].as_str().unwrap_or("")),
            warn: false,
        });
    warn.chain(plan).collect()
}

fn journal_rows(d: &Value) -> Vec<GameLine> {
    let mut rows: Vec<(f64, GameLine)> = Vec::new();
    for n in d["notes"].as_array().into_iter().flatten() {
        let at = n["created"].as_f64().unwrap_or(0.0);
        rows.push((
            at,
            GameLine {
                title: s(crate::panels::when(at)),
                body: s(n["text"].as_str().unwrap_or("")),
                warn: false,
            },
        ));
    }
    for x in d["sessions"].as_array().into_iter().flatten() {
        let at = x["started"].as_f64().unwrap_or(0.0);
        let body = match (
            x["state"].as_str().unwrap_or(""),
            hours(x["minutes"].as_i64().unwrap_or(0)),
        ) {
            ("running" | "starting", _) => "Игра идёт сейчас".to_string(),
            ("ended", t) if !t.is_empty() => format!("Сыграно {t}"),
            ("ended", _) => "Запуск меньше минуты".to_string(),
            _ => "Запуск прервался".to_string(),
        };
        rows.push((
            at,
            GameLine {
                title: s(crate::panels::when(at)),
                body: s(body),
                warn: false,
            },
        ));
    }
    rows.sort_by(|a, b| b.0.total_cmp(&a.0));
    rows.into_iter().map(|r| r.1).collect()
}

pub(crate) fn show_detail(app: &AppWindow, d: &Value) {
    crate::game_mods::show(app, d);
    let g = app.global::<Games>();
    g.set_s_mods(ModelRc::new(VecModel::from(mod_rows(d))));
    g.set_s_launch(ModelRc::new(VecModel::from(launch_rows(d))));
    let journal = journal_rows(d);
    g.set_s_status(s(
        if journal.is_empty() && g.get_s_tab().as_str() == "journal" {
            "Записей пока нет — первая заметка ляжет сюда."
        } else {
            ""
        },
    ));
    g.set_s_journal(ModelRc::new(VecModel::from(journal)));
}

fn detail(app: &AppWindow, client: &Client, key: String, op: &str, arg: String) {
    let g = app.global::<Games>();
    if g.get_s_busy() && !op.is_empty() {
        return;
    }
    g.set_s_busy(true);
    g.set_s_status(s(if op.is_empty() {
        "загружаю…"
    } else {
        "записываю…"
    }));
    let weak = app.as_weak();
    let c = client.clone();
    let op = op.to_string();
    std::thread::spawn(move || {
        let got = if op.is_empty() {
            c.get(&format!(
                "/api/gamesmith?view=detail&q={}",
                crate::daemon::enc(&key)
            ))
        } else {
            c.post(
                "/api/control",
                json!({"action": "gamesmith_game", "op": op, "root": key, "arg": arg}),
            )
        };
        let _ = weak.upgrade_in_event_loop(move |app| {
            let g = app.global::<Games>();
            g.set_s_busy(false);
            if g.get_s_key().as_str() != key {
                return; // A different game is already open.
            }
            match got {
                Ok(d) if d.get("error").is_none() => {
                    if op == "note" {
                        g.set_s_draft(s(""));
                    }
                    show_detail(&app, &d);
                }
                Ok(d) => g.set_s_status(s(format!(
                    "Не вышло: {}",
                    d["error"].as_str().unwrap_or("?")
                ))),
                Err(e) => g.set_s_status(s(format!("Демон не ответил: {e}"))),
            }
        });
    });
}

fn reach_words(reach: &str) -> String {
    match reach.split_once(':') {
        Some(("singleton", name)) => format!("через {name}"),
        Some(("from", path)) => format!("цепочкой {}", path.replace('/', ".")),
        Some(("key", key)) => key.to_string(),
        _ if reach == "static" => "общее поле".to_string(),
        _ => "объект в сцене".to_string(),
    }
}

fn cheat_ask(name: &str, key: &str, backend: &str) -> String {
    let (what, source) = if backend == "ue4ss" {
        (
            "меню UE4SS (Ctrl+1…Ctrl+0, команда «gs»)",
            "выписку полей из игры",
        )
    } else {
        ("чит-меню F10", "код игры")
    };
    format!(
        "Разбери {source} «{name}» (папка {key}) и собери ей {what}. Начни с gamesmith_unity_code \
         (карта), поищи деньги, здоровье, выносливость, ману, опыт, уровень, бессмертие и всё, что \
         полезно игроку; загляни в ключевые классы. Нашла поле — сразу добавляй пункт gamesmith_unity_cheat (понятные \
         русские названия; цены в магазине, подсказки и чужие объекты не бери; только найденное через gamesmith_unity_code, \
         в файлы игры не лезь) и собери меню gamesmith_unity_menu install. В конце коротко скажи, что вошло и почему."
    )
}

fn cheats_tab(engine: &str) -> bool {
    let e = engine.to_lowercase();
    e.contains("unity") || e.contains("unreal")
}

fn cheat_rows(d: &Value) -> Vec<GameCheat> {
    d["cheats"]
        .as_array()
        .into_iter()
        .flatten()
        .map(|c| {
            let kind = match c["kind"].as_str().unwrap_or("") {
                "freeze" => "держать",
                "add" => "прибавить",
                "call" => "вызвать",
                "toggle" => "переключить",
                _ => "задать",
            };
            let value = if c["kind"] == "call" || c["kind"] == "toggle" {
                String::new()
            } else {
                format!(" {}", c["value"].as_f64().unwrap_or(0.0))
            };
            GameCheat {
                cls: s(c["type"].as_str().unwrap_or("")),
                field: s(c["field"].as_str().unwrap_or("")),
                title: s(c["label"].as_str().unwrap_or("")),
                sub: s(format!(
                    "{kind}{value} · {}.{} · {}",
                    c["type"].as_str().unwrap_or(""),
                    c["field"].as_str().unwrap_or(""),
                    reach_words(c["reach"].as_str().unwrap_or(""))
                )),
                label: s(c["label"].as_str().unwrap_or("")),
            }
        })
        .collect()
}

fn cheat_note(backend: &str, phase: &str, interop: bool, loader: bool) -> &'static str {
    if backend == "ue4ss" {
        return match phase {
            "loaded" => {
                "Меню работает: Ctrl+1…Ctrl+0, в консоли игры «gs» — список, Ctrl+F6 или «gs dump» — выписать поля заново."
            }
            "installed" if interop => {
                "Меню стоит; в игре — Ctrl+1…Ctrl+0, в консоли «gs» — список. Новые пункты подхватываются на лету."
            }
            "installed" => {
                "Меню стоит. Запусти игру: как появится персонаж, мод выпишет его поля для Элизы."
            }
            _ if loader => {
                "UE4SS уже стоит — поставь меню, потом запусти игру: мод сам выпишет поля игрока для Элизы."
            }
            _ => {
                "Меню ещё не поставлено. Нужен UE4SS (вкладка «Настройки»); мод сам выпишет поля игрока при первом запуске."
            }
        };
    }
    match phase {
        "loaded" => "Меню загрузилось в игре — F10.",
        "installed" => {
            "Меню стоит; при следующем запуске игры — F10. Новые пункты видны без пересборки."
        }
        _ if backend == "il2cpp" && !interop => {
            "Меню ещё не поставлено. IL2CPP-игре нужен BepInEx 6 (вкладка «Настройки») и один раз запустить игру — он разберёт её код."
        }
        _ if backend == "il2cpp" => {
            "Меню ещё не поставлено. Код игры разобран (BepInEx 6) — можно собирать."
        }
        _ => "Меню ещё не поставлено. Нужен загрузчик модов BepInEx 5 (вкладка «Настройки»).",
    }
}

fn show_cheats(app: &AppWindow, d: &Value) {
    let g = app.global::<Games>();
    let items = cheat_rows(d);
    let phase = d["plugin"].as_str().unwrap_or("missing").to_string();
    let backend = d["backend"].as_str().unwrap_or("");
    CHEAT_BACKEND.with(|b| *b.borrow_mut() = backend.to_string());
    g.set_s_cheat_note(s(cheat_note(
        backend,
        &phase,
        d["interop"].as_bool().unwrap_or(false),
        d["ue4ss"].as_bool().unwrap_or(false),
    )));
    g.set_s_cheat_phase(s(phase));
    g.set_s_cheat_items(ModelRc::new(VecModel::from(items)));
    g.set_s_status(s(""));
}

fn cheats(app: &AppWindow, client: &Client, op: &str, arg: String) {
    let g = app.global::<Games>();
    if g.get_s_busy() {
        return;
    }
    let key = g.get_s_key().to_string();
    g.set_s_busy(true);
    g.set_s_status(s(match op {
        "" => "читаю код игры…",
        "cheat_install" => "собираю меню из DLL игры…",
        _ => "записываю…",
    }));
    let weak = app.as_weak();
    let c = client.clone();
    let op = op.to_string();
    std::thread::spawn(move || {
        let got = if op.is_empty() {
            c.get(&format!(
                "/api/gamesmith?view=cheats&q={}",
                crate::daemon::enc(&key)
            ))
        } else {
            c.post_slow(
                "/api/control",
                json!({"action": "gamesmith_game", "op": op, "root": key, "arg": arg}),
            )
        };
        let _ = weak.upgrade_in_event_loop(move |app| {
            let g = app.global::<Games>();
            g.set_s_busy(false);
            if g.get_s_key().as_str() != key {
                return;
            }
            match got {
                Ok(d) if d.get("error").is_none() => {
                    show_cheats(&app, &d);
                    if op == "cheat_install" {
                        crate::toast(&app, "Чит-меню собрано и поставлено — F10 в игре", false);
                    }
                }
                Ok(d) => g.set_s_status(s(format!(
                    "Не вышло: {}",
                    d["error"].as_str().unwrap_or("?")
                ))),
                Err(e) => g.set_s_status(s(format!("Демон не ответил: {e}"))),
            }
        });
    });
}

fn control(app: &AppWindow, client: &Client, query: String) {
    let weak = app.as_weak();
    let c = client.clone();
    std::thread::spawn(move || {
        let result = c.post(
            "/api/control",
            json!({"action": "gamesmith_open", "query": query}),
        );
        let _ = weak.upgrade_in_event_loop(move |app| match result {
            Ok(v) => crate::toast(&app, v["result"].as_str().unwrap_or(""), false),
            Err(e) => crate::toast(&app, &e, true),
        });
    });
}

fn play(app: &AppWindow, client: &Client, query: String, allow: bool, steam: &'static str) {
    let g = app.global::<Games>();
    if g.get_starting() || query.is_empty() {
        return;
    }
    g.set_ask_kind(s(""));
    g.set_starting(true);
    crate::toast(app, "Готовлю запуск…", false);
    let weak = app.as_weak();
    let c = client.clone();
    std::thread::spawn(move || {
        let result = c.post_slow("/api/control", json!({"action": "gamesmith_game", "op": "play", "root": query,
                                                        "arg": json!({"allow_download": allow, "steam": steam}).to_string()}));
        let _ = weak.upgrade_in_event_loop(move |app| {
            let g = app.global::<Games>();
            g.set_starting(false);
            match result {
                Ok(v) if v["need"].as_str().is_some_and(|k| !k.is_empty()) => {
                    g.set_ask_query(s(&query));
                    g.set_ask_text(s(v["text"].as_str().unwrap_or("")));
                    g.set_ask_kind(s(v["need"].as_str().unwrap_or("")));
                }
                Ok(v) => crate::toast(
                    &app,
                    &format!("Запускаю «{}».", v["name"].as_str().unwrap_or("игру")),
                    false,
                ),
                Err(e) => crate::toast(&app, &e, true),
            }
        });
    });
}

pub(crate) fn library_op(app: &AppWindow, client: &Client, op: &'static str, path: String) {
    let g = app.global::<Games>();
    g.set_note(s(match op {
        "lib_rescan" => "Пересканирую папки и Steam…",
        "lib_add_game" => "Смотрю, что это за игра…",
        "lib_remove_root" => "Убираю папку из поиска…",
        _ => "Ищу игры в папке…",
    }));
    let weak = app.as_weak();
    let c = client.clone();
    std::thread::spawn(move || {
        let got = c.post_slow(
            "/api/control",
            json!({"action": "gamesmith_game", "op": op, "root": "", "arg": path}),
        );
        let _ = weak.upgrade_in_event_loop(move |app| {
            let g = app.global::<Games>();
            g.set_note(s(""));
            match got {
                Ok(d) if d.get("error").is_none() => {
                    crate::toast(&app, d["message"].as_str().unwrap_or("Готово."), false);
                    ST.with(|st| st.borrow_mut().loaded = false);
                    load(&app, &c);
                    if app.get_play_tab() == 6 {
                        crate::game_feed::act(&app, &c, "v-reload", "");
                    }
                }
                Ok(d) => crate::toast(
                    &app,
                    &format!("Не вышло: {}", d["error"].as_str().unwrap_or("?")),
                    true,
                ),
                Err(e) => crate::toast(&app, &format!("Демон не ответил: {e}"), true),
            }
        });
    });
}

fn pick_library(app: &AppWindow, client: &Client, root: bool) {
    let weak = app.as_weak();
    let c = client.clone();
    std::thread::spawn(move || {
        let home = std::env::var("HOME").unwrap_or_default();
        let title = if root {
            "Где лежат игры?"
        } else {
            "Папка одной игры"
        };
        let Some(path) = rfd::FileDialog::new()
            .set_title(title)
            .set_directory(&home)
            .pick_folder()
        else {
            return;
        };
        let path = path.to_string_lossy().to_string();
        let _ = weak.upgrade_in_event_loop(move |app| {
            library_op(
                &app,
                &c,
                if root { "lib_add_root" } else { "lib_add_game" },
                path,
            );
        });
    });
}

pub fn wire(app: &AppWindow, client: Client) {
    let weak = app.as_weak();
    let mem_client = client.clone();
    app.global::<crate::Mem>().on_act(move |action, arg| {
        if let Some(app) = weak.upgrade() {
            crate::game_mem::act(&app, &mem_client, action.as_str(), arg.as_str());
        }
    });
    let weak = app.as_weak();
    let mods_client = client.clone();
    app.global::<crate::Mods>().on_act(move |action, arg| {
        if let Some(app) = weak.upgrade() {
            crate::game_mods::act(&app, &mods_client, action.as_str(), arg.as_str());
        }
    });
    let weak = app.as_weak();
    app.global::<Games>().on_act(move |action, arg| {
        let Some(app) = weak.upgrade() else { return };
        let g = app.global::<Games>();
        match action.as_str() {
            "opened" => opened(&app, &client),
            "mods" => {
                let (what, rest) = arg.split_once(':').unwrap_or((arg.as_str(), ""));
                crate::game_mods::act(&app, &client, what, rest);
            }
            "mem" => {
                let (what, rest) = arg.split_once(':').unwrap_or((arg.as_str(), ""));
                crate::game_mem::act(&app, &client, what, rest);
            }
            "refresh" => {
                ST.with(|st| st.borrow_mut().loaded = false);
                load(&app, &client);
            }
            "lib-add-root" | "lib-add-game" => {
                pick_library(&app, &client, action.as_str() == "lib-add-root")
            }
            "lib-rescan" => library_op(&app, &client, "lib_rescan", String::new()),
            "filter" => {
                g.set_filter(arg.clone());
                redraw(&app);
            }
            "query" => {
                g.set_query(arg.clone());
                redraw(&app);
            }
            "open" => open_sheet(&app, &client, &arg),
            "open-nth" => {
                let key = g
                    .get_tiles()
                    .row_data(arg.parse().unwrap_or(0))
                    .map(|t| t.key.to_string());
                if let Some(key) = key {
                    open_sheet(&app, &client, &key);
                }
            }
            "close" => g.set_open(false),
            "scroll" => g.set_s_scroll(-(arg.parse::<f32>().unwrap_or(0.0))),
            "tab" => {
                g.set_s_tab(arg.clone());
                if arg.as_str() == "cheats" {
                    cheats(&app, &client, "", String::new());
                    return;
                }
                if arg.as_str() == "mem" {
                    crate::game_mem::open(&app, &client);
                    return;
                }
                if arg.as_str() == "settings" {
                    crate::games_cfg::run(&app, &client, "", "");
                    return;
                }
                let empty = arg.as_str() == "journal"
                    && g.get_s_journal().row_count() == 0
                    && !g.get_s_busy();
                g.set_s_status(s(if empty {
                    "Записей пока нет — первая заметка ляжет сюда."
                } else {
                    ""
                }));
            }
            "opt" | "gdo" => crate::games_cfg::run(&app, &client, action.as_str(), arg.as_str()),
            "feed" => crate::game_feed::open(&app, &client, arg.parse().unwrap_or(4)),
            "v-sub" | "v-min" | "v-query" | "v-reload" | "steam-sync" | "steam-follow" | "row" => {
                crate::game_feed::act(&app, &client, action.as_str(), arg.as_str())
            }
            "reload-detail" => detail(&app, &client, g.get_s_key().to_string(), "", String::new()),
            "mod-on" | "mod-off" | "mod-up" | "mod-down" => {
                let op = action.as_str().replace('-', "_");
                detail(
                    &app,
                    &client,
                    g.get_s_key().to_string(),
                    &op,
                    arg.to_string(),
                );
            }
            "cheat-eliza" => {
                let backend = CHEAT_BACKEND.with(|b| b.borrow().clone());
                let ask = cheat_ask(&g.get_s_name(), &g.get_s_key(), &backend);
                g.set_open(false);
                app.set_page(1);
                app.invoke_send(s(ask));
            }
            "cheat-remove" => cheats(&app, &client, "cheat_remove", arg.to_string()),
            "cheat-install" => cheats(&app, &client, "cheat_install", String::new()),
            "note" => {
                if !arg.trim().is_empty() {
                    detail(
                        &app,
                        &client,
                        g.get_s_key().to_string(),
                        "note",
                        arg.to_string(),
                    );
                }
            }
            "launcher" => control(&app, &client, String::new()),
            "in-launcher" => {
                if let Some(c) = card_of(&arg) {
                    control(&app, &client, query_of(&c));
                }
            }
            "play" => play_card(&app, &client, &arg),
            "play-yes" => {
                let query = g.get_ask_query().to_string();
                match arg.as_str() {
                    "download" => play(&app, &client, query, true, "ask"),
                    "close" => play(&app, &client, query, true, "close"),
                    _ => play(&app, &client, query, true, "keep"),
                }
            }
            "play-no" => {
                g.set_ask_kind(s(""));
                crate::toast(
                    &app,
                    "Запуск отменён — в папке игры ничего не менялось.",
                    false,
                );
            }
            "folder" => {
                if std::path::Path::new(arg.as_str()).is_dir() {
                    let _ = std::process::Command::new("xdg-open")
                        .arg(arg.as_str())
                        .spawn();
                }
            }
            "talk" => {
                if let Some(c) = card_of(&arg) {
                    g.set_open(false);
                    app.set_page(1);
                    app.invoke_append_draft(s(format!(
                        "Давай поговорим про «{}». ",
                        c["name"].as_str().unwrap_or("")
                    )));
                }
            }
            _ => {}
        }
    });
}

#[cfg(test)]
mod tests {
    use super::{
        cheat_ask, cheat_note, cheat_rows, cheats_tab, hours, journal_rows, keep, launch_rows,
        mod_rows,
    };
    use serde_json::json;

    #[test]
    fn il2cpp_note_asks_for_bepinex6_and_first_run() {
        assert!(cheat_note("il2cpp", "missing", false, false).contains("BepInEx 6"));
        assert!(cheat_note("il2cpp", "missing", false, false).contains("один раз"));
        assert!(!cheat_note("il2cpp", "missing", true, false).contains("один раз"));
        assert!(cheat_note("mono", "missing", false, false).contains("BepInEx 5"));
        assert_eq!(
            cheat_note("il2cpp", "loaded", true, false),
            cheat_note("mono", "loaded", false, false)
        );
    }

    #[test]
    fn unreal_menu_rows_and_note() {
        let d = json!({"cheats": [{"label": "Бессмертие", "type": "pawn", "field": "bGodMode", "kind": "toggle", "value": 0, "reach": "key:Ctrl+1"}]});
        let rows = cheat_rows(&d);
        assert_eq!(rows[0].sub, "переключить · pawn.bGodMode · Ctrl+1");
        assert!(cheat_note("ue4ss", "missing", false, false).contains("Нужен UE4SS"));
        assert!(cheat_note("ue4ss", "missing", false, true).contains("уже стоит"));
        assert!(cheat_note("ue4ss", "installed", false, false).contains("выпишет"));
        assert!(cheat_note("ue4ss", "loaded", true, false).contains("Ctrl+1"));
        assert!(
            cheats_tab("Unreal Engine 5") && cheats_tab("Unity") && !cheats_tab("RPG Maker MZ")
        );
        let ue = cheat_ask("TODS", "/g", "ue4ss");
        assert!(ue.contains("Ctrl+1") && ue.contains("выписку полей") && !ue.contains("F10"));
        assert!(cheat_ask("Fias", "/f", "mono").contains("чит-меню F10"));
    }

    #[test]
    fn filters_and_search() {
        let steam = json!({"name": "Abiotic Factor", "engine": "Unreal Engine", "appid": "427410", "minutes": 0});
        let own = json!({"name": "Свежая", "engine": "RPG Maker MZ", "appid": "", "minutes": 40});
        assert!(keep(&steam, "steam", "") && !keep(&own, "steam", ""));
        assert!(keep(&own, "own", "") && !keep(&steam, "own", ""));
        assert!(keep(&own, "recent", "") && !keep(&steam, "recent", ""));
        assert!(
            keep(&steam, "all", "unreal")
                && keep(&own, "all", "свеж")
                && !keep(&own, "all", "unity")
        );
    }

    #[test]
    fn journal_merges_notes_and_sessions_newest_first() {
        let d = json!({"notes": [{"created": 300.0, "text": "у моста"}],
                       "sessions": [{"started": 400.0, "minutes": 75, "state": "ended"},
                                    {"started": 100.0, "minutes": 0, "state": "interrupted"}]});
        let rows: Vec<String> = journal_rows(&d)
            .iter()
            .map(|r| r.body.to_string())
            .collect();
        assert_eq!(rows, ["Сыграно 1 ч 15 мин", "у моста", "Запуск прервался"]);
    }

    #[test]
    fn mods_keep_order_and_edges() {
        let d = json!({"mods": [{"id": "a", "name": "A", "enabled": true, "files": 2, "conflicts": 1},
                                {"id": "b", "name": "B", "enabled": false, "files": 1, "conflicts": 0}]});
        let m = mod_rows(&d);
        assert!(m[0].first && !m[0].last && m[1].last && m[0].on && !m[1].on);
        assert!(m[0].sub.contains("пересекается"));
        let l = launch_rows(
            &json!({"warnings": ["нет Proton"], "launch": [{"what": "gamescope", "why": "окно"}]}),
        );
        assert!(l[0].warn && !l[1].warn && l[1].body == "окно");
    }

    #[test]
    fn cheat_rows_say_kind_and_reach() {
        let d = json!({"cheats": [{"label": "Деньги", "type": "Game.Player", "field": "money", "kind": "freeze", "value": 5, "reach": "singleton:Instance"},
                                  {"label": "Монеты", "type": "Game.Wallet", "field": "coins", "kind": "set", "value": 9, "reach": "from:Game.GameManager/Instance/wallet"},
                                  {"label": "+1000", "type": "Game.Player", "field": "AddMoney", "kind": "call", "value": 1000, "reach": "object"}]});
        let rows = cheat_rows(&d);
        assert!(rows[0].sub.starts_with("держать 5") && rows[0].sub.ends_with("через Instance"));
        assert!(
            rows[1]
                .sub
                .contains("цепочкой Game.GameManager.Instance.wallet")
        );
        assert!(rows[2].sub.starts_with("вызвать ·"));
    }

    #[test]
    fn hours_in_words() {
        assert_eq!(hours(0), "");
        assert_eq!(hours(40), "40 мин");
        assert_eq!(hours(120), "2 ч");
        assert_eq!(hours(256), "4 ч 16 мин");
    }
}
