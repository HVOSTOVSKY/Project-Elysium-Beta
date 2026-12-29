//! Raster — design.
use resvg::tiny_skia::{Pixmap, PremultipliedColorU8};

#[derive(Clone, Copy, Debug)]
pub struct RBrush {
    pub size: f32,
    pub hard: f32,
    pub opacity: f32,
    pub spacing: f32,
    pub smooth: f32,
}

impl Default for RBrush {
    fn default() -> Self {
        RBrush {
            size: 24.0,
            hard: 0.7,
            opacity: 1.0,
            spacing: 0.12,
            smooth: 0.45,
        }
    }
}

pub fn rgba(hex: &str) -> (f32, f32, f32, f32) {
    let h = hex.trim_start_matches('#');
    let v = |i: usize| {
        u8::from_str_radix(h.get(i..i + 2).unwrap_or("00"), 16).unwrap_or(0) as f32 / 255.0
    };
    (v(0), v(2), v(4), if h.len() >= 8 { v(6) } else { 1.0 })
}

#[derive(Clone, Debug, PartialEq)]
pub struct Mask {
    pub w: u32,
    pub h: u32,
    pub a: Vec<u8>,
}

impl Mask {
    pub fn empty(w: u32, h: u32) -> Mask {
        Mask {
            w,
            h,
            a: vec![0; (w * h) as usize],
        }
    }

    pub fn all(w: u32, h: u32) -> Mask {
        Mask {
            w,
            h,
            a: vec![255; (w * h) as usize],
        }
    }

    pub fn get(&self, x: i32, y: i32) -> u8 {
        if x < 0 || y < 0 || x >= self.w as i32 || y >= self.h as i32 {
            0
        } else {
            self.a[(y as u32 * self.w + x as u32) as usize]
        }
    }

    pub fn is_empty(&self) -> bool {
        self.a.iter().all(|&v| v == 0)
    }

    pub fn invert(&mut self) {
        for v in &mut self.a {
            *v = 255 - *v;
        }
    }

    pub fn polygon(&mut self, pts: &[(f32, f32)], add: bool) {
        use resvg::tiny_skia::{FillRule, Paint, PathBuilder, Transform};
        if pts.len() < 3 {
            return;
        }
        let Some(mut pix) = Pixmap::new(self.w, self.h) else {
            return;
        };
        let mut pb = PathBuilder::new();
        pb.move_to(pts[0].0, pts[0].1);
        for p in &pts[1..] {
            pb.line_to(p.0, p.1);
        }
        pb.close();
        let Some(path) = pb.finish() else { return };
        let mut paint = Paint::default();
        paint.set_color_rgba8(0, 0, 0, 255);
        paint.anti_alias = true;
        pix.fill_path(
            &path,
            &paint,
            FillRule::EvenOdd,
            Transform::identity(),
            None,
        );
        for (i, px) in pix.pixels().iter().enumerate() {
            let v = px.alpha();
            self.a[i] = if add { self.a[i].max(v) } else { v };
        }
    }

    pub fn rect(&mut self, x0: f32, y0: f32, x1: f32, y1: f32, add: bool) {
        self.polygon(&[(x0, y0), (x1, y0), (x1, y1), (x0, y1)], add);
    }

    pub fn ellipse(&mut self, x0: f32, y0: f32, x1: f32, y1: f32, add: bool) {
        let (cx, cy, rx, ry) = (
            (x0 + x1) / 2.0,
            (y0 + y1) / 2.0,
            (x1 - x0).abs() / 2.0,
            (y1 - y0).abs() / 2.0,
        );
        let pts: Vec<(f32, f32)> = (0..96)
            .map(|i| {
                let a = std::f32::consts::TAU * i as f32 / 96.0;
                (cx + rx * a.cos(), cy + ry * a.sin())
            })
            .collect();
        self.polygon(&pts, add);
    }

    pub fn bounds(&self) -> Option<(u32, u32, u32, u32)> {
        let (mut x0, mut y0, mut x1, mut y1) = (u32::MAX, u32::MAX, 0, 0);
        for y in 0..self.h {
            for x in 0..self.w {
                if self.a[(y * self.w + x) as usize] > 0 {
                    (x0, y0, x1, y1) = (x0.min(x), y0.min(y), x1.max(x), y1.max(y));
                }
            }
        }
        (x0 != u32::MAX).then_some((x0, y0, x1 + 1, y1 + 1))
    }
}

#[allow(clippy::too_many_arguments)]
pub fn dab(
    pix: &mut Pixmap,
    cx: f32,
    cy: f32,
    b: &RBrush,
    color: (f32, f32, f32, f32),
    erase: bool,
    lock: bool,
    mask: Option<&Mask>,
) {
    let r = (b.size / 2.0).max(0.5);
    let (w, h) = (pix.width() as i32, pix.height() as i32);
    let (x0, x1) = (
        ((cx - r).floor() as i32).max(0),
        ((cx + r).ceil() as i32).min(w - 1),
    );
    let (y0, y1) = (
        ((cy - r).floor() as i32).max(0),
        ((cy + r).ceil() as i32).min(h - 1),
    );
    let soft = (1.0 - b.hard.clamp(0.0, 1.0)).max(0.02);
    let data = pix.pixels_mut();
    for y in y0..=y1 {
        for x in x0..=x1 {
            let d = (((x as f32 + 0.5 - cx).powi(2) + (y as f32 + 0.5 - cy).powi(2)).sqrt()) / r;
            if d >= 1.0 {
                continue;
            }

            let edge = 1.0 - soft;
            let f = if d <= edge {
                1.0
            } else {
                1.0 - ((d - edge) / soft).clamp(0.0, 1.0)
            };
            let f = f * f * (3.0 - 2.0 * f);
            let m = mask.map_or(1.0, |m| m.get(x, y) as f32 / 255.0);
            let a = (f * b.opacity * color.3 * m).clamp(0.0, 1.0);
            if a <= 0.0 {
                continue;
            }
            let i = (y * w + x) as usize;
            let p = data[i];
            let (dr, dg, db, da) = (
                p.red() as f32 / 255.0,
                p.green() as f32 / 255.0,
                p.blue() as f32 / 255.0,
                p.alpha() as f32 / 255.0,
            );
            let (nr, ng, nb, na) = if erase {
                let k = 1.0 - a;
                (dr * k, dg * k, db * k, da * k)
            } else if lock {
                (
                    dr + (color.0 * da - dr) * a,
                    dg + (color.1 * da - dg) * a,
                    db + (color.2 * da - db) * a,
                    da,
                )
            } else {
                (
                    color.0 * a + dr * (1.0 - a),
                    color.1 * a + dg * (1.0 - a),
                    color.2 * a + db * (1.0 - a),
                    a + da * (1.0 - a),
                )
            };
            let q = |v: f32| (v.clamp(0.0, 1.0) * 255.0).round() as u8;
            let na8 = q(na);
            data[i] = PremultipliedColorU8::from_rgba(
                q(nr).min(na8),
                q(ng).min(na8),
                q(nb).min(na8),
                na8,
            )
            .unwrap_or(p);
        }
    }
}

#[allow(clippy::too_many_arguments)]
pub fn stroke(
    pix: &mut Pixmap,
    path: &[(f32, f32)],
    from: usize,
    carry: &mut f32,
    b: &RBrush,
    color: (f32, f32, f32, f32),
    erase: bool,
    lock: bool,
    mask: Option<&Mask>,
) {
    let step = (b.size * b.spacing.clamp(0.02, 2.0)).max(0.5);
    if path.len() == 1 && from == 0 {
        dab(pix, path[0].0, path[0].1, b, color, erase, lock, mask);
        return;
    }
    for i in from.max(1)..path.len() {
        let (p, q) = (path[i - 1], path[i]);
        let len = ((q.0 - p.0).powi(2) + (q.1 - p.1).powi(2)).sqrt();
        let mut t = *carry;
        while t <= len {
            let k = if len > 0.0 { t / len } else { 0.0 };
            dab(
                pix,
                p.0 + (q.0 - p.0) * k,
                p.1 + (q.1 - p.1) * k,
                b,
                color,
                erase,
                lock,
                mask,
            );
            t += step;
        }
        *carry = t - len;
    }
}

pub fn fill(
    pix: &mut Pixmap,
    x: i32,
    y: i32,
    color: (f32, f32, f32, f32),
    tol: u8,
    mask: Option<&Mask>,
) -> usize {
    let (w, h) = (pix.width() as i32, pix.height() as i32);
    if x < 0 || y < 0 || x >= w || y >= h {
        return 0;
    }
    let seed = pix.pixels()[(y * w + x) as usize];
    let near = |p: PremultipliedColorU8| {
        let d = |a: u8, b: u8| (a as i32 - b as i32).unsigned_abs() as u8;
        d(p.red(), seed.red())
            .max(d(p.green(), seed.green()))
            .max(d(p.blue(), seed.blue()))
            .max(d(p.alpha(), seed.alpha()))
            <= tol
    };
    let q = |v: f32| (v.clamp(0.0, 1.0) * 255.0).round() as u8;
    let a = q(color.3);
    let paint = PremultipliedColorU8::from_rgba(
        q(color.0 * color.3),
        q(color.1 * color.3),
        q(color.2 * color.3),
        a,
    )
    .unwrap_or(seed);
    let mut seen = vec![false; (w * h) as usize];
    let mut stack = vec![(x, y)];
    let mut n = 0;
    while let Some((cx, cy)) = stack.pop() {
        if cx < 0 || cy < 0 || cx >= w || cy >= h {
            continue;
        }
        let i = (cy * w + cx) as usize;
        if seen[i] || !near(pix.pixels()[i]) || mask.is_some_and(|m| m.get(cx, cy) < 128) {
            continue;
        }
        seen[i] = true;
        pix.pixels_mut()[i] = paint;
        n += 1;
        stack.extend([(cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)]);
    }
    n
}

pub fn wand(src: &Pixmap, x: i32, y: i32, tol: u8) -> Mask {
    let mut probe = src.clone();
    let mut m = Mask::empty(src.width(), src.height());

    let before = probe.clone();
    fill(&mut probe, x, y, (1.0, 0.0, 1.0, 1.0), tol, None);
    for (i, (a, b)) in before.pixels().iter().zip(probe.pixels()).enumerate() {
        if a != b || (a.red(), a.green(), a.blue(), a.alpha()) == (255, 0, 255, 255) && b == a {
            m.a[i] = 255;
        }
    }
    m
}

pub fn clear(pix: &mut Pixmap, mask: &Mask) {
    for (i, p) in pix.pixels_mut().iter_mut().enumerate() {
        let k = 1.0 - mask.a.get(i).copied().unwrap_or(0) as f32 / 255.0;
        let s = |v: u8| (v as f32 * k).round() as u8;
        *p = PremultipliedColorU8::from_rgba(s(p.red()), s(p.green()), s(p.blue()), s(p.alpha()))
            .unwrap_or(*p);
    }
}

pub fn cut_to(pix: &Pixmap, mask: &Mask) -> Pixmap {
    let mut out = pix.clone();
    let mut inv = mask.clone();
    inv.invert();
    clear(&mut out, &inv);
    out
}

pub fn decode(bytes: &[u8]) -> Option<Pixmap> {
    Pixmap::decode_png(bytes).ok()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn px(p: &Pixmap, x: u32, y: u32) -> (u8, u8, u8, u8) {
        let c = p.pixel(x, y).unwrap();
        (c.red(), c.green(), c.blue(), c.alpha())
    }

    #[test]
    fn dabs_paint_erase_and_respect_alpha_lock() {
        let mut p = Pixmap::new(64, 64).unwrap();
        let hard = RBrush {
            size: 20.0,
            hard: 1.0,
            ..RBrush::default()
        };
        dab(
            &mut p,
            32.0,
            32.0,
            &hard,
            (1.0, 0.0, 0.0, 1.0),
            false,
            false,
            None,
        );
        assert_eq!(px(&p, 32, 32), (255, 0, 0, 255));
        assert_eq!(px(&p, 32, 45).3, 0, "за радиусом пусто");
        let mut s = Pixmap::new(64, 64).unwrap();
        let soft = RBrush {
            size: 20.0,
            hard: 0.0,
            ..RBrush::default()
        };
        dab(
            &mut s,
            32.0,
            32.0,
            &soft,
            (1.0, 0.0, 0.0, 1.0),
            false,
            false,
            None,
        );
        assert!(
            px(&s, 32, 32).3 > 200 && px(&s, 32, 40).3 < 120,
            "мягкий край: {} {}",
            px(&s, 32, 32).3,
            px(&s, 32, 40).3
        );
        dab(
            &mut p,
            32.0,
            32.0,
            &RBrush {
                size: 6.0,
                hard: 1.0,
                ..RBrush::default()
            },
            (0.0, 0.0, 0.0, 1.0),
            true,
            false,
            None,
        );
        assert_eq!(px(&p, 32, 32).3, 0, "ластик");
        dab(
            &mut p,
            32.0,
            32.0,
            &RBrush {
                size: 40.0,
                hard: 1.0,
                ..RBrush::default()
            },
            (0.0, 0.0, 1.0, 1.0),
            false,
            true,
            None,
        );
        assert_eq!(px(&p, 32, 32).3, 0, "альфа-замок: стёртое не закрасилось");
        assert_eq!(
            px(&p, 40, 32),
            (0, 0, 255, 255),
            "а нарисованное перекрасилось"
        );
    }

    #[test]
    fn selections_clip_painting() {
        let mut m = Mask::empty(64, 64);
        m.rect(0.0, 0.0, 32.0, 64.0, false);
        let mut p = Pixmap::new(64, 64).unwrap();
        stroke(
            &mut p,
            &[(4.0, 32.0), (60.0, 32.0)],
            0,
            &mut 0.0,
            &RBrush {
                size: 10.0,
                hard: 1.0,
                ..RBrush::default()
            },
            (0.0, 1.0, 0.0, 1.0),
            false,
            false,
            Some(&m),
        );
        assert_eq!(px(&p, 16, 32), (0, 255, 0, 255));
        assert_eq!(px(&p, 48, 32).3, 0, "вне выделения не красится");
        let mut tri = Mask::empty(64, 64);
        tri.polygon(&[(0.0, 0.0), (64.0, 0.0), (0.0, 64.0)], false);
        assert_eq!((tri.get(5, 5), tri.get(60, 60)), (255, 0));
        assert_eq!(tri.bounds(), Some((0, 0, 64, 64)));
        let mut e = Mask::empty(64, 64);
        e.ellipse(0.0, 0.0, 64.0, 64.0, false);
        assert_eq!((e.get(32, 32), e.get(2, 2)), (255, 0));
    }

    #[test]
    fn fill_and_wand_follow_regions() {
        let mut p = Pixmap::new(40, 40).unwrap();

        for y in 0..40 {
            dab(
                &mut p,
                20.0,
                y as f32,
                &RBrush {
                    size: 2.0,
                    hard: 1.0,
                    ..RBrush::default()
                },
                (0.0, 0.0, 0.0, 1.0),
                false,
                false,
                None,
            );
        }
        let n = fill(&mut p, 5, 5, (1.0, 0.0, 0.0, 1.0), 10, None);
        assert!(n > 600 && n < 800, "залита левая половина: {n}");
        assert_eq!(px(&p, 5, 30), (255, 0, 0, 255));
        assert_eq!(px(&p, 35, 5).3, 0, "за стенкой не залито");
        let w = wand(&p, 35, 35, 10);
        assert_eq!((w.get(35, 5), w.get(5, 5)), (255, 0));
        let mut cut = p.clone();
        clear(&mut cut, &w);
        assert_eq!(
            px(&cut, 5, 5),
            (255, 0, 0, 255),
            "очистка выделенного не трогает остальное"
        );
    }
}
