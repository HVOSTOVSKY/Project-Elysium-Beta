
use std::fmt::Write as _;
use std::path::Path;
use std::sync::{Arc, OnceLock};

use resvg::tiny_skia;
use resvg::usvg;

use super::doc::{Align, Document, EffectKind, Kind, Node, Paint, PaintKind};

pub fn fonts() -> Arc<usvg::fontdb::Database> {
    static DB: OnceLock<Arc<usvg::fontdb::Database>> = OnceLock::new();
    DB.get_or_init(|| {
        let mut db = usvg::fontdb::Database::new();
        for &bytes in super::embedded_fonts() {
            db.load_font_data(bytes.to_vec());
        }
        for d in super::font_dirs() {
            load_dir(&mut db, &d, 0);
        }
        db.set_sans_serif_family("Onest");
        db.set_serif_family("PT Serif");
        Arc::new(db)
    })
    .clone()
}

fn load_dir(db: &mut usvg::fontdb::Database, dir: &Path, depth: usize) {
    let Ok(rd) = std::fs::read_dir(dir) else {
        return;
    };
    for e in rd.flatten() {
        let p = e.path();
        if p.is_dir() && depth < 4 {
            load_dir(db, &p, depth + 1);
            continue;
        }
        let ext = p
            .extension()
            .and_then(|x| x.to_str())
            .unwrap_or("")
            .to_lowercase();
        let small = e.metadata().is_ok_and(|m| m.len() < 30 << 20);
        if matches!(ext.as_str(), "ttf" | "otf" | "ttc")
            && small
            && let Ok(data) = std::fs::read(&p)
        {
            db.load_font_data(data);
        }
    }
}

fn color(doc: &Document, c: &str) -> (String, f32) {
    let c = doc.color(c);
    let hex = c.trim_start_matches('#');
    match hex.len() {
        8 => (
            format!("#{}", &hex[..6]),
            u8::from_str_radix(&hex[6..], 16).map_or(1.0, |a| a as f32 / 255.0),
        ),
        6 | 3 => (format!("#{hex}"), 1.0),
        _ => ("#000000".into(), if c.is_empty() { 0.0 } else { 1.0 }),
    }
}

fn esc(s: &str) -> String {
    s.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
}

struct Svg<'a> {
    doc: &'a Document,
    assets: Option<&'a Path>,
    defs: String,
    body: String,
    next: usize,
}

impl Svg<'_> {
    fn id(&mut self, kind: &str) -> String {
        self.next += 1;
        format!("{kind}{}", self.next)
    }

    fn paint(&mut self, p: &Paint, attr: &str) -> String {
        match p.kind {
            PaintKind::Solid => {
                let (c, a) = color(self.doc, &p.color);
                format!(r#" {attr}="{c}" {attr}-opacity="{}""#, a * p.opacity)
            }
            PaintKind::Linear | PaintKind::Radial => {
                let id = self.id("g");
                let stops: String = p
                    .stops
                    .iter()
                    .map(|(at, c)| {
                        let (c, a) = color(self.doc, c);
                        format!(
                            r#"<stop offset="{}" stop-color="{c}" stop-opacity="{a}"/>"#,
                            at.clamp(0.0, 1.0)
                        )
                    })
                    .collect();
                if p.kind == PaintKind::Linear {
                    let (s, c) = p.angle.to_radians().sin_cos();
                    let _ = write!(
                        self.defs,
                        r#"<linearGradient id="{id}" x1="{}" y1="{}" x2="{}" y2="{}">{stops}</linearGradient>"#,
                        0.5 - c * 0.5,
                        0.5 - s * 0.5,
                        0.5 + c * 0.5,
                        0.5 + s * 0.5
                    );
                } else {
                    let _ = write!(
                        self.defs,
                        r#"<radialGradient id="{id}" cx="0.5" cy="0.5" r="0.5">{stops}</radialGradient>"#
                    );
                }
                format!(r#" {attr}="url(#{id})" {attr}-opacity="{}""#, p.opacity)
            }
        }
    }

    fn filter(&mut self, n: &Node) -> String {
        if n.effects.is_empty() && n.adjust.is_none() {
            return String::new();
        }
        let id = self.id("f");
        let m = n
            .effects
            .iter()
            .map(|e| e.x.abs().max(e.y.abs()) + e.blur * 1.5 + 2.0)
            .fold(0.0f32, f32::max);
        let mut f = format!(
            r#"<filter id="{id}" filterUnits="userSpaceOnUse" x="{}" y="{}" width="{}" height="{}">"#,
            -m,
            -m,
            n.w + 2.0 * m,
            n.h + 2.0 * m
        );
        for e in &n.effects {
            match e.kind {
                EffectKind::Shadow => {
                    let (c, a) = color(
                        self.doc,
                        if e.color.is_empty() {
                            "#00000066"
                        } else {
                            &e.color
                        },
                    );
                    let _ = write!(
                        f,
                        r#"<feDropShadow dx="{}" dy="{}" stdDeviation="{}" flood-color="{c}" flood-opacity="{a}"/>"#,
                        e.x,
                        e.y,
                        e.blur / 2.0
                    );
                }
                EffectKind::Blur => {
                    let _ = write!(f, r#"<feGaussianBlur stdDeviation="{}"/>"#, e.blur / 2.0);
                }
            }
        }
        let a = &n.adjust;
        if !a.is_none() {
            if a.hue.abs() > 0.01 {
                let _ = write!(f, r#"<feColorMatrix type="hueRotate" values="{}"/>"#, a.hue);
            }
            if a.saturation.abs() > 0.01 {
                let _ = write!(
                    f,
                    r#"<feColorMatrix type="saturate" values="{}"/>"#,
                    (1.0 + a.saturation / 100.0).max(0.0)
                );
            }
            if a.brightness.abs() > 0.01 || a.contrast.abs() > 0.01 {
                let slope = (1.0 + a.contrast / 100.0).max(0.0);
                let icpt = 0.5 * (1.0 - slope) + a.brightness / 200.0;
                let _ = write!(
                    f,
                    r#"<feComponentTransfer><feFuncR type="linear" slope="{slope}" intercept="{icpt}"/><feFuncG type="linear" slope="{slope}" intercept="{icpt}"/><feFuncB type="linear" slope="{slope}" intercept="{icpt}"/></feComponentTransfer>"#
                );
            }
            if a.invert {
                f.push_str(r#"<feComponentTransfer><feFuncR type="table" tableValues="1 0"/><feFuncG type="table" tableValues="1 0"/><feFuncB type="table" tableValues="1 0"/></feComponentTransfer>"#);
            }
            if a.sharpen > 0.01 {
                let k = a.sharpen / 100.0;
                let _ = write!(
                    f,
                    r#"<feConvolveMatrix order="3" kernelMatrix="0 {m} 0 {m} {c} {m} 0 {m} 0" preserveAlpha="true"/>"#,
                    m = -k,
                    c = 1.0 + 4.0 * k
                );
            }
        }
        f.push_str("</filter>");
        self.defs.push_str(&f);
        format!(r#" filter="url(#{id})""#)
    }

    fn shape(&mut self, n: &Node, geom: &str) {
        for p in &n.fills {
            let a = self.paint(p, "fill");
            let _ = write!(self.body, "<{geom}{a}/>");
        }
        for s in &n.strokes {
            let a = self.paint(&s.paint, "stroke");
            let dash = if s.dash.is_empty() {
                String::new()
            } else {
                format!(
                    r#" stroke-dasharray="{}""#,
                    s.dash
                        .iter()
                        .map(|d| d.to_string())
                        .collect::<Vec<_>>()
                        .join(" ")
                )
            };
            let cap = if s.round {
                r#" stroke-linecap="round" stroke-linejoin="round""#
            } else {
                ""
            };
            let _ = write!(
                self.body,
                r#"<{geom} fill="none"{a} stroke-width="{}"{dash}{cap}/>"#,
                s.width
            );
        }
    }

    fn node(&mut self, n: &Node) {
        if !n.visible {
            return;
        }
        let (cx, cy) = (n.w / 2.0, n.h / 2.0);
        let rot = if n.rot.abs() > 1e-4 {
            format!(" rotate({} {cx} {cy})", n.rot)
        } else {
            String::new()
        };
        let filter = self.filter(n);
        let blend = if n.blend.css() == "normal" {
            String::new()
        } else {
            format!(r#" style="mix-blend-mode:{}""#, n.blend.css())
        };
        let _ = write!(
            self.body,
            r#"<g id="n-{}" transform="translate({} {}){rot}" opacity="{}"{filter}{blend}>"#,
            esc(&n.id),
            n.x,
            n.y,
            n.opacity.clamp(0.0, 1.0)
        );
        let masked = !n.mask.is_empty()
            && match self
                .assets
                .and_then(|a| super::assets::existing(a, &n.mask))
            {
                Some(file) => {
                    let id = self.id("lm");
                    let _ = write!(
                        self.defs,
                        r#"<mask id="{id}" mask-type="alpha" maskUnits="userSpaceOnUse" x="0" y="0" width="{}" height="{}"><image width="{}" height="{}" preserveAspectRatio="none" href="{}"/></mask>"#,
                        n.w,
                        n.h,
                        n.w,
                        n.h,
                        esc(&file.to_string_lossy())
                    );
                    let _ = write!(self.body, r#"<g mask="url(#{id})">"#);
                    true
                }
                None => false,
            };
        match n.kind {
            Kind::Frame | Kind::Rect => {
                let geom = format!(r#"rect width="{}" height="{}" rx="{}""#, n.w, n.h, n.radius);
                self.shape(n, &geom);
                if n.kind == Kind::Frame && !n.children.is_empty() {
                    let id = self.id("c");
                    let _ = write!(
                        self.defs,
                        r#"<clipPath id="{id}"><rect width="{}" height="{}" rx="{}"/></clipPath>"#,
                        n.w, n.h, n.radius
                    );
                    let _ = write!(self.body, r#"<g clip-path="url(#{id})">"#);
                    self.children(&n.children);
                    self.body.push_str("</g>");
                }
            }
            Kind::Group if !n.boolean.is_empty() => self.boolean(n),
            Kind::Group => self.children(&n.children),
            Kind::Ellipse => {
                let geom = format!(r#"ellipse cx="{cx}" cy="{cy}" rx="{cx}" ry="{cy}""#);
                self.shape(n, &geom);
            }
            Kind::Line => {
                let geom = format!(r#"line x1="0" y1="0" x2="{}" y2="{}""#, n.w, n.h);
                self.shape(n, &geom);
            }
            Kind::Polygon => {
                let sides = n.sides.max(3) as usize;
                let star = n.star > 0.01 && n.star < 0.99;
                let count = if star { sides * 2 } else { sides };
                let pts: Vec<String> = (0..count)
                    .map(|i| {
                        let k = if star && i % 2 == 1 { n.star } else { 1.0 };
                        let a = std::f32::consts::TAU * i as f32 / count as f32
                            - std::f32::consts::FRAC_PI_2;
                        format!("{},{}", cx + cx * k * a.cos(), cy + cy * k * a.sin())
                    })
                    .collect();
                let geom = format!(r#"polygon points="{}""#, pts.join(" "));
                self.shape(n, &geom);
            }
            Kind::Path => {
                let d = super::brush::fit_path(&n.path, n.vw, n.vh, n.w, n.h);
                let rule = if n.evenodd {
                    r#" fill-rule="evenodd""#
                } else {
                    ""
                };
                let geom = format!(r#"path d="{}"{rule}"#, esc(&d));
                self.shape(n, &geom);
            }
            Kind::Text => self.text(n),
            Kind::Image => {
                if let Some(file) = self
                    .assets
                    .and_then(|a| super::assets::existing(a, &n.image))
                {
                    let _ = write!(
                        self.body,
                        r#"<image width="{}" height="{}" preserveAspectRatio="xMidYMid slice" href="{}"/>"#,
                        n.w,
                        n.h,
                        esc(&file.to_string_lossy())
                    );
                } else {
                    let _ = write!(
                        self.body,
                        r##"<rect width="{}" height="{}" fill="#808080" fill-opacity="0.25"/>"##,
                        n.w, n.h
                    );
                }
            }
        }
        if masked {
            self.body.push_str("</g>");
        }
        self.body.push_str("</g>");
    }

    fn sub(&mut self, f: impl FnOnce(&mut Self)) -> String {
        let saved = std::mem::take(&mut self.body);
        f(self);
        std::mem::replace(&mut self.body, saved)
    }

    fn boolean(&mut self, g: &Node) {
        let kids: Vec<&Node> = g.children.iter().filter(|c| c.visible).collect();
        let Some(first) = kids.first() else { return };
        let dressed = |n: &Node| {
            let mut c = n.clone();
            c.fills = first.fills.clone();
            c.strokes = first.strokes.clone();
            c.effects.clear();
            c.opacity = 1.0;
            c
        };
        let silhouette = |n: &Node, color: &str| {
            let mut c = n.clone();
            c.fills = vec![Paint::solid(color)];
            c.strokes.clear();
            c.effects.clear();
            c.opacity = 1.0;
            c.adjust = Default::default();
            c
        };
        const BIG: &str =
            r##"<rect x="-100000" y="-100000" width="200000" height="200000" fill="#ffffff"/>"##;
        let mask = |s: &mut Self, body: String| {
            let id = s.id("b");
            let _ = write!(
                s.defs,
                r#"<mask id="{id}" maskUnits="userSpaceOnUse" x="-100000" y="-100000" width="200000" height="200000">{body}</mask>"#
            );
            id
        };
        match g.boolean.as_str() {
            "subtract" => {
                let cut = self.sub(|s| {
                    for k in &kids[1..] {
                        s.node(&silhouette(k, "#000000"));
                    }
                });
                let id = mask(self, format!("{BIG}{cut}"));
                let _ = write!(self.body, r#"<g mask="url(#{id})">"#);
                self.node(&dressed(first));
                self.body.push_str("</g>");
            }
            "intersect" => {
                let mut opened = 0;
                for k in &kids[1..] {
                    let keep = self.sub(|s| s.node(&silhouette(k, "#ffffff")));
                    let id = mask(self, keep);
                    let _ = write!(self.body, r#"<g mask="url(#{id})">"#);
                    opened += 1;
                }
                self.node(&dressed(first));
                for _ in 0..opened {
                    self.body.push_str("</g>");
                }
            }
            "exclude" if kids.len() >= 2 => {
                for (i, k) in kids.iter().enumerate() {
                    let others = self.sub(|s| {
                        for (j, o) in kids.iter().enumerate() {
                            if j != i {
                                s.node(&silhouette(o, "#000000"));
                            }
                        }
                    });
                    let id = mask(self, format!("{BIG}{others}"));
                    let _ = write!(self.body, r#"<g mask="url(#{id})">"#);
                    self.node(&dressed(k));
                    self.body.push_str("</g>");
                }
            }
            _ => {
                for k in &kids {
                    self.node(&dressed(k));
                }
            }
        }
    }

    fn children(&mut self, kids: &[Node]) {
        for (i, c) in kids.iter().enumerate() {
            let base = if c.clip {
                kids[..i].iter().rev().find(|b| !b.clip && b.visible)
            } else {
                None
            };
            match base {
                Some(b) if !b.id.is_empty() => {
                    let id = self.id("m");
                    let _ = write!(
                        self.defs,
                        r##"<mask id="{id}" mask-type="alpha" maskUnits="userSpaceOnUse" x="-100000" y="-100000" width="200000" height="200000"><use href="#n-{}"/></mask>"##,
                        esc(&b.id)
                    );
                    let _ = write!(self.body, r#"<g mask="url(#{id})">"#);
                    self.node(c);
                    self.body.push_str("</g>");
                }
                _ => self.node(c),
            }
        }
    }

    fn text(&mut self, n: &Node) {
        let size = if n.size > 0.0 { n.size } else { 16.0 };
        let line = size * if n.line > 0.0 { n.line } else { 1.25 };
        let (anchor, x) = match n.align {
            Align::Left => ("start", 0.0),
            Align::Center => ("middle", n.w / 2.0),
            Align::Right => ("end", n.w),
        };
        let family = if n.font.is_empty() { "Onest" } else { &n.font };
        let fill = n
            .fills
            .first()
            .cloned()
            .unwrap_or_else(|| Paint::solid("#000000"));
        let a = self.paint(&fill, "fill");
        let _ = write!(
            self.body,
            r#"<text font-family="{}" font-size="{size}" font-weight="{}" font-style="{}" text-anchor="{anchor}" letter-spacing="{}"{a}>"#,
            esc(family),
            if n.weight > 0 { n.weight } else { 400 },
            if n.italic { "italic" } else { "normal" },
            n.tracking * size
        );
        let lines: Vec<String> = if n.wrap && n.w > 1.0 {
            wrap_lines(n)
        } else {
            n.text.split('\n').map(str::to_string).collect()
        };
        for (i, l) in lines.iter().enumerate() {
            let _ = write!(
                self.body,
                r#"<tspan x="{x}" y="{}">{}</tspan>"#,
                size * 0.8 + line * i as f32,
                esc(l)
            );
            let _ = &lines;
        }
        self.body.push_str("</text>");
    }
}

pub fn to_svg(doc: &Document, frame: &Node, assets: Option<&Path>) -> String {
    let mut s = Svg {
        doc,
        assets,
        defs: String::new(),
        body: String::new(),
        next: 0,
    };
    let mut root = frame.clone();
    (root.x, root.y, root.rot) = (0.0, 0.0, 0.0);
    s.node(&root);
    let _ = &root;
    format!(
        r#"<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="{w}" height="{h}" viewBox="0 0 {w} {h}"><defs>{}</defs>{}</svg>"#,
        s.defs,
        s.body,
        w = frame.w.max(1.0),
        h = frame.h.max(1.0)
    )
}

pub fn render(
    doc: &Document,
    frame: &Node,
    scale: f32,
    assets: Option<&Path>,
) -> Result<tiny_skia::Pixmap, String> {
    let svg = to_svg(doc, frame, assets);
    let opt = usvg::Options {
        fontdb: fonts(),
        resources_dir: assets.map(Path::to_path_buf),
        ..usvg::Options::default()
    };
    let tree = usvg::Tree::from_str(&svg, &opt).map_err(|e| format!("рендер: {e}"))?;
    let (w, h) = (
        (frame.w * scale).ceil().max(1.0) as u32,
        (frame.h * scale).ceil().max(1.0) as u32,
    );
    let mut pix = tiny_skia::Pixmap::new(w, h).ok_or("кадр слишком большой")?;
    resvg::render(
        &tree,
        tiny_skia::Transform::from_scale(scale, scale),
        &mut pix.as_mut(),
    );
    Ok(pix)
}

fn measure(n: &Node, line: &str) -> f32 {
    use std::collections::HashMap;
    use std::sync::Mutex;
    static CACHE: Mutex<Option<HashMap<String, f32>>> = Mutex::new(None);
    let key = format!(
        "{}|{}|{}|{}|{}|{line}",
        n.font, n.size, n.weight, n.italic, n.tracking
    );
    if let Some(v) = CACHE.lock().unwrap().as_ref().and_then(|c| c.get(&key)) {
        return *v;
    }
    let mut t = n.clone();
    (t.x, t.y, t.rot, t.align, t.wrap, t.text) =
        (0.0, 0.0, 0.0, Align::Left, false, line.to_string());
    t.effects.clear();
    let probe = Node {
        children: vec![t],
        ..Node::new(Kind::Frame, 0.0, 0.0, 20_000.0, 2_000.0)
    };
    let svg = to_svg(&Document::default(), &probe, None);
    let opt = usvg::Options {
        fontdb: fonts(),
        ..usvg::Options::default()
    };
    let w = usvg::Tree::from_str(&svg, &opt)
        .map(|t| t.root().abs_bounding_box().right())
        .unwrap_or(line.chars().count() as f32 * n.size * 0.5);
    let mut g = CACHE.lock().unwrap();
    let c = g.get_or_insert_with(HashMap::new);
    if c.len() > 20_000 {
        c.clear();
    }
    c.insert(key, w);
    w
}

pub fn wrap_lines(n: &Node) -> Vec<String> {
    let mut out = Vec::new();
    for para in n.text.split('\n') {
        let mut cur = String::new();
        for word in para.split(' ') {
            let next = if cur.is_empty() {
                word.to_string()
            } else {
                format!("{cur} {word}")
            };
            if !cur.is_empty() && measure(n, &next) > n.w {
                out.push(std::mem::take(&mut cur));
                cur = word.to_string();
            } else {
                cur = next;
            }
        }
        out.push(cur);
    }
    out
}

pub fn text_box(doc: &Document, n: &Node) -> Option<(f32, f32)> {
    let mut t = n.clone();
    (t.x, t.y, t.rot, t.align) = (0.0, 0.0, 0.0, Align::Left);
    t.effects.clear();
    let probe = Node {
        children: vec![t],
        ..Node::new(Kind::Frame, 0.0, 0.0, 20_000.0, 20_000.0)
    };
    let svg = to_svg(doc, &probe, None);
    let opt = usvg::Options {
        fontdb: fonts(),
        ..usvg::Options::default()
    };
    let tree = usvg::Tree::from_str(&svg, &opt).ok()?;
    let b = tree.root().abs_bounding_box();
    let size = if n.size > 0.0 { n.size } else { 16.0 };
    let line = size * if n.line > 0.0 { n.line } else { 1.25 };
    if n.wrap && n.w > 1.0 {
        let k = wrap_lines(n).len().max(1) as f32;
        return Some((n.w, (line * (k - 1.0) + size * 1.2).ceil()));
    }
    let lines = n.text.split('\n').count().max(1) as f32;
    (b.width() > 0.0).then(|| {
        (
            (b.right() + size * 0.05).ceil(),
            (line * (lines - 1.0) + size * 1.2).ceil(),
        )
    })
}

pub fn png(
    doc: &Document,
    frame: &Node,
    scale: f32,
    assets: Option<&Path>,
) -> Result<Vec<u8>, String> {
    render(doc, frame, scale, assets)?
        .encode_png()
        .map_err(|e| e.to_string())
}

pub fn png_file(src: &Path, out: &Path, scale: f32) -> Result<(), String> {
    let raw = std::fs::read_to_string(src).map_err(|e| format!("{}: {e}", src.display()))?;
    let doc: Document =
        serde_json::from_str(&raw).map_err(|e| format!("документ не прочитался: {e}"))?;
    let frame = doc
        .pages
        .first()
        .and_then(|p| p.frames.first())
        .ok_or("в документе нет кадра")?;
    let assets = src.parent().map(|d| d.join("assets"));
    let bytes = png(&doc, frame, scale, assets.as_deref())?;
    std::fs::write(out, bytes).map_err(|e| format!("{}: {e}", out.display()))
}

#[cfg(test)]
mod tests {
    use super::super::doc::{Effect, Page, Stroke};
    use super::*;

    fn doc(frame: Node) -> Document {
        Document {
            pages: vec![Page {
                name: "1".into(),
                frames: vec![frame],
            }],
            colors: vec![("accent".into(), "#0000ff".into())],
            ..Document::default()
        }
    }

    fn px(p: &tiny_skia::Pixmap, x: u32, y: u32) -> (u8, u8, u8, u8) {
        let c = p.pixel(x, y).unwrap().demultiply();
        (c.red(), c.green(), c.blue(), c.alpha())
    }

    fn frame(children: Vec<Node>) -> Node {
        Node {
            children,
            ..Node::new(Kind::Frame, 0.0, 0.0, 100.0, 100.0).with_fill("#ff0000")
        }
    }

    fn draw(children: Vec<Node>) -> tiny_skia::Pixmap {
        let d = doc(frame(children));
        render(&d, &d.pages[0].frames[0], 1.0, None).unwrap()
    }

    #[test]
    fn shapes_land_where_the_document_says() {
        let p = draw(vec![
            Node::new(Kind::Rect, 10.0, 10.0, 30.0, 30.0).with_fill("accent"),
        ]);
        assert_eq!(px(&p, 20, 20), (0, 0, 255, 255));
        assert_eq!(px(&p, 80, 80), (255, 0, 0, 255));
        let p = draw(vec![
            Node::new(Kind::Ellipse, 0.0, 0.0, 100.0, 100.0).with_fill("#00ff00"),
        ]);
        assert_eq!(px(&p, 50, 50).1, 255);
        assert_eq!(px(&p, 3, 3), (255, 0, 0, 255), "угол рамки эллипса — фон");
        let p = draw(vec![Node {
            rot: 45.0,
            ..Node::new(Kind::Rect, 30.0, 30.0, 40.0, 40.0).with_fill("#00ff00")
        }]);
        assert_eq!(
            px(&p, 32, 32),
            (255, 0, 0, 255),
            "угол повёрнутого квадрата ушёл"
        );
        assert_eq!(px(&p, 50, 23).1, 255, "а вершина ромба вышла вверх");
        let g = Node {
            kind: Kind::Group,
            x: 50.0,
            y: 50.0,
            children: vec![Node::new(Kind::Rect, 0.0, 0.0, 10.0, 10.0).with_fill("#00ff00")],
            ..Node::default()
        };
        let p = draw(vec![g]);
        assert_eq!(px(&p, 55, 55).1, 255);
        assert_eq!(px(&p, 5, 5), (255, 0, 0, 255));
        let inner = Node {
            children: vec![Node::new(Kind::Rect, 0.0, 0.0, 100.0, 100.0).with_fill("#00ff00")],
            ..Node::new(Kind::Frame, 60.0, 60.0, 20.0, 20.0)
        };
        let p = draw(vec![inner]);
        assert_eq!(px(&p, 70, 70).1, 255);
        assert_eq!(
            px(&p, 90, 90),
            (255, 0, 0, 255),
            "вложенный кадр обрезал ребёнка"
        );
    }

    #[test]
    fn paints_and_effects_render() {
        let grad = Node {
            fills: vec![Paint {
                kind: PaintKind::Linear,
                stops: vec![(0.0, "#000000".into()), (1.0, "#ffffff".into())],
                ..Paint::solid("")
            }],
            ..Node::new(Kind::Rect, 0.0, 0.0, 100.0, 100.0)
        };
        let p = draw(vec![grad]);
        assert!(
            px(&p, 5, 50).0 < 40 && px(&p, 95, 50).0 > 215,
            "градиент слева направо"
        );
        let half = Node {
            opacity: 0.5,
            ..Node::new(Kind::Rect, 0.0, 0.0, 100.0, 100.0).with_fill("#0000ff")
        };
        let p = draw(vec![half]);
        let (r, _, b, _) = px(&p, 50, 50);
        assert!(
            (120..=135).contains(&r) && (120..=135).contains(&b),
            "полупрозрачный синий поверх красного: {r} {b}"
        );
        let ring = Node {
            strokes: vec![Stroke {
                paint: Paint::solid("#00ff00"),
                width: 6.0,
                dash: vec![],
                round: false,
            }],
            ..Node::new(Kind::Rect, 20.0, 20.0, 60.0, 60.0)
        };
        let p = draw(vec![ring]);
        assert_eq!(px(&p, 20, 50).1, 255, "обводка");
        assert_eq!(px(&p, 50, 50), (255, 0, 0, 255), "без заливки — внутри фон");
        let star = Node {
            kind: Kind::Polygon,
            sides: 5,
            star: 0.4,
            ..Node::new(Kind::Polygon, 0.0, 0.0, 100.0, 100.0).with_fill("#00ff00")
        };
        let p = draw(vec![star]);
        assert_eq!(px(&p, 50, 5).1, 255, "луч звезды вверху");
        assert_eq!(
            px(&p, 50, 92),
            (255, 0, 0, 255),
            "между нижними лучами — фон"
        );
        let shadow = Node {
            effects: vec![Effect {
                kind: EffectKind::Shadow,
                x: 20.0,
                y: 20.0,
                blur: 0.0,
                color: "#000000".into(),
            }],
            ..Node::new(Kind::Rect, 10.0, 10.0, 30.0, 30.0).with_fill("#00ff00")
        };
        let p = draw(vec![shadow]);
        assert_eq!(px(&p, 55, 55), (0, 0, 0, 255), "тень со смещением");
        let blur = Node {
            effects: vec![Effect {
                kind: EffectKind::Blur,
                blur: 12.0,
                ..Effect::default()
            }],
            ..Node::new(Kind::Rect, 40.0, 40.0, 20.0, 20.0).with_fill("#00ff00")
        };
        let p = draw(vec![blur]);
        assert!(px(&p, 37, 50).1 > 40, "размытие растекается за край");
    }

    #[test]
    fn boolean_groups_render_like_figma() {
        let a = Node::new(Kind::Rect, 0.0, 0.0, 60.0, 60.0).with_fill("#00ff00");
        let b = Node::new(Kind::Rect, 30.0, 30.0, 60.0, 60.0).with_fill("#0000ff");
        let g = |op: &str| Node {
            kind: Kind::Group,
            boolean: op.into(),
            children: vec![a.clone(), b.clone()],
            ..Node::new(Kind::Group, 0.0, 0.0, 100.0, 100.0)
        };
        let p = draw(vec![g("subtract")]);
        assert_eq!(
            (px(&p, 10, 10), px(&p, 45, 45), px(&p, 80, 80)),
            ((0, 255, 0, 255), (255, 0, 0, 255), (255, 0, 0, 255)),
            "вычитание"
        );
        let p = draw(vec![g("intersect")]);
        assert_eq!(
            (px(&p, 10, 10), px(&p, 45, 45)),
            ((255, 0, 0, 255), (0, 255, 0, 255)),
            "пересечение"
        );
        let p = draw(vec![g("union")]);
        assert_eq!(
            px(&p, 80, 80),
            (0, 255, 0, 255),
            "объединение — цвет нижней"
        );
        let p = draw(vec![g("exclude")]);
        assert_eq!(
            (px(&p, 10, 10), px(&p, 45, 45), px(&p, 80, 80)),
            ((0, 255, 0, 255), (255, 0, 0, 255), (0, 255, 0, 255)),
            "исключение"
        );
    }

    #[test]
    fn fixed_width_text_wraps() {
        let n = Node {
            text: "Ирида переносит длинную фразу по ширине рамки".into(),
            font: "Onest".into(),
            size: 20.0,
            wrap: true,
            ..Node::new(Kind::Text, 0.0, 0.0, 160.0, 10.0)
        };
        let lines = wrap_lines(&n);
        assert!(lines.len() >= 3, "{lines:?}");
        assert!(
            lines
                .iter()
                .all(|l| measure(&n, l) <= 160.0 || !l.contains(' ')),
            "{lines:?}"
        );
        let (w, h) = text_box(&Document::default(), &n).unwrap();
        assert!(w == 160.0 && h > 60.0, "{w} {h}");
    }

    #[test]
    fn clipping_and_adjustments() {
        let base = Node {
            id: "b".into(),
            ..Node::new(Kind::Ellipse, 0.0, 0.0, 100.0, 100.0).with_fill("#00ff00")
        };
        let top = Node {
            id: "t".into(),
            clip: true,
            ..Node::new(Kind::Rect, 0.0, 0.0, 100.0, 100.0).with_fill("#0000ff")
        };
        let p = draw(vec![base, top]);
        assert_eq!(px(&p, 50, 50), (0, 0, 255, 255), "внутри основы — верхний");
        assert_eq!(
            px(&p, 2, 2),
            (255, 0, 0, 255),
            "вне основы — фон кадра, верхний обтравлен"
        );
        let inv = Node {
            adjust: super::super::doc::Adjust {
                invert: true,
                ..Default::default()
            },
            ..Node::new(Kind::Rect, 0.0, 0.0, 50.0, 50.0).with_fill("#ff0000")
        };
        let p = draw(vec![inv]);
        assert_eq!(px(&p, 25, 25), (0, 255, 255, 255), "инверсия");
        let dark = Node {
            adjust: super::super::doc::Adjust {
                brightness: -100.0,
                ..Default::default()
            },
            ..Node::new(Kind::Rect, 0.0, 0.0, 50.0, 50.0).with_fill("#808080")
        };
        let p = draw(vec![dark]);
        assert!(px(&p, 25, 25).0 < 80, "яркость −100: {:?}", px(&p, 25, 25));
    }

    #[test]
    fn layer_mask_hides_without_erasing() {
        let dir = std::env::temp_dir().join(format!("irida-mask-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let mut m = tiny_skia::Pixmap::new(10, 10).unwrap();
        m.fill_rect(
            tiny_skia::Rect::from_xywh(0.0, 0.0, 5.0, 10.0).unwrap(),
            &tiny_skia::Paint::default(),
            tiny_skia::Transform::identity(),
            None,
        );
        std::fs::write(dir.join("m.png"), m.encode_png().unwrap()).unwrap();
        let n = Node {
            id: "r".into(),
            mask: "m.png".into(),
            ..Node::new(Kind::Rect, 0.0, 0.0, 100.0, 100.0).with_fill("#0000ff")
        };
        let d = doc(frame(vec![n]));
        let p = render(&d, &d.pages[0].frames[0], 1.0, Some(&dir)).unwrap();
        let _ = std::fs::remove_dir_all(&dir);
        assert_eq!(
            px(&p, 20, 50),
            (0, 0, 255, 255),
            "левая половина маски — слой виден"
        );
        assert_eq!(
            px(&p, 80, 50),
            (255, 0, 0, 255),
            "правая — спрятан, виден фон кадра"
        );
    }

    #[test]
    fn text_renders_with_elysium_fonts() {
        let t = |font: &str| Node {
            text: "Ирида".into(),
            font: font.into(),
            size: 40.0,
            ..Node::new(Kind::Text, 5.0, 20.0, 90.0, 50.0).with_fill("#ffffff")
        };
        let ink = |p: &tiny_skia::Pixmap| {
            (0..p.width())
                .flat_map(|x| (0..p.height()).map(move |y| (x, y)))
                .filter(|&(x, y)| px(p, x, y).1 > 128)
                .count()
        };
        let a = draw(vec![t("Tenor Sans")]);
        let b = draw(vec![t("Russo One")]);
        assert!(ink(&a) > 200, "текст не нарисовался: {}", ink(&a));
        assert!(
            ink(&a) != ink(&b),
            "шрифты одинаковые — шрифт не применился"
        );
        let svg = to_svg(
            &doc(frame(vec![t("Tenor Sans")])),
            &frame(vec![t("Tenor Sans")]),
            None,
        );
        assert!(svg.contains("Ирида") && svg.contains("Tenor Sans"));
        let d = doc(frame(vec![]));
        let (w1, h1) = text_box(&d, &t("Tenor Sans")).unwrap();
        let (w2, _) = text_box(
            &d,
            &Node {
                size: 80.0,
                ..t("Tenor Sans")
            },
        )
        .unwrap();
        let (_, h3) = text_box(
            &d,
            &Node {
                text: "Ирида\nрисует".into(),
                ..t("Tenor Sans")
            },
        )
        .unwrap();
        assert!(
            (w2 / w1 - 2.0).abs() < 0.1 && w1 > 60.0,
            "ширина {w1} → {w2}"
        );
        assert!(h3 > h1 * 1.8, "две строки: {h1} → {h3}");
    }
}

#[cfg(test)]
mod asset_tests {
    use super::*;

    #[test]
    fn svg_images_and_masks_must_belong_to_the_document() {
        let dir = std::env::temp_dir().join(format!("irida-assets-{}", std::process::id()));
        let assets = dir.join("assets");
        std::fs::create_dir_all(&assets).unwrap();
        std::fs::write(dir.join("foreign.png"), b"foreign").unwrap();
        std::fs::write(assets.join("local.png"), b"local").unwrap();
        let mut frame = Node::new(Kind::Frame, 0., 0., 64., 64.);
        let mut image = Node::new(Kind::Image, 0., 0., 10., 10.);
        image.image = "local.png".into();
        image.mask = "../foreign.png".into();
        frame.children.push(image);
        let doc = Document::default();
        let svg = to_svg(&doc, &frame, Some(&assets));
        assert!(svg.contains("local.png"));
        assert!(!svg.contains("foreign.png"));
        frame.children[0].image = dir.join("foreign.png").to_string_lossy().into_owned();
        assert!(!to_svg(&doc, &frame, Some(&assets)).contains("foreign.png"));
        std::fs::remove_dir_all(dir).unwrap();
    }
}
