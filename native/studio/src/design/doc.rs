//! Doc — design.
use serde::{Deserialize, Serialize};

fn yes() -> bool {
    true
}

fn one() -> f32 {
    1.0
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct Document {
    #[serde(default)]
    pub id: String,
    #[serde(default)]
    pub title: String,
    #[serde(default)]
    pub pages: Vec<Page>,
    #[serde(default)]
    pub colors: Vec<(String, String)>,
    #[serde(default)]
    pub updated: f64,
    #[serde(flatten)]
    pub extra: serde_json::Map<String, serde_json::Value>,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct Page {
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub frames: Vec<Node>,
}

#[derive(Clone, Copy, Debug, Default, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Kind {
    #[default]
    Frame,
    Group,
    Rect,
    Ellipse,
    Line,
    Polygon,
    Path,
    Text,
    Image,
}

#[derive(Clone, Copy, Debug, Default, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Blend {
    #[default]
    Normal,
    Multiply,
    Screen,
    Overlay,
    Darken,
    Lighten,
    ColorDodge,
    ColorBurn,
    HardLight,
    SoftLight,
    Difference,
    Exclusion,
    Hue,
    Saturation,
    Color,
    Luminosity,
}

impl Blend {
    pub fn css(self) -> &'static str {
        match self {
            Blend::Normal => "normal",
            Blend::Multiply => "multiply",
            Blend::Screen => "screen",
            Blend::Overlay => "overlay",
            Blend::Darken => "darken",
            Blend::Lighten => "lighten",
            Blend::ColorDodge => "color-dodge",
            Blend::ColorBurn => "color-burn",
            Blend::HardLight => "hard-light",
            Blend::SoftLight => "soft-light",
            Blend::Difference => "difference",
            Blend::Exclusion => "exclusion",
            Blend::Hue => "hue",
            Blend::Saturation => "saturation",
            Blend::Color => "color",
            Blend::Luminosity => "luminosity",
        }
    }
}

#[derive(Clone, Copy, Debug, Default, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum PaintKind {
    #[default]
    Solid,
    Linear,
    Radial,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct Paint {
    #[serde(default)]
    pub kind: PaintKind,
    #[serde(default)]
    pub color: String,
    #[serde(default)]
    pub stops: Vec<(f32, String)>,
    #[serde(default)]
    pub angle: f32,
    #[serde(default = "one")]
    pub opacity: f32,
}

impl Paint {
    pub fn solid(color: &str) -> Paint {
        Paint {
            kind: PaintKind::Solid,
            color: color.into(),
            stops: Vec::new(),
            angle: 0.0,
            opacity: 1.0,
        }
    }
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct Stroke {
    pub paint: Paint,
    #[serde(default = "one")]
    pub width: f32,
    #[serde(default)]
    pub dash: Vec<f32>,
    #[serde(default)]
    pub round: bool,
}

#[derive(Clone, Copy, Debug, Default, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum EffectKind {
    #[default]
    Shadow,
    Blur,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct Effect {
    #[serde(default)]
    pub kind: EffectKind,
    #[serde(default)]
    pub x: f32,
    #[serde(default)]
    pub y: f32,
    #[serde(default)]
    pub blur: f32,
    #[serde(default)]
    pub color: String,
}

#[derive(Clone, Copy, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct Adjust {
    #[serde(default)]
    pub brightness: f32,
    #[serde(default)]
    pub contrast: f32,
    #[serde(default)]
    pub saturation: f32,
    #[serde(default)]
    pub hue: f32,
    #[serde(default)]
    pub invert: bool,
    #[serde(default)]
    pub sharpen: f32,
}

impl Adjust {
    pub fn is_none(&self) -> bool {
        *self == Adjust::default()
    }
}

#[derive(Clone, Copy, Debug, Default, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum Align {
    #[default]
    Left,
    Center,
    Right,
}

fn is_zero(v: &f32) -> bool {
    *v == 0.0
}

fn is_zero_u(v: &u32) -> bool {
    *v == 0
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct Key {
    pub t: f32,
    pub x: f32,
    pub y: f32,
    pub w: f32,
    pub h: f32,
    #[serde(default)]
    pub rot: f32,
    #[serde(default = "one")]
    pub opacity: f32,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub ease: String,
}

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct Over {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub text: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub fills: Option<Vec<Paint>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub size: Option<(f32, f32)>,
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq)]
pub struct Node {
    #[serde(default)]
    pub id: String,
    #[serde(default)]
    pub kind: Kind,
    #[serde(default)]
    pub name: String,
    #[serde(default)]
    pub x: f32,
    #[serde(default)]
    pub y: f32,
    #[serde(default)]
    pub w: f32,
    #[serde(default)]
    pub h: f32,
    #[serde(default)]
    pub rot: f32,
    #[serde(default = "one")]
    pub opacity: f32,
    #[serde(default = "yes")]
    pub visible: bool,
    #[serde(default)]
    pub locked: bool,
    #[serde(default)]
    pub blend: Blend,
    #[serde(default)]
    pub fills: Vec<Paint>,
    #[serde(default)]
    pub strokes: Vec<Stroke>,
    #[serde(default)]
    pub radius: f32,
    #[serde(default)]
    pub effects: Vec<Effect>,
    #[serde(default, skip_serializing_if = "Adjust::is_none")]
    pub adjust: Adjust,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub raster: bool,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub lock_alpha: bool,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub clip: bool,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub wrap: bool,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub layout: String,
    #[serde(default)]
    pub gap: f32,
    #[serde(default)]
    pub pad: f32,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub lalign: String,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub hug: bool,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub boolean: String,
    #[serde(default)]
    pub children: Vec<Node>,
    #[serde(default, skip_serializing_if = "std::ops::Not::not")]
    pub component: bool,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub instance: String,
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub mask: String,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub keys: Vec<Key>,
    #[serde(default, skip_serializing_if = "is_zero")]
    pub dur: f32,
    #[serde(default, skip_serializing_if = "is_zero_u")]
    pub fps: u32,
    #[serde(default, skip_serializing_if = "std::collections::BTreeMap::is_empty")]
    pub over: std::collections::BTreeMap<String, Over>,

    #[serde(default)]
    pub sides: u32,
    #[serde(default)]
    pub star: f32,

    #[serde(default)]
    pub path: String,
    #[serde(default)]
    pub vw: f32,
    #[serde(default)]
    pub vh: f32,
    #[serde(default)]
    pub evenodd: bool,

    #[serde(default)]
    pub text: String,
    #[serde(default)]
    pub font: String,
    #[serde(default)]
    pub size: f32,
    #[serde(default)]
    pub weight: u16,
    #[serde(default)]
    pub italic: bool,
    #[serde(default)]
    pub align: Align,
    #[serde(default)]
    pub line: f32,
    #[serde(default)]
    pub tracking: f32,

    #[serde(default)]
    pub image: String,
    #[serde(flatten)]
    pub extra: serde_json::Map<String, serde_json::Value>,
}

impl Default for Node {
    fn default() -> Self {
        Node {
            id: String::new(),
            kind: Kind::Rect,
            name: String::new(),
            x: 0.0,
            y: 0.0,
            w: 100.0,
            h: 100.0,
            rot: 0.0,
            opacity: 1.0,
            visible: true,
            locked: false,
            blend: Blend::Normal,
            fills: Vec::new(),
            strokes: Vec::new(),
            radius: 0.0,
            effects: Vec::new(),
            adjust: Adjust::default(),
            raster: false,
            lock_alpha: false,
            clip: false,
            wrap: false,
            layout: String::new(),
            gap: 0.0,
            pad: 0.0,
            lalign: String::new(),
            hug: false,
            boolean: String::new(),
            children: Vec::new(),
            component: false,
            instance: String::new(),
            over: Default::default(),
            keys: Vec::new(),
            dur: 0.0,
            fps: 0,
            mask: String::new(),
            sides: 0,
            star: 0.0,
            path: String::new(),
            vw: 0.0,
            vh: 0.0,
            evenodd: false,
            text: String::new(),
            font: String::new(),
            size: 0.0,
            weight: 0,
            italic: false,
            align: Align::Left,
            line: 0.0,
            tracking: 0.0,
            image: String::new(),
            extra: serde_json::Map::new(),
        }
    }
}

impl Node {
    pub fn new(kind: Kind, x: f32, y: f32, w: f32, h: f32) -> Node {
        Node {
            kind,
            x,
            y,
            w,
            h,
            ..Node::default()
        }
    }

    pub fn with_fill(mut self, color: &str) -> Node {
        self.fills.push(Paint::solid(color));
        self
    }
}

impl Document {
    pub fn color<'a>(&'a self, c: &'a str) -> &'a str {
        if c.starts_with('#') {
            return c;
        }
        self.colors
            .iter()
            .find(|(name, _)| name == c)
            .map_or(c, |(_, v)| v.as_str())
    }

    pub fn frame(&self, page: usize, frame: usize) -> Option<&Node> {
        self.pages.get(page)?.frames.get(frame)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_document_round_trips_through_json() {
        let mut frame = Node::new(Kind::Frame, 0.0, 0.0, 1920.0, 1080.0).with_fill("bg");
        frame.name = "Слайд 1".into();
        let mut title = Node::new(Kind::Text, 120.0, 400.0, 1200.0, 160.0).with_fill("#f5eefc");
        title.text = "Эвтерпа и Ирида".into();
        title.font = "Tenor Sans".into();
        title.size = 96.0;
        frame.children.push(title);
        frame.children.push(Node {
            kind: Kind::Polygon,
            sides: 5,
            star: 0.45,
            ..Node::default()
        });
        let doc = Document {
            id: "d1".into(),
            title: "Тест".into(),
            pages: vec![Page {
                name: "Слайды".into(),
                frames: vec![frame],
            }],
            colors: vec![("bg".into(), "#1b1430".into())],
            updated: 0.0,
            extra: serde_json::Map::new(),
        };
        let json = serde_json::to_string(&doc).unwrap();
        let back: Document = serde_json::from_str(&json).unwrap();
        assert_eq!(back, doc);
        let old: Node = serde_json::from_str(r#"{"kind": "rect", "w": 10, "h": 10}"#).unwrap();
        assert!(
            old.visible && (old.opacity - 1.0).abs() < 1e-6,
            "умолчания для старых полей"
        );
        assert_eq!(doc.color("bg"), "#1b1430");

        let raw = r#"{"id": "x", "preset": "slide", "pages": [{"frames": [{"kind": "frame", "w": 10, "h": 10, "future": 1}]}]}"#;
        let d: Document = serde_json::from_str(raw).unwrap();
        let back = serde_json::to_value(&d).unwrap();
        assert_eq!(
            (
                back["preset"].as_str(),
                back["pages"][0]["frames"][0]["future"].as_i64()
            ),
            (Some("slide"), Some(1))
        );
        assert_eq!(doc.color("#fff"), "#fff");
    }
}
