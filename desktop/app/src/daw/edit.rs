
use std::cell::RefCell;
use std::collections::{BTreeMap, HashMap};

use serde_json::{Value, json};

use super::browser::{self, Item as BrowserItem};
use super::engine::{Cmd, send, status};
use super::model::{self, FX, InsertDef, Mode, beats_per_bar, clip_beats, fx_params, pattern, txt};
use super::project as pj;
use super::{assistant, harmony, voice as faust};
pub use assistant::close as close_assistant;

#[path = "echo.rs"]
pub mod echo;
#[path = "forge_win.rs"]
mod forge_win;
#[path = "lanes.rs"]
mod lanes;
#[path = "midi_drop.rs"]
mod midi_drop;
#[path = "edit_act.rs"]
mod act;
#[path = "serum_import.rs"]
mod serum_import;
pub use act::*;
#[path = "edit_menu.rs"]
mod menu;
use menu::*;
#[path = "edit_pointer.rs"]
mod pointer;
pub use pointer::*;
#[path = "edit_keys.rs"]
mod keys;
use keys::*;
#[path = "edit_views.rs"]
mod views;
pub use views::*;
#[path = "export_win.rs"]
mod export_win;

pub fn forge_live_tick(app: &AppWindow) {
    forge_win::live_tick(app);
}
use super::timeline::{self, Selection, Span};
use crate::music::{PIECE, color_of, save};
use crate::{
    AppWindow, DArrange, DBox, DChan, DClip, DForge, DForgeSection, DIns, DLane, DMarker, DNote,
    DPad, DParam, DPat, DPick, DPreset, DSet, DSlot, model as vm, s,
};

fn boxes(v: Vec<pj::Box4>) -> slint::ModelRc<DBox> {
    vm(v.into_iter()
        .map(|(x, w, y, h)| DBox { x, w, y, h })
        .collect())
}

const SNAPS: [(&str, f64); 8] = [
    ("Нет", 0.0),
    ("Авто (по масштабу)", -2.0),
    ("1/6 доли", 1.0 / 6.0),
    ("1/4 шага", 0.0625),
    ("1/2 шага", 0.125),
    ("Шаг", 0.25),
    ("Доля", 1.0),
    ("Такт", -1.0),
];

const GM: [&str; 18] = [
    "рояль",
    "челеста",
    "орган",
    "гитара",
    "бас",
    "струнные",
    "скрипка",
    "виолончель",
    "хор",
    "труба",
    "валторна",
    "флейта",
    "кларнет",
    "гобой",
    "арфа",
    "пэд",
    "щипок",
    "ударные",
];

const TABLES: [&str; 9] = [
    "basic", "pwm", "sync", "fm", "fold", "harmonic", "formant", "metal", "supersaw",
];
const ROLL_TOOLS: [&str; 18] = [
    "Легато",
    "Арпеджио 1/16",
    "Арпеджио 1/8",
    "Струм",
    "Рубка по сетке",
    "Склейка",
    "Отразить по времени",
    "Отразить по высоте",
    "Человечность",
    "Подогнать под лад",
    "Громче на 20 %",
    "Тише на 20 %",
    "Случайная сила (±25 %)",
    "Арпеджио 1/8 триоль",
    "Рубка 1/16 триоль",
    "К сетке на 50 %",
    "Свинг 1/16 · 58 %",
    "Шаффл 1/8 · 67 %",
];

const ROLL_EDITS: [(&str, &str); 8] = [
    ("ctrl+c", "Копировать · Ctrl+C"),
    ("ctrl+x", "Вырезать · Ctrl+X"),
    ("ctrl+v", "Вставить по курсору · Ctrl+V"),
    ("ctrl+b", "Дублировать · Ctrl+B"),
    ("ctrl+a", "Выделить все · Ctrl+A"),
    ("ctrl+d", "Снять выделение · Ctrl+D"),
    ("ctrl+q", "Квантовать по сетке · Ctrl+Q"),
    ("ctrl+l", "Быстрое легато · Ctrl+L"),
];

#[derive(Clone, Debug)]
enum Source {
    Pattern(i64),
    Audio(String),
    Auto(usize),
    Clip(Box<Value>),
}

fn clip_template(clip: &Value) -> Source {
    let mut c = clip.clone();
    if let Some(o) = c.as_object_mut() {
        for key in ["start", "lane", "mute"] {
            o.remove(key);
        }
    }
    Source::Clip(Box::new(c))
}

#[derive(Clone, Debug)]
enum Drag {
    Slice {
        at: f64,
        l0: i64,
    },
    ClipMove {
        idxs: Vec<usize>,
        origin: Vec<(f64, i64)>,
        b0: f64,
        l0: i64,
        copy: bool,
    },
    ClipRight {
        items: Vec<EdgeItem>,
        b0: f64,
    },
    ClipLeft {
        items: Vec<EdgeItem>,
        b0: f64,
    },
    ClipSlip {
        idx: usize,
        off0: f64,
        b0: f64,
    },
    ClipPaint {
        last: f64,
    },
    ClipErase,
    ClipMute {
        done: Vec<usize>,
    },
    Loop {
        clip: usize,
        x0: f64,
    },
    NoteMove {
        idxs: Vec<usize>,
        origin: Vec<(f64, i64)>,
        b0: f64,
        p0: i64,
        copy: bool,
    },
    NoteRight {
        idxs: Vec<usize>,
        dur0: Vec<f64>,
        b0: f64,
    },
    NotePaint {
        last: f64,
    },
    NoteErase,
    AutoPoint {
        clip: usize,
        point: usize,
        points: Vec<(f64, f32)>,
    },
    NoteMute {
        done: Vec<usize>,
    },
    Vel,
    Steps {
        on: bool,
        channel: usize,
        last: usize,
    },
    Rect {
        area: String,
        b0: f64,
        r0: f64,
    },
}

#[derive(Clone, Debug)]
struct EdgeItem {
    idx: usize,
    start0: f64,
    off0: f64,
    len0: f64,
    speed0: f64,
    room: f64,
    stretch: bool,
}

#[derive(Clone, Debug)]
enum Menu {
    Main,
    AddChannel,
    AddSampler(Option<usize>),
    Channel(usize),
    Replace(usize),
    Pad(usize, usize),
    MeterAt(usize),
    PatchAdd(String, Vec<usize>),
    Instrument(Option<usize>),
    Vst(Option<usize>),
    Preset(usize, Vec<(String, Value)>),
    DeviceChoice(String, Vec<f32>),
    DeviceAuto(usize, String, String, f32),
    Clip(usize),
    Lane(usize),
    LaneColor(usize),
    ChanColor(usize),
    LaneIcon(usize),
    LaneHeight(usize),
    Marker(usize),
    Slot(usize, usize),
    SlotPick(usize, usize),
    SlotPickIn(usize, usize, Vec<usize>),
    SlotVst(usize, usize, Vec<String>),
    SlotProfile(usize, usize, model::FxKind),
    Insert(usize),
    GroupTo(usize, Vec<usize>),
    Macro(usize, usize),
    LoadChain(usize, Vec<std::path::PathBuf>),
    ClipInsert(usize),
    SnapPl,
    SnapRoll,
    RollChan,
    RollEdit,
    Group,
    Pattern,
    Table(usize, usize),
    Midi(MidiImport, Vec<Vec<Value>>),
    RollTools,
    Chord(Vec<Vec<u8>>),
    SongKey(bool, Vec<String>),
    ScaleRoot,
    ScaleKind(usize),
    RollScale,
    Edison(usize),
    AudioOut(Vec<String>),
    AudioIn(Vec<String>),
}

const CHANNEL_MENU: [&str; 8] = [
    "Пиано-ролл",
    "Переименовать…",
    "Цвет…",
    "Мелодия ▸",
    "Шаги ▸",
    "Инструмент ▸",
    "Канал ▸",
    "Удалить канал",
];
const CHANNEL_MELODY: [&str; 5] = [
    "Копировать мелодию",
    "Вырезать мелодию",
    "Вставить мелодию",
    "Очистить мелодию",
    "Импорт MIDI…",
];
const CHANNEL_STEPS: [&str; 8] = [
    "Заполнить каждый 2-й шаг",
    "Заполнить каждый 4-й шаг",
    "Заполнить каждый 8-й шаг",
    "Сдвинуть шаги влево",
    "Сдвинуть шаги вправо",
    "Обратить шаги",
    "Случайный ритм",
    "Очистить шаги",
];
const CHANNEL_INST: [&str; 2] = ["Заменить инструмент ▸", "Сэмпл ▸"];
const CHANNEL_MISC: [&str; 7] = [
    "Клонировать",
    "На свободную вставку (Ctrl+L)",
    "Группа…",
    "Вверх",
    "Вниз",
    "Заморозить (в WAV)",
    "Разморозить",
];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum MidiAction {
    Append,
    Replace,
}

#[derive(Clone, Debug)]
struct MidiImport {
    location: (String, (i64, usize)),
    action: MidiAction,
    original: Option<Value>,
    at: f64,
}

impl MidiImport {
    fn still_current(&self, app: &AppWindow) -> bool {
        app.get_music_piece().open
            && self.location == midi_location()
            && self
                .original
                .as_ref()
                .is_none_or(|old| same_piece(old, &piece()))
    }
}

#[derive(Clone, Debug)]
enum Prompt {
    RenamePattern(i64),
    RenameChannel(usize),
    RenameLane(usize),
    NewMarker(f64),
    RenameMarker(usize),
    RenameInsert(usize),
    Group(usize),
    SaveDevicePatch(usize),
    RenameMacro(usize, usize),
    DrumKit,
    SaveChain(usize),
}

struct St {
    song_mode: bool,
    pat: i64,
    chan: usize,
    sel_ins: usize,
    sel_slot: usize,
    settings: Option<usize>,
    automation: Option<usize>,
    sample_edit: Option<usize>,
    device_group: String,
    forge_env: u8,
    forge_lfo: u8,
    forge_filt: u8,
    forge_arm: u8,
    lfo_drag: Option<usize>,
    lfo_bend: Option<(usize, f32, f32)>,
    forge_job: Option<std::sync::Arc<()>>,
    tbl_slot: usize,
    tbl_frame: usize,
    tbl_frames: Vec<Vec<f32>>,
    tbl_last: Option<(f32, f32)>,
    preset_search: String,
    preset_category: String,
    device_presets: HashMap<String, BTreeMap<String, Value>>,
    pl_tool: char,
    by_length: bool,
    roll_tool: char,
    roll_scale: i32,
    pl_snap: f64,
    roll_snap: f64,
    hint_saved: Option<slint::SharedString>,
    roll_lane: usize,
    vel_reset: bool,
    pl_ppb: f64,
    roll_ppb: f64,
    source: Source,
    sel_clips: Vec<usize>,
    sel_notes: Vec<usize>,
    note_clipboard: Vec<Value>,
    roll_cursor: f64,
    ghost_tap: Option<(usize, std::time::Instant)>,
    clip_buf: Vec<Value>,
    note_buf: Vec<Value>,
    stamp: Option<(String, Vec<i64>)>,
    fx_open: bool,
    pad_pick: Option<(usize, usize)>,
    fx_wins: Vec<(usize, usize)>,
    last_knob: String,
    eq_drag: Option<(usize, usize, usize)>,
    reference: Option<([f32; super::reference::BANDS], String)>,
    range: Selection,
    drag: Option<Drag>,
    work: Option<Value>,
    before: Option<Value>,
    menu: Option<(Menu, Vec<String>)>,
    prompt: Option<Prompt>,
    undo: Vec<Value>,
    redo: Vec<Value>,
    filter: String,
    last_len: f64,
    cursor: f64,
    solo_ch: Vec<bool>,
    solo_ins: Vec<bool>,
    lib: Vec<String>,
    lane_solo: Option<usize>,
    held: Vec<i32>,
}

impl Default for St {
    fn default() -> Self {
        St {
            song_mode: false,
            pat: 1,
            chan: 0,
            sel_ins: 1,
            sel_slot: 0,
            settings: None,
            automation: None,
            sample_edit: None,
            device_group: String::new(),
            forge_env: 1,
            forge_lfo: 1,
            forge_filt: 1,
            forge_arm: 0,
            lfo_drag: None,
            lfo_bend: None,
            forge_job: None,
            tbl_slot: 1,
            tbl_frame: 0,
            tbl_frames: Vec::new(),
            tbl_last: None,
            preset_search: String::new(),
            preset_category: "Все".into(),
            device_presets: HashMap::new(),
            pl_tool: 'p',
            by_length: false,
            roll_tool: 'p',
            roll_scale: 0,
            pl_snap: -2.0,
            roll_snap: -3.0,
            hint_saved: None,
            roll_lane: 0,
            vel_reset: false,
            pl_ppb: 18.0,
            roll_ppb: 64.0,
            source: Source::Pattern(1),
            sel_clips: Vec::new(),
            sel_notes: Vec::new(),
            note_clipboard: Vec::new(),
            roll_cursor: 0.0,
            ghost_tap: None,
            clip_buf: Vec::new(),
            note_buf: Vec::new(),
            stamp: None,
            fx_open: false,
            pad_pick: None,
            fx_wins: Vec::new(),
            last_knob: String::new(),
            eq_drag: None,
            reference: None,
            range: Selection::default(),
            drag: None,
            work: None,
            before: None,
            menu: None,
            prompt: None,
            undo: Vec::new(),
            redo: Vec::new(),
            filter: String::new(),
            last_len: 0.25,
            cursor: 0.0,
            solo_ch: Vec::new(),
            solo_ins: Vec::new(),
            lib: Vec::new(),
            lane_solo: None,
            held: Vec::new(),
        }
    }
}

thread_local! {
    static ST: RefCell<St> = RefCell::new(St::default());
}

fn st<R>(f: impl FnOnce(&mut St) -> R) -> R {
    ST.with(|x| {
        let mut state = x.borrow_mut();
        let previous = state.settings;
        let output = f(&mut state);
        if previous != state.settings {
            state.forge_job = None;
        }
        output
    })
}

pub fn song_mode() -> bool {
    st(|s| s.song_mode)
}

pub fn roll_chan() -> usize {
    st(|s| s.chan)
}

pub fn cursor() -> f64 {
    st(|s| s.cursor)
}

pub fn play_from() -> f64 {
    let pat = st(|x| x.pat);
    let len = PIECE
        .lock()
        .map(|g| pj::pattern_beats(&g["piece"], pat))
        .unwrap_or(0.0);
    st(|x| {
        if !x.song_mode {
            return if x.roll_cursor < len {
                x.roll_cursor
            } else {
                0.0
            };
        }
        match x.range.cycle() {
            Some(span) if !span.contains(x.cursor) => span.start,
            _ => x.cursor,
        }
    })
}

fn show_range(app: &AppWindow) {
    let data = st(|x| {
        let Some(span) = x.range.display() else {
            return DArrange::default();
        };
        let duration = format!("{:.2}", span.end - span.start)
            .trim_end_matches('0')
            .trim_end_matches('.')
            .to_owned();
        DArrange {
            start: span.start as f32,
            end: span.end as f32,
            cycling: x.song_mode && x.range.loop_on,
            label: s(format!("{duration} дол.")),
        }
    });
    app.set_daw_range(data);
}

fn update_song_loop() {
    let cycle = st(|x| x.range.cycle()).map(Span::pair);
    send(Cmd::Loop(cycle));
}

fn activate_range(app: &AppWindow, span: Span) {
    let mode_changed = st(|x| {
        x.cursor = span.start;
        let before = x.song_mode;
        x.song_mode = true;
        !before
    });
    if mode_changed {
        push_engine();
    } else {
        update_song_loop();
    }
    show(app);
}

fn toggle_range(app: &AppWindow, p: &Value) {
    let (range, selected, cursor) = st(|x| (x.range.span, x.sel_clips.clone(), x.cursor));
    if st(|x| x.song_mode && x.range.loop_on) {
        st(|x| x.range.loop_on = false);
        update_song_loop();
        show_range(app);
        return;
    }
    let span = range
        .or_else(|| {
            let clips = selected.iter().filter_map(|&i| p["clips"].get(i));
            let start = clips
                .clone()
                .filter_map(|c| c["start"].as_f64())
                .reduce(f64::min)?;
            let end = clips
                .filter_map(|c| Some(c["start"].as_f64()? + clip_beats(p, c)))
                .reduce(f64::max)?;
            Span::between(start, end)
        })
        .unwrap_or_else(|| {
            let bar = bar_of(p);
            let beat = pj::snap_floor(cursor, bar);
            Span {
                start: beat,
                end: beat + bar,
            }
        });
    st(|x| {
        x.range.span = Some(span);
        x.range.loop_on = true;
    });
    activate_range(app, span);
}

fn clear_range(app: &AppWindow) {
    st(|x| x.range = Selection::default());
    if song_mode() {
        update_song_loop();
    }
    show_range(app);
}

pub(crate) fn client() -> crate::daemon::Client {
    crate::daemon::Client::active()
}

fn piece() -> Value {
    st(|s| s.work.clone()).unwrap_or_else(|| PIECE.lock().unwrap()["piece"].clone())
}

fn bar_of(p: &Value) -> f64 {
    beats_per_bar(p)
}

fn snap_val(p: &Value, v: f64) -> f64 {
    if v == -2.0 {
        pj::grid_step(st(|x| x.pl_ppb), bar_of(p))
    } else if v == -3.0 {
        pj::grid_step(st(|x| x.roll_ppb), bar_of(p))
    } else if v < 0.0 {
        bar_of(p)
    } else {
        v
    }
}

fn fit_view(app: &AppWindow, area: i32) {
    let p = piece();
    let v = slint::ComponentHandle::global::<crate::DawView>(app);
    if area == 1 {
        let (pid, ch, sel) = st(|x| (x.pat, x.chan, x.sel_notes.clone()));
        let (a, b) = pj::fit_notes(&p, pid, ch, &sel);
        let seq = v.get_roll_fit().seq + 1;
        v.set_roll_fit(crate::DFit {
            seq,
            a: a as f32,
            b: b as f32,
        });
    } else {
        let sel = st(|x| x.sel_clips.clone());
        let (a, b) = pj::fit_clips(&p, &sel).unwrap_or((0.0, bar_of(&p) * 4.0));
        let seq = v.get_pl_fit().seq + 1;
        v.set_pl_fit(crate::DFit {
            seq,
            a: a as f32,
            b: b as f32,
        });
    }
}

fn hover_hint(app: &AppWindow, info: Option<String>) {
    let h = slint::ComponentHandle::global::<crate::DawHint>(app);
    let now = h.get_text();
    let set = st(|x| match info {
        Some(t) => {
            if x.hint_saved.is_none() {
                x.hint_saved = Some(now.clone());
            }
            (now.as_str() != t).then(|| slint::SharedString::from(t))
        }
        None => x.hint_saved.take(),
    });
    if let Some(t) = set {
        h.set_text(t);
    }
}

pub(crate) fn stash_view(app: &AppWindow) -> bool {
    let v = slint::ComponentHandle::global::<crate::DawView>(app);
    let pair = |a: f32, b: f32| {
        (b > a && a.is_finite() && b.is_finite())
            .then(|| json!([(a * 100.0).round() / 100.0, (b * 100.0).round() / 100.0]))
    };
    let mut g = PIECE.lock().unwrap();
    let piece = &mut g["piece"];
    if piece.is_null() || !piece["playlist"].is_object() {
        return false;
    }
    let mut view = piece["playlist"]["view"].clone();
    if !view.is_object() {
        view = json!({});
    }
    if let Some(x) = pair(v.get_pl_a(), v.get_pl_b()) {
        view["pl"] = x;
    }
    if let Some(x) = pair(v.get_roll_a(), v.get_roll_b()) {
        view["roll"] = x;
    }
    let changed = piece["playlist"]["view"] != view;
    if changed {
        piece["playlist"]["view"] = view;
    }
    changed
}

fn restore_view(app: &AppWindow, p: &Value) {
    let get = |k: &str| {
        let x = &p["playlist"]["view"][k];
        Some((x[0].as_f64()? as f32, x[1].as_f64()? as f32)).filter(|(a, b)| b > a)
    };
    let (pl, roll) = (get("pl"), get("roll"));
    let v = slint::ComponentHandle::global::<crate::DawView>(app);
    v.set_pl_a(0.0);
    v.set_pl_b(0.0);
    v.set_roll_a(0.0);
    v.set_roll_b(0.0);
    if pl.is_none() && roll.is_none() {
        return;
    }
    let w = slint::ComponentHandle::as_weak(app);
    slint::Timer::single_shot(std::time::Duration::from_millis(200), move || {
        let Some(app) = w.upgrade() else { return };
        let v = slint::ComponentHandle::global::<crate::DawView>(&app);
        if let Some((a, b)) = pl {
            let seq = v.get_pl_fit().seq + 1;
            v.set_pl_a(a);
            v.set_pl_b(b);
            v.set_pl_fit(crate::DFit { seq, a, b });
        }
        if let Some((a, b)) = roll {
            let seq = v.get_roll_fit().seq + 1;
            v.set_roll_a(a);
            v.set_roll_b(b);
            v.set_roll_fit(crate::DFit { seq, a, b });
        }
    });
}

pub fn opened(app: &AppWindow) {
    assistant::close(app);
    super::forge::live::clear();
    let p = PIECE.lock().unwrap()["piece"].clone();
    st(|x| {
        let lib = std::mem::take(&mut x.lib);
        let note_clipboard = std::mem::take(&mut x.note_clipboard);
        *x = St::default();
        x.note_clipboard = note_clipboard;
        x.lib = if lib.is_empty() { pj::library() } else { lib };
        x.pat = p["patterns"][0]["id"].as_i64().unwrap_or(1);
        x.source = Source::Pattern(x.pat);
        x.song_mode = p["clips"].as_array().is_some_and(|c| !c.is_empty());
    });
    restore_view(app, &p);
    app.set_daw_roll_lo(0);
    app.set_daw_roll_hi(0);
    show(app);
    push_engine();
    browser::refresh(app, &p);
    populate_library(app);
}

fn populate_library(app: &AppWindow) {
    let weak = slint::ComponentHandle::as_weak(app);
    std::thread::spawn(move || {
        let Ok(result) = client().post("/api/music", json!({"action":"sample_library"})) else {
            return;
        };
        if result["ready"].as_bool() != Some(true) {
            return;
        }
        let lib = pj::library();
        let _ = weak.upgrade_in_event_loop(move |app| {
            if !app.get_music_piece().open {
                return;
            }
            st(|x| x.lib = lib);
            browser::refresh(&app, &piece());
            show(&app);
        });
    });
}

fn install_edit(current: &mut Value, before: &Value, mut after: Value) {
    // A save can finish between pointer-down and pointer-up.
    if current["id"] == before["id"]
        && current["created"] == before["created"]
        && current["id"] == after["id"]
        && current["created"] == after["created"]
        && current["updated"].as_f64() > after["updated"].as_f64()
        && before.as_object().is_some_and(|base| {
            current.as_object().is_some_and(|now| {
                now.len() == base.len()
                    && base.iter().all(|(k, v)| k == "updated" || now.get(k) == Some(v))
            })
        })
    {
        after["updated"] = current["updated"].clone();
    }
    *current = after;
}

fn commit(app: &AppWindow, before: Value, after: Value) {
    st(|x| {
        x.work = None;
        x.before = None;
        if let Some(i) = x.automation {
            let (old, new) = (&before["clips"][i], &after["clips"][i]);
            if old["auto"]["target"] != new["auto"]["target"]
                || old["start"] != new["start"]
                || old["lane"] != new["lane"]
            {
                x.automation = None;
            }
        }
    });
    if before == after {
        show(app);
        return;
    }
    install_edit(&mut PIECE.lock().unwrap()["piece"], &before, after);
    st(|x| {
        x.undo.push(before);
        if x.undo.len() > 60 {
            x.undo.remove(0);
        }
        x.redo.clear();
    });
    push_engine();
    show(app);
    save(app, &client());
}

fn change(app: &AppWindow, f: impl FnOnce(&mut Value)) {
    let before = PIECE.lock().unwrap()["piece"].clone();
    let mut after = before.clone();
    f(&mut after);
    commit(app, before, after);
}

pub fn push_engine() {
    let p = PIECE.lock().unwrap()["piece"].clone();
    if p.is_null() {
        return;
    }
    let (mode, sc, si) = st(|x| {
        (
            if x.song_mode {
                Mode::Song
            } else {
                Mode::Pattern(x.pat)
            },
            x.solo_ch.clone(),
            x.solo_ins.clone(),
        )
    });
    for t in p["tracks"].as_array().into_iter().flatten() {
        let ps = &t["ely"]["params"];
        if ps["c_on"].as_f64().unwrap_or(0.0) >= 0.5
            && ps["c_mode"].as_f64().unwrap_or(0.0).round() as i32 == 4
        {
            let slot = ps["c_multi"]
                .as_f64()
                .unwrap_or(0.0)
                .round()
                .clamp(0.0, 3.0) as usize
                + 1;
            let _ = super::forge::multi::get(slot);
        }
        if ps["c_on"].as_f64().unwrap_or(0.0) >= 0.5
            && ps["c_mode"].as_f64().unwrap_or(0.0).round() as i32 == 5
        {
            let i = ps["c_src"].as_f64().unwrap_or(0.0).round().max(0.0) as usize;
            if let Some((name, _)) = super::forge::noise::GRAINS.get(i) {
                let _ = super::forge::spectral::get(name);
            }
        }
    }
    let pr = model::build(&p, &mode, &sc, &si);
    let len = pr.length;
    send(Cmd::Load(std::sync::Arc::new(pr)));
    let armed = p["tracks"]
        .as_array()
        .and_then(|tracks| tracks.iter().position(|t| t["arm"].as_bool() == Some(true)));
    send(Cmd::Arm(armed));
    if matches!(mode, Mode::Pattern(_)) {
        send(Cmd::Loop(Some((0.0, len))));
    } else {
        update_song_loop();
    }
}

fn open_device_menu(app: &AppWindow, output: bool) {
    let names = if output {
        super::io::output_names()
    } else {
        super::io::input_names()
    };
    let route = super::io::load_route();
    let current = if output { route.output } else { route.input };
    let mut ids = vec![String::new()];
    ids.extend(names);
    let labels = ids
        .iter()
        .map(|name| {
            let title = if name.is_empty() {
                "По умолчанию".to_string()
            } else {
                name.clone()
            };
            if name == &current {
                format!("● {title}")
            } else {
                title
            }
        })
        .collect();
    open_menu(
        app,
        if output {
            Menu::AudioOut(ids)
        } else {
            Menu::AudioIn(ids)
        },
        labels,
    );
}

fn choose_device(app: &AppWindow, output: bool, name: String) {
    let mut route = super::io::load_route();
    if output {
        route.output = name;
    } else {
        route.input = name;
    }
    if let Err(error) = super::io::save_route(&route) {
        crate::toast(app, &format!("Устройство не изменено. {error}"), true);
        return;
    }
    super::audio_win::refresh(app);
    send(Cmd::Route(route.output, route.input));
    crate::toast(
        app,
        "Переключаю звук. Если устройство занято, студия возьмёт его через пару секунд.",
        false,
    );
}

pub fn ensure_record_channel(app: &AppWindow) -> usize {
    let p = piece();
    let tracks = p["tracks"].as_array().cloned().unwrap_or_default();
    if let Some(i) = tracks.iter().position(|t| t["arm"].as_bool() == Some(true)) {
        return i;
    }
    let existing = tracks.iter().position(|t| {
        t["name"].as_str() == Some(REC_NAME) && t["instrument"].as_str() == Some("запись")
    });
    let mut idx = 0;
    change(app, |q| {
        idx = match existing {
            Some(i) => i,
            None => {
                let i = pj::add_channel(q, REC_NAME, "запись", "");
                pj::route_free(q, i);
                i
            }
        };
        for (k, t) in pj::arr(q, "tracks").iter_mut().enumerate() {
            t["arm"] = json!(k == idx);
        }
    });
    push_engine();
    idx
}

const REC_NAME: &str = "Запись";

pub fn live_take(app: &AppWindow, at: f64, beat: f64, peaks: &[f32]) {
    let p = piece();
    let lane_name = p["tracks"]
        .as_array()
        .and_then(|ts| ts.iter().find(|t| t["arm"].as_bool() == Some(true)))
        .map(|t| txt(&t["name"]))
        .filter(|n| !n.is_empty())
        .unwrap_or_else(|| REC_NAME.to_string());
    let lanes = p["playlist"]["tracks"]
        .as_array()
        .cloned()
        .unwrap_or_default();
    let lane = lanes
        .iter()
        .position(|l| l["name"].as_str() == Some(lane_name.as_str()))
        .unwrap_or(lanes.len());
    let sel = st(|x| x.sel_clips.clone());
    let mut clips = clips_model(&p, &sel);
    let n = peaks.len().clamp(1, 400);
    let step = (peaks.len() as f64 / n as f64).max(1.0);
    let boxes: Vec<DBox> = (0..n)
        .map(|k| {
            let a = (k as f64 * step) as usize;
            let b = (((k + 1) as f64 * step) as usize)
                .min(peaks.len())
                .max(a + 1)
                .min(peaks.len().max(1));
            let h = peaks
                .get(a..b)
                .map(|w| w.iter().fold(0.0f32, |m, x| m.max(*x)))
                .unwrap_or(0.0)
                .min(1.0);
            DBox {
                x: k as f32 / n as f32,
                w: 1.0 / n as f32,
                y: 0.5 - h * 0.45,
                h: (h * 0.9).max(0.01),
            }
        })
        .collect();
    clips.push(DClip {
        idx: -1,
        x: at as f32,
        w: (beat - at).max(0.05) as f32,
        lane: lane as i32,
        name: s("● Запись"),
        color: crate::rgb(0xff5a6e),
        kind: 1,
        boxes: vm(boxes),
        muted: false,
        selected: false,
    });
    app.set_daw_clips(vm(clips));
    if lane >= lanes_model(&p, None).len() {
        show(app);
    }
}

pub fn latency_trim(sr: u32, latency_ms: f32, period: u32, len: usize) -> usize {
    let n = (latency_ms.max(0.0) as f64 * 0.001 * sr as f64).round() as usize + period as usize;
    if n * 4 < len { n } else { 0 }
}

pub fn place_take(app: &AppWindow, mut take: super::engine::Take) {
    let now = super::engine::status();
    let cut = latency_trim(take.sr, now.latency_ms, now.period, take.samples.len());
    take.samples.drain(..cut);
    if echo::recording_here() {
        return echo::take(app, take.sr, take.samples);
    }
    let p = piece();
    let Some(track) = p["tracks"].get(take.channel) else {
        crate::toast(app, "Канал записи уже нет — дубль некуда класть.", true);
        return;
    };
    let stamp = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_millis())
        .unwrap_or(0);
    let rel = format!("takes/take-{stamp}.wav");
    let path = model::samples_root().join(&rel);
    if let Err(error) = super::io::write_stereo(&path, take.sr, &take.samples) {
        crate::toast(app, &format!("Дубль не записался: {error}"), true);
        return;
    }
    let tempo = p["tempo"].as_f64().unwrap_or(120.0);
    let beats = super::io::beats_for(take.samples.len(), take.sr, tempo).max(0.05);
    let channel_name = txt(&track["name"]);
    let base = if channel_name.is_empty() {
        "Запись".to_string()
    } else {
        channel_name.clone()
    };
    let looped = take.pass > 0
        || p["clips"]
            .as_array()
            .into_iter()
            .flatten()
            .any(|c| c["take_group"].as_u64() == Some(take.group));
    let n = take.pass + 1;
    let clip_name = match (looped, channel_name.is_empty()) {
        (true, _) => format!("Дубль {n} · {base}"),
        (false, true) => "Дубль".to_string(),
        (false, false) => format!("Дубль · {channel_name}"),
    };
    let lane_name = if take.pass > 0 {
        format!("{base} · дубль {n}")
    } else {
        base
    };
    let insert = track["insert"].as_u64().unwrap_or(0);
    let gain = track["volume"].as_f64().unwrap_or(0.8);
    let pan = track["pan"].as_f64().unwrap_or(0.0);
    let start = take.start.max(0.0);
    st(|x| {
        x.song_mode = true;
        if !x.lib.iter().any(|have| have == &rel) {
            x.lib.insert(0, rel.clone());
        }
    });
    let mut index = 0;
    change(app, |q| {
        pj::ensure(q);
        let under = (take.pass > 0)
            .then(|| {
                q["clips"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .filter(|c| {
                        c["take_group"].as_u64() == Some(take.group)
                            || c["comp_group"].as_u64() == Some(take.group)
                    })
                    .filter_map(|c| c["lane"].as_u64())
                    .max()
            })
            .flatten();
        let lane = if let Some(last) = under {
            let at = last as usize + 1;
            lanes::insert(q, at);
            pj::arr(&mut q["playlist"], "tracks")[at] =
                json!({"name": lane_name, "child": true, "take_of": take.group});
            at
        } else {
            let lanes = pj::arr(&mut q["playlist"], "tracks");
            lanes
                .iter()
                .position(|lane| lane["name"].as_str() == Some(lane_name.as_str()))
                .unwrap_or_else(|| {
                    lanes.push(json!({"name": lane_name}));
                    lanes.len() - 1
                })
        };
        let clips = pj::arr(q, "clips");
        if looped {
            for c in clips
                .iter_mut()
                .filter(|c| c["take_group"].as_u64() == Some(take.group))
            {
                c["mute"] = json!(true);
            }
        }
        index = clips.len();
        clips.push(json!({
            "path": rel, "beats": beats, "start": start, "offset": 0, "lane": lane,
            "name": clip_name, "insert": insert, "gain": gain, "pan": pan, "speed": 1, "pitch": 0,
            "take_group": take.group, "take": n
        }));
    });
    st(|x| x.sel_clips = vec![index]);
    show(app);
    if looped {
        crate::toast(
            app,
            &format!(
                "Дубль {n} записан, прошлые приглушены. Лучший — ПКМ по клипу → «Выбрать этот дубль»."
            ),
            false,
        );
    } else {
        crate::toast(
            app,
            "Дубль на плейлисте. В файле чистый вход, эффекты канала остались на вставке.",
            false,
        );
    }
}

fn ins_def(p: &Value, k: usize) -> InsertDef {
    let solo = st(|x| x.solo_ins.get(k).copied().unwrap_or(false));
    let mut d = InsertDef::from_json(pj::insert(p, k), solo).with_key(&super::shelf::active_key(p));
    if k == 0 {
        d.to_master = false;
        d.sends.clear();
    }
    d
}


fn pats_model(p: &Value, cur: i64) -> Vec<DPat> {
    p["patterns"]
        .as_array()
        .into_iter()
        .flatten()
        .enumerate()
        .map(|(i, x)| DPat {
            id: x["id"].as_i64().unwrap_or(0) as i32,
            name: s(txt(&x["name"])),
            color: color_of(x, i),
            on: x["id"].as_i64() == Some(cur),
        })
        .collect()
}

fn clips_model(p: &Value, sel: &[usize]) -> Vec<DClip> {
    let tempo = p["tempo"].as_f64().unwrap_or(120.0);
    let pats: Vec<i64> = p["patterns"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|x| x["id"].as_i64())
        .collect();
    p["clips"]
        .as_array()
        .into_iter()
        .flatten()
        .enumerate()
        .map(|(i, c)| {
            let len = clip_beats(p, c);
            let off = c["offset"].as_f64().unwrap_or(0.0);
            let (kind, name, path, color) = if let Some(pid) = c["pattern"].as_i64() {
                let pt = pattern(p, pid).cloned().unwrap_or(Value::Null);
                let ci = pats.iter().position(|x| *x == pid).unwrap_or(0);
                (
                    0,
                    txt(&pt["name"]),
                    pj::preview_notes(p, pid, off, len, None),
                    color_of(&pt, ci),
                )
            } else if c.get("path").is_some() {
                let path = txt(&c["path"]);
                let name = c["name"].as_str().map(str::to_owned).unwrap_or_else(|| {
                    std::path::Path::new(&path)
                        .file_stem()
                        .map(|x| x.to_string_lossy().into_owned())
                        .unwrap_or_default()
                });
                (
                    1,
                    name,
                    pj::preview_wave(&path, off * 60.0 / tempo, len * 60.0 / tempo),
                    crate::rgb(0x8fd3ff),
                )
            } else {
                let t = model::Target::parse(&txt(&c["auto"]["target"]))
                    .map(|t| t.label())
                    .unwrap_or_else(|| "автоматизация".into());
                (2, t, pj::preview_auto(c, len), crate::rgb(0x9be38a))
            };
            DClip {
                idx: i as i32,
                x: c["start"].as_f64().unwrap_or(0.0) as f32,
                w: len as f32,
                lane: c["lane"].as_i64().unwrap_or(0) as i32,
                name: s(name),
                color,
                kind,
                boxes: boxes(path),
                muted: c["mute"].as_bool() == Some(true),
                selected: sel.contains(&i),
            }
        })
        .collect()
}

fn lanes_model(p: &Value, solo: Option<usize>) -> Vec<DLane> {
    lanes::model(p, solo)
}

fn watch_editor(app: &AppWindow, ch: usize, rx: std::sync::mpsc::Receiver<super::vst3::Edit>) {
    use super::vst3::Edit;
    thread_local! {
        static OPEN: RefCell<Vec<(usize, std::sync::mpsc::Receiver<Edit>)>> = const { RefCell::new(Vec::new()) };
        static TIMER: slint::Timer = slint::Timer::default();
    }
    OPEN.with(|o| o.borrow_mut().push((ch, rx)));
    let weak = slint::ComponentHandle::as_weak(app);
    TIMER.with(|t| {
        if t.running() {
            return;
        }
        t.start(
            slint::TimerMode::Repeated,
            std::time::Duration::from_millis(40),
            move || {
                let Some(app) = weak.upgrade() else { return };
                let mut got: Vec<(usize, Edit)> = Vec::new();
                OPEN.with(|o| {
                    let mut o = o.borrow_mut();
                    for (ch, rx) in o.iter() {
                        got.extend(rx.try_iter().map(|e| (*ch, e)));
                    }
                    o.retain(|(ch, _)| {
                        !got.iter().any(|(c, e)| {
                            c == ch && matches!(e, Edit::Closed(..) | Edit::Failed(_))
                        })
                    });
                });
                let mut params: Vec<(usize, u32, f64)> = Vec::new();
                for (ch, e) in got {
                    match e {
                        Edit::Param(id, v) => params.push((ch, id, v)),
                        Edit::Closed(c, e) => {
                            use base64::Engine as _;
                            let b64 =
                                |d: &[u8]| base64::engine::general_purpose::STANDARD.encode(d);
                            change(&app, |q| {
                                let v = match slot_target(ch) {
                                    Some((k, slot)) => match pj::insert_mut(q, k)
                                        .and_then(|x| x["fx"].get_mut(slot))
                                    {
                                        Some(f) => f,
                                        None => return,
                                    },
                                    None => &mut q["tracks"][ch]["vst"],
                                };
                                v["state3"] = json!({"c": b64(&c), "e": b64(&e)});
                                v["p3"] = json!({});
                            });
                            crate::toast(&app, "Звук плагина сохранён в проект.", false);
                        }
                        Edit::Failed(e) => {
                            crate::toast(&app, &format!("Окно плагина не открылось: {e}"), true)
                        }
                    }
                }
                if !params.is_empty() {
                    let mut ins_touched = Vec::new();
                    {
                        let mut g = PIECE.lock().unwrap();
                        for (ch, id, v) in &params {
                            let t = match slot_target(*ch) {
                                Some((k, slot)) => {
                                    if !ins_touched.contains(&k) {
                                        ins_touched.push(k);
                                    }
                                    match pj::insert_mut(&mut g["piece"], k)
                                        .and_then(|x| x["fx"].get_mut(slot))
                                    {
                                        Some(f) => f,
                                        None => continue,
                                    }
                                }
                                None => &mut g["piece"]["tracks"][*ch]["vst"],
                            };
                            if !t["p3"].is_object() {
                                t["p3"] = json!({});
                            }
                            t["p3"][id.to_string()] = json!(v.clamp(0.0, 1.0));
                        }
                    }
                    let p = piece();
                    for k in ins_touched {
                        send(Cmd::Insert(k, ins_def(&p, k)));
                    }
                    for (ch, id, v) in params {
                        if slot_target(ch).is_none() {
                            send(Cmd::VstParams(ch, vec![(id, v)]));
                        }
                    }
                }
                let idle = OPEN.with(|o| o.borrow().is_empty());
                if idle {
                    TIMER.with(|t| t.stop());
                }
            },
        );
    });
}

fn auto_target(p: &Value, id: &str) -> Option<(String, f32, String)> {
    let q: Vec<&str> = id.split(':').collect();
    let n = |i: usize| q.get(i).and_then(|x| x.parse::<usize>().ok());
    let name = |i: usize| txt(&p["tracks"][i]["name"]);
    if id == "tempo" {
        let t = p["tempo"].as_f64().unwrap_or(120.0);
        return Some((
            "tempo".into(),
            model::tempo_norm(t),
            "Темп · 40…240 BPM".into(),
        ));
    }
    match (q.first().copied(), q.get(2).copied()) {
        (Some("ch"), Some("vol")) => {
            let i = n(1)?;
            Some((
                format!("ch:{i}:vol"),
                p["tracks"][i]["volume"].as_f64().unwrap_or(0.78) as f32,
                format!("{} · громкость", name(i)),
            ))
        }
        (Some("ch"), Some("pan")) => {
            let i = n(1)?;
            Some((
                format!("ch:{i}:pan"),
                ((p["tracks"][i]["pan"].as_f64().unwrap_or(0.0) + 1.0) / 2.0) as f32,
                format!("{} · панорама", name(i)),
            ))
        }
        (Some("ins"), Some(k @ ("vol" | "pan"))) => {
            let i = n(1)?;
            let x = pj::insert(p, i);
            let v = if k == "vol" {
                x["vol"].as_f64().unwrap_or(0.8)
            } else {
                (x["pan"].as_f64().unwrap_or(0.0) + 1.0) / 2.0
            };
            Some((
                format!("ins:{i}:{k}"),
                v as f32,
                format!(
                    "Вставка {i} · {}",
                    if k == "vol" {
                        "громкость"
                    } else {
                        "панорама"
                    }
                ),
            ))
        }
        (Some("fx"), _) => {
            let (i, slot) = (n(1)?, n(2)?);
            let f = &pj::insert(p, i)["fx"][slot];
            let kind = model::fx_kind(&txt(&f["type"]))?;
            if q.get(3) == Some(&"mix") {
                return Some((
                    format!("ins:{i}:fx:{slot}:mix"),
                    f["mix"].as_f64().unwrap_or(1.0) as f32,
                    format!("{} · Mix", model::fx_name(kind).1),
                ));
            }
            let j = n(4)?;
            let sp = fx_params(kind).get(j)?;
            let v = f["p"][sp.key].as_f64().map(|x| x as f32).unwrap_or(sp.def);
            let norm = if sp.log && sp.min > 0.0 {
                (v / sp.min).ln() / (sp.max / sp.min).ln()
            } else {
                (v - sp.min) / (sp.max - sp.min)
            };
            Some((
                format!("ins:{i}:fx:{slot}:p:{j}"),
                norm.clamp(0.0, 1.0),
                format!("{} · {}", model::fx_name(kind).1, sp.label),
            ))
        }
        (Some("ely"), Some(key)) => {
            let ch = n(1)?;
            let dev = &p["tracks"][ch]["ely"];
            let dev_id = txt(&dev["id"]);
            let sp = faust::specs(&dev_id)
                .iter()
                .chain(faust::effect_specs())
                .find(|sp| sp.key == key && sp.automatable())?
                .clone();
            let v = dev["params"][key].as_f64().unwrap_or(sp.init as f64) as f32;
            Some((
                format!("ely:{ch}:{dev_id}:{key}"),
                sp.normalized(v),
                format!("{} · {}", name(ch), sp.name),
            ))
        }
        _ => None,
    }
}

fn auto_clip(app: &AppWindow, id: &str) {
    let p = piece();
    let Some((target, value, label)) = auto_target(&p, id) else {
        return crate::toast(
            app,
            "Эту ручку пока нельзя автоматизировать (громкость, панорама, эффекты микшера и ручки инструментов — можно).",
            false,
        );
    };
    let len = bar_of(&p) * 4.0;
    let start = pj::snap_floor(cursor(), snap_val(&p, st(|x| x.pl_snap)));
    let lane = p["clips"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|c| c["lane"].as_u64())
        .max()
        .map_or(0, |v| v + 1);
    let mut index = 0;
    change(app, |q| {
        let clips = pj::arr(q, "clips");
        index = clips.len();
        clips.push(
            json!({"start": start, "lane": lane, "beats": len, "name": label,
            "auto": {"target": target, "points": [[0.0, value], [len, value]]}}),
        );
    });
    crate::toast(
        app,
        &format!("Автоматизация «{label}»: клип на плейлисте, рисуй точки."),
        false,
    );
    open_automation(app, index);
}

const SLOT_BASE: usize = 1_000_000;

fn slot_target(t: usize) -> Option<(usize, usize)> {
    (t >= SLOT_BASE).then(|| ((t - SLOT_BASE) / 100, (t - SLOT_BASE) % 100))
}

fn vst_inspect(name: &str, stored: &[(u32, f64)]) -> Vec<(super::vst3::Param, String)> {
    thread_local! {
        static SEEN: RefCell<HashMap<String, Option<super::vst3::Plugin>>> = RefCell::new(HashMap::new());
    }
    SEEN.with(|m| {
        let mut seen = m.borrow_mut();
        if !seen.contains_key(name) {
            let plugin = super::browser::vst_path(name)
                .and_then(|path| super::vst3::Plugin::load(&path, 48_000, 512).ok());
            seen.insert(name.to_string(), plugin);
        }
        let Some(Some(plugin)) = seen.get(name) else {
            return Vec::new();
        };
        plugin
            .params()
            .into_iter()
            .map(|pm| {
                let v = stored
                    .iter()
                    .find(|(id, _)| *id == pm.id)
                    .map(|x| x.1)
                    .unwrap_or(pm.value);
                let mut text = plugin.param_text(pm.id, v);
                if text.is_empty() {
                    text = if pm.steps > 0 {
                        format!("{} {}", (v * pm.steps as f64).round(), pm.units)
                            .trim()
                            .to_string()
                    } else {
                        format!("{:.1}%", v * 100.0)
                    };
                }
                (pm, text)
            })
            .collect()
    })
}

pub fn snap_win(
    id: &str,
    (x, y): (f32, f32),
    (w, h): (f32, f32),
    (ww, wh): (f32, f32),
    others: &[crate::DWin],
) -> crate::DWin {
    let (size, me) = match id.strip_prefix("size:") {
        Some(m) => (true, m),
        None => (false, id),
    };
    let (tx, ty) = (12.0 / ww.max(1.0), 12.0 / wh.max(1.0));
    let mut xs = vec![0.0f32, 1.0];
    let mut ys = vec![0.0f32, 1.0];
    for o in others.iter().filter(|o| o.on && o.id.as_str() != me) {
        xs.extend([o.x, o.x + o.w]);
        ys.extend([o.y, o.y + o.h]);
    }
    let near = |v: f32, list: &[f32], t: f32| {
        list.iter()
            .copied()
            .filter(|c| (c - v).abs() < t)
            .min_by(|a, b| (a - v).abs().total_cmp(&(b - v).abs()))
    };
    let mut r = crate::DWin {
        id: me.into(),
        on: true,
        x,
        y,
        w,
        h,
    };
    if size {
        if let Some(c) = near(x + w, &xs, tx) {
            r.w = (c - x).max(0.05);
        }
        if let Some(c) = near(y + h, &ys, ty) {
            r.h = (c - y).max(0.05);
        }
        return r;
    }
    let dl = near(x, &xs, tx).map(|c| c - x);
    let dr = near(x + w, &xs, tx).map(|c| c - (x + w));
    if let Some(d) = [dl, dr]
        .into_iter()
        .flatten()
        .min_by(|a, b| a.abs().total_cmp(&b.abs()))
    {
        r.x = x + d;
    }
    let dt = near(y, &ys, ty).map(|c| c - y);
    let db = near(y + h, &ys, ty).map(|c| c - (y + h));
    if let Some(d) = [dt, db]
        .into_iter()
        .flatten()
        .min_by(|a, b| a.abs().total_cmp(&b.abs()))
    {
        r.y = y + d;
    }
    r
}

fn patch_branches(f: &Value, ins: usize, slot: usize) -> Vec<crate::DBranch> {
    let bands = f["p"]["split"].as_f64().unwrap_or(0.0) >= 0.5;
    let names = if bands {
        ["A · низ", "B · середина", "C · верх"]
    } else {
        ["A", "B", "C"]
    };
    (0..3)
        .map(|b| {
            let items = f["branches"][b]
                .as_array()
                .into_iter()
                .flatten()
                .enumerate()
                .filter_map(|(n, e)| {
                    let kind = model::fx_kind(&txt(&e["type"]))?;
                    let params = fx_params(kind)
                        .iter()
                        .enumerate()
                        .map(|(j, sp)| {
                            let v = e["p"][sp.key].as_f64().unwrap_or(sp.def as f64);
                            param(
                                format!("pfx:{ins}:{slot}:{b}:{n}:p:{j}"),
                                sp.label,
                                v,
                                [sp.min, sp.max, sp.def],
                                sp.unit,
                                sp.log,
                            )
                        })
                        .collect::<Vec<_>>();
                    Some(crate::DPItem {
                        name: s(model::fx_name(kind).1),
                        on: e["on"].as_bool() != Some(false),
                        mix: e["mix"].as_f64().unwrap_or(1.0) as f32,
                        mix_id: s(format!("pfx:{ins}:{slot}:{b}:{n}:mix")),
                        params: vm(params),
                    })
                })
                .collect::<Vec<_>>();
            crate::DBranch {
                title: s(names[b]),
                items: vm(items),
            }
        })
        .collect()
}

fn patch_slot<'a>(p: &'a mut Value, path: &str) -> Option<(&'a mut Vec<Value>, Option<usize>)> {
    let v: Vec<usize> = path.split(':').filter_map(|x| x.parse().ok()).collect();
    let (ins, slot, b) = (*v.first()?, *v.get(1)?, *v.get(2)?);
    if b > 2 {
        return None;
    }
    let f = pj::insert_mut(p, ins)?.get_mut("fx")?.get_mut(slot)?;
    if !f["branches"].is_array() {
        f["branches"] = json!([[], [], []]);
    }
    let brs = f["branches"].as_array_mut()?;
    while brs.len() < 3 {
        brs.push(json!([]));
    }
    if !brs[b].is_array() {
        brs[b] = json!([]);
    }
    Some((brs[b].as_array_mut()?, v.get(3).copied()))
}

fn heard_note(hz: f32) -> String {
    if hz <= 0.0 {
        return "—".into();
    }
    let midi = 69.0 + 12.0 * (hz / 440.0).log2();
    let n = midi.round() as i32;
    let cents = ((midi - n as f32) * 100.0).round() as i32;
    let name = super::harmony::ROOTS[n.rem_euclid(12) as usize];
    format!(
        "{name}{} · {}{} ц",
        n.div_euclid(12) - 1,
        if cents > 0 { "+" } else { "" },
        cents
    )
}

fn eq_act(app: &AppWindow, p: &Value, what: &str, ins: usize, slot: usize, xv: f32, text: &str) {
    let f = &pj::insert(p, ins)["fx"][slot];
    let Some(vals) = model::FxDef::from_json(f)
        .filter(|d| d.kind == model::FxKind::Eq)
        .map(|d| d.p)
    else {
        return;
    };
    let mut xy = text.split(',').filter_map(|v| v.trim().parse::<f32>().ok());
    let (x, y) = (xy.next().unwrap_or(0.0), xy.next().unwrap_or(0.0));
    let id = |j: usize| format!("fx:{ins}:{slot}:p:{j}");
    match what {
        "eq-down" => {
            let node = super::eq::pick(&vals, x, y);
            st(|s| s.eq_drag = node.map(|n| (ins, slot, n)));
        }
        "eq-move" => {
            let Some((i, k, node)) = st(|s| s.eq_drag) else {
                return;
            };
            if (i, k) != (ins, slot) {
                return;
            }
            for (j, v) in super::eq::drag(node, x, y) {
                knob(app, &id(j), v, false);
            }
        }
        "eq-up" => {
            if let Some((i, k, node)) = st(|s| s.eq_drag.take())
                && (i, k) == (ins, slot)
            {
                for (j, v) in super::eq::drag(node, x, y) {
                    knob(app, &id(j), v, true);
                }
            }
        }
        "eq-wheel" => {
            if let Some(node) = super::eq::pick(&vals, x, y)
                && let Some((j, v)) = super::eq::wheel(&vals, node, xv > 0.0)
            {
                knob(app, &id(j), v, true);
            }
        }
        _ => {}
    }
}

fn scope_paths(x: &[f32]) -> (String, String) {
    let (spec, wave, _) = scope_view(x, &[0.0, 4.5, 0.0, 0.3, 0.0, 0.0], (usize::MAX, usize::MAX));
    (spec, wave)
}

pub fn scope_tick(app: &AppWindow) {
    let (wins, reference) = st(|x| (x.fx_wins.clone(), x.reference.clone()));
    if wins.is_empty() {
        super::engine::EQ_TAPS.store(false, std::sync::atomic::Ordering::Relaxed);
        return;
    }
    let p = piece();
    let kind_of = |i: usize, k: usize| {
        pj::insert(&p, i)["fx"][k]["type"]
            .as_str()
            .map(str::to_owned)
    };
    let eq_open = wins
        .iter()
        .any(|&(i, k)| matches!(kind_of(i, k).as_deref(), Some("eq" | "clipper")));
    super::engine::EQ_TAPS.store(eq_open, std::sync::atomic::Ordering::Relaxed);
    let any = eq_open
        || wins.iter().any(|&(i, k)| {
            matches!(
                kind_of(i, k).as_deref(),
                Some("analyzer" | "comp" | "tune" | "clipper")
            )
        });
    if any {
        use slint::Model as _;
        let cur = app.get_daw_fx_wins();
        let fresh = fx_wins_model(&p, &wins, reference.as_ref());
        if cur.row_count() != fresh.len() {
            app.set_daw_fx_wins(vm(fresh));
            return;
        }
        for (i, mut w) in fresh.into_iter().enumerate() {
            if let Some(old) = cur.row_data(i) {
                w.params = old.params;
                w.branches = old.branches;
            }
            cur.set_row_data(i, w);
        }
    }
}

fn fx_curve(p: &Value, ins: usize, slot: usize) -> String {
    let (mode, d) = fx_graph(p, ins, slot);
    if mode == "freq" { d } else { String::new() }
}

pub fn lane_pos(px: f32) -> f32 {
    lanes::pos(px)
}

fn chans_model(p: &Value, x: &St, count: usize) -> (Vec<DChan>, Vec<usize>) {
    let tracks = p["tracks"].as_array().cloned().unwrap_or_default();
    let mut rows = Vec::new();
    let mut map = Vec::new();
    let beats = pj::pattern_beats(p, x.pat);
    for (i, t) in tracks.iter().enumerate() {
        if !x.filter.is_empty() && txt(&t["group"]) != x.filter {
            continue;
        }
        map.push(i);
        if count == 0 {
            continue;
        }
        let steps_mode = pj::is_steps(p, x.pat, i);
        let inst = txt(&t["instrument"]);
        rows.push(DChan {
            idx: i as i32,
            name: s(if super::freeze::is_frozen(t) {
                format!("{} · заморожен", txt(&t["name"]))
            } else {
                txt(&t["name"])
            }),
            color: color_of(t, i),
            mute: t["mute"].as_bool() == Some(true),
            solo: x.solo_ch.get(i).copied().unwrap_or(false),
            arm: t["arm"].as_bool() == Some(true),
            vol: t["volume"].as_f64().unwrap_or(0.78) as f32,
            pan: t["pan"].as_f64().unwrap_or(0.0) as f32,
            insert: t["insert"].as_i64().unwrap_or(0) as i32,
            steps: vm(pj::steps(p, x.pat, i, count)),
            vels: vm(if steps_mode {
                super::rack_tools::vels(p, x.pat, i, count)
            } else {
                Vec::new()
            }),
            roll: !steps_mode,
            boxes: boxes(if steps_mode {
                Vec::new()
            } else {
                pj::preview_notes(p, x.pat, 0.0, beats, Some(i))
            }),
            selected: i == x.chan,
            kind: s(match inst.as_str() {
                "сэмплер" => "Сэмплер",
                "синт" => "Синт",
                "элизиум" => faust::title(&txt(&t["ely"]["id"])),
                "vst" => "VST3",
                _ => "GM",
            }),
            inst: s(inst),
        });
    }
    (rows, map)
}

fn ins_model(p: &Value, x: &St) -> Vec<DIns> {
    let n = pj::n_inserts(p);
    (0..=n)
        .map(|k| {
            let v = pj::insert(p, k);
            let name = txt(&v["name"]);
            let routed: Vec<String> = p["tracks"]
                .as_array()
                .into_iter()
                .flatten()
                .filter(|t| t["insert"].as_u64().unwrap_or(0) as usize == k)
                .map(|t| txt(&t["name"]))
                .collect();
            DIns {
                n: k as i32,
                name: s(if k == 0 {
                    "Мастер".into()
                } else if name.is_empty() {
                    format!("Вставка {k}")
                } else {
                    name
                }),
                vol: v["vol"].as_f64().unwrap_or(0.8) as f32,
                pan: v["pan"].as_f64().unwrap_or(0.0) as f32,
                mute: v["mute"].as_bool() == Some(true),
                solo: x.solo_ins.get(k).copied().unwrap_or(false),
                selected: k == x.sel_ins,
                send: pj::send_level(p, x.sel_ins, k)
                    .map(|l| l as f32)
                    .unwrap_or(-1.0),
                send_pre: pj::send_pre(p, x.sel_ins, k),
                to_master: k > 0 && v["master"].as_bool() != Some(false),
                fx: v["fx"].as_array().map(|a| a.len()).unwrap_or(0) as i32,
                sources: s(routed.join(", ")),
            }
        })
        .collect()
}

#[allow(clippy::too_many_arguments)]
fn macros_model(p: &Value, ins: usize) -> Vec<DParam> {
    super::fx_rack::list(p, ins)
        .into_iter()
        .enumerate()
        .map(|(k, (name, v, links))| {
            param(
                format!("mac:{ins}:{k}"),
                &name,
                v as f64,
                [0.0, 1.0, 0.0],
                if links > 0 { "•" } else { "" },
                false,
            )
        })
        .collect()
}

fn param(
    id: String,
    label: &str,
    value: f64,
    [lo, hi, def]: [f32; 3],
    unit: &str,
    log: bool,
) -> DParam {
    DParam {
        id: s(id),
        label: s(label),
        value: value as f32,
        lo,
        hi,
        def,
        unit: s(unit),
        log,
        ..DParam::default()
    }
}

fn device_groups(id: &str) -> Vec<String> {
    let specs = faust::specs(id);
    let mut groups = Vec::new();
    for spec in specs
        .iter()
        .chain(faust::effect_specs())
        .filter(|sp| !sp.hidden)
    {
        if !groups.contains(&spec.group) {
            groups.push(spec.group.clone());
        }
    }
    groups
}

fn forge_user_dir(id: &str) -> std::path::PathBuf {
    model::music_root().join("presets-forge").join(id)
}

fn forge_user_presets(id: &str) -> Vec<(String, Value)> {
    let mut out = Vec::new();
    if let Ok(dir) = std::fs::read_dir(forge_user_dir(id)) {
        let mut files: Vec<_> = dir
            .flatten()
            .map(|e| e.path())
            .filter(|p| p.extension().is_some_and(|e| e == "json"))
            .collect();
        files.sort();
        for f in files {
            if let (Some(stem), Ok(text)) = (
                f.file_stem().and_then(|s| s.to_str()),
                std::fs::read_to_string(&f),
            ) && let Ok(v @ Value::Object(_)) = serde_json::from_str::<Value>(&text)
            {
                out.push((format!("Мои · {stem}"), v));
            }
        }
    }
    out
}

fn device_patches(id: &str) -> Vec<(String, Value)> {
    let mut items = vec![("Начальный патч".into(), faust::initial_patch(id))];
    if faust::is_forge(id) {
        items.extend(faust::presets(id));
        items.extend(forge_user_presets(id));
        return items;
    }
    let mut patches: BTreeMap<_, _> = faust::presets(id).into_iter().collect();
    st(|x| {
        if let Some(loaded) = x.device_presets.get(id) {
            patches.extend(loaded.clone());
        }
    });
    items.extend(patches);
    items
}

fn show_preset_browser(app: &AppWindow, p: &Value, x: &St) {
    let Some((Menu::Preset(ch, items), _)) = &x.menu else {
        app.set_daw_preset_open(false);
        return;
    };
    let t = &p["tracks"][*ch]["ely"];
    let initial = t["preset"].as_str().unwrap_or("");
    let query = x.preset_search.trim().to_lowercase();
    let mut categories = std::collections::BTreeSet::new();
    let mut rows = Vec::new();
    for (index, (label, _)) in items.iter().enumerate() {
        let (group, name) = label.split_once(" · ").unwrap_or((
            if index == 0 {
                "Инициализация"
            } else {
                "Без категории"
            },
            label,
        ));
        categories.insert(group);
        if (x.preset_category == "Все" || x.preset_category == group)
            && label.to_lowercase().contains(&query)
        {
            rows.push(DPreset {
                index: index as i32,
                name: s(name),
                group: s(group),
                active: label == initial
                    || (initial.is_empty() && t["params"] == items[0].1 && index == 0),
            });
        }
    }
    app.set_daw_preset_group(s(&x.preset_category));
    app.set_daw_preset_groups(vm(std::iter::once("Все")
        .chain(categories)
        .map(s)
        .collect()));
    app.set_daw_preset_rows(vm(rows));
    app.set_daw_preset_name(s(faust::title(t["id"].as_str().unwrap_or(""))));
    app.set_daw_preset_open(true);
}

fn refresh_device_patches(app: &AppWindow, id: &str) {
    let id = id.to_owned();
    let weak = slint::ComponentHandle::as_weak(app);
    std::thread::spawn(move || {
        let got = client().post("/api/music", json!({"action": "ely_presets", "id": id}));
        if let Ok(result) = got {
            let Some(values) = result["presets"].as_object() else {
                return;
            };
            let patches = values
                .iter()
                .filter(|(_, v)| v.is_object())
                .map(|(name, v)| (name.clone(), v.clone()))
                .collect();
            let _ = weak.upgrade_in_event_loop(move |app| {
                let open = st(|x| {
                    x.device_presets.insert(id.clone(), patches);
                    match &x.menu {
                        Some((Menu::Preset(ch, _), _)) => Some(*ch),
                        _ => None,
                    }
                });
                let Some(ch) = open else { return };
                let p = piece();
                if !app.get_music_piece().open || p["tracks"][ch]["ely"]["id"].as_str() != Some(&id)
                {
                    return;
                }
                let items = device_patches(&id);
                let labels = items.iter().map(|(label, _)| label.clone()).collect();
                st(|x| {
                    x.menu = Some((Menu::Preset(ch, items), labels));
                    show_preset_browser(&app, &p, x);
                });
            });
        }
    });
}

fn save_device_patch(app: &AppWindow, snapshot: Value, ch: usize, name: String) {
    show(app);
    let device = &snapshot["tracks"][ch]["ely"];
    let id = txt(&device["id"]);
    let params = device["params"].as_object().cloned().unwrap_or_default();
    if faust::is_forge(&id) {
        let safe: String = name
            .chars()
            .filter(|c| c.is_alphanumeric() || matches!(c, ' ' | '-' | '_'))
            .take(48)
            .collect::<String>()
            .trim()
            .to_string();
        if safe.is_empty() {
            crate::toast(app, "Пресету нужно имя.", true);
            return;
        }
        let dir = forge_user_dir(&id);
        let res = serde_json::to_vec_pretty(&params)
            .map_err(std::io::Error::other)
            .and_then(|data| crate::atomic_file::write(&dir.join(format!("{safe}.json")), &data));
        match res {
            Ok(()) => {
                let label = format!("Мои · {safe}");
                change(app, |p| p["tracks"][ch]["ely"]["preset"] = json!(&label));
                crate::toast(
                    app,
                    &format!("Пресет «{safe}» сохранён (все ручки)."),
                    false,
                );
            }
            Err(e) => crate::toast(app, &format!("Пресет не записался: {e}"), true),
        }
        return;
    }
    let weak = slint::ComponentHandle::as_weak(app);
    std::thread::spawn(move || {
        let got = client()
            .post(
                "/api/music",
                json!({
                    "action": "ely_preset_save", "id": id, "name": name, "params": params
                }),
            )
            .and_then(|v| {
                v["name"]
                    .as_str()
                    .map(str::to_owned)
                    .ok_or_else(|| "Сервер не вернул имя пресета.".to_string())
            });
        let _ = weak.upgrade_in_event_loop(move |app| match got {
            Ok(name) => {
                st(|x| {
                    x.device_presets
                        .entry(id)
                        .or_default()
                        .insert(name.clone(), Value::Object(params))
                });
                if app.get_music_piece().open && same_piece(&snapshot, &piece()) {
                    change(&app, |p| p["tracks"][ch]["ely"]["preset"] = json!(&name));
                }
                crate::toast(&app, &format!("Пресет «{name}» сохранён."), false);
            }
            Err(error) => crate::toast(&app, &error, true),
        });
    });
}

fn apply_device_patch(app: &AppWindow, ch: usize, index: usize, item: &(String, Value)) {
    change(app, |p| {
        p["tracks"][ch]["ely"]["params"] = item.1.clone();
        p["tracks"][ch]["ely"]["preset"] = json!(if index == 0 { "" } else { &item.0 });
    });
}

fn envelope_curve(a: f32, d: f32, s: f32, r: f32) -> String {
    let width = |t: f32| (t.max(0.0) * 1000.0 + 1.0).ln() + 1.0;
    let (a, d, hold, r) = (width(a), width(d), 4.0, width(r));
    let scale = 304.0 / (a + d + hold + r);
    let x1 = 8.0 + a * scale;
    let x2 = x1 + d * scale;
    let x3 = x2 + hold * scale;
    let sustain = 90.0 - s.clamp(0.0, 1.0) * 80.0;
    format!("M 8 90 L {x1:.2} 10 L {x2:.2} {sustain:.2} L {x3:.2} {sustain:.2} L 312 90")
}
fn slots_model(p: &Value, x: &St) -> (Vec<DSlot>, Vec<DParam>, String) {
    let fx = pj::insert(p, x.sel_ins)["fx"]
        .as_array()
        .cloned()
        .unwrap_or_default();
    let slots = (0..10)
        .map(|i| match fx.get(i) {
            Some(f) => {
                let kind = model::fx_kind(&txt(&f["type"]));
                DSlot {
                    name: s(if kind == Some(model::FxKind::Vst3) {
                        format!("{} · VST3", txt(&f["plugin"]))
                    } else {
                        kind.map(|k| model::fx_name(k).1).unwrap_or("?").to_string()
                    }),
                    on: f["on"].as_bool() != Some(false),
                    mix: f["mix"].as_f64().unwrap_or(1.0) as f32,
                    empty: false,
                    selected: i == x.sel_slot,
                    profiles: kind.is_some_and(|k| !model::fx_presets(k).is_empty()),
                }
            }
            None => DSlot {
                name: s(""),
                on: false,
                mix: 0.0,
                empty: true,
                selected: i == x.sel_slot,
                profiles: false,
            },
        })
        .collect();
    let mut params = Vec::new();
    let mut title = String::new();
    if let Some(f) = fx.get(x.sel_slot)
        && let Some(k) = model::fx_kind(&txt(&f["type"]))
    {
        title = format!("{} · слот {}", model::fx_name(k).1, x.sel_slot + 1);
        for (j, sp) in fx_params(k).iter().enumerate() {
            let v = f["p"][sp.key].as_f64().unwrap_or(sp.def as f64);
            params.push(param(
                format!("fx:{}:{}:p:{j}", x.sel_ins, x.sel_slot),
                sp.label,
                v,
                [sp.min, sp.max, sp.def],
                sp.unit,
                sp.log,
            ));
        }
    }
    (slots, params, title)
}

fn note_name(k: i64) -> String {
    const N: [&str; 12] = [
        "C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B",
    ];
    format!("{}{}", N[(k.rem_euclid(12)) as usize], k / 12 - 1)
}

fn open_menu(app: &AppWindow, m: Menu, items: Vec<String>) {
    st(|x| x.menu = Some((m, items)));
    show(app);
}

fn open_prompt(app: &AppWindow, pr: Prompt, title: &str, text: &str) {
    st(|x| x.prompt = Some(pr));
    app.set_daw_prompt_title(s(title));
    app.set_daw_prompt_text(s(text));
    show(app);
}

fn lib_label(path: &str) -> String {
    path.trim_end_matches(".wav").replace('/', " / ")
}

fn lib_items() -> Vec<String> {
    st(|x| x.lib.iter().map(|l| lib_label(l)).collect())
}

enum AudioTarget {
    Channel,
    OnChannel(usize),
    Clip { start: f64, lane: i64 },
}

fn shift_octave(app: &AppWindow, _p: &Value, semis: i32) {
    let (pid, ch) = st(|x| (x.pat, x.chan));
    let selected = st(|x| x.sel_notes.clone());
    app.invoke_daw_show_window(s("roll"));
    let mut moved = 0;
    change(app, |q| {
        let Some(pt) = pj::pattern_mut(q, pid) else {
            return;
        };
        let Some(notes) = pt["notes"].as_array_mut() else {
            return;
        };
        for (i, note) in notes.iter_mut().enumerate() {
            if note["track"].as_u64() != Some(ch as u64) {
                continue;
            }
            if !selected.is_empty() && !selected.contains(&i) {
                continue;
            }
            let pitch = note["pitch"].as_i64().unwrap_or(60);
            note["pitch"] = json!((pitch + semis as i64).clamp(0, 127));
            moved += 1;
        }
    });
    if moved == 0 {
        crate::toast(app, "В этом паттерне на канале нет нот.", false);
    }
}

fn drop_on_channel(app: &AppWindow, channel: usize, text: &str) {
    let tracks = piece()["tracks"].as_array().map(|a| a.len()).unwrap_or(0);
    if channel >= tracks {
        return;
    }
    st(|x| x.chan = channel);
    if let Some(id) = text.strip_prefix("ely:") {
        if faust::is_native(id) {
            let id = id.to_string();
            change(app, |q| {
                q["tracks"][channel]["instrument"] = json!("элизиум");
                q["tracks"][channel]["ely"] =
                    json!({"id": id, "params": faust::initial_patch(&id), "preset": ""});
            });
            act(app, "ch-btn", channel as i32, 0, 0.0, "");
        }
    } else if let Some(name) = text.strip_prefix("vst:") {
        let name = name.to_string();
        change(app, |q| {
            q["tracks"][channel]["instrument"] = json!("vst");
            q["tracks"][channel]["vst"] = json!({"plugin": name, "params": {}});
        });
        crate::toast(
            app,
            "VST3 на канале: играет вживую в Эвтерпе. Ручки — в настройках канала.",
            false,
        );
    } else if text.to_ascii_lowercase().ends_with(".mid")
        || text.to_ascii_lowercase().ends_with(".midi")
    {
        import_midi(app, Some(text.into()), MidiAction::Replace);
    } else {
        browser_audio(app, text.into(), AudioTarget::OnChannel(channel));
    }
}

pub fn import_ace_audio(app: &AppWindow, path: std::path::PathBuf) {
    import_ace_audio_lane(app, path, 0);
}

pub fn import_ace_audio_lane(app: &AppWindow, path: std::path::PathBuf, lane: i64) {
    if !app.get_music_piece().open {
        return crate::toast(
            app,
            "Сначала открой пьесу в Эвтерпе — ACE добавит туда мастер.",
            true,
        );
    }
    browser_audio(app, path, AudioTarget::Clip { start: 0.0, lane });
}

fn browser_audio(app: &AppWindow, path: std::path::PathBuf, target: AudioTarget) {
    let project_id = txt(&piece()["id"]);
    let lib_entry = super::library::entry_of(&path);
    let mut fitted = String::new();
    let name = path
        .file_stem()
        .map(|stem| stem.to_string_lossy().into_owned())
        .unwrap_or_else(|| "Сэмпл".into());
    let weak = slint::ComponentHandle::as_weak(app);
    std::thread::spawn(move || {
        let result = browser::audio_file(&path, true);
        let _ = weak.upgrade_in_event_loop(move |app| {
            if !app.get_music_piece().open || piece()["id"].as_str() != Some(project_id.as_str()) {
                return;
            }
            let file = match result {
                Ok(file) => file,
                Err(error) => return crate::toast(&app, &error, true),
            };
            st(|x| {
                if !x.lib.contains(&file) {
                    x.lib.push(file.clone());
                }
            });
            match target {
                AudioTarget::Channel => {
                    let mut channel = 0;
                    change(&app, |p| {
                        channel = pj::add_channel(p, &name, "сэмплер", &file)
                    });
                    act(&app, "ch-sel", channel as i32, 0, 0.0, "");
                    app.invoke_daw_show_window(s("rack"));
                }
                AudioTarget::OnChannel(channel) => {
                    change(&app, |p| {
                        if p["tracks"].get(channel).is_none() {
                            return;
                        }
                        p["tracks"][channel]["instrument"] = json!("сэмплер");
                        p["tracks"][channel]["sample"] = json!(&file);
                        if !p["tracks"][channel]["sampler"].is_object() {
                            p["tracks"][channel]["sampler"] = json!({ "fixed": true });
                        }
                    });
                    act(&app, "ch-sel", channel as i32, 0, 0.0, "");
                }
                AudioTarget::Clip { start, lane } => {
                    change(&app, |p| {
                        let source = Source::Audio(file.clone());
                        if let Some(index) = place_clip(p, &source, start, lane) {
                            p["clips"][index]["name"] = json!(name);
                            if let Some(e) = &lib_entry {
                                fitted = super::library::fit_clip(p, index, e, &file, true, true);
                            }
                            st(|x| {
                                x.source = source;
                                x.sel_clips = vec![index];
                            });
                        }
                    });
                    app.invoke_daw_show_window(s("pl"));
                }
            }
            crate::toast(
                &app,
                &if fitted.is_empty() {
                    format!("Добавлен «{name}».")
                } else {
                    format!("Добавлен «{name}»: {fitted}.")
                },
                false,
            );
        });
    });
}

pub fn palette_run(app: &AppWindow, action: &str) {
    let p = piece();
    let rest = action.strip_prefix("daw:").unwrap_or("");
    if rest == "ace" {
        app.set_page(10);
        return;
    }
    let (kind, arg) = rest.split_once(':').unwrap_or((rest, ""));
    match kind {
        "act" => {
            let (id, a) = arg.rsplit_once(':').unwrap_or((arg, "0"));
            act(app, id, a.parse().unwrap_or(0), 0, 0.0, "");
        }
        "synth" => {
            let ch = add_device(app, None, arg);
            app.invoke_daw_show_window(s("rack"));
            act(app, "ch-btn", ch as i32, 0, 0.0, "");
        }
        "preset" => {
            let (id, i) = arg.rsplit_once(':').unwrap_or((arg, "0"));
            let i: usize = i.parse().unwrap_or(0);
            let list = faust::presets(id);
            let Some(item) = list.get(i) else { return };
            let ch = add_device(app, None, id);
            apply_device_patch(app, ch, i, item);
            app.invoke_daw_show_window(s("rack"));
        }
        "fx" => {
            let k = st(|x| x.sel_ins);
            let slot = pj::insert(&p, k)["fx"].as_array().map_or(0, Vec::len);
            if slot >= 10 {
                return crate::toast(app, "На выбранной вставке уже 10 эффектов.", true);
            }
            let at = insert_effect(app, k, slot, arg);
            st(|x| {
                x.sel_slot = at;
                if !x.fx_wins.contains(&(k, at)) {
                    x.fx_wins.push((k, at));
                }
            });
            show(app);
            app.invoke_daw_show_window(s("mix"));
        }
        "vst" => change(app, |q| {
            let k = pj::add_channel(q, arg, "vst", "");
            q["tracks"][k]["instrument"] = json!("vst");
            q["tracks"][k]["vst"] = json!({"plugin": arg, "params": {}});
        }),
        "sample" => browser_audio(app, model::samples_root().join(arg), AudioTarget::Channel),
        "gen" => generate_sample(app, arg, None),
        _ => {}
    }
}

fn project_tonic(p: &Value) -> i32 {
    let key = super::shelf::active_key(p);
    if key.trim().is_empty() {
        0
    } else {
        super::harmony::parse_key(&key).0.rem_euclid(12)
    }
}

pub(super) fn generate_sample(app: &AppWindow, kind: &str, pad: Option<(usize, usize)>) {
    let p = piece();
    let tonic = project_tonic(&p);
    let kind = kind.to_string();
    crate::toast(app, "Синтезирую ваншот…", false);
    let weak = slint::ComponentHandle::as_weak(app);
    std::thread::spawn(move || {
        let res = super::forge::render_offline::generate(
            &kind,
            &[],
            tonic,
            None,
            &format!("Синтез {kind}"),
        );
        let _ = weak.upgrade_in_event_loop(move |app| match res {
            Ok(rel) => {
                match pad {
                    Some((ch, k)) => set_pad(&app, ch, k, |pd| {
                        pd["file"] = json!(rel);
                        pd["name"] = json!(kind);
                    }),
                    None => {
                        let mut channel = 0;
                        change(&app, |q| {
                            channel =
                                pj::add_channel(q, &format!("Синтез · {kind}"), "сэмплер", &rel)
                        });
                        act(&app, "ch-sel", channel as i32, 0, 0.0, "");
                    }
                }
                crate::toast(&app, &format!("Готово: {rel} (−1 dBFS, 32 бит)."), false);
            }
            Err(e) => crate::toast(&app, &format!("Синтез не вышел: {e}"), true),
        });
    });
}

pub(super) fn drum_kit(app: &AppWindow, query: String) {
    let tonic = project_tonic(&piece());
    crate::toast(app, &format!("Собираю кит «{query}»…"), false);
    let weak = slint::ComponentHandle::as_weak(app);
    std::thread::spawn(move || {
        let synth = |kind: &str| {
            super::forge::render_offline::generate(kind, &[], tonic, None, &format!("Кит {kind}"))
        };
        let res = super::drum_kit::build(&query, tonic, &synth);
        let _ = weak.upgrade_in_event_loop(move |app| match res {
            Ok((pads, made)) => {
                let mut err = None;
                let mut channel = 0;
                change(&app, |q| {
                    channel = pj::add_channel(q, &format!("Кит · {query}"), "сэмплер", "");
                    q["tracks"][channel]["sampler"] = json!({ "pads": pads });
                    err = super::pads::apply(&mut q["tracks"][channel]).err();
                });
                if let Some(e) = err {
                    return crate::toast(
                        &app,
                        &format!("Кит собран, но склейка пэдов не вышла: {e}"),
                        true,
                    );
                }
                act(&app, "ch-sel", channel as i32, 0, 0.0, "");
                app.invoke_daw_show_window(s("rack"));
                crate::toast(
                    &app,
                    &if made.is_empty() {
                        format!("Кит «{query}» — 16 пэдов из библиотеки.")
                    } else {
                        format!("Кит «{query}» — 16 пэдов; синтез: {}.", made.join(", "))
                    },
                    false,
                );
            }
            Err(e) => crate::toast(&app, &e, true),
        });
    });
}

fn add_device(app: &AppWindow, ch: Option<usize>, id: &str) -> usize {
    let mut channel = 0;
    change(app, |q| {
        channel = ch.unwrap_or_else(|| pj::add_channel(q, faust::title(id), "элизиум", ""));
        q["tracks"][channel]["instrument"] = json!("элизиум");
        q["tracks"][channel]["ely"] =
            json!({"id": id, "params": faust::initial_patch(id), "preset": ""});
    });
    channel
}

fn insert_effect(app: &AppWindow, k: usize, slot: usize, key: &str) -> usize {
    let mut at = slot;
    change(app, |q| {
        if let Some(v) = pj::insert_mut(q, k) {
            let fx = pj::arr(v, "fx");
            let item = json!({ "type": key, "on": true, "mix": 1.0, "p": {} });
            if slot < fx.len() {
                fx[slot] = item
            } else {
                fx.push(item);
                at = fx.len() - 1;
            }
        }
    });
    if key == "impulse" {
        pick_impulse(app, k, at);
    }
    at
}

pub(super) fn pick_impulse(app: &AppWindow, k: usize, slot: usize) {
    let weak = slint::ComponentHandle::as_weak(app);
    std::thread::spawn(move || {
        let Some(path) = rfd::FileDialog::new()
            .set_title("Импульс: WAV кабинета или зала")
            .add_filter("WAV", &["wav", "WAV"])
            .pick_file()
        else {
            return;
        };
        let checked =
            super::impulse::Impulse::load(&path).map(|_| path.to_string_lossy().to_string());
        let _ = weak.upgrade_in_event_loop(move |app| match checked {
            Ok(file) => change(&app, |q| {
                if let Some(f) = pj::insert_mut(q, k).and_then(|v| v["fx"].get_mut(slot)) {
                    f["ir"] = json!(file);
                }
            }),
            Err(e) => crate::toast(&app, &e, true),
        });
    });
}

const FX_GROUPS: [&str; 7] = [
    "Мастеринг и динамика",
    "Тембр",
    "Модуляция",
    "Пространство",
    "Вокал",
    "Маршрут",
    "VST3",
];

fn fx_items() -> Vec<String> {
    FX_GROUPS
        .iter()
        .map(|g| {
            let n = if *g == "VST3" {
                browser::vst_names().len()
            } else {
                FX.iter()
                    .filter(|(k, _, _)| model::fx_group(*k) == *g)
                    .count()
            };
            format!("{g} ▸  ({n})")
        })
        .collect()
}

fn fx_group_items(g: usize) -> (Vec<String>, Vec<usize>) {
    let name = FX_GROUPS.get(g).copied().unwrap_or("");
    let idx: Vec<usize> = FX
        .iter()
        .enumerate()
        .filter(|(_, (k, _, _))| model::fx_group(*k) == name)
        .map(|(i, _)| i)
        .collect();
    (idx.iter().map(|&i| FX[i].2.to_string()).collect(), idx)
}


fn add_items() -> Vec<String> {
    let mut v = vec![
        "Сэмплер ▸ из библиотеки".to_string(),
        "Сэмплер — файл…".into(),
        "Элиза-синт".into(),
        "Инструменты Элизиума ▸".into(),
        "VST3 ▸".into(),
        "Пэды (как FPC)".into(),
    ];
    v.extend(GM.iter().map(|g| format!("GM · {g}")));
    v
}

const METERS: [(u32, u32); 8] = [
    (2, 4),
    (3, 4),
    (4, 4),
    (5, 4),
    (6, 8),
    (7, 8),
    (9, 8),
    (12, 8),
];

fn set_pad(app: &AppWindow, ch: usize, k: usize, f: impl FnOnce(&mut Value)) {
    let mut err = None;
    change(app, |q| {
        let t = &mut q["tracks"][ch];
        if !t["sampler"]["pads"].is_array() {
            return;
        }
        let pads = t["sampler"]["pads"].as_array_mut().unwrap();
        while pads.len() < super::pads::N {
            pads.push(json!({ "name": "", "file": "", "choke": 0 }));
        }
        f(&mut pads[k]);
        err = super::pads::apply(t).err();
    });
    if let Some(e) = err {
        crate::toast(app, &format!("Пэды не собрались: {e}"), true);
    }
}

fn replace_items() -> Vec<String> {
    let mut v = vec![
        "Сэмплер ▸ из библиотеки".to_string(),
        "Элиза-синт".into(),
        "Инструменты Элизиума ▸".into(),
        "VST3 ▸".into(),
    ];
    v.extend(GM.iter().map(|g| format!("GM · {g}")));
    v
}

fn capitalize(s: &str) -> String {
    let mut c = s.chars();
    match c.next() {
        Some(f) => f.to_uppercase().collect::<String>() + c.as_str(),
        None => String::new(),
    }
}

fn midi_location() -> (String, (i64, usize)) {
    (txt(&piece()["id"]), st(|x| (x.pat, x.chan)))
}

fn import_midi(app: &AppWindow, path: Option<std::path::PathBuf>, action: MidiAction) {
    import_midi_at(app, path, action, 0.0);
}

fn import_midi_at(app: &AppWindow, path: Option<std::path::PathBuf>, action: MidiAction, at: f64) {
    let weak = slint::ComponentHandle::as_weak(app);
    let target = MidiImport {
        location: midi_location(),
        action,
        original: (action == MidiAction::Replace).then(piece),
        at: at.max(0.0),
    };
    let project_key = super::shelf::active_key(&piece());
    std::thread::spawn(move || {
        let Some(path) = path.or_else(|| {
            rfd::FileDialog::new()
                .set_title("MIDI в пиано-ролл")
                .add_filter("MIDI", &["mid", "midi"])
                .pick_file()
        }) else {
            return;
        };
        let shift = super::library::parse(&path).map_or(0, |e| {
            super::library::key_shift(e.root, &e.scale, &project_key)
        });
        let res = super::midi_in::read(&path).map(|mut m| {
            if shift != 0 {
                for part in m.parts.iter_mut().filter(|p| !p.drums) {
                    for n in &mut part.notes {
                        n.2 = (i32::from(n.2) + shift).clamp(0, 127) as u8;
                    }
                }
            }
            m
        });
        if shift != 0 {
            let w = weak.clone();
            let key = project_key.clone();
            let _ = w.upgrade_in_event_loop(move |app| {
                crate::toast(&app, &format!("MIDI сдвинут в {key}: {shift:+} пт."), false)
            });
        }
        let _ = weak.upgrade_in_event_loop(move |app| match res {
            _ if !target.still_current(&app) => {
                crate::toast(&app, "Цель импорта MIDI изменилась. Перенеси файл ещё раз.", false);
            }
            Ok(m) => {
                let notes: Vec<Vec<Value>> = m.parts.iter().map(|p| p.notes.iter()
                    .map(|&(start, dur, pitch, vel)| json!({ "pitch": pitch, "start": start, "dur": dur.max(1.0 / 64.0), "vel": vel })).collect()).collect();
                if notes.len() == 1 {
                    put_midi(&app, &target, notes[0].clone());
                    return;
                }
                let mut items: Vec<String> = m.parts.iter().map(|p| format!("{} · нот {}", p.name, p.notes.len())).collect();
                items.push("Все дорожки вместе".into());
                open_menu(&app, Menu::Midi(target, notes), items);
            }
            Err(e) => crate::toast(&app, &format!("MIDI: {e}"), true),
        });
    });
}

fn put_midi(app: &AppWindow, target: &MidiImport, notes: Vec<Value>) {
    if !target.still_current(app) {
        return crate::toast(
            app,
            "Цель импорта MIDI изменилась. Перенеси файл ещё раз.",
            false,
        );
    }
    if notes.is_empty() {
        return crate::toast(app, "В выбранной дорожке MIDI нет нот.", false);
    }
    let (pid, ch) = target.location.1;
    let current = piece();
    if current["tracks"].get(ch).is_none() || pattern(&current, pid).is_none() {
        return crate::toast(app, "Целевой канал или паттерн MIDI уже удалён.", false);
    }
    let count = notes.len();
    change(app, |q| {
        let bpb = bar_of(q);
        let end = target.at
            + notes
                .iter()
                .map(|x| x["start"].as_f64().unwrap_or(0.0) + x["dur"].as_f64().unwrap_or(0.0))
                .fold(0.0f64, f64::max);
        let pt = pj::pattern_mut(q, pid).unwrap();
        let cur = pt["beats"].as_f64().unwrap_or(bpb * 4.0);
        let ns = pj::arr(pt, "notes");
        let replace = target.action == MidiAction::Replace;
        if replace {
            ns.retain(|note| note["track"].as_u64() != Some(ch as u64));
            st(|x| x.sel_notes.clear());
        }
        let others = ns
            .iter()
            .map(|n| n["start"].as_f64().unwrap_or(0.0) + n["dur"].as_f64().unwrap_or(0.0))
            .fold(0.0f64, f64::max);
        let need = (end.max(others) / bpb).ceil().max(1.0) * bpb;
        pt["beats"] = json!(if replace { need } else { cur.max(need) });
        let ns = pj::arr(pt, "notes");
        let at = target.at;
        ns.extend(notes.into_iter().map(|n| json!({
            "track": ch, "pitch": n["pitch"], "start": n["start"].as_f64().unwrap_or(0.0) + at, "dur": n["dur"], "vel": n["vel"]
        })));
    });
    app.set_daw_roll_lo(0);
    app.set_daw_roll_hi(0);
    show(app);
    let summary = if target.action == MidiAction::Replace {
        format!("Партия канала заменена. Нот из MIDI: {count}.")
    } else {
        format!("В ролл канала — нот: {count}.")
    };
    crate::toast(app, &summary, false);
}

fn open_roll_for(app: &AppWindow, p: &Value, pid: i64) {
    let ch = pattern(p, pid)
        .and_then(|pt| pt["notes"].as_array())
        .and_then(|ns| ns.first())
        .and_then(|n| n["track"].as_u64())
        .unwrap_or(0) as usize;
    st(|x| {
        x.pat = pid;
        x.chan = ch;
        x.sel_notes.clear();
    });
    app.set_daw_roll_lo(0);
    app.set_daw_roll_hi(0);
    push_engine();
    show(app);
    app.invoke_daw_show_window(s("roll"));
}

fn undo(app: &AppWindow, back: bool) {
    let cur = PIECE.lock().unwrap()["piece"].clone();
    let prev = st(|x| {
        let v = if back { x.undo.pop() } else { x.redo.pop() };
        if v.is_some() {
            if back {
                x.redo.push(cur.clone())
            } else {
                x.undo.push(cur.clone())
            }
        }
        v
    });
    let Some(mut prev) = prev else {
        crate::toast(
            app,
            if back {
                "Отменять нечего."
            } else {
                "Повторять нечего."
            },
            false,
        );
        return;
    };
    prev["updated"] = cur["updated"].clone();
    st(|x| {
        x.sel_notes.clear();
        x.sel_clips.clear();
        x.automation = None;
    });
    install_edit(&mut PIECE.lock().unwrap()["piece"], &cur, prev);
    push_engine();
    show(app);
    save(app, &client());
}

fn ensure_mode(app: &AppWindow, song: bool) {
    if st(|x| x.song_mode) != song {
        act(app, "mode", i32::from(song), 0, 0.0, "");
    }
}

fn remove_notes(p: &mut Value, pid: i64, ch: usize, selected: &[usize]) {
    if let Some(pt) = pj::pattern_mut(p, pid) {
        let mut i = 0;
        pj::arr(pt, "notes").retain(|note| {
            let remove = note["track"].as_u64() == Some(ch as u64) && selected.contains(&i);
            i += 1;
            !remove
        });
    }
}

fn pick_vst(app: &AppWindow, ch: Option<usize>) {
    let snapshot = piece();
    let weak = slint::ComponentHandle::as_weak(app);
    show(app);
    std::thread::spawn(move || {
        let mut items = browser::vst_names();
        if items.is_empty()
            && let Ok(data) = client().post("/api/music", json!({"action": "vst_catalog"}))
        {
            items = data["plugins"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(|x| x.as_str().map(str::to_owned))
                .collect();
        }
        let _ = weak.upgrade_in_event_loop(move |app| {
            if !app.get_music_piece().open || !same_piece(&snapshot, &piece()) { return; }
            if items.is_empty() {
                crate::toast(&app, "VST3 не найдены. Положи их в $ELY_HOME/music/vst или подключи папку кнопкой + на вкладке «Плагины».", true);
            } else {
                open_menu(&app, Menu::Vst(ch), items);
            }
        });
    });
}

pub(super) fn same_piece(a: &Value, b: &Value) -> bool {
    match (a.as_object(), b.as_object()) {
        (Some(a), Some(b)) => {
            let fields = |v: &serde_json::Map<String, Value>| {
                v.len() - usize::from(v.contains_key("updated"))
            };
            fields(a) == fields(b) && a.iter().all(|(k, v)| k == "updated" || b.get(k) == Some(v))
        }
        _ => a == b,
    }
}

fn bounce_vst(app: &AppWindow, snapshot: Value, ch: usize) {
    let weak = slint::ComponentHandle::as_weak(app);
    crate::toast(app, "Рендерю VST3 в клип плейлиста…", false);
    std::thread::spawn(move || {
        let result =
            client().render_music(json!({"action": "vst_bounce", "piece": snapshot, "track": ch}));
        let _ = weak.upgrade_in_event_loop(move |app| {
            if !app.get_music_piece().open || !same_piece(&snapshot, &piece()) {
                crate::toast(&app, "Проект изменился во время рендера. WAV остался в библиотеке сэмплов.", true);
                return;
            }
            let result = match result {
                Ok(result) => result,
                Err(e) => return crate::toast(&app, &e, true),
            };
            let (Some(path), Some(beats)) = (result["path"].as_str(), result["beats"].as_f64()) else {
                return crate::toast(&app, "Сервер не вернул аудиоклип VST3.", true);
            };
            change(&app, |p| {
                let t = &p["tracks"][ch];
                let name = format!("{} · VST3", txt(&t["name"]));
                let insert = t["insert"].as_u64().unwrap_or(0);
                let gain = t["volume"].as_f64().unwrap_or(0.8);
                let pan = t["pan"].as_f64().unwrap_or(0.0);
                let clips = pj::arr(p, "clips");
                let lane = clips.iter().filter_map(|c| c["lane"].as_u64()).max().map_or(0, |n| n + 1);
                let found = clips.iter_mut().find(|c| c["vst_bounce"].as_str() == Some(&name));
                let mut clip = json!({"path": path, "beats": beats, "start": 0, "lane": lane, "name": name,
                    "vst_bounce": name, "insert": insert, "gain": gain, "pan": pan});
                if let Some(old) = found {
                    clip["lane"] = old["lane"].clone();
                    *old = clip;
                } else {
                    clips.push(clip);
                }
                p["tracks"][ch]["mute"] = json!(true);
            });
            crate::toast(&app, "Клип добавлен. Исходный MIDI-канал сохранён и заглушён.", false);
        });
    });
}

fn open_deliver(app: &AppWindow, span: Option<Span>, stems: bool) {
    export_win::open(app, span, stems);
}

pub fn export_act(app: &AppWindow, what: &str, a: i32) -> bool {
    export_win::act(app, what, a)
}

fn export_arrangement_midi(app: &AppWindow) {
    let p = PIECE.lock().unwrap()["piece"].clone();
    let name = txt(&p["title"]).replace('/', "-");
    let (sc, si) = st(|x| (x.solo_ch.clone(), x.solo_ins.clone()));
    let weak = slint::ComponentHandle::as_weak(app);
    std::thread::spawn(move || {
        let Some(path) = rfd::FileDialog::new()
            .set_title("MIDI аранжировки")
            .set_file_name(format!("{name}.mid"))
            .add_filter("MIDI", &["mid"])
            .save_file()
        else {
            return;
        };
        let pr = model::build(&p, &Mode::Song, &sc, &si);
        let names: Vec<String> = p["tracks"]
            .as_array()
            .into_iter()
            .flatten()
            .map(|t| txt(&t["name"]))
            .collect();
        let res = super::engine::export_midi(&pr, &path, &names);
        let shown = path.display().to_string();
        let _ = weak.upgrade_in_event_loop(move |app| match res {
            Ok(()) => crate::toast(&app, &format!("MIDI готов: {shown}"), false),
            Err(e) => crate::toast(&app, &format!("MIDI не записан: {e}"), true),
        });
    });
}

fn export_stems(app: &AppWindow, settings: super::deliver::Settings) {
    let delivery = settings.delivery();
    let said = format!("Пишу стемы: {}", export_win::summary(settings));
    let p = PIECE.lock().unwrap()["piece"].clone();
    let names = stem_names(&p);
    let (sc, si) = st(|x| (x.solo_ch.clone(), x.solo_ins.clone()));
    let weak = slint::ComponentHandle::as_weak(app);
    std::thread::spawn(move || {
        let Some(folder) = rfd::FileDialog::new()
            .set_title("Папка стемов")
            .pick_folder()
        else {
            return;
        };
        let _ = weak.upgrade_in_event_loop(move |app| crate::toast(&app, &said, false));
        let pr = std::sync::Arc::new(model::build(&p, &Mode::Song, &sc, &si));
        let end = settings.bounds(pr.length, None).1;
        let jobs: Vec<(usize, std::path::PathBuf)> = names
            .iter()
            .enumerate()
            .map(|(index, name)| {
                (
                    index,
                    folder.join(format!("{index:02} {name}.{}", delivery.fmt.ext())),
                )
            })
            .collect();
        let done = super::engine::export_stems(
            pr,
            &jobs,
            delivery,
            0.0,
            end,
            super::engine::stem_workers(),
        );
        let shown = folder.display().to_string();
        let _ = weak.upgrade_in_event_loop(move |app| match done {
            Err(e) => crate::toast(&app, &format!("Стемы не дописаны: {e}"), true),
            Ok(written) => crate::toast(&app, &format!("Стемов: {written}. Папка {shown}"), false),
        });
    });
}

fn stem_names(p: &Value) -> Vec<String> {
    let mut names = vec!["Мастер".to_string()];
    for (i, insert) in p["mixer"]["inserts"]
        .as_array()
        .into_iter()
        .flatten()
        .enumerate()
    {
        let name = txt(&insert["name"]);
        let name = if name.is_empty() {
            format!("Вставка {}", i + 1)
        } else {
            name
        };
        names.push(
            name.chars()
                .map(|c| {
                    if c.is_alphanumeric() || c == ' ' || c == '-' || c == '_' {
                        c
                    } else {
                        '_'
                    }
                })
                .take(40)
                .collect(),
        );
    }
    names
}

fn export(app: &AppWindow, span: Option<Span>, settings: super::deliver::Settings) {
    let delivery = settings.delivery();
    let said = format!("Свожу: {}", export_win::summary(settings));
    let p = PIECE.lock().unwrap()["piece"].clone();
    let name = txt(&p["title"]).replace('/', "-");
    let ext = delivery.fmt.ext();
    let (title, filename) = if span.is_some() {
        (
            "Свести выделенный фрагмент".to_string(),
            format!("{name} — фрагмент.{ext}"),
        )
    } else {
        (
            format!("Свести в {}", delivery.fmt.title()),
            format!("{name}.{ext}"),
        )
    };
    let (sc, si) = st(|x| (x.solo_ch.clone(), x.solo_ins.clone()));
    let weak = slint::ComponentHandle::as_weak(app);
    std::thread::spawn(move || {
        let Some(path) = rfd::FileDialog::new()
            .set_title(title)
            .set_file_name(filename)
            .add_filter(delivery.fmt.title(), &[ext])
            .save_file()
        else {
            return;
        };
        let path = if path.extension().is_some_and(|e| e == ext) {
            path
        } else {
            path.with_extension(ext)
        };
        let _ = weak.upgrade_in_event_loop(move |app| crate::toast(&app, &said, false));
        let pr = std::sync::Arc::new(model::build(&p, &Mode::Song, &sc, &si));
        let (start, end) = settings.bounds(pr.length, span.map(|s| (s.start, s.end)));
        let res = super::engine::export_delivery(pr, &path, delivery, start, end);
        let shown = path.display().to_string();
        let report = res
            .as_ref()
            .ok()
            .and_then(|_| super::export_report::report(&path))
            .map(|r| r.text());
        let _ = weak.upgrade_in_event_loop(move |app| match res {
            Ok(()) => crate::toast(
                &app,
                &match report {
                    Some(r) => format!("Готово: {shown}\n{r}"),
                    None => format!("Готово: {shown}"),
                },
                false,
            ),
            Err(e) => crate::toast(&app, &format!("Файл не записан: {e}"), true),
        });
    });
}


pub fn knob(app: &AppWindow, id: &str, v: f32, fin: bool) {
    st(|x| x.last_knob = id.to_string());
    let parts: Vec<&str> = id.split(':').collect();
    let n = |i: usize| {
        parts
            .get(i)
            .and_then(|x| x.parse::<usize>().ok())
            .unwrap_or(0)
    };
    let v64 = v as f64;
    if st(|x| x.before.is_none()) {
        let b = PIECE.lock().unwrap()["piece"].clone();
        st(|x| x.before = Some(b));
    }
    let mut live_ch: Option<usize> = None;
    let mut live_ins: Option<usize> = None;
    let mut live_faust: Option<usize> = None;
    let mut rebuild = false;
    let mut fit_job: Option<(usize, f32)> = None;
    {
        let mut g = PIECE.lock().unwrap();
        let p = &mut g["piece"];
        match (parts.first().copied(), parts.get(2).copied()) {
            (Some("ch"), Some("vol")) => {
                p["tracks"][n(1)]["volume"] = json!(v64.clamp(0.0, 1.0));
                live_ch = Some(n(1));
            }
            (Some("ch"), Some("pan")) => {
                p["tracks"][n(1)]["pan"] = json!(v64.clamp(-1.0, 1.0));
                live_ch = Some(n(1));
            }
            (Some("chins"), _) => {
                let max = pj::n_inserts(p) as f64;
                p["tracks"][n(1)]["insert"] = json!(v64.round().clamp(0.0, max) as i64);
                rebuild = true;
            }
            (Some("ins"), Some("vol")) => {
                if let Some(x) = pj::insert_mut(p, n(1)) {
                    x["vol"] = json!(v64.clamp(0.0, 1.25));
                }
                live_ins = Some(n(1));
            }
            (Some("ins"), Some("pan")) => {
                if let Some(x) = pj::insert_mut(p, n(1)) {
                    x["pan"] = json!(v64.clamp(-1.0, 1.0));
                }
                live_ins = Some(n(1));
            }
            (Some("send"), _) => {
                pj::set_send(p, n(1), n(2), Some(v64));
                live_ins = Some(n(1));
            }
            (Some("pfx"), _) => {
                let path = format!("{}:{}:{}:{}", n(1), n(2), n(3), n(4));
                if let Some((chain, Some(i))) = patch_slot(p, &path)
                    && let Some(e) = chain.get_mut(i)
                {
                    if parts.get(5) == Some(&"mix") {
                        e["mix"] = json!(v64.clamp(0.0, 1.0));
                    } else if let Some(kind) = model::fx_kind(&txt(&e["type"]))
                        && let Some(sp) = fx_params(kind).get(n(6))
                    {
                        if !e["p"].is_object() {
                            e["p"] = json!({});
                        }
                        e["p"][sp.key] = json!(v64.clamp(sp.min as f64, sp.max as f64));
                    }
                }
                live_ins = Some(n(1));
            }
            (Some("mac"), _) => {
                super::fx_rack::set_value(p, n(1), n(2), v64);
                live_ins = Some(n(1));
            }
            (Some("fx"), _) => {
                let (k, slot) = (n(1), n(2));
                if let Some(f) = pj::insert_mut(p, k).and_then(|x| x["fx"].get_mut(slot)) {
                    if parts.get(3) == Some(&"mix") {
                        f["mix"] = json!(v64.clamp(0.0, 1.0));
                    } else if let Some(kind) = model::fx_kind(&txt(&f["type"]))
                        && let Some(sp) = fx_params(kind).get(n(4))
                    {
                        if !f["p"].is_object() {
                            f["p"] = json!({});
                        }
                        f["p"][sp.key] = json!(v64.clamp(sp.min as f64, sp.max as f64));
                        if fin
                            && k == 0
                            && kind == model::FxKind::Master
                            && sp.key == "target"
                            && v < -0.5
                        {
                            fit_job = Some((slot, v));
                        }
                    }
                }
                live_ins = Some(k);
            }
            (Some("loop"), Some(key)) => {
                let c = n(1);
                if p["clips"].get(c).is_some() {
                    match key {
                        "pitch" => p["clips"][c]["pitch"] = json!(v64.clamp(-24.0, 24.0)),
                        "speed" => p["clips"][c]["speed"] = json!(v64.clamp(0.25, 4.0)),
                        "gain" => p["clips"][c]["gain"] = json!(v64.clamp(0.0, 2.0)),
                        "fade_in" | "fade_out" => {
                            let len = clip_beats(p, &p["clips"][c]);
                            p["clips"][c][key] = json!(v64.clamp(0.0, len));
                        }
                        "in" => {
                            p["clips"][c]["loop_a"] = json!(v64.clamp(0.0, 1.0));
                            p["clips"][c]["loop"] = json!(true);
                        }
                        "out" => {
                            p["clips"][c]["loop_b"] = json!(v64.clamp(0.0, 1.0));
                            p["clips"][c]["loop"] = json!(true);
                        }
                        _ => {}
                    }
                    rebuild = true;
                }
            }
            (Some("swing"), _) => {
                if !p["rack"].is_object() {
                    p["rack"] = json!({});
                }
                p["rack"]["swing"] = json!(v64.clamp(0.0, 1.0));
                rebuild = true;
            }
            (Some("smp"), Some(key)) => {
                let t = &mut p["tracks"][n(1)];
                if !t["sampler"].is_object() {
                    t["sampler"] = json!({});
                }
                t["sampler"][key] = json!(v64);
                rebuild = true;
            }
            (Some("ely"), Some(key)) => {
                let t = &mut p["tracks"][n(1)];
                let specs = faust::specs(&txt(&t["ely"]["id"]));
                if let Some(sp) = specs
                    .iter()
                    .chain(faust::effect_specs())
                    .find(|sp| sp.key == key && !sp.hidden)
                {
                    let v = if sp.step > 0.0 {
                        (v / sp.step).round() * sp.step
                    } else {
                        v
                    };
                    t["ely"]["params"][key] = json!(v.clamp(sp.min, sp.max));
                    t["ely"]["preset"] = json!("");
                    live_faust = Some(n(1));
                }
            }
            (Some("vst3"), Some(id)) => {
                let t = &mut p["tracks"][n(1)];
                if !t["vst"]["p3"].is_object() {
                    t["vst"]["p3"] = json!({});
                }
                t["vst"]["p3"][id] = json!(v64.clamp(0.0, 1.0));
                if let Ok(id) = id.parse::<u32>() {
                    send(Cmd::VstParams(n(1), vec![(id, v64.clamp(0.0, 1.0))]));
                }
            }
            (Some("syn"), Some(path)) => {
                let t = &mut p["tracks"][n(1)];
                if !t["patch"].is_object() {
                    t["patch"] = json!({});
                }
                match path.split_once('.') {
                    Some((a, b)) => {
                        if !t["patch"][a].is_object() {
                            t["patch"][a] = json!({});
                        }
                        t["patch"][a][b] = json!(if b == "unison" || b == "semi" {
                            v64.round()
                        } else {
                            v64
                        });
                        if (a == "osc2" || a == "sub") && b == "level" {
                            t["patch"][a]["on"] = json!(v64 > 0.001);
                        }
                    }
                    None => t["patch"][path] = json!(v64),
                }
                rebuild = true;
            }
            _ => {}
        }
    }
    let p = PIECE.lock().unwrap()["piece"].clone();
    if let Some(i) = live_ch {
        let t = &p["tracks"][i];
        let solo = st(|x| x.solo_ch.get(i).copied().unwrap_or(false));
        send(Cmd::Chan(
            i,
            t["volume"].as_f64().unwrap_or(0.78) as f32,
            t["pan"].as_f64().unwrap_or(0.0) as f32,
            t["mute"].as_bool() == Some(true),
            solo,
        ));
    }
    if let Some(k) = live_ins {
        send(Cmd::Insert(k, ins_def(&p, k)));
    }
    if let Some(i) = live_faust {
        send(Cmd::FaustParams(i, model::faust_params(&p["tracks"][i])));
    }
    if fin {
        if rebuild {
            push_engine();
        }
        let before = st(|x| x.before.take()).unwrap_or(Value::Null);
        if before != p {
            st(|x| {
                x.undo.push(before);
                x.redo.clear();
            });
            save(app, &client());
        }
        show(app);
    }
    if let Some((slot, target)) = fit_job {
        fit_master_target(app, slot, target);
    }
}

fn fit_master_target(app: &AppWindow, slot: usize, target: f32) {
    crate::toast(
        app,
        &format!("Подгоняю громкость к {target:.0} LUFS — рендерю песню…").replace('-', "−"),
        false,
    );
    let p = piece();
    let weak = slint::ComponentHandle::as_weak(app);
    std::thread::spawn(move || {
        let res = super::mastering::fit_target(&p, slot, target);
        let _ = weak.upgrade_in_event_loop(move |app| match res {
            Ok((q, note)) => {
                let loud = q["mixer"]["master"]["fx"][slot]["p"]["loud"].clone();
                let vol = q["mixer"]["master"]["vol"].clone();
                change(&app, |w| {
                    w["mixer"]["master"]["fx"][slot]["p"]["loud"] = loud;
                    w["mixer"]["master"]["vol"] = vol;
                });
                crate::toast(&app, &format!("Громкость подогнана: {note}"), false);
            }
            Err(e) => crate::toast(&app, &format!("Не подогнала громкость: {e}"), true),
        });
    });
}


fn begin(p: &Value) -> Value {
    st(|x| {
        if x.before.is_none() {
            x.before = Some(PIECE.lock().unwrap()["piece"].clone());
        }
        x.work.get_or_insert_with(|| p.clone()).clone()
    })
}

fn set_work(app: &AppWindow, w: Value) {
    st(|x| x.work = Some(w));
    show(app);
}

fn finish(app: &AppWindow) {
    let (before, work) = st(|x| (x.before.take(), x.work.take()));
    st(|x| x.drag = None);
    match (before, work) {
        (Some(b), Some(w)) => commit(app, b, w),
        _ => show(app),
    }
}

fn open_automation(app: &AppWindow, clip: usize) {
    st(|x| {
        x.automation = Some(clip);
        x.sample_edit = None;
        x.settings = None;
        x.sel_clips = vec![clip];
    });
    show(app);
    app.invoke_daw_show_window(s("set"));
}

enum LoopAct {
    Toggle,
    Fit,
    Chop,
}

fn loop_act(app: &AppWindow, p: &Value, act: LoopAct) {
    let Some(i) = st(|x| x.sample_edit) else {
        return;
    };
    let path = txt(&p["clips"].get(i).unwrap_or(&Value::Null)["path"]);
    if path.is_empty() {
        return;
    }
    let Some(sample) = model::sample(&path) else {
        crate::toast(app, "Файл лупа не открывается.", true);
        return;
    };
    match act {
        LoopAct::Toggle => change(app, |q| {
            let on = q["clips"][i]["loop"].as_bool() == Some(true);
            q["clips"][i]["loop"] = json!(!on);
            if q["clips"][i]["loop_b"].is_null() {
                q["clips"][i]["loop_a"] = json!(0.0);
                q["clips"][i]["loop_b"] = json!(1.0);
            }
        }),
        LoopAct::Fit => {
            let heard = super::stretch::detect_bpm(&sample.l, sample.sr);
            let bpm = if heard > 0.0 {
                heard
            } else {
                super::stretch::bpm_in_name(&path)
            };
            if bpm < 40.0 {
                crate::toast(app, "В файле не слышно темпа.", false);
                return;
            }
            let secs = sample.l.len() as f64 / sample.sr.max(1) as f64;
            let tempo = p["tempo"].as_f64().unwrap_or(120.0);
            let (speed, beats) = super::stretch::fit_to_tempo(secs, bpm, tempo, beats_per_bar(p));
            change(app, |q| {
                q["clips"][i]["speed"] = json!(speed);
                q["clips"][i]["beats"] = json!(beats);
                q["clips"][i]["src_bpm"] = json!((bpm * 10.0).round() / 10.0);
            });
        }
        LoopAct::Chop => {
            let marks = super::stretch::detect_slices(&sample.l, sample.sr);
            if marks.len() < 2 {
                crate::toast(app, "Ударов не слышно — резать нечего.", false);
                return;
            }
            let tempo = p["tempo"].as_f64().unwrap_or(120.0);
            let file_beats = sample.l.len() as f64 / sample.sr.max(1) as f64 * tempo / 60.0;
            change(app, |q| {
                let clip = q["clips"][i].clone();
                let start0 = clip["start"].as_f64().unwrap_or(0.0);
                let mut edges: Vec<f64> = marks.iter().map(|m| *m as f64).collect();
                if edges.last().copied().unwrap_or(1.0) < 0.99 {
                    edges.push(1.0);
                }
                let mut pieces = Vec::new();
                let mut cursor = start0;
                for pair in edges.windows(2) {
                    let beats = ((pair[1] - pair[0]) * file_beats).max(0.0625);
                    let mut piece = clip.clone();
                    piece["start"] = json!(cursor);
                    piece["offset"] = json!(pair[0] * file_beats);
                    piece["beats"] = json!(beats);
                    piece["speed"] = json!(1.0);
                    piece["pitch"] = json!(0.0);
                    piece["loop"] = json!(false);
                    piece["name"] = json!(format!("Срез {}", pieces.len() + 1));
                    pieces.push(piece);
                    cursor += beats;
                }
                let clips = pj::arr(q, "clips");
                clips.remove(i);
                clips.extend(pieces);
            });
            st(|x| x.sample_edit = None);
        }
    }
}

fn edison(app: &AppWindow, p: &Value, clip: usize, op: super::edison::Op) {
    let c = &p["clips"][clip];
    let path = txt(&c["path"]);
    let Some(sample) = model::sample(&path) else {
        return crate::toast(app, "Файл клипа не открывается.", true);
    };
    let (a, b) = (
        c["loop_a"].as_f64().unwrap_or(0.0),
        c["loop_b"].as_f64().unwrap_or(0.0),
    );
    let (a, b) = if (b - a).abs() < 1e-6 || (a <= 0.0 && b >= 1.0) {
        (0.0, 0.0)
    } else {
        (a, b)
    };
    if matches!(op, super::edison::Op::Denoise | super::edison::Op::Cut) && a == b {
        return crate::toast(
            app,
            "Сначала отметь кусок на волне: для шумоподавления — кусок с одним шумом.",
            false,
        );
    }
    let mut audio = super::edison::Audio {
        l: sample.l.clone(),
        r: sample.r.clone(),
    };
    let ratio = audio.apply(op, a, b);
    let stem = std::path::Path::new(&path)
        .file_stem()
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_else(|| "клип".into());
    match super::edison::save(&audio, sample.sr, &stem) {
        Ok(rel) => change(app, |q| {
            let c = &mut q["clips"][clip];
            c["path"] = json!(rel);
            if (ratio - 1.0).abs() > 1e-9 {
                if let Some(beats) = c["beats"].as_f64() {
                    c["beats"] = json!(beats * ratio);
                }
                c["loop_a"] = json!(0.0);
                c["loop_b"] = json!(1.0);
            }
        }),
        Err(e) => crate::toast(app, &format!("Правка не записана: {e}"), true),
    }
}

fn loop_region(app: &AppWindow, p: &Value, kind: &str, x: f64) {
    let Some(i) = st(|s| s.sample_edit) else {
        return;
    };
    if p["clips"].get(i).and_then(|c| c.get("path")).is_none() {
        return;
    }
    let x = x.clamp(0.0, 1.0);
    match kind {
        "down" => {
            begin(p);
            st(|s| s.drag = Some(Drag::Loop { clip: i, x0: x }));
        }
        "move" => {
            let Some(Drag::Loop { clip, x0 }) = st(|s| s.drag.clone()) else {
                return;
            };
            if p["clips"].get(clip).is_none() {
                return;
            }
            let a = x0.min(x);
            let b = x0.max(x).max(a + 0.01).min(1.0);
            let mut w = begin(p);
            w["clips"][clip]["loop"] = json!(true);
            w["clips"][clip]["loop_a"] = json!(a);
            w["clips"][clip]["loop_b"] = json!(b);
            set_work(app, w);
        }
        "up" if matches!(st(|s| s.drag.clone()), Some(Drag::Loop { .. })) => finish(app),
        _ => {}
    }
}

fn open_sample(app: &AppWindow, clip: usize) {
    st(|x| {
        x.sample_edit = Some(clip);
        x.automation = None;
        x.settings = None;
        x.sel_clips = vec![clip];
    });
    show(app);
    app.invoke_daw_show_window(s("set"));
}

fn file_room(p: &Value, clip: &Value) -> f64 {
    let tempo = p["tempo"].as_f64().unwrap_or(120.0).max(20.0);
    let speed = clip["speed"].as_f64().unwrap_or(1.0).max(0.25);
    let offset = clip["offset"].as_f64().unwrap_or(0.0).max(0.0);
    let Some(path) = clip["path"].as_str().filter(|path| !path.is_empty()) else {
        return 1.0e6;
    };
    let Some(sample) = model::sample(path) else {
        return 1.0e6;
    };
    if sample.sr == 0 || sample.l.is_empty() {
        return 1.0e6;
    }
    let file_beats = sample.l.len() as f64 / sample.sr as f64 * tempo / 60.0;
    ((file_beats - offset) / speed).max(0.25)
}

const CLIP_GAIN: f64 = 0.78;

fn place_clip(p: &mut Value, src: &Source, start: f64, lane: i64) -> Option<usize> {
    let mut c = match src {
        Source::Pattern(id) => json!({ "pattern": id }),
        Source::Audio(path) if !path.is_empty() => json!({ "path": path, "gain": CLIP_GAIN }),
        Source::Auto(i) => {
            let mut c = p["clips"].get(*i)?.clone();
            c.as_object_mut()?.remove("mute");
            c
        }
        Source::Clip(c)
            if c.get("path")
                .is_some_and(|v| v.as_str().is_some_and(|s| !s.is_empty())) =>
        {
            (**c).clone()
        }
        _ => return None,
    };
    c["start"] = json!(start.max(0.0));
    c["lane"] = json!(lane.max(0));
    let v = pj::arr(p, "clips");
    v.push(c);
    Some(v.len() - 1)
}

#[cfg(test)]
mod tests {
    #[test]
    fn piano_edit_keeps_acknowledgement_that_arrived_during_drag() {
        use serde_json::json;
        let before = json!({"id":"score", "created":1, "updated":2, "notes":[1]});
        let mut live = before.clone();
        let mut drag = before.clone();
        drag["notes"] = json!([1, 2]);
        live["updated"] = json!(3);
        super::install_edit(&mut live, &before, drag);
        assert_eq!(live["updated"], 3);
        assert_eq!(live["notes"], json!([1, 2]));
    }

    #[test]
    fn piano_edit_ack_between_pointer_snapshot_and_drag_start() {
        use serde_json::json;
        let mut edit = json!({"id":"score", "created":1, "updated":2, "notes":[1]});
        let mut live = edit.clone();
        live["updated"] = json!(3);
        let drag_start = live.clone();
        edit["notes"] = json!([1, 2]);
        super::install_edit(&mut live, &drag_start, edit);
        assert_eq!(live["updated"], 3);
    }

    #[test]
    fn piano_edit_does_not_adopt_an_unrelated_revision() {
        use serde_json::json;
        let base = json!({"id":"score", "created":1, "updated":2, "notes":[1]});
        for key in ["created", "notes", "id"] {
            let mut live = base.clone();
            live[key] = json!(7);
            live["updated"] = json!(9);
            let mut draft = base.clone();
            draft["notes"] = json!([2]);
            super::install_edit(&mut live, &base, draft);
            assert_eq!(live["updated"], 2);
        }
    }

    #[test]
    fn take_is_pulled_back_by_round_trip_latency() {
        assert_eq!(
            super::latency_trim(48_000, 10.666_667, 256, 48_000),
            512 + 256
        );
        assert_eq!(
            super::latency_trim(48_000, 10.0, 256, 1000),
            0,
            "огрызок не режем"
        );
        assert_eq!(
            super::latency_trim(48_000, 0.0, 0, 48_000),
            0,
            "звук не открыт — сдвига нет"
        );
    }

    use super::*;

    #[test]
    fn any_knob_maps_to_an_automation_target() {
        let p = json!({"tracks": [{"name": "Бас", "volume": 0.5, "pan": -1.0}],
            "mixer": {"master": {}, "inserts": [{"vol": 0.4, "fx": [{"type": "filter", "p": {"cutoff": 2000.0}, "mix": 0.3}]}]}});
        let (t, v, _) = auto_target(&p, "ch:0:vol").unwrap();
        assert_eq!((t.as_str(), v), ("ch:0:vol", 0.5));
        assert_eq!(auto_target(&p, "ch:0:pan").unwrap().1, 0.0);
        assert_eq!(auto_target(&p, "ins:1:vol").unwrap().0, "ins:1:vol");
        assert_eq!(auto_target(&p, "fx:1:0:mix").unwrap().0, "ins:1:fx:0:mix");
        let (t, v, label) = auto_target(&p, "fx:1:0:p:1").unwrap();
        assert_eq!(t, "ins:1:fx:0:p:1");
        assert!(v > 0.0 && v < 1.0 && label.contains("Срез"), "{v} {label}");
        assert!(model::Target::parse(&t).is_some());
        assert!(auto_target(&p, "swing").is_none());
    }

    #[test]
    fn analyzer_draws_a_peak_where_the_tone_is() {
        let x: Vec<f32> = (0..4096)
            .map(|i| (i as f32 * 1000.0 / 48_000.0 * std::f32::consts::TAU).sin() * 0.5)
            .collect();
        let (spec, wave) = scope_paths(&x);
        let pts: Vec<(f32, f32)> = spec
            .split(['M', 'L'])
            .filter_map(|p| {
                let mut it = p.split_whitespace().map(|v| v.parse::<f32>().ok());
                Some((it.next()??, it.next()??))
            })
            .collect();
        let top = pts.iter().min_by(|a, b| a.1.total_cmp(&b.1)).unwrap();
        assert!((top.0 - 170.0).abs() < 12.0, "пик на {top:?}");
        assert!(!wave.is_empty());
        assert_eq!(scope_paths(&[0.0; 10]), (String::new(), String::new()));
    }

    #[test]
    fn windows_stick_to_neighbours_and_edges() {
        let rack = crate::DWin {
            id: "rack".into(),
            on: true,
            x: 0.0,
            y: 0.0,
            w: 0.3,
            h: 0.6,
        };
        let r = snap_win(
            "pl",
            (0.308, 0.004),
            (0.5, 0.5),
            (1000.0, 800.0),
            std::slice::from_ref(&rack),
        );
        assert!(
            (r.x - 0.3).abs() < 1e-6 && r.y.abs() < 1e-6,
            "{} {}",
            r.x,
            r.y
        );
        let r = snap_win(
            "pl",
            (0.4, 0.2),
            (0.3, 0.3),
            (1000.0, 800.0),
            std::slice::from_ref(&rack),
        );
        assert!((r.x - 0.4).abs() < 1e-6);
        let r = snap_win(
            "rack",
            (0.005, 0.3),
            (0.3, 0.3),
            (1000.0, 800.0),
            std::slice::from_ref(&rack),
        );
        assert!(r.x.abs() < 1e-6, "к краю зоны");
        let r = snap_win(
            "size:pl",
            (0.3, 0.0),
            (0.695, 0.5),
            (1000.0, 800.0),
            &[rack],
        );
        assert!((r.w - 0.7).abs() < 1e-6, "{}", r.w);
    }

    #[test]
    fn place_clip_kinds() {
        let mut p = json!({ "meter": [4, 4], "clips": [{ "auto": { "target": "ins:1:vol", "points": [[0, 0.5]] }, "start": 0, "lane": 3, "mute": true }] });
        assert_eq!(place_clip(&mut p, &Source::Pattern(2), 4.0, 1), Some(1));
        assert_eq!(
            place_clip(&mut p, &Source::Audio(String::new()), 4.0, 1),
            None,
            "пустой сэмпл не ставим"
        );
        let i = place_clip(&mut p, &Source::Auto(0), 8.0, 5).unwrap();
        assert!(
            p["clips"][i].get("mute").is_none(),
            "копия автоматизации — не заглушена"
        );
        assert_eq!(p["clips"][i]["lane"], json!(5));
    }

    #[test]
    fn a_tuned_clip_is_painted_with_its_settings() {
        let tuned = json!({ "path": "Импорт/5.wav", "gain": 0.5, "speed": 0.92, "pitch": -2.0, "beats": 7.5,
            "offset": 1.25, "fade_in": 0.1, "warps": [0.5, 1.0], "start": 16.0, "lane": 4, "mute": true });
        let mut p = json!({ "meter": [4, 4], "clips": [tuned.clone()] });
        let src = clip_template(&p["clips"][0]);
        let i = place_clip(&mut p, &src, 32.0, 6).unwrap();
        let c = &p["clips"][i];
        for key in [
            "path", "gain", "speed", "pitch", "beats", "offset", "fade_in", "warps",
        ] {
            assert_eq!(c[key], tuned[key], "{key} потерян");
        }
        assert_eq!(
            (c["start"].clone(), c["lane"].clone()),
            (json!(32.0), json!(6))
        );
        assert!(c.get("mute").is_none(), "копия не заглушена");
    }
}
