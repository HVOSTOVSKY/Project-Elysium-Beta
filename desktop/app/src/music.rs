use std::sync::Mutex;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::Duration;

use serde_json::{Value, json};
use slint::{ComponentHandle, Model};

use crate::daemon::{Client, enc};
use crate::game_sheet::txt;
use crate::music_pending as pending;
use crate::{AppWindow, MPiece, model, s};

pub(crate) static PIECE: Mutex<Value> = Mutex::new(Value::Null);
static OPEN_TICKET: AtomicU64 = AtomicU64::new(0);

const COLORS: [u32; 10] = [
    0xc9a7ff, 0xff9d86, 0x6fe3d0, 0xa9c4ff, 0xffd27a, 0xff8fb4, 0x9be38a, 0x8fd3ff, 0xe0a2ff,
    0xf3b27a,
];

pub(crate) fn color_of(v: &Value, i: usize) -> slint::Color {
    if let Some(hex) = txt(&v["color"]).strip_prefix('#')
        && let Ok(x) = u32::from_str_radix(hex, 16)
    {
        return crate::rgb(x);
    }
    crate::rgb(COLORS[i % COLORS.len()])
}

fn title_of(p: &Value) -> String {
    txt(&p["title"])
        .replace('_', " ")
        .replace(" MIDIfind.com", "")
        .replace("  ", " - ")
        .trim()
        .to_string()
}

pub(crate) fn build(d: &Value) -> MPiece {
    let p = &d["piece"];
    let meter = p["meter"]
        .as_array()
        .map(|m| m.iter().map(txt).collect::<Vec<_>>().join("/"))
        .unwrap_or_default();
    MPiece {
        open: true,
        id: s(txt(&p["id"])),
        title: s(title_of(p)),
        meta: s(format!(
            "{} · {} · {} · версий {}",
            txt(&p["key"]),
            meter,
            txt(&p["author"]),
            d["versions"].as_i64().unwrap_or(0)
        )),
        report: s(txt(&d["report"])),
        bars: 0,
        harmony: model(Vec::<slint::SharedString>::new()),
        key: s(txt(&p["key"])),
        tracks: model(Vec::new()),
    }
}

pub fn open(app: &AppWindow, client: &Client, id: &str) {
    let ticket = OPEN_TICKET.fetch_add(1, Ordering::Relaxed) + 1;
    let weak = app.as_weak();
    let client = client.clone();
    let id = id.to_string();
    std::thread::spawn(move || {
        let mut got = client.get(&format!("/api/music/piece?id={}", enc(&id)));
        let loose = got
            .as_ref()
            .ok()
            .and_then(|d| {
                d["piece"]["tracks"].as_array().map(|ts| {
                    ts.iter()
                        .any(|t| t["notes"].as_array().is_some_and(|n| !n.is_empty()))
                })
            })
            .unwrap_or(false);
        if loose {
            let expect = got
                .as_ref()
                .map(|d| d["piece"]["updated"].clone())
                .unwrap_or(Value::Null);
            let _ = client.post(
                "/api/music",
                json!({ "action": "fl", "id": id, "expect": expect }),
            );
            got = client.get(&format!("/api/music/piece?id={}", enc(&id)));
        }
        let _ = weak.upgrade_in_event_loop(move |app| {
            if OPEN_TICKET.load(Ordering::Relaxed) != ticket {
                return;
            }
            match got {
                Ok(d) if d.get("error").is_none() => {
                    let mut d = d;
                    let folder = pending::dir();
                    let restored = (!pending::local_recovery(&folder))
                        .then(|| pending::get(&folder, &id))
                        .flatten()
                        .filter(|p| *p != d["piece"]);
                    if let Some(p) = restored.clone() {
                        d["piece"] = p;
                    }
                    crate::daw::project::ensure(&mut d["piece"]);
                    *PIECE.lock().unwrap() = d.clone();
                    app.set_music_piece(build(&d));
                    app.set_music_tempo(s(format!(
                        "{}",
                        d["piece"]["tempo"].as_f64().unwrap_or(120.0).round()
                    )));
                    app.set_music_metronome(false);
                    crate::daw::engine::start();
                    crate::daw::engine::send(crate::daw::engine::Cmd::Metronome(None));
                    crate::daw::edit::opened(&app);
                    watch(&app);
                    if restored.is_some() {
                        crate::toast(&app, crate::labels::t("score_restored"), false);
                        save(&app, &client);
                    }
                }
                Ok(d) => crate::toast(
                    &app,
                    d["error"].as_str().unwrap_or("проект не открылся"),
                    true,
                ),
                Err(e) => crate::toast(&app, &e, true),
            }
        });
    });
}

pub fn close(app: &AppWindow) {
    if crate::daw::edit::stash_view(app) {
        save(app, &crate::daw::edit::client());
    }
    crate::daw::edit::close_assistant(app);
    OPEN_TICKET.fetch_add(1, Ordering::Relaxed);
    stop(app);
    let mut p = app.get_music_piece();
    p.open = false;
    app.set_music_piece(p);
    crate::sections::reload_music(app);
}

pub fn stop(app: &AppWindow) {
    crate::daw::engine::send(crate::daw::engine::Cmd::Stop);
    app.set_music_playing(false);
    app.set_music_recording(false);
    app.set_music_head(0.0);
}

pub fn new_project(
    app: &AppWindow,
    client: &Client,
    title: &str,
    template: &str,
    parts_only: bool,
) {
    let ticket = OPEN_TICKET.fetch_add(1, Ordering::Relaxed) + 1;
    let template = template.to_owned();
    let weak = app.as_weak();
    let client = client.clone();
    let title = if title.trim().is_empty() {
        "Без названия".to_string()
    } else {
        title.trim().to_string()
    };
    std::thread::spawn(move || {
        let got = client.post(
            "/api/music",
            json!({ "action": "new", "title": title, "fl": true, "tempo": 130,
            "template": template, "parts_only": parts_only }),
        );
        let _ = weak.upgrade_in_event_loop(move |app| match got {
            _ if OPEN_TICKET.load(Ordering::Relaxed) != ticket => {
                crate::sections::reload_music(&app)
            }
            Ok(v) if v["id"].is_string() => open(&app, &client, v["id"].as_str().unwrap_or("")),
            Ok(v) => crate::toast(
                &app,
                v["error"].as_str().unwrap_or("проект не создан"),
                true,
            ),
            Err(e) => crate::toast(&app, &e, true),
        });
    });
}

pub fn delete_project(app: &AppWindow, client: &Client, id: &str) {
    let weak = app.as_weak();
    let client = client.clone();
    let id = id.to_string();
    std::thread::spawn(move || {
        let got = client.post("/api/music", json!({ "action": "delete", "id": id }));
        let _ = weak.upgrade_in_event_loop(move |app| {
            match got {
                Ok(v) if v.get("error").is_none() => crate::toast(
                    &app,
                    "Проект в корзине музыки — вернуть можно из music/trash.",
                    false,
                ),
                Ok(v) => crate::toast(&app, v["error"].as_str().unwrap_or("не удалился"), true),
                Err(e) => crate::toast(&app, &e, true),
            }
            crate::sections::reload_music(&app);
        });
    });
}

pub fn rename_project(app: &AppWindow, client: &Client, id: &str, title: &str) {
    let weak = app.as_weak();
    let client = client.clone();
    let (id, title) = (id.to_string(), title.to_string());
    std::thread::spawn(move || {
        let got = client.post(
            "/api/music",
            json!({ "action": "rename", "id": id, "title": title }),
        );
        let _ = weak.upgrade_in_event_loop(move |app| {
            match got {
                Ok(v) if v.get("error").is_none() => {
                    let mut g = PIECE.lock().unwrap();
                    if g["piece"]["id"].as_str() == Some(&id) {
                        g["piece"]["title"] = v["title"].clone();
                        g["piece"]["updated"] = v["updated"].clone();
                    }
                }
                Ok(v) => crate::toast(
                    &app,
                    v["error"].as_str().unwrap_or("не переименовалось"),
                    true,
                ),
                Err(e) => crate::toast(&app, &e, true),
            }
            crate::sections::reload_music(&app);
        });
    });
}

thread_local! {
    static REC_TICK: std::cell::Cell<u32> = const { std::cell::Cell::new(0) };
    static HEAD: std::cell::RefCell<Option<slint::Timer>> = const { std::cell::RefCell::new(None) };
}

pub fn play(app: &AppWindow, _client: &Client) {
    use crate::daw::engine::{Cmd, send, status};
    crate::daw::engine::start();
    let st = status();
    if !st.error.is_empty() {
        crate::toast(app, &st.error, true);
    }
    let from = crate::daw::edit::play_from();
    send(Cmd::Play(from));
    app.set_music_playing(true);
    watch(app);
}

pub fn watch(app: &AppWindow) {
    if HEAD.with(|h| h.borrow().is_some()) {
        return;
    }
    let w = app.as_weak();
    let t = slint::Timer::default();
    t.start(
        slint::TimerMode::Repeated,
        Duration::from_millis(33),
        move || {
            let Some(app) = w.upgrade() else { return };
            if !app.get_music_piece().open {
                return;
            }
            let st = crate::daw::engine::status();
            if app.get_music_playing() != st.playing {
                app.set_music_playing(st.playing);
            }
            let hot = st.recording || st.counting;
            if app.get_music_recording() != hot {
                app.set_music_recording(hot);
            }
            if let Some(take) = crate::daw::engine::take_ready() {
                crate::daw::edit::place_take(&app, take);
            }
            if st.recording {
                REC_TICK.with(|t| {
                    let n = t.get() + 1;
                    t.set(n);
                    if n % 3 == 0 {
                        crate::daw::edit::live_take(&app, st.rec_at, st.beat, &st.rec_peaks);
                    }
                });
            }
            let beat = if st.playing {
                st.beat
            } else {
                crate::daw::edit::cursor()
            };
            app.set_daw_beat(beat as f32);
            crate::avatar::command::clock(st.playing, beat, st.tempo);
            if st.length > 0.0 {
                app.set_music_head((beat / st.length.max(1.0)).clamp(0.0, 1.0) as f32);
            }
            let rc = crate::daw::edit::roll_chan();
            let mut lit = vec![false; 128];
            for (c, k) in &st.lit {
                if *c == rc {
                    lit[(*k as usize).min(127)] = true;
                }
            }
            let cur = app.get_daw_lit();
            if cur.row_count() != 128 || (0..128).any(|i| cur.row_data(i) != Some(lit[i])) {
                app.set_daw_lit(model(lit));
            }
            crate::daw::audio_win::tick(&app, &st);
            crate::daw::edit::echo::tick(&app);
            REC_TICK.with(|t| {
                if t.get() % 2 == 0 {
                    crate::daw::edit::scope_tick(&app);
                }
                t.set(t.get().wrapping_add(1));
            });
            let cpu = app.get_daw_cpu();
            app.set_daw_cpu(cpu + (st.load.clamp(0.0, 2.0) - cpu) * 0.15);
            app.set_daw_voices(st.lit.len() as i32);
            if st.playing && st.tempo > 0.0 {
                let t = format!("{}", st.tempo.round());
                if app.get_music_tempo().as_str() != t {
                    app.set_music_tempo(s(t));
                }
            }
            let (ch, ins, master) = crate::daw::engine::take_meters();
            app.set_daw_chan_meters(model(ch));
            app.set_daw_ins_meters(model(ins));
            app.set_daw_ins_gr(model(crate::daw::engine::take_ins_gr()));
            app.set_music_master(master.0.max(master.1));
            let (st_lufs, tp) = crate::daw::engine::take_loud();
            app.set_daw_loud(s(if st_lufs <= -69.9 {
                "— LUFS".to_string()
            } else {
                format!("{:.1} LUFS", st_lufs)
                    .replace('.', ",")
                    .replace('-', "−")
            }));
            let (i_lufs, lra, tp_prog) = crate::daw::engine::program_loud();
            let ru = |t: String| t.replace('.', ",").replace('-', "−");
            app.set_daw_loud2(s(if i_lufs <= -69.9 {
                if tp <= 1e-6 {
                    String::new()
                } else {
                    ru(format!("TP {:.1}", 20.0 * tp.log10()))
                }
            } else {
                ru(format!("I {i_lufs:.1} · TP {tp_prog:.1}"))
            }));
            app.set_daw_loud3(s(if i_lufs <= -69.9 {
                "ещё нечего мерить".into()
            } else {
                ru(format!(
                    "интегральная {i_lufs:.1} LUFS, LRA {lra:.1} LU, истинный пик {tp_prog:.1} dBTP"
                ))
            }));
            let bpb = app.get_daw_bpb().max(1.0) as f64;
            let bars = app.get_daw_bars();
            let (bar, in_bar) = if bars.row_count() > 0 {
                let k = (0..bars.row_count())
                    .take_while(|&i| bars.row_data(i).is_some_and(|b| b as f64 <= beat + 1e-6))
                    .count()
                    .max(1);
                (k as i64, beat - bars.row_data(k - 1).unwrap_or(0.0) as f64)
            } else {
                let bar = (beat / bpb).floor() as i64 + 1;
                (bar, beat - (bar - 1) as f64 * bpb)
            };
            let step = (in_bar / 0.25).floor() as i64 + 1;
            let tick = ((in_bar % 0.25) / 0.25 * 24.0).floor() as i64;
            app.set_music_pos(s(format!("{bar}:{step:02}:{tick:02}")));
        },
    );
    HEAD.with(|h| *h.borrow_mut() = Some(t));
}

mod save_queue;

pub(crate) fn save_forced(app: &AppWindow, client: &Client) {
    submit(app, client, true);
}

pub(crate) fn save(app: &AppWindow, client: &Client) {
    submit(app, client, false);
}

fn submit(app: &AppWindow, client: &Client, explicit: bool) {
    crate::daw::edit::stash_view(app);
    if let Some((id, snapshot)) = save_queue::begin(&PIECE, explicit) {
        let job = save_queue::Job {
            dir: pending::dir(),
            id,
            snapshot,
            explicit,
            replay: false,
        };
        run_save(app.as_weak(), client.clone(), job);
    }
}

pub(crate) fn retry_pending(weak: slint::Weak<AppWindow>, client: Client) {
    std::thread::spawn(move || {
        let dir = pending::dir();
        if pending::local_recovery(&dir) {
            return;
        }
        for (id, snapshot) in pending::all(&dir) {
            if save_queue::reserve_replay(&dir, &id, &snapshot) {
                let job = save_queue::Job {
                    dir: dir.clone(),
                    id,
                    snapshot,
                    explicit: false,
                    replay: true,
                };
                run_save(weak.clone(), client.clone(), job);
            }
        }
    });
}

fn run_save(weak: slint::Weak<AppWindow>, client: Client, job: save_queue::Job) {
    std::thread::spawn(move || {
        job.run(
            &PIECE,
            |snapshot| pending::outcome(client.save_score(snapshot)),
            |text, warning| {
                let _ = weak.upgrade_in_event_loop(move |app| crate::toast(&app, &text, warning));
            },
        );
    });
}

fn record(app: &AppWindow) {
    use crate::daw::engine::{Cmd, send, start, status};
    start();
    let st = status();
    if st.recording || st.counting || app.get_music_recording() {
        send(Cmd::RecordStop);
        app.set_music_recording(false);
        return;
    }
    crate::daw::edit::ensure_record_channel(app);
    let piece = PIECE.lock().unwrap()["piece"].clone();
    if st.ready && !st.input_ok {
        crate::toast(
            app,
            "Вход не открыт. Выбери его в меню проекта, пункт «Вход звука».",
            true,
        );
        return;
    }
    let at = if st.playing {
        st.beat
    } else {
        crate::daw::edit::play_from()
    };
    let count = if st.playing {
        0.0
    } else {
        crate::daw::model::beats_per_bar(&piece)
    };
    let per = piece["meter"][0].as_u64().unwrap_or(4).clamp(1, 32) as u32;
    let unit = 4.0 / piece["meter"][1].as_u64().unwrap_or(4).clamp(1, 64) as f64;
    send(Cmd::Record {
        at,
        count,
        unit,
        per,
    });
    app.set_music_recording(true);
    if count > 0.0 {
        crate::toast(app, "Предсчёт в один такт, потом пишу.", false);
    }
}

pub fn transport(app: &AppWindow, client: &Client, what: &str, value: &str) {
    use crate::daw::engine::{Cmd, send};
    match what {
        "metronome" => {
            let on = !app.get_music_metronome();
            app.set_music_metronome(on);
            let p = PIECE.lock().unwrap();
            let meter = &p["piece"]["meter"];
            let per_bar = meter[0].as_u64().unwrap_or(4).clamp(1, 32) as u32;
            let unit = 4.0 / meter[1].as_u64().unwrap_or(4).clamp(1, 64) as f64;
            send(Cmd::Metronome(on.then_some((unit, per_bar))));
        }
        "record" => record(app),
        "tap" => {
            thread_local! {
                static TAPS: std::cell::RefCell<Vec<std::time::Instant>> = const { std::cell::RefCell::new(Vec::new()) };
            }
            let now = std::time::Instant::now();
            let bpm = TAPS.with(|t| {
                let mut t = t.borrow_mut();
                if t.last()
                    .is_some_and(|l| now.duration_since(*l).as_secs_f64() > 2.0)
                {
                    t.clear();
                }
                t.push(now);
                if t.len() > 6 {
                    t.remove(0);
                }
                (t.len() >= 3).then(|| {
                    let span =
                        t.last().unwrap().duration_since(t[0]).as_secs_f64() / (t.len() - 1) as f64;
                    60.0 / span.max(0.05)
                })
            });
            match bpm {
                Some(b) => transport(app, client, "tempo", &format!("{:.0}", b)),
                None => crate::toast(
                    app,
                    "Тап темпа: стучи ПКМ по темпу в ритм (от трёх касаний).",
                    false,
                ),
            }
        }
        "tempo" => {
            let Ok(bpm) = value.trim().replace(',', ".").parse::<f64>() else {
                crate::toast(app, "Темп — числом, например 96.", true);
                return;
            };
            let bpm = bpm.clamp(10.0, 522.0);
            send(Cmd::Tempo(bpm));
            PIECE.lock().unwrap()["piece"]["tempo"] = json!(bpm);
            app.set_music_tempo(s(format!("{}", bpm.round())));
            save(app, client);
        }
        _ => {}
    }
}
