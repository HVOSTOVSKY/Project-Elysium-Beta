//! Assist — design.
use std::collections::HashMap;

use serde_json::{Value, json};

use super::doc::{Align, Document, Effect, EffectKind, Kind, Node, Paint, PaintKind, Stroke};

fn kind(n: &Node) -> &'static str {
    match n.kind {
        Kind::Frame => "frame",
        Kind::Group => "group",
        Kind::Rect => {
            if n.radius > 0.0 {
                "rounded"
            } else {
                "rect"
            }
        }
        Kind::Ellipse => "ellipse",
        Kind::Line => "line",
        Kind::Polygon => {
            if n.star > 0.0 && n.star < 1.0 {
                "star"
            } else {
                "polygon"
            }
        }
        Kind::Path => {
            if n.raster {
                "pixels"
            } else {
                "path"
            }
        }
        Kind::Text => "text",
        Kind::Image => {
            if n.raster {
                "pixels"
            } else {
                "image"
            }
        }
    }
}

fn hex(doc: &Document, p: Option<&Paint>) -> String {
    let Some(p) = p else { return String::new() };
    let c = if p.kind == PaintKind::Solid {
        p.color.as_str()
    } else {
        p.stops.first().map_or("", |s| s.1.as_str())
    };
    doc.color(c).to_string()
}

pub fn context(doc: &Document, f: &Node, sel: &[String], fonts: &[String]) -> Value {
    let layers: Vec<Value> = f
        .children
        .iter()
        .take(120)
        .map(|n| {
            let text: String = n.text.chars().take(120).collect();
            json!([
                n.id,
                kind(n),
                n.name,
                n.x.round(),
                n.y.round(),
                n.w.round(),
                n.h.round(),
                hex(doc, n.fills.first()),
                text
            ])
        })
        .collect();
    json!({
        "frame": {"w": f.w.round(), "h": f.h.round(), "name": f.name, "bg": hex(doc, f.fills.first())},
        "layers": layers,
        "selected": sel,
        "fonts": fonts,
    })
}

#[derive(Debug, Default)]
pub struct Applied {
    pub done: usize,
    pub added: Vec<String>,
    pub texts: Vec<String>,
}

fn num(op: &Value, k: &str) -> Option<f32> {
    op.get(k).and_then(Value::as_f64).map(|v| v as f32)
}

fn txt<'a>(op: &'a Value, k: &str) -> Option<&'a str> {
    op.get(k).and_then(Value::as_str)
}

fn set_props(n: &mut Node, op: &Value) {
    if let Some(v) = txt(op, "name") {
        n.name = v.into();
    }
    if let Some(v) = num(op, "x") {
        n.x = v;
    }
    if let Some(v) = num(op, "y") {
        n.y = v;
    }
    if let Some(v) = num(op, "w") {
        n.w = v.max(1.0);
        if n.kind == Kind::Text {
            n.wrap = true;
        }
    }
    if let Some(v) = num(op, "h") {
        n.h = v.max(if n.kind == Kind::Line { 0.0 } else { 1.0 });
    }
    if let Some(v) = num(op, "rot") {
        n.rot = v.rem_euclid(360.0);
    }
    if let Some(v) = num(op, "radius") {
        n.radius = v.max(0.0);
    }
    if let Some(v) = num(op, "opacity") {
        n.opacity = (v / 100.0).clamp(0.0, 1.0);
    }
    match (txt(op, "fill"), txt(op, "fill2")) {
        (Some(""), _) => n.fills.clear(),
        (Some(a), Some(b)) if !b.is_empty() => {
            n.fills = vec![Paint {
                kind: PaintKind::Linear,
                color: String::new(),
                stops: vec![(0.0, a.into()), (1.0, b.into())],
                angle: 90.0,
                opacity: 1.0,
            }]
        }
        (Some(a), _) => n.fills = vec![Paint::solid(a)],
        _ => {}
    }
    if let Some(c) = txt(op, "stroke") {
        let w = num(op, "stroke_w").unwrap_or(2.0);
        n.strokes = if c.is_empty() || w <= 0.0 {
            Vec::new()
        } else {
            vec![Stroke {
                paint: Paint::solid(c),
                width: w,
                dash: Vec::new(),
                round: false,
            }]
        };
    } else if let (Some(w), Some(s)) = (num(op, "stroke_w"), n.strokes.first_mut()) {
        s.width = w;
    }
    if let Some(v) = txt(op, "text") {
        n.text = v.into();
    }
    if let Some(v) = txt(op, "font") {
        n.font = v.into();
    }
    if let Some(v) = num(op, "size") {
        n.size = v.clamp(6.0, 600.0);
    }
    if let Some(v) = num(op, "weight") {
        n.weight = v.clamp(100.0, 900.0) as u16;
    }
    if let Some(v) = txt(op, "align") {
        n.align = match v {
            "center" => Align::Center,
            "right" => Align::Right,
            _ => Align::Left,
        };
    }
    match op.get("shadow").and_then(Value::as_bool) {
        Some(true) if !n.effects.iter().any(|e| e.kind == EffectKind::Shadow) => {
            n.effects.push(Effect {
                kind: EffectKind::Shadow,
                x: 0.0,
                y: 12.0,
                blur: 32.0,
                color: "#00000055".into(),
            });
        }
        Some(false) => n.effects.retain(|e| e.kind != EffectKind::Shadow),
        _ => {}
    }
}

pub fn apply(
    f: &mut Node,
    ops: &[Value],
    make: &mut dyn FnMut(&str, f32, f32, f32, f32) -> Node,
) -> Applied {
    let mut out = Applied::default();
    let mut ids: HashMap<String, String> = HashMap::new();
    let real = |ids: &HashMap<String, String>, id: &str| {
        ids.get(id).cloned().unwrap_or_else(|| id.to_string())
    };
    for op in ops {
        let id = real(&ids, txt(op, "id").unwrap_or(""));
        let at = f.children.iter().position(|c| c.id == id);
        let ok = match txt(op, "do").unwrap_or("") {
            "add" => {
                let kind = txt(op, "kind").unwrap_or("rect");
                let (x, y) = (
                    num(op, "x").unwrap_or(f.w * 0.1),
                    num(op, "y").unwrap_or(f.h * 0.1),
                );
                let (w, h) = (
                    num(op, "w").unwrap_or(f.w * 0.3).max(1.0),
                    num(op, "h").unwrap_or(f.h * 0.2).max(1.0),
                );
                let mut n = make(kind, x, y, w, h);
                set_props(&mut n, op);
                if let Some(tmp) = txt(op, "id") {
                    ids.insert(tmp.to_string(), n.id.clone());
                }
                out.added.push(n.id.clone());
                if n.kind == Kind::Text {
                    out.texts.push(n.id.clone());
                }
                f.children.push(n);
                true
            }
            "set" => at
                .map(|i| {
                    set_props(&mut f.children[i], op);
                    if f.children[i].kind == Kind::Text {
                        out.texts.push(id.clone());
                    }
                })
                .is_some(),
            "delete" => at
                .map(|i| {
                    f.children.remove(i);
                })
                .is_some(),
            "front" => at
                .map(|i| {
                    let n = f.children.remove(i);
                    f.children.push(n);
                })
                .is_some(),
            "back" => at
                .map(|i| {
                    let n = f.children.remove(i);
                    f.children.insert(0, n);
                })
                .is_some(),
            "bg" => {
                match txt(op, "fill") {
                    Some("") => f.fills.clear(),
                    Some(c) => f.fills = vec![Paint::solid(c)],
                    None => {}
                }
                true
            }
            "align" => {
                let how = txt(op, "how").unwrap_or("");
                let (fw, fh) = (f.w, f.h);
                let targets: Vec<String> = op
                    .get("ids")
                    .and_then(Value::as_array)
                    .map(|a| {
                        a.iter()
                            .filter_map(Value::as_str)
                            .map(|s| real(&ids, s))
                            .collect()
                    })
                    .unwrap_or_default();
                let mut any = false;
                for n in f.children.iter_mut().filter(|c| targets.contains(&c.id)) {
                    match how {
                        "left" => n.x = 0.0,
                        "center" => n.x = ((fw - n.w) / 2.0).round(),
                        "right" => n.x = fw - n.w,
                        "top" => n.y = 0.0,
                        "middle" => n.y = ((fh - n.h) / 2.0).round(),
                        "bottom" => n.y = fh - n.h,
                        _ => continue,
                    }
                    any = true;
                }
                any
            }
            _ => false,
        };
        out.done += usize::from(ok);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn frame() -> Node {
        let t = Node {
            id: "n1".into(),
            name: "Заголовок".into(),
            text: "Старый".into(),
            ..Node::new(Kind::Text, 10.0, 10.0, 300.0, 60.0).with_fill("#000000")
        };
        let r = Node {
            id: "n2".into(),
            name: "Плашка".into(),
            ..Node::new(Kind::Rect, 0.0, 500.0, 800.0, 100.0).with_fill("accent")
        };
        Node {
            id: "f".into(),
            name: "Слайд".into(),
            children: vec![t, r],
            ..Node::new(Kind::Frame, 0.0, 0.0, 800.0, 600.0).with_fill("#ffffff")
        }
    }

    #[test]
    fn context_is_short_rows() {
        let doc = Document {
            colors: vec![("accent".into(), "#7c5cff".into())],
            ..Document::default()
        };
        let c = context(&doc, &frame(), &["n1".into()], &["Onest".into()]);
        assert_eq!(c["frame"]["w"], 800.0);
        assert_eq!(c["layers"][0][0], "n1");
        assert_eq!(c["layers"][1][7], "#7c5cff", "токен цвета — раскрыт");
        assert_eq!(c["layers"][0][8], "Старый");
    }

    #[test]
    fn ops_change_the_frame() {
        let mut f = frame();
        let mut k = 0;
        let mut make = |kind: &str, x: f32, y: f32, w: f32, h: f32| {
            k += 1;
            let kd = if kind == "text" {
                Kind::Text
            } else {
                Kind::Ellipse
            };
            Node {
                id: format!("x{k}"),
                ..Node::new(kd, x, y, w, h)
            }
        };
        let ops: Vec<Value> = serde_json::from_str(r##"[
            {"do":"set","id":"n1","text":"Элизиум","size":96,"fill":"#7c5cff","fill2":"#ff7a59"},
            {"do":"add","id":"new1","kind":"ellipse","x":600,"y":50,"w":150,"h":150,"fill":"#ffd27a","shadow":true},
            {"do":"align","ids":["new1"],"how":"middle"},
            {"do":"back","id":"new1"},
            {"do":"delete","id":"n2"},
            {"do":"set","id":"nope","fill":"#000000"},
            {"do":"bg","fill":"#101010"}
        ]"##).unwrap();
        let got = apply(&mut f, &ops, &mut make);
        assert_eq!(got.done, 6, "чужой id — пропуск");
        assert_eq!(got.added, vec!["x1".to_string()]);
        assert_eq!(f.children[0].id, "x1", "опущен вниз");
        assert_eq!(f.children[0].y, 225.0, "по середине кадра");
        assert_eq!(f.children[0].effects.len(), 1);
        let t = f.children.iter().find(|c| c.id == "n1").unwrap();
        assert_eq!(
            (t.text.as_str(), t.size, t.fills[0].kind),
            ("Элизиум", 96.0, PaintKind::Linear)
        );
        assert!(f.children.iter().all(|c| c.id != "n2"));
        assert_eq!(f.fills[0].color, "#101010");
    }
}
