
use std::sync::{Arc, Mutex};
use std::time::Duration;

use chrono::{Local, TimeZone, Timelike};
use serde_json::Value;
use slint::{Model, Rgba8Pixel, SharedPixelBuffer};

use crate::labels::{fill, t};
use crate::daemon::{Client, enc};
use crate::{AppWindow, ChatMsg, FeedLine, HomeInfo, Thumb, model, s};

#[derive(Clone, Default)]
pub struct Party {
    pub key: String,
    pub title: String,
    pub here: String,
    pub time: String,
    pub moment: String,
    pub frames: i64,
    pub at_table: bool,
    pub spoil: bool,
    pub snippet: String,
    pub hero: String,
}

type Pixels = SharedPixelBuffer<Rgba8Pixel>;

#[derive(Clone, Default)]
pub struct Snapshot {
    pub address: String,
    pub version: u64,
    pub reachable: bool,
    pub model_ok: bool,
    pub profile: String,
    pub heavy: String,
    pub alarm: String,
    pub queue: i64,
    pub web_jobs: i64,
    pub busy: bool,
    pub vram: Option<crate::usage::Memory>,
    pub gen_tps: Option<f64>,
    pub tps: Option<f64>,
    pub cache: Option<f64>,
    pub median: Option<f64>,
    pub recent: Vec<f64>,
    pub ram_pct: Option<f64>,
    pub swap_gb: f64,
    pub turns: i64,
    pub sessions: i64,
    pub drawn: i64,
    pub waiting: i64,
    pub images: Vec<String>,
    thumbs: Vec<Preview>,
    pub feed: Vec<(f64, String)>,
    pub feed_after: u64,
    pub steam_alerts: Vec<(i64, String, String)>,
    pub proton_alerts: Vec<(i64, String, String)>,
    pub party: Option<Party>,
    pub av_state: String,
    pub emotion: String,
}

#[derive(Clone)]
struct Preview {
    name: String,
    sharp: Pixels,
    soft: Pixels,
}

type Shared = Arc<Mutex<Snapshot>>;

fn poll(interval: u64, mut step: impl FnMut() + Send + 'static) {
    std::thread::spawn(move || loop {
        if std::panic::catch_unwind(std::panic::AssertUnwindSafe(&mut step)).is_err() {
            eprintln!("home: poll failed, retrying in {interval}s");
        }
        std::thread::sleep(Duration::from_secs(interval));
    });
}

fn publish(shared: &Shared, update: impl FnOnce(&mut Snapshot)) {
    let mut snap = shared.lock().unwrap_or_else(|e| e.into_inner());
    update(&mut snap);
    snap.version = snap.version.wrapping_add(1);
}

fn poll_previews(client: Client, shared: Shared, changes: std::sync::mpsc::Receiver<()>) {
    let mut requested = Vec::new();
    let mut ready = Vec::<Preview>::new();
    let mut retries = 0_u8;
    while changes.recv().is_ok() {
        let names = shared.lock().unwrap_or_else(|e| e.into_inner()).images.clone();
        if names != requested {
            requested = names;
            ready.retain(|p| requested.contains(&p.name));
            retries = 0;
        } else if ready.len() == names.len() {
            continue;
        } else if retries >= 3 {
            retries = (retries + 1) % 15;
            continue;
        }
        retries += 1;
        for name in &requested {
            if ready.iter().any(|p| p.name == *name) {
                continue;
            }
            if shared.lock().unwrap_or_else(|e| e.into_inner()).images != requested {
                break;
            }
            if let Ok(Some((sharp, soft))) = std::panic::catch_unwind(
                std::panic::AssertUnwindSafe(|| thumb(&client, name)),
            ) {
                ready.push(Preview { name: name.clone(), sharp, soft });
            }
        }
        let mut snap = shared.lock().unwrap_or_else(|e| e.into_inner());
        if snap.images == requested {
            snap.thumbs = requested.iter()
                .filter_map(|name| ready.iter().find(|p| p.name == *name).cloned())
                .collect();
            snap.version = snap.version.wrapping_add(1);
        }
    }
}

pub fn spawn_poller(client: Client, shared: Shared) {
    // One pending wake-up is enough. Workers always read the newest thumbnail list.
    let (wake, changes) = std::sync::mpsc::sync_channel(1);
    let (c, state) = (client.clone(), shared.clone());
    std::thread::spawn(move || poll_previews(c, state, changes));
    let (c, state) = (client.clone(), shared.clone());
    poll(4, move || {
        let after = state.lock().unwrap_or_else(|e| e.into_inner()).feed_after;
        let data = c.get(&format!("/api/dashboard/snapshot?after={after}"));
        let online = data.is_ok();
        publish(&state, |snap| refresh(data, snap));
        if online {
            let _ = wake.try_send(());
        }
    });
    let (c, state) = (client.clone(), shared.clone());
    let mut wait = 0;
    poll(4, move || {
        if wait > 0 {
            wait -= 1;
        } else if let Some(latest) = party(&c) {
            publish(&state, |snap| snap.party = Some(latest));
            wait = 14;
        }
    });
    for (view, interval) in [("steam_alerts", 20), ("proton_alerts", 60)] {
        let (c, state) = (client.clone(), shared.clone());
        poll(interval, move || {
            if let Ok(data) = c.get(&format!("/api/gamesmith?view={view}")) {
                let rows = data["rows"].as_array().into_iter().flatten()
                    .filter_map(|r| Some((
                        r["created"].as_i64()?, r["id"].as_str()?.into(), r["title"].as_str()?.into(),
                    )))
                    .collect();
                publish(&state, |snap| match view {
                    "steam_alerts" => snap.steam_alerts = rows,
                    _ => snap.proton_alerts = rows,
                });
            }
        });
    }
}

fn f(v: &Value) -> Option<f64> {
    v.as_f64()
}

fn refresh(data: Result<Value, String>, snap: &mut Snapshot) {
    match data {
        Ok(data) => {
            snap.reachable = true;
            snap.address = data["today"]["address"].as_str().unwrap_or_default().to_owned();
            snap.model_ok = data["status"]["model"]["ok"].as_bool().unwrap_or(false);
            let a = &data["avatar"];
            snap.av_state = a["state"].as_str().unwrap_or("idle").to_string();
            snap.emotion = a["emotion"].as_str().unwrap_or("").to_string();
            let rt = &data["status"]["runtime"];
            snap.profile = rt["profile"].as_str().unwrap_or("").to_string();
            snap.heavy = rt["heavy"].as_str().unwrap_or("").to_string();
            snap.alarm = rt["alarms"]
                .get(0)
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_string();
            snap.queue = rt["queue"].as_i64().unwrap_or(0);
            snap.web_jobs = rt["web_jobs"].as_i64().unwrap_or(0);
            snap.busy = rt["busy"].as_bool().unwrap_or(false);
            snap.vram = crate::usage::Memory::video(rt);
            snap.gen_tps = f(&rt["engine"]["gen_tps"]);
            let p = &data["pulse"];
            snap.tps = f(&p["tps"]);
            snap.cache = f(&p["cache"]);
            snap.median = f(&p["median"]);
            snap.recent = p["recent"]
                .as_array()
                .map(|r| r.iter().filter_map(|x| f(&x["elapsed"])).collect())
                .unwrap_or_default();
            let ram = &p["ram"];
            snap.ram_pct = crate::usage::Memory::ram(p).map(|mem| mem.fraction());
            snap.swap_gb = f(&ram["swap_used_mb"]).unwrap_or(0.0) / 1024.0;
            let t = &data["today"];
            snap.turns = t["turns"].as_i64().unwrap_or(0);
            snap.sessions = t["sessions"].as_i64().unwrap_or(0);
            snap.drawn = t["drawn"].as_i64().unwrap_or(0);
            snap.waiting = t["waiting"].as_i64().unwrap_or(0);
            snap.images = t["latest"]
                .as_array()
                .map(|l| {
                    l.iter()
                        .filter_map(|x| {
                            x.as_str()
                                .or_else(|| x["name"].as_str())
                                .filter(|name| image_name(name))
                                .map(str::to_string)
                        })
                        .take(3)
                        .collect()
                })
                .unwrap_or_default();
            let feed = &data["feed"];
            let mut fresh: Vec<(f64, String)> = feed["events"]
                .as_array()
                .map(|ev| {
                    ev.iter()
                        .filter_map(|e| {
                            let text = e["about"].as_str().or_else(|| e["text"].as_str())?;
                            Some((f(&e["at"]).unwrap_or(0.0), text.to_string()))
                        })
                        .collect()
                })
                .unwrap_or_default();
            snap.feed.append(&mut fresh);
            if snap.feed.len() > 120 {
                snap.feed.drain(..snap.feed.len() - 120);
            }
            snap.feed_after = feed["last"].as_u64().unwrap_or(snap.feed_after);
        }
        Err(_) => {
            snap.reachable = false;
            snap.address.clear();
            snap.vram = None;
            snap.ram_pct = None;
            snap.gen_tps = None;
            snap.tps = None;
            snap.cache = None;
            snap.busy = false;
            snap.heavy.clear();
            snap.alarm.clear();
            snap.queue = 0;
            snap.web_jobs = 0;
            snap.model_ok = false;
        }
    }
}

fn party(client: &Client) -> Option<Party> {
    let d = client.get("/api/game/parties").ok()?;
    let mut list = d["parties"].as_array()?.clone();
    list.sort_by(|a, b| {
        f(&b["last"])
            .unwrap_or(0.0)
            .total_cmp(&f(&a["last"]).unwrap_or(0.0))
    });
    let p = list
        .iter()
        .find(|p| p["at_table"].as_bool() == Some(true))
        .or(list.first())?;
    let key = p["key"].as_str()?.to_string();
    let snippet = client
        .get(&format!("/api/game/history?party={}&after=0", enc(&key)))
        .ok()
        .and_then(|h| {
            h["messages"]
                .as_array()?
                .iter()
                .rev()
                .find(|m| m["role"] == "gm")
                .and_then(|m| m["text"].as_str())
                .map(snippet)
        })
        .unwrap_or_default();
    Some(Party {
        title: p["title"].as_str().unwrap_or("").to_string(),
        here: p["here"].as_str().unwrap_or("").to_string(),
        time: p["time"].as_str().unwrap_or("").to_string(),
        moment: p["moment"].as_str().unwrap_or("").to_string(),
        frames: p["frames"].as_i64().unwrap_or(0),
        key: p["key"].as_str().unwrap_or("").to_string(),
        at_table: p["at_table"].as_bool().unwrap_or(false),
        spoil: !p["rating"].as_str().unwrap_or("").is_empty(),
        hero: p["hero"].as_str().unwrap_or("").to_string(),
        snippet,
    })
}

fn snippet(text: &str) -> String {
    let cut = text.match_indices(['В', 'в'])
        .find(|(i, _)| text[*i..].get(.."варианты:".len())
            .is_some_and(|word| word.to_lowercase() == "варианты:"))
        .map_or(text, |(i, _)| &text[..i]);
    let flat: String = cut
        .chars()
        .filter(|c| !"*_#>".contains(*c))
        .collect::<String>()
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ");
    if flat.chars().count() <= 240 {
        return flat;
    }
    let head: String = flat.chars().take(240).collect();
    let end = [". ", "! ", "? ", "… "]
        .iter()
        .filter_map(|p| head.rfind(p))
        .max();
    match end {
        Some(i) if i > 80 => {
            head[..i + head[i..].chars().next().map_or(1, char::len_utf8)].to_string()
        }
        _ => format!("{}…", &head[..head.rfind(' ').unwrap_or(head.len())]),
    }
}

fn image_name(name: &str) -> bool {
    !name.contains(['/', '\\', '\0']) && !matches!(name, "" | "." | "..")
}

fn thumb(client: &Client, name: &str) -> Option<(Pixels, Pixels)> {
    let bytes = client.bytes(&format!("/img/{}", enc(name))).ok()?;
    let img = image::load_from_memory(&bytes).ok()?;
    let sharp = img.thumbnail(260, 340).to_rgba8();
    let (w, h) = sharp.dimensions();
    let tiny = image::imageops::resize(
        &sharp,
        18,
        (18 * h / w.max(1)).max(1),
        image::imageops::FilterType::Triangle,
    );
    let tiny = image::imageops::blur(&tiny, 1.2);
    let soft = image::imageops::resize(&tiny, w, h, image::imageops::FilterType::CatmullRom);
    Some((
        SharedPixelBuffer::clone_from_slice(sharp.as_raw(), w, h),
        SharedPixelBuffer::clone_from_slice(soft.as_raw(), w, h),
    ))
}

pub fn open_image(client: Client, name: String) {
    std::thread::spawn(move || {
        let dir = std::env::temp_dir().join("elysium-desktop-img");
        let _ = std::fs::create_dir_all(&dir);
        let path = dir.join(&name);
        if !path.exists()
            && let Ok(bytes) = client.bytes(&format!("/img/{}", enc(&name)))
        {
            let _ = std::fs::write(&path, bytes);
        }
        let _ = std::process::Command::new("xdg-open").arg(&path).spawn();
    });
}

fn comma(x: f64) -> String {
    format!("{x:.1}").replace('.', t("decimal"))
}

fn duration(secs: f64) -> String {
    let s = secs.round() as i64;
    if s < 60 {
        format!("{s} {}", t("sec_unit"))
    } else {
        format!("{} {} {} {}", s / 60, t("min_unit"), s % 60, t("sec_unit"))
    }
}

pub fn now_hhmm() -> String {
    Local::now().format("%H:%M").to_string()
}

fn greet(h: u32, preferred: &str, address: &str) -> String {
    let word = if h < 5 {
        t("night")
    } else if h < 11 {
        t("morning")
    } else if h < 18 {
        t("hello")
    } else {
        t("evening")
    };
    [preferred, address]
        .into_iter()
        .map(str::trim)
        .find(|name| !name.is_empty() && !name.chars().any(char::is_control) && name.chars().count() <= 32)
        .map_or_else(|| word.to_owned(), |name| format!("{word}, {name}"))
}

fn eliza_line(snap: &Snapshot) -> String {
    if !snap.reachable {
        return t("no_service").into();
    }
    if !snap.heavy.is_empty() {
        return fill("heavy", &[&snap.heavy]);
    }
    if snap.profile.is_empty() || !snap.model_ok {
        return t("no_model").into();
    }
    if !snap.alarm.is_empty() {
        return fill("alarm", &[&snap.alarm]);
    }
    if snap.waiting > 0 {
        return fill("decisions", &[&snap.waiting.to_string()]);
    }
    let night = Local::now().hour() < 5;
    match &snap.party {
        Some(p) if p.frames > 0 => fill("frames", &[&p.title, &p.frames.to_string()]),
        Some(p) if night => fill("night_party", &[&p.title]),
        Some(p) => fill("continue_party", &[&p.title]),
        None if night => t("night_prompt").into(),
        None => t("idle_prompt").into(),
    }
}

fn spark(list: &[f64]) -> (String, String, f32) {
    if list.len() < 2 {
        return (String::new(), String::new(), 26.0);
    }
    let hi = list.iter().cloned().fold(1.0, f64::max);
    let x = |i: usize| 2.0 + i as f64 / (list.len() - 1) as f64 * 196.0;
    let y = |v: f64| 50.0 - v / hi * 44.0;
    let line: String = list
        .iter()
        .enumerate()
        .map(|(i, v)| {
            format!(
                "{}{:.1} {:.1}",
                if i == 0 { "M" } else { " L" },
                x(i),
                y(*v)
            )
        })
        .collect();
    let area = format!("{line} L198 52 L2 52 Z");
    (line, area, y(*list.last().unwrap()) as f32)
}

#[derive(Default)]
pub struct Typing {
    target: Vec<char>,
    shown: usize,
    wait: u32,
    caret: u32,
}

impl Typing {
    pub fn set(&mut self, text: &str) {
        let next: Vec<char> = text.chars().collect();
        if next != self.target {
            self.target = next;
            self.shown = 0;
            self.caret = 40;
        }
    }
    pub fn tick(&mut self) -> bool {
        if self.shown < self.target.len() {
            if self.wait > 0 {
                self.wait -= 1;
                return false;
            }
            self.shown += 1;
            let c = self.target[self.shown - 1];
            self.wait = if ".,!?—…".contains(c) { 4 } else { 0 };
            return true;
        }
        if self.caret > 0 {
            self.caret -= 1;
            return self.caret == 0 || self.caret.is_multiple_of(12);
        }
        false
    }
    pub fn visible(&self) -> String {
        let mut out: String = self.target[..self.shown].iter().collect();
        if self.shown < self.target.len() || (self.caret > 0 && (self.caret / 12).is_multiple_of(2))
        {
            out.push('▏');
        }
        out
    }
}

fn feeling(e: &str) -> &'static str {
    match e {
        "happy" | "joy" => t("mood_happy"),
        "sad" => t("mood_sad"),
        "angry" => t("mood_angry"),
        "surprised" | "surprise" => t("mood_surprised"),
        "relaxed" | "calm" => t("mood_relaxed"),
        "shy" | "embarrassed" => t("mood_shy"),
        "thinking" => t("mood_thinking"),
        "worried" | "fear" => t("mood_worried"),
        "playful" => t("mood_playful"),
        _ => t("mood_calm"),
    }
}

static BUSY_SINCE: std::sync::Mutex<Option<std::time::Instant>> = std::sync::Mutex::new(None);
static BUSY_SHOWN: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(u64::MAX);

fn mark_busy(on: bool) {
    let mut since = BUSY_SINCE.lock().unwrap_or_else(|e| e.into_inner());
    match (on, since.is_some()) {
        (true, false) => *since = Some(std::time::Instant::now()),
        (false, true) => *since = None,
        _ => {}
    }
}

fn busy_text() -> String {
    let secs = BUSY_SINCE
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .map(|t| t.elapsed().as_secs())
        .unwrap_or(0);
    format!("{} · {}:{:02}", t("busy"), secs / 60, secs % 60)
}

pub fn tick_busy(app: &AppWindow) {
    if app.get_thinking() {
        mark_busy(true);
    }
    let secs = match *BUSY_SINCE.lock().unwrap_or_else(|e| e.into_inner()) {
        Some(t) => t.elapsed().as_secs(),
        None => {
            BUSY_SHOWN.store(u64::MAX, std::sync::atomic::Ordering::Relaxed);
            return;
        }
    };
    if BUSY_SHOWN.swap(secs, std::sync::atomic::Ordering::Relaxed) != secs {
        app.set_state_text(s(busy_text()));
    }
}

pub fn apply(app: &AppWindow, snap: &Snapshot, typing: &mut Typing) {
    let speaking = crate::speech::speaking() || snap.av_state == "speaking";
    let st = if speaking {
        "speaking"
    } else if snap.busy || snap.web_jobs > 0 || app.get_thinking() || snap.av_state == "thinking" {
        "thinking"
    } else {
        "idle"
    };
    app.set_eliza_state(s(st));
    app.set_eliza_emotion(s(&snap.emotion));
    app.set_eliza_feeling(s(format!(
        "{} · {}",
        match st {
            "speaking" => t("state_speaking"),
            "thinking" => t("state_thinking"),
            _ => t("state_idle"),
        },
        feeling(&snap.emotion)
    )));
    let busy = snap.busy || snap.web_jobs > 0 || app.get_thinking();
    app.set_model_ok(snap.model_ok);
    mark_busy(busy && snap.reachable);
    app.set_state_text(s(if !snap.reachable {
        t("offline").to_string()
    } else if busy {
        busy_text()
    } else {
        t("available").to_string()
    }));
    app.set_state_sub(s(if !snap.reachable {
        crate::daemon::base()
            .trim_start_matches("http://")
            .to_string()
    } else if snap.model_ok && !snap.profile.is_empty() {
        format!("{} {}", t("model"), snap.profile)
    } else {
        t("unloaded").to_string()
    }));
    app.set_queue(s(if snap.reachable {
        snap.queue.to_string()
    } else {
        "—".into()
    }));
    app.set_vram(s(snap
        .vram
        .map(|v| v.label().replace(" / ", "/"))
        .unwrap_or("—".into())));
    app.set_gen(s(snap
        .gen_tps
        .or(snap.tps)
        .map(|speed| format!("{} {}", comma(speed), t("tps")))
        .unwrap_or("—".into())));
    app.set_cache(s(snap
        .cache
        .map(|c| format!("{}%", (c * 100.0).round()))
        .unwrap_or("—".into())));

    typing.set(&eliza_line(snap));
    let (line, area, dot) = spark(&snap.recent);
    let p = snap.party.clone().unwrap_or_default();
    let has = snap.party.is_some();
    let info = HomeInfo {
        greet: s(greet(
            Local::now().hour(),
            &std::env::var("ELY_DISPLAY_NAME").unwrap_or_default(),
            &snap.address,
        )),
        says: s(typing.visible()),
        has_party: has,
        party_label: s(if !has {
            t("game")
        } else if p.at_table {
            t("waiting_party")
        } else {
            t("last_party")
        }),
        party_title: s(if has {
            p.title.clone()
        } else {
            t("none_yet").into()
        }),
        frames: if has { p.frames as i32 } else { 0 },
        party_where: s([p.here.as_str(), p.time.as_str()]
            .iter()
            .filter(|x| !x.is_empty())
            .cloned()
            .collect::<Vec<_>>()
            .join(" · ")),
        party_snippet: s(if has {
            if p.snippet.is_empty() {
                format!(
                    "{} · {}", t("hero"),
                    if p.hero.is_empty() {
                        t("not_created")
                    } else {
                        &p.hero
                    }
                )
            } else {
                p.snippet.clone()
            }
        } else {
            t("create_party").into()
        }),
        party_spoil: has && p.spoil && !p.snippet.is_empty(),
        party_moment: s(&p.moment),
        tps: s(snap.tps.map(comma).unwrap_or("—".into())),
        median: s(snap
            .median
            .map(|m| format!("{} {}", t("median"), duration(m)))
            .unwrap_or(t("no_turns").into())),
        spark_line: s(line),
        spark_area: s(area),
        spark_dot_y: dot,
        vram_pct: snap.vram.map_or(-1.0, |v| v.fraction() as f32),
        vram_text: s(snap
            .vram
            .map(|v| format!("{} {}", crate::usage::gb(v.used), t("gigabytes")))
            .unwrap_or("—".into())),
        ram_text: s(match snap.ram_pct {
            Some(r) if snap.swap_gb > 0.5 => format!(
                "{} {}% · {} {} {}", t("mem_unit"), (r * 100.0).round(), t("swap_unit"), comma(snap.swap_gb), t("gigabytes")
            ),
            Some(r) => format!("{} {}%", t("mem_unit"), (r * 100.0).round()),
            None => String::new(),
        }),
        drawn: s(format!("{} {}", t("day_total"), snap.drawn)),
        turns: snap.turns as i32,
        sessions: snap.sessions as i32,
    };
    app.set_home(info);
    let visible = app.get_thumbs();
    if visible.row_count() != snap.thumbs.len() || snap.thumbs.iter().enumerate().any(|(i, p)| {
        visible.row_data(i).is_none_or(|row| row.name.as_str() != p.name)
    }) {
        app.set_thumbs(model(snap.thumbs.iter().map(|p| Thumb {
            name: s(&p.name),
            sharp: slint::Image::from_rgba8(p.sharp.clone()),
            soft: slint::Image::from_rgba8(p.soft.clone()),
        }).collect()));
    }
    let feed: Vec<FeedLine> = snap
        .feed
        .iter()
        .rev()
        .take(4)
        .map(|(at, text)| FeedLine {
            time: s(Local
                .timestamp_opt(*at as i64, 0)
                .single()
                .map(|t| t.format("%H:%M").to_string())
                .unwrap_or_default()),
            text: s(text
                .chars()
                .filter(|c| (*c as u32) < 0x2600 || ('А'..='я').contains(c))
                .take(90)
                .collect::<String>()
                .trim()),
        })
        .collect();
    app.set_feed(model(feed));
}

pub fn history(h: &Value) -> Vec<ChatMsg> {
    h["messages"]
        .as_array()
        .map(|rows| {
            rows.iter()
                .filter(|m| matches!(m["role"].as_str(), Some("user") | Some("assistant")))
                .map(|m| {
                    let text = m["text"].as_str().unwrap_or("");
                    let mine = m["role"] == "user";
                    ChatMsg {
                        ticket: 0,
                        mine,
                        blocks: model(body(text, mine)),
                        time: s(""),
                        raw: s(text),
                    }
                })
                .collect()
        })
        .unwrap_or_default()
}

pub fn body(text: &str, mine: bool) -> Vec<crate::MdBlock> {
    if mine {
        crate::md::plain(text)
    } else {
        crate::md::blocks(&crate::md::speech(text))
    }
}

pub fn push_reply(app: &AppWindow, text: String) {
    let msgs = app.get_messages();
    let mut rows: Vec<ChatMsg> = (0..msgs.row_count())
        .filter_map(|i| msgs.row_data(i))
        .collect();
    rows.push(ChatMsg {
        ticket: 0,
        mine: false,
        blocks: model(body(&text, false)),
        time: s(now_hhmm()),
        raw: s(&text),
    });
    app.set_messages(model(rows));
}

pub fn discard_unsent(rows: &mut Vec<ChatMsg>, ticket: i32, raw: &str) -> bool {
    let Some(index) = rows
        .iter()
        .position(|row| ticket > 0 && row.ticket == ticket && row.mine && row.raw.as_str() == raw)
    else {
        return false;
    };
    rows.remove(index);
    true
}

pub fn follow_job(client: &Client, job: &str, weak: slint::Weak<AppWindow>) {
    use slint::ComponentHandle;
    let id = job.to_owned();
    let client = client.clone();
    let _ = weak.upgrade_in_event_loop(move |app| {
        if crate::chat_jobs::acknowledge(&app, Some(&id)) {
            let weak = app.as_weak();
            std::thread::spawn(move || poll_job(&client, &id, weak));
        }
    });
}

fn poll_job(client: &Client, job: &str, weak: slint::Weak<AppWindow>) {
    let mut failures = 0;
    let start = std::time::Instant::now();
    let mut progress_marks = std::collections::HashMap::new();
    loop {
        std::thread::sleep(Duration::from_millis(600));
        let j = match client.job(job) {
            Ok(v)
                if v["id"] == job
                    && matches!(
                        v["state"].as_str(),
                        Some("running" | "done" | "error" | "stopped")
                    ) =>
            {
                v
            }
            rejected => {
                failures += 1;
                if failures < 10 {
                    continue;
                }
                let message = rejected
                    .err()
                    .unwrap_or_else(|| "Нет состояния выбранного хода".into());
                let id = job.to_owned();
                let _ = weak.upgrade_in_event_loop(move |app| {
                    crate::chat_jobs::finish(&app, &id, false);
                    crate::toast(
                        &app,
                        &format!("Опрос прерван. {message} Проверь историю перед повтором."),
                        true,
                    );
                });
                return;
            }
        };
        failures = 0;
        for text in fresh_work_progress(&j, &mut progress_marks) {
            let _ = weak.upgrade_in_event_loop(move |app| {
                let rows = app.get_messages();
                if !(0..rows.row_count())
                    .filter_map(|i| rows.row_data(i))
                    .any(|row| !row.mine && row.raw.as_str() == text)
                {
                    push_reply(&app, text);
                }
            });
        }
        let state = j["state"].as_str().unwrap_or("").to_string();
        if state == "done" || state == "error" || state == "stopped" {
            let text = if state == "done" {
                j["text"].as_str().unwrap_or("").to_string()
            } else {
                format!("⚠ {}", j["error"].as_str().unwrap_or("ход прерван"))
            };
            let before = j["history_before"].as_u64();
            let after = j["history_mark"].as_u64();
            let speak_it = state == "done";
            let id = job.to_owned();
            let _ = weak.upgrade_in_event_loop(move |app| {
                if speak_it {
                    crate::conversation::observe_reply(before, after);
                }
                if speak_it && app.get_voice_auto() {
                    let plain: String = text
                        .lines()
                        .filter(|l| !l.trim_start().starts_with("!["))
                        .collect::<Vec<_>>()
                        .join("\n");
                    crate::speech::speak(&Client::active(), plain);
                }
                if speak_it {
                    crate::notify::push(&app, "Элиза ответила", &text, 1);
                }
                push_reply(&app, text);
                crate::chat_jobs::finish(&app, &id, true);
            });
            return;
        }
        let step = j["live_tool"]
            .as_str()
            .filter(|t| !t.is_empty())
            .map(str::to_string)
            .or_else(|| {
                j["events"]
                    .as_array()?
                    .iter()
                    .rev()
                    .find_map(|e| e["tool"].as_str().or_else(|| e["name"].as_str()))
                    .map(str::to_string)
            })
            .unwrap_or_default();
        let secs = start.elapsed().as_secs();
        let _ = weak.upgrade_in_event_loop(move |app| {
            app.set_step(s(if step.is_empty() {
                format!("думает… {secs} с")
            } else {
                format!("{step} · {secs} с")
            }));
        });
    }
}

fn fresh_work_progress(
    j: &serde_json::Value,
    marks: &mut std::collections::HashMap<u64, u64>,
) -> Vec<String> {
    let mut out = Vec::new();
    for item in j["progress"].as_array().into_iter().flatten() {
        let (Some(work), Some(seq), Some(text)) = (
            item["work_id"].as_u64(),
            item["sequence"].as_u64(),
            item["text"].as_str(),
        ) else {
            continue;
        };
        let last = marks.entry(work).or_default();
        if seq > *last && !text.trim().is_empty() {
            *last = seq;
            out.push(text.to_string());
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn snippet_cuts_at_an_original_character_boundary() {
        assert_eq!(snippet("İ Варианты: 1"), "İ");
        assert_eq!(snippet("İİ🌸 **Ключ** ВАРИАНТЫ: 1"), "İİ🌸 Ключ");
        assert_eq!(snippet("Город в тумане"), "Город в тумане");
    }

    #[test]
    fn dashboard_ignores_non_files_and_limits_previews() {
        let mut snap = Snapshot::default();
        let data = serde_json::json!({"today": {"latest": ["", "..", "/x", "../x",
            "a.png", {"name": "цветок.jpg"}, "b.png", "c.png"]}});
        refresh(Ok(data), &mut snap);
        assert_eq!(snap.images, ["a.png", "цветок.jpg", "b.png"]);
    }

    #[test]
    fn greeting_uses_owner_address_unless_overridden() {
        assert_eq!(greet(8, "", " Sky "), format!("{}, Sky", t("morning")));
        assert_eq!(greet(9, "Lake", "Sky"), format!("{}, Lake", t("morning")));
        assert_eq!(greet(12, "", "A\nB"), t("hello"));
        assert_eq!(greet(19, "", &"A".repeat(33)), t("evening"));
        assert_eq!(greet(0, "A\nB", "Sky"), format!("{}, Sky", t("night")));
    }

    #[test]
    fn work_progress_is_ordered_and_not_repeated_on_poll() {
        let j = serde_json::json!({"progress": [
            {"work_id": 1, "sequence": 1, "text": "Нашла причину"},
            {"work_id": 1, "sequence": 1, "text": "Повтор"},
            {"work_id": 1, "sequence": 2, "text": "Проверяю"}]});
        let mut marks = std::collections::HashMap::new();
        assert_eq!(
            fresh_work_progress(&j, &mut marks),
            vec!["Нашла причину", "Проверяю"]
        );
        assert!(fresh_work_progress(&j, &mut marks).is_empty());
    }

    fn row(raw: &str, mine: bool) -> ChatMsg {
        ChatMsg {
            ticket: 0,
            mine,
            blocks: model(vec![]),
            time: s(""),
            raw: s(raw),
        }
    }

    #[test]
    fn discard_only_the_matching_unsent_bubble() {
        let mut rows = vec![
            row("повтор", true),
            row("ответ", false),
            row("повтор", true),
        ];
        rows[2].ticket = 2;
        assert!(discard_unsent(&mut rows, 2, "повтор"));
        assert_eq!(rows.len(), 2);
        assert!(rows[0].mine && rows[0].raw == "повтор");
        assert!(!discard_unsent(&mut rows, 1, "повтор"));
        assert_eq!(rows.len(), 2);
    }
}
