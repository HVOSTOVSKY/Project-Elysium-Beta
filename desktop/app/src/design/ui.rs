
use std::cell::RefCell;
use std::path::PathBuf;
use std::time::Duration;

use kurbo::Shape as _;
use serde_json::{Value, json};
use slint::ComponentHandle;

use super::assets as files;
use super::brush::{self, Anchor, Brush};
use super::doc::{
    Align, Blend, Document, Effect, EffectKind, Kind, Node, Paint, PaintKind, Stroke,
};
use super::raster::{self, Mask, RBrush};
use super::save::{Next, Writes};
use super::{geom, render, shapes};
use crate::{
    AppWindow, DzBox, DzBrush, DzDoc, DzEdit, DzLayer, DzLive, DzPick, DzProps, DzRaster, DzShape,
    DzSwatch, model, s,
};
use resvg::tiny_skia::Pixmap;
use std::collections::HashMap;

#[derive(Clone)]
enum Drag {
    Move {
        x0: f32,
        y0: f32,
        orig: Vec<(String, f32, f32)>,
    },
    Resize {
        handle: u8,
        x0: f32,
        y0: f32,
        id: String,
        b: (f32, f32, f32, f32),
    },
    Rotate {
        id: String,
        cx: f32,
        cy: f32,
        a0: f32,
        r0: f32,
    },
    Create {
        x0: f32,
        y0: f32,
        id: String,
    },
    Marquee {
        x0: f32,
        y0: f32,
    },
    Pan {
        sx: f32,
        sy: f32,
        ox: f32,
        oy: f32,
    },
    Paint {
        id: String,
    },
    Erase,
    Pen,
    RPaint,
    Select {
        x0: f32,
        y0: f32,
        add: bool,
    },
    Lasso {
        add: bool,
    },
    Point {
        el: usize,
        which: usize,
    },
}

struct Live {
    id: String,
    pix: Pixmap,
    path: Vec<(f32, f32)>,
    last: (f32, f32),
    carry: f32,
    erase: bool,
    lock: bool,
    mask: Option<Mask>,
    color: (f32, f32, f32, f32),
    on_mask: bool,
    ox: f32,
    oy: f32,
}

struct Pen {
    id: String,
    pts: Vec<Anchor>,
    closed: bool,
}

struct Ed {
    doc: Option<Document>,
    page: usize,
    frame: usize,
    sel: Vec<String>,
    tool: char,
    shape: String,
    zoom: f32,
    ox: f32,
    oy: f32,
    view: (f32, f32),
    drag: Option<Drag>,
    undo: Vec<Document>,
    redo: Vec<Document>,
    before: Option<Document>,
    next: u64,
    writes: Writes,
    layer_error: Option<String>,
    session: u64,
    quit: bool,
    clip: Vec<Node>,
    brush: Brush,
    brush_op: f32,
    color: String,
    stroke_pts: Vec<(f32, f32)>,
    stroke_pr: Vec<Option<f32>>,
    pen: Option<Pen>,
    editing: Option<String>,
    guides: (Vec<f32>, Vec<f32>),
    pick: Option<String>,
    rbrush: RBrush,
    live: Option<Live>,
    selection: Option<Mask>,
    sel_img: Option<slint::Image>,
    sel_box: Option<(f32, f32, f32, f32, bool)>,
    lasso: Vec<(f32, f32)>,
    sel_mode: char,
    tol: u8,
    pix: HashMap<String, (String, Pixmap)>,
    moves: u64,
    nodes: Option<String>,
    labels: Vec<String>,
    redo_labels: Vec<String>,
    hold: Option<char>,
    t: f32,
    timeline: bool,
    playing: bool,
    onion: bool,
    mask_edit: bool,
    view_at: (f32, f32),
    eliza_open: bool,
    eliza_busy: bool,
    eliza_log: Vec<(bool, String)>,
}

impl Default for Ed {
    fn default() -> Self {
        Ed {
            doc: None,
            page: 0,
            frame: 0,
            sel: Vec::new(),
            tool: 'v',
            shape: "rect".into(),
            zoom: 0.5,
            ox: 40.0,
            oy: 40.0,
            view: (1000.0, 700.0),
            drag: None,
            undo: Vec::new(),
            redo: Vec::new(),
            before: None,
            next: 1,
            writes: Writes::default(),
            layer_error: None,
            session: 0,
            quit: false,
            clip: Vec::new(),
            brush: Brush::default(),
            brush_op: 1.0,
            color: "#16121f".into(),
            stroke_pts: Vec::new(),
            stroke_pr: Vec::new(),
            pen: None,
            editing: None,
            guides: (Vec::new(), Vec::new()),
            pick: None,
            rbrush: RBrush::default(),
            live: None,
            selection: None,
            sel_img: None,
            sel_box: None,
            lasso: Vec::new(),
            sel_mode: 'r',
            tol: 32,
            pix: HashMap::new(),
            moves: 0,
            nodes: None,
            labels: Vec::new(),
            redo_labels: Vec::new(),
            hold: None,
            t: 0.0,
            timeline: false,
            playing: false,
            onion: false,
            mask_edit: false,
            view_at: (0.0, 0.0),
            eliza_open: false,
            eliza_busy: false,
            eliza_log: Vec::new(),
        }
    }
}

thread_local! {
    static ED: RefCell<Ed> = RefCell::new(Ed::default());
    static FONTS: RefCell<Vec<String>> = const { RefCell::new(Vec::new()) };
}

fn ed<R>(f: impl FnOnce(&mut Ed) -> R) -> R {
    ED.with_borrow_mut(f)
}

fn assets(doc: &Document) -> PathBuf {
    let home = crate::profile::root();
    home.join("design")
        .join("docs")
        .join(&doc.id)
        .join("assets")
}


fn find_mut<'a>(n: &'a mut Node, id: &str) -> Option<&'a mut Node> {
    if n.id == id {
        return Some(n);
    }
    n.children.iter_mut().find_map(|c| find_mut(c, id))
}

fn remove(n: &mut Node, id: &str) -> Option<Node> {
    if let Some(i) = n.children.iter().position(|c| c.id == id) {
        return Some(n.children.remove(i));
    }
    n.children.iter_mut().find_map(|c| remove(c, id))
}

fn frame_mut(e: &mut Ed) -> Option<&mut Node> {
    let (p, f) = (e.page, e.frame);
    e.doc.as_mut()?.pages.get_mut(p)?.frames.get_mut(f)
}

fn frame(e: &Ed) -> Option<&Node> {
    e.doc.as_ref()?.frame(e.page, e.frame)
}

fn top_mut<'a>(e: &'a mut Ed, id: &str) -> Option<&'a mut Node> {
    frame_mut(e)?.children.iter_mut().find(|c| c.id == id)
}

pub(crate) fn bounds(n: &Node) -> geom::Rect {
    if n.rot.abs() < 1e-3 {
        return (n.x, n.y, n.w, n.h);
    }
    let (s, c) = n.rot.to_radians().sin_cos();
    let (cx, cy) = (n.x + n.w / 2.0, n.y + n.h / 2.0);
    let pts = [
        (-n.w / 2.0, -n.h / 2.0),
        (n.w / 2.0, -n.h / 2.0),
        (n.w / 2.0, n.h / 2.0),
        (-n.w / 2.0, n.h / 2.0),
    ];
    let (mut x0, mut y0, mut x1, mut y1) = (f32::MAX, f32::MAX, f32::MIN, f32::MIN);
    for (px, py) in pts {
        let (x, y) = (cx + px * c - py * s, cy + px * s + py * c);
        (x0, y0, x1, y1) = (x0.min(x), y0.min(y), x1.max(x), y1.max(y));
    }
    (x0, y0, x1 - x0, y1 - y0)
}

fn local(c: &Node, x: f32, y: f32) -> (f32, f32) {
    let (cx, cy) = (c.x + c.w / 2.0, c.y + c.h / 2.0);
    let (s, k) = (-c.rot.to_radians()).sin_cos();
    let (dx, dy) = (x - cx, y - cy);
    (dx * k - dy * s + c.w / 2.0, dx * s + dy * k + c.h / 2.0)
}

pub(crate) fn hit(frame: &Node, x: f32, y: f32) -> Option<String> {
    frame
        .children
        .iter()
        .rev()
        .filter(|c| c.visible && !c.locked)
        .find(|c| {
            let (lx, ly) = local(c, x, y);
            let inside = (-2.0..=c.w + 2.0).contains(&lx) && (-2.0..=c.h + 2.0).contains(&ly);
            if !inside || c.kind != Kind::Path || !c.strokes.is_empty() {
                return inside;
            }
            kurbo::BezPath::from_svg(&brush::fit_path(&c.path, c.vw, c.vh, c.w, c.h))
                .map(|p| p.winding(kurbo::Point::new(lx as f64, ly as f64)) != 0)
                .unwrap_or(inside)
        })
        .map(|c| c.id.clone())
}

fn new_id(e: &mut Ed) -> String {
    e.next += 1;
    format!("n{}", e.next)
}

fn give_ids(n: &mut Node, next: &mut u64) {
    if n.id.is_empty() {
        *next += 1;
        n.id = format!("n{next}");
    }
    for c in &mut n.children {
        give_ids(c, next);
    }
}


fn begin(e: &mut Ed) {
    if e.before.is_none() {
        e.before = e.doc.clone();
    }
}

fn commit(e: &mut Ed) -> bool {
    let Some(mut before) = e.before.take() else {
        return false;
    };
    if let Some(doc) = &e.doc {
        before.updated = doc.updated;
    }
    if let Some(d) = e.doc.as_mut() {
        super::components::sync(Some(&before), d);
    }
    let (pg, fi, t) = (e.page, e.frame, e.t);
    if let (Some(f), Some(bf)) = (
        e.doc
            .as_mut()
            .and_then(|d| d.pages.get_mut(pg))
            .and_then(|p| p.frames.get_mut(fi)),
        before.pages.get(pg).and_then(|p| p.frames.get(fi)),
    ) && f.dur > 0.0
    {
        super::anim::auto_key(f, bf, t);
    }
    if Some(&before) == e.doc.as_ref() {
        return false;
    }
    let label = e
        .doc
        .as_ref()
        .map(|d| super::history::describe(&before, d))
        .unwrap_or_default();
    e.undo.push(before);
    e.labels.push(label);
    if e.undo.len() > 200 {
        e.undo.remove(0);
        e.labels.remove(0);
    }
    e.redo.clear();
    e.redo_labels.clear();
    e.writes.changed();
    true
}

thread_local! {
    static PLAY: slint::Timer = slint::Timer::default();
}

fn stop_play() {
    PLAY.with(|t| t.stop());
}

fn play(app: &AppWindow) {
    let on = ed(|e| {
        e.playing = !e.playing;
        e.playing
    });
    if !on {
        stop_play();
        show(app);
        return;
    }
    let fps = ed(|e| frame(e).map_or(24, |f| if f.fps == 0 { 24 } else { f.fps }));
    let weak = app.as_weak();
    PLAY.with(|t| {
        t.start(
            slint::TimerMode::Repeated,
            std::time::Duration::from_secs_f32(1.0 / fps as f32),
            move || {
                let Some(app) = weak.upgrade() else { return };
                let go = ed(|e| {
                    let Some(dur) = frame(e).map(|f| f.dur).filter(|d| *d > 0.0) else {
                        return false;
                    };
                    let fps = frame(e).map_or(24, |f| f.fps.max(1));
                    e.t += 1.0 / fps as f32;
                    if e.t > dur + 1e-4 {
                        e.t = 0.0;
                    }
                    let t = e.t;
                    if let Some(f) = frame_mut(e) {
                        super::anim::apply(f, t);
                    }
                    e.playing
                });
                if !go {
                    stop_play();
                    ed(|e| e.playing = false);
                }
                show(&app);
            },
        )
    });
    show(app);
}

fn eliza_fonts() -> Vec<String> {
    const LIKED: [&str; 30] = [
        "Onest",
        "Manrope",
        "Inter",
        "Montserrat",
        "Roboto",
        "Open Sans",
        "PT Sans",
        "PT Serif",
        "Playfair Display",
        "Lora",
        "Merriweather",
        "Rubik",
        "Unbounded",
        "Russo One",
        "Tenor Sans",
        "Comfortaa",
        "Raleway",
        "Oswald",
        "Nunito",
        "Fira Sans",
        "IBM Plex Sans",
        "Exo 2",
        "Jost",
        "Golos Text",
        "Literata",
        "Cormorant Garamond",
        "Caveat",
        "Lobster",
        "Ubuntu",
        "Noto Serif",
    ];
    let have = FONTS.with_borrow(|f| f.clone());
    let out: Vec<String> = LIKED
        .iter()
        .filter(|n| have.iter().any(|h| h == *n))
        .map(|n| n.to_string())
        .collect();
    if out.is_empty() {
        vec!["Onest".into()]
    } else {
        out
    }
}

fn eliza_say(app: &AppWindow, me: bool, text: String) {
    ed(|e| {
        e.eliza_log.push((me, text));
        let n = e.eliza_log.len();
        if n > 40 {
            e.eliza_log.drain(..n - 40);
        }
    });
    show(app);
}

#[derive(Clone, Copy, PartialEq, Debug)]
struct Target {
    session: u64,
    page: usize,
    frame: usize,
    generation: u64,
}

impl Target {
    fn current(e: &Ed) -> Self {
        Self {
            session: e.session,
            page: e.page,
            frame: e.frame,
            generation: e.writes.generation,
        }
    }

    fn accepts(self, e: &Ed) -> bool {
        e.doc.is_some() && !e.writes.closing && e.before.is_none() && self == Self::current(e)
    }

    fn finish_assist(self, app: &AppWindow) -> bool {
        let (same, valid) = ed(|e| {
            let same = self.session == e.session;
            if same {
                e.eliza_busy = false;
            }
            (same, self.accepts(e))
        });
        if same && !valid {
            eliza_say(
                app,
                false,
                "Макет изменился за время ответа. Повтори запрос для текущего кадра.".into(),
            );
        }
        valid
    }
}

fn eliza_ask(app: &AppWindow, prompt: &str) {
    if prompt.is_empty() || ed(|e| e.eliza_busy) {
        return;
    }
    let Some(ctx) = ed(|e| {
        let doc = e.doc.as_ref()?;
        Some(super::assist::context(
            doc,
            frame(e)?,
            &e.sel,
            &eliza_fonts(),
        ))
    }) else {
        return crate::toast(app, "Открой документ — Элиза правит открытый кадр.", false);
    };
    eliza_say(app, true, prompt.to_string());
    let target = ed(|e| {
        e.eliza_busy = true;
        Target::current(e)
    });
    show(app);
    let prompt = prompt.to_string();
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let got = crate::daw::edit::client().post_slow(
            "/api/design/doc",
            json!({"action": "assist", "prompt": prompt, "context": ctx}),
        );
        let _ = weak.upgrade_in_event_loop(move |app| {
            if !target.finish_assist(&app) {
                return;
            }
            let v = match got {
                Ok(v) => v,
                Err(err) => return eliza_say(&app, false, format!("Не вышло: {err}")),
            };
            let ops: Vec<Value> = v["ops"].as_array().cloned().unwrap_or_default();
            let summary = v["summary"].as_str().unwrap_or("").to_string();
            let mut done = 0;
            change(&app, |e| {
                let Some(mut f) = frame_mut(e).map(std::mem::take) else {
                    return;
                };
                let got = super::assist::apply(&mut f, &ops, &mut |kind, x, y, w, h| {
                    make_shape(e, kind, x, y, w, h)
                });
                if let Some(slot) = frame_mut(e) {
                    *slot = f;
                }
                fit_texts(e, &got.texts);
                if !got.added.is_empty() {
                    e.sel = got.added.clone();
                }
                done = got.done;
            });
            if done > 0 {
                ed(|e| {
                    if let Some(l) = e.labels.last_mut() {
                        *l = format!("Элиза: {}", summary.chars().take(60).collect::<String>());
                    }
                });
            }
            let skipped =
                v["dropped"].as_u64().unwrap_or(0) as usize + ops.len().saturating_sub(done);
            let mut said = if summary.is_empty() {
                "Готово.".to_string()
            } else {
                summary
            };
            if done == 0 {
                said = format!("{said} (правок не вышло — переформулируй?)");
            } else if skipped > 0 {
                said = format!("{said} · пропущено правок: {skipped}");
            }
            eliza_say(&app, false, said);
        });
    });
}

fn eliza_look(app: &AppWindow) {
    if ed(|e| e.eliza_busy) {
        return;
    }
    let Some((doc, f, ctx)) = ed(|e| {
        let doc = e.doc.clone()?;
        let f = frame(e)?.clone();
        let ctx = super::assist::context(&doc, &f, &e.sel, &[]);
        Some((doc, f, ctx))
    }) else {
        return;
    };
    eliza_say(app, true, "Оцени макет".into());
    let target = ed(|e| {
        e.eliza_busy = true;
        Target::current(e)
    });
    show(app);
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let k = (1280.0 / f.w.max(f.h).max(1.0)).min(1.0);
        let image = render::render(&doc, &f, k, Some(&assets(&doc)))
            .ok()
            .and_then(|p| {
                let rgb: Vec<u8> = p
                    .pixels()
                    .iter()
                    .flat_map(|c| {
                        let c = c.demultiply();
                        let a = c.alpha() as u16;
                        [c.red(), c.green(), c.blue()]
                            .map(|v| ((v as u16 * a + 255 * (255 - a)) / 255) as u8)
                    })
                    .collect();
                let mut buf = Vec::new();
                image::codecs::jpeg::JpegEncoder::new_with_quality(&mut buf, 85)
                    .encode(&rgb, p.width(), p.height(), image::ExtendedColorType::Rgb8)
                    .ok()?;
                use base64::Engine;
                Some(base64::engine::general_purpose::STANDARD.encode(buf))
            })
            .unwrap_or_default();
        let got = crate::daw::edit::client().post_slow(
            "/api/design/doc",
            json!({"action": "look", "prompt": "", "context": ctx, "image": image}),
        );
        let _ = weak.upgrade_in_event_loop(move |app| {
            if !target.finish_assist(&app) {
                return;
            }
            match got {
                Ok(v) => {
                    let eyes = if v["saw"].as_bool() == Some(true) {
                        ""
                    } else {
                        " (смотрела по слоям — у модели сейчас нет зрения)"
                    };
                    eliza_say(
                        &app,
                        false,
                        format!("{}{eyes}", v["text"].as_str().unwrap_or("")),
                    );
                }
                Err(err) => eliza_say(&app, false, format!("Не вышло: {err}")),
            }
        });
    });
}

fn checker() -> slint::Image {
    thread_local! {
        static IMG: slint::Image = {
            let mut px = slint::SharedPixelBuffer::<slint::Rgba8Pixel>::new(16, 16);
            for (i, p) in px.make_mut_slice().iter_mut().enumerate() {
                let (x, y) = (i % 16, i / 16);
                let v = if (x / 8 + y / 8) % 2 == 0 { 0xff } else { 0xcc };
                *p = slint::Rgba8Pixel { r: v, g: v, b: v, a: 0xff };
            }
            slint::Image::from_rgba8(px)
        };
    }
    IMG.with(|i| i.clone())
}

fn step(e: &mut Ed, undo: bool) {
    let (from, to, lf, lt) = if undo {
        (&mut e.undo, &mut e.redo, &mut e.labels, &mut e.redo_labels)
    } else {
        (&mut e.redo, &mut e.undo, &mut e.redo_labels, &mut e.labels)
    };
    if let Some(mut d) = from.pop() {
        if let Some(cur) = &e.doc {
            d.updated = cur.updated;
        }
        if let Some(cur) = e.doc.replace(d) {
            to.push(cur);
            lt.push(lf.pop().unwrap_or_default());
        }
        e.writes.changed();
    }
}

fn change(app: &AppWindow, f: impl FnOnce(&mut Ed)) {
    let saved = ed(|e| {
        begin(e);
        f(e);
        if let Some(fr) = frame_mut(e) {
            layout_all(fr);
        }
        commit(e)
    });
    show(app);
    if saved {
        schedule_save(app);
    }
}

fn make_shape(e: &mut Ed, key: &str, x: f32, y: f32, w: f32, h: f32) -> Node {
    let id = new_id(e);
    let color = e.color.clone();
    let mut n = Node {
        id,
        ..Node::new(Kind::Rect, x, y, w, h)
    };
    match key {
        "rect" => n.kind = Kind::Rect,
        "rounded" => {
            n.kind = Kind::Rect;
            n.radius = 24.0;
        }
        "ellipse" => n.kind = Kind::Ellipse,
        "line" | "arrowline" => {
            n.kind = Kind::Line;
            n.strokes.push(Stroke {
                paint: Paint::solid(&color),
                width: 4.0,
                dash: Vec::new(),
                round: true,
            });
        }
        "polygon" => {
            n.kind = Kind::Polygon;
            n.sides = 6;
        }
        "star" => {
            n.kind = Kind::Polygon;
            n.sides = 5;
            n.star = 0.45;
        }
        "frame" => {
            n.kind = Kind::Frame;
            n.fills.push(Paint::solid("#ffffff"));
        }
        "text" => {
            n.kind = Kind::Text;
            n.text = "Текст".into();
            n.size = 48.0;
            n.font = "Onest".into();
            n.fills.push(Paint::solid("ink"));
        }
        other => {
            if let Some((_, d, evenodd)) = shapes::get(other) {
                n.kind = Kind::Path;
                n.path = d.into();
                (n.vw, n.vh, n.evenodd) = (100.0, 100.0, evenodd);
            }
        }
    }
    if !matches!(n.kind, Kind::Line | Kind::Frame | Kind::Text) {
        n.fills.push(Paint::solid(&color));
    }
    n.name = shape_name(key, n.kind).into();
    n
}

fn shape_name(key: &str, kind: Kind) -> &'static str {
    match key {
        "rounded" => "Скруглённый прямоугольник",
        "star" => "Звезда",
        "polygon" => "Многоугольник",
        _ => shapes::get(key)
            .map(|s| s.0)
            .unwrap_or_else(|| kind_name(kind)),
    }
}

pub(crate) fn kind_name(k: Kind) -> &'static str {
    match k {
        Kind::Frame => "Кадр",
        Kind::Group => "Группа",
        Kind::Rect => "Прямоугольник",
        Kind::Ellipse => "Эллипс",
        Kind::Line => "Линия",
        Kind::Polygon => "Многоугольник",
        Kind::Path => "Контур",
        Kind::Text => "Текст",
        Kind::Image => "Картинка",
    }
}

fn kind_icon(k: Kind) -> &'static str {
    match k {
        Kind::Frame => "M7 3v18M17 3v18M3 7h18M3 17h18",
        Kind::Group => "M4 6h7l2 2h7v11H4z",
        Kind::Rect => "M4 6h16v12H4z",
        Kind::Ellipse => "M5 12a7 7 0 1 0 14 0a7 7 0 1 0 -14 0",
        Kind::Line => "M5 19L19 5",
        Kind::Polygon => "M12 3l2.6 5.6 6.1.7-4.5 4.2 1.2 6L12 16.6 6.6 19.5l1.2-6L3.3 9.3l6.1-.7z",
        Kind::Path => "M4 18c4-10 8 4 16-12",
        Kind::Text => "M5 6V4h14v2M12 4v16M9 20h6",
        Kind::Image => "M4 5h16v14H4zM4 16l5-5 4 4 3-3 4 4M15 9h.01",
    }
}

pub const BLENDS: [(&str, &str); 16] = [
    ("normal", "Обычный"),
    ("multiply", "Умножение"),
    ("screen", "Экран"),
    ("overlay", "Перекрытие"),
    ("darken", "Затемнение"),
    ("lighten", "Замена светлым"),
    ("color_dodge", "Осветление основы"),
    ("color_burn", "Затемнение основы"),
    ("hard_light", "Жёсткий свет"),
    ("soft_light", "Мягкий свет"),
    ("difference", "Разница"),
    ("exclusion", "Исключение"),
    ("hue", "Цветовой тон"),
    ("saturation", "Насыщенность"),
    ("color", "Цветность"),
    ("luminosity", "Яркость"),
];

fn blend_key(b: Blend) -> String {
    serde_json::to_value(b)
        .ok()
        .and_then(|v| v.as_str().map(str::to_string))
        .unwrap_or_else(|| "normal".into())
}


fn color_of(hex: &str) -> slint::Color {
    let h = hex.trim_start_matches('#');
    let v = |i: usize| u8::from_str_radix(h.get(i..i + 2).unwrap_or("00"), 16).unwrap_or(0);
    let a = if h.len() >= 8 { v(6) } else { 255 };
    if h.len() >= 6 {
        slint::Color::from_argb_u8(a, v(0), v(2), v(4))
    } else {
        slint::Color::from_rgb_u8(0, 0, 0)
    }
}

fn paint_hex(doc: &Document, p: Option<&Paint>) -> String {
    let Some(p) = p else { return String::new() };
    let c = if p.kind == PaintKind::Solid {
        p.color.as_str()
    } else {
        p.stops.first().map_or("", |s| s.1.as_str())
    };
    doc.color(c).to_string()
}

pub fn show(app: &AppWindow) {
    if let Some(msg) = ed(|e| e.layer_error.take()) {
        crate::toast(app, &format!("Слой не записан. {msg}"), true);
    }
    ed(|e| {
        app.set_dz_open(e.doc.is_some());
        app.set_dz_brush(DzBrush {
            size: e.brush.size,
            smooth: e.brush.smooth,
            taper: e.brush.taper,
            opacity: e.brush_op,
            color: s(&e.color),
            swatch: color_of(&e.color),
            pen: crate::pen::present(),
        });
        app.set_dz_tool(s(e.tool.to_string()));
        app.set_dz_shape(s(&e.shape));
        let Some(doc) = e.doc.as_ref() else { return };
        app.set_dz_title(s(&doc.title));
        app.set_dz_checker(checker());
        app.set_dz_eliza(crate::DzEliza {
            open: e.eliza_open,
            busy: e.eliza_busy,
        });
        app.set_dz_eliza_log(model(
            e.eliza_log
                .iter()
                .map(|(me, t)| crate::DzSay {
                    me: *me,
                    text: s(t),
                })
                .collect(),
        ));
        let mut hist = vec![crate::DzHist {
            label: s("Открытие документа"),
            k: -1,
            done: true,
            current: e.labels.is_empty(),
        }];
        let n = e.labels.len();
        hist.extend(e.labels.iter().enumerate().map(|(i, l)| crate::DzHist {
            label: s(l),
            k: i as i32,
            done: true,
            current: i + 1 == n,
        }));
        hist.extend(
            e.redo_labels
                .iter()
                .rev()
                .enumerate()
                .map(|(i, l)| crate::DzHist {
                    label: s(l),
                    k: (n + i) as i32,
                    done: false,
                    current: false,
                }),
        );
        app.set_dz_history(model(hist));
        app.set_dz_zoom(e.zoom);
        app.set_dz_ox(e.ox);
        app.set_dz_oy(e.oy);
        app.set_dz_save_status(s(if e.writes.failed {
            "Не сохранено"
        } else if e.writes.saving {
            "Сохраняю…"
        } else if e.writes.dirty {
            "Есть правки"
        } else {
            "Сохранено"
        }));
        app.set_dz_save_error(e.writes.failed);
        app.set_dz_pen(e.pen.is_some());
        app.set_dz_guides_x(model(e.guides.0.clone()));
        app.set_dz_guides_y(model(e.guides.1.clone()));
        let frames: Vec<slint::SharedString> = doc
            .pages
            .get(e.page)
            .map(|p| {
                p.frames
                    .iter()
                    .map(|f| {
                        s(if f.name.is_empty() {
                            "Кадр"
                        } else {
                            &f.name
                        })
                    })
                    .collect()
            })
            .unwrap_or_default();
        app.set_dz_frames(model(frames));
        app.set_dz_frame(e.frame as i32);
        app.set_dz_swatches(model(
            doc.colors
                .iter()
                .map(|(k, v)| DzSwatch {
                    name: s(k),
                    hex: s(v),
                    color: color_of(v),
                })
                .collect(),
        ));
        let Some(f) = doc.frame(e.page, e.frame) else {
            return;
        };
        app.set_dz_fw(f.w);
        app.set_dz_fh(f.h);
        let scale = e.zoom.min(4096.0 / f.w.max(f.h).max(1.0)).max(0.02);
        let dir = assets(doc);
        let hidden;
        let f = match e.live.as_ref() {
            Some(l) => {
                let mut g = f.clone();
                if let Some(n) = g
                    .children
                    .iter_mut()
                    .find(|c| c.id == l.id)
                    .filter(|_| !l.on_mask)
                {
                    n.visible = false;
                }
                hidden = g;
                &hidden
            }
            None => f,
        };
        app.set_dz_live(match e.live.as_ref() {
            Some(l) => {
                let ruby;
                let data: &[u8] = if l.on_mask {
                    ruby = l
                        .pix
                        .data()
                        .as_chunks::<4>()
                        .0
                        .iter()
                        .flat_map(|p| {
                            let k = 255 - p[3];
                            [
                                (k as u16 * 230 / 255) as u8,
                                0,
                                0,
                                (k as u16 * 140 / 255) as u8,
                            ]
                        })
                        .collect::<Vec<u8>>();
                    &ruby
                } else {
                    l.pix.data()
                };
                let buf = slint::SharedPixelBuffer::<slint::Rgba8Pixel>::clone_from_slice(
                    data,
                    l.pix.width(),
                    l.pix.height(),
                );
                DzLive {
                    on: true,
                    x: l.ox,
                    y: l.oy,
                    w: l.pix.width() as f32,
                    h: l.pix.height() as f32,
                    img: slint::Image::from_rgba8_premultiplied(buf),
                }
            }
            None => DzLive::default(),
        });
        app.set_dz_sel_img(e.sel_img.clone().unwrap_or_default());
        app.set_dz_has_sel(e.selection.is_some());
        app.set_dz_sel_draft(match e.sel_box {
            Some((a, b, c, d, ell)) => DzBox {
                x: a.min(c),
                y: b.min(d),
                w: (c - a).abs(),
                h: (d - b).abs(),
                rot: if ell { 1.0 } else { 0.0 },
            },
            None => DzBox::default(),
        });
        app.set_dz_lasso(s(if e.lasso.len() > 1 {
            let mut d = format!("M{} {}", e.lasso[0].0, e.lasso[0].1);
            for p in &e.lasso[1..] {
                d.push_str(&format!(" L{} {}", p.0, p.1));
            }
            d
        } else {
            String::new()
        }));
        app.set_dz_pts(model(
            e.nodes
                .as_ref()
                .and_then(|id| f.children.iter().find(|c| &c.id == id))
                .map(points)
                .unwrap_or_default(),
        ));
        let raster_sel = e
            .sel
            .first()
            .and_then(|id| f.children.iter().find(|c| &c.id == id))
            .filter(|n| n.raster);
        let mask_sel = e.mask_edit
            && e.sel
                .first()
                .and_then(|id| f.children.iter().find(|c| &c.id == id))
                .is_some_and(|n| !n.mask.is_empty());
        app.set_dz_raster(DzRaster {
            on: raster_sel.is_some() || mask_sel,
            on_mask: mask_sel,
            size: e.rbrush.size,
            hard: e.rbrush.hard,
            opacity: e.rbrush.opacity,
            spacing: e.rbrush.spacing,
            smooth: e.rbrush.smooth,
            tol: e.tol as f32,
            mode: s(e.sel_mode.to_string()),
            lock: raster_sel.is_some_and(|n| n.lock_alpha),
        });
        match render::render(doc, f, scale, Some(&dir)) {
            Ok(pix) => {
                let buf = slint::SharedPixelBuffer::<slint::Rgba8Pixel>::clone_from_slice(
                    pix.data(),
                    pix.width(),
                    pix.height(),
                );
                app.set_dz_canvas(slint::Image::from_rgba8_premultiplied(buf));
            }
            Err(err) => crate::toast(app, &err, true),
        }
        let times = super::anim::times(f);
        let sel_node = e
            .sel
            .first()
            .and_then(|id| f.children.iter().find(|c| &c.id == id));
        let img = |t: f32| {
            render::render(
                doc,
                &{
                    let mut g = super::anim::at(f, t);
                    g.fills.clear();
                    g
                },
                scale,
                Some(&dir),
            )
            .ok()
            .map(|p| {
                let buf = slint::SharedPixelBuffer::<slint::Rgba8Pixel>::clone_from_slice(
                    p.data(),
                    p.width(),
                    p.height(),
                );
                slint::Image::from_rgba8_premultiplied(buf)
            })
        };
        let ghost = e.onion && e.timeline && !e.playing && e.drag.is_none();
        let prev = times
            .iter()
            .rev()
            .find(|k| **k < e.t - 1e-3)
            .copied()
            .filter(|_| ghost)
            .and_then(img);
        let next = times
            .iter()
            .find(|k| **k > e.t + 1e-3)
            .copied()
            .filter(|_| ghost)
            .and_then(img);
        app.set_dz_anim(crate::DzAnim {
            on: e.timeline,
            t: e.t,
            dur: f.dur,
            fps: f.fps as i32,
            playing: e.playing,
            onion: e.onion,
            has_prev: prev.is_some(),
            has_next: next.is_some(),
            prev: prev.unwrap_or_default(),
            next: next.unwrap_or_default(),
            sel_keys: sel_node.is_some_and(|n| !n.keys.is_empty()),
            ease: s(sel_node
                .and_then(|n| n.keys.iter().rev().find(|k| k.t <= e.t + 1e-3))
                .map_or("", |k| k.ease.as_str())),
        });
        app.set_dz_keys(model(times));
        app.set_dz_sel_keys(model(
            sel_node
                .map(|n| n.keys.iter().map(|k| k.t).collect())
                .unwrap_or_default(),
        ));
        let mut layers = Vec::new();
        fn walk(n: &Node, depth: i32, sel: &[String], out: &mut Vec<DzLayer>) {
            let len = n.children.len();
            for (i, c) in n.children.iter().enumerate().rev() {
                out.push(DzLayer {
                    id: s(&c.id),
                    name: s(if c.name.is_empty() {
                        kind_name(c.kind)
                    } else {
                        &c.name
                    }),
                    icon: s(if c.component {
                        "M12 2l5 5-5 5-5-5zM12 12l5 5-5 5-5-5zM2 12l5-5 5 5-5 5zM12 12l5-5 5 5-5 5z"
                    } else if !c.instance.is_empty() {
                        "M12 3l9 9-9 9-9-9z"
                    } else {
                        kind_icon(c.kind)
                    }),
                    depth,
                    selected: sel.contains(&c.id),
                    visible: c.visible,
                    locked: c.locked,
                    index: if depth == 0 { (len - 1 - i) as i32 } else { -1 },
                });
                if matches!(c.kind, Kind::Group | Kind::Frame) && depth < 3 && c.instance.is_empty()
                {
                    walk(c, depth + 1, sel, out);
                }
            }
        }
        walk(f, 0, &e.sel, &mut layers);
        app.set_dz_layers(model(layers));
        let one = e.sel.len() == 1;
        let boxes: Vec<DzBox> = e
            .sel
            .iter()
            .filter_map(|id| f.children.iter().find(|c| &c.id == id))
            .map(|c| {
                if one {
                    DzBox {
                        x: c.x,
                        y: c.y,
                        w: c.w,
                        h: c.h,
                        rot: c.rot,
                    }
                } else {
                    let (x, y, w, h) = bounds(c);
                    DzBox {
                        x,
                        y,
                        w,
                        h,
                        rot: 0.0,
                    }
                }
            })
            .collect();
        app.set_dz_sel(model(boxes));
        let overs: Vec<crate::DzOver> = e
            .sel
            .first()
            .and_then(|id| f.children.iter().find(|c| &c.id == id))
            .filter(|n| !n.instance.is_empty() && e.sel.len() == 1)
            .map(|n| {
                let mut out = Vec::new();
                fn texts(n: &Node, pre: &str, out: &mut Vec<crate::DzOver>) {
                    if n.kind == Kind::Text {
                        let orig = n.id.strip_prefix(pre).unwrap_or(&n.id);
                        out.push(crate::DzOver {
                            id: s(orig),
                            name: s(if n.name.is_empty() {
                                "Текст"
                            } else {
                                &n.name
                            }),
                            text: s(&n.text),
                        });
                    }
                    for c in &n.children {
                        texts(c, pre, out);
                    }
                }
                let pre = format!("{}/", n.id);
                for c in &n.children {
                    texts(c, &pre, &mut out);
                }
                out
            })
            .unwrap_or_default();
        app.set_dz_overs(model(overs));
        let edit = e
            .editing
            .as_ref()
            .and_then(|id| f.children.iter().find(|c| &c.id == id));
        app.set_dz_edit(match edit {
            Some(n) => DzEdit {
                on: true,
                x: n.x,
                y: n.y,
                w: n.w.max(40.0),
                h: n.h,
                text: s(&n.text),
                size: if n.size > 0.0 { n.size } else { 16.0 },
                font: s(&n.font),
                color: color_of(&paint_hex(doc, n.fills.first())),
            },
            None => DzEdit::default(),
        });
        let p = e
            .sel
            .first()
            .and_then(|id| f.children.iter().find(|c| &c.id == id));
        app.set_dz_props(match p {
            Some(n) => {
                let fill = n.fills.first();
                let shadow = n.effects.iter().find(|x| x.kind == EffectKind::Shadow);
                DzProps {
                    has: true,
                    kind: s(kind_name(n.kind)),
                    name: s(&n.name),
                    x: n.x,
                    y: n.y,
                    w: n.w,
                    h: n.h,
                    rot: n.rot,
                    opacity: n.opacity,
                    radius: n.radius,
                    blend: s(blend_key(n.blend)),
                    blend_name: s(BLENDS
                        .iter()
                        .find(|b| b.0 == blend_key(n.blend))
                        .map_or("Обычный", |b| b.1)),
                    fill: s(paint_hex(doc, fill)),
                    fill_color: color_of(&paint_hex(doc, fill)),
                    has_fill: fill.is_some(),
                    fill_kind: fill.map_or(0, |p| match p.kind {
                        PaintKind::Solid => 0,
                        PaintKind::Linear => 1,
                        PaintKind::Radial => 2,
                    }),
                    fill2: s(fill
                        .and_then(|p| p.stops.get(1))
                        .map(|s| doc.color(&s.1).to_string())
                        .unwrap_or_default()),
                    fill2_color: color_of(
                        &fill
                            .and_then(|p| p.stops.get(1))
                            .map(|s| doc.color(&s.1).to_string())
                            .unwrap_or_default(),
                    ),
                    stroke: s(paint_hex(doc, n.strokes.first().map(|s| &s.paint))),
                    stroke_color: color_of(&paint_hex(doc, n.strokes.first().map(|s| &s.paint))),
                    stroke_w: n.strokes.first().map_or(0.0, |s| s.width),
                    round: n.strokes.first().is_some_and(|s| s.round),
                    dash: n.strokes.first().is_some_and(|s| !s.dash.is_empty()),
                    text: s(&n.text),
                    font: s(if n.font.is_empty() { "Onest" } else { &n.font }),
                    size: n.size,
                    weight: if n.weight == 0 { 400 } else { n.weight as i32 },
                    italic: n.italic,
                    line: if n.line > 0.0 { n.line } else { 1.25 },
                    tracking: n.tracking * 100.0,
                    align: match n.align {
                        Align::Left => 0,
                        Align::Center => 1,
                        Align::Right => 2,
                    },
                    shadow: shadow.is_some(),
                    sx: shadow.map_or(0.0, |x| x.x),
                    sy: shadow.map_or(12.0, |x| x.y),
                    sblur: shadow.map_or(32.0, |x| x.blur),
                    scolor: s(shadow.map_or("#00000055", |x| x.color.as_str())),
                    blur: n
                        .effects
                        .iter()
                        .find(|x| x.kind == EffectKind::Blur)
                        .map_or(0.0, |x| x.blur),
                    is_text: n.kind == Kind::Text,
                    is_shape: !matches!(n.kind, Kind::Text | Kind::Group | Kind::Image),
                    sides: n.sides as i32,
                    star: n.star,
                    is_poly: n.kind == Kind::Polygon,
                    count: e.sel.len() as i32,
                    raster: n.raster,
                    clip: n.clip,
                    lock_alpha: n.lock_alpha,
                    wrap: n.wrap,
                    container: matches!(n.kind, Kind::Frame | Kind::Group),
                    layout: s(&n.layout),
                    gap: n.gap,
                    pad: n.pad,
                    lalign: s(if n.lalign.is_empty() {
                        "start"
                    } else {
                        &n.lalign
                    }),
                    hug: n.hug,
                    boolean: s(&n.boolean),
                    brightness: n.adjust.brightness,
                    contrast: n.adjust.contrast,
                    saturation: n.adjust.saturation,
                    hue: n.adjust.hue,
                    sharpen: n.adjust.sharpen,
                    invert: n.adjust.invert,
                    component: n.component,
                    is_instance: !n.instance.is_empty(),
                    instances: if n.component {
                        super::components::count(doc, &n.id) as i32
                    } else {
                        0
                    },
                    overridden: !n.over.is_empty(),
                    has_mask: !n.mask.is_empty(),
                    mask_edit: e.mask_edit && !n.mask.is_empty(),
                }
            }
            None => DzProps {
                has: false,
                w: f.w,
                h: f.h,
                fill: s(paint_hex(doc, f.fills.first())),
                fill_color: color_of(&paint_hex(doc, f.fills.first())),
                has_fill: true,
                name: s(&f.name),
                ..DzProps::default()
            },
        });
    });
}


pub fn load_summary(app: &AppWindow) {
    fetch_docs(app, false);
}

pub fn load_list(app: &AppWindow) {
    fetch_docs(app, true);
}

fn fetch_docs(app: &AppWindow, thumbnails: bool) {
    app.set_dz_loading(true);
    app.set_dz_list_error(s(""));
    use std::sync::atomic::{AtomicU64, Ordering};
    static REQUEST: AtomicU64 = AtomicU64::new(0);
    let generation = REQUEST.fetch_add(1, Ordering::Relaxed).wrapping_add(1);
    let current = move || REQUEST.load(Ordering::Relaxed) == generation;
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let client = crate::daw::edit::client();
        let got = client.post("/api/design/doc", json!({"action": "list"}));
        if !current() {
            return;
        }
        let rows = match got.and_then(|v| {
            crate::daemon::project_rows(&v, "docs")?;
            Ok(std::sync::Arc::new(v))
        }) {
            Ok(rows) => rows,
            Err(error) => {
                let _ = weak.upgrade_in_event_loop(move |app| {
                    if current() {
                        app.set_dz_loading(false);
                        app.set_dz_list_error(s(error));
                    }
                });
                return;
            }
        };
        let rows2 = rows.clone();
        let _ = weak.upgrade_in_event_loop(move |app| {
            if !current() {
                return;
            }
            app.set_dz_loading(false);
            let docs: Vec<DzDoc> = rows2["docs"]
                .as_array()
                .into_iter()
                .flatten()
                .map(|d| DzDoc {
                    id: s(d["id"].as_str().unwrap_or("")),
                    title: s(d["title"].as_str().unwrap_or("")),
                    preset: s(d["preset"].as_str().unwrap_or("")),
                    frames: d["frames"].as_i64().unwrap_or(0) as i32,
                    size: s(""),
                    when: s(when(d["updated"].as_f64().unwrap_or(0.0))),
                    thumb: slint::Image::default(),
                })
                .collect();
            app.set_dz_docs(model(docs));
        });
        if !thumbnails {
            return;
        }
        for (i, d) in rows["docs"]
            .as_array()
            .into_iter()
            .flatten()
            .enumerate()
            .take(40)
        {
            if !current() {
                break;
            }
            let Ok(v) = client.post("/api/design/doc", json!({"action": "get", "id": d["id"]}))
            else {
                continue;
            };
            let Ok(doc) = serde_json::from_value::<Document>(v["doc"].clone()) else {
                continue;
            };
            if !files::valid_id(&doc.id) || Some(doc.id.as_str()) != d["id"].as_str() {
                continue;
            }
            let Some(f) = doc.frame(0, 0) else { continue };
            let k = (200.0 / f.w.max(1.0)).min(130.0 / f.h.max(1.0));
            let size = format!("{}×{}", f.w.round(), f.h.round());
            let Ok(pix) = render::render(&doc, f, k, Some(&assets(&doc))) else {
                continue;
            };
            let (w, h, data) = (pix.width(), pix.height(), pix.data().to_vec());
            let id = d["id"].as_str().unwrap_or("").to_string();
            let _ = weak.upgrade_in_event_loop(move |app| {
                use slint::Model;
                if !current() {
                    return;
                }
                let m = app.get_dz_docs();
                if let Some(mut row) = m.row_data(i).filter(|r| r.id == id) {
                    let buf = slint::SharedPixelBuffer::<slint::Rgba8Pixel>::clone_from_slice(
                        &data, w, h,
                    );
                    row.thumb = slint::Image::from_rgba8_premultiplied(buf);
                    row.size = s(size);
                    m.set_row_data(i, row);
                }
            });
        }
    });
    app.set_dz_shapes(model(shape_list()));
    load_fonts(app);
}

fn when(t: f64) -> String {
    let Some(at) = chrono::DateTime::from_timestamp(t as i64, 0) else {
        return String::new();
    };
    let at = at.with_timezone(&chrono::Local);
    if at.date_naive() == chrono::Local::now().date_naive() {
        at.format("сегодня %H:%M").to_string()
    } else {
        at.format("%d.%m %H:%M").to_string()
    }
}

fn post_doc(app: &AppWindow, body: Value, then: impl FnOnce(&AppWindow, Value) + Send + 'static) {
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let got = crate::daw::edit::client().post("/api/design/doc", body);
        let _ = weak.upgrade_in_event_loop(move |app| match got {
            Ok(v) if v.get("error").is_none() => then(&app, v),
            Ok(v) => crate::toast(&app, v["error"].as_str().unwrap_or("не вышло"), true),
            Err(e) => crate::toast(&app, &format!("Дизайн: демон не ответил ({e})"), true),
        });
    });
}

fn dimensions(src: &std::path::Path, svg: bool) -> Option<(u32, u32)> {
    if svg {
        let text = std::fs::read_to_string(src).ok()?;
        let tree = resvg::usvg::Tree::from_str(&text, &resvg::usvg::Options::default()).ok()?;
        Some((
            tree.size().width().round() as u32,
            tree.size().height().round() as u32,
        ))
    } else {
        image::image_dimensions(src).ok()
    }
}

fn open_file(app: &AppWindow) {
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let Some(src) = rfd::FileDialog::new()
            .set_title("Открыть в Ириде")
            .add_filter(
                "картинки и SVG",
                &["png", "jpg", "jpeg", "webp", "gif", "svg", "bmp"],
            )
            .pick_file()
        else {
            return;
        };
        let is_svg = src
            .extension()
            .and_then(|e| e.to_str())
            .is_some_and(|e| e.eq_ignore_ascii_case("svg"));
        let dims = dimensions(&src, is_svg);
        let Some((w, h)) = dims.filter(|d| d.0 > 0 && d.1 > 0) else {
            let _ = weak.upgrade_in_event_loop(|app| {
                crate::toast(&app, "Файл не прочитался как картинка.", true)
            });
            return;
        };
        let title = src
            .file_stem()
            .map(|n| n.to_string_lossy().to_string())
            .unwrap_or_else(|| "Картинка".into());
        let client = crate::daw::edit::client();
        let got = client.post("/api/design/doc", json!({"action": "new", "preset": "custom", "title": title, "w": w, "h": h, "bg": "transparent"}));
        let prepared = got.and_then(|v| {
            let doc: Document = serde_json::from_value(v["doc"].clone()).map_err(|_| {
                v["error"]
                    .as_str()
                    .unwrap_or("Не удалось создать документ")
                    .to_string()
            })?;
            if !files::valid_id(&doc.id) {
                return Err("Неверный номер документа".into());
            }
            let name = files::import(&assets(&doc), &src).map_err(|e| e.to_string())?;
            Ok((doc, name))
        });
        let (mut doc, name) = match prepared {
            Ok(pair) => pair,
            Err(msg) => {
                let _ = weak.upgrade_in_event_loop(move |app| crate::toast(&app, &msg, true));
                return;
            }
        };
        if let Some(f) = doc.pages.get_mut(0).and_then(|p| p.frames.get_mut(0)) {
            let pixels = !is_svg && !name.to_lowercase().ends_with(".gif");
            f.children.push(Node {
                id: "img1".into(),
                name: title.clone(),
                image: name,
                raster: pixels,
                ..Node::new(Kind::Image, 0.0, 0.0, w as f32, h as f32)
            });
        }
        let saved = post_save(doc.clone(), false);
        let _ = weak.upgrade_in_event_loop(move |app| {
            if let Ok(rev) = &saved {
                doc.updated = *rev;
            }
            let id = doc.id.clone();
            open_doc(&app, &serde_json::to_value(&doc).unwrap_or_default());
            if let Err(msg) = saved {
                ed(|e| {
                    if e.doc.as_ref().is_some_and(|d| d.id == id) {
                        e.writes.changed();
                        e.writes.failed = true;
                    }
                });
                show(&app);
                crate::toast(&app, &format!("Импорт не сохранён. {msg}"), true);
            }
            load_list(&app);
        });
    });
}

fn shape_list() -> Vec<DzShape> {
    let mut out = vec![
        DzShape {
            key: s("rect"),
            name: s("Прямоугольник"),
            d: s("M10 20h80v60H10z"),
        },
        DzShape {
            key: s("rounded"),
            name: s("Скруглённый"),
            d: s(
                "M28 20h44a18 18 0 0 1 18 18v24a18 18 0 0 1-18 18H28a18 18 0 0 1-18-18V38a18 18 0 0 1 18-18z",
            ),
        },
        DzShape {
            key: s("ellipse"),
            name: s("Эллипс"),
            d: s("M10 50a40 40 0 1 0 80 0a40 40 0 1 0 -80 0"),
        },
        DzShape {
            key: s("line"),
            name: s("Линия"),
            d: s("M10 90L90 10"),
        },
        DzShape {
            key: s("polygon"),
            name: s("Многоугольник"),
            d: s("M30 8h40l22 42-22 42H30L8 50z"),
        },
        DzShape {
            key: s("star"),
            name: s("Звезда"),
            d: s("M50 4l11 27 29 2-22 19 7 28-25-15-25 15 7-28-22-19 29-2z"),
        },
    ];
    out.extend(shapes::SHAPES.iter().map(|(k, n, d, _)| DzShape {
        key: s(k),
        name: s(n),
        d: s(d),
    }));
    out
}

fn load_fonts(app: &AppWindow) {
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let db = render::fonts();
        let mut fams: Vec<String> = db
            .faces()
            .filter_map(|f| f.families.first().map(|x| x.0.clone()))
            .collect();
        fams.sort_by_key(|f| f.to_lowercase());
        fams.dedup();
        let _ = weak.upgrade_in_event_loop(move |app| {
            app.set_dz_fonts(model(fams.iter().map(s).collect()));
            FONTS.with_borrow_mut(|f| *f = fams);
        });
    });
}

fn weights(family: &str) -> Vec<i32> {
    let db = render::fonts();
    let mut w: Vec<i32> = db
        .faces()
        .filter(|f| f.families.iter().any(|x| x.0 == family))
        .map(|f| f.weight.0 as i32)
        .collect();
    w.sort_unstable();
    w.dedup();
    if w.is_empty() { vec![400, 700] } else { w }
}

fn open_doc(app: &AppWindow, v: &Value) {
    if ed(|e| e.doc.is_some()) {
        return crate::toast(app, "Сначала закрой открытый документ.", false);
    }
    let Ok(mut doc) = serde_json::from_value::<Document>(v.clone()) else {
        return crate::toast(app, "Документ не прочитался.", true);
    };
    if !files::valid_id(&doc.id) {
        return crate::toast(app, "Неверный номер документа.", true);
    }
    let mut next = 0;
    for p in &mut doc.pages {
        for f in &mut p.frames {
            give_ids(f, &mut next);
        }
    }
    #[cfg(target_os = "linux")]
    crate::pen::start();
    ed(|e| {
        let keep = (
            e.brush,
            e.brush_op,
            e.color.clone(),
            e.view,
            e.eliza_open,
            std::mem::take(&mut e.eliza_log),
        );
        *e = Ed {
            session: e.session.wrapping_add(1),
            next: next + 1000,
            ..Ed::default()
        };
        (
            e.brush,
            e.brush_op,
            e.color,
            e.view,
            e.eliza_open,
            e.eliza_log,
        ) = keep;
        e.doc = Some(doc);
    });
    fit(app);
}

fn fit(app: &AppWindow) {
    ed(|e| {
        let Some((w, h)) = frame(e).map(|f| (f.w, f.h)) else {
            return;
        };
        let (vw, vh) = e.view;
        e.zoom = ((vw - 80.0) / w).min((vh - 80.0) / h).clamp(0.02, 8.0);
        e.ox = (vw - w * e.zoom) / 2.0;
        e.oy = (vh - h * e.zoom) / 2.0;
    });
    show(app);
}

fn schedule_save(app: &AppWindow) {
    let Some(ticket) = ed(|e| Some((e.doc.as_ref()?.id.clone(), e.session, e.writes.generation)))
    else {
        return;
    };
    let weak = app.as_weak();
    slint::Timer::single_shot(Duration::from_millis(600), move || {
        if let Some(app) = weak.upgrade()
            && ed(|e| {
                e.session == ticket.1
                    && e.writes.generation == ticket.2
                    && e.doc.as_ref().is_some_and(|d| d.id == ticket.0)
            })
        {
            save_with(&app, false);
        }
    });
}

fn post_save(doc: Document, manual: bool) -> Result<f64, String> {
    let client = crate::daw::edit::client();
    let title = doc.title.clone();
    super::save::write(
        doc,
        |body| {
            client
                .post("/api/design/doc", body)
                .map_err(|err| format!("демон не ответил ({err})"))
        },
        || {
            manual && rfd::MessageDialog::new()
            .set_level(rfd::MessageLevel::Warning)
            .set_title("Ирида · конфликт версий")
            .set_description(format!("«{title}» изменён в другом окне. Заменить ту версию текущим макетом? При отказе правки останутся в редакторе."))
            .set_buttons(rfd::MessageButtons::YesNo)
            .show() == rfd::MessageDialogResult::Yes
        },
    )
}

fn save_with(app: &AppWindow, manual: bool) {
    let Some((session, doc)) = ed(|e| {
        let doc = e.writes.start(e.doc.as_ref(), manual)?;
        Some((e.session, doc))
    }) else {
        return;
    };
    app.set_dz_save_status(s("Сохраняю…"));
    app.set_dz_save_error(false);
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let got = post_save(doc, manual);
        let _ = weak.upgrade_in_event_loop(move |app| {
            let next = ed(|e| {
                if session != e.session {
                    return None;
                }
                Some(e.writes.finish(e.doc.as_mut()?, got))
            });
            match next {
                None => return,
                Some(Next::Again) => return save_with(&app, false),
                Some(Next::Closed) => return close_saved(&app),
                Some(Next::Saved) => crate::toast(&app, "Сохранено.", false),
                Some(Next::Idle) => {}
                Some(Next::Failed(msg)) => {
                    if ed(|e| std::mem::take(&mut e.quit)) {
                        let _ = app.show();
                        app.window().set_minimized(false);
                    }
                    crate::toast(&app, &format!("Дизайн не сохранён. {msg}"), true);
                }
            }
            show(&app);
        });
    });
}

fn close_saved(app: &AppWindow) {
    stop_play();
    let quit = ed(|e| {
        e.doc = None;
        e.writes = Writes::default();
        e.session = e.session.wrapping_add(1);
        e.eliza_busy = false;
        e.undo.clear();
        e.redo.clear();
        e.pix.clear();
        std::mem::take(&mut e.quit)
    });
    if quit {
        let _ = slint::quit_event_loop();
    } else {
        show(app);
        load_list(app);
    }
}

fn request_close(app: &AppWindow, quit: bool) {
    finish_pen(app);
    let pending = ed(|e| {
        commit(e);
        e.quit |= quit;
        e.writes.closing = true;
        e.writes.dirty || e.writes.saving
    });
    if pending {
        save_with(app, false);
    } else {
        close_saved(app);
    }
}

pub fn quit(app: &AppWindow) {
    if ed(|e| e.doc.is_some()) {
        request_close(app, true);
    } else {
        let _ = slint::quit_event_loop();
    }
}

fn export(app: &AppWindow, how: &str) {
    let Some((doc, f, all)) = ed(|e| {
        let doc = e.doc.clone()?;
        let all = doc
            .pages
            .get(e.page)
            .map(|p| p.frames.clone())
            .unwrap_or_default();
        Some((doc, frame(e)?.clone(), all))
    }) else {
        return;
    };
    let how = how.to_string();
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let dir = assets(&doc);
        if matches!(how.as_str(), "gif" | "mp4" | "webm") {
            let name = format!(
                "{} — {}.{how}",
                doc.title,
                if f.name.is_empty() {
                    "анимация"
                } else {
                    &f.name
                }
            );
            let Some(path) = rfd::FileDialog::new()
                .set_title("Экспорт анимации")
                .set_file_name(&name)
                .save_file()
            else {
                return;
            };
            let scale = if how == "gif" {
                1.0
            } else {
                (3840.0 / f.w.max(f.h)).clamp(0.25, 2.0)
            };
            let msg = match super::export::video(&doc, &f, Some(&dir), &path, &how, scale) {
                Ok(()) => (format!("Сохранено: {}", path.display()), false),
                Err(e) => (format!("Экспорт анимации не удался: {e}"), true),
            };
            let _ = weak.upgrade_in_event_loop(move |app| crate::toast(&app, &msg.0, msg.1));
            return;
        }
        let ext = match how.as_str() {
            "svg" => "svg",
            "jpeg" => "jpg",
            "pdf" | "pdf-all" => "pdf",
            _ => "png",
        };
        let label = if how == "pdf-all" {
            "все кадры".to_string()
        } else if f.name.is_empty() {
            "кадр".into()
        } else {
            f.name.clone()
        };
        let name = format!("{} — {label}.{ext}", doc.title);
        let Some(path) = rfd::FileDialog::new()
            .set_title("Экспорт")
            .set_file_name(&name)
            .save_file()
        else {
            return;
        };
        let out: Result<Vec<u8>, String> = match how.as_str() {
            "svg" => Ok(render::to_svg(&doc, &f, Some(&dir)).into_bytes()),
            "pdf" => super::export::pdf(&doc, &[&f], Some(&dir)),
            "pdf-all" => super::export::pdf(&doc, &all.iter().collect::<Vec<_>>(), Some(&dir)),
            "jpeg" => render::render(&doc, &f, 2.0, Some(&dir)).and_then(|p| {
                let rgb: Vec<u8> = p
                    .pixels()
                    .iter()
                    .flat_map(|c| {
                        let c = c.demultiply();
                        [c.red(), c.green(), c.blue()]
                    })
                    .collect();
                let mut buf = Vec::new();
                image::codecs::jpeg::JpegEncoder::new_with_quality(&mut buf, 92)
                    .encode(&rgb, p.width(), p.height(), image::ExtendedColorType::Rgb8)
                    .map_err(|e| e.to_string())?;
                Ok(buf)
            }),
            "png2" => render::png(&doc, &f, 2.0, Some(&dir)),
            "png3" => render::png(&doc, &f, 3.0, Some(&dir)),
            _ => render::png(&doc, &f, 1.0, Some(&dir)),
        };
        let msg = match out.and_then(|b| std::fs::write(&path, b).map_err(|e| e.to_string())) {
            Ok(()) => (format!("Сохранено: {}", path.display()), false),
            Err(e) => (format!("Экспорт не удался: {e}"), true),
        };
        let _ = weak.upgrade_in_event_loop(move |app| crate::toast(&app, &msg.0, msg.1));
    });
}

fn import_image(app: &AppWindow, at: Option<(f32, f32)>) {
    import_source(app, None, at);
}

fn import_source(app: &AppWindow, path: Option<PathBuf>, at: Option<(f32, f32)>) {
    let Some((ticket, dir)) = ed(|e| Some((Target::current(e), assets(e.doc.as_ref()?)))) else {
        return crate::toast(app, "Сначала открой документ.", false);
    };
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let dropped = path.is_some();
        let Some(src) = path.or_else(|| {
            rfd::FileDialog::new()
                .set_title("Картинка")
                .add_filter("картинки", &["png", "jpg", "jpeg", "webp", "gif", "svg"])
                .pick_file()
        }) else {
            return;
        };
        let ext = src
            .extension()
            .and_then(|v| v.to_str())
            .unwrap_or("")
            .to_ascii_lowercase();
        let title = src
            .file_stem()
            .unwrap_or_default()
            .to_string_lossy()
            .into_owned();
        let dims = dimensions(&src, ext == "svg");
        let raster = dropped && matches!(ext.as_str(), "png" | "jpg" | "jpeg");
        let result = files::import(&dir, &src);
        let _ = weak.upgrade_in_event_loop(move |app| {
            if !ed(|e| {
                !e.writes.closing
                    && e.doc.is_some()
                    && e.session == ticket.session
                    && e.page == ticket.page
                    && e.frame == ticket.frame
            }) {
                return crate::toast(&app, "Кадр изменился. Повтори импорт.", false);
            }
            match result {
                Ok(name) => place_image(
                    &app,
                    &name,
                    &title,
                    dims.unwrap_or((800, 600)),
                    at,
                    if dropped { 1.0 } else { 0.6 },
                    raster,
                ),
                Err(err) => crate::toast(&app, &format!("Картинка не добавлена. {err}"), true),
            }
        });
    });
}

fn place_image(
    app: &AppWindow,
    file: &str,
    name: &str,
    (iw, ih): (u32, u32),
    at: Option<(f32, f32)>,
    fill: f32,
    raster: bool,
) {
    change(app, |e| {
        let Some((fw, fh)) = frame(e).map(|f| (f.w, f.h)) else {
            return;
        };
        let k = (fw * fill / iw.max(1) as f32)
            .min(fh * fill / ih.max(1) as f32)
            .min(1.0);
        let (w, h) = (
            (iw as f32 * k).round().max(1.0),
            (ih as f32 * k).round().max(1.0),
        );
        let (cx, cy) = at.unwrap_or((fw / 2.0, fh / 2.0));
        let id = new_id(e);
        let raster = raster && k >= 0.999;
        let n = Node {
            id: id.clone(),
            name: name.into(),
            image: file.into(),
            raster,
            ..Node::new(
                Kind::Image,
                (cx - w / 2.0).round(),
                (cy - h / 2.0).round(),
                w,
                h,
            )
        };
        if let Some(f) = frame_mut(e) {
            f.children.push(n);
        }
        e.sel = vec![id];
        e.tool = 'v';
    });
}

const IRIS_MIME: &str = "application/x-elysium-iris";
const IMAGE_MIMES: [&str; 3] = ["image/png", "image/webp", "image/jpeg"];
const TEXT_MIMES: [&str; 3] = ["text/plain;charset=utf-8", "UTF8_STRING", "text/plain"];

fn copy_system(app: &AppWindow) {
    let Some((doc, nodes)) = ed(|e| Some((e.doc.clone()?, e.clip.clone()))) else {
        return;
    };
    if nodes.is_empty() {
        return;
    }
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let mut items = vec![(
            IRIS_MIME.to_string(),
            serde_json::to_vec(&json!({"doc": doc.id, "nodes": nodes})).unwrap_or_default(),
        )];
        let mut f = Node {
            children: nodes,
            ..Node::new(Kind::Frame, 0.0, 0.0, 1.0, 1.0)
        };
        if let Some((x, y, w, h)) = super::canvas::content(&f, bounds) {
            super::canvas::crop(&mut f, x, y, w.max(1.0), h.max(1.0));
            if let Ok(png) = render::png(&doc, &f, 1.0, Some(&assets(&doc))) {
                items.push(("image/png".into(), png));
            }
        }
        if crate::clipboard::rich::store(items).is_err() {
            let _ = weak.upgrade_in_event_loop(|app| {
                crate::toast(
                    &app,
                    "Системный буфер недоступен — копия только внутри Ириды.",
                    false,
                )
            });
        }
    });
}

enum Pasted {
    Nodes(String, Vec<Node>),
    Prepared(String, (u32, u32), bool),
    Failed(String),
    Image(String, Vec<u8>),
    Files(Vec<PathBuf>),
    Text(String),
    Internal,
}

fn paste(app: &AppWindow) {
    let Some((target, dst)) = ed(|e| Some((Target::current(e), assets(e.doc.as_ref()?)))) else {
        return;
    };
    let weak = app.as_weak();
    std::thread::spawn(move || {
        use crate::clipboard::rich;
        let mut types=vec![IRIS_MIME];
        types.extend(IMAGE_MIMES);
        types.push("text/uri-list");
        types.extend(TEXT_MIMES);
        let got = rich::load(&types).ok().and_then(|(mime, bytes)| match mime.as_str() {
            IRIS_MIME => {
                let data: Value = serde_json::from_slice(&bytes).ok()?;
                Some(Pasted::Nodes(data["doc"].as_str()?.to_string(),
                    serde_json::from_value(data["nodes"].clone()).ok()?))
            }
            "text/uri-list" => Some(Pasted::Files(crate::clipboard::dnd::parse_uris(
                &String::from_utf8_lossy(&bytes)))),
            image if IMAGE_MIMES.contains(&image) => Some(Pasted::Image(mime, bytes)),
            text if TEXT_MIMES.contains(&text) => {
                let text=String::from_utf8_lossy(&bytes).trim().to_string();
                (!text.is_empty()).then_some(Pasted::Text(text))
            }
            _ => None,
        });
        let got = match got.unwrap_or(Pasted::Internal) {
            Pasted::Nodes(from, mut nodes) if files::valid_id(&from) => {
                let src = assets(&Document {
                    id: from.clone(),
                    ..Document::default()
                });
                match files::transfer(&src, &dst, &mut nodes) {
                    Ok(()) => Pasted::Nodes(from, nodes),
                    Err(error) => Pasted::Failed(error.to_string()),
                }
            }
            Pasted::Nodes(_, _) => Pasted::Failed("Неизвестный исходный документ".into()),
            Pasted::Image(mime, bytes) => {
                let ext = match mime.as_str() {
                    "image/jpeg" => "jpg",
                    "image/webp" => "webp",
                    _ => "png",
                };
                let dims = image::ImageReader::new(std::io::Cursor::new(&bytes))
                    .with_guessed_format()
                    .ok()
                    .and_then(|r| r.into_dimensions().ok());
                match dims {
                    Some(size) => match files::store(&dst, bytes.as_slice(), ext) {
                        Ok(name) => Pasted::Prepared(name, size, ext != "webp"),
                        Err(err) => Pasted::Failed(err.to_string()),
                    },
                    None => Pasted::Failed("Не удалось прочитать картинку из буфера".into()),
                }
            }
            item => item,
        };
        let _ = weak.upgrade_in_event_loop(move |app| {
            if !ed(|e| target.accepts(e)) {
                return crate::toast(&app, "Макет изменился. Повтори вставку.", false);
            }
            match got {
                Pasted::Nodes(_, nodes) => {
                    ed(|e| e.clip = nodes);
                    key(&app, "paste-internal");
                }
                Pasted::Prepared(name, size, raster) => {
                    place_image(&app, &name, "Вставка", size, None, 1.0, raster)
                }
                Pasted::Failed(msg) => crate::toast(&app, &msg, true),
                Pasted::Image(_, _) => crate::toast(&app, "Не удалось подготовить картинку.", true),
                Pasted::Files(files) => {
                    for f in files {
                        drop_file(&app, &f, None);
                    }
                }
                Pasted::Text(t) => change(&app, |e| {
                    let Some((fw, fh)) = frame(e).map(|f| (f.w, f.h)) else {
                        return;
                    };
                    let id = new_id(e);
                    let size = (fh / 14.0).clamp(16.0, 96.0).round();
                    let n = Node {
                        id: id.clone(),
                        name: "Текст".into(),
                        text: t.chars().take(4000).collect(),
                        size,
                        wrap: t.len() > 60,
                        ..Node::new(
                            Kind::Text,
                            (fw * 0.1).round(),
                            (fh * 0.4).round(),
                            (fw * 0.8).round(),
                            size * 1.4,
                        )
                    }
                    .with_fill(&e.color.clone());
                    if let Some(f) = frame_mut(e) {
                        f.children.push(n);
                    }
                    e.sel = vec![id.clone()];
                    fit_texts(e, &[id]);
                }),
                Pasted::Internal => key(&app, "paste-internal"),
            }
        });
    });
}

fn drop_file(app: &AppWindow, src: &std::path::Path, at: Option<(f32, f32)>) {
    let ext = src
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("")
        .to_lowercase();
    if !["png", "jpg", "jpeg", "webp", "gif", "svg"].contains(&ext.as_str()) {
        return crate::toast(
            app,
            &format!(
                "«{}» — не картинка: Ирида берёт PNG, JPEG, WebP, GIF, SVG.",
                src.file_name()
                    .map(|n| n.to_string_lossy().to_string())
                    .unwrap_or_default()
            ),
            false,
        );
    }
    import_source(app, Some(src.to_path_buf()), at);
}

pub fn drop_files(app: &AppWindow, path: &str, wx: f32, wy: f32) {
    let at = ed(|e| {
        let (ax, ay) = e.view_at;
        e.doc
            .as_ref()
            .map(|_| ((wx - ax - e.ox) / e.zoom, (wy - ay - e.oy) / e.zoom))
    });
    drop_file(app, std::path::Path::new(path), at);
}


pub fn act(app: &AppWindow, what: &str, arg: &str, v: f32) {
    match what {
        "list" => load_list(app),
        "new" => {
            let weak = app.as_weak();
            let preset = arg.to_string();
            std::thread::spawn(move || {
                let got = crate::daw::edit::client().post(
                    "/api/design/doc",
                    json!({"action": "new", "preset": preset, "title": ""}),
                );
                let _ = weak.upgrade_in_event_loop(move |app| match got {
                    Ok(v) if v["doc"].is_object() => {
                        open_doc(&app, &v["doc"]);
                        load_list(&app);
                    }
                    Ok(v) => {
                        crate::toast(&app, v["error"].as_str().unwrap_or("не создалось"), true)
                    }
                    Err(e) => crate::toast(&app, &e, true),
                });
            });
        }
        "open" => {
            let weak = app.as_weak();
            let id = arg.to_string();
            std::thread::spawn(move || {
                let got = crate::daw::edit::client()
                    .post("/api/design/doc", json!({"action": "get", "id": id}));
                let _ = weak.upgrade_in_event_loop(move |app| match got {
                    Ok(v) if v["doc"].is_object() => open_doc(&app, &v["doc"]),
                    Ok(v) => {
                        crate::toast(&app, v["error"].as_str().unwrap_or("не открылось"), true)
                    }
                    Err(e) => crate::toast(&app, &e, true),
                });
            });
        }
        "new-custom" => {
            let f: Vec<&str> = arg.split('|').collect();
            let num = |i: usize| {
                f.get(i)
                    .and_then(|x| x.trim().replace(',', ".").parse::<f32>().ok())
                    .unwrap_or(0.0)
            };
            let body = json!({"action": "new", "preset": "custom", "title": f.first().copied().unwrap_or(""), "w": num(1), "h": num(2),
                "bg": f.get(3).copied().unwrap_or("#ffffff")});
            post_doc(app, body, |app, v| {
                open_doc(app, &v["doc"]);
                load_list(app);
            });
        }
        "open-file" => open_file(app),
        "doc-rename" => {
            let (id, title) = arg.split_once('|').unwrap_or((arg, ""));
            post_doc(
                app,
                json!({"action": "rename", "id": id, "title": title}),
                |app, v| {
                    ed(|e| {
                        if let Some(d) = e
                            .doc
                            .as_mut()
                            .filter(|d| Some(d.id.as_str()) == v["id"].as_str())
                        {
                            d.updated = v["updated"].as_f64().unwrap_or(d.updated);
                            d.title = v["title"].as_str().unwrap_or(&d.title).to_string();
                        }
                    });
                    load_list(app);
                },
            );
        }
        "doc-copy" => post_doc(app, json!({"action": "copy", "id": arg}), |app, _| {
            load_list(app)
        }),
        "doc-delete" => post_doc(app, json!({"action": "delete", "id": arg}), |app, _| {
            crate::toast(app, "Документ в корзине дизайна этого профиля.", false);
            load_list(app);
        }),
        "title" => {
            let t = arg.trim().to_string();
            if !t.is_empty() {
                change(app, |e| {
                    if let Some(d) = e.doc.as_mut() {
                        d.title = t;
                    }
                });
            }
        }
        "save" => {
            finish_pen(app);
            save_with(app, true);
        }
        "close" => request_close(app, false),
        "view-at" => {
            let mut p = arg.split('|').filter_map(|x| x.parse::<f32>().ok());
            if let (Some(x), Some(y)) = (p.next(), p.next()) {
                ed(|e| e.view_at = (x, y));
            }
        }
        "view" => {
            let first = ed(|e| {
                let first = e.view == (1000.0, 700.0);
                e.view = (v, arg.parse().unwrap_or(700.0));
                first
            });
            if first {
                fit(app)
            }
        }
        "tool" => {
            finish_pen(app);
            ed(|e| {
                let t = arg.chars().next().unwrap_or('v');
                match t {
                    'r' => {
                        e.tool = 's';
                        e.shape = "rect".into();
                    }
                    'o' => {
                        e.tool = 's';
                        e.shape = "ellipse".into();
                    }
                    'l' => {
                        e.tool = 's';
                        e.shape = "line".into();
                    }
                    _ => e.tool = t,
                }
                e.editing = None;
            });
            if arg == "i" {
                ed(|e| e.tool = 'k');
            }
            show(app);
        }
        "shape" => {
            ed(|e| {
                e.shape = arg.into();
                e.tool = 's';
            });
            show(app);
        }
        "fit" => fit(app),
        "pan" => {
            let (dx, dy) = pair(arg);
            ed(|e| {
                e.ox += dx;
                e.oy += dy;
            });
            show(app);
        }
        "zoom" => {
            let (ax, ay) = pair(arg);
            ed(|e| {
                let z = (e.zoom * v).clamp(0.02, 16.0);
                e.ox = ax - (ax - e.ox) * z / e.zoom;
                e.oy = ay - (ay - e.oy) * z / e.zoom;
                e.zoom = z;
            });
            show(app);
        }
        "zoom-to" => {
            ed(|e| {
                let (ax, ay) = (e.view.0 / 2.0, e.view.1 / 2.0);
                let z = v.clamp(0.02, 16.0);
                e.ox = ax - (ax - e.ox) * z / e.zoom;
                e.oy = ay - (ay - e.oy) * z / e.zoom;
                e.zoom = z;
            });
            show(app);
        }
        "frame" => {
            ed(|e| {
                e.frame = (v as usize).min(frame_count(e).saturating_sub(1));
                e.sel.clear();
            });
            fit(app);
        }
        "add-frame" => {
            change(app, |e| {
                let Some((w, h)) = frame(e).map(|f| (f.w, f.h)) else {
                    return;
                };
                let id = new_id(e);
                let n = Node {
                    id,
                    name: format!("Кадр {}", frame_count(e) + 1),
                    fills: vec![Paint::solid("#ffffff")],
                    ..Node::new(Kind::Frame, 0.0, 0.0, w, h)
                };
                let p = e.page;
                if let Some(page) = e.doc.as_mut().and_then(|d| d.pages.get_mut(p)) {
                    page.frames.push(n);
                    e.frame = page.frames.len() - 1;
                }
                e.sel.clear();
            });
            fit(app);
        }
        "select" => {
            let add = v > 0.5;
            ed(|e| {
                if add {
                    if let Some(i) = e.sel.iter().position(|x| x == arg) {
                        e.sel.remove(i);
                    } else {
                        e.sel.push(arg.into())
                    }
                } else {
                    e.sel = vec![arg.into()]
                }
            });
            show(app);
        }
        "toggle-visible" | "toggle-lock" => change(app, |e| {
            let Some(n) = frame_mut(e).and_then(|f| find_mut(f, arg)) else {
                return;
            };
            if what == "toggle-visible" {
                n.visible = !n.visible
            } else {
                n.locked = !n.locked
            }
        }),
        "layer-move" => {
            change(app, |e| {
                let Some(f) = frame_mut(e) else { return };
                let Some(i) = f.children.iter().position(|c| c.id == arg) else {
                    return;
                };
                let n = f.children.remove(i);
                let len = f.children.len();
                let to = len - (v.max(0.0) as usize).min(len);
                f.children.insert(to, n);
            });
        }
        "align" => change(app, |e| {
            let sel = e.sel.clone();
            let Some(f) = frame_mut(e) else { return };
            let (fw, fh) = (f.w, f.h);
            let ids: Vec<usize> = f
                .children
                .iter()
                .enumerate()
                .filter(|(_, c)| sel.contains(&c.id))
                .map(|(i, _)| i)
                .collect();
            let boxes: Vec<geom::Rect> = ids.iter().map(|&i| bounds(&f.children[i])).collect();
            for (i, (dx, dy)) in ids.into_iter().zip(geom::align(&boxes, fw, fh, arg)) {
                f.children[i].x = (f.children[i].x + dx).round();
                f.children[i].y = (f.children[i].y + dy).round();
            }
        }),
        "swatch" => set_prop(app, "fill", arg),
        "picker" => {
            let hex = ed(|e| {
                e.pick = Some(arg.to_string());
                if arg == "color" {
                    return e.color.clone();
                }
                let doc = e.doc.as_ref();
                let n = e
                    .sel
                    .first()
                    .and_then(|id| frame(e)?.children.iter().find(|c| &c.id == id))
                    .or_else(|| frame(e));
                match (doc, n) {
                    (Some(d), Some(n)) => match arg {
                        "stroke" => paint_hex(d, n.strokes.first().map(|s| &s.paint)),
                        "fill2" => n
                            .fills
                            .first()
                            .and_then(|p| p.stops.get(1))
                            .map(|s| d.color(&s.1).to_string())
                            .unwrap_or_default(),
                        _ => paint_hex(d, n.fills.first()),
                    },
                    _ => "#7c5cff".into(),
                }
            });
            let (h, sat, val, a) = geom::hex_hsv(if hex.is_empty() { "#7c5cff" } else { &hex });
            app.set_dz_pick(DzPick {
                on: true,
                target: s(arg),
                h,
                s: sat,
                v: val,
                a,
            });
        }
        "hsv" | "hsv-hex" => {
            let parts: Vec<f32> = if what == "hsv-hex" {
                let (h, s, v, a) = geom::hex_hsv(arg);
                vec![h, s, v, a]
            } else {
                arg.split(',').filter_map(|x| x.parse().ok()).collect()
            };
            if parts.len() < 4 {
                return;
            }
            let hex = geom::hsv_hex(parts[0], parts[1], parts[2], parts[3]);
            let target = ed(|e| e.pick.clone()).unwrap_or_default();
            app.set_dz_pick(DzPick {
                on: true,
                target: s(&target),
                h: parts[0],
                s: parts[1],
                v: parts[2],
                a: parts[3],
            });
            if target == "color" {
                ed(|e| e.color = hex);
                show(app);
            } else {
                ed(begin);
                apply_prop(app, &target, &hex, false);
            }
        }
        "picker-done" => {
            app.set_dz_pick(DzPick::default());
            let saved = ed(|e| {
                e.pick = None;
                commit(e)
            });
            if saved {
                schedule_save(app);
            }
        }
        "edit-end" => {
            ed(|e| e.editing = None);
            show(app);
        }
        "export" => export(app, arg),
        "image" => import_image(app, None),
        "undo" | "redo" => {
            ed(|e| step(e, what == "undo"));
            show(app);
            schedule_save(app);
        }
        "history" => {
            ed(|e| {
                let n = super::history::steps_to(v as i64, e.undo.len(), e.redo.len());
                for _ in 0..n.unsigned_abs() {
                    step(e, n < 0);
                }
            });
            show(app);
            schedule_save(app);
        }
        "key" => key(app, arg),
        "font-search" => {
            let q = arg.to_lowercase();
            let list: Vec<slint::SharedString> = FONTS.with_borrow(|f| {
                f.iter()
                    .filter(|x| q.is_empty() || x.to_lowercase().contains(&q))
                    .map(s)
                    .collect()
            });
            app.set_dz_fonts(model(list));
        }
        "add-raster" => change(app, |e| {
            let Some((fw, fh)) = frame(e).map(|f| (f.w, f.h)) else {
                return;
            };
            let id = new_id(e);
            let count = frame(e).map_or(0, |f| f.children.iter().filter(|c| c.raster).count()) + 1;
            let n = Node {
                id: id.clone(),
                name: format!("Слой {count}"),
                raster: true,
                ..Node::new(Kind::Image, 0.0, 0.0, fw.round(), fh.round())
            };
            let at = e
                .sel
                .first()
                .and_then(|s| frame(e)?.children.iter().position(|c| &c.id == s))
                .map_or(usize::MAX, |i| i + 1);
            if let Some(f) = frame_mut(e) {
                let at = at.min(f.children.len());
                f.children.insert(at, n);
            }
            if let Some(pix) = Pixmap::new(fw.round().max(1.0) as u32, fh.round().max(1.0) as u32) {
                save_layer(e, &id, pix);
            }
            e.sel = vec![id];
            e.tool = 'b';
        }),
        "rasterize" => change(app, |e| {
            let Some(id) = e.sel.first().cloned() else {
                return;
            };
            let Some(doc) = e.doc.clone() else { return };
            let Some(n) = frame(e)
                .and_then(|f| f.children.iter().find(|c| c.id == id))
                .cloned()
            else {
                return;
            };
            if n.raster {
                return;
            }
            let Some((fw, fh)) = frame(e).map(|f| (f.w, f.h)) else {
                return;
            };
            let probe = Node {
                children: vec![n.clone()],
                ..Node::new(Kind::Frame, 0.0, 0.0, fw, fh)
            };
            let Ok(pix) = render::render(&doc, &probe, 1.0, Some(&assets(&doc))) else {
                return;
            };
            let fresh = Node {
                id: id.clone(),
                name: format!(
                    "{} (растр)",
                    if n.name.is_empty() {
                        kind_name(n.kind)
                    } else {
                        &n.name
                    }
                ),
                raster: true,
                blend: n.blend,
                opacity: 1.0,
                ..Node::new(Kind::Image, 0.0, 0.0, fw.round(), fh.round())
            };
            if let Some(slot) = top_mut(e, &id) {
                *slot = fresh;
            }
            save_layer(e, &id, pix);
        }),
        "boolean" => change(app, |e| group_sel(e, arg)),
        "component" => change(app, |e| {
            if e.sel.len() > 1 {
                group_sel(e, "");
            }
            let Some(id) = e.sel.first().cloned() else {
                return;
            };
            if let Some(n) = top_mut(e, &id) {
                n.component = !n.component;
                n.instance.clear();
                n.over.clear();
                if n.component && (n.name.is_empty() || n.name == "Группа") {
                    n.name = "Компонент".into();
                }
            }
        }),
        "instance" => change(app, |e| {
            let Some(m) = e.sel.first().and_then(|id| {
                frame(e)
                    .and_then(|f| f.children.iter().find(|c| &c.id == id))
                    .cloned()
            }) else {
                return;
            };
            let src = if m.component {
                m.id.clone()
            } else if !m.instance.is_empty() {
                m.instance.clone()
            } else {
                return;
            };
            let id = new_id(e);
            let n = Node {
                id: id.clone(),
                name: m.name.clone(),
                instance: src,
                x: m.x + m.w + 40.0,
                y: m.y,
                ..Node::new(m.kind, 0.0, 0.0, m.w, m.h)
            };
            if let Some(f) = frame_mut(e) {
                f.children.push(n);
            }
            e.sel = vec![id];
        }),
        "detach" => change(app, |e| {
            for id in e.sel.clone() {
                if let Some(n) = top_mut(e, &id) {
                    n.instance.clear();
                    n.over.clear();
                }
            }
        }),
        "reset-over" => change(app, |e| {
            for id in e.sel.clone() {
                if let Some(n) = top_mut(e, &id) {
                    n.over.clear();
                }
            }
        }),
        "canvas" => {
            let p: Vec<&str> = arg.split('|').collect();
            let num = |i: usize| {
                p.get(i)
                    .and_then(|x| x.replace(',', ".").trim().parse::<f32>().ok())
            };
            change(app, |e| {
                let sel_box = e
                    .selection
                    .as_ref()
                    .and_then(|m| m.bounds())
                    .map(|(x, y, w, h)| (x as f32, y as f32, w as f32, h as f32));
                let picked: Vec<Node> = frame(e)
                    .map(|f| {
                        f.children
                            .iter()
                            .filter(|c| e.sel.contains(&c.id))
                            .cloned()
                            .collect()
                    })
                    .unwrap_or_default();
                let Some(f) = frame_mut(e) else { return };
                match p[0] {
                    "resize" => {
                        if let (Some(w), Some(h)) = (num(1), num(2)) {
                            super::canvas::resize(
                                f,
                                w,
                                h,
                                (num(3).unwrap_or(0.5), num(4).unwrap_or(0.5)),
                            );
                        }
                    }
                    "scale" => {
                        if let (Some(w), Some(h)) = (num(1), num(2)) {
                            super::canvas::scale(f, w, h);
                        }
                    }
                    "rot-cw" | "rot-ccw" => super::canvas::rotate90(f, p[0] == "rot-cw"),
                    "trim" => {
                        if let Some((x, y, w, h)) = super::canvas::content(f, bounds) {
                            super::canvas::crop(f, x, y, w, h);
                        }
                    }
                    "crop-sel" => {
                        let tmp = Node {
                            children: picked,
                            ..Node::default()
                        };
                        if let Some((x, y, w, h)) =
                            sel_box.or_else(|| super::canvas::content(&tmp, bounds))
                        {
                            super::canvas::crop(f, x, y, w, h);
                        }
                    }
                    "clear-bg" => f.fills.clear(),
                    _ => {}
                }
                e.selection = None;
                e.sel_img = None;
            });
            fit(app);
        }
        "add-mask" => {
            change(app, |e| {
                let Some(id) = e.sel.first().cloned() else {
                    return;
                };
                let Some((w, h)) = top_mut(e, &id)
                    .map(|n| (n.w.round().max(1.0) as u32, n.h.round().max(1.0) as u32))
                else {
                    return;
                };
                let Some(mut pix) = Pixmap::new(w, h) else {
                    return;
                };
                pix.fill(resvg::tiny_skia::Color::WHITE);
                save_px(e, &id, pix, true);
                e.mask_edit = true;
                e.tool = 'e';
            });
        }
        "mask-edit" => {
            ed(|e| e.mask_edit = !e.mask_edit);
            show(app);
        }
        "del-mask" => change(app, |e| {
            for id in e.sel.clone() {
                if let Some(n) = top_mut(e, &id) {
                    n.mask.clear();
                }
            }
            e.mask_edit = false;
        }),
        "anim" => match arg {
            "open" => {
                let fresh = ed(|e| {
                    e.timeline = !e.timeline;
                    e.timeline && frame(e).is_some_and(|f| f.dur <= 0.0)
                });
                if fresh {
                    change(app, |e| {
                        if let Some(f) = frame_mut(e) {
                            f.dur = 3.0;
                            f.fps = 24;
                        }
                    });
                }
                if !ed(|e| e.timeline) {
                    stop_play();
                    ed(|e| e.playing = false);
                }
                show(app);
            }
            "play" => play(app),
            "key" => change(app, |e| {
                let t = e.t;
                for id in e.sel.clone() {
                    if let Some(n) = top_mut(e, &id) {
                        super::anim::set_key(n, t);
                    }
                }
            }),
            "del-key" => change(app, |e| {
                let t = e.t;
                for id in e.sel.clone() {
                    if let Some(n) = top_mut(e, &id) {
                        n.keys.retain(|k| (k.t - t).abs() > 1e-3);
                    }
                }
            }),
            "onion" => {
                ed(|e| e.onion = !e.onion);
                show(app);
            }
            _ if arg.starts_with("ease@") => change(app, |e| {
                let (t, kind) = (e.t, arg["ease@".len()..].to_string());
                for id in e.sel.clone() {
                    if let Some(n) = top_mut(e, &id) {
                        if let Some(k) = n.keys.iter_mut().rev().find(|k| k.t <= t + 1e-3) {
                            k.ease = kind.clone();
                        }
                    }
                }
            }),
            _ => {}
        },
        "anim-t" => {
            ed(|e| {
                let dur = frame(e).map_or(0.0, |f| f.dur);
                e.t = (v.max(0.0) * 1000.0).round() / 1000.0;
                e.t = e.t.min(dur);
                let t = e.t;
                if let Some(f) = frame_mut(e) {
                    super::anim::apply(f, t);
                }
            });
            show(app);
        }
        "eliza" => match arg {
            "open" => {
                ed(|e| e.eliza_open = !e.eliza_open);
                show(app);
            }
            "look" => eliza_look(app),
            "clear" => {
                ed(|e| e.eliza_log.clear());
                show(app);
            }
            prompt => eliza_ask(app, prompt.trim()),
        },
        "panel" => app.set_dz_hist_tab(arg == "history"),
        "go-master" => {
            ed(|e| {
                let Some(m) = e
                    .sel
                    .first()
                    .and_then(|id| frame(e).and_then(|f| f.children.iter().find(|c| &c.id == id)))
                    .map(|n| n.instance.clone())
                else {
                    return;
                };
                let Some((p, fi)) = e
                    .doc
                    .as_ref()
                    .and_then(|d| super::components::locate(d, &m))
                else {
                    return;
                };
                (e.page, e.frame) = (p, fi);
                e.sel = frame(e)
                    .filter(|f| f.children.iter().any(|c| c.id == m))
                    .map(|_| vec![m])
                    .unwrap_or_default();
            });
            show(app);
        }
        "lock-alpha" | "clip" => change(app, |e| {
            let sel = e.sel.clone();
            for id in sel {
                if let Some(n) = top_mut(e, &id) {
                    if what == "clip" {
                        n.clip = !n.clip
                    } else {
                        n.lock_alpha = !n.lock_alpha
                    }
                }
            }
        }),
        "sel-mode" => {
            ed(|e| e.sel_mode = arg.chars().next().unwrap_or('r'));
            show(app);
        }
        "sel-none" => {
            ed(|e| set_selection(e, None));
            show(app);
        }
        "sel-all" => {
            ed(|e| {
                let m = frame(e).map(|f| Mask::all(f.w as u32, f.h as u32));
                set_selection(e, m);
            });
            show(app);
        }
        "sel-invert" => {
            ed(|e| {
                let m = e.selection.clone().map(|mut m| {
                    m.invert();
                    m
                });
                set_selection(e, m);
            });
            show(app);
        }
        "sel-clear" | "sel-fill" | "sel-layer" => {
            let Some(id) = ed(|e| raster_target(e)) else {
                return crate::toast(app, "Выдели пиксельный слой.", false);
            };
            change(app, |e| {
                let Some(mask) = e.selection.clone() else {
                    return;
                };
                let Some((ox, oy)) = top_mut(e, &id).map(|n| (n.x, n.y)) else {
                    return;
                };
                let mut pix = layer_pix(e, &id);
                let m = local_mask(&mask, ox, oy, pix.width(), pix.height());
                match what {
                    "sel-clear" => {
                        raster::clear(&mut pix, &m);
                        save_layer(e, &id, pix);
                    }
                    "sel-fill" => {
                        let (w, h) = (pix.width(), pix.height());
                        let mut flat = Pixmap::new(w, h).unwrap_or(pix.clone());
                        flat.fill(resvg::tiny_skia::Color::from_rgba8(255, 255, 255, 255));
                        let mut paint = pix.clone();
                        let c = raster::rgba(&e.color);
                        for (i, p) in paint.pixels_mut().iter_mut().enumerate() {
                            let a = m.a[i] as f32 / 255.0 * c.3;
                            if a <= 0.0 {
                                continue;
                            }
                            let q = |v: f32| (v.clamp(0.0, 1.0) * 255.0).round() as u8;
                            let (dr, dg, db, da) = (
                                p.red() as f32 / 255.0,
                                p.green() as f32 / 255.0,
                                p.blue() as f32 / 255.0,
                                p.alpha() as f32 / 255.0,
                            );
                            let na = a + da * (1.0 - a);
                            *p = resvg::tiny_skia::PremultipliedColorU8::from_rgba(
                                q(c.0 * a + dr * (1.0 - a)),
                                q(c.1 * a + dg * (1.0 - a)),
                                q(c.2 * a + db * (1.0 - a)),
                                q(na),
                            )
                            .unwrap_or(*p);
                        }
                        let _ = flat;
                        save_layer(e, &id, paint);
                    }
                    _ => {
                        let part = raster::cut_to(&pix, &m);
                        let nid = new_id(e);
                        let base = top_mut(e, &id).cloned().unwrap_or_default();
                        let n = Node {
                            id: nid.clone(),
                            name: format!("{} (часть)", base.name),
                            raster: true,
                            ..Node::new(Kind::Image, base.x, base.y, base.w, base.h)
                        };
                        if let Some(f) = frame_mut(e) {
                            let at = f
                                .children
                                .iter()
                                .position(|c| c.id == id)
                                .map_or(f.children.len(), |i| i + 1);
                            f.children.insert(at, n);
                        }
                        save_layer(e, &nid, part);
                        e.sel = vec![nid];
                    }
                }
            });
        }
        "weights" => {
            let w = weights(arg);
            app.set_dz_weights(model(w));
        }
        _ => {}
    }
}

fn pair(arg: &str) -> (f32, f32) {
    arg.split_once(',')
        .map(|(a, b)| (a.parse().unwrap_or(0.0), b.parse().unwrap_or(0.0)))
        .unwrap_or((0.0, 0.0))
}

fn frame_count(e: &Ed) -> usize {
    e.doc
        .as_ref()
        .and_then(|d| d.pages.get(e.page))
        .map_or(0, |p| p.frames.len())
}

fn key(app: &AppWindow, k: &str) {
    match k {
        "Enter" | "Escape" if ed(|e| e.pen.is_some()) => finish_pen(app),
        "Delete" if ed(|e| e.selection.is_some() && raster_target(e).is_some()) => {
            act(app, "sel-clear", "", 0.0)
        }
        "Escape" if ed(|e| e.selection.is_some()) => act(app, "sel-none", "", 0.0),
        "Escape" | "Enter" if ed(|e| e.nodes.is_some()) => {
            ed(|e| e.nodes = None);
            show(app);
        }
        "Escape" if ed(|e| e.playing) => play(app),
        "space-down" => {
            ed(|e| {
                if e.hold.is_none() && e.tool != 'h' && e.drag.is_none() {
                    e.hold = Some(e.tool);
                    e.tool = 'h';
                }
            });
            show(app);
        }
        "space-up" => {
            ed(|e| {
                if let Some(t) = e.hold.take() {
                    e.tool = t;
                }
            });
            show(app);
        }
        "ctrl+j" => {
            if ed(|e| e.selection.is_some() && raster_target(e).is_some()) {
                act(app, "sel-layer", "", 0.0)
            } else {
                key(app, "ctrl+d")
            }
        }
        "ctrl+shift+i" => act(app, "sel-invert", "", 0.0),
        "shift+f5" => act(app, "sel-fill", "", 0.0),
        "Delete" => change(app, |e| {
            let sel = std::mem::take(&mut e.sel);
            if let Some(f) = frame_mut(e) {
                for id in sel {
                    remove(f, &id);
                }
            }
        }),
        "ctrl+s" => act(app, "save", "", 0.0),
        "ctrl+v" => paste(app),
        "ctrl+d" | "paste-internal" => change(app, |e| {
            let src: Vec<Node> = if k == "paste-internal" {
                e.clip.clone()
            } else {
                let Some(f) = frame(e) else { return };
                e.sel
                    .iter()
                    .filter_map(|id| f.children.iter().find(|c| &c.id == id).cloned())
                    .collect()
            };
            let mut fresh = Vec::new();
            for mut n in src {
                if n.component {
                    n.instance = std::mem::take(&mut n.id);
                    n.component = false;
                    n.children.clear();
                }
                n.id = new_id(e);
                let mut next = e.next;
                for c in &mut n.children {
                    c.id.clear();
                    give_ids(c, &mut next);
                }
                e.next = next + 1;
                n.x += 20.0;
                n.y += 20.0;
                fresh.push(n.id.clone());
                if let Some(f) = frame_mut(e) {
                    f.children.push(n);
                }
            }
            e.sel = fresh;
        }),
        "ctrl+c" => {
            ed(|e| {
                let Some(f) = frame(e) else { return };
                e.clip = e
                    .sel
                    .iter()
                    .filter_map(|id| f.children.iter().find(|c| &c.id == id).cloned())
                    .collect();
            });
            copy_system(app);
        }
        "ctrl+x" => {
            key(app, "ctrl+c");
            key(app, "Delete");
        }
        "ctrl+a" if ed(|e| matches!(e.tool, 'm' | 'q' | 'w')) => act(app, "sel-all", "", 0.0),
        "ctrl+a" => {
            ed(|e| {
                e.sel = frame(e)
                    .map(|f| f.children.iter().map(|c| c.id.clone()).collect())
                    .unwrap_or_default()
            });
            show(app);
        }
        "Escape" => {
            ed(|e| {
                e.sel.clear();
                e.tool = 'v';
                e.editing = None;
            });
            show(app);
        }
        "ctrl+z" => act(app, "undo", "", 0.0),
        "ctrl+y" => act(app, "redo", "", 0.0),
        "ctrl+0" => fit(app),
        "ctrl+1" => act(app, "zoom-to", "", 1.0),
        "ctrl+g" => change(app, |e| group_sel(e, "")),
        "ctrl+alt+k" => act(app, "component", "", 0.0),
        "ctrl+alt+b" => act(app, "detach", "", 0.0),
        "ctrl+alt+u" | "ctrl+alt+s" | "ctrl+alt+i" | "ctrl+alt+x" => {
            let op = match k {
                "ctrl+alt+u" => "union",
                "ctrl+alt+s" => "subtract",
                "ctrl+alt+i" => "intersect",
                _ => "exclude",
            };
            act(app, "boolean", op, 0.0);
        }
        "ctrl+shift+g" => change(app, |e| {
            let sel = std::mem::take(&mut e.sel);
            let Some(f) = frame_mut(e) else { return };
            let mut out = Vec::new();
            for id in sel {
                let Some(i) = f
                    .children
                    .iter()
                    .position(|c| c.id == id && c.kind == Kind::Group)
                else {
                    continue;
                };
                let g = f.children.remove(i);
                for mut c in g.children.into_iter().rev() {
                    c.x += g.x;
                    c.y += g.y;
                    out.push(c.id.clone());
                    f.children.insert(i, c);
                }
            }
            e.sel = out;
        }),
        "]" | "[" | "ctrl+]" | "ctrl+[" => change(app, |e| {
            let sel = e.sel.clone();
            let Some(f) = frame_mut(e) else { return };
            for id in sel {
                let Some(i) = f.children.iter().position(|c| c.id == id) else {
                    continue;
                };
                let n = f.children.remove(i);
                let j = match k {
                    "]" => (i + 1).min(f.children.len()),
                    "[" => i.saturating_sub(1),
                    "ctrl+]" => f.children.len(),
                    _ => 0,
                };
                f.children.insert(j, n);
            }
        }),
        _ if k.starts_with("nudge:") => {
            let (dx, dy) = match &k[6..k.find('+').unwrap_or(k.len())] {
                "left" => (-1.0, 0.0),
                "right" => (1.0, 0.0),
                "up" => (0.0, -1.0),
                _ => (0.0, 1.0),
            };
            let step = if k.ends_with("+shift") { 10.0 } else { 1.0 };
            change(app, |e| {
                let sel = e.sel.clone();
                let Some(f) = frame_mut(e) else { return };
                for id in sel {
                    if let Some(n) = f.children.iter_mut().find(|c| c.id == id) {
                        n.x += dx * step;
                        n.y += dy * step;
                    }
                }
            });
        }
        _ => {}
    }
}


fn raster_target(e: &Ed) -> Option<String> {
    let f = frame(e)?;
    if e.mask_edit
        && let Some(id) = e.sel.iter().find(|id| {
            f.children
                .iter()
                .any(|c| &&c.id == id && !c.mask.is_empty() && c.visible && !c.locked)
        })
    {
        return Some(id.clone());
    }
    e.sel
        .iter()
        .find(|id| {
            f.children
                .iter()
                .any(|c| &&c.id == id && c.raster && c.visible && !c.locked)
        })
        .cloned()
}

fn layer_pix(e: &mut Ed, id: &str) -> Pixmap {
    let Some(doc) = e.doc.as_ref() else {
        return Pixmap::new(1, 1).unwrap();
    };
    let Some(n) = doc
        .frame(e.page, e.frame)
        .and_then(|f| f.children.iter().find(|c| c.id == id))
    else {
        return Pixmap::new(1, 1).unwrap();
    };
    let on_mask = e.mask_edit && !n.mask.is_empty();
    let (key, file) = if on_mask {
        (format!("{id}#mask"), &n.mask)
    } else {
        (id.to_string(), &n.image)
    };
    if let Some((f, pix)) = e.pix.get(&key)
        && f == file
    {
        return pix.clone();
    }
    let (w, h) = (n.w.round().max(1.0) as u32, n.h.round().max(1.0) as u32);
    let loaded = files::existing(&assets(doc), file)
        .and_then(|path| std::fs::read(path).ok())
        .and_then(|b| raster::decode(&b));
    match loaded {
        Some(p) if p.width() == w && p.height() == h => p,
        Some(p) => {
            let mut out = Pixmap::new(w, h).unwrap();
            let t = resvg::tiny_skia::Transform::from_scale(
                w as f32 / p.width() as f32,
                h as f32 / p.height() as f32,
            );
            out.draw_pixmap(
                0,
                0,
                p.as_ref(),
                &resvg::tiny_skia::PixmapPaint {
                    quality: resvg::tiny_skia::FilterQuality::Bicubic,
                    ..Default::default()
                },
                t,
                None,
            );
            out
        }
        None => Pixmap::new(w, h).unwrap(),
    }
}

fn save_layer(e: &mut Ed, id: &str, pix: Pixmap) {
    let on_mask = e.mask_edit && top_mut(e, id).is_some_and(|n| !n.mask.is_empty());
    save_px(e, id, pix, on_mask);
}

fn save_px(e: &mut Ed, id: &str, pix: Pixmap, on_mask: bool) {
    let Some(doc) = e.doc.as_ref() else { return };
    let dir = assets(doc);
    let saved = pix
        .encode_png()
        .map_err(|err| err.to_string())
        .and_then(|bytes| {
            files::store(&dir, bytes.as_slice(), "png").map_err(|err| err.to_string())
        });
    match saved {
        Ok(name) => {
            if let Some(n) = top_mut(e, id) {
                if on_mask {
                    n.mask = name.clone();
                } else {
                    n.image = name.clone();
                    (n.w, n.h) = (pix.width() as f32, pix.height() as f32);
                }
            }
            e.pix.insert(
                if on_mask {
                    format!("{id}#mask")
                } else {
                    id.to_string()
                },
                (name, pix),
            );
        }
        Err(msg) => e.layer_error = Some(msg),
    }
}

fn local_mask(m: &Mask, ox: f32, oy: f32, w: u32, h: u32) -> Mask {
    let mut out = Mask::empty(w, h);
    let (dx, dy) = (ox.round() as i32, oy.round() as i32);
    for y in 0..h as i32 {
        for x in 0..w as i32 {
            out.a[(y as u32 * w + x as u32) as usize] = m.get(x + dx, y + dy);
        }
    }
    out
}

fn set_selection(e: &mut Ed, m: Option<Mask>) {
    let m = m.filter(|m| !m.is_empty());
    e.sel_img = m.as_ref().map(|m| {
        let (w, h) = ((m.w / 2).max(1), (m.h / 2).max(1));
        let mut px = vec![0u8; (w * h * 4) as usize];
        for y in 0..h {
            for x in 0..w {
                let v = m.get(x as i32 * 2, y as i32 * 2);
                let edge = (v > 0) != (m.get(x as i32 * 2 + 2, y as i32 * 2) > 0)
                    || (v > 0) != (m.get(x as i32 * 2, y as i32 * 2 + 2) > 0);
                let i = ((y * w + x) * 4) as usize;
                if edge {
                    px[i..i + 4].copy_from_slice(&[255, 255, 255, 255]);
                } else {
                    let a = ((255 - v) as u32 * 120 / 255) as u8;
                    px[i..i + 4].copy_from_slice(&[0, 0, 0, a]);
                }
            }
        }
        slint::Image::from_rgba8(
            slint::SharedPixelBuffer::<slint::Rgba8Pixel>::clone_from_slice(&px, w, h),
        )
    });
    e.selection = m;
}

fn quick_shape(app: &AppWindow) {
    let done = ed(|e| {
        let Some(Drag::Paint { id }) = e.drag.clone() else {
            return false;
        };
        let Some(q) = geom::quick_shape(&e.stroke_pts) else {
            return false;
        };
        let (color, width) = (e.color.clone(), e.brush.size);
        let stroke = vec![Stroke {
            paint: Paint::solid(&color),
            width,
            dash: Vec::new(),
            round: true,
        }];
        let nid = new_id(e);
        let n = match q {
            geom::Quick::Line(x0, y0, x1, y1) => {
                let len = ((x1 - x0).powi(2) + (y1 - y0).powi(2)).sqrt().max(1.0);
                let ang = (y1 - y0).atan2(x1 - x0);
                Node {
                    id: nid.clone(),
                    name: "Линия".into(),
                    strokes: stroke,
                    rot: ang.to_degrees(),
                    ..Node::new(
                        Kind::Line,
                        (x0 + x1) / 2.0 - len / 2.0,
                        (y0 + y1) / 2.0,
                        len,
                        0.0,
                    )
                }
            }
            geom::Quick::Ellipse((x, y, w, h)) => Node {
                id: nid.clone(),
                name: "Эллипс".into(),
                strokes: stroke,
                ..Node::new(Kind::Ellipse, x, y, w, h)
            },
            geom::Quick::Rect((x, y, w, h)) => Node {
                id: nid.clone(),
                name: "Прямоугольник".into(),
                strokes: stroke,
                ..Node::new(Kind::Rect, x, y, w, h)
            },
        };
        if let Some(f) = frame_mut(e)
            && let Some(i) = f.children.iter().position(|c| c.id == id)
        {
            f.children[i] = n;
        }
        e.sel = vec![nid];
        e.stroke_pts.clear();
        e.drag = None;
        commit(e)
    });
    if done {
        show(app);
        schedule_save(app);
        crate::toast(app, "QuickShape: ровная фигура", false);
    }
}


fn group_sel(e: &mut Ed, op: &str) {
    let id = new_id(e);
    let sel = std::mem::take(&mut e.sel);
    let Some(f) = frame_mut(e) else { return };
    let at = sel
        .iter()
        .filter_map(|i| f.children.iter().position(|c| &c.id == i))
        .max()
        .unwrap_or(0);
    let mut kids: Vec<Node> = f
        .children
        .iter()
        .filter(|c| sel.contains(&c.id))
        .cloned()
        .collect();
    if kids.is_empty() || (!op.is_empty() && kids.len() < 2) {
        e.sel = sel;
        return;
    }
    f.children.retain(|c| !sel.contains(&c.id));
    let (x0, y0) = kids
        .iter()
        .fold((f32::MAX, f32::MAX), |(a, b), n| (a.min(n.x), b.min(n.y)));
    let (x1, y1) = kids.iter().fold((f32::MIN, f32::MIN), |(a, b), n| {
        (a.max(n.x + n.w), b.max(n.y + n.h))
    });
    for n in &mut kids {
        n.x -= x0;
        n.y -= y0;
    }
    let at = at.saturating_sub(kids.len() - 1).min(f.children.len());
    let name = match op {
        "union" => "Объединение",
        "subtract" => "Вычитание",
        "intersect" => "Пересечение",
        "exclude" => "Исключение",
        _ => "Группа",
    };
    f.children.insert(
        at,
        Node {
            id: id.clone(),
            kind: Kind::Group,
            name: name.into(),
            boolean: op.into(),
            x: x0,
            y: y0,
            w: x1 - x0,
            h: y1 - y0,
            children: kids,
            ..Node::default()
        },
    );
    e.sel = vec![id];
}

fn layout_all(n: &mut Node) {
    for c in &mut n.children {
        layout_all(c);
    }
    if n.layout.is_empty() || !matches!(n.kind, Kind::Frame | Kind::Group) {
        return;
    }
    let row = n.layout == "row";
    let idx: Vec<usize> = (0..n.children.len())
        .filter(|&i| n.children[i].visible)
        .collect();
    let sizes: Vec<(f32, f32)> = idx
        .iter()
        .map(|&i| (n.children[i].w, n.children[i].h))
        .collect();
    let (pos, hug) = geom::stack(
        &sizes,
        row,
        n.gap,
        n.pad,
        if n.lalign.is_empty() {
            "start"
        } else {
            &n.lalign
        },
        (n.w, n.h),
    );
    for (k, &i) in idx.iter().enumerate() {
        (n.children[i].x, n.children[i].y) = (pos[k].0.round(), pos[k].1.round());
    }
    if n.hug {
        (n.w, n.h) = (hug.0.round(), hug.1.round());
    }
}

fn points(n: &Node) -> Vec<crate::DzPt> {
    let d = brush::fit_path(&n.path, n.vw, n.vh, n.w, n.h);
    let Ok(p) = kurbo::BezPath::from_svg(&d) else {
        return Vec::new();
    };
    let mut out = Vec::new();
    let mut add = |el: usize, which: usize, q: kurbo::Point, anchor: bool| {
        out.push(crate::DzPt {
            x: n.x + q.x as f32,
            y: n.y + q.y as f32,
            el: el as i32,
            which: which as i32,
            anchor,
        });
    };
    for (i, e) in p.elements().iter().enumerate() {
        match *e {
            kurbo::PathEl::MoveTo(a) | kurbo::PathEl::LineTo(a) => add(i, 0, a, true),
            kurbo::PathEl::QuadTo(c, a) => {
                add(i, 0, c, false);
                add(i, 1, a, true);
            }
            kurbo::PathEl::CurveTo(c1, c2, a) => {
                add(i, 0, c1, false);
                add(i, 1, c2, false);
                add(i, 2, a, true);
            }
            kurbo::PathEl::ClosePath => {}
        }
    }
    out
}

fn move_point(n: &Node, el: usize, which: usize, x: f32, y: f32) -> Option<Node> {
    use kurbo::{PathEl, Point};
    let d = brush::fit_path(&n.path, n.vw, n.vh, n.w, n.h);
    let p = kurbo::BezPath::from_svg(&d).ok()?;
    let mut els: Vec<PathEl> = p.elements().to_vec();
    let to = Point::new((x - n.x) as f64, (y - n.y) as f64);
    let anchor_of = |e: &PathEl| match *e {
        PathEl::MoveTo(a) | PathEl::LineTo(a) | PathEl::QuadTo(_, a) | PathEl::CurveTo(_, _, a) => {
            Some(a)
        }
        _ => None,
    };
    let old = anchor_of(els.get(el)?)?;
    let is_anchor = match els[el] {
        PathEl::MoveTo(_) | PathEl::LineTo(_) => true,
        PathEl::QuadTo(..) => which == 1,
        PathEl::CurveTo(..) => which == 2,
        _ => false,
    };
    let delta = to - old;
    match &mut els[el] {
        PathEl::MoveTo(a) | PathEl::LineTo(a) => *a = to,
        PathEl::QuadTo(c, a) => {
            if which == 0 {
                *c = to
            } else {
                *a = to
            }
        }
        PathEl::CurveTo(c1, c2, a) => match which {
            0 => *c1 = to,
            1 => *c2 = to,
            _ => {
                *a = to;
                *c2 += delta;
            }
        },
        PathEl::ClosePath => {}
    }
    if is_anchor && let Some(PathEl::CurveTo(c1, _, _)) = els.get_mut(el + 1) {
        *c1 += delta;
    }
    let path = kurbo::BezPath::from_vec(els);
    let bb = kurbo::Shape::bounding_box(&path);
    let moved = kurbo::Affine::translate((-bb.x0, -bb.y0)) * path;
    let (w, h) = (bb.width().max(1.0) as f32, bb.height().max(1.0) as f32);
    Some(Node {
        path: moved.to_svg(),
        x: n.x + bb.x0 as f32,
        y: n.y + bb.y0 as f32,
        w,
        h,
        vw: w,
        vh: h,
        ..n.clone()
    })
}


fn pen_update(e: &mut Ed) {
    let Some(pen) = e.pen.as_ref() else { return };
    let (id, pts, closed) = (pen.id.clone(), pen.pts.clone(), pen.closed);
    let Some(n) = top_mut(e, &id) else { return };
    if let Some((d, x, y, w, h)) = brush::pen_path(&pts, closed) {
        (n.path, n.x, n.y, n.w, n.h, n.vw, n.vh) = (d, x, y, w, h, w, h);
    }
}

fn finish_pen(app: &AppWindow) {
    let saved = ed(|e| {
        let Some(pen) = e.pen.take() else {
            return false;
        };
        if pen.pts.len() < 2 {
            if let Some(f) = frame_mut(e) {
                remove(f, &pen.id);
            }
        } else {
            e.sel = vec![pen.id];
        }
        e.drag = None;
        commit(e)
    });
    show(app);
    if saved {
        schedule_save(app);
    }
}


fn snap_others(e: &Ed, skip: &[String]) -> Vec<geom::Rect> {
    let Some(f) = frame(e) else { return Vec::new() };
    let mut out: Vec<geom::Rect> = f
        .children
        .iter()
        .filter(|c| c.visible && !skip.contains(&c.id))
        .map(bounds)
        .collect();
    out.push((0.0, 0.0, f.w, f.h));
    out
}

pub fn pointer(
    app: &AppWindow,
    kind: &str,
    (x, y): (f32, f32),
    (vx, vy): (f32, f32),
    mods: i32,
    button: i32,
) {
    let shift = mods & 1 != 0;
    let alt = mods & 4 != 0;
    match kind {
        "down" => {
            let tool = ed(|e| e.tool);
            if button == 2 || tool == 'h' {
                ed(|e| {
                    e.drag = Some(Drag::Pan {
                        sx: vx,
                        sy: vy,
                        ox: e.ox,
                        oy: e.oy,
                    })
                });
                return;
            }
            if matches!(tool, 'b' | 'e') && ed(|e| raster_target(e).is_some()) {
                ed(|e| {
                    begin(e);
                    let Some(id) = raster_target(e) else { return };
                    let Some((ox, oy, lock)) = top_mut(e, &id).map(|n| (n.x, n.y, n.lock_alpha))
                    else {
                        return;
                    };
                    let pix = layer_pix(e, &id);
                    let mask = e
                        .selection
                        .as_ref()
                        .map(|m| local_mask(m, ox, oy, pix.width(), pix.height()));
                    let p = (x - ox, y - oy);
                    let on_mask =
                        e.mask_edit && top_mut(e, &id).is_some_and(|n| !n.mask.is_empty());
                    let color = raster::rgba(if on_mask { "#ffffff" } else { &e.color });
                    let lock = lock && !on_mask;
                    e.live = Some(Live {
                        id,
                        pix,
                        path: vec![p],
                        last: p,
                        carry: 0.0,
                        erase: tool == 'e',
                        lock,
                        mask,
                        ox,
                        oy,
                        color,
                        on_mask,
                    });
                    if let Some(l) = e.live.as_mut() {
                        let mut carry = 0.0;
                        raster::stroke(
                            &mut l.pix,
                            &[p],
                            0,
                            &mut carry,
                            &e.rbrush,
                            l.color,
                            l.erase,
                            l.lock,
                            l.mask.as_ref(),
                        );
                    }
                    e.drag = Some(Drag::RPaint);
                });
                show(app);
                return;
            }
            match tool {
                'g' => {
                    if let Some(id) = ed(|e| raster_target(e)) {
                        let tol = ed(|e| e.tol);
                        change(app, |e| {
                            let Some((ox, oy)) = top_mut(e, &id).map(|n| (n.x, n.y)) else {
                                return;
                            };
                            let mut pix = layer_pix(e, &id);
                            let mask = e
                                .selection
                                .as_ref()
                                .map(|m| local_mask(m, ox, oy, pix.width(), pix.height()));
                            let on_mask =
                                e.mask_edit && top_mut(e, &id).is_some_and(|n| !n.mask.is_empty());
                            raster::fill(
                                &mut pix,
                                (x - ox) as i32,
                                (y - oy) as i32,
                                raster::rgba(if on_mask { "#ffffff" } else { &e.color }),
                                tol,
                                mask.as_ref(),
                            );
                            save_layer(e, &id, pix);
                        });
                    } else if let Some(id) = ed(|e| frame(e).and_then(|f| hit(f, x, y))) {
                        ed(|e| e.sel = vec![id]);
                        let c = ed(|e| e.color.clone());
                        set_prop(app, "fill", &c);
                    }
                    return;
                }
                'k' => {
                    let hex = ed(|e| {
                        let doc = e.doc.as_ref()?;
                        let f = frame(e)?;
                        let pix = render::render(doc, f, 1.0, Some(&assets(doc))).ok()?;
                        let c = pix
                            .pixel(x.max(0.0) as u32, y.max(0.0) as u32)?
                            .demultiply();
                        Some(format!("#{:02x}{:02x}{:02x}", c.red(), c.green(), c.blue()))
                    });
                    if let Some(h) = hex {
                        ed(|e| e.color = h);
                        show(app);
                    }
                    return;
                }
                'm' => {
                    ed(|e| {
                        e.drag = Some(Drag::Select {
                            x0: x,
                            y0: y,
                            add: shift,
                        });
                        e.sel_box = Some((x, y, x, y, e.sel_mode == 'o'));
                    });
                    show(app);
                    return;
                }
                'q' => {
                    ed(|e| {
                        e.drag = Some(Drag::Lasso { add: shift });
                        e.lasso = vec![(x, y)];
                    });
                    show(app);
                    return;
                }
                'w' => {
                    let tol = ed(|e| e.tol);
                    ed(|e| {
                        let Some(doc) = e.doc.as_ref() else { return };
                        let Some(f) = frame(e) else { return };
                        let Ok(pix) = render::render(doc, f, 1.0, Some(&assets(doc))) else {
                            return;
                        };
                        let m = raster::wand(&pix, x as i32, y as i32, tol);
                        let m = match (shift, e.selection.take()) {
                            (true, Some(mut old)) => {
                                for (a, b) in old.a.iter_mut().zip(&m.a) {
                                    *a = (*a).max(*b);
                                }
                                old
                            }
                            _ => m,
                        };
                        set_selection(e, Some(m));
                    });
                    show(app);
                    return;
                }
                'b' => {
                    ed(|e| {
                        begin(e);
                        e.stroke_pts = vec![(x, y)];
                        e.stroke_pr = vec![crate::pen::pressure()];
                        let id = new_id(e);
                        let mut fill = Paint::solid(&e.color);
                        fill.opacity = e.brush_op;
                        let n = Node {
                            id: id.clone(),
                            name: "Штрих".into(),
                            fills: vec![fill],
                            ..Node::new(Kind::Path, x, y, 1.0, 1.0)
                        };
                        if let Some(f) = frame_mut(e) {
                            f.children.push(n);
                        }
                        e.drag = Some(Drag::Paint { id });
                    });
                    pointer(app, "move", (x, y), (vx, vy), mods, button);
                    return;
                }
                'e' => {
                    ed(|e| {
                        begin(e);
                        e.drag = Some(Drag::Erase);
                    });
                    pointer(app, "move", (x, y), (vx, vy), mods, button);
                    return;
                }
                'p' => {
                    ed(|e| {
                        let close_to = |a: &Anchor| {
                            (a.x - x).abs() * e.zoom < 9.0 && (a.y - y).abs() * e.zoom < 9.0
                        };
                        match e.pen.as_mut() {
                            Some(pen) if pen.pts.len() >= 2 && close_to(&pen.pts[0]) => {
                                pen.closed = true
                            }
                            Some(pen) => pen.pts.push(Anchor {
                                x,
                                y,
                                ..Anchor::default()
                            }),
                            None => {
                                begin(e);
                                let id = new_id(e);
                                let color = e.color.clone();
                                let n = Node {
                                    id: id.clone(),
                                    name: "Контур".into(),
                                    strokes: vec![Stroke {
                                        paint: Paint::solid(&color),
                                        width: 3.0,
                                        dash: Vec::new(),
                                        round: true,
                                    }],
                                    ..Node::new(Kind::Path, x, y, 1.0, 1.0)
                                };
                                if let Some(f) = frame_mut(e) {
                                    f.children.push(n);
                                }
                                e.pen = Some(Pen {
                                    id,
                                    pts: vec![Anchor {
                                        x,
                                        y,
                                        ..Anchor::default()
                                    }],
                                    closed: false,
                                });
                            }
                        }
                        pen_update(e);
                        e.drag = Some(Drag::Pen);
                    });
                    if ed(|e| e.pen.as_ref().is_some_and(|p| p.closed)) {
                        ed(|e| {
                            let id = e.pen.as_ref().map(|p| p.id.clone()).unwrap_or_default();
                            let color = e.color.clone();
                            if let Some(n) = top_mut(e, &id) {
                                n.fills = vec![Paint::solid(&color)];
                            }
                        });
                        finish_pen(app);
                        return;
                    }
                    show(app);
                    return;
                }
                't' => {
                    ed(|e| {
                        begin(e);
                        let mut n = make_shape(e, "text", x, y, 10.0, 10.0);
                        n.text = String::new();
                        if let Some(doc) = e.doc.as_ref() {
                            let mut probe = n.clone();
                            probe.text = "Текст".into();
                            if let Some((w, h)) = render::text_box(doc, &probe) {
                                (n.w, n.h) = (w, h);
                            }
                        }
                        let id = n.id.clone();
                        if let Some(f) = frame_mut(e) {
                            f.children.push(n);
                        }
                        e.sel = vec![id.clone()];
                        e.editing = Some(id);
                        e.tool = 'v';
                        commit(e);
                    });
                    show(app);
                    return;
                }
                'f' | 's' => {
                    ed(|e| {
                        begin(e);
                        let key = if tool == 'f' {
                            "frame".to_string()
                        } else {
                            e.shape.clone()
                        };
                        let n = make_shape(e, &key, x, y, 1.0, 1.0);
                        let id = n.id.clone();
                        if let Some(f) = frame_mut(e) {
                            f.children.push(n);
                        }
                        e.sel = vec![id.clone()];
                        e.drag = Some(Drag::Create { x0: x, y0: y, id });
                    });
                    show(app);
                    return;
                }
                _ => {}
            }
            let picked = ed(|e| frame(e).and_then(|f| hit(f, x, y)));
            match picked {
                Some(id) => ed(|e| {
                    if shift {
                        if let Some(i) = e.sel.iter().position(|s| *s == id) {
                            e.sel.remove(i);
                        } else {
                            e.sel.push(id.clone());
                        }
                    } else if !e.sel.contains(&id) {
                        e.sel = vec![id.clone()];
                    }
                    begin(e);
                    if alt {
                        let copies: Vec<Node> = frame(e)
                            .map(|f| {
                                e.sel
                                    .iter()
                                    .filter_map(|s| f.children.iter().find(|c| &c.id == s).cloned())
                                    .collect()
                            })
                            .unwrap_or_default();
                        let mut fresh = Vec::new();
                        for mut c in copies {
                            if c.component {
                                c.instance = std::mem::take(&mut c.id);
                                c.component = false;
                                c.children.clear();
                            }
                            c.id = new_id(e);
                            fresh.push(c.id.clone());
                            if let Some(f) = frame_mut(e) {
                                f.children.push(c);
                            }
                        }
                        e.sel = fresh;
                    }
                    let orig = frame(e)
                        .map(|f| {
                            e.sel
                                .iter()
                                .filter_map(|s| f.children.iter().find(|c| &c.id == s))
                                .map(|c| (c.id.clone(), c.x, c.y))
                                .collect()
                        })
                        .unwrap_or_default();
                    e.drag = Some(Drag::Move { x0: x, y0: y, orig });
                }),
                None => ed(|e| {
                    if !shift {
                        e.sel.clear();
                    }
                    e.drag = Some(Drag::Marquee { x0: x, y0: y });
                }),
            }
            show(app);
        }
        "dbl" => {
            let id = ed(|e| frame(e).and_then(|f| hit(f, x, y)));
            let is_text = ed(|e| {
                id.as_ref()
                    .and_then(|i| frame(e)?.children.iter().find(|c| &c.id == i))
                    .is_some_and(|n| n.kind == Kind::Text)
            });
            if is_text {
                ed(|e| {
                    e.editing = id.clone();
                    e.sel = id.into_iter().collect();
                });
                show(app);
            } else if let Some(id) =
                id.filter(|i| ed(|e| top_mut(e, i).is_some_and(|n| n.kind == Kind::Path)))
            {
                ed(|e| {
                    e.nodes = Some(id.clone());
                    e.sel = vec![id];
                    e.tool = 'v';
                });
                show(app);
            }
        }
        _ if kind.starts_with("pt:") => {
            let mut it = kind[3..]
                .split(':')
                .map(|v| v.parse::<usize>().unwrap_or(0));
            let (el, which) = (it.next().unwrap_or(0), it.next().unwrap_or(0));
            ed(|e| {
                begin(e);
                e.drag = Some(Drag::Point { el, which });
            });
        }
        _ if kind.starts_with("handle") => {
            let handle: u8 = kind[7..].parse().unwrap_or(4);
            ed(|e| {
                let Some(id) = e.sel.first().cloned() else {
                    return;
                };
                let Some(b) = frame(e)
                    .and_then(|f| f.children.iter().find(|c| c.id == id))
                    .map(|c| (c.x, c.y, c.w, c.h))
                else {
                    return;
                };
                begin(e);
                e.drag = Some(Drag::Resize {
                    handle,
                    x0: x,
                    y0: y,
                    id,
                    b,
                });
            });
        }
        "rotate" => ed(|e| {
            let Some(id) = e.sel.first().cloned() else {
                return;
            };
            let Some((cx, cy, r0)) = frame(e)
                .and_then(|f| f.children.iter().find(|c| c.id == id))
                .map(|c| (c.x + c.w / 2.0, c.y + c.h / 2.0, c.rot))
            else {
                return;
            };
            begin(e);
            e.drag = Some(Drag::Rotate {
                id,
                cx,
                cy,
                a0: geom::angle(cx, cy, x, y),
                r0,
            });
        }),
        "move" => {
            let Some(d) = ed(|e| e.drag.clone()) else {
                return;
            };
            match d {
                Drag::Pan { sx, sy, ox, oy } => ed(|e| {
                    e.ox = ox + vx - sx;
                    e.oy = oy + vy - sy;
                }),
                Drag::Move { x0, y0, orig } => ed(|e| {
                    let (mut dx, mut dy) = (x - x0, y - y0);
                    if shift {
                        if dx.abs() > dy.abs() {
                            dy = 0.0
                        } else {
                            dx = 0.0
                        }
                    }
                    let ids: Vec<String> = orig.iter().map(|o| o.0.clone()).collect();
                    let union = frame(e).map(|f| {
                        orig.iter()
                            .filter_map(|(id, ox, oy)| {
                                f.children.iter().find(|c| &c.id == id).map(|c| {
                                    let b = bounds(c);
                                    (b.0 - c.x + ox + dx, b.1 - c.y + oy + dy, b.2, b.3)
                                })
                            })
                            .fold((f32::MAX, f32::MAX, f32::MIN, f32::MIN), |a, b| {
                                (
                                    a.0.min(b.0),
                                    a.1.min(b.1),
                                    a.2.max(b.0 + b.2),
                                    a.3.max(b.1 + b.3),
                                )
                            })
                    });
                    if let Some(u) = union.filter(|u| u.0 < f32::MAX) {
                        let others = snap_others(e, &ids);
                        let (sx, sy, gx, gy) =
                            geom::snap((u.0, u.1, u.2 - u.0, u.3 - u.1), &others, 6.0 / e.zoom);
                        dx += sx;
                        dy += sy;
                        e.guides = (gx, gy);
                    }
                    let Some(f) = frame_mut(e) else { return };
                    for (id, ox, oy) in &orig {
                        if let Some(n) = f.children.iter_mut().find(|c| &c.id == id) {
                            n.x = (ox + dx).round();
                            n.y = (oy + dy).round();
                        }
                    }
                }),
                Drag::Resize {
                    handle,
                    x0,
                    y0,
                    id,
                    b,
                } => ed(|e| {
                    let (dx, dy) = (x - x0, y - y0);
                    let (mut nx, mut ny, mut nw, mut nh) = b;
                    if matches!(handle, 0 | 6 | 7) {
                        nx = b.0 + dx;
                        nw = b.2 - dx;
                    }
                    if matches!(handle, 2..=4) {
                        nw = b.2 + dx;
                    }
                    if matches!(handle, 0..=2) {
                        ny = b.1 + dy;
                        nh = b.3 - dy;
                    }
                    if matches!(handle, 4..=6) {
                        nh = b.3 + dy;
                    }
                    let lock =
                        shift || top_mut(e, &id).is_some_and(|n| n.kind == Kind::Image) && !shift;
                    if lock && b.2 > 0.0 && b.3 > 0.0 && matches!(handle, 0 | 2 | 4 | 6) {
                        let k = (nw / b.2).max(nh / b.3);
                        let (w2, h2) = (b.2 * k, b.3 * k);
                        if matches!(handle, 0 | 6) {
                            nx = b.0 + b.2 - w2;
                        }
                        if matches!(handle, 0 | 2) {
                            ny = b.1 + b.3 - h2;
                        }
                        (nw, nh) = (w2, h2);
                    }
                    if alt {
                        nx = b.0 + b.2 / 2.0 - nw / 2.0;
                        ny = b.1 + b.3 / 2.0 - nh / 2.0;
                    }
                    let Some(n) = top_mut(e, &id) else { return };
                    (n.x, n.y, n.w, n.h) = (
                        nx.round(),
                        ny.round(),
                        nw.abs().max(1.0).round(),
                        nh.abs().max(1.0).round(),
                    );
                    if n.kind == Kind::Text && matches!(handle, 2 | 3 | 4 | 0 | 6 | 7) {
                        n.wrap = true;
                        fit_texts(e, std::slice::from_ref(&id));
                    }
                }),
                Drag::Rotate { id, cx, cy, a0, r0 } => ed(|e| {
                    let mut r = r0 + geom::angle(cx, cy, x, y) - a0;
                    if shift {
                        r = (r / 15.0).round() * 15.0;
                    }
                    if let Some(n) = top_mut(e, &id) {
                        n.rot = r.rem_euclid(360.0);
                    }
                }),
                Drag::Create { x0, y0, id } => ed(|e| {
                    let others = snap_others(e, std::slice::from_ref(&id));
                    let (sx, sy, gx, gy) = geom::snap((x, y, 0.0, 0.0), &others, 6.0 / e.zoom);
                    let (x, y) = (x + sx, y + sy);
                    e.guides = (gx, gy);
                    let (mut w, mut h) = ((x - x0).abs(), (y - y0).abs());
                    let line = top_mut(e, &id).is_some_and(|n| n.kind == Kind::Line);
                    if shift && !line {
                        w = w.max(h);
                        h = w;
                    }
                    let Some(n) = top_mut(e, &id) else { return };
                    if line {
                        let (dx, dy) = (x - x0, y - y0);
                        let len = (dx * dx + dy * dy).sqrt().max(1.0);
                        let ang = if shift {
                            ((dy.atan2(dx).to_degrees() / 45.0).round() * 45.0).to_radians()
                        } else {
                            dy.atan2(dx)
                        };
                        n.w = len.round();
                        n.h = 0.0;
                        n.x = (x0 + len / 2.0 * ang.cos() - len / 2.0).round();
                        n.y = (y0 + len / 2.0 * ang.sin()).round();
                        n.rot = ang.to_degrees();
                    } else {
                        (n.x, n.y, n.w, n.h) = (
                            (if x < x0 { x0 - w } else { x0 }).round(),
                            (if y < y0 { y0 - h } else { y0 }).round(),
                            w.max(1.0).round(),
                            h.max(1.0).round(),
                        );
                    }
                }),
                Drag::Marquee { x0, y0 } => ed(|e| {
                    let (a, b, c, d) = (x0.min(x), y0.min(y), x0.max(x), y0.max(y));
                    let inside: Vec<String> = frame(e)
                        .map(|f| {
                            f.children
                                .iter()
                                .filter(|n| n.visible && !n.locked)
                                .filter(|n| {
                                    let (nx, ny, nw, nh) = bounds(n);
                                    nx < c && ny < d && nx + nw > a && ny + nh > b
                                })
                                .map(|n| n.id.clone())
                                .collect()
                        })
                        .unwrap_or_default();
                    e.sel = inside;
                }),
                Drag::Paint { id } => ed(|e| {
                    e.moves += 1;
                    e.stroke_pts.push((x, y));
                    e.stroke_pr.push(crate::pen::pressure());
                    let pts = e.stroke_pts.clone();
                    let b = Brush {
                        size: e.brush.size,
                        ..e.brush
                    };
                    let pr: Vec<f32> = e
                        .stroke_pr
                        .iter()
                        .copied()
                        .collect::<Option<Vec<f32>>>()
                        .unwrap_or_default();
                    let Some((d, nx, ny, w, h)) = brush::stroke_p(&pts, &pr, &b) else {
                        return;
                    };
                    let Some(n) = top_mut(e, &id) else { return };
                    (n.path, n.x, n.y, n.w, n.h, n.vw, n.vh) = (d, nx, ny, w, h, w, h);
                }),
                Drag::RPaint => ed(|e| {
                    let mut b = e.rbrush;
                    if let Some(p) = crate::pen::pressure() {
                        b.size = (b.size * (0.1 + 0.9 * p)).max(1.0);
                    }
                    let Some(l) = e.live.as_mut() else { return };
                    let k = 1.0 - b.smooth.clamp(0.0, 0.95);
                    let p = (x - l.ox, y - l.oy);
                    l.last = (
                        l.last.0 + (p.0 - l.last.0) * k,
                        l.last.1 + (p.1 - l.last.1) * k,
                    );
                    l.path.push(l.last);
                    let from = l.path.len() - 1;
                    let mut carry = l.carry;
                    raster::stroke(
                        &mut l.pix,
                        &l.path,
                        from,
                        &mut carry,
                        &b,
                        l.color,
                        l.erase,
                        l.lock,
                        l.mask.as_ref(),
                    );
                    l.carry = carry;
                }),
                Drag::Select { x0, y0, .. } => ed(|e| {
                    let mut x1 = x;
                    let mut y1 = y;
                    if shift && false {
                        x1 = x0;
                        y1 = y0;
                    }
                    e.sel_box = Some((x0, y0, x1, y1, e.sel_mode == 'o'));
                }),
                Drag::Lasso { .. } => ed(|e| e.lasso.push((x, y))),
                Drag::Point { el, which } => ed(|e| {
                    let Some(id) = e.nodes.clone() else { return };
                    let Some(n) = top_mut(e, &id) else { return };
                    if let Some(np) = move_point(n, el, which, x, y) {
                        *n = np;
                    }
                }),
                Drag::Erase => ed(|e| {
                    let gone = frame(e).and_then(|f| {
                        let r = 6.0 / e.zoom;
                        f.children
                            .iter()
                            .rev()
                            .filter(|c| c.kind == Kind::Path && !c.locked && c.visible)
                            .find(|c| {
                                [(0.0, 0.0), (r, 0.0), (-r, 0.0), (0.0, r), (0.0, -r)]
                                    .iter()
                                    .any(|(ex, ey)| {
                                        hit(
                                            &Node {
                                                children: vec![(*c).clone()],
                                                ..Node::default()
                                            },
                                            x + ex,
                                            y + ey,
                                        )
                                        .is_some()
                                    })
                            })
                            .map(|c| c.id.clone())
                    });
                    if let (Some(id), Some(f)) = (gone, frame_mut(e)) {
                        remove(f, &id);
                    }
                }),
                Drag::Pen => ed(|e| {
                    if let Some(pen) = e.pen.as_mut()
                        && let Some(a) = pen.pts.last_mut()
                    {
                        a.hout = (x - a.x, y - a.y);
                        if !alt {
                            a.hin = (a.x - x, a.y - y);
                        }
                    }
                    pen_update(e);
                }),
            }
            show(app);
            if let Some(n) = ed(|e| matches!(e.drag, Some(Drag::Paint { .. })).then_some(e.moves)) {
                let weak = app.as_weak();
                slint::Timer::single_shot(Duration::from_millis(550), move || {
                    let Some(app) = weak.upgrade() else { return };
                    if ed(|e| e.moves == n && matches!(e.drag, Some(Drag::Paint { .. }))) {
                        quick_shape(&app);
                    }
                });
            }
        }
        "up" => {
            let saved = ed(|e| {
                e.guides = (Vec::new(), Vec::new());
                let d = e.drag.take();
                match &d {
                    Some(Drag::Create { x0, y0, id }) => {
                        if (x - x0).abs() < 3.0
                            && (y - y0).abs() < 3.0
                            && let Some(n) = top_mut(e, id)
                        {
                            let (w, h) = match n.kind {
                                Kind::Line => (200.0, 0.0),
                                Kind::Frame => (400.0, 300.0),
                                _ => (200.0, 200.0),
                            };
                            (n.w, n.h) = (w, h);
                        }
                        e.tool = 'v';
                    }
                    Some(Drag::Pen) => return false,
                    Some(Drag::Paint { .. }) => e.stroke_pts.clear(),
                    Some(Drag::RPaint) => {
                        if let Some(mut l) = e.live.take() {
                            let p = (x - l.ox, y - l.oy);
                            for i in 1..=6 {
                                let t = i as f32 / 6.0;
                                l.path.push((
                                    l.last.0 + (p.0 - l.last.0) * t,
                                    l.last.1 + (p.1 - l.last.1) * t,
                                ));
                            }
                            let from = l.path.len() - 6;
                            let mut carry = l.carry;
                            raster::stroke(
                                &mut l.pix,
                                &l.path,
                                from,
                                &mut carry,
                                &e.rbrush,
                                l.color,
                                l.erase,
                                l.lock,
                                l.mask.as_ref(),
                            );
                            let id = l.id.clone();
                            save_layer(e, &id, l.pix);
                        }
                    }
                    Some(Drag::Select { add, .. }) => {
                        if let (Some((a, b, c, d, ell)), Some((fw, fh))) =
                            (e.sel_box.take(), frame(e).map(|f| (f.w as u32, f.h as u32)))
                        {
                            if (c - a).abs() < 2.0 && (d - b).abs() < 2.0 {
                                if !add {
                                    set_selection(e, None);
                                }
                            } else {
                                let mut m = if *add {
                                    e.selection.clone().unwrap_or_else(|| Mask::empty(fw, fh))
                                } else {
                                    Mask::empty(fw, fh)
                                };
                                if ell {
                                    m.ellipse(a, b, c, d, true)
                                } else {
                                    m.rect(a.min(c), b.min(d), a.max(c), b.max(d), true)
                                }
                                set_selection(e, Some(m));
                            }
                        }
                        return false;
                    }
                    Some(Drag::Lasso { add }) => {
                        let pts = std::mem::take(&mut e.lasso);
                        if let Some((fw, fh)) = frame(e).map(|f| (f.w as u32, f.h as u32))
                            && pts.len() > 2
                        {
                            let mut m = if *add {
                                e.selection.clone().unwrap_or_else(|| Mask::empty(fw, fh))
                            } else {
                                Mask::empty(fw, fh)
                            };
                            m.polygon(&pts, true);
                            set_selection(e, Some(m));
                        }
                        return false;
                    }
                    _ => {}
                }
                commit(e)
            });
            show(app);
            if saved {
                schedule_save(app);
            }
        }
        _ => {}
    }
}


fn fit_texts(e: &mut Ed, ids: &[String]) {
    let Some(doc) = e.doc.clone() else { return };
    let Some(f) = frame_mut(e) else { return };
    for id in ids {
        if let Some(n) = f
            .children
            .iter_mut()
            .find(|c| &c.id == id && c.kind == Kind::Text)
        {
            let mut probe = n.clone();
            if probe.text.is_empty() {
                probe.text = "Т".into();
            }
            if let Some((w, h)) = render::text_box(&doc, &probe) {
                (n.w, n.h) = (w, h);
            }
        }
    }
}

pub fn set_prop(app: &AppWindow, key: &str, value: &str) {
    let num = value.replace(',', ".").trim().parse::<f32>().ok();
    match (key, num) {
        ("brush-size", Some(v)) => {
            ed(|e| e.brush.size = v.clamp(0.5, 400.0));
            return show(app);
        }
        ("brush-smooth", Some(v)) => {
            ed(|e| e.brush.smooth = v.clamp(0.0, 0.95));
            return show(app);
        }
        ("brush-taper", Some(v)) => {
            ed(|e| e.brush.taper = v.clamp(0.0, 0.5));
            return show(app);
        }
        ("brush-opacity", Some(v)) => {
            ed(|e| e.brush_op = v.clamp(0.02, 1.0));
            return show(app);
        }
        ("color", _) => {
            ed(|e| e.color = value.trim().into());
            return show(app);
        }
        ("r-size", Some(v)) => {
            ed(|e| e.rbrush.size = v.clamp(1.0, 800.0));
            return show(app);
        }
        ("r-hard", Some(v)) => {
            ed(|e| e.rbrush.hard = v.clamp(0.0, 1.0));
            return show(app);
        }
        ("r-opacity", Some(v)) => {
            ed(|e| e.rbrush.opacity = v.clamp(0.01, 1.0));
            return show(app);
        }
        ("r-spacing", Some(v)) => {
            ed(|e| e.rbrush.spacing = v.clamp(0.02, 2.0));
            return show(app);
        }
        ("r-smooth", Some(v)) => {
            ed(|e| e.rbrush.smooth = v.clamp(0.0, 0.95));
            return show(app);
        }
        ("tol", Some(v)) => {
            ed(|e| e.tol = v.clamp(0.0, 255.0) as u8);
            return show(app);
        }
        (
            "adj-brightness" | "adj-contrast" | "adj-saturation" | "adj-hue" | "adj-sharpen"
            | "adj-invert",
            _,
        ) => {}
        _ => {}
    }
    apply_prop(app, key, value, true);
}

fn apply_prop(app: &AppWindow, key: &str, value: &str, commit_now: bool) {
    let num = value.replace(',', ".").trim().parse::<f32>().ok();
    let refit = matches!(
        key,
        "text" | "size" | "font" | "weight" | "line" | "tracking" | "italic" | "wrap"
    );
    let saved = ed(|e| {
        begin(e);
        let sel = e.sel.clone();
        let Some(f) = frame_mut(e) else { return false };
        let mut targets: Vec<&mut Node> = Vec::new();
        if sel.is_empty() {
            targets.push(f);
        } else {
            for c in f.children.iter_mut().filter(|c| sel.contains(&c.id)) {
                targets.push(c);
            }
        }
        for n in targets {
            prop_on(n, key, value, num);
        }
        if refit {
            fit_texts(e, &sel);
        }
        if let Some(fr) = frame_mut(e) {
            layout_all(fr);
        }
        commit_now && commit(e)
    });
    show(app);
    if saved {
        schedule_save(app);
    }
}

fn stroke(n: &mut Node) -> &mut Stroke {
    if n.strokes.is_empty() {
        n.strokes.push(Stroke {
            paint: Paint::solid("#16121f"),
            width: 2.0,
            dash: Vec::new(),
            round: false,
        });
    }
    &mut n.strokes[0]
}

fn shadow(n: &mut Node) -> &mut Effect {
    if let Some(i) = n.effects.iter().position(|x| x.kind == EffectKind::Shadow) {
        return &mut n.effects[i];
    }
    n.effects.push(Effect {
        kind: EffectKind::Shadow,
        x: 0.0,
        y: 12.0,
        blur: 32.0,
        color: "#00000055".into(),
    });
    let last = n.effects.len() - 1;
    &mut n.effects[last]
}

fn prop_on(n: &mut Node, key: &str, value: &str, num: Option<f32>) {
    if let Some(orig) = key.strip_prefix("over-text@") {
        if !n.instance.is_empty() {
            n.over.entry(orig.to_string()).or_default().text = Some(value.to_string());
        }
        return;
    }
    match (key, num) {
        ("dur", Some(v)) => n.dur = v.clamp(0.1, 120.0),
        ("fps", Some(v)) => n.fps = v.clamp(1.0, 60.0) as u32,
        ("x", Some(v)) => n.x = v,
        ("y", Some(v)) => n.y = v,
        ("w", Some(v)) => n.w = v.max(1.0),
        ("h", Some(v)) => n.h = v.max(0.0),
        ("rot", Some(v)) => n.rot = v.rem_euclid(360.0),
        ("opacity", Some(v)) => n.opacity = (v / 100.0).clamp(0.0, 1.0),
        ("radius", Some(v)) => n.radius = v.max(0.0),
        ("size", Some(v)) => n.size = v.clamp(4.0, 800.0),
        ("weight", Some(v)) => n.weight = (v as u16).clamp(100, 950),
        ("line", Some(v)) => n.line = v.clamp(0.5, 4.0),
        ("tracking", Some(v)) => n.tracking = (v / 100.0).clamp(-0.5, 2.0),
        ("sides", Some(v)) => n.sides = (v as u32).clamp(3, 60),
        ("star", Some(v)) => n.star = (v / 100.0).clamp(0.0, 1.0),
        ("stroke-w", Some(v)) => {
            if v <= 0.0 {
                n.strokes.clear();
            } else {
                stroke(n).width = v;
            }
        }
        ("name", _) => n.name = value.into(),
        ("text", _) => n.text = value.into(),
        ("font", _) => n.font = value.into(),
        ("italic", _) => n.italic = !n.italic,
        ("blend", _) => n.blend = serde_json::from_value(json!(value)).unwrap_or_default(),
        ("align", Some(v)) => {
            n.align = match v as i32 {
                1 => Align::Center,
                2 => Align::Right,
                _ => Align::Left,
            }
        }
        ("fill", _) => {
            let c = value.trim();
            if c.is_empty() {
                n.fills.clear();
            } else if n.fills.is_empty() {
                n.fills.push(Paint::solid(c));
            } else if n.fills[0].kind == PaintKind::Solid {
                n.fills[0].color = c.into();
            } else if let Some(s) = n.fills[0].stops.first_mut() {
                s.1 = c.into();
            }
        }
        ("fill2", _) => {
            if let Some(p) = n.fills.first_mut() {
                if p.stops.len() < 2 {
                    p.stops = vec![(0.0, p.color.clone()), (1.0, value.into())];
                } else {
                    p.stops[1].1 = value.into();
                }
            }
        }
        ("fill-kind", Some(v)) => {
            if n.fills.is_empty() {
                n.fills.push(Paint::solid("#7c5cff"));
            }
            let p = &mut n.fills[0];
            let first = if p.kind == PaintKind::Solid {
                p.color.clone()
            } else {
                p.stops.first().map(|s| s.1.clone()).unwrap_or_default()
            };
            match v as i32 {
                0 => {
                    p.kind = PaintKind::Solid;
                    p.color = first;
                }
                k => {
                    p.kind = if k == 1 {
                        PaintKind::Linear
                    } else {
                        PaintKind::Radial
                    };
                    if p.stops.len() < 2 {
                        p.stops = vec![(0.0, first), (1.0, "#ffffff".into())];
                    }
                }
            }
        }
        ("angle", Some(v)) => {
            if let Some(p) = n.fills.first_mut() {
                p.angle = v;
            }
        }
        ("stroke", _) => {
            let c = value.trim();
            if c.is_empty() {
                n.strokes.clear();
            } else {
                stroke(n).paint = Paint::solid(c);
            }
        }
        ("round", _) => {
            let s = stroke(n);
            s.round = !s.round;
        }
        ("dash", _) => {
            let s = stroke(n);
            s.dash = if s.dash.is_empty() {
                vec![s.width * 3.0, s.width * 2.0]
            } else {
                Vec::new()
            };
        }
        ("shadow", _) => {
            let had = n.effects.iter().any(|x| x.kind == EffectKind::Shadow);
            n.effects.retain(|x| x.kind != EffectKind::Shadow);
            if !had {
                shadow(n);
            }
        }
        ("shadow-x", Some(v)) => shadow(n).x = v,
        ("shadow-y", Some(v)) => shadow(n).y = v,
        ("shadow-blur", Some(v)) => shadow(n).blur = v.max(0.0),
        ("shadow-color", _) => shadow(n).color = value.into(),
        ("adj-brightness", Some(v)) => n.adjust.brightness = v.clamp(-100.0, 100.0),
        ("adj-contrast", Some(v)) => n.adjust.contrast = v.clamp(-100.0, 100.0),
        ("adj-saturation", Some(v)) => n.adjust.saturation = v.clamp(-100.0, 100.0),
        ("adj-hue", Some(v)) => n.adjust.hue = v.clamp(-180.0, 180.0),
        ("adj-sharpen", Some(v)) => n.adjust.sharpen = v.clamp(0.0, 100.0),
        ("adj-invert", _) => n.adjust.invert = !n.adjust.invert,
        ("adj-reset", _) => n.adjust = Default::default(),
        ("wrap", _) => n.wrap = !n.wrap,
        ("layout", _) => n.layout = value.into(),
        ("gap", Some(v)) => n.gap = v.max(0.0),
        ("pad", Some(v)) => n.pad = v.max(0.0),
        ("lalign", _) => n.lalign = value.into(),
        ("hug", _) => n.hug = !n.hug,
        ("boolean", _) => n.boolean = value.into(),
        ("blur", Some(v)) => {
            n.effects.retain(|x| x.kind != EffectKind::Blur);
            if v > 0.0 {
                n.effects.push(Effect {
                    kind: EffectKind::Blur,
                    blur: v,
                    ..Effect::default()
                });
            }
        }
        _ => {}
    }
}

#[cfg(test)]
mod tests {
    use super::super::save::{Answer, answer};
    use super::*;

    #[test]
    fn late_assist_cannot_replace_a_different_frame_or_a_reopened_document() {
        let mut e = Ed {
            doc: Some(Document::default()),
            ..Ed::default()
        };
        let ticket = Target::current(&e);
        assert!(ticket.accepts(&e));
        e.frame = 1;
        assert!(!ticket.accepts(&e));
        e.frame = 0;
        e.session += 1;
        assert!(!ticket.accepts(&e));
        let ticket = Target::current(&e);
        e.writes.changed();
        assert!(!ticket.accepts(&e));
        e.writes.closing = true;
        assert!(!Target::current(&e).accepts(&e));
    }

    #[test]
    fn history_never_restores_an_old_storage_revision() {
        let mut e = Ed {
            doc: Some(Document {
                updated: 20.0,
                title: "second".into(),
                ..Document::default()
            }),
            ..Ed::default()
        };
        e.undo.push(Document {
            updated: 10.0,
            title: "first".into(),
            ..Document::default()
        });
        step(&mut e, true);
        assert_eq!(e.doc.as_ref().unwrap().title, "first");
        assert_eq!(e.doc.as_ref().unwrap().updated, 20.0);
        e.doc.as_mut().unwrap().updated = 30.0;
        step(&mut e, false);
        assert_eq!(e.doc.as_ref().unwrap().title, "second");
        assert_eq!(e.doc.as_ref().unwrap().updated, 30.0);
    }

    #[test]
    fn missing_revision_or_error_cannot_confirm_a_write() {
        for reply in [
            json!({"saved":true}),
            json!({"saved":false, "updated":11.0, "error":"quota"}),
        ] {
            let mut doc = Document {
                updated: 10.0,
                ..Document::default()
            };
            assert!(matches!(answer(&reply, &mut doc), Answer::Failed(_)));
            assert_eq!(doc.updated, 10.0);
        }
    }

    #[test]
    fn explicit_conflict_identifies_revision_for_comparison() {
        let mut doc = Document {
            updated: 10.0,
            ..Document::default()
        };
        let conflict = json!({"saved": false, "conflict": true, "result": "Документ изменили в другом месте — открой заново.", "updated": 12.5});
        assert_eq!(answer(&conflict, &mut doc), Answer::Retry);
        assert_eq!(doc.updated, 12.5);
        assert_eq!(
            answer(&json!({"saved": true, "updated": 13.0}), &mut doc),
            Answer::Saved
        );
        assert_eq!(doc.updated, 13.0);
        assert_eq!(
            answer(&json!({"saved": false, "result": "плохой кадр"}), &mut doc),
            Answer::Failed("плохой кадр".into())
        );
    }

    #[test]
    fn hit_testing_respects_rotation_order_and_shape() {
        let mut f = Node::new(Kind::Frame, 0.0, 0.0, 400.0, 400.0);
        f.children.push(Node {
            id: "a".into(),
            ..Node::new(Kind::Rect, 100.0, 100.0, 100.0, 100.0)
        });
        f.children.push(Node {
            id: "b".into(),
            rot: 45.0,
            ..Node::new(Kind::Rect, 100.0, 100.0, 100.0, 100.0)
        });
        assert_eq!(hit(&f, 150.0, 150.0).as_deref(), Some("b"), "сверху — b");
        assert_eq!(
            hit(&f, 103.0, 103.0).as_deref(),
            Some("a"),
            "угол ромба мимо — под ним a"
        );
        assert_eq!(hit(&f, 300.0, 300.0), None);
        let (x, _, w, _) = bounds(&f.children[1]);
        assert!(
            (w - 141.4).abs() < 0.5 && (x - 79.3).abs() < 0.5,
            "рамка ромба: {x} {w}"
        );
        let (d, sx, sy, sw, sh) = brush::stroke(
            &[(250.0, 250.0), (350.0, 350.0)],
            &Brush {
                size: 10.0,
                smooth: 0.0,
                taper: 0.0,
                speed: 0.0,
            },
        )
        .unwrap();
        f.children.push(Node {
            id: "s".into(),
            path: d,
            vw: sw,
            vh: sh,
            fills: vec![Paint::solid("#000")],
            ..Node::new(Kind::Path, sx, sy, sw, sh)
        });
        assert_eq!(hit(&f, 300.0, 300.0).as_deref(), Some("s"), "по штриху");
        assert_eq!(hit(&f, 340.0, 260.0), None, "угол рамки штриха — мимо");
    }

    #[test]
    fn inspector_fields_change_the_node() {
        let mut n = Node::new(Kind::Rect, 0.0, 0.0, 10.0, 10.0).with_fill("#ff0000");
        prop_on(&mut n, "fill-kind", "1", Some(1.0));
        assert_eq!(
            (n.fills[0].kind, n.fills[0].stops[0].1.as_str()),
            (PaintKind::Linear, "#ff0000")
        );
        prop_on(&mut n, "fill2", "#0000ff", None);
        assert_eq!(n.fills[0].stops[1].1, "#0000ff");
        prop_on(&mut n, "shadow-blur", "20", Some(20.0));
        assert_eq!(n.effects[0].blur, 20.0);
        prop_on(&mut n, "blend", "color_dodge", None);
        assert_eq!(n.blend, Blend::ColorDodge);
        prop_on(&mut n, "opacity", "40", Some(40.0));
        assert!((n.opacity - 0.4).abs() < 1e-6);
        prop_on(&mut n, "stroke-w", "0", Some(0.0));
        assert!(n.strokes.is_empty());
    }
}
