
use super::doc::Node;

pub type Anchor = (f32, f32);

fn shift(f: &mut Node, dx: f32, dy: f32) {
    for c in &mut f.children {
        c.x += dx;
        c.y += dy;
        for k in &mut c.keys {
            k.x += dx;
            k.y += dy;
        }
    }
}

pub fn resize(f: &mut Node, w: f32, h: f32, anchor: Anchor) {
    let (w, h) = (w.round().clamp(1.0, 16384.0), h.round().clamp(1.0, 16384.0));
    let dx = ((w - f.w) * anchor.0).round();
    let dy = ((h - f.h) * anchor.1).round();
    shift(f, dx, dy);
    (f.w, f.h) = (w, h);
}

pub fn scale_node(n: &mut Node, kx: f32, ky: f32) {
    let k = (kx * ky).sqrt();
    n.x *= kx;
    n.y *= ky;
    n.w *= kx;
    n.h *= ky;
    n.radius *= k;
    n.size *= k;
    n.gap *= k;
    n.pad *= k;
    for s in &mut n.strokes {
        s.width *= k;
    }
    for e in &mut n.effects {
        e.x *= kx;
        e.y *= ky;
        e.blur *= k;
    }
    for key in &mut n.keys {
        key.x *= kx;
        key.y *= ky;
        key.w *= kx;
        key.h *= ky;
    }
    for c in &mut n.children {
        scale_node(c, kx, ky);
    }
}

pub fn scale(f: &mut Node, w: f32, h: f32) {
    let (w, h) = (w.round().clamp(1.0, 16384.0), h.round().clamp(1.0, 16384.0));
    let (kx, ky) = (w / f.w.max(1.0), h / f.h.max(1.0));
    for c in &mut f.children {
        scale_node(c, kx, ky);
    }
    (f.w, f.h) = (w, h);
}

pub fn rotate90(f: &mut Node, cw: bool) {
    let (fw, fh) = (f.w, f.h);
    for c in &mut f.children {
        let (cx, cy) = (c.x + c.w / 2.0, c.y + c.h / 2.0);
        let (nx, ny) = if cw { (fh - cy, cx) } else { (cy, fw - cx) };
        c.x = nx - c.w / 2.0;
        c.y = ny - c.h / 2.0;
        c.rot = (c.rot + if cw { 90.0 } else { -90.0 }).rem_euclid(360.0);
        c.keys.clear();
    }
    (f.w, f.h) = (fh, fw);
}

pub fn crop(f: &mut Node, x: f32, y: f32, w: f32, h: f32) {
    shift(f, -x.round(), -y.round());
    (f.w, f.h) = (w.round().clamp(1.0, 16384.0), h.round().clamp(1.0, 16384.0));
}

pub fn content(
    f: &Node,
    bounds: impl Fn(&Node) -> (f32, f32, f32, f32),
) -> Option<(f32, f32, f32, f32)> {
    let mut it = f.children.iter().filter(|c| c.visible).map(bounds);
    let first = it.next()?;
    let (mut x0, mut y0, mut x1, mut y1) = (first.0, first.1, first.0 + first.2, first.1 + first.3);
    for (x, y, w, h) in it {
        (x0, y0, x1, y1) = (x0.min(x), y0.min(y), x1.max(x + w), y1.max(y + h));
    }
    Some((x0, y0, x1 - x0, y1 - y0))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::design::doc::{Kind, Paint, Stroke};

    fn frame() -> Node {
        let mut t = Node {
            id: "t".into(),
            size: 40.0,
            ..Node::new(Kind::Text, 100.0, 50.0, 200.0, 60.0)
        };
        t.strokes.push(Stroke {
            paint: Paint::solid("#000000"),
            width: 2.0,
            dash: Vec::new(),
            round: false,
        });
        Node {
            id: "f".into(),
            children: vec![t],
            ..Node::new(Kind::Frame, 0.0, 0.0, 800.0, 600.0)
        }
    }

    #[test]
    fn canvas_size_keeps_content_by_anchor() {
        let mut f = frame();
        resize(&mut f, 1000.0, 800.0, (0.5, 0.5));
        assert_eq!((f.w, f.h), (1000.0, 800.0));
        assert_eq!(
            (f.children[0].x, f.children[0].y),
            (200.0, 150.0),
            "по центру: поле поровну"
        );
        let mut f = frame();
        resize(&mut f, 1000.0, 800.0, (0.0, 0.0));
        assert_eq!(
            (f.children[0].x, f.children[0].y),
            (100.0, 50.0),
            "якорь слева сверху: содержимое на месте"
        );
        let mut f = frame();
        resize(&mut f, 600.0, 600.0, (1.0, 0.0));
        assert_eq!(f.children[0].x, -100.0, "якорь справа: срезается слева");
    }

    #[test]
    fn image_size_scales_everything() {
        let mut f = frame();
        scale(&mut f, 400.0, 300.0);
        let t = &f.children[0];
        assert_eq!((t.x, t.y, t.w, t.h), (50.0, 25.0, 100.0, 30.0));
        assert_eq!(t.size, 20.0);
        assert_eq!(t.strokes[0].width, 1.0);
    }

    #[test]
    fn rotate_and_crop() {
        let mut f = frame();
        rotate90(&mut f, true);
        assert_eq!((f.w, f.h), (600.0, 800.0));
        let t = &f.children[0];
        assert_eq!(
            (t.x + t.w / 2.0, t.y + t.h / 2.0, t.rot),
            (520.0, 200.0, 90.0)
        );
        rotate90(&mut f, false);
        let t = &f.children[0];
        assert_eq!(
            (f.w, f.h, t.x, t.y, t.rot),
            (800.0, 600.0, 100.0, 50.0, 0.0)
        );
        let b = content(&f, |n| (n.x, n.y, n.w, n.h)).unwrap();
        assert_eq!(b, (100.0, 50.0, 200.0, 60.0));
        crop(&mut f, b.0, b.1, b.2, b.3);
        assert_eq!(
            (f.w, f.h, f.children[0].x, f.children[0].y),
            (200.0, 60.0, 0.0, 0.0)
        );
    }
}
