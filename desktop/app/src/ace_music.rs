
use std::cell::RefCell;
use std::rc::Rc;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::Duration;

use chrono::{Local, TimeZone};
use serde_json::{Value, json};
use slint::ComponentHandle;

use crate::daemon::Client;
use crate::{AceItem, AppWindow, model, player, s};

const RATE: u32 = 48_000;
static PREVIEW: player::Source = player::Source::new();
static WATCH_TICKET: AtomicU64 = AtomicU64::new(0);

#[derive(Default)]
struct State {
    items: Vec<Value>,
    revision: u64,
    playing: String,
}

thread_local! {
    static STATE: RefCell<Option<Rc<RefCell<State>>>> = const { RefCell::new(None) };
}

fn state() -> Option<Rc<RefCell<State>>> {
    STATE.with(|cell| cell.borrow().clone())
}

pub fn wire(app: &AppWindow, client: Client) {
    let st = Rc::new(RefCell::new(State::default()));
    STATE.with(|cell| *cell.borrow_mut() = Some(st.clone()));
    app.set_ace_duration(s("auto"));
    app.set_ace_timesignature(s("4"));
    app.set_ace_retake_at(s("30"));
    app.set_ace_music(true);
    app.set_ace_status(s("Опиши музыку — параметры можно оставить как есть."));
    let weak = app.as_weak();
    app.on_ace_act(move |what, arg| {
        let Some(app) = weak.upgrade() else { return };
        act(&app, &client, &st, what.as_str(), arg.as_str());
    });
}

pub fn opened(app: &AppWindow, client: &Client) {
    refresh(app, client);
}

fn act(app: &AppWindow, client: &Client, st: &Rc<RefCell<State>>, what: &str, arg: &str) {
    match what {
        "refresh" => refresh(app, client),
        "caption" => app.set_ace_caption(s(arg)),
        "lyrics" => app.set_ace_lyrics(s(arg)),
        "duration" => app.set_ace_duration(s(arg)),
        "seed" => app.set_ace_seed(s(arg)),
        "bpm" => app.set_ace_bpm(s(arg)),
        "keyscale" => app.set_ace_keyscale(s(arg)),
        "timesignature" => app.set_ace_timesignature(s(arg)),
        "steps" => app.set_ace_steps(s(arg)),
        "redo" => app.set_ace_redo(s(arg)),
        "sampler" => app.set_ace_sampler(s(arg)),
        "retake_at" => app.set_ace_retake_at(s(arg)),
        "score" => app.set_ace_score(s(arg)),
        "prompt_caption_new" => prompt(app, client, "caption", "new", arg),
        "prompt_caption_rework" => prompt(app, client, "caption", "rework", arg),
        "prompt_lyrics_new" => prompt(app, client, "lyrics", "new", arg),
        "prompt_lyrics_rework" => prompt(app, client, "lyrics", "rework", arg),
        "generate" => generate(app, client, false),
        "loop" => generate(app, client, true),
        "reuse" => reuse(app, st, arg),
        "retake" => retake(app, client, st, arg),
        "cover" | "cover-custom" | "cover-audio" => cover(app, client, what, arg),
        "upload" => upload(app, client, st),
        "midi" | "midi-audio" => midi(app, client, what == "midi-audio", arg),
        "stems" => stems(app, client, st, arg),
        "daw" => daw(app, st, arg),
        "stems_daw" => stems_daw(app, st, arg),
        "play" => play(app, client, st, arg),
        "stop" => {
            let id = arg.to_string();
            let weak = app.as_weak();
            let client = client.clone();
            std::thread::spawn(move || {
                let got = client.post("/api/music", json!({"action": "ace_stop", "id": id}));
                let _ = weak.upgrade_in_event_loop(move |app| {
                    if let Err(error) = got {
                        crate::toast(&app, &error, true);
                    }
                });
            });
        }
        "folder" => {
            crate::profile::open_folder(app, crate::profile::root().join("music/generations"))
        }
        _ => {}
    }
}

fn prompt(app: &AppWindow, client: &Client, kind: &str, mode: &str, ask: &str) {
    if app.get_ace_prompt_busy() {
        return crate::toast(app, "Элиза уже собирает промпт.", false);
    }
    let kind = kind.to_string();
    let weak = app.as_weak();
    let client = client.clone();
    let body = json!({"action": "ace_prompt", "kind": kind, "mode": mode, "ask": ask,
        "caption": app.get_ace_caption().to_string(), "lyrics": app.get_ace_lyrics().to_string()});
    app.set_ace_prompt_busy(true);
    app.set_ace_status(s("Элиза собирает промпт под ACE…"));
    std::thread::spawn(move || {
        let got = client.post("/api/music", body);
        let _ = weak.upgrade_in_event_loop(move |app| {
            app.set_ace_prompt_busy(false);
            match got {
                Ok(data) if data["caption"].is_string() => {
                    app.set_ace_caption(s(data["caption"].as_str().unwrap_or("")));
                    app.set_ace_caption_stamp(app.get_ace_caption_stamp() + 1);
                    app.set_ace_lyrics(s(data["lyrics"].as_str().unwrap_or("")));
                    app.set_ace_lyrics_stamp(app.get_ace_lyrics_stamp() + 1);
                    app.set_ace_status(s("Промпт готов. Проверь его и запускай генерацию."));
                }
                Ok(error) => crate::toast(
                    &app,
                    error["error"]
                        .as_str()
                        .unwrap_or("не удалось собрать промпт"),
                    true,
                ),
                Err(error) => crate::toast(&app, &error, true),
            }
        });
    });
}

fn generate(app: &AppWindow, client: &Client, as_loop: bool) {
    let mut caption = app.get_ace_caption().trim().to_string();
    if caption.is_empty() {
        crate::toast(
            app,
            "Сначала опиши музыку: жанр, инструменты и настроение.",
            true,
        );
        return;
    }
    if as_loop {
        caption
            .push_str(", seamless loop, consistent groove, no intro, no outro, no final cadence");
    }
    let mut body = json!({
        "action": "ace_generate",
        "caption": caption,
        "lyrics": app.get_ace_lyrics().to_string(),
        "abc": app.get_ace_abc(),
        "music": app.get_ace_music(),
        "score": app.get_ace_score().to_string(),
        "keyscale": app.get_ace_keyscale().to_string(),
        "sampler": app.get_ace_sampler().to_string(),
    });
    if as_loop {
        let bpm = app
            .get_ace_bpm()
            .trim()
            .parse::<f64>()
            .unwrap_or(120.0)
            .clamp(20.0, 300.0);
        let meter = app
            .get_ace_timesignature()
            .trim()
            .parse::<f64>()
            .unwrap_or(4.0)
            .clamp(1.0, 16.0);
        body["duration"] = json!((8.0 * meter * 60.0 / bpm).round().clamp(1.0, 600.0) as u32);
    } else if !app.get_ace_duration().trim().eq_ignore_ascii_case("auto") {
        match app.get_ace_duration().trim().parse::<u32>() {
            Ok(seconds @ 1..=600) => body["duration"] = json!(seconds),
            _ => return crate::toast(app, "Укажи от 1 до 600 секунд или выбери «Авто».", true),
        }
    }
    if let Ok(seed) = app.get_ace_seed().trim().parse::<i64>() {
        body["seed"] = json!(seed);
    }
    if let Ok(bpm) = app.get_ace_bpm().trim().parse::<f64>() {
        body["bpm"] = json!(bpm);
    }
    if let Ok(meter) = app.get_ace_timesignature().trim().parse::<u32>() {
        body["timesignature"] = json!(meter);
    }
    if let Ok(steps) = app.get_ace_steps().trim().parse::<u32>() {
        body["steps"] = json!(steps);
    }
    if let Ok(redo) = app.get_ace_redo().trim().parse::<u32>() {
        body["redo"] = json!(redo);
    }
    app.set_ace_status(s("Ставлю генерацию в очередь…"));
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let got = client.post("/api/music", body);
        let _ = weak.upgrade_in_event_loop(move |app| {
            let Some(st) = state() else { return };
            match got {
                Ok(job) if job["id"].is_string() => {
                    let id = job["id"].as_str().unwrap_or("").to_string();
                    upsert(&st, job);
                    show(&app, &st);
                    watch(&app, &client, id);
                }
                Ok(error) => crate::toast(
                    &app,
                    error["error"].as_str().unwrap_or("генерация не началась"),
                    true,
                ),
                Err(error) => crate::toast(&app, &error, true),
            }
        });
    });
}

fn reuse(app: &AppWindow, st: &Rc<RefCell<State>>, id: &str) {
    let Some(job) = st
        .borrow()
        .items
        .iter()
        .find(|row| row["id"] == id)
        .cloned()
    else {
        return;
    };
    app.set_ace_caption(s(job["caption"].as_str().unwrap_or("")));
    app.set_ace_caption_stamp(app.get_ace_caption_stamp() + 1);
    app.set_ace_lyrics(s(job["lyrics"].as_str().unwrap_or("")));
    app.set_ace_lyrics_stamp(app.get_ace_lyrics_stamp() + 1);
    app.set_ace_duration(s(job["duration"]
        .as_f64()
        .map(|n| n.round().to_string())
        .unwrap_or_else(|| "auto".into())));
    app.set_ace_seed(s(job["seed"]
        .as_i64()
        .map(|n| n.to_string())
        .unwrap_or_default()));
    app.set_ace_bpm(s(job["bpm"]
        .as_f64()
        .map(|n| n.to_string())
        .unwrap_or_default()));
    app.set_ace_keyscale(s(job["keyscale"].as_str().unwrap_or("")));
    app.set_ace_timesignature(s(job["timesignature"].as_i64().unwrap_or(4).to_string()));
    app.set_ace_steps(s(job["steps"]
        .as_i64()
        .map(|n| n.to_string())
        .unwrap_or_default()));
    app.set_ace_redo(s(job["redo"]
        .as_i64()
        .map(|n| n.to_string())
        .unwrap_or_default()));
    app.set_ace_sampler(s(job["sampler"].as_str().unwrap_or("")));
    app.set_ace_score(s(job["score"].as_str().unwrap_or("")));
    app.set_ace_score_stamp(app.get_ace_score_stamp() + 1);
    app.set_ace_score_open(!job["score"].as_str().unwrap_or("").is_empty());
    app.set_ace_music(job["music"].as_bool().unwrap_or(true));
    app.set_ace_abc(job["abc"].as_bool().unwrap_or(false));
    app.set_ace_status(s(
        "Настройки возвращены в форму. Можно менять и генерировать новую версию.",
    ));
}

fn retake(app: &AppWindow, client: &Client, _st: &Rc<RefCell<State>>, id: &str) {
    let seconds = app
        .get_ace_retake_at()
        .trim()
        .parse::<f64>()
        .unwrap_or(30.0);
    let seed = app
        .get_ace_seed()
        .trim()
        .parse::<i64>()
        .map(|n| json!(n))
        .unwrap_or(json!(""));
    let id = id.to_string();
    let weak = app.as_weak();
    let client = client.clone();
    app.set_ace_status(s(format!(
        "Сохраняю первые {seconds:.0} с и переписываю хвост…"
    )));
    std::thread::spawn(move || {
        let got = client.post(
            "/api/music",
            json!({"action": "ace_retake", "id": id, "seconds": seconds, "seed": seed}),
        );
        let _ = weak.upgrade_in_event_loop(move |app| {
            let Some(st) = state() else { return };
            match got {
                Ok(job) if job["id"].is_string() => {
                    let next = job["id"].as_str().unwrap_or("").to_string();
                    upsert(&st, job);
                    show(&app, &st);
                    watch(&app, &client, next);
                }
                Ok(error) => crate::toast(
                    &app,
                    error["error"].as_str().unwrap_or("retake не начался"),
                    true,
                ),
                Err(error) => crate::toast(&app, &error, true),
            }
        });
    });
}

fn cover(app: &AppWindow, client: &Client, mode: &str, id: &str) {
    let caption = app.get_ace_caption().trim().to_string();
    if caption.is_empty() {
        return crate::toast(app, "Сначала опиши в «Замысле» стиль нового кавера.", true);
    }
    let seed = app
        .get_ace_seed()
        .trim()
        .parse::<i64>()
        .map(|n| json!(n))
        .unwrap_or(json!(""));
    let id = id.to_string();
    let weak = app.as_weak();
    let client = client.clone();
    let mut body = json!({"action": "ace_cover", "preserve_score": mode != "cover-custom", "from_audio": mode == "cover-audio", "id": id, "caption": caption, "seed": seed,
        "lyrics": app.get_ace_lyrics().to_string(), "keyscale": app.get_ace_keyscale().to_string(),
        "sampler": app.get_ace_sampler().to_string()});
    if let Ok(value) = app.get_ace_bpm().trim().parse::<f64>() {
        body["bpm"] = json!(value);
    }
    if let Ok(value) = app.get_ace_timesignature().trim().parse::<u32>() {
        body["timesignature"] = json!(value);
    }
    if let Ok(value) = app.get_ace_steps().trim().parse::<u32>() {
        body["steps"] = json!(value);
    }
    if let Ok(value) = app.get_ace_redo().trim().parse::<u32>() {
        body["redo"] = json!(value);
    }
    app.set_ace_status(s("Снимаю партию с референса и пишу кавер…"));
    std::thread::spawn(move || {
        let got = client.post("/api/music", body);
        let _ = weak.upgrade_in_event_loop(move |app| {
            let Some(st) = state() else { return };
            match got {
                Ok(job) if job["id"].is_string() => {
                    let next = job["id"].as_str().unwrap_or("").to_string();
                    upsert(&st, job);
                    show(&app, &st);
                    watch(&app, &client, next);
                }
                Ok(error) => crate::toast(
                    &app,
                    error["error"].as_str().unwrap_or("кавер не начался"),
                    true,
                ),
                Err(error) => crate::toast(&app, &error, true),
            }
        });
    });
}

fn upload(app: &AppWindow, client: &Client, _st: &Rc<RefCell<State>>) {
    let Some(path) = rfd::FileDialog::new()
        .set_title("Аудио-референс для ACE")
        .add_filter("Аудио", &["wav", "flac", "mp3", "ogg"])
        .pick_file()
    else {
        return;
    };
    let weak = app.as_weak();
    let client = client.clone();
    app.set_ace_status(s("Загружаю референс в библиотеку ACE…"));
    std::thread::spawn(move || {
        let got = client.post("/api/music", json!({"action": "ace_upload", "path": path}));
        let _ = weak.upgrade_in_event_loop(move |app| {
            let Some(st) = state() else { return };
            match got {
                Ok(job) if job["id"].is_string() => {
                    upsert(&st, job);
                    show(&app, &st);
                    crate::toast(
                        &app,
                        "Референс загружен. Опиши новый стиль и нажми «Кавер».",
                        false,
                    );
                }
                Ok(error) => crate::toast(
                    &app,
                    error["error"].as_str().unwrap_or("референс не загружен"),
                    true,
                ),
                Err(error) => crate::toast(&app, &error, true),
            }
        });
    });
}

fn midi(app: &AppWindow, client: &Client, audio: bool, id: &str) {
    let id = id.to_string();
    let weak = app.as_weak();
    let client = client.clone();
    app.set_ace_status(s("Экспортирую партию в MIDI…"));
    std::thread::spawn(move || {
        let got = client.post(
            "/api/music",
            json!({"action": "ace_midi", "id": id, "audio": audio, "background": true}),
        );
        let _ = weak.upgrade_in_event_loop(move |app| {
            let Some(st) = state() else { return };
            match got {
                Ok(job) if job["id"].is_string() => {
                    upsert(&st, job);
                    show(&app, &st);
                    watch(&app, &client, id);
                }
                Ok(error) => crate::toast(
                    &app,
                    error["error"].as_str().unwrap_or("MIDI не экспортирован"),
                    true,
                ),
                Err(error) => crate::toast(&app, &error, true),
            }
        });
    });
}

fn stems(app: &AppWindow, client: &Client, _st: &Rc<RefCell<State>>, id: &str) {
    let id = id.to_string();
    let weak = app.as_weak();
    let client = client.clone();
    app.set_ace_status(s("Demucs раскладывает трек на 4 стема…"));
    std::thread::spawn(move || {
        let got = client.post(
            "/api/music",
            json!({"action": "ace_stems", "id": id.clone()}),
        );
        let _ = weak.upgrade_in_event_loop(move |app| {
            let Some(st) = state() else { return };
            match got {
                Ok(job) if job["id"].is_string() => {
                    let count = job["stems"].as_array().map_or(0, Vec::len);
                    upsert(&st, job);
                    show(&app, &st);
                    if count == 4 {
                        crate::toast(
                            &app,
                            "4 WAV-стема готовы — можно импортировать их в Эвтерпу.",
                            false,
                        );
                    }
                    watch(&app, &client, id);
                }
                Ok(error) => crate::toast(
                    &app,
                    error["error"].as_str().unwrap_or("стемы не получены"),
                    true,
                ),
                Err(error) => crate::toast(&app, &error, true),
            }
        });
    });
}

fn stems_daw(app: &AppWindow, st: &Rc<RefCell<State>>, id: &str) {
    let Some(job) = st
        .borrow()
        .items
        .iter()
        .find(|row| row["id"] == id)
        .cloned()
    else {
        return;
    };
    let paths = job["stems"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|row| row["path"].as_str().map(str::to_string))
        .collect::<Vec<_>>();
    if paths.len() != 4 {
        return crate::toast(app, "Сначала разложи трек на стемы.", true);
    }
    for (lane, path) in paths.into_iter().enumerate() {
        crate::daw::edit::import_ace_audio_lane(app, path.into(), lane as i64);
    }
}

fn daw(app: &AppWindow, st: &Rc<RefCell<State>>, id: &str) {
    let Some(job) = st
        .borrow()
        .items
        .iter()
        .find(|row| row["id"] == id)
        .cloned()
    else {
        return;
    };
    let master = job["file"].as_str().unwrap_or("");
    if master.is_empty() {
        return crate::toast(app, "У этой генерации нет аудио-мастера.", true);
    }
    crate::daw::edit::import_ace_audio(app, master.into());
}

fn refresh(app: &AppWindow, client: &Client) {
    let Some(st) = state() else { return };
    let revision = {
        let mut state = st.borrow_mut();
        state.revision = state.revision.wrapping_add(1);
        state.revision
    };
    if !app.get_ace_busy() {
        app.set_ace_status(s("Обновляю список генераций…"));
    }
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let got = client
            .post("/api/music", json!({"action": "ace_list"}))
            .and_then(|data| {
                crate::daemon::project_rows(&data, "jobs")?;
                if !data["available"].is_boolean() {
                    return Err("Не получено состояние генератора".into());
                }
                Ok(data)
            });
        let _ = weak.upgrade_in_event_loop(move |app| {
            let Some(st) = state() else { return };
            if st.borrow().revision != revision {
                return;
            }
            match got {
                Ok(data) => {
                    app.set_ace_available(data["available"].as_bool().unwrap_or(false));
                    st.borrow_mut().items = data["jobs"].as_array().cloned().unwrap_or_default();
                    let busy = show(&app, &st);
                    if let Some(active) = st
                        .borrow()
                        .items
                        .iter()
                        .find(|row| active_job(row))
                        .and_then(|row| row["id"].as_str())
                        .map(str::to_string)
                    {
                        watch(&app, &client, active);
                    } else if !busy {
                        WATCH_TICKET.fetch_add(1, Ordering::Relaxed);
                        app.set_ace_status(s(if app.get_ace_available() {
                            "Готово к новой генерации."
                        } else {
                            "Генератор недоступен. Проверь установку ACE и обнови список."
                        }));
                    }
                }
                Err(error) => {
                    app.set_ace_available(false);
                    app.set_ace_status(s(format!("Не удалось обновить список. {error}")));
                }
            }
        });
    });
}

fn watch(app: &AppWindow, client: &Client, id: String) {
    let ticket = WATCH_TICKET.fetch_add(1, Ordering::Relaxed) + 1;
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        loop {
            if WATCH_TICKET.load(Ordering::Relaxed) != ticket {
                return;
            }
            let got = client
                .post("/api/music", json!({"action": "ace_job", "id": id}))
                .and_then(|job| {
                    if job["id"] != id {
                        return Err("Не удалось проверить выбранную генерацию".into());
                    }
                    Ok(job)
                });
            let finished = !got.as_ref().is_ok_and(active_job);
            let _ = weak.upgrade_in_event_loop(move |app| {
                if WATCH_TICKET.load(Ordering::Relaxed) != ticket {
                    return;
                }
                let Some(st) = state() else { return };
                match got {
                    Ok(job) => {
                        upsert(&st, job.clone());
                        show(&app, &st);
                        if finished {
                            let (text, error) = outcome(&job);
                            app.set_ace_status(s(text));
                            crate::toast(&app, text, error);
                        }
                    }
                    Err(error) => {
                        app.set_ace_status(s(format!("Проверка прервана. Обнови список. {error}")))
                    }
                }
            });
            if finished {
                return;
            }
            std::thread::sleep(Duration::from_secs(2));
        }
    });
}

fn upsert(st: &Rc<RefCell<State>>, job: Value) {
    let mut st = st.borrow_mut();
    st.revision = st.revision.wrapping_add(1);
    if let Some(old) = st.items.iter_mut().find(|row| row["id"] == job["id"]) {
        *old = job;
    } else {
        st.items.insert(0, job);
    }
}

fn outcome(job: &Value) -> (&str, bool) {
    if job["status"] == "stopped" {
        return ("Остановлено", false);
    }
    if job["status"] == "failed" || job["stem_status"] == "failed" || job["midi_status"] == "failed"
    {
        return (
            job["error"].as_str().unwrap_or("Ошибка обработки трека"),
            true,
        );
    }
    if job["status"] == "paused" {
        return ("На паузе", false);
    }
    if job["status"] != "complete" {
        return ("Нет подтверждения готовности. Обнови список.", true);
    }
    match job["operation"].as_str() {
        Some("midi") => ("MIDI сохранён в папке генераций", false),
        Some("stems") => ("Готовы четыре WAV-дорожки", false),
        Some("upload") => ("Референс загружен", false),
        _ if job["music"] == false => ("Партитура готова", false),
        _ => ("Готово · MP3 и FLAC сохранены", false),
    }
}

fn active_job(job: &Value) -> bool {
    matches!(
        job["status"].as_str().unwrap_or(""),
        "queued" | "running" | "stopping"
    ) || job["stem_status"] == "running"
        || job["midi_status"] == "running"
}

fn status_name(status: &str) -> (&str, i32) {
    match status {
        "complete" => ("Готово", 2),
        "failed" => ("Ошибка", 3),
        "stopped" => ("Остановлено", 3),
        "running" => ("Генерация", 1),
        "stopping" => ("Останавливаю", 1),
        "queued" => ("В очереди", 1),
        "paused" => ("На паузе", 0),
        _ => ("Статус неизвестен", 3),
    }
}

fn show(app: &AppWindow, st: &Rc<RefCell<State>>) -> bool {
    let st = st.borrow();
    let busy = st.items.iter().any(active_job);
    let rows = st
        .items
        .iter()
        .map(|job| {
            let (status, tone) = if job["midi_status"] == "running" {
                ("Снимаю MIDI", 1)
            } else if job["stem_status"] == "running" {
                ("Разделяю стемы", 1)
            } else if job["status"] == "running" && job["phase"] == "score" {
                ("Снимаю ноты", 1)
            } else if job["phase"] == "saving" && job["status"] == "running" {
                ("Сохраняю", 1)
            } else if job["midi_status"] == "failed" || job["stem_status"] == "failed" {
                ("Ошибка экспорта", 3)
            } else {
                status_name(job["status"].as_str().unwrap_or(""))
            };
            let seconds = job["seconds"].as_f64().unwrap_or(0.0).round() as u64;
            let seed = job["seed"].as_i64().unwrap_or(0);
            let at = job["created"].as_f64().unwrap_or(0.0) as i64;
            let when = Local
                .timestamp_opt(at, 0)
                .single()
                .map(|d| d.format("%d.%m %H:%M").to_string())
                .unwrap_or_default();
            let musical = [
                job["bpm"]
                    .as_f64()
                    .map(|v| format!("{v:.0} BPM"))
                    .unwrap_or_default(),
                job["keyscale"].as_str().unwrap_or("").to_string(),
                job["timesignature"]
                    .as_i64()
                    .map(|v| format!("{v}/4"))
                    .unwrap_or_default(),
            ]
            .into_iter()
            .filter(|v| !v.is_empty())
            .collect::<Vec<_>>()
            .join(" · ");
            AceItem {
                id: s(job["id"].as_str().unwrap_or("")),
                title: s(job["caption"].as_str().unwrap_or("Без описания")),
                meta: s(format!(
                    "{}:{:02} · seed {} · {}{}{}",
                    seconds / 60,
                    seconds % 60,
                    seed,
                    when,
                    if musical.is_empty() { "" } else { " · " },
                    musical
                )),
                status: s(status),
                tone,
                playing: st.playing == job["id"],
                busy: matches!(job["status"].as_str(), Some("queued" | "running"))
                    && job["operation"] != "upload"
                    && job["phase"] != "saving",
                playable: !job["url"].as_str().unwrap_or("").is_empty(),
                master: !busy
                    && job["status"] == "complete"
                    && !job["file"].as_str().unwrap_or("").is_empty(),
                stems: job["stems"].as_array().is_some_and(|rows| !rows.is_empty()),
            }
        })
        .collect::<Vec<_>>();
    app.set_ace_items(model(rows));
    app.set_ace_busy(busy);
    if let Some(job) = st.items.iter().find(|row| active_job(row)) {
        app.set_ace_status(s(if job["midi_status"] == "running" {
            "Подготовка MIDI · можно уйти со страницы".into()
        } else if job["stem_status"] == "running" {
            "Demucs · разделяю четыре дорожки".into()
        } else if job["phase"] == "score" {
            "SheetSage2 · снимаю партитуру исходника".into()
        } else if job["phase"] == "saving" {
            "Сохраняю мастер и превью…".into()
        } else {
            format!(
                "ACE-Music · записано {} с",
                job["seconds"].as_f64().unwrap_or(0.0).round()
            )
        }));
    }
    busy
}

fn play(app: &AppWindow, client: &Client, st: &Rc<RefCell<State>>, id: &str) {
    if st.borrow().playing == id {
        stop_playing(st);
        show(app, st);
        return;
    }
    let Some(job) = st
        .borrow()
        .items
        .iter()
        .find(|row| row["id"] == id)
        .cloned()
    else {
        return;
    };
    let url = job["master_url"]
        .as_str()
        .filter(|u| !u.is_empty())
        .or_else(|| job["url"].as_str())
        .unwrap_or("")
        .to_string();
    if url.is_empty() {
        return;
    }
    let ticket = PREVIEW.reserve();
    st.borrow_mut().playing = id.to_string();
    show(app, st);
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let rate = player::output_rate().unwrap_or(RATE);
        let pcm = client
            .bytes(&url)
            .ok()
            .and_then(|audio| crate::speech::decode_channels(&audio, rate, 2));
        let result = pcm
            .ok_or_else(|| "Не удалось прочитать музыку".to_owned())
            .and_then(|samples| ticket.play(samples, rate, 2));
        let _ = weak.upgrade_in_event_loop(move |app| {
            if !PREVIEW.release(ticket) {
                return;
            }
            let Some(st) = state() else { return };
            st.borrow_mut().playing.clear();
            show(&app, &st);
            if let Err(error) = result {
                crate::toast(&app, &error, true);
            }
        });
    });
}

fn stop_playing(st: &Rc<RefCell<State>>) {
    PREVIEW.stop();
    st.borrow_mut().playing.clear();
}

#[cfg(test)]
mod catalog_tests {
    use super::*;

    #[test]
    fn paused_job_is_not_a_finished_render_or_a_waiting_job() {
        let job = json!({"id":"track","status":"paused"});
        assert!(!active_job(&job));
        assert_eq!(outcome(&job).0, "На паузе");
        assert_eq!(status_name("paused").0, "На паузе");
    }

    #[test]
    fn unknown_state_cannot_announce_saved_files() {
        assert!(outcome(&json!({"id":"x"})).1);
        assert_eq!(status_name("unknown").1, 3);
    }
}
