
use std::cell::RefCell;
use std::rc::Rc;
use std::time::Duration;

use serde_json::{Value, json};
use slint::ComponentHandle;

use crate::daemon::{Client, enc};
use crate::{AppWindow, VsItem, VsSample, VsTune, VsVoice, model, player, s};

const RATE: u32 = 24_000;
const SAMPLE_KEY: &str = "~образец";
const SOURCE_KEY: &str = "~исходник";
const SOURCE_MAX_SECS: f32 = 120.0;
const SAMPLE_MAX_SECS: f32 = 30.0;
const EXPRESSIVE_BASE: f32 = 3.0;

struct Sample {
    name: String,
    pcm: Vec<f32>,
}
static PREVIEW: player::Source = player::Source::new();

#[derive(Default)]
struct State {
    text: String,
    engine: String,
    voice: String,
    voices: Vec<(String, String)>,
    cosy_available: bool,
    cosy_device: String,
    mood: String,
    moods: Vec<(String, String)>,
    mood_voices: Vec<String>,
    items: Vec<Value>,
    playing: String,
    armed: String,
    autoplay: bool,
    loaded: bool,
    voice_request: u64,
    list_request: u64,
    recording_dir: Option<String>,
    sample: Option<Sample>,
    sample_ok: bool,
    sample_text: String,
    source: Option<Sample>,
    recording: bool,
    source_recording: bool,
    transcribing: bool,
    tempo: f32,
    expressive: f32,
    tuned: bool,
}

thread_local! {
    static STATE: RefCell<Option<Rc<RefCell<State>>>> = const { RefCell::new(None) };
    static REC_TICK: RefCell<Option<slint::Timer>> = const { RefCell::new(None) };
}

fn state() -> Option<Rc<RefCell<State>>> {
    STATE.with(|c| c.borrow().clone())
}

pub fn wire(app: &AppWindow, client: Client) {
    let st = Rc::new(RefCell::new(State {
        engine: "zonos".into(),
        expressive: EXPRESSIVE_BASE,
        ..State::default()
    }));
    STATE.with(|c| *c.borrow_mut() = Some(st.clone()));
    app.set_vs_note(s("Записей пока нет. Впиши текст слева и нажми «Озвучить»."));
    show_tune(app, &st.borrow());
    let weak = app.as_weak();
    app.on_vs_act(move |what, arg| {
        let Some(app) = weak.upgrade() else { return };
        act(&app, &client, &st, what.as_str(), arg.as_str());
    });
}

pub fn opened(app: &AppWindow, client: &Client) {
    let Some(st) = state() else { return };
    if !st.borrow().loaded {
        st.borrow_mut().loaded = true;
        load_voices(app, client);
    }
    load_items(app, client);
}

fn act(app: &AppWindow, client: &Client, st: &Rc<RefCell<State>>, what: &str, arg: &str) {
    match what {
        "refresh" => {
            load_voices(app, client);
            load_items(app, client);
        }
        "section" => {
            let tab = arg.parse::<i32>().unwrap_or(0).clamp(0, 3);
            app.set_vs_tab(tab);
            if tab == 3 {
                act(app, client, st, "engine", "cosyvoice");
            }
        }
        "text" => {
            st.borrow_mut().text = arg.to_string();
            app.set_vs_text(s(arg));
        }
        "text-clear" => {
            st.borrow_mut().text.clear();
            app.set_vs_text(s(""));
            app.set_vs_text_stamp(app.get_vs_text_stamp() + 1);
        }
        "voice" => {
            st.borrow_mut().voice = arg.to_string();
            show_voices(app, &st.borrow());
        }
        "engine" => {
            let mut s = st.borrow_mut();
            if s.engine != arg {
                s.engine = arg.to_string();
                s.tempo = if arg == "cosyvoice" { 1.0 } else { 0.0 };
                s.tuned = false;
            }
            if arg == "cosyvoice" && s.voice != SAMPLE_KEY && !s.voice.starts_with("saved:") {
                s.voice = "eliza".into();
            }
            drop(s);
            show_voices(app, &st.borrow());
            ensure_transcript(app, client, st);
        }
        "sample-text" => {
            st.borrow_mut().sample_text = arg.to_string();
            app.set_vs_sample_text(s(arg));
        }
        "mood" => {
            let mut s = st.borrow_mut();
            s.mood = if s.mood == arg {
                String::new()
            } else {
                arg.to_string()
            };
            drop(s);
            show_voices(app, &st.borrow());
        }
        "say" => say(app, client, st, false),
        "autoplay" => {
            st.borrow_mut().autoplay = true;
            app.set_vs_status(s("Заиграет само, как склеится."));
        }
        "play" => play(app, client, st, arg),
        "stop" => {
            stop_playing(st);
            show_items(app, &st.borrow());
            show_sample(app, &st.borrow());
            show_source(app, &st.borrow());
        }
        "reuse" => {
            let text = st
                .borrow()
                .items
                .iter()
                .find(|x| x["id"] == arg)
                .map(|x| x["text"].as_str().unwrap_or("").to_string());
            if let Some(text) = text {
                st.borrow_mut().text = text.clone();
                app.set_vs_text(s(&text));
                app.set_vs_text_stamp(app.get_vs_text_stamp() + 1);
            }
        }
        "delete" => {
            if st.borrow().armed != arg {
                st.borrow_mut().armed = arg.to_string();
                show_items(app, &st.borrow());
                return;
            }
            st.borrow_mut().armed.clear();
            let weak = app.as_weak();
            let client = client.clone();
            let body = json!({ "action": "delete", "id": arg });
            show_items(app, &st.borrow());
            std::thread::spawn(move || {
                let result = client.post("/api/voice/studio", body);
                let _ = weak.upgrade_in_event_loop(move |app| match result {
                    Ok(_) => load_items(&app, &client),
                    Err(e) => crate::toast(&app, &e, true),
                });
            });
        }
        "sample-pick" => pick_sample(app, None, client),
        "sample-file" => pick_sample(app, Some(std::path::PathBuf::from(arg)), client),
        "sample-rec" => record(app, client, st),
        "sample-play" => play_sample(app, st),
        "sample-clear" => {
            stop_playing(st);
            st.borrow_mut().sample = None;
            show_sample(app, &st.borrow());
        }
        "save-sample" => save_sample(app, client, st),
        "source-file" => pick_source(app, Some(std::path::PathBuf::from(arg))),
        "source-pick" => pick_source(app, None),
        "source-rec" => record_source(app, st),
        "source-play" => play_source(app, st),
        "preview" => say(app, client, st, true),
        "export" => export_recording(app, client, arg),
        "normalize" => {
            stop_playing(st);
            if let Some(src) = &mut st.borrow_mut().source {
                let peak = src.pcm.iter().fold(0f32, |v, x| v.max(x.abs()));
                if peak > 0.001 {
                    for x in &mut src.pcm {
                        *x *= 0.89 / peak;
                    }
                }
            }
            show_source(app, &st.borrow());
        }
        "source-clear" => {
            stop_playing(st);
            st.borrow_mut().source = None;
            show_source(app, &st.borrow());
        }
        "revoice" => say(app, client, st, false),
        "tempo" | "expressive" => {
            let Some(v) = parse_num(arg) else { return };
            let mut s = st.borrow_mut();
            if what == "tempo" {
                s.tempo = if current_engine(&s) == "cosyvoice" {
                    v.clamp(0.5, 2.0)
                } else {
                    v.clamp(-2.0, 2.0)
                }
            } else {
                s.expressive = v.clamp(0.0, 5.0)
            }
            s.tuned = true;
            drop(s);
            show_tune(app, &st.borrow());
        }
        "tune-reset" => {
            let mut s = st.borrow_mut();
            s.tempo = if current_engine(&s) == "cosyvoice" {
                1.0
            } else {
                0.0
            };
            (s.expressive, s.tuned) = (EXPRESSIVE_BASE, false);
            drop(s);
            show_tune(app, &st.borrow());
        }
        "folder" => {
            let dir = recording_directory(st.borrow().recording_dir.as_deref());
            crate::profile::open_folder(app, dir)
        }
        _ => {}
    }
}

fn stop_playing(st: &Rc<RefCell<State>>) {
    PREVIEW.stop();
    st.borrow_mut().playing.clear();
}

fn parse_num(text: &str) -> Option<f32> {
    text.trim()
        .replace(',', ".")
        .trim_start_matches('+')
        .parse::<f32>()
        .ok()
        .filter(|v| v.is_finite())
}

fn load_voices(app: &AppWindow, client: &Client) {
    let Some(st) = state() else { return };
    let request = {
        let mut state = st.borrow_mut();
        state.voice_request = state.voice_request.wrapping_add(1);
        state.voice_request
    };
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let got = client
            .post("/api/voice/studio", json!({ "action": "voices" }))
            .and_then(|v| {
                if v["voices"].as_array().is_none_or(|rows| {
                    rows.iter()
                        .any(|row| !row["key"].is_string() || !row["title"].is_string())
                }) {
                    return Err("Не удалось прочитать список голосов".into());
                }
                Ok(v)
            });
        let _ = weak.upgrade_in_event_loop(move |app| {
            let Some(st) = state() else { return };
            if st.borrow().voice_request != request {
                return;
            }
            match got {
                Ok(v) => {
                    let mut st = st.borrow_mut();
                    st.loaded = true;
                    app.set_vs_voice_error(s(""));
                    st.voices = v["voices"]
                        .as_array()
                        .map(|a| {
                            a.iter()
                                .map(|x| {
                                    (
                                        x["key"].as_str().unwrap_or("").to_string(),
                                        x["title"].as_str().unwrap_or("").to_string(),
                                    )
                                })
                                .collect()
                        })
                        .unwrap_or_default();
                    if st.voice.is_empty() {
                        st.voice = v["current"].as_str().unwrap_or("").to_string();
                    }
                    let pair = |x: &Value| {
                        (
                            x["key"].as_str().unwrap_or("").to_string(),
                            x["title"].as_str().unwrap_or("").to_string(),
                        )
                    };
                    st.moods = v["moods"]
                        .as_array()
                        .map(|a| a.iter().map(pair).collect())
                        .unwrap_or_default();
                    st.mood_voices = v["mood_voices"]
                        .as_array()
                        .map(|a| {
                            a.iter()
                                .filter_map(|x| x.as_str().map(str::to_string))
                                .collect()
                        })
                        .unwrap_or_default();
                    st.sample_ok = v["sample_ok"].as_bool().unwrap_or(false);
                    if st.engine.is_empty() {
                        st.engine = v["current_engine"].as_str().unwrap_or("zonos").to_string();
                    }
                    if let Some(cosy) = v["engines"]
                        .as_array()
                        .and_then(|rows| rows.iter().find(|row| row["key"] == "cosyvoice"))
                    {
                        st.cosy_available = cosy["available"].as_bool().unwrap_or(false);
                        st.cosy_device = cosy["device"].as_str().unwrap_or("cpu").to_string();
                    }
                    show_voices(&app, &st);
                }
                Err(e) => {
                    st.borrow_mut().loaded = false;
                    app.set_vs_voice_error(s(format!("Не удалось загрузить голоса. {e}")));
                }
            }
        });
    });
}

fn lively(st: &State) -> bool {
    st.engine != "cosyvoice" && (st.voice == SAMPLE_KEY || st.mood_voices.contains(&st.voice))
}

fn tunable(st: &State) -> bool {
    current_engine(st) == "cosyvoice" || lively(st)
}

fn current_engine(st: &State) -> &str {
    if st.engine.is_empty() {
        "zonos"
    } else {
        &st.engine
    }
}

fn show_voices(app: &AppWindow, st: &State) {
    let mut rows: Vec<VsVoice> = if current_engine(st) == "cosyvoice" {
        st.voices
            .iter()
            .filter(|(k, _)| k == "eliza" || k.starts_with("saved:"))
            .map(|(k, t)| VsVoice {
                key: s(k),
                title: s(t),
                on: *k == st.voice,
                badge: s(if k.starts_with("saved:") {
                    "сохранён"
                } else {
                    "CosyVoice3"
                }),
            })
            .collect()
    } else {
        st.voices
            .iter()
            .map(|(k, t)| VsVoice {
                key: s(k),
                title: s(t),
                on: *k == st.voice,
                badge: s(if st.mood_voices.contains(k) {
                    "живой"
                } else {
                    ""
                }),
            })
            .collect()
    };
    if st.sample_ok {
        rows.push(VsVoice {
            key: s(SAMPLE_KEY),
            title: s("Свой — по образцу"),
            on: st.voice == SAMPLE_KEY,
            badge: s("разовый"),
        });
    }
    app.set_vs_voices(model(rows));
    app.set_vs_engine(s(current_engine(st)));
    app.set_vs_cosy_available(st.cosy_available);
    app.set_vs_cosy_note(s(format!(
        "{} · Qwen на время генерации выгружается",
        st.cosy_device.to_uppercase()
    )));
    app.set_vs_sample_text(s(&st.sample_text));
    let chips: Vec<VsVoice> = st
        .moods
        .iter()
        .map(|(k, t)| VsVoice {
            key: s(k),
            title: s(t),
            on: *k == st.mood,
            badge: s(""),
        })
        .collect();
    app.set_vs_moods(model(chips));
    app.set_vs_moods_on(tunable(st));
    show_sample(app, st);
    show_tune(app, st);
}

fn show_sample(app: &AppWindow, st: &State) {
    let (name, meta, wave) = match &st.sample {
        Some(x) => {
            let secs = x.pcm.len() as f32 / RATE as f32;
            let hint = if secs < 4.0 {
                " · коротко: лучше 10–20 с"
            } else {
                ""
            };
            (
                x.name.clone(),
                format!("{}{hint}", clock(secs as f64)),
                peaks_path(&x.pcm, 64),
            )
        }
        None => Default::default(),
    };
    app.set_vs_sample(VsSample {
        shown: st.voice == SAMPLE_KEY,
        ready: st.sample.is_some(),
        name: s(name),
        meta: s(meta),
        wave: s(wave),
        rec: st.recording,
        playing: st.playing == SAMPLE_KEY,
    });
}

fn show_source(app: &AppWindow, st: &State) {
    let (name, meta, wave) = match &st.source {
        Some(x) => {
            let secs = x.pcm.len() as f32 / RATE as f32;
            (x.name.clone(), clock(secs as f64), peaks_path(&x.pcm, 64))
        }
        None => Default::default(),
    };
    app.set_vs_source(VsSample {
        shown: true,
        ready: st.source.is_some(),
        name: s(name),
        meta: s(meta),
        wave: s(wave),
        rec: st.source_recording,
        playing: st.playing == SOURCE_KEY,
    });
}

fn show_tune(app: &AppWindow, st: &State) {
    app.set_vs_tune(VsTune {
        on: tunable(st),
        tempo: st.tempo,
        expressive: st.expressive,
        tuned: st.tuned,
    });
}

fn peaks_path(pcm: &[f32], n: usize) -> String {
    if pcm.is_empty() || n == 0 {
        return String::new();
    }
    let chunk = pcm.len().div_ceil(n).max(1);
    let peaks: Vec<f32> = pcm
        .chunks(chunk)
        .map(|c| c.iter().fold(0f32, |m, v| m.max(v.abs())))
        .collect();
    let top = peaks.iter().cloned().fold(1e-4f32, f32::max);
    peaks
        .iter()
        .enumerate()
        .map(|(i, p)| {
            let h = (p / top * 18.0).max(0.8);
            format!(
                "M{} {:.1}L{} {:.1}",
                i * 2 + 1,
                20.0 - h,
                i * 2 + 1,
                20.0 + h
            )
        })
        .collect::<Vec<_>>()
        .join("")
}

fn decode_file(path: &std::path::Path, max_secs: f32) -> Result<Vec<f32>, String> {
    let out = std::process::Command::new("ffmpeg")
        .args(["-v", "error", "-i"])
        .arg(path)
        .args([
            "-t",
            &(max_secs + 0.1).to_string(),
            "-f",
            "f32le",
            "-ac",
            "1",
            "-ar",
            &RATE.to_string(),
            "pipe:1",
        ])
        .output()
        .map_err(|e| format!("ffmpeg не запустился: {e}"))?;
    if !out.status.success() {
        return Err(format!(
            "не звук или битый файл: {}",
            String::from_utf8_lossy(&out.stderr)
                .lines()
                .next()
                .unwrap_or("")
        ));
    }
    let pcm: Vec<f32> = out
        .stdout
        .as_chunks::<4>()
        .0
        .iter()
        .map(|b| f32::from_le_bytes([b[0], b[1], b[2], b[3]]))
        .collect();
    if pcm.len() > (max_secs * RATE as f32) as usize {
        return Err(format!(
            "Запись длиннее {max_secs} с. Выбери фрагмент, чтобы не потерять конец."
        ));
    }
    check_pcm(pcm)
}

fn check_pcm(pcm: Vec<f32>) -> Result<Vec<f32>, String> {
    if pcm.len() < RATE as usize {
        return Err("в образце меньше секунды звука".into());
    }
    if pcm.iter().fold(0f32, |m, v| m.max(v.abs())) < 0.01 {
        return Err("в образце одна тишина".into());
    }
    Ok(pcm)
}

fn sample_wav(pcm: &[f32]) -> Result<Vec<u8>, String> {
    let spec = hound::WavSpec {
        channels: 1,
        sample_rate: RATE,
        bits_per_sample: 16,
        sample_format: hound::SampleFormat::Int,
    };
    let mut cur = std::io::Cursor::new(Vec::new());
    {
        let mut w = hound::WavWriter::new(&mut cur, spec).map_err(|e| e.to_string())?;
        for v in pcm {
            w.write_sample((v.clamp(-1.0, 1.0) * 32767.0) as i16)
                .map_err(|e| e.to_string())?;
        }
        w.finalize().map_err(|e| e.to_string())?;
    }
    Ok(cur.into_inner())
}

fn set_sample(
    app: &AppWindow,
    got: Result<(String, Vec<f32>), String>,
    client: &Client,
    st: &Rc<RefCell<State>>,
) {
    match got {
        Ok((name, pcm)) => {
            {
                let mut state = st.borrow_mut();
                state.sample = Some(Sample { name, pcm });
                state.sample_text.clear();
            }
            app.set_vs_status(s(
                "Образец готов: распознаю его текст, при необходимости поправь ниже.",
            ));
            ensure_transcript(app, client, st);
        }
        Err(e) => app.set_vs_status(s(format!("Образец не взялся: {e}"))),
    }
    show_sample(app, &st.borrow());
}

fn ensure_transcript(app: &AppWindow, client: &Client, st: &Rc<RefCell<State>>) {
    let body = {
        let state = st.borrow();
        if current_engine(&state) != "cosyvoice"
            || state.transcribing
            || !state.sample_text.is_empty()
        {
            return;
        }
        let Some(sample) = &state.sample else { return };
        match sample_wav(&sample.pcm) {
            Ok(wav) => {
                use base64::Engine;
                json!({"action": "transcribe_sample", "sample": base64::engine::general_purpose::STANDARD.encode(wav)})
            }
            Err(_) => return,
        }
    };
    st.borrow_mut().transcribing = true;
    app.set_vs_status(s("Распознаю текст образца через STT…"));
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let got = client.post("/api/voice/studio", body);
        let _ = weak.upgrade_in_event_loop(move |app| {
            let Some(st) = state() else { return };
            let mut state = st.borrow_mut();
            state.transcribing = false;
            match got {
                Ok(v) => {
                    let text = v["text"].as_str().unwrap_or("").to_string();
                    state.sample_text = text.clone();
                    app.set_vs_sample_text(s(text));
                    app.set_vs_status(s(
                        "Текст образца распознан — можно поправить перед озвучкой.",
                    ));
                }
                Err(e) => app.set_vs_status(s(format!(
                    "STT не распознал текст: {e}. Впиши его вручную."
                ))),
            }
            drop(state);
            show_sample(&app, &st.borrow());
        });
    });
}

fn save_sample(app: &AppWindow, client: &Client, st: &Rc<RefCell<State>>) {
    let body = {
        let state = st.borrow();
        let Some(sample) = &state.sample else {
            app.set_vs_status(s("Сначала выбери или запиши голос."));
            return;
        };
        use base64::Engine;
        match sample_wav(&sample.pcm) {
            Ok(wav) => {
                json!({"action": "save_sample", "sample": base64::engine::general_purpose::STANDARD.encode(wav),
                              "sample_name": sample.name, "sample_text": state.sample_text})
            }
            Err(e) => {
                app.set_vs_status(s(e));
                return;
            }
        }
    };
    app.set_vs_status(s("Сохраняю голос в библиотеку…"));
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let got = client.post("/api/voice/studio", body);
        let _ = weak.upgrade_in_event_loop(move |app| {
            let Some(st) = state() else { return };
            match got {
                Ok(v) => {
                    st.borrow_mut().voice = v["key"].as_str().unwrap_or("").to_string();
                    app.set_vs_status(s("Голос сохранён и выбран для следующих записей."));
                    load_voices(&app, &client);
                }
                Err(e) => app.set_vs_status(s(format!("Голос не сохранился: {e}"))),
            }
        });
    });
}

fn pick_sample(app: &AppWindow, path: Option<std::path::PathBuf>, client: &Client) {
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let path = path.or_else(|| {
            rfd::FileDialog::new()
                .set_title("Образец голоса: 10–20 секунд чистой речи")
                .add_filter(
                    "Звук",
                    &[
                        "wav", "mp3", "ogg", "opus", "flac", "m4a", "aac", "webm", "WAV", "MP3",
                        "OGG", "FLAC", "M4A",
                    ],
                )
                .pick_file()
        });
        let Some(path) = path else { return };
        let name = path
            .file_name()
            .map(|n| n.to_string_lossy().to_string())
            .unwrap_or_else(|| "образец".into());
        let got = decode_file(&path, SAMPLE_MAX_SECS).map(|pcm| (name, pcm));
        let _ = weak.upgrade_in_event_loop(move |app| {
            let Some(st) = state() else { return };
            set_sample(&app, got, &client, &st)
        });
    });
}

fn record(app: &AppWindow, client: &Client, st: &Rc<RefCell<State>>) {
    if !st.borrow().recording {
        if let Err(e) = crate::voice::start() {
            app.set_vs_status(s(format!("Микрофон: {e}")));
            return;
        }
        stop_playing(st);
        st.borrow_mut().recording = true;
        app.set_vs_status(s(
            "Пишу образец: говори ровно и чисто, 10–20 секунд. Ещё щелчок — готово.",
        ));
        let weak = app.as_weak();
        let timer = slint::Timer::default();
        timer.start(
            slint::TimerMode::Repeated,
            Duration::from_millis(250),
            move || {
                let Some(app) = weak.upgrade() else { return };
                let mut sample = app.get_vs_sample();
                sample.meta = s(format!(
                    "запись {} · уровень {}",
                    clock(crate::voice::seconds() as f64),
                    "▮".repeat((crate::voice::level() * 8.0).ceil() as usize)
                ));
                app.set_vs_sample(sample);
            },
        );
        REC_TICK.with(|t| *t.borrow_mut() = Some(timer));
        show_sample(app, &st.borrow());
        return;
    }
    REC_TICK.with(|t| t.borrow_mut().take());
    st.borrow_mut().recording = false;
    let got = match crate::voice::finish() {
        Ok(Some(wav)) => crate::speech::decode_at(&wav, RATE)
            .ok_or_else(|| "запись не разобралась".to_string())
            .and_then(check_pcm)
            .map(|pcm| ("запись с микрофона".to_string(), pcm)),
        Ok(None) => Err("слишком коротко".into()),
        Err(e) => Err(e),
    };
    set_sample(app, got, client, st);
}

fn play_sample(app: &AppWindow, st: &Rc<RefCell<State>>) {
    play_clip(app, st, SAMPLE_KEY);
}

fn play_source(app: &AppWindow, st: &Rc<RefCell<State>>) {
    play_clip(app, st, SOURCE_KEY);
}

fn play_clip(app: &AppWindow, st: &Rc<RefCell<State>>, key: &str) {
    if st.borrow().playing == key {
        stop_playing(st);
        preview_state(app, &st.borrow());
        return;
    }
    let pcm = {
        let data = st.borrow();
        let clip = if key == SAMPLE_KEY {
            &data.sample
        } else {
            &data.source
        };
        let Some(clip) = clip else { return };
        clip.pcm.clone()
    };
    preview(app, st, key, move || Some(pcm));
}

fn preview_state(app: &AppWindow, st: &State) {
    show_sample(app, st);
    show_source(app, st);
    show_items(app, st);
}

fn preview(
    app: &AppWindow,
    st: &Rc<RefCell<State>>,
    id: &str,
    load: impl FnOnce() -> Option<Vec<f32>> + Send + 'static,
) {
    let ticket = PREVIEW.reserve();
    st.borrow_mut().playing = id.to_owned();
    preview_state(app, &st.borrow());
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let result = load()
            .ok_or_else(|| "Не удалось прочитать запись".to_owned())
            .and_then(|pcm| ticket.play(pcm, RATE, 1));
        let _ = weak.upgrade_in_event_loop(move |app| {
            if !PREVIEW.release(ticket) {
                return;
            }
            let Some(st) = state() else { return };
            st.borrow_mut().playing.clear();
            preview_state(&app, &st.borrow());
            if let Err(error) = result {
                crate::toast(&app, &error, true);
            }
        });
    });
}

fn set_source(app: &AppWindow, got: Result<(String, Vec<f32>), String>, st: &Rc<RefCell<State>>) {
    match got {
        Ok((name, pcm)) => {
            st.borrow_mut().source = Some(Sample { name, pcm });
            app.set_vs_status(s(
                "Исходная речь готова: выбери целевой голос на вкладке «Голос».",
            ));
        }
        Err(e) => app.set_vs_status(s(format!("Исходная запись не взялась: {e}"))),
    }
    show_source(app, &st.borrow());
}

fn pick_source(app: &AppWindow, path: Option<std::path::PathBuf>) {
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let path = path.or_else(|| {
            rfd::FileDialog::new()
                .set_title("Исходная речь для Revoice — до двух минут")
                .add_filter(
                    "Звук",
                    &[
                        "wav", "mp3", "ogg", "opus", "flac", "m4a", "aac", "webm", "WAV", "MP3",
                        "OGG", "FLAC", "M4A",
                    ],
                )
                .pick_file()
        });
        let Some(path) = path else { return };
        let name = path
            .file_name()
            .map(|n| n.to_string_lossy().to_string())
            .unwrap_or_else(|| "исходник".into());
        let got = decode_file(&path, SOURCE_MAX_SECS).map(|pcm| (name, pcm));
        let _ = weak.upgrade_in_event_loop(move |app| {
            let Some(st) = state() else { return };
            set_source(&app, got, &st);
        });
    });
}

fn record_source(app: &AppWindow, st: &Rc<RefCell<State>>) {
    if !st.borrow().source_recording {
        if let Err(e) = crate::voice::start() {
            app.set_vs_status(s(format!("Микрофон: {e}")));
            return;
        }
        stop_playing(st);
        st.borrow_mut().source_recording = true;
        app.set_vs_status(s("Пишу исходную речь для Revoice. Ещё щелчок — готово."));
        let weak = app.as_weak();
        let timer = slint::Timer::default();
        timer.start(
            slint::TimerMode::Repeated,
            Duration::from_millis(250),
            move || {
                let Some(app) = weak.upgrade() else { return };
                let mut source = app.get_vs_source();
                source.meta = s(format!(
                    "запись {} · уровень {}",
                    clock(crate::voice::seconds() as f64),
                    "▮".repeat((crate::voice::level() * 8.0).ceil() as usize)
                ));
                app.set_vs_source(source);
            },
        );
        REC_TICK.with(|t| *t.borrow_mut() = Some(timer));
        show_source(app, &st.borrow());
        return;
    }
    REC_TICK.with(|t| t.borrow_mut().take());
    st.borrow_mut().source_recording = false;
    let got = match crate::voice::finish() {
        Ok(Some(wav)) => crate::speech::decode_at(&wav, RATE)
            .ok_or_else(|| "запись не разобралась".to_string())
            .and_then(check_pcm)
            .map(|pcm| ("исходная запись с микрофона".to_string(), pcm)),
        Ok(None) => Err("слишком коротко".into()),
        Err(e) => Err(e),
    };
    set_source(app, got, st);
}

fn recording_directory(custom: Option<&str>) -> std::path::PathBuf {
    use std::path::{Component, PathBuf};
    custom
        .map(PathBuf::from)
        .filter(|p| {
            p.is_absolute()
                && p.file_name().is_some_and(|name| name == "voice-studio")
                && !p.components().any(|c| c == Component::ParentDir)
        })
        .unwrap_or_else(|| crate::profile::root().join("media/voice-studio"))
}

fn load_items(app: &AppWindow, client: &Client) {
    let Some(st) = state() else { return };
    let request = {
        let mut state = st.borrow_mut();
        state.list_request = state.list_request.wrapping_add(1);
        state.list_request
    };
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let got = client
            .post("/api/voice/studio", json!({ "action": "list" }))
            .and_then(|v| {
                crate::daemon::project_rows(&v, "items")?;
                Ok(v)
            });
        let _ = weak.upgrade_in_event_loop(move |app| {
            let Some(st) = state() else { return };
            if st.borrow().list_request != request {
                return;
            }
            match got {
                Ok(v) => {
                    app.set_vs_note(s("Записей пока нет. Впиши текст и нажми «Озвучить»."));
                    st.borrow_mut().recording_dir = v["directory"].as_str().map(str::to_owned);
                    st.borrow_mut().items = v["items"].as_array().cloned().unwrap_or_default();
                    show_items(&app, &st.borrow());
                }
                Err(e) => {
                    app.set_vs_note(s(format!("Не удалось получить записи. {e}")));
                    if !st.borrow().items.is_empty() {
                        crate::toast(&app, &e, true);
                    }
                }
            }
        });
    });
}

fn clock(secs: f64) -> String {
    let n = secs.round() as u64;
    format!("{}:{:02}", n / 60, n % 60)
}

fn show_items(app: &AppWindow, st: &State) {
    let rows = st
        .items
        .iter()
        .map(|x| {
            let id = x["id"].as_str().unwrap_or("").to_string();
            VsItem {
                text: s(x["text"].as_str().unwrap_or("")),
                voice: s(x["voice_title"].as_str().unwrap_or("")),
                dur: s(clock(x["seconds"].as_f64().unwrap_or(0.0))),
                when: s(chrono_like(x["at"].as_f64().unwrap_or(0.0))),
                sample: x["voice"].as_str().unwrap_or("").is_empty(),
                playing: id == st.playing,
                armed: id == st.armed,
                id: s(id),
            }
        })
        .collect();
    app.set_vs_items(model(rows));
}

fn chrono_like(at: f64) -> String {
    std::process::Command::new("date")
        .args(["-d", &format!("@{}", at as i64), "+%d.%m %H:%M"])
        .output()
        .ok()
        .map(|o| String::from_utf8_lossy(&o.stdout).trim().to_string())
        .unwrap_or_default()
}

fn say(app: &AppWindow, client: &Client, st: &Rc<RefCell<State>>, preview: bool) {
    let body = {
        let st = st.borrow();
        let text: String = st
            .text
            .trim()
            .chars()
            .take(if preview { 90 } else { usize::MAX })
            .collect();
        if app.get_vs_tab() != 3 && text.is_empty() {
            app.set_vs_status(s("Пустой текст — впиши, что сказать."));
            return;
        }
        if st.recording || st.source_recording {
            app.set_vs_status(s("Сначала закончи запись образца."));
            return;
        }
        if current_engine(&st) == "cosyvoice" && !st.cosy_available {
            app.set_vs_status(s("CosyVoice3 не найден. ZONOS3 по-прежнему доступен."));
            return;
        }
        match if app.get_vs_tab() == 3 {
            revoice_request(&st, preview)
        } else {
            say_body(&st, &text)
        } {
            Ok(b) => b,
            Err(e) => {
                app.set_vs_status(s(e));
                return;
            }
        }
    };
    let started = match client.post("/api/voice/studio", body.clone()) {
        Ok(v) => v,
        Err(e) => {
            app.set_vs_status(s(format!("Не взялась: {e}")));
            return;
        }
    };
    let job = started["job"].as_str().unwrap_or("").to_string();
    if job.is_empty() {
        app.set_vs_status(s("Демон не дал номер задания."));
        return;
    }
    {
        let mut st = st.borrow_mut();
        accepted_job(&mut st, &body);
        st.autoplay = false;
        app.set_vs_sample_text(s(&st.sample_text));
        show_sample(app, &st);
    }
    app.set_vs_busy(true);
    app.set_vs_progress(0.0);
    let (engine, device) = {
        let st = st.borrow();
        (current_engine(&st).to_string(), st.cosy_device.clone())
    };
    app.set_vs_status(s(if engine == "cosyvoice" {
        format!(
            "CosyVoice3 на {}: модель загружается, затем синтез.",
            device.to_uppercase()
        )
    } else {
        format!(
            "Озвучиваю: кусков {} — синтез на процессоре, это не быстро.",
            started["total"]
        )
    }));
    let weak = app.as_weak();
    let client = client.clone();
    let cosy = engine == "cosyvoice";
    std::thread::spawn(move || {
        loop {
            std::thread::sleep(Duration::from_millis(700));
            let got = client.post("/api/voice/studio", json!({ "action": "job", "job": job }));
            let finished = match &got {
                Ok(v) => v["state"] != "идёт",
                Err(_) => true,
            };
            let player_client = client.clone();
            let device = device.clone();
            let _ = weak.upgrade_in_event_loop(move |app| {
                let Some(st) = state() else { return };
                match got {
                    Ok(v) if v["state"] == "идёт" => {
                        let (done, total) = (
                            v["done"].as_f64().unwrap_or(0.0),
                            v["total"].as_f64().unwrap_or(1.0).max(1.0),
                        );
                        app.set_vs_progress((done / total) as f32);
                        app.set_vs_status(s(
                            if let Some(pos) = v["position"].as_u64().filter(|&n| n > 0) {
                                format!("В очереди · позиция {pos}")
                            } else if cosy {
                                format!(
                                    "CosyVoice3 на {}: синтез идёт, дождись файла.",
                                    device.to_uppercase()
                                )
                            } else {
                                format!("Озвучиваю: {} из {} кусков.", done, total)
                            },
                        ));
                    }
                    Ok(v) if v["state"] == "готово" => {
                        app.set_vs_busy(false);
                        let item = v["item"].clone();
                        app.set_vs_status(s(format!(
                            "Готово: {} речи.",
                            clock(item["seconds"].as_f64().unwrap_or(0.0))
                        )));
                        {
                            let mut state = st.borrow_mut();
                            state.list_request = state.list_request.wrapping_add(1);
                            state.items.retain(|row| row["id"] != item["id"]);
                            state.items.insert(0, item.clone());
                        }
                        show_items(&app, &st.borrow());
                        let id = item["id"].as_str().unwrap_or("").to_string();
                        let auto = st.borrow().autoplay;
                        if auto {
                            play(&app, &player_client, &st, &id);
                        }
                    }
                    Ok(v) => {
                        app.set_vs_busy(false);
                        app.set_vs_status(s(format!(
                            "Не вышло: {}",
                            v["error"].as_str().unwrap_or("ошибка")
                        )));
                    }
                    Err(e) => {
                        app.set_vs_busy(false);
                        app.set_vs_status(s(format!("Демон не ответил: {e}")));
                    }
                }
            });
            if finished {
                break;
            }
        }
    });
}

fn accepted_job(_st: &mut State, _body: &Value) {
}

#[cfg(test)]
fn revoice_body(st: &State) -> Result<Value, String> {
    revoice_request(st, false)
}

fn revoice_request(st: &State, preview: bool) -> Result<Value, String> {
    use base64::Engine;
    let Some(source) = &st.source else {
        return Err("Для Revoice сначала выбери или запиши исходную речь.".into());
    };
    let mut body = json!({"action": "revoice", "voice": st.voice, "source_name": source.name});
    body["source"] = json!(base64::engine::general_purpose::STANDARD.encode(sample_wav(
        &source.pcm[..if preview {
            source.pcm.len().min(8 * RATE as usize)
        } else {
            source.pcm.len()
        }]
    )?));
    if st.voice == SAMPLE_KEY {
        let Some(sample) = &st.sample else {
            return Err("Выбери целевой голос на вкладке «Голос».".into());
        };
        body["voice"] = json!("");
        body["sample"] =
            json!(base64::engine::general_purpose::STANDARD.encode(sample_wav(&sample.pcm)?));
        body["sample_name"] = json!(sample.name);
    }
    Ok(body)
}

fn say_body(st: &State, text: &str) -> Result<Value, String> {
    use base64::Engine;
    let engine = current_engine(st);
    let mut body = json!({ "action": "say", "engine": engine, "text": text, "voice": st.voice, "mood": st.mood });
    if st.voice == SAMPLE_KEY {
        let Some(sample) = &st.sample else {
            return Err("Голос «по образцу»: сначала дай образец — файл или запись.".into());
        };
        body["voice"] = json!("");
        body["sample"] =
            json!(base64::engine::general_purpose::STANDARD.encode(sample_wav(&sample.pcm)?));
        body["sample_name"] = json!(sample.name);
        if engine == "cosyvoice" && !st.sample_text.trim().is_empty() {
            body["sample_text"] = json!(st.sample_text.trim());
        }
    }
    if st.tuned && tunable(st) {
        body["tempo"] = json!(st.tempo);
        body["expressive"] = json!(st.expressive);
    }
    Ok(body)
}

fn play(app: &AppWindow, client: &Client, st: &Rc<RefCell<State>>, id: &str) {
    let client = client.clone();
    let url = format!("/api/voice/audio?id={}&n=0", enc(id));
    preview(app, st, id, move || {
        client
            .bytes(&url)
            .ok()
            .and_then(|ogg| crate::speech::decode_at(&ogg, RATE))
    });
}

fn export_recording(app: &AppWindow, client: &Client, id: &str) {
    use std::io::Write;
    let Some(path) = rfd::FileDialog::new()
        .add_filter("Аудио", &["wav", "flac", "mp3", "ogg"])
        .set_file_name(format!("{id}.wav"))
        .save_file()
    else {
        return;
    };
    let client = client.clone();
    let url = format!("/api/voice/audio?id={}&n=0", enc(id));
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let result = (|| -> Result<(), String> {
            let codec = match path.extension().and_then(|v| v.to_str()) {
                Some("ogg") => "copy",
                Some("mp3") => "libmp3lame",
                Some("flac") => "flac",
                Some("wav") => "pcm_s16le",
                _ => return Err("Укажи расширение wav, flac, mp3 или ogg".into()),
            };
            let bytes = client.bytes(&url).map_err(|e| e.to_string())?;
            let mut proc = std::process::Command::new("ffmpeg")
                .args(["-v", "error", "-y", "-i", "pipe:0", "-c:a", codec])
                .arg(path)
                .stdin(std::process::Stdio::piped())
                .spawn()
                .map_err(|e| e.to_string())?;
            let sent = proc.stdin.take().unwrap().write_all(&bytes);
            let status = proc.wait().map_err(|e| e.to_string())?;
            if !status.success() || sent.is_err() {
                return Err("Ошибка экспорта аудио".into());
            }
            Ok(())
        })();
        let _ = weak.upgrade_in_event_loop(move |app| {
            app.set_vs_status(s(result
                .err()
                .unwrap_or_else(|| "Запись экспортирована".into())))
        });
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn studio_path_follows_custom_tts_output_and_accepts_older_servers() {
        let custom = std::env::temp_dir().join("Демо").join("voice-studio");
        assert_eq!(recording_directory(custom.to_str()), custom);
        let default = crate::profile::root().join("media/voice-studio");
        assert_eq!(recording_directory(None), default);
        assert_eq!(recording_directory(Some("../voice-studio")), default);
        assert_eq!(
            recording_directory(std::env::temp_dir().join("other").to_str()),
            default
        );
    }

    fn tone(secs: f32) -> Vec<f32> {
        (0..(secs * RATE as f32) as usize)
            .map(|i| (i as f32 * 0.05).sin() * 0.5)
            .collect()
    }

    #[test]
    fn sample_goes_once_and_voice_key_never_leaks() {
        let mut st = State {
            voice: SAMPLE_KEY.into(),
            expressive: EXPRESSIVE_BASE,
            ..State::default()
        };
        assert!(
            say_body(&st, "Привет.").is_err(),
            "без образца — честный отказ"
        );
        st.sample = Some(Sample {
            name: "мама.ogg".into(),
            pcm: tone(2.0),
        });
        let body = say_body(&st, "Привет.").unwrap();
        assert_eq!(body["voice"], "");
        assert_eq!(body["sample_name"], "мама.ogg");
        use base64::Engine;
        let wav = base64::engine::general_purpose::STANDARD
            .decode(body["sample"].as_str().unwrap())
            .unwrap();
        assert_eq!(&wav[..4], b"RIFF");
        assert_eq!(wav.len(), 44 + 2 * 2 * RATE as usize);
        assert!(body.get("tempo").is_none(), "ручки не трогали — фон движка");
        accepted_job(&mut st, &body);
        assert!(
            st.sample.is_some(),
            "после задания образец остаётся для повтора и библиотеки"
        );
        assert!(
            say_body(&st, "Ещё раз.").is_ok(),
            "повторная озвучка не требует новый файл"
        );
    }

    #[test]
    fn tune_only_when_touched_and_heard() {
        let mut st = State {
            voice: "baya".into(),
            tuned: true,
            tempo: 1.0,
            expressive: 1.5,
            ..State::default()
        };
        assert!(
            say_body(&st, "x").unwrap().get("tempo").is_none(),
            "Silero ручек не слышит"
        );
        st.mood_voices = vec!["baya".into()];
        let body = say_body(&st, "x").unwrap();
        assert_eq!(
            (body["tempo"].as_f64(), body["expressive"].as_f64()),
            (Some(1.0), Some(1.5))
        );
        assert!(body.get("sample").is_none());
    }

    #[test]
    fn cosy_engine_and_reference_text_reach_the_daemon() {
        let mut st = State {
            engine: "cosyvoice".into(),
            voice: SAMPLE_KEY.into(),
            sample: Some(Sample {
                name: "голос.wav".into(),
                pcm: tone(2.0),
            }),
            sample_text: "Точный текст референса.".into(),
            ..State::default()
        };
        let body = say_body(&st, "Привет.").unwrap();
        assert_eq!(body["engine"], "cosyvoice");
        assert_eq!(body["sample_text"], "Точный текст референса.");
        assert!(!lively(&st), "ручки ZONOS не выдаются за ручки CosyVoice");
        st.engine = "zonos".into();
        assert!(lively(&st), "ZONOS по образцу сохраняет свои ручки");
    }

    #[test]
    fn revoice_body_has_source_and_target_without_transcript() {
        let st = State {
            engine: "cosyvoice".into(),
            voice: SAMPLE_KEY.into(),
            sample: Some(Sample {
                name: "цель.wav".into(),
                pcm: tone(2.0),
            }),
            source: Some(Sample {
                name: "исходник.wav".into(),
                pcm: tone(3.0),
            }),
            ..State::default()
        };
        let body = revoice_body(&st).unwrap();
        assert_eq!(body["action"], "revoice");
        assert_eq!(body["source_name"], "исходник.wav");
        assert_eq!(body["sample_name"], "цель.wav");
        assert!(
            body.get("sample_text").is_none(),
            "Revoice не требует текста"
        );
        use base64::Engine;
        assert!(
            base64::engine::general_purpose::STANDARD
                .decode(body["source"].as_str().unwrap())
                .is_ok()
        );
        assert!(
            base64::engine::general_purpose::STANDARD
                .decode(body["sample"].as_str().unwrap())
                .is_ok()
        );
    }

    #[test]
    fn silence_and_crumbs_are_not_samples() {
        assert!(check_pcm(vec![0.0; RATE as usize * 3]).is_err());
        assert!(check_pcm(tone(0.5)).is_err());
        assert!(check_pcm(tone(3.0)).is_ok());
        assert_eq!(parse_num("+1,5"), Some(1.5));
        assert_eq!(parse_num("abc"), None);
    }

    #[test]
    fn wave_has_one_stroke_per_column() {
        let path = peaks_path(&tone(3.0), 64);
        assert_eq!(path.matches('M').count(), 64);
        assert!(peaks_path(&[], 64).is_empty());
    }
}
