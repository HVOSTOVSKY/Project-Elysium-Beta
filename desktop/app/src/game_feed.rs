
use crate::daemon::Client;
use crate::{AppWindow, GameBtn, GameRow, Games};
use serde_json::{Value, json};
use slint::{ComponentHandle, ModelRc, SharedString, VecModel};
use std::cell::RefCell;

#[derive(Default)]
struct Feed {
    kind: i32,
    rows: Vec<Value>,
    steam: String,
    journal: String,
    system: String,
}

thread_local! {
    static ST: RefCell<Feed> = RefCell::new(Feed::default());
}

const SOURCES: [&str; 4] = [
    "https://store.steampowered.com/",
    "https://steamcommunity.com/",
    "https://www.gamerpower.com/",
    "https://endfield.gryphline.com/",
];

fn s(x: impl AsRef<str>) -> SharedString {
    SharedString::from(x.as_ref())
}

fn txt(v: &Value) -> String {
    v.as_str().unwrap_or("").to_string()
}

fn when(at: f64) -> String {
    if at <= 0.0 {
        return String::new();
    }
    chrono::DateTime::from_timestamp(at as i64, 0)
        .map(|t| {
            t.with_timezone(&chrono::Local)
                .format("%d.%m %H:%M")
                .to_string()
        })
        .unwrap_or_default()
}

fn icon(op: &str) -> &'static str {
    match op {
        "play" => "M7 4.5v15l12.5-7.5z",
        "install" | "pinstall" => "M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4M7 10l5 5 5-5M12 15V3",
        "visit" => {
            "M20 12v10H4V12M2 7h20v5H2zM12 22V7M12 7H7.5a2.5 2.5 0 0 1 0-5C11 2 12 7 12 7zM12 7h4.5a2.5 2.5 0 0 0 0-5C13 2 12 7 12 7z"
        }
        "verify" => {
            "M20 13c0 5-3.5 7.5-7.7 9a1 1 0 0 1-.6 0C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.2-2.7a1.2 1.2 0 0 1 1.6 0C14.5 3.8 17 5 19 5a1 1 0 0 1 1 1zM9 12l2 2 4-4"
        }
        "card" => {
            "M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8zM14 2v6h6M16 13H8M16 17H8M10 9H8"
        }
        "hint" => {
            "M9 18h6M10 22h4M15.1 14c.2-1 .6-1.7 1.4-2.5A4.7 4.7 0 0 0 18 8 6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.4 2.5"
        }
        "talk" => "M7.9 20A9 9 0 1 0 4 16.1L2 22z",
        "source" => "M15 3h6v6M10 14L21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6",
        "follow" => "M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9M10.3 21a1.9 1.9 0 0 0 3.4 0",
        "copy" => "M8 4h10a2 2 0 0 1 2 2v12M4 8h10a2 2 0 0 1 2 2v10H6a2 2 0 0 1-2-2z",
        "folder" => "M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
        "unroot" => "M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14M10 11v5M14 11v5",
        "trash" => "M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14",
        "auto" => "M21 12a9 9 0 1 1-2.6-6.4M21 3v6h-6",
        "unfollow" => {
            "M8.7 3A6 6 0 0 1 18 8c0 2 .2 3.7.6 5M17 17H3s3-2 3-9c0-.6.1-1.2.3-1.7M10.3 21a1.9 1.9 0 0 0 3.4 0M2 2l20 20"
        }
        _ => "",
    }
}

fn b(op: &str, i: usize, text: &str, main: bool) -> GameBtn {
    GameBtn {
        op: s(format!("{op}|{i}")),
        text: s(text),
        about: s(""),
        main,
        icon: s(icon(op)),
    }
}

fn view_of(kind: i32, sub: &str, min: i32) -> String {
    match kind {
        3 => format!("steam_{sub}"),
        4 => format!(
            "suggest{}",
            ["30", "60", "120", ""][min.clamp(0, 3) as usize]
        ),
        6 => {
            if sub == "system" {
                "system".into()
            } else {
                "proton".into()
            }
        }
        _ => sub.to_string(),
    }
}

fn steam_row(sub: &str, i: usize, item: &Value) -> (String, String, String, Vec<GameBtn>) {
    let name = txt(&item["name"]);
    let title = txt(&item["title"]);
    let appid = txt(&item["appid"]);
    let url = txt(&item["url"]);
    let (meta, mut body) = match sub {
        "installed" | "library" | "recommend" => {
            let minutes = item["minutes"].as_u64().unwrap_or(0);
            let state = if item["installed"].as_bool() == Some(true) {
                "установлена"
            } else {
                "в Steam"
            };
            (
                format!("{state} · {} ч {} мин", minutes / 60, minutes % 60),
                txt(&item["reason"]),
            )
        }
        "deals" => {
            let price = item["formatted_price"]
                .as_str()
                .filter(|p| !p.is_empty())
                .map(str::to_string)
                .unwrap_or_else(|| {
                    format!(
                        "{:.2} {}",
                        item["price"].as_f64().unwrap_or(0.0) / 100.0,
                        txt(&item["currency"])
                    )
                });
            let wish = if item["wishlist"].as_bool() == Some(true) {
                "в списке желаемого"
            } else {
                ""
            };
            (
                format!("−{}% · {price}", item["discount"].as_u64().unwrap_or(0)),
                wish.to_string(),
            )
        }
        "free" => (
            txt(&item["source"]),
            if item["confirmed"].as_bool() == Some(true) {
                "бесплатно навсегда при получении по акции".into()
            } else {
                "раздача ключей у организатора".into()
            },
        ),
        "news" => {
            let codes: Vec<&str> = item["codes"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(Value::as_str)
                .collect();
            let summary = txt(&item["summary"]);
            (
                name.clone(),
                if codes.is_empty() {
                    summary
                } else {
                    format!("Промокоды: {}\n{summary}", codes.join(", "))
                },
            )
        }
        "watch" => (
            (if item["live"].as_bool() == Some(true) {
                "сейчас в игре"
            } else if item["following"].as_bool() == Some(true) {
                "вручную"
            } else {
                "недавно играли"
            })
            .into(),
            String::new(),
        ),
        "alerts" => (when(item["created"].as_f64().unwrap_or(0.0)), name.clone()),
        _ => (String::new(), String::new()),
    };
    let mut btns = Vec::new();
    let offer = item["offer_ref"].as_str().filter(|r| !r.is_empty());
    if offer.is_some() {
        let check = &item["check"];
        match check["status"].as_str() {
            Some("checking") => body = "Проверяю цену в Steam…".into(),
            Some("confirmed") => {
                body = format!("Steam подтвердил скидку 100%. {}", txt(&check["message"]));
                btns.push(b("visit", i, "Открыть и забрать", true));
            }
            Some(_) => body = txt(&check["message"]),
            None => btns.push(b("verify", i, "Проверить в Steam", true)),
        }
        if offer.is_some_and(|r| r.starts_with("keys:")) && !url.is_empty() {
            btns.push(b("source", i, "Условия раздачи", false));
        }
    } else {
        if !appid.is_empty() && matches!(sub, "installed" | "library" | "recommend") {
            if item["installed"].as_bool() == Some(true) {
                if crate::games::find_card(&name, &appid).is_some() {
                    btns.push(b("play", i, "Играть", true));
                    btns.push(b("card", i, "Карточка", false));
                }
            } else {
                btns.push(b("install", i, "Установить", true));
            }
        }
        btns.push(b("talk", i, "Обсудить с Элизой", false));
        if !url.is_empty() {
            btns.push(b("source", i, "Источник", false));
        }
        if !appid.is_empty() {
            if item["following"].as_bool() == Some(true) {
                btns.push(b("unfollow", i, "Не отслеживать", false));
            } else if sub != "alerts" {
                btns.push(b("follow", i, "Отслеживать", false));
            }
        }
    }
    (
        if title.is_empty() { name } else { title },
        meta,
        body,
        btns,
    )
}

fn local_row(
    kind: i32,
    sub: &str,
    i: usize,
    item: &Value,
) -> (String, String, String, Vec<GameBtn>) {
    let name = txt(&item["name"]);
    let (meta, body) = if kind == 4 {
        let what = match item["kind"].as_str().unwrap_or("") {
            "continue" => "продолжить",
            "new" => "новое",
            "return" => "вернуться",
            _ => "пробовал",
        };
        let fits = match item["fits"].as_bool() {
            Some(true) => " · успеешь",
            Some(false) => " · надолго",
            None => "",
        };
        (format!("{what}{fits}"), txt(&item["why"]))
    } else if sub == "progress" {
        (
            when(item["created"].as_f64().unwrap_or(0.0)),
            txt(&item["text"]),
        )
    } else {
        let state = match item["state"].as_str().unwrap_or("") {
            "starting" => "запускается",
            "running" => "идёт",
            "ended" => "завершена",
            "failed" => "ошибка запуска",
            "interrupted" => "наблюдение прервано",
            "unconfirmed" => "запуск не подтверждён",
            _ => "состояние неизвестно",
        };
        let mut detail = state.to_string();
        if let Some(secs) = item["duration_seconds"].as_u64() {
            detail.push_str(&format!(" · {} мин {:02} с", secs / 60, secs % 60));
        }
        if let Some(code) = item["exit_code"].as_i64().filter(|&n| n != 0) {
            detail.push_str(&format!(" · код {code}"));
        }
        (when(item["started"].as_f64().unwrap_or(0.0)), detail)
    };
    let mut btns = Vec::new();
    if crate::games::find_card(&name, "").is_some() {
        if kind == 4 {
            btns.push(b("play", i, "Играть", true));
        }
        btns.push(b("card", i, "Карточка", false));
    }
    if kind == 4 || sub == "progress" {
        btns.push(b("hint", i, "Подсказка", false));
    }
    btns.push(b("talk", i, "Обсудить с Элизой", false));
    (name, meta, body, btns)
}

fn system_row(
    i: usize,
    item: &Value,
) -> (String, String, String, Vec<GameBtn>, &'static str, bool) {
    let name = txt(&item["name"]);
    let text = txt(&item["text"]);
    let ok = item["ok"].as_bool() == Some(true);
    const CHECK: &str = "M20 6L9 17l-5-5";
    const ALERT: &str = "M12 9v4M12 17h.01M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z";
    const CHIP: &str = "M4 5h16v11H4zM9 20h6M12 16v4";
    let mut btns = Vec::new();
    match item["kind"].as_str().unwrap_or("") {
        "tool" => {
            let hint = txt(&item["hint"]);
            let mut body = text;
            if !ok && !hint.is_empty() {
                body.push_str(&format!("\nУстановить: {hint}"));
                btns.push(b("copy", i, "Скопировать команду", false));
            }
            (
                name,
                (if ok { "есть" } else { "нет" }).into(),
                body,
                btns,
                if ok { CHECK } else { ALERT },
                !ok,
            )
        }
        "runtime" => (
            name,
            String::new(),
            text,
            btns,
            if ok { CHECK } else { ALERT },
            !ok,
        ),
        "root" => {
            btns.push(b("folder", i, "Открыть папку", false));
            btns.push(b("unroot", i, "Не искать здесь игры", false));
            (
                name,
                text,
                "папка, где GameSmith ищет игры".into(),
                btns,
                "M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
                false,
            )
        }
        "folder" => {
            btns.push(b("folder", i, "Открыть папку", false));
            (
                format!("Папка GameSmith: {name}"),
                String::new(),
                txt(&item["path"]),
                btns,
                "M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
                false,
            )
        }
        "kernel" => (name, "ядро".into(), String::new(), btns, CHIP, false),
        _ => (name, String::new(), String::new(), btns, CHIP, false),
    }
}

fn proton_row(
    i: usize,
    item: &Value,
) -> (String, String, String, Vec<GameBtn>, &'static str, bool) {
    const CHECK: &str = "M20 6L9 17l-5-5";
    const ALERT: &str = "M12 9v4M12 17h.01M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z";
    const BOX: &str = "M21 8l-9-5-9 5v8l9 5 9-5zM3 8l9 5 9-5M12 13v8";
    const NEW: &str = "M12 3v4M12 17v4M3 12h4M17 12h4M5.6 5.6l2.8 2.8M15.6 15.6l2.8 2.8M5.6 18.4l2.8-2.8M15.6 8.4l2.8-2.8";
    let name = txt(&item["name"]);
    let text = txt(&item["text"]);
    let size = item["size"].as_u64().unwrap_or(0);
    let put = if size > 0 {
        format!("Поставить · {size} МБ")
    } else {
        "Поставить".into()
    };
    let mut btns = Vec::new();
    match item["kind"].as_str().unwrap_or("") {
        "job" => {
            let (done, total) = (
                item["done"].as_u64().unwrap_or(0),
                item["total"].as_u64().unwrap_or(0),
            );
            match item["state"].as_str().unwrap_or("") {
                "running" => (format!("Ставлю {name}"), format!("{done} из {total} МБ"),
                              "Скачиваю, сверяю контрольную сумму и распаковываю. Steam увидит сборку после перезапуска.".into(),
                              btns, icon("install"), false),
                "failed" => (format!("{name} не поставился"), String::new(), text, btns, ALERT, true),
                _ => (format!("{name} установлен"), String::new(), text, btns, CHECK, false),
            }
        }
        "auto" => {
            let on = item["ok"].as_bool() == Some(true);
            btns.push(b(
                "auto",
                i,
                if on {
                    "Выключить: только сообщать"
                } else {
                    "Включить: ставить новые сборки самой"
                },
                false,
            ));
            ("Обновлять сам".into(), (if on { "включено" } else { "выключено" }).into(),
             (if on { "Раз в 6 часов проверяю GE-Proton и CachyOS и ставлю новую стабильную сборку сама — старые не трогаю." }
              else { "Раз в 6 часов проверяю GE-Proton и CachyOS и пишу в колокольчик, ставить — по твоей кнопке." }).into(),
             btns, icon("auto"), false)
        }
        "update" => {
            btns.push(b("pinstall", i, &put, true));
            let have = if text.is_empty() {
                "Этой семьи у тебя ещё нет.".into()
            } else {
                format!("Сейчас новейшая у тебя: {text}.")
            };
            (
                name,
                format!("{} · {}", txt(&item["label"]), txt(&item["published"])),
                format!("Вышла новая сборка. {have}"),
                btns,
                NEW,
                false,
            )
        }
        "advice" => {
            btns.push(b("pinstall", i, &put, true));
            (
                format!("{}: нужен {name}", txt(&item["game"])),
                "совет игре".into(),
                text,
                btns,
                ALERT,
                true,
            )
        }
        "build" => {
            let held: Vec<&str> = item["held"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(Value::as_str)
                .collect();
            let place = match item["where"].as_str().unwrap_or("") {
                "system" => "системная (пакет)",
                "valve" => "Valve",
                _ => "своя",
            };
            let body = if !held.is_empty() {
                format!("Держат: {}", held.join("; "))
            } else if item["old"].as_bool() == Some(true) {
                format!("Никто не держит, есть новее — можно убрать ({size} МБ).")
            } else {
                "Никто не держит.".into()
            };
            btns.push(b("folder", i, "Открыть папку", false));
            if item["removable"].as_bool() == Some(true) {
                btns.push(b("trash", i, "В корзину", false));
            }
            (name, place.into(), body, btns, BOX, false)
        }
        _ => (name, String::new(), text, btns, BOX, false),
    }
}

fn redraw(app: &AppWindow) {
    let g = app.global::<Games>();
    let sub = g.get_v_sub().to_string();
    let rows: Vec<GameRow> = ST.with(|st| {
        let st = st.borrow();
        st.rows
            .iter()
            .enumerate()
            .map(|(i, item)| {
                let (mut glyph, mut warn) = ("", false);
                let (title, meta, body, btns) = match st.kind {
                    3 => steam_row(&sub, i, item),
                    6 => {
                        let (t, m, bo, bt, g, w) = if sub == "system" {
                            system_row(i, item)
                        } else {
                            proton_row(i, item)
                        };
                        (glyph, warn) = (g, w);
                        (t, m, bo, bt)
                    }
                    _ => local_row(st.kind, &sub, i, item),
                };
                let art = if st.kind == 6 {
                    None
                } else {
                    crate::games::find_card(&txt(&item["name"]), &txt(&item["appid"]))
                        .and_then(|(_, a)| a)
                };
                let (main, btns): (Vec<GameBtn>, Vec<GameBtn>) =
                    btns.into_iter().partition(|b| b.main);
                let main = main.into_iter().next();
                GameRow {
                    title: s(title),
                    meta: s(meta),
                    body: s(body),
                    glyph: s(glyph),
                    warn,
                    has_main: main.is_some(),
                    main: main.unwrap_or_default(),
                    img: art.as_ref().map(|a| a.0.clone()).unwrap_or_default(),
                    has_img: art.is_some(),
                    icon: art.is_some_and(|a| a.1),
                    btns: ModelRc::new(VecModel::from(btns)),
                }
            })
            .collect()
    });
    g.set_v_rows(ModelRc::new(VecModel::from(rows)));
}

pub fn refresh(app: &AppWindow) {
    if app.get_play_tab() >= 3 && ST.with(|st| !st.borrow().rows.is_empty()) {
        redraw(app);
    }
}

pub fn open_steam(app: &AppWindow, client: &Client, sub: &str) {
    ST.with(|st| st.borrow_mut().steam = sub.to_string());
    app.set_play_tab(3);
    app.set_page(2);
    open(app, client, 3);
}

pub fn open_proton(app: &AppWindow, client: &Client) {
    ST.with(|st| st.borrow_mut().system = "proton".into());
    app.set_play_tab(6);
    app.set_page(2);
    open(app, client, 6);
}

pub fn open(app: &AppWindow, client: &Client, kind: i32) {
    crate::games::ensure_cards(app, client);
    let g = app.global::<Games>();
    let sub = ST.with(|st| {
        let mut st = st.borrow_mut();
        if st.kind != kind {
            st.rows.clear();
            g.set_v_query(s(""));
        }
        st.kind = kind;
        match kind {
            3 => {
                if st.steam.is_empty() {
                    "installed".to_string()
                } else {
                    st.steam.clone()
                }
            }
            5 => {
                if st.journal.is_empty() {
                    "progress".to_string()
                } else {
                    st.journal.clone()
                }
            }
            6 => {
                if st.system.is_empty() {
                    "proton".to_string()
                } else {
                    st.system.clone()
                }
            }
            _ => String::new(),
        }
    });
    g.set_v_sub(s(sub));
    redraw(app);
    load(app, client);
}

fn load(app: &AppWindow, client: &Client) {
    load_with(app, client, None);
}

fn load_with(app: &AppWindow, client: &Client, q: Option<&str>) {
    let g = app.global::<Games>();
    let kind = ST.with(|st| st.borrow().kind);
    let view = view_of(kind, g.get_v_sub().as_str(), g.get_v_min());
    let query = q
        .map(str::to_string)
        .unwrap_or_else(|| g.get_v_query().to_string());
    let url = format!(
        "/api/gamesmith?view={}&q={}",
        crate::daemon::enc(&view),
        crate::daemon::enc(&query)
    );
    g.set_v_busy(true);
    let weak = app.as_weak();
    let c = client.clone();
    let c2 = client.clone();
    std::thread::spawn(move || {
        let got = c.get(&url);
        let _ = weak.upgrade_in_event_loop(move |app| {
            let g = app.global::<Games>();
            if ST.with(|st| st.borrow().kind) != kind
                || view_of(kind, g.get_v_sub().as_str(), g.get_v_min()) != view
            {
                return;
            }
            g.set_v_busy(false);
            match got {
                Ok(d) if d.get("error").is_none() => {
                    let rows = d["rows"].as_array().cloned().unwrap_or_default();
                    g.set_v_status(s(status(kind, &d, rows.len())));
                    let running = view == "proton"
                        && rows
                            .iter()
                            .any(|r| r["kind"] == "job" && r["state"] == "running");
                    ST.with(|st| st.borrow_mut().rows = rows);
                    redraw(&app);
                    if running {
                        let weak = app.as_weak();
                        slint::Timer::single_shot(std::time::Duration::from_secs(2), move || {
                            if let Some(app) = weak.upgrade() {
                                let still = app.get_page() == 2
                                    && app.get_play_tab() == 6
                                    && app.global::<Games>().get_v_sub().as_str() != "system";
                                if still {
                                    load(&app, &c2)
                                }
                            }
                        });
                    }
                }
                Ok(d) => g.set_v_status(s(format!(
                    "GameSmith не ответил: {}",
                    d["error"].as_str().unwrap_or("?")
                ))),
                Err(e) => g.set_v_status(s(format!("Демон не ответил: {e}"))),
            }
        });
    });
}

fn status(kind: i32, d: &Value, n: usize) -> String {
    let count = if n == 0 {
        "пусто".to_string()
    } else if n >= 60 {
        "первые 60 — уточни поиск".into()
    } else {
        format!("найдено {n}")
    };
    if kind == 6 && d.get("target").is_some() {
        let checked = d["checked"].as_f64().unwrap_or(0.0);
        let mut line = if d["offline"].as_bool() == Some(true) {
            "GitHub не ответил — показываю прошлую проверку".to_string()
        } else {
            format!("релизы проверены {}", when(checked))
        };
        line.push_str(&format!(" · свои сборки ставлю в {}", txt(&d["target"])));
        return line;
    }
    if kind == 6 {
        let missing = d["rows"]
            .as_array()
            .into_iter()
            .flatten()
            .filter(|r| r["kind"] == "tool" && r["ok"].as_bool() != Some(true))
            .count();
        return if missing == 0 {
            "все нужные программы на месте".into()
        } else {
            format!("не хватает программ: {missing}")
        };
    }
    if kind != 3 {
        return count;
    }
    if d["connected"].as_bool() != Some(true) {
        return format!("Войди в Steam на этом компьютере и нажми «Обновить» · {count}");
    }
    let account = d["account"]
        .as_str()
        .filter(|a| !a.is_empty())
        .unwrap_or("локальный Steam");
    let source = if d["full_library"].as_bool() == Some(true) {
        "библиотека аккаунта"
    } else {
        "библиотека из кэша клиента"
    };
    let mut line = format!(
        "{account} · {source} · желаемое {}",
        d["wishlist_count"].as_u64().unwrap_or(0)
    );
    if let Some(name) = d["current"].as_str().filter(|n| !n.is_empty()) {
        line.push_str(&format!(" · в игре «{name}»"));
    }
    if d["errors"].as_array().is_some_and(|e| !e.is_empty()) {
        line.push_str(" · часть источников Steam временно недоступна");
    }
    format!("{line} · {count}")
}

fn steam_op(app: &AppWindow, client: &Client, op: &str, appid: String) {
    let weak = app.as_weak();
    let c = client.clone();
    let op = op.to_string();
    std::thread::spawn(move || {
        let got = c.post(
            "/api/control",
            json!({"action": "gamesmith_steam", "op": op, "appid": appid}),
        );
        let _ = weak.upgrade_in_event_loop(move |app| match got {
            Ok(v) => crate::toast(
                &app,
                v["result"]
                    .as_str()
                    .or(v["message"].as_str())
                    .unwrap_or("Готово."),
                false,
            ),
            Err(e) => crate::toast(&app, &e, true),
        });
    });
}

fn verify(app: &AppWindow, client: &Client, i: usize, reference: String) {
    ST.with(|st| {
        if let Some(r) = st.borrow_mut().rows.get_mut(i) {
            r["check"] = json!({"status": "checking"})
        }
    });
    redraw(app);
    let weak = app.as_weak();
    let c = client.clone();
    std::thread::spawn(move || {
        let got = c.post(
            "/api/control",
            json!({"action": "gamesmith_steam", "op": "verify", "appid": &reference}),
        );
        let _ = weak.upgrade_in_event_loop(move |app| {
            let data = got.unwrap_or_else(|e| json!({"status": "unavailable", "message": e}));
            ST.with(|st| {
                if let Some(r) = st
                    .borrow_mut()
                    .rows
                    .get_mut(i)
                    .filter(|r| r["offer_ref"].as_str() == Some(reference.as_str()))
                {
                    r["check"] = data;
                }
            });
            redraw(&app);
        });
    });
}

fn proton_op(app: &AppWindow, client: &Client, op: &'static str, arg: String) {
    let weak = app.as_weak();
    let c = client.clone();
    std::thread::spawn(move || {
        let got = c.post_slow(
            "/api/control",
            json!({"action": "gamesmith_game", "op": op, "root": "", "arg": arg}),
        );
        let _ = weak.upgrade_in_event_loop(move |app| {
            match got {
                Ok(d) if d.get("error").is_none() => {
                    crate::toast(&app, d["message"].as_str().unwrap_or("Готово."), false)
                }
                Ok(d) => crate::toast(
                    &app,
                    &format!("Не вышло: {}", d["error"].as_str().unwrap_or("?")),
                    true,
                ),
                Err(e) => crate::toast(&app, &format!("Демон не ответил: {e}"), true),
            }
            if app.get_play_tab() == 6 {
                load(&app, &c);
            }
        });
    });
}

fn open_url(url: &str) {
    if SOURCES.iter().any(|p| url.starts_with(p)) {
        let _ = std::process::Command::new("xdg-open").arg(url).spawn();
    }
}

fn to_chat(app: &AppWindow, text: String) {
    app.set_page(1);
    app.invoke_append_draft(s(text));
}

fn row(app: &AppWindow, client: &Client, arg: &str) {
    let Some((verb, i)) = arg.split_once('|') else {
        return;
    };
    let Ok(i) = i.parse::<usize>() else { return };
    let Some(item) = ST.with(|st| st.borrow().rows.get(i).cloned()) else {
        return;
    };
    let name = txt(&item["name"]);
    let appid = txt(&item["appid"]);
    let card = crate::games::find_card(&name, &appid).map(|(k, _)| k);
    match verb {
        "play" => {
            if let Some(k) = card {
                crate::games::play_card(app, client, &k)
            }
        }
        "card" => {
            if let Some(k) = card {
                crate::games::open_card(app, client, &k)
            }
        }
        "talk" => {
            let mut q = format!("Давай обсудим игру «{name}».");
            if let Some(t) = item["text"].as_str() {
                q.push_str(&format!("\nМоя запись о прохождении: «{t}»"));
            }
            if !appid.is_empty() {
                q.push_str(&format!(" Steam App ID {appid}."));
            }
            to_chat(app, q);
        }
        "hint" => {
            let mut q = format!(
                "Помоги с игрой «{name}». Дай сначала подсказку без спойлеров; если места в игре не хватает, уточни его."
            );
            if let Some(t) = item["text"].as_str() {
                q.push_str(&format!("\nМоя запись: «{t}»"));
            }
            to_chat(app, q);
        }
        "verify" => verify(app, client, i, txt(&item["offer_ref"])),
        "visit" => open_url(item["check"]["url"].as_str().unwrap_or("")),
        "source" => open_url(&txt(&item["url"])),
        "install" | "follow" | "unfollow" => steam_op(app, client, verb, appid),
        "copy" => {
            app.global::<Games>().set_copy_text(s(txt(&item["hint"])));
            crate::toast(app, "Команда скопирована — вставь её в терминал.", false);
        }
        "folder" => {
            let path = txt(&item["path"]);
            if std::path::Path::new(&path).is_dir() {
                let _ = std::process::Command::new("xdg-open").arg(&path).spawn();
            }
        }
        "pinstall" => proton_op(
            app,
            client,
            "proton_install",
            json!({"family": txt(&item["family"]), "tag": name}).to_string(),
        ),
        "trash" => proton_op(app, client, "proton_remove", name),
        "auto" => proton_op(
            app,
            client,
            "proton_auto",
            (if item["ok"].as_bool() == Some(true) {
                "off"
            } else {
                "on"
            })
            .into(),
        ),
        "unroot" => crate::games::library_op(app, client, "lib_remove_root", txt(&item["path"])),
        _ => {}
    }
}

pub fn act(app: &AppWindow, client: &Client, action: &str, arg: &str) {
    let g = app.global::<Games>();
    match action {
        "v-sub" => {
            g.set_v_sub(s(arg));
            ST.with(|st| {
                let mut st = st.borrow_mut();
                match st.kind {
                    3 => st.steam = arg.to_string(),
                    6 => st.system = arg.to_string(),
                    _ => st.journal = arg.to_string(),
                }
                st.rows.clear();
            });
            redraw(app);
            load(app, client);
        }
        "v-min" => {
            g.set_v_min(arg.parse().unwrap_or(1));
            load(app, client);
        }
        "v-query" => {
            g.set_v_query(s(arg.trim()));
            load(app, client);
        }
        "v-reload" => load_with(app, client, (arg == "force").then_some("force")),
        "steam-sync" => {
            let weak = app.as_weak();
            let c = client.clone();
            std::thread::spawn(move || {
                let got = c.post(
                    "/api/control",
                    json!({"action": "gamesmith_steam", "op": "refresh", "appid": ""}),
                );
                let _ = weak.upgrade_in_event_loop(move |app| match got {
                    Ok(_) => crate::toast(
                        &app,
                        "Синхронизация Steam запущена — через минуту нажми «Обновить».",
                        false,
                    ),
                    Err(e) => crate::toast(&app, &e, true),
                });
            });
        }
        "steam-follow" => {
            let id = arg.trim();
            if !id.is_empty() && id.chars().all(|c| c.is_ascii_digit()) {
                steam_op(app, client, "follow", id.to_string());
            } else {
                crate::toast(app, "Нужен числовой Steam App ID.", true);
            }
        }
        "row" => row(app, client, arg),
        _ => {}
    }
}

#[cfg(test)]
mod tests {
    use super::{local_row, proton_row, steam_row, view_of};
    use serde_json::json;

    #[test]
    fn views_and_offer_buttons() {
        assert_eq!(view_of(3, "deals", 1), "steam_deals");
        assert_eq!(view_of(4, "", 3), "suggest");
        assert_eq!(view_of(4, "", 0), "suggest30");
        assert_eq!(view_of(5, "history", 1), "history");
        assert_eq!(view_of(6, "", 1), "proton");
        assert_eq!(view_of(6, "system", 1), "system");
        let offer = json!({"name": "Puzzle", "offer_ref": "free:42", "url": "https://store.steampowered.com/app/42/"});
        let (_, _, _, btns) = steam_row("free", 0, &offer);
        assert_eq!(btns[0].op.as_str(), "verify|0");
        let ok = json!({"name": "Puzzle", "offer_ref": "free:42", "check": {"status": "confirmed", "url": "x", "message": "0 ₽"}});
        let (_, _, body, btns) = steam_row("free", 3, &ok);
        assert!(body.contains("100%") && btns[0].op.as_str() == "visit|3" && btns[0].main);
        let deal = json!({"name": "D", "appid": "7", "discount": 75, "formatted_price": "99 ₽"});
        let (_, meta, _, btns) = steam_row("deals", 1, &deal);
        assert_eq!(meta, "−75% · 99 ₽");
        assert!(btns.iter().any(|b| b.op.as_str() == "follow|1"));
        let note = json!({"name": "Нет в библиотеке", "text": "у моста", "created": 0});
        let (_, _, body, btns) = local_row(5, "progress", 2, &note);
        assert_eq!(body, "у моста");
        assert!(
            btns.iter().any(|b| b.op.as_str() == "hint|2")
                && !btns.iter().any(|b| b.op.as_str().starts_with("card"))
        );
    }

    #[test]
    fn proton_rows_offer_install_with_size_and_trash_only_free_builds() {
        let up = json!({"kind": "update", "family": "ge", "name": "GE-Proton11-17", "label": "GE-Proton",
                        "published": "2026-12-06", "size": 599, "text": "GE-Proton11-9"});
        let (title, _, body, btns, _, _) = proton_row(2, &up);
        assert_eq!(title, "GE-Proton11-17");
        assert!(body.contains("GE-Proton11-9"));
        assert!(
            !btns[0].icon.is_empty()
                && btns[0].main
                && btns[0].op.as_str() == "pinstall|2"
                && btns[0].text.as_str() == "Поставить · 599 МБ"
        );
        let held = json!({"kind": "build", "name": "GE-Proton10-34", "where": "custom", "held": ["Steam: Diablo IV"], "removable": false});
        let (_, meta, body, btns, _, _) = proton_row(3, &held);
        assert_eq!(meta, "своя");
        assert!(
            body.contains("Diablo IV") && !btns.iter().any(|b| b.op.as_str().starts_with("trash"))
        );
        let free = json!({"kind": "build", "name": "GE-Proton9-1", "where": "custom", "held": [], "removable": true, "old": true, "size": 900});
        let (_, _, body, btns, _, _) = proton_row(4, &free);
        assert!(body.contains("900 МБ") && btns.iter().any(|b| b.op.as_str() == "trash|4"));
        let failed = json!({"kind": "job", "state": "failed", "name": "GE-Proton11-17", "text": "контрольная сумма не сошлась"});
        let (_, _, body, _, _, warn) = proton_row(0, &failed);
        assert!(warn && body.contains("сумма"));
    }
}
