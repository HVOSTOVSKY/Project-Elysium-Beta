
use std::cell::RefCell;
use std::sync::Mutex;
use std::time::{Duration, Instant};

use chrono::{Local, TimeZone};
use serde_json::{Value, json};
use slint::{ComponentHandle, Model, Rgba8Pixel, SharedPixelBuffer};

use crate::daemon::{Client, enc};
use crate::{
    AppWindow, Check, GameInfo, PartyItem, PieceItem, PluginInfo, PluginRow, Profile, QuickAction,
    SysInfo, Turn, model, s,
};

type Pixels = SharedPixelBuffer<Rgba8Pixel>;

fn when(at: f64) -> String {
    Local
        .timestamp_opt(at as i64, 0)
        .single()
        .map(|t| t.format("%d.%m %H:%M").to_string())
        .unwrap_or_default()
}

fn comma(x: f64) -> String {
    format!("{x:.1}").replace('.', ",")
}

pub fn wire(app: &AppWindow, client: Client) {
    crate::studio_exchange::wire(app, client.clone());
    crate::code_editor::wire(app, client.clone());
    crate::code_assist::wire(app, client.clone());
    let weak = app.as_weak();
    let nav_client = client.clone();
    app.global::<crate::CodeAssist>()
        .on_navigate(move |path, offset| {
            if let Some(app) = weak.upgrade() {
                crate::panels::open_code(&app, &nav_client, &path, offset);
            }
        });

    {
        let weak = app.as_weak();
        let client = client.clone();
        app.on_page_opened(move |page| {
            let Some(app) = weak.upgrade() else { return };
            if page != 11 {
                crate::video::leave(&app);
            }
            match page {
                2 => {
                    if !app.get_game_loading() {
                        load_game(&app, &client, app.get_game_selected().to_string());
                    }
                    match app.get_play_tab() {
                        2 => crate::games::opened(&app, &client),
                        t @ 3..=6 => crate::game_feed::open(&app, &client, t),
                        _ => {}
                    }
                }
                3 => load_music(&app, &client),
                7 if !app.get_dz_open() => crate::design::ui::load_list(&app),
                4 if app.get_studio_tab() == 0 => crate::design::ui::load_summary(&app),
                4 if app.get_studio_tab() == 5 => crate::studio_exchange::opened(&app),
                4 if app.get_studio_tab() > 0 => {
                    crate::panels::open(&app, &client, 4, app.get_studio_tab())
                }
                5 => crate::panels::open(&app, &client, 5, app.get_mem_tab()),
                8 => crate::imagine::opened(&app, &client),
                9 => crate::voice_studio::opened(&app, &client),
                11 => app
                    .global::<crate::VStudio>()
                    .invoke_act(crate::s("state"), 0),
                10 => crate::ace_music::opened(&app, &client),
                6 => {
                    if app.get_sys_tab() == 1 {
                        load_system(&app, &client, None);
                    } else {
                        crate::panels::open(&app, &client, 6, app.get_sys_tab());
                    }
                }
                _ => {}
            }
        });
    }
    {
        let weak = app.as_weak();
        let client = client.clone();
        app.on_game_pick(move |key| {
            if let Some(app) = weak.upgrade() {
                app.set_play_tab(1);
                load_game_as(&app, &client, key.to_string(), String::new());
            }
        });
    }
    {
        let weak = app.as_weak();
        let client = client.clone();
        app.on_game_say(move |text, typed| {
            let Some(app) = weak.upgrade() else { return };
            let party = app.get_game_selected().to_string();
            if party.is_empty() || app.get_game_loading() || app.get_game_info().busy {
                return;
            }
            if text.trim().is_empty() {
                return;
            }
            let Some(job) = DRAFTS.with(|drafts| {
                drafts.borrow_mut().submit(typed.then_some(text.as_str()))
            }) else { return };
            let mut info = app.get_game_info();
            info.busy = true;
            app.set_game_info(info);
            let client = client.clone();
            let weak = app.as_weak();
            let text = text.to_string();
            let hero = crate::game_extra::hero();
            let after = app.get_game_last_id().to_string();
            let title = app.get_game_info().title.to_string();
            std::thread::spawn(move || {
                let sent = client.post(
                    "/api/game/say",
                    json!({ "party": party, "text": text, "hero": hero, "revision": after.parse::<i64>().unwrap_or(0) }),
                );
                let receipt = sent.and_then(|reply| {
                    crate::game_switch::accepted(&reply).map_err(|reason| {
                        if reason.is_empty() { tr("gm_sheet_failed").to_string() } else { reason.to_owned() }
                    })
                });
                let confirmed = receipt.is_ok();
                let submitted = party.clone();
                let queued = matches!(receipt, Ok(true));
                let revision = after.clone();
                let _ = weak.upgrade_in_event_loop(move |app| {
                    let clear = DRAFTS.with(|drafts| {
                        drafts.borrow_mut().finish(job, confirmed, app.get_game_draft().as_str())
                    });
                    if clear {
                        app.set_game_draft(s(""));
                    }
                    if app.get_game_selected().as_str() != submitted
                        || app.get_game_last_id().as_str() != revision
                        || DRAFTS.with(|drafts| drafts.borrow().pending())
                    {
                        return;
                    }
                    if queued {
                        let turns = app.get_turns();
                        let mut rows: Vec<Turn> = (0..turns.row_count())
                            .filter_map(|i| turns.row_data(i))
                            .collect();
                        rows.push(Turn { gm: false, blocks: model(Vec::new()), raw: s(text) });
                        app.set_turns(model(rows));
                        app.set_choices(model(Vec::<slint::SharedString>::new()));
                    } else if !confirmed {
                        let mut info = app.get_game_info();
                        info.busy = false;
                        app.set_game_info(info);
                    }
                });
                let result = match receipt {
                    Ok(false) => Ok(None),
                    Ok(true) => wait_for_gm(&client, &party, &after).map(Some),
                    Err(message) => Err(message),
                };
                let _ = weak.upgrade_in_event_loop(move |app| {
                    match result {
                        Ok(None) => {}
                        Ok(Some(true)) => crate::notify::push(&app, "Ведущая ответила", &title, 2),
                        Ok(Some(false)) => {
                            crate::toast(&app, "Ход завершён без новой реплики ведущей", false)
                        }
                        Err(e) => crate::toast(&app, &format!("Ход партии «{title}»: {e}"), true),
                    }
                    if !app.get_game_loading() {
                        refresh_party(&app, &client, party);
                    }
                });
            });
        });
    }
    {
        let weak = app.as_weak();
        let client = client.clone();
        app.on_game_act_value(move |action, arg, value| {
            if let Some(app) = weak.upgrade() {
                game_act_value(&app, &client, &action, &arg, &value);
            }
        });
    }
    {
        let weak = app.as_weak();
        let client = client.clone();
        app.on_game_act(move |action, arg| {
            if let Some(app) = weak.upgrade() {
                game_act(&app, &client, action.to_string(), arg.to_string());
            }
        });
    }
    {
        let weak = app.as_weak();
        app.on_master_nav(move |what, value| {
            let Some(app) = weak.upgrade() else { return };
            let value = value.to_string();
            if matches!(what.as_str(), "section" | "group" | "query") {
                crate::master_forms::set_pick("habit_confirm", "");
            }
            match what.as_str() {
                "group" => crate::master::set_nav(|n| {
                    n.group = value;
                    n.section.clear();
                    n.query.clear();
                }),
                "section" => crate::master::set_nav(|n| {
                    n.section = value;
                    n.query.clear();
                }),
                "query" => crate::master::set_nav(|n| n.query = value),
                "width" => {
                    let w = value.parse::<f32>().unwrap_or(820.0);
                    if (crate::master::nav().width - w).abs() < 40.0 {
                        return;
                    }
                    crate::master::set_nav(|n| n.width = w);
                }
                _ => {}
            }
            show_master(&app);
        });
    }
    {
        let weak = app.as_weak();
        let client = client.clone();
        app.on_panel_open(move |page, tab| {
            let Some(app) = weak.upgrade() else { return };
            match (page, tab) {
                (4, 0) => {}
                (4, 5) => crate::studio_exchange::opened(&app),
                (6, 1) => load_system(&app, &client, None),
                _ => crate::panels::open(&app, &client, page, tab),
            }
        });
    }
    {
        let weak = app.as_weak();
        let client = client.clone();
        app.on_panel_act(move |a, x| {
            if let Some(app) = weak.upgrade() {
                crate::panels::act(&app, &client, &a, &x);
            }
        });
    }
    {
        let weak = app.as_weak();
        let client = client.clone();
        app.on_panel_act_value(move |a, x, v| {
            if let Some(app) = weak.upgrade() {
                crate::panels::act_value(&app, &client, &a, &x, &v);
            }
        });
    }
    app.on_open_web(|what| {
        let tag = what.split(':').next().unwrap_or("").to_string();
        let url = format!(
            "{}/#{}",
            crate::daemon::base(),
            if tag.is_empty() { "home".into() } else { tag }
        );
        let _ = std::process::Command::new("xdg-open").arg(url).spawn();
    });
    {
        let weak = app.as_weak();
        let client = client.clone();
        app.on_model(move |action, profile| {
            let Some(app) = weak.upgrade() else { return };
            load_system(
                &app,
                &client,
                Some((action.to_string(), profile.to_string())),
            );
        });
    }
}

type PartyRows = Vec<crate::game_switch::PartyRow>;

#[derive(Default)]
struct GameData {
    parties: PartyRows,
    key: String,
    info: Value,
    turns: Vec<(bool, String)>,
    choices: Vec<String>,
    busy: bool,
    portrait: Option<Pixels>,
    hist: Value,
}

static GAME_REQUEST: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
thread_local! {
    static DRAFTS: RefCell<crate::game_switch::Drafts> = RefCell::default();
    static GAME_TARGET: RefCell<String> = const { RefCell::new(String::new()) };
}
fn refresh_party(app: &AppWindow, client: &Client, party: String) {
    if GAME_TARGET.with(|p| *p.borrow() == party) {
        load_game(app, client, party);
    }
}

fn wait_for_gm(client: &Client, party: &str, after: &str) -> Result<bool, String> {
    let url = format!(
        "/api/game/history?party={}&after={}",
        enc(party),
        enc(after)
    );
    let start = Instant::now();
    std::thread::sleep(Duration::from_millis(1500));
    loop {
        let history = client.get(&url)?;
        match history["busy"].as_bool() {
            Some(false) => {
                return Ok(history["messages"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .any(|m| m["role"] == "gm"));
            }
            None => return Err("Демон не передал состояние хода".into()),
            Some(true) if start.elapsed() >= Duration::from_secs(1800) => {
                return Err("Истекло время ожидания хода".into());
            }
            Some(true) => std::thread::sleep(Duration::from_secs(2)),
        }
    }
}

fn load_game(app: &AppWindow, client: &Client, want: String) {
    let hero = if want == app.get_game_selected().as_str() {
        crate::game_extra::hero()
    } else {
        String::new()
    };
    load_game_as(app, client, want, hero);
}

fn sheet_matches(st: &Value, hist: &Value, hero: &str) -> bool {
    st.get("error").is_none()
        && hist.get("error").is_none()
        && (hero.is_empty() || st["hero"]["name"].as_str() == Some(hero))
        && st["revision"].as_i64().is_none_or(|n| hist["last_id"].as_i64() == Some(n))
}

fn load_game_as(app: &AppWindow, client: &Client, want: String, hero: String) {
    use std::sync::atomic::Ordering;
    app.set_game_loading(true);
    let request = GAME_REQUEST.fetch_add(1, Ordering::Relaxed) + 1;
    GAME_TARGET.with(|p| *p.borrow_mut() = want.clone());
    let diagnostics = app.get_game_tab() == 9;
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let initial = want.is_empty();
        let fail = |message: String, available: Option<(Value, PartyRows)>| {
            let _ = weak.upgrade_in_event_loop(move |app| {
                if request == GAME_REQUEST.load(Ordering::Relaxed) {
                    app.set_game_loading(false);
                    let selected = app.get_game_selected();
                    GAME_TARGET.with(|p| *p.borrow_mut() = selected.to_string());
                    let mut notice = true;
                    if let Some((catalog, rows)) = available {
                        // A failed sheet must not discard the list or take over the active draft.
                        let unavailable = rows.iter().any(|p| p.unavailable && p.key == selected.as_str());
                        *crate::game_extra::PARTIES.lock().unwrap() = catalog;
                        let pick = unavailable || (selected.is_empty() && !rows.is_empty());
                        if unavailable {
                            // Put the draft away under its original identity and close stale controls.
                            GAME_TARGET.with(|p| p.borrow_mut().clear());
                            crate::game_extra::set_hero("");
                            show_game(&app, GameData { parties: rows, ..Default::default() });
                        } else {
                            show_parties(&app, &rows, selected.as_str());
                        }
                        if pick {
                            let mut info = app.get_game_info();
                            notice = !initial || message != tr("gm_pick_failed");
                            info.title = s(tr("gm_pick_campaign"));
                            app.set_game_info(info);
                        }
                    }
                    if notice {
                        crate::toast(&app, &format!("{} · {message}", tr("gm_sheet_failed")), true);
                    }
                    app.set_master_busy(false);
                }
            });
        };
        let d = match client.get("/api/game/parties") {
            Ok(data) => data,
            Err(e) => {
                fail(e, None);
                return;
            }
        };
        if request != GAME_REQUEST.load(Ordering::Relaxed) {
            return;
        }
        let Some(mut list) = d["parties"].as_array().cloned().filter(|_| d.get("error").is_none()) else {
            fail(tr("gm_sheet_mismatch").into(), None);
            return;
        };
        list.sort_by(|a, b| {
            b["last"]
                .as_f64()
                .unwrap_or(0.0)
                .total_cmp(&a["last"].as_f64().unwrap_or(0.0))
        });
        let parties: PartyRows = list
            .iter()
            .map(|p| {
                let sub = [
                    p["hero"].as_str().unwrap_or(""),
                    p["here"].as_str().unwrap_or(""),
                    p["time"].as_str().unwrap_or(""),
                ]
                .iter()
                .filter(|x| !x.is_empty())
                .cloned()
                .collect::<Vec<_>>()
                .join(" · ");
                crate::game_switch::PartyRow {
                    key: p["key"].as_str().unwrap_or("").to_owned(),
                    title: p["title"].as_str().unwrap_or("").to_owned(),
                    sub,
                    unavailable: p["unavailable"] == true,
                }
            })
            .collect();
        let path = crate::profile::root().join("game-selection.json");
        let remembered = crate::game_switch::read(&path);
        let (key, hero) = crate::game_switch::choose(
            &list, &want, &hero, &remembered, d["selected"].as_str().unwrap_or_default(),
        );
        if key.is_empty() && !list.is_empty() {
            fail(tr("gm_pick_failed").into(), Some((d, parties)));
            return;
        }
        let (key, hero) = (key.to_owned(), hero.to_owned());
        let mut data = GameData {
            parties,
            key: key.clone(),
            ..Default::default()
        };
        if !key.is_empty() {
            let hq = if hero.is_empty() {
                String::new()
            } else {
                format!("&hero={}", enc(&hero))
            };
            let dq = if diagnostics { "&diagnostics=1" } else { "" };
            data.info = match client.get(&format!("/api/game/state?party={}{hq}{dq}", enc(&key))) {
                Ok(data) => data,
                Err(e) => {
                    fail(e, Some((d, data.parties)));
                    return;
                }
            };
            if request != GAME_REQUEST.load(Ordering::Relaxed) {
                return;
            }
            {
                if data.info.get("error").is_some() {
                    fail(tr("gm_pick_failed").into(), Some((d, data.parties)));
                    return;
                }
                let h = if let Some(recent) = data.info.get_mut("recent_moves") {
                    recent.take()
                } else {
                    match client.get(&format!("/api/game/history?party={}&after=0", enc(&key))) {
                        Ok(data) => data,
                        Err(e) => {
                            fail(e, Some((d, data.parties)));
                            return;
                        }
                    }
                };
                data.busy = h["busy"].as_bool().unwrap_or(false);
                if !sheet_matches(&data.info, &h, &hero) {
                    fail(tr("gm_sheet_mismatch").into(), Some((d, data.parties)));
                    return;
                }
                data.hist = h;
                let msgs = data.hist["messages"].as_array().map(Vec::as_slice).unwrap_or_default();
                for m in msgs.iter().rev().take(12).rev() {
                    let gm = m["role"] == "gm";
                    let text = m["text"].as_str().unwrap_or("").to_string();
                    data.turns
                        .push((gm, if gm { strip_options(&text) } else { text }));
                }
                if let Some(last) = msgs.iter().rev().find(|m| m["role"] == "gm") {
                    data.choices = last["choices"]
                        .as_array()
                        .map(|c| {
                            c.iter()
                                .filter_map(|x| x.as_str().map(str::to_string))
                                .collect()
                        })
                        .unwrap_or_default();
                }
            }
            if let Some(url) = data.info["hero"]["portrait"]
                .as_str()
                .filter(|u| u.starts_with("/img/"))
                && let Ok(bytes) = client.bytes(url)
                && let Ok(img) = image::load_from_memory(&bytes)
            {
                let t = img.thumbnail(600, 800).to_rgba8();
                let (w, h) = t.dimensions();
                data.portrait = Some(SharedPixelBuffer::clone_from_slice(t.as_raw(), w, h));
            }
        }
        let _ = weak.upgrade_in_event_loop(move |app| {
            if request == GAME_REQUEST.load(Ordering::Relaxed) {
                app.set_game_loading(false);
                if remembered != data.key
                    && let Err(error) = crate::game_switch::save(&path, &data.key)
                {
                    eprintln!("Could not save the selected campaign: {error}");
                }
                GAME_TARGET.with(|p| *p.borrow_mut() = data.key.clone());
                crate::game_extra::set_hero(if data.key.is_empty() { "" } else { &hero });
                *crate::game_extra::PARTIES.lock().unwrap() = d;
                show_game(&app, data);
            }
        });
    });
}

fn strip_options(text: &str) -> String {
    let low = text.to_lowercase();
    let mut cut = text.len();
    for mark in ["варианты:", "[записи]"] {
        if let Some(i) = low.find(mark) {
            cut = cut.min(i);
        }
    }
    text[..cut]
        .trim_end()
        .trim_end_matches(['*', '_'])
        .trim_end()
        .to_string()
}

use crate::game_sheet::txt;
use crate::labels::t as tr;

fn retry_scene_button(st: &Value) -> Option<QuickAction> {
    let label = st["scene_retry"].as_str()?.trim();
    (!label.is_empty()).then(|| QuickAction {
        label: s(label),
        action: s("retry_narration"),
        arg: s(""),
        locked: s(""),
    })
}

fn show_parties(app: &AppWindow, rows: &PartyRows, selected: &str) {
    app.set_parties(model(
        rows
            .iter()
            .map(|p| PartyItem {
                key: s(&p.key),
                title: s(&p.title),
                sub: if p.unavailable { s(tr("gm_pick_failed")) } else { s(&p.sub) },
                current: p.key == selected,
                unavailable: p.unavailable,
            })
            .collect(),
    ));
}

fn show_game(app: &AppWindow, d: GameData) {
    show_parties(app, &d.parties, &d.key);
    let draft = app.get_game_draft();
    let next = DRAFTS.with(|drafts| {
        drafts.borrow_mut().change(&d.key, &d.info, draft.as_str(), &d.parties)
    });
    if draft.as_str() != next {
        app.set_game_draft(s(next));
    }
    app.set_game_selected(s(&d.key));
    app.set_game_last_id(s(d.hist["last_id"].as_i64().unwrap_or(0).to_string()));
    let st = &d.info;
    let hero = &st["hero"];
    let mut chips: Vec<String> = Vec::new();
    if !txt(&st["time"]).is_empty() {
        chips.push(format!("🗓 {}", txt(&st["time"])));
    }
    if !txt(&st["weather"]).is_empty() {
        chips.push(
            txt(&st["weather"])
                .trim_start_matches("Календарь:")
                .trim()
                .chars()
                .take(42)
                .collect(),
        );
    }
    if !txt(&st["place"]["name"]).is_empty() {
        chips.push(format!("📍 {}", txt(&st["place"]["name"])));
    }
    let rating = txt(&st["rating"]);
    if !rating.is_empty() {
        chips.push(rating.clone());
    }
    chips.push(if st["at_table"].as_bool() == Some(true) {
        format!("🎲 {}", tr("gm_sheet_at_table"))
    } else {
        tr("gm_sheet_away").into()
    });
    if st["combat"].as_bool() == Some(true) {
        let label = st["combat_label"]
            .as_str()
            .filter(|label| !label.is_empty())
            .unwrap_or_else(|| tr("gm_sheet_combat"));
        chips.push(format!("⚔ {label}"));
    }
    chips.push(if st["mirror_tg"].as_bool() == Some(true) {
        format!("📲 {}", tr("gm_sheet_mirrored"))
    } else {
        tr("gm_sheet_unlinked").into()
    });
    app.set_game_chips(model(chips.into_iter().map(s).collect()));
    let locked = &st["moment"]["locked"];
    let lock_time = txt(&locked["время"]);
    let mut quick = vec![
        QuickAction {
            label: s(tr("gm_sheet_hour")),
            action: s("wait"),
            arg: s("60"),
            locked: s(&lock_time),
        },
        QuickAction {
            label: s(tr("gm_sheet_sleep")),
            action: s("sleep"),
            arg: s("8"),
            locked: s(&lock_time),
        },
        QuickAction {
            label: s(tr("gm_sheet_look")),
            action: s("play:look"),
            arg: s(""),
            locked: s(""),
        },
    ];
    if let Some(allowed) = st["actions"].as_array() {
        quick.retain(|item| {
            let action = match item.action.as_str() {
                "sleep" => "rest",
                "play:look" => "look",
                value => value,
            };
            allowed.iter().any(|v| v.as_str() == Some(action))
        });
    }
    if let Some(button) = retry_scene_button(st) {
        quick.insert(0, button);
    }
    if st["ended"].as_str().is_none_or(str::is_empty)
        && st["at_table"].as_bool() != Some(true)
    {
        quick.push(QuickAction {
            label: s(tr("gm_sheet_seat")),
            action: s("seat"),
            arg: s(""),
            locked: s(""),
        });
    }
    let mirror = st["mirror_tg"].as_bool() == Some(true);
    quick.push(QuickAction {
        label: s(if mirror {
            tr("gm_sheet_mirror_off")
        } else {
            tr("gm_sheet_mirror_on")
        }),
        action: s("mirror"),
        arg: s(if mirror { "0" } else { "1" }),
        locked: s(""),
    });
    if let Some(album) = st["album"].as_object() {
        let mode = album.get("mode").and_then(Value::as_str).unwrap_or_default();
        let mut label = tr("gm_sheet_frames").to_string();
        if !mode.is_empty() {
            label.push_str(&format!(" · {mode}"));
        }
        quick.push(QuickAction {
            label: s(label),
            action: s("keyart"),
            arg: s(""),
            locked: s(""),
        });
        let queued = album.get("queue").and_then(Value::as_i64).unwrap_or(0);
        if queued > 0 {
            quick.push(QuickAction {
                label: s(format!("{} ({queued})", tr("gm_sheet_draw"))),
                action: s("keyart_draw"),
                arg: s(""),
                locked: s(""),
            });
        }
    }
    for item in st["quick_moves"].as_array().into_iter().flatten() {
        if item["text"] == "hospital" && st["clinic"]["actions"].is_array() {
            quick.insert(0, QuickAction {
                label: s(tr("gm_sheet_clinic")),
                action: s("open_clinic"),
                arg: s(""),
                locked: s(""),
            });
            continue;
        }
        quick.push(QuickAction {
            label: s(txt(&item["label"])),
            action: s("say"),
            arg: s(txt(&item["text"])),
            locked: s(""),
        });
    }
    for f in st["fight"].as_array().cloned().unwrap_or_default() {
        quick.push(QuickAction {
            label: s(txt(&f["label"])),
            action: s("say"),
            arg: s(txt(&f["text"])),
            locked: s(""),
        });
    }
    app.set_game_quick(model(quick));
    app.set_game_tabs(model(crate::game_sheet::build_tabs(st)));
    *crate::game_sheet::LAST.lock().unwrap() = st.clone();
    if app.get_master_open() {
        show_master(app);
    }
    let names = [
        ("бой", "бой"),
        ("близость", "близость"),
        ("разговор", "разговор"),
        ("после", "после сцены"),
        ("переход", "новое место"),
        ("толпа", "на людях"),
        ("одна", "одна"),
    ];
    let kind = txt(&st["moment"]["kind"]);
    let why = locked
        .as_object()
        .and_then(|m| m.values().next())
        .map(txt)
        .unwrap_or_default();
    let portrait = d.portrait.map(slint::Image::from_rgba8);
    app.set_game_info(GameInfo {
        has_party: !d.key.is_empty(),
        title: s(if d.key.is_empty() {
            tr("none_yet").into()
        } else {
            txt(&st["title"])
        }),
        scene: s(txt(&st["scene"])),
        time: s(txt(&st["time"])),
        weather: s(txt(&st["weather"])),
        hero: s(txt(&hero["name"])),
        aka: s(txt(&hero["aka"])),
        role: s(txt(&hero["role"])),
        money: s(txt(&hero["money"])),
        card_money: s(txt(&hero["card"])),
        badges: s({
            let mut b: Vec<String> = hero["badges"]
                .as_array()
                .cloned()
                .unwrap_or_default()
                .iter()
                .map(txt)
                .collect();
            if !txt(&hero["pose"]).is_empty() {
                b.insert(0, format!("🧍 {}", txt(&hero["pose"])));
            }
            b.join("\n")
        }),
        cond: s(txt(&hero["cond"])),
        has_portrait: portrait.is_some(),
        portrait: portrait.unwrap_or_default(),
        busy: d.busy || DRAFTS.with(|drafts| drafts.borrow().pending()),
        rating: s(rating),
        moment: s(names
            .iter()
            .find(|(k, _)| *k == kind)
            .map(|x| x.1.to_string())
            .unwrap_or(kind)),
        moment_why: s(why),
    });
    app.set_turns(model(
        d.turns
            .iter()
            .map(|(gm, text)| Turn {
                gm: *gm,
                blocks: model(if *gm {
                    crate::md::blocks(&crate::md::speech(text))
                } else {
                    Vec::new()
                }),
                raw: s(text),
            })
            .collect(),
    ));
    app.set_choices(model(d.choices.iter().map(s).collect()));
    app.set_game_cards(model(crate::game_extra::cards(st, &d.hist)));
    {
        static SEEN: Mutex<Option<(String, usize)>> = Mutex::new(None);
        let inbox = st["phone"]["inbox"].as_array().cloned().unwrap_or_default();
        let key = txt(&st["party"]["key"]) + &txt(&st["title"]);
        let mut g = SEEN.lock().unwrap();
        if let Some((k, n)) = g.as_ref()
            && *k == key
            && inbox.len() > *n
        {
            for m in &inbox[*n..] {
                if !m["кому"].is_string() {
                    crate::notify::push(
                        app,
                        &format!("📩 {}", txt(&m["от"])),
                        &txt(&m["текст"]),
                        2,
                    );
                }
            }
        }
        *g = Some((key, inbox.len()));
    }
    let mut cur = crate::game_extra::PROMPT.lock().unwrap();
    if !app.get_modal_open() || cur.is_some() {
        match crate::game_extra::prompt(st, &d.hist) {
            Some((key, title, note, rows)) => {
                if cur.as_deref() != Some(key.as_str()) || !app.get_modal_open() {
                    app.set_modal_title(s(title));
                    app.set_modal_note(s(note));
                    app.set_modal_rows(model(rows));
                    app.set_modal_open(true);
                }
                *cur = Some(key);
            }
            None => {
                if cur.take().is_some() {
                    app.set_modal_open(false);
                }
            }
        }
    }
}

fn browse_journal(app: &AppWindow, client: &Client, party: String, newer: bool) {
    use std::sync::atomic::Ordering;
    thread_local! {
        static WAITING: std::cell::Cell<Option<u64>> = const { std::cell::Cell::new(None) };
    }
    let epoch = GAME_REQUEST.load(Ordering::Relaxed);
    if !GAME_TARGET.with(|target| *target.borrow() == party) || WAITING.get() == Some(epoch) {
        return;
    }
    let request = crate::game_journal::Request::new(&crate::game_sheet::LAST.lock().unwrap(), newer);
    let Some(request) = request else { return };
    if request.before == 0 {
        refresh_party(app, client, party);
        return;
    }
    WAITING.set(Some(epoch));
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let response = client.get(&format!(
            "/api/game/history?party={}&before={}&revision={}",
            enc(&party), request.before, request.revision
        ));
        let _ = weak.upgrade_in_event_loop(move |app| {
            if WAITING.get() != Some(epoch) { return; }
            WAITING.set(None);
            if GAME_REQUEST.load(Ordering::Relaxed) != epoch
                || app.get_game_selected().as_str() != party
                || !GAME_TARGET.with(|target| *target.borrow() == party) {
                return;
            }
            let Ok(page) = response else {
                crate::toast(&app, tr("gm_sheet_failed"), true);
                return;
            };
            if page["error"] == "stale" {
                crate::toast(&app, tr("gm_sheet_mismatch"), false);
                refresh_party(&app, &client, party);
                return;
            }
            let changed = {
                let mut state = crate::game_sheet::LAST.lock().unwrap();
                request.apply(&mut state, page).then(|| state.clone())
            };
            if let Some(state) = changed {
                app.set_game_tabs(model(crate::game_sheet::build_tabs(&state)));
            } else {
                crate::toast(&app, tr("gm_sheet_failed"), true);
            }
        });
    });
}

pub fn game_act(app: &AppWindow, client: &Client, action: String, arg: String) {
    if action == "modal_close" {
        if let Some(k) = crate::game_extra::PROMPT.lock().unwrap().take() {
            crate::game_extra::later(&k);
        }
        return;
    }
    if crate::game_extra::PROMPT.lock().unwrap().take().is_some() {
        app.set_modal_open(false);
    }
    if action == "prompt_later" {
        crate::game_extra::later(&arg);
        return;
    }
    if matches!(action.as_str(), "newparty" | "np" | "np_send") {
        use std::sync::atomic::{AtomicBool, Ordering};
        static CREATING: AtomicBool = AtomicBool::new(false);
        if CREATING.load(Ordering::Relaxed) {
            crate::toast(app, tr("gm_new_starting"), false);
            return;
        }
        if action == "newparty" {
            app.set_play_tab(1);
            crate::game_extra::form_reset();
            app.set_modal_title(s(tr("gm_new_title")));
            app.set_modal_note(s(tr("gm_new_hint")));
            app.set_modal_rows(model(crate::game_extra::form_rows()));
            app.set_modal_open(true);
            return;
        }
        if action == "np" {
            crate::game_extra::form_pick(&arg);
            app.set_modal_rows(model(crate::game_extra::form_rows()));
            return;
        }
        let Some(body) = crate::game_extra::form_body() else {
            crate::toast(app, tr("gm_new_required"), true);
            return;
        };
        CREATING.store(true, Ordering::Relaxed);
        app.set_modal_note(s(tr("gm_new_starting")));
        let weak = app.as_weak();
        let client = client.clone();
        std::thread::spawn(move || {
            let got = client.post("/api/gm/start", body);
            let _ = weak.upgrade_in_event_loop(move |app| {
                CREATING.store(false, Ordering::Relaxed);
                let visible = app.get_modal_open() && app.get_modal_title() == tr("gm_new_title");
                match got {
                    Ok(v) if v["party"].as_str().is_some_and(|id| !id.is_empty()) => {
                        crate::toast(&app, &txt(&v["result"]), false);
                        if visible {
                            app.set_modal_open(false);
                            load_game_as(&app, &client, txt(&v["party"]), String::new());
                        }
                    }
                    other => {
                        let error = match other {
                            Err(e) => e,
                            Ok(v) => v["error"].as_str().unwrap_or(tr("gm_sheet_failed")).to_string(),
                        };
                        let msg = if error.contains("cast_unavailable") {
                            tr("gm_new_cast_error")
                        } else {
                            &error
                        };
                        if visible {
                            app.set_modal_note(s(msg));
                        }
                        crate::toast(&app, msg, true);
                    }
                }
            });
        });
        return;
    }
    let party = app.get_game_selected().to_string();
    if party.is_empty() || app.get_game_loading() {
        return;
    }
    if action == "say" {
        app.invoke_game_say(s(arg), false);
        return;
    }
    if action == "journal_page" {
        browse_journal(app, client, party, arg == "newer");
        return;
    }
    if action == "clinic_cancel" {
        app.set_modal_open(false);
        return;
    }
    if matches!(action.as_str(), "clinic_review" | "clinic_apply") {
        let Ok(body) = serde_json::from_str::<Value>(&arg) else { return };
        let st = crate::game_sheet::LAST.lock().unwrap().clone();
        let revision = app.get_game_last_id().parse::<i64>().unwrap_or(-1);
        if !GAME_TARGET.with(|target| *target.borrow() == party)
            || !crate::game_clinic::current(&st, &body, &party, revision)
        {
            app.set_modal_open(false);
            crate::toast(app, tr("gm_sheet_failed"), true);
            refresh_party(app, client, party);
            return;
        }
        if action == "clinic_review" {
            use crate::game_sheet::{tile, tiles};
            let card = &st["clinic"];
            let Some(offer) = ["actions", "hosp"].into_iter()
                .flat_map(|k| card[k].as_array().into_iter().flatten())
                .find(|o| o["quote"] == body["quote"]) else { return };
            app.set_modal_title(s(format!("{} · {}", txt(&card["title"]), txt(&body["hero"]))));
            app.set_modal_note(s(txt(&offer["label"])));
            app.set_modal_rows(model(vec![tiles("btnrow", vec![
                tile("", tr("cancel"), "", "clinic_cancel", "", false),
                tile("", tr("gm_clinic_accept"), "", "clinic_apply", &arg, true),
            ])]));
            app.set_modal_open(true);
            return;
        }
        app.set_modal_open(false);
        let mut info = app.get_game_info();
        if info.busy { return; }
        info.busy = true;
        app.set_game_info(info);
        post_act(app, client, party, body, true);
        return;
    }
    if action == "open_clinic" {
        app.set_game_tab(3);
        if !crate::game_sheet::is_open("world.clinic") {
            crate::game_sheet::toggle("world.clinic");
        }
        let st = crate::game_sheet::LAST.lock().unwrap().clone();
        app.set_game_tabs(model(crate::game_sheet::build_tabs(&st)));
        return;
    }
    if action == "toggle" || action == "slot" || action == "phone_to" {
        match action.as_str() {
            "toggle" => crate::game_sheet::toggle(&arg),
            "slot" => crate::game_sheet::pick_slot(&arg),
            _ => *crate::game_sheet::PHONE_TO.lock().unwrap() = arg.clone(),
        }
        let st = crate::game_sheet::LAST.lock().unwrap().clone();
        app.set_game_tabs(model(crate::game_sheet::build_tabs(&st)));
        if action == "toggle" && arg == "shop" {
            app.set_game_cards(model(crate::game_extra::cards(&st, &st)));
        }
        if app.get_master_open() {
            show_master(app);
        }
        return;
    }
    if action == "reload" {
        load_game(app, client, party);
        return;
    }
    if action == "hero" {
        load_game_as(app, client, party, arg);
        return;
    }
    if action == "pick" {
        let (k, v) = arg.split_once('|').unwrap_or((arg.as_str(), ""));
        crate::master_forms::set_pick(k, v);
        show_master(app);
        return;
    }
    if action == "master_npc" {
        let st = crate::game_sheet::LAST.lock().unwrap().clone();
        crate::master::go_section(&st, "people");
        set_backdrop(app);
        app.set_master_open(true);
        show_master(app);
        return;
    }
    if action == "master" {
        crate::master_forms::set_pick("habit_confirm", "");
        set_backdrop(app);
        app.set_master_open(true);
        show_master(app);
        return;
    }
    if action == "master_go" {
        let st = crate::game_sheet::LAST.lock().unwrap().clone();
        crate::master::go_section(&st, &arg);
        show_master(app);
        return;
    }
    if action == "open_web" {
        app.invoke_open_web(s(arg));
        return;
    }
    if action == "open_portrait" || action == "open_frame" {
        let st = crate::game_sheet::LAST.lock().unwrap().clone();
        let url = if action == "open_portrait" {
            st["hero"]["portrait"].as_str()
        } else {
            st["album"]["frames"].as_array().into_iter().flatten()
                .find(|frame| frame["id"] == arg.as_str())
                .and_then(|frame| frame["url"].as_str())
        };
        if let Some(name) = url.and_then(|p| p.strip_prefix("/img/"))
            .filter(|n| !n.is_empty() && !n.contains(['/', '\\']) && !n.starts_with('.'))
        {
            crate::home::open_image(client.clone(), name.to_string());
        }
        return;
    }
    if action == "preset" {
        let st = crate::game_sheet::LAST.lock().unwrap().clone();
        let mut ops: Vec<Value> = Vec::new();
        let hero = &st["hero"];
        match arg.as_str() {
            "restore" => {
                ops.push(json!({ "op": "hp", "value": hero["hp_max"], "max": hero["hp_max"] }));
                if st["edit"]["mana_max"].as_f64().unwrap_or(0.0) > 0.0 {
                    ops.push(json!({ "op": "mana", "value": st["edit"]["mana_max"], "max": st["edit"]["mana_max"] }));
                }
            }
            kind => {
                for n in st["edit"]["need_names"]
                    .as_array()
                    .cloned()
                    .unwrap_or_default()
                {
                    let name = txt(&n);
                    let v = if kind == "reset_needs" {
                        50
                    } else if name == "гигиена" {
                        100
                    } else {
                        0
                    };
                    ops.push(json!({ "op": "need", "name": name, "value": v }));
                }
            }
        }
        send_edits(app, client, party, ops);
        return;
    }
    if action == "edit" {
        crate::master_forms::set_pick("habit_confirm", "");
        let op: Value = serde_json::from_str(&arg).unwrap_or(Value::Null);
        send_edits(app, client, party, vec![op]);
        return;
    }
    if action == "actjson" {
        let mut body: Value = serde_json::from_str(&arg).unwrap_or(Value::Null);
        if !body.is_object() {
            return;
        }
        body["party"] = json!(party);
        body["revision"] = json!(app.get_game_last_id().parse::<i64>().unwrap_or(0));
        if body["hero"].as_str().unwrap_or("").is_empty() {
            body["hero"] = json!(crate::game_extra::hero());
        }
        if body
            .as_object_mut()
            .and_then(|m| m.remove("_dump"))
            .is_some()
        {
            let weak = app.as_weak();
            let client = client.clone();
            std::thread::spawn(move || {
                let got = client.post("/api/game/act", body);
                let _ = weak.upgrade_in_event_loop(move |app| {
                    *crate::game_sheet::DEBUG_OUT.lock().unwrap() = match got {
                        Ok(v) => v["result"].as_str().map(str::to_string).unwrap_or_else(|| {
                            serde_json::to_string_pretty(&v).unwrap_or_default()
                        }),
                        Err(e) => format!("ошибка: {e}"),
                    };
                    let st = crate::game_sheet::LAST.lock().unwrap().clone();
                    app.set_game_tabs(model(crate::game_sheet::build_tabs(&st)));
                });
            });
            return;
        }
        let play = body
            .as_object_mut()
            .and_then(|m| m.remove("_play"))
            .and_then(|v| v.as_bool())
            .unwrap_or(false);
        if play {
            let mut info = app.get_game_info();
            info.busy = true;
            app.set_game_info(info);
        }
        post_act(app, client, party, body, play);
        return;
    }
    let (play, act) = match action.strip_prefix("play:") {
        Some(a) => (true, a.to_string()),
        None => (false, action.clone()),
    };
    let mut body = json!({ "party": party, "action": act, "hero": crate::game_extra::hero() });
    body["revision"] = json!(app.get_game_last_id().parse::<i64>().unwrap_or(0));
    if act.starts_with("canon_") {
        body["id"] = json!(arg.parse::<i64>().unwrap_or(0));
    }
    match act.as_str() {
        "system_toggle" => body["name"] = json!(arg),
        "wear" | "unwear" | "use" | "sell_item" => body["item"] = json!(arg),
        "move" => body["place"] = json!(arg),
        "wait" => body["minutes"] = json!(arg.parse::<i64>().unwrap_or(60)),
        "sleep" => body["hours"] = json!(arg.parse::<i64>().unwrap_or(8)),
        "cheat" => body["key"] = json!(arg),
        "explore" => body["goal"] = json!(crate::labels::t("gm_sheet_find")),
        _ => {}
    }
    if act == "mirror" {
        body["on"] = json!(arg == "1");
    }
    if play {
        let mut info = app.get_game_info();
        info.busy = true;
        app.set_game_info(info);
    }
    let after = app.get_game_last_id().to_string();
    let title = app.get_game_info().title.to_string();
    app.set_master_busy(true);
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let answer = client.post("/api/game/act", body);
        let note = match &answer {
            Ok(v) => v["result"].as_str().map(|r| (r.to_string(), false)),
            Err(e) => Some((e.clone(), true)),
        };
        if let Some((text, bad)) = note {
            let _ = weak.upgrade_in_event_loop(move |app| crate::toast(&app, &text, bad));
        }
        let reply = if play && answer.is_ok() {
            wait_for_gm(&client, &party, &after)
        } else {
            Ok(false)
        };
        let _ = weak.upgrade_in_event_loop(move |app| {
            match reply {
                Ok(true) => crate::notify::push(&app, tr("gm_new_turn"), &title, 2),
                Err(e) => crate::toast(&app, &e, true),
                _ => {}
            }
            refresh_party(&app, &client, party);
        });
    });
}

pub fn fill(v: &mut Value, value: &str) {
    match v {
        Value::String(t) if t == "$v" => *v = json!(value),
        Value::String(t) if t == "$n" => {
            *v = json!(value.trim().replace(',', ".").parse::<f64>().unwrap_or(0.0))
        }
        Value::String(t) if t.contains("$v") => *v = json!(t.replace("$v", value)),
        Value::Object(m) => m.values_mut().for_each(|x| fill(x, value)),
        Value::Array(a) => a.iter_mut().for_each(|x| fill(x, value)),
        _ => {}
    }
}

fn post_act(app: &AppWindow, client: &Client, party: String, body: Value, play: bool) {
    use std::sync::atomic::Ordering;
    let request = GAME_REQUEST.load(Ordering::Relaxed);
    let assistant = body["action"].as_str().is_some_and(|a| a.starts_with("table_"));
    let subject = txt(&body["hero"]);
    let follow_turn = matches!(
        body["action"].as_str().and_then(|a| a.split_whitespace().next()),
        Some("combat_start" | "turn_pass" | "attack" | "cast" | "counter")
    );
    let after = app.get_game_last_id().to_string();
    app.set_master_busy(true);
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let answer = client.post("/api/game/act", body);
        if play
            && answer.is_ok()
            && let Err(e) = wait_for_gm(&client, &party, &after)
        {
            let _ = weak.upgrade_in_event_loop(move |app| crate::toast(&app, &e, true));
        }
        let note = match &answer {
            Ok(v) => v["result"].as_str().map(|r| (r.to_string(), false)),
            Err(e) => Some((e.clone(), true)),
        };
        let _ = weak.upgrade_in_event_loop(move |app| {
            if assistant {
                if request != GAME_REQUEST.load(Ordering::Relaxed)
                    || !GAME_TARGET.with(|p| *p.borrow() == party)
                {
                    return;
                }
                if let Some((text, bad)) = note {
                    if bad {
                        crate::toast(&app, &text, true);
                    } else {
                        app.set_modal_title(s(app.get_game_info().title));
                        app.set_modal_note(s(subject));
                        app.set_modal_rows(model(vec![crate::game_sheet::line(text)]));
                        app.set_modal_open(true);
                    }
                }
                if let Some(hero) = answer.as_ref().ok().and_then(|v| v["selected"].as_str()) {
                    load_game_as(&app, &client, party, hero.to_owned());
                } else {
                    refresh_party(&app, &client, party);
                }
                return;
            }
            if let Some((text, bad)) = note {
                crate::toast(&app, &text, bad);
            }
            if let Some(hero) = answer.as_ref().ok().and_then(|v| v["selected"].as_str())
                && request == GAME_REQUEST.load(Ordering::Relaxed)
                && GAME_TARGET.with(|p| *p.borrow() == party)
            {
                load_game_as(&app, &client, party, hero.to_owned());
                return;
            }
            if follow_turn
                && answer.as_ref().is_ok_and(|v| v.get("error").is_none())
                && request == GAME_REQUEST.load(Ordering::Relaxed)
                && GAME_TARGET.with(|p| *p.borrow() == party)
            {
                load_game_as(&app, &client, party, String::new());
            } else {
                refresh_party(&app, &client, party);
            }
        });
    });
}

fn send_edits(app: &AppWindow, client: &Client, party: String, ops: Vec<Value>) {
    let weak = app.as_weak();
    let client = client.clone();
    let mut hero = crate::game_extra::hero();
    let request = GAME_REQUEST.load(std::sync::atomic::Ordering::Relaxed);
    let mut renamed = false;
    let mut revision = app.get_game_last_id().parse::<i64>().unwrap_or(0);
    std::thread::spawn(move || {
        for op in ops {
            if let Some(map) = op.as_object() {
                let mut body = json!({ "party": party, "action": "edit", "hero": hero });
                for (k, v) in map {
                    body[k] = v.clone();
                }
                body["revision"] = json!(revision);
                let note = match client.post("/api/game/act", body) {
                    Ok(v) => {
                        if matches!(op["op"].as_str(), Some("surname" | "rename" | "identity" | "sex"))
                            && let Some(new_name) = v["hero"].as_str()
                            && new_name != hero
                        {
                            hero = new_name.to_owned();
                            renamed = true;
                        }
                        revision = v["revision"].as_i64().unwrap_or(revision);
                        v["result"].as_str().map(|r| (r.to_string(), false))
                    },
                    Err(e) => Some((e, true)),
                };
                if let Some((text, bad)) = note {
                    let _ = weak.upgrade_in_event_loop(move |app| crate::toast(&app, &text, bad));
                    if bad {
                        break;
                    }
                }
            }
        }
        let _ = weak.upgrade_in_event_loop(move |app| {
            if renamed && request == GAME_REQUEST.load(std::sync::atomic::Ordering::Relaxed)
                && GAME_TARGET.with(|p| *p.borrow() == party)
            {
                load_game_as(&app, &client, party, hero);
            } else if !renamed {
                refresh_party(&app, &client, party);
            }
        });
    });
}

pub fn game_act_value(app: &AppWindow, client: &Client, action: &str, arg: &str, value: &str) {
    if action == "np_text" {
        crate::game_extra::form_text(arg, value);
        return;
    }
    let party = app.get_game_selected().to_string();
    if party.is_empty() || app.get_game_loading() {
        return;
    }
    let (op, key) = arg.split_once('|').unwrap_or((arg, ""));
    let op_json = match (action, op) {
        ("editnum", "hp") | ("editnum", "mana") => {
            json!({ "op": op, "value": value.parse::<f64>().unwrap_or(0.0) })
        }
        ("editnum", _) => {
            json!({ "op": op, "name": key, "value": value.parse::<f64>().unwrap_or(0.0) })
        }
        ("edittext", "scale_new") => json!({ "op": "scale", "name": value, "value": 50 }),
        ("edittext", "skill_new") => json!({ "op": "skill", "name": value, "value": 10 }),
        ("edittext", "npc_new") => json!({ "op": "npc", "add": 1, "name": value, "who": "" }),
        ("edittext", "save_look") => {
            game_act(app, client, "cheat".into(), format!("outfits.save:{value}"));
            return;
        }
        ("edittext", _) => json!({ "op": op, key: value }),
        ("np_text", _) => {
            crate::game_extra::form_text(arg, value);
            return;
        }
        ("npcadd", _) => {
            let (name, who) = value
                .split_once('|')
                .map(|(a, b)| (a.trim().to_string(), b.trim().to_string()))
                .unwrap_or((value.trim().to_string(), String::new()));
            if name.is_empty() || who.is_empty() {
                crate::toast(app, crate::labels::t("gm_master_contact_hint"), true);
                return;
            }
            json!({ "op": "npc", "add": 1, "name": name, "who": who })
        }
        ("bodykv", _) => {
            let Some((k, v)) = value.split_once([':', '：']).filter(|(k, v)| !k.trim().is_empty() && !v.trim().is_empty()) else {
                crate::toast(
                    app,
                    crate::labels::t("gm_master_body_hint"),
                    true,
                );
                return;
            };
            json!({ "op": "body", "key": k.trim(), "value": v.trim() })
        }
        ("editjson", _) | ("actjson", _) => {
            let mut v: Value = serde_json::from_str(arg).unwrap_or(Value::Null);
            fill(&mut v, value);
            if action == "actjson" && !crate::master_forms::crew::member_fields(&mut v, value) {
                crate::toast(app, tr("gm_crew_invalid"), true);
                return;
            }
            if action == "editjson" {
                send_edits(app, client, party, vec![v]);
            } else {
                game_act(app, client, "actjson".into(), v.to_string());
            }
            return;
        }
        ("cheatval", _) => {
            game_act(app, client, "cheat".into(), format!("{arg}{value}"));
            return;
        }
        _ => return,
    };
    send_edits(app, client, party, vec![op_json]);
}

fn set_backdrop(app: &AppWindow) {
    let Ok(shot) = app.window().take_snapshot() else {
        return;
    };
    let (w, h) = (shot.width(), shot.height());
    let Some(img) = image::RgbaImage::from_raw(w, h, shot.as_bytes().to_vec()) else {
        return;
    };
    let small = image::imageops::resize(
        &img,
        (w / 8).max(1),
        (h / 8).max(1),
        image::imageops::FilterType::Triangle,
    );
    let soft = image::imageops::blur(&small, 3.0);
    let (sw, sh) = soft.dimensions();
    app.set_master_backdrop(slint::Image::from_rgba8(
        SharedPixelBuffer::clone_from_slice(soft.as_raw(), sw, sh),
    ));
}

pub fn show_master(app: &AppWindow) {
    let st = crate::game_sheet::LAST.lock().unwrap().clone();
    let v = crate::master_view::view(&st);
    app.set_master_tree(model(v.nav));
    app.set_master_crumb(s(v.crumb));
    app.set_master_hint(s(v.hint));
    app.set_master_left(model(v.left));
    app.set_master_right(model(v.right));
    app.set_master_busy(false);
}

pub fn reload_music(app: &AppWindow) {
    load_music(app, &Client::active());
}

fn load_music(app: &AppWindow, client: &Client) {
    use std::sync::atomic::{AtomicU64, Ordering};
    static REQUEST: AtomicU64 = AtomicU64::new(0);
    let generation = REQUEST.fetch_add(1, Ordering::Relaxed).wrapping_add(1);
    app.set_music_loading(true);
    app.set_music_error(s(""));
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let got = client.get("/api/music?view=projects").and_then(|d| {
            let p = crate::daemon::project_rows(&d, "pieces")?;
            let templates = d["templates"].as_array().cloned().unwrap_or_default();
            let rows: Vec<(String, String, String)> = p
                .iter()
                .map(|x| {
                    let meta = format!(
                        "{} тактов · {} · {} · {} · {}",
                        x["bars"].as_i64().unwrap_or(0),
                        x["key"].as_str().unwrap_or(""),
                        x["tempo"]
                            .as_f64()
                            .map(|t| format!("{} BPM", t.round()))
                            .unwrap_or_default(),
                        x["author"].as_str().unwrap_or(""),
                        when(x["updated"].as_f64().unwrap_or(0.0))
                    );
                    (
                        x["id"].as_str().unwrap_or("").to_string(),
                        x["title"]
                            .as_str()
                            .unwrap_or("")
                            .replace('_', " ")
                            .replace(" MIDIfind.com", "")
                            .replace("  ", " - ")
                            .trim()
                            .to_string(),
                        meta,
                    )
                })
                .collect();
            Ok((templates, rows))
        });
        let _ = weak.upgrade_in_event_loop(move |app| {
            if REQUEST.load(Ordering::Relaxed) != generation {
                return;
            }
            app.set_music_loading(false);
            let (templates, rows) = match got {
                Ok(data) => data,
                Err(error) => {
                    app.set_music_error(s(error));
                    return;
                }
            };
            app.set_music_templates(model(
                templates
                    .iter()
                    .map(|v| PieceItem {
                        id: s(v["id"].as_str().unwrap_or_default()),
                        title: s(v["title"].as_str().unwrap_or_default()),
                        meta: s(v["meta"].as_str().unwrap_or_default()),
                    })
                    .collect(),
            ));
            app.set_pieces(model(
                rows.iter()
                    .map(|(i, t, m)| PieceItem {
                        id: s(i),
                        title: s(t),
                        meta: s(m),
                    })
                    .collect(),
            ));
        });
    });
}

fn load_system(app: &AppWindow, client: &Client, action: Option<(String, String)>) {
    if let Some((act, profile)) = &action {
        let mut info = app.get_sys_info();
        if !info.busy.is_empty() {
            return;
        }
        info.busy = s(match act.as_str() {
            "model_start" => format!("поднимаю {profile}…"),
            "model_restart" => "перезапускаю модель…".to_string(),
            _ => "выгружаю модель…".to_string(),
        });
        app.set_sys_info(info);
    }
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        if let Some((act, profile)) = action {
            let start = Instant::now();
            let label = if act == "model_start" {
                format!("поднимаю {profile}")
            } else {
                "жду модель".into()
            };
            let (finished, wait) = std::sync::mpsc::channel::<()>();
            let tick = weak.clone();
            std::thread::spawn(move || {
                while let Err(std::sync::mpsc::RecvTimeoutError::Timeout) =
                    wait.recv_timeout(Duration::from_secs(1))
                {
                    let secs = start.elapsed().as_secs();
                    let message = format!("{label}… {}:{:02}", secs / 60, secs % 60);
                    if tick
                        .upgrade_in_event_loop(move |app| {
                            let mut info = app.get_sys_info();
                            if !info.busy.is_empty() {
                                info.busy = s(message);
                                app.set_sys_info(info);
                            }
                        })
                        .is_err()
                    {
                        break;
                    }
                }
            });
            let result = client.model_action(&act, &profile);
            let _ = finished.send(());
            let (note, bad) = match result {
                Ok(v) => match v["result"].as_str().filter(|text| !text.is_empty()) {
                    Some(text) => (text.to_string(), false),
                    None => ("Демон не передал результат управления моделью".into(), true),
                },
                Err(e) => (e, true),
            };
            let _ = weak.upgrade_in_event_loop(move |app| {
                let mut info = app.get_sys_info();
                info.busy = s("");
                app.set_sys_info(info);
                crate::toast(&app, &note, bad);
            });
        }
        use std::sync::atomic::{AtomicU64, Ordering};
        static REQUEST: AtomicU64 = AtomicU64::new(0);
        let ticket = REQUEST.fetch_add(1, Ordering::Relaxed) + 1;
        let st = match client.get("/api/status") {
            Ok(data) => data,
            Err(e) => {
                let _ = weak.upgrade_in_event_loop(move |app| {
                    if ticket != REQUEST.load(Ordering::Relaxed) {
                        return;
                    }
                    let mut info = app.get_sys_info();
                    info.ram_pct = -1.0;
                    info.vram_pct = -1.0;
                    info.disk_pct = -1.0;
                    info.ram_text = s("—");
                    info.vram_text = s("—");
                    info.disk_text = s("—");
                    info.speed = s("—");
                    app.set_sys_info(info);
                    crate::toast(&app, &format!("Состояние системы не обновилось: {e}"), true)
                });
                return;
            }
        };
        let doctor = client.get("/api/doctor").unwrap_or_else(
            |e| json!({"checks": [{"ok": false, "name": "Диагностика недоступна", "detail": e}]}),
        );
        let pulse = client.get("/api/pulse").unwrap_or_default();
        let _ = weak.upgrade_in_event_loop(move |app| {
            if ticket == REQUEST.load(Ordering::Relaxed) {
                show_system(&app, &pulse, &st, &doctor);
            }
        });
    });
}

fn show_system(app: &AppWindow, pulse: &Value, st: &Value, doctor: &Value) {
    let rt = &st["runtime"];
    let model_ok = st["model"]["ok"].as_bool().unwrap_or(false);
    let current = rt["profile"].as_str().unwrap_or("").to_string();
    let profiles: Vec<Profile> = rt["profiles"]
        .as_array()
        .map(|p| {
            p.iter()
                .filter_map(|x| x.as_str())
                .map(|n| Profile {
                    name: s(n),
                    active: n == current && model_ok,
                })
                .collect()
        })
        .unwrap_or_default();
    app.set_profiles(model(profiles));
    let vram = crate::usage::Memory::video(rt);
    let ram = crate::usage::Memory::ram(pulse);
    let (disk_pct, disk_text) = crate::usage::disk(rt).unwrap_or((-1.0, "—".into()));
    let plugins = st["plugins"].as_array().cloned().unwrap_or_default();
    let mut infos: Vec<PluginInfo> = plugins
        .iter()
        .map(|p| PluginInfo {
            name: s(p["name"].as_str().unwrap_or("")),
            ok: p["status"] == "loaded" && p["failures"].as_i64().unwrap_or(0) == 0,
            tools: p["tools"].as_i64().unwrap_or(0) as i32,
            error: s(p["error"].as_str().unwrap_or("")),
        })
        .collect();
    infos.sort_by_key(|p| p.ok);
    let ok_count = infos.iter().filter(|p| p.ok).count();
    let rows: Vec<PluginRow> = infos
        .chunks(4)
        .map(|c| PluginRow {
            items: model(c.to_vec()),
        })
        .collect();
    app.set_plugin_rows(model(rows));
    let checks: Vec<Check> = doctor["checks"]
        .as_array()
        .map(|c| {
            c.iter()
                .map(|x| Check {
                    ok: x["ok"].as_bool().unwrap_or(false),
                    name: s(x["name"].as_str().unwrap_or("")),
                    detail: s(x["detail"].as_str().unwrap_or("")),
                })
                .collect()
        })
        .unwrap_or_default();
    app.set_checks(model(checks));
    let prev = app.get_sys_info();
    app.set_sys_info(SysInfo {
        model_ok,
        profile: s(if current.is_empty() {
            "—".to_string()
        } else {
            current
        }),
        detail: s(st["model"]["detail"].as_str().unwrap_or("")),
        ctx: s(st["model"]["ctx"]
            .as_i64()
            .map(|c| format!("{} тыс.", c / 1000))
            .unwrap_or("—".into())),
        speed: s(rt["engine"]["gen_tps"]
            .as_f64()
            .map(|t| format!("{} ток/с", comma(t)))
            .unwrap_or("—".into())),
        busy: prev.busy.clone(),
        vram_pct: vram.map_or(-1.0, |m| m.fraction() as f32),
        vram_text: s(vram.map_or("—".into(), |m| m.label())),
        ram_pct: ram.map_or(-1.0, |m| m.fraction() as f32),
        ram_text: s(ram.map_or("—".into(), |m| m.label())),
        disk_pct: disk_pct as f32,
        disk_text: s(disk_text),
        problems: doctor["problems"].as_i64().unwrap_or(-1) as i32,
        version: s(st["version"]["line"].as_str().unwrap_or("")),
        plugins_ok: ok_count as i32,
        plugins_all: infos.len() as i32,
    });
}

#[cfg(test)]
mod campaign_selection {
    use super::*;

    #[test]
    fn retry_scene_button_never_submits_a_second_move() {
        assert!(retry_scene_button(&json!({})).is_none());
        assert!(retry_scene_button(&json!({"scene_retry":""})).is_none());
        let button = retry_scene_button(&json!({"scene_retry":"Resume narration"})).unwrap();
        assert_eq!(button.label, "Resume narration");
        assert_eq!(button.action, "retry_narration");
        assert!(button.arg.is_empty());
    }

    #[test]
    fn only_a_confirmed_hero_at_the_same_revision_can_replace_the_sheet() {
        let st = json!({"hero":{"name":"Kai"},"revision":7});
        let history = json!({"last_id":7});
        assert!(sheet_matches(&st, &history, "Kai"));
        assert!(sheet_matches(&st, &history, ""));
        assert!(!sheet_matches(&st, &history, "Jo"));
        assert!(!sheet_matches(&st, &json!({"last_id":8}), "Kai"));
        assert!(!sheet_matches(&json!({"error":"missing"}), &history, ""));
        assert!(!sheet_matches(&st, &json!({"error":"offline"}), "Kai"));
    }
}
