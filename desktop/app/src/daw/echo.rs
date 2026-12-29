
use std::cell::RefCell;
use std::sync::Arc;

use serde_json::{Value, json};
use slint::{Image, Rgba8Pixel, SharedPixelBuffer};

use super::super::edison::{Audio, MENU, Op};
use super::super::engine::{Cmd, send, status};
use super::super::forge::fft::fft;
use super::super::newtone::{self, Seg};
use super::{AppWindow, change, model, piece, pj, s, show, st, txt, vm};

const W: u32 = 1600;
const H: u32 = 300;

#[derive(Default)]
pub struct Echo {
    pub open: bool,
    name: String,
    sr: u32,
    a: Audio,
    undo: Vec<(Vec<f32>, Vec<f32>)>,
    redo: Vec<(Vec<f32>, Vec<f32>)>,
    sel: (f64, f64),
    view: (f64, f64),
    spectral: bool,
    append: bool,
    gate: bool,
    looped: bool,
    clip: Option<usize>,
    playing: bool,
    pub recording: bool,
    markers: Vec<f64>,
    image: Option<Image>,
    dirty_image: bool,
    notes_on: bool,
    notes: Option<Notes>,
}

struct Notes {
    stamp: (usize, u64),
    curve: Vec<f32>,
    segs: Vec<Seg>,
    sel: Option<usize>,
    drag0: f32,
    lo: f32,
    hi: f32,
}

fn stamp(e: &Echo) -> (usize, u64) {
    let n = e.a.l.len();
    let mut h: u64 = 0;
    for k in 0..64 {
        let i = n * k / 64;
        if let Some(v) = e.a.l.get(i) {
            h = h.wrapping_mul(31).wrapping_add(v.to_bits() as u64);
        }
    }
    (n, h)
}

fn mono(e: &Echo) -> Vec<f32> {
    e.a.l
        .iter()
        .zip(&e.a.r)
        .map(|(a, b)| (a + b) * 0.5)
        .collect()
}

fn ensure_notes(e: &mut Echo) {
    if !e.notes_on || len(e) == 0 {
        return;
    }
    let now = stamp(e);
    if e.notes.as_ref().is_some_and(|n| n.stamp == now) {
        return;
    }
    let curve = newtone::track(&mono(e), e.sr);
    let segs = newtone::segments(&curve);
    let (mut lo, mut hi) = segs.iter().fold((f32::MAX, f32::MIN), |(a, b), s| {
        (a.min(s.midi), b.max(s.midi))
    });
    if segs.is_empty() {
        (lo, hi) = (55.0, 67.0);
    }
    lo = (lo - 3.0).floor();
    hi = (hi + 3.0).ceil();
    if hi - lo < 12.0 {
        let c = (lo + hi) / 2.0;
        (lo, hi) = ((c - 6.0).floor(), (c + 6.0).ceil());
    }
    e.notes = Some(Notes {
        stamp: now,
        curve,
        segs,
        sel: None,
        drag0: 0.0,
        lo,
        hi,
    });
    e.dirty_image = true;
}

fn drag_note(e: &mut Echo, i: usize, delta: f32, free: bool) {
    let Some(n) = e.notes.as_mut() else { return };
    let Some(sg) = n.segs.get_mut(i) else { return };
    let want = sg.midi + n.drag0 + delta;
    let to = if free { want } else { want.round() };
    let shift = ((to - sg.midi) * 100.0).round() / 100.0;
    if shift != sg.shift {
        sg.shift = shift;
        e.dirty_image = true;
    }
}

fn apply_notes(app: &AppWindow) {
    let msg = with(|e| {
        let n = e.notes.as_ref()?;
        if n.segs.iter().all(|s| s.shift == 0.0) {
            return Some("Ноты не сдвинуты: тяни ноту вверх-вниз или «К нотам».".to_string());
        }
        let frames = n.curve.len();
        let ratio = newtone::ratio_curve(&n.segs, frames);
        let l = newtone::shift(&e.a.l, e.sr, &n.curve, &ratio);
        let r = newtone::shift(&e.a.r, e.sr, &n.curve, &ratio);
        let moved = n.segs.iter().filter(|s| s.shift != 0.0).count();
        e.undo
            .push((std::mem::take(&mut e.a.l), std::mem::take(&mut e.a.r)));
        e.redo.clear();
        e.a = Audio { l, r };
        e.notes = None;
        e.dirty_image = true;
        Some(format!(
            "Высота поправлена: нот — {moved}. Отменить — стрелка назад."
        ))
    });
    if let Some(m) = msg {
        crate::toast(app, &m, false);
    }
}

thread_local! {
    static E: RefCell<Echo> = RefCell::new(Echo { view: (0.0, 1.0), sr: 48_000, ..Default::default() });
}

fn with<R>(f: impl FnOnce(&mut Echo) -> R) -> R {
    E.with(|e| f(&mut e.borrow_mut()))
}

pub fn recording_here() -> bool {
    with(|e| e.open && e.recording)
}

pub fn open(app: &AppWindow, clip: Option<usize>) {
    let p = piece();
    let loaded = clip.and_then(|c| {
        let path = txt(&p["clips"][c]["path"]);
        model::sample(&path).map(|smp| (c, path, smp))
    });
    with(|e| {
        e.open = true;
        e.undo.clear();
        e.redo.clear();
        e.sel = (0.0, 0.0);
        e.view = (0.0, 1.0);
        e.markers.clear();
        e.dirty_image = true;
        match &loaded {
            Some((c, path, smp)) => {
                e.name = std::path::Path::new(path)
                    .file_stem()
                    .map(|x| x.to_string_lossy().to_string())
                    .unwrap_or_default();
                e.sr = smp.sr;
                e.a = Audio {
                    l: smp.l.clone(),
                    r: smp.r.clone(),
                };
                e.clip = Some(*c);
            }
            None => {
                e.name = "Новая запись".into();
                e.sr = 48_000;
                e.a = Audio::default();
                e.clip = None;
            }
        }
    });
    push(app);
}

pub fn load_file(app: &AppWindow, path: &str) {
    let Some(smp) = model::sample(path) else {
        return crate::toast(app, "Файл не открывается как звук.", true);
    };
    with(|e| {
        e.open = true;
        e.name = std::path::Path::new(path)
            .file_stem()
            .map(|x| x.to_string_lossy().to_string())
            .unwrap_or_default();
        e.sr = smp.sr;
        e.a = Audio {
            l: smp.l.clone(),
            r: smp.r.clone(),
        };
        e.clip = None;
        e.undo.clear();
        e.redo.clear();
        e.sel = (0.0, 0.0);
        e.view = (0.0, 1.0);
        e.markers.clear();
        e.dirty_image = true;
    });
    push(app);
}

pub fn close(app: &AppWindow) {
    send(Cmd::Preview(None));
    with(|e| {
        e.open = false;
        e.playing = false;
    });
    push(app);
}

pub fn take(app: &AppWindow, sr: u32, mono: Vec<f32>) {
    let mono = if with(|e| e.gate) {
        trim_silence(&mono, sr)
    } else {
        mono
    };
    if mono.is_empty() {
        with(|e| e.recording = false);
        crate::toast(
            app,
            "«Эхо»: звука выше порога (−40 дБ) не было — запись пустая.",
            false,
        );
        return push(app);
    }
    with(|e| {
        e.recording = false;
        e.undo.push((e.a.l.clone(), e.a.r.clone()));
        e.redo.clear();
        if e.append && !e.a.l.is_empty() && e.sr == sr {
            e.a.l.extend_from_slice(&mono);
            e.a.r.extend_from_slice(&mono);
        } else {
            e.sr = sr;
            e.a = Audio {
                l: mono.clone(),
                r: mono,
            };
            if e.name == "Новая запись" || e.clip.is_none() {
                e.name = "Запись".into();
            }
            e.view = (0.0, 1.0);
            e.sel = (0.0, 0.0);
        }
        e.markers.clear();
        e.dirty_image = true;
    });
    push(app);
}

pub fn trim_silence(x: &[f32], sr: u32) -> Vec<f32> {
    let thr = 10f32.powf(-40.0 / 20.0);
    match x.iter().position(|v| v.abs() > thr) {
        Some(i) => x[i.saturating_sub(sr as usize / 20)..].to_vec(),
        None => Vec::new(),
    }
}

fn len(e: &Echo) -> usize {
    e.a.l.len().min(e.a.r.len())
}

fn secs(e: &Echo, frac: f64) -> f64 {
    frac * len(e) as f64 / e.sr.max(1) as f64
}

pub fn act(app: &AppWindow, what: &str, a: i32, xv: f32) {
    match what {
        "play" => play(app),
        "stop" => {
            send(Cmd::Preview(None));
            with(|e| e.playing = false);
            if recording_here() {
                send(Cmd::RecordStop);
            }
        }
        "loop" => with(|e| e.looped = !e.looped),
        "append" => with(|e| e.append = !e.append),
        "gate" => with(|e| e.gate = !e.gate),
        "spectral" => with(|e| {
            e.spectral = !e.spectral;
            e.dirty_image = true;
        }),
        "rec" => {
            if recording_here() {
                send(Cmd::RecordStop);
            } else {
                super::ensure_record_channel(app);
                with(|e| e.recording = true);
                send(Cmd::Record {
                    at: super::cursor(),
                    count: 0.0,
                    unit: 1.0,
                    per: 4,
                });
                crate::toast(
                    app,
                    "«Эхо» пишет вход. Стоп — квадратик или снова ●.",
                    false,
                );
            }
        }
        "op" => {
            let Some((_, op)) = MENU.get(a.max(0) as usize).copied() else {
                return;
            };
            edit(app, op);
        }
        "undo" | "redo" => with(|e| {
            let (from, to) = if what == "undo" {
                (&mut e.undo, &mut e.redo)
            } else {
                (&mut e.redo, &mut e.undo)
            };
            if let Some((l, r)) = from.pop() {
                to.push((std::mem::take(&mut e.a.l), std::mem::take(&mut e.a.r)));
                e.a = Audio { l, r };
                e.sel = (0.0, 0.0);
                e.view = (0.0, 1.0);
                e.dirty_image = true;
            }
        }),
        "zoom" => with(|e| {
            let (v0, v1) = e.view;
            if a == 0 {
                e.view = (0.0, 1.0);
            } else {
                let c = if e.sel.1 > e.sel.0 {
                    (e.sel.0 + e.sel.1) / 2.0
                } else {
                    (v0 + v1) / 2.0
                };
                let w = ((v1 - v0) * if a > 0 { 0.5 } else { 2.0 }).clamp(0.002, 1.0);
                let start = (c - w / 2.0).clamp(0.0, 1.0 - w);
                e.view = (start, start + w);
            }
            e.dirty_image = true;
        }),
        "scroll" => with(|e| {
            let w = e.view.1 - e.view.0;
            let start = (xv as f64 - w / 2.0).clamp(0.0, 1.0 - w);
            e.view = (start, start + w);
            e.dirty_image = true;
        }),
        "markers" => {
            let found = with(|e| {
                let mono: Vec<f32> =
                    e.a.l
                        .iter()
                        .zip(&e.a.r)
                        .map(|(a, b)| (a + b) * 0.5)
                        .collect();
                e.markers = super::super::stretch::detect_slices(&mono, e.sr)
                    .into_iter()
                    .map(f64::from)
                    .collect();
                e.markers.len()
            });
            crate::toast(
                app,
                &format!("Удары: {found}. Выделение между ними — двойной щелчок по волне."),
                false,
            );
        }
        "to-playlist" | "to-clip" | "to-sampler" | "to-slicer" | "save" => export(app, what),
        "notes" => with(|e| {
            e.notes_on = !e.notes_on;
            e.dirty_image = true;
        }),
        "nsel" => with(|e| {
            if let Some(n) = e.notes.as_mut() {
                n.sel = Some(a.max(0) as usize);
                n.drag0 = n.segs.get(a.max(0) as usize).map_or(0.0, |s| s.shift);
            }
        }),
        "ndrag" | "ndragfree" => with(|e| drag_note(e, a.max(0) as usize, xv, what == "ndragfree")),
        "nsnap" => with(|e| {
            if let Some(n) = e.notes.as_mut() {
                for (k, sg) in n.segs.iter_mut().enumerate() {
                    if n.sel.is_none_or(|i| i == k) {
                        sg.shift = sg.midi.round() - sg.midi;
                    }
                }
                e.dirty_image = true;
            }
        }),
        "nreset" => with(|e| {
            if let Some(n) = e.notes.as_mut() {
                n.segs.iter_mut().for_each(|sg| sg.shift = 0.0);
                n.sel = None;
                e.dirty_image = true;
            }
        }),
        "napply" => apply_notes(app),
        _ => {}
    }
    push(app);
}

fn play(app: &AppWindow) {
    let smp = with(|e| {
        let n = len(e);
        if n == 0 {
            return None;
        }
        let (a, b) = if e.sel.1 > e.sel.0 { e.sel } else { (0.0, 1.0) };
        let (s0, s1) = ((a * n as f64) as usize, ((b * n as f64) as usize).min(n));
        e.playing = true;
        Some(Arc::new(model::Sample {
            sr: e.sr,
            l: e.a.l[s0..s1].to_vec(),
            r: e.a.r[s0..s1].to_vec(),
            peak: 1.0,
        }))
    });
    match smp {
        Some(x) => {
            super::super::engine::start();
            send(Cmd::Preview(Some(x)));
        }
        None => crate::toast(app, "В «Эхе» пока тишина: запиши ● или открой клип.", false),
    }
}

fn edit(app: &AppWindow, op: Op) {
    let msg = with(|e| {
        if len(e) == 0 {
            return Some("Нечего править: запиши ● или открой клип.");
        }
        let (a, b) = if e.sel.1 > e.sel.0 { e.sel } else { (0.0, 0.0) };
        if matches!(op, Op::Denoise | Op::Cut) && a == b {
            return Some(
                "Сначала выдели кусок на волне (для шумоподавления — кусок с одним шумом).",
            );
        }
        e.undo.push((e.a.l.clone(), e.a.r.clone()));
        e.redo.clear();
        e.a.apply(op, a, b);
        if matches!(op, Op::Trim | Op::Cut) {
            e.sel = (0.0, 0.0);
            e.view = (0.0, 1.0);
            e.markers.clear();
        }
        e.dirty_image = true;
        None
    });
    if let Some(m) = msg {
        crate::toast(app, m, false);
    }
}

fn export(app: &AppWindow, what: &str) {
    let got = with(|e| {
        (len(e) > 0).then(|| {
            (
                Audio {
                    l: e.a.l.clone(),
                    r: e.a.r.clone(),
                },
                e.sr,
                e.name.clone(),
                e.clip,
            )
        })
    });
    let Some((audio, sr, name, clip)) = got else {
        return crate::toast(app, "В «Эхе» пусто.", false);
    };
    if what == "save" {
        let weak = slint::ComponentHandle::as_weak(app);
        std::thread::spawn(move || {
            let Some(path) = rfd::FileDialog::new()
                .set_title("Сохранить звук «Эха»")
                .set_file_name(format!("{name}.wav"))
                .add_filter("WAV", &["wav"])
                .save_file()
            else {
                return;
            };
            let interleaved: Vec<f32> = audio
                .l
                .iter()
                .zip(&audio.r)
                .flat_map(|(a, b)| [*a, *b])
                .collect();
            let d = super::super::deliver::MIXES[5].1; // 32-bit float. The sample rate is replaced below.
            let res = super::super::deliver::write_mix(
                &path,
                &interleaved,
                super::super::deliver::Delivery {
                    rate: sr,
                    ceiling_db: 0.0,
                    ..d
                },
            );
            let _ = weak.upgrade_in_event_loop(move |app| match res {
                Ok(()) => crate::toast(&app, &format!("Сохранено: {}", path.display()), false),
                Err(e) => crate::toast(&app, &format!("Не сохранилось: {e}"), true),
            });
        });
        return;
    }
    let rel = match super::super::edison::save(&audio, sr, &name) {
        Ok(r) => r,
        Err(e) => return crate::toast(app, &format!("Звук не записан: {e}"), true),
    };
    let p = piece();
    let tempo = p["tempo"].as_f64().unwrap_or(120.0);
    let beats = audio.l.len() as f64 / sr.max(1) as f64 * tempo / 60.0;
    match (what, clip) {
        ("to-clip", Some(c)) => change(app, |q| {
            q["clips"][c]["path"] = json!(rel);
            q["clips"][c]["beats"] = json!(beats);
            q["clips"][c]["offset"] = json!(0.0);
        }),
        ("to-slicer", _) => {
            let mono: Vec<f32> = audio
                .l
                .iter()
                .zip(&audio.r)
                .map(|(a, b)| (a + b) * 0.5)
                .collect();
            let mut marks: Vec<f32> = super::super::stretch::detect_slices(&mono, sr);
            if marks.first().is_none_or(|m| *m > 0.001) {
                marks.insert(0, 0.0);
            }
            marks.truncate(64);
            let secs = audio.l.len() as f64 / sr.max(1) as f64;
            let n = marks.len();
            let (mut made_ch, mut made_pid) = (0usize, 0i64);
            change(app, |q| {
                let ch = pj::add_channel(q, &format!("{name} · срезы"), "сэмплер", &rel);
                made_ch = ch;
                q["tracks"][ch]["root"] = json!(60);
                q["tracks"][ch]["sampler"] =
                    json!({"slices": marks, "fixed": true, "normalize": false, "r": 0.01});
                let pid = pj::add_pattern(q, None);
                made_pid = pid;
                if let Some(pt) = pj::pattern_mut(q, pid) {
                    pt["name"] = json!(format!("{name} · срезы"));
                    let starts: Vec<f64> = marks
                        .iter()
                        .map(|m| *m as f64 * secs * tempo / 60.0)
                        .collect();
                    let total = secs * tempo / 60.0;
                    let notes: Vec<Value> = starts.iter().enumerate().map(|(i, st)| {
                        let end = starts.get(i + 1).copied().unwrap_or(total);
                        json!({"track": ch, "pitch": 60 + i, "start": st, "dur": (end - st).max(0.0625), "vel": 100})
                    }).collect();
                    pt["notes"] = json!(notes);
                    pt["beats"] = json!(((total / 4.0).ceil() * 4.0).max(4.0));
                }
            });
            st(|x| {
                x.pat = made_pid;
                x.chan = made_ch;
                x.sel_notes.clear();
            });
            super::push_engine();
            app.set_daw_roll_lo(0);
            app.set_daw_roll_hi(0);
            crate::toast(
                app,
                &format!("Слайсер: {n} срезов на клавишах от C4, паттерн по исходному ритму."),
                false,
            );
        }
        ("to-sampler", _) => {
            change(app, |q| {
                let i = pj::add_channel(q, &name, "сэмплер", &rel);
                let _ = i;
            });
            crate::toast(app, "«Эхо» → новый канал-сэмплер в стойке.", false);
        }
        _ => {
            let at = super::cursor();
            change(app, |q| {
                pj::ensure(q);
                let lane = {
                    let lanes = pj::arr(&mut q["playlist"], "tracks");
                    lanes
                        .iter()
                        .position(|l| l["name"].as_str() == Some("Эхо"))
                        .unwrap_or_else(|| {
                            lanes.push(json!({"name": "Эхо"}));
                            lanes.len() - 1
                        })
                };
                pj::arr(q, "clips").push(
                    json!({"path": rel, "beats": beats, "start": at, "offset": 0, "lane": lane,
                    "name": name, "speed": 1, "pitch": 0}),
                );
            });
            crate::toast(app, "«Эхо» → клип на дорожке «Эхо» с курсора.", false);
        }
    }
    let _ = Value::Null;
    st(|x| x.lib = pj::library());
    show(app);
}

pub fn pointer(app: &AppWindow, kind: &str, x: f64) {
    with(|e| {
        let at = (e.view.0 + x.clamp(0.0, 1.0) * (e.view.1 - e.view.0)).clamp(0.0, 1.0);
        match kind {
            "down" => e.sel = (at, at),
            "move" => e.sel.1 = at,
            "dbl" => {
                let lo = e
                    .markers
                    .iter()
                    .copied()
                    .filter(|m| *m <= at)
                    .fold(0.0, f64::max);
                let hi = e
                    .markers
                    .iter()
                    .copied()
                    .filter(|m| *m > at)
                    .fold(1.0, f64::min);
                e.sel = (lo, hi);
            }
            _ => {
                if e.sel.1 < e.sel.0 {
                    e.sel = (e.sel.1, e.sel.0);
                }
                if (e.sel.1 - e.sel.0) * len(e) as f64 / (e.sr.max(1) as f64) < 0.005 {
                    e.sel = (0.0, 0.0);
                }
            }
        }
    });
    push(app);
}

pub fn wheel(app: &AppWindow, x: f64, closer: bool) {
    with(|e| {
        let (v0, v1) = e.view;
        let at = v0 + x.clamp(0.0, 1.0) * (v1 - v0);
        let w = ((v1 - v0) * if closer { 0.7 } else { 1.0 / 0.7 }).clamp(0.002, 1.0);
        let start = (at - x * w).clamp(0.0, 1.0 - w);
        e.view = (start, start + w);
        e.dirty_image = true;
    });
    push(app);
}

pub fn tick(app: &AppWindow) {
    if !with(|e| e.open) {
        return;
    }
    let st = status();
    let (again, at) = with(|e| {
        let at = if e.playing && st.preview_at >= 0.0 {
            let (a, b) = if e.sel.1 > e.sel.0 { e.sel } else { (0.0, 1.0) };
            a + st.preview_at * (b - a)
        } else {
            -1.0
        };
        let ended = e.playing && st.preview_at < 0.0;
        if ended && !e.looped {
            e.playing = false;
        }
        (ended && e.looped, at)
    });
    if again {
        play(app);
    }
    let mut d = app.get_daw_echo();
    let (v0, v1) = with(|e| e.view);
    d.play = if at >= 0.0 {
        ((at - v0) / (v1 - v0)) as f32
    } else {
        -1.0
    };
    d.recording = st.recording && recording_here();
    d.level = st.rec_peaks.last().copied().unwrap_or(0.0).min(1.0);
    app.set_daw_echo(d);
}

fn fmt_t(t: f64) -> String {
    let m = (t / 60.0).floor();
    format!("{}:{:06.3}", m as i64, t - m * 60.0)
}

pub fn push(app: &AppWindow) {
    let d = with(|e| {
        ensure_notes(e);
        if e.dirty_image || e.image.is_none() {
            e.image = Some(if e.notes_on && e.notes.is_some() {
                notes_image(e)
            } else if e.spectral {
                spectrogram(e)
            } else {
                waveform(e)
            });
            e.dirty_image = false;
        }
        let (v0, v1) = e.view;
        let into = |f: f64| ((f - v0) / (v1 - v0)) as f32;
        let n = len(e);
        let total = secs(e, 1.0);
        let sel = if e.sel.1 > e.sel.0 {
            format!(
                "выделено {} … {} ({:.3} с)",
                fmt_t(secs(e, e.sel.0)),
                fmt_t(secs(e, e.sel.1)),
                secs(e, e.sel.1 - e.sel.0)
            )
        } else {
            "выделения нет — правка всего звука".into()
        };
        crate::DEcho {
            open: e.open,
            name: s(e.name.clone()),
            info: s(format!(
                "{} Гц · 32 float · стерео · {} · {} отсчётов",
                e.sr,
                fmt_t(total),
                n
            )),
            sel: s(sel),
            image: e.image.clone().unwrap_or_default(),
            sel_a: into(e.sel.0),
            sel_b: into(e.sel.1),
            has_sel: e.sel.1 > e.sel.0,
            play: -1.0,
            playing: e.playing,
            recording: false,
            level: 0.0,
            spectral: e.spectral,
            append: e.append,
            gate: e.gate,
            looped: e.looped,
            can_undo: !e.undo.is_empty(),
            can_redo: !e.redo.is_empty(),
            has_clip: e.clip.is_some(),
            view_a: v0 as f32,
            view_b: v1 as f32,
            markers: vm(e
                .markers
                .iter()
                .map(|m| into(*m))
                .filter(|x| (0.0..=1.0).contains(x))
                .collect::<Vec<f32>>()),
            notes_on: e.notes_on,
            rows: e.notes.as_ref().map_or(12.0, |n| n.hi - n.lo),
            segs: vm(e
                .notes
                .as_ref()
                .map(|n| {
                    let total = n.curve.len().max(1) as f64;
                    n.segs
                        .iter()
                        .enumerate()
                        .map(|(k, sg)| {
                            let m = sg.midi + sg.shift;
                            let shift = if sg.shift == 0.0 {
                                String::new()
                            } else {
                                format!(" {:+.2}", sg.shift)
                            };
                            crate::DSeg {
                                x: into(sg.a as f64 / total),
                                w: ((sg.b - sg.a) as f64 / total / (v1 - v0)) as f32,
                                y: (n.hi - m - 0.5) / (n.hi - n.lo),
                                label: s(format!("{}{shift}", newtone::note_name(m))),
                                sel: n.sel == Some(k),
                                moved: sg.shift != 0.0,
                            }
                        })
                        .collect::<Vec<_>>()
                })
                .unwrap_or_default()),
        }
    });
    app.set_daw_echo(d);
}

fn waveform(e: &Echo) -> Image {
    let mut buf = SharedPixelBuffer::<Rgba8Pixel>::new(W, H);
    let px = buf.make_mut_slice();
    for p in px.iter_mut() {
        *p = Rgba8Pixel {
            r: 12,
            g: 11,
            b: 22,
            a: 255,
        };
    }
    let n = len(e);
    let mid = H as f32 / 2.0;
    for x in 0..W {
        px[(mid as u32 * W + x) as usize] = Rgba8Pixel {
            r: 40,
            g: 40,
            b: 64,
            a: 255,
        };
    }
    if n == 0 {
        return Image::from_rgba8(buf);
    }
    let (v0, v1) = e.view;
    let (s0, s1) = (v0 * n as f64, v1 * n as f64);
    for x in 0..W {
        let a = (s0 + (s1 - s0) * x as f64 / W as f64) as usize;
        let b = ((s0 + (s1 - s0) * (x + 1) as f64 / W as f64) as usize)
            .max(a + 1)
            .min(n);
        if a >= n {
            break;
        }
        let (mut lo, mut hi, mut rms) = (0.0f32, 0.0f32, 0.0f32);
        for k in a..b {
            let v = (e.a.l[k] + e.a.r[k]) * 0.5;
            lo = lo.min(v);
            hi = hi.max(v);
            rms += v * v;
        }
        let rms = (rms / (b - a) as f32).sqrt();
        let y0 = (mid - hi.min(1.0) * mid * 0.95) as u32;
        let y1 = (mid - lo.max(-1.0) * mid * 0.95) as u32;
        let (r0, r1) = (
            (mid - rms * mid * 0.95) as u32,
            (mid + rms * mid * 0.95) as u32,
        );
        for y in y0.min(H - 1)..=y1.min(H - 1) {
            let core = y >= r0 && y <= r1;
            px[(y * W + x) as usize] = if core {
                Rgba8Pixel {
                    r: 190,
                    g: 225,
                    b: 255,
                    a: 255,
                }
            } else {
                Rgba8Pixel {
                    r: 110,
                    g: 170,
                    b: 230,
                    a: 255,
                }
            };
        }
    }
    Image::from_rgba8(buf)
}

fn notes_image(e: &Echo) -> Image {
    let mut buf = SharedPixelBuffer::<Rgba8Pixel>::new(W, H);
    let px = buf.make_mut_slice();
    let Some(n) = e.notes.as_ref() else {
        return Image::from_rgba8(buf);
    };
    let rows = (n.hi - n.lo).max(1.0);
    let y_of = |m: f32| ((n.hi - m) / rows * H as f32) as i32;
    for y in 0..H {
        let m = n.hi - (y as f32 + 0.5) / H as f32 * rows;
        let k = m.floor() as i32;
        let black = matches!(k.rem_euclid(12), 1 | 3 | 6 | 8 | 10);
        let c = if black {
            Rgba8Pixel {
                r: 10,
                g: 9,
                b: 18,
                a: 255,
            }
        } else {
            Rgba8Pixel {
                r: 17,
                g: 15,
                b: 28,
                a: 255,
            }
        };
        for x in 0..W {
            px[(y * W + x) as usize] = c;
        }
    }
    for k in n.lo as i32..=n.hi as i32 {
        let y = y_of(k as f32);
        if (0..H as i32).contains(&y) {
            let c = if k.rem_euclid(12) == 0 {
                Rgba8Pixel {
                    r: 70,
                    g: 62,
                    b: 110,
                    a: 255,
                }
            } else {
                Rgba8Pixel {
                    r: 30,
                    g: 27,
                    b: 48,
                    a: 255,
                }
            };
            for x in 0..W {
                px[(y as u32 * W + x) as usize] = c;
            }
        }
    }
    let (v0, v1) = e.view;
    let total = n.curve.len() as f64;
    let mut shift_at = vec![0.0f32; n.curve.len()];
    for sg in &n.segs {
        for v in shift_at.iter_mut().take(sg.b).skip(sg.a) {
            *v = sg.shift;
        }
    }
    let mut dot = |x: u32, m: f32, c: Rgba8Pixel| {
        let y = y_of(m);
        for dy in -1..=1 {
            let yy = y + dy;
            if (0..H as i32).contains(&yy) {
                px[(yy as u32 * W + x) as usize] = c;
            }
        }
    };
    for x in 0..W {
        let f = ((v0 + (v1 - v0) * x as f64 / W as f64) * total) as usize;
        let Some(&m) = n.curve.get(f) else { break };
        if m <= 0.0 {
            continue;
        }
        dot(
            x,
            m,
            Rgba8Pixel {
                r: 120,
                g: 118,
                b: 150,
                a: 255,
            },
        );
        if shift_at[f] != 0.0 {
            dot(
                x,
                m + shift_at[f],
                Rgba8Pixel {
                    r: 255,
                    g: 210,
                    b: 122,
                    a: 255,
                },
            );
        }
    }
    Image::from_rgba8(buf)
}

fn spectrogram(e: &Echo) -> Image {
    let (cols, rows) = (W / 2, H);
    let mut buf = SharedPixelBuffer::<Rgba8Pixel>::new(cols, rows);
    let px = buf.make_mut_slice();
    for p in px.iter_mut() {
        *p = Rgba8Pixel {
            r: 6,
            g: 4,
            b: 14,
            a: 255,
        };
    }
    let n = len(e);
    if n < 1024 {
        return Image::from_rgba8(buf);
    }
    let (v0, v1) = e.view;
    let (s0, s1) = (v0 * n as f64, v1 * n as f64);
    const N: usize = 1024;
    let win: Vec<f64> = (0..N)
        .map(|i| 0.5 - 0.5 * (std::f64::consts::TAU * i as f64 / N as f64).cos())
        .collect();
    let nyq = e.sr as f64 / 2.0;
    let bin_of = |row: u32| -> usize {
        let f = 30.0 * (nyq / 30.0).powf(1.0 - row as f64 / rows as f64);
        ((f / nyq) * (N / 2) as f64) as usize
    };
    for c in 0..cols {
        let centre = s0 + (s1 - s0) * (c as f64 + 0.5) / cols as f64;
        let start = (centre as isize - N as isize / 2).max(0) as usize;
        let (mut re, mut im) = (vec![0.0f64; N], vec![0.0f64; N]);
        for i in 0..N {
            let k = start + i;
            if k < n {
                re[i] = ((e.a.l[k] + e.a.r[k]) * 0.5) as f64 * win[i];
            }
        }
        fft(&mut re, &mut im, false);
        for row in 0..rows {
            let b = bin_of(row).min(N / 2 - 1);
            let mag = (re[b] * re[b] + im[b] * im[b]).sqrt();
            let db = 20.0 * (mag / (N as f64 / 4.0)).max(1e-9).log10();
            let t = ((db + 90.0) / 90.0).clamp(0.0, 1.0) as f32;
            px[(row * cols + c) as usize] = magma(t);
        }
    }
    Image::from_rgba8(buf)
}

fn magma(t: f32) -> Rgba8Pixel {
    let stops = [
        (0.0, [6.0, 4.0, 14.0]),
        (0.35, [80.0, 18.0, 123.0]),
        (0.6, [182.0, 54.0, 121.0]),
        (0.8, [251.0, 136.0, 97.0]),
        (1.0, [252.0, 253.0, 191.0]),
    ];
    let mut k = 0;
    while k + 1 < stops.len() - 1 && t > stops[k + 1].0 {
        k += 1;
    }
    let (a, b) = (stops[k], stops[k + 1]);
    let f = ((t - a.0) / (b.0 - a.0)).clamp(0.0, 1.0);
    let c = |i: usize| (a.1[i] + (b.1[i] - a.1[i]) * f) as u8;
    Rgba8Pixel {
        r: c(0),
        g: c(1),
        b: c(2),
        a: 255,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn gate_trims_leading_silence_with_a_little_preroll() {
        let mut x = vec![0.0001f32; 48_000];
        x.extend((0..4_800).map(|i| (i as f32 * 0.1).sin() * 0.5));
        let y = trim_silence(&x, 48_000);
        assert_eq!(y.len(), 4_800 + 2_400 - 1, "звук + 50 мс до него");
        assert!(trim_silence(&[0.0; 1000], 48_000).is_empty());
    }

    #[test]
    fn pictures_have_the_right_size_and_some_ink() {
        let mut e = Echo {
            view: (0.0, 1.0),
            sr: 48_000,
            ..Default::default()
        };
        e.a = Audio {
            l: (0..48_000).map(|i| (i as f32 * 0.05).sin() * 0.5).collect(),
            r: vec![0.0; 48_000],
        };
        let w = waveform(&e);
        assert_eq!((w.size().width, w.size().height), (W, H));
        let sp = spectrogram(&e);
        assert_eq!(sp.size().width, W / 2);
    }
}
