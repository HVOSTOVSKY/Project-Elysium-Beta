//! Brush — design.
use kurbo::{BezPath, Point, Shape, Vec2};

#[derive(Clone, Copy, Debug)]
pub struct Brush {
    pub size: f32,
    pub smooth: f32,
    pub taper: f32,
    pub speed: f32,
}

impl Default for Brush {
    fn default() -> Self {
        Brush {
            size: 8.0,
            smooth: 0.55,
            taper: 0.25,
            speed: 0.3,
        }
    }
}

pub fn streamline(raw: &[(f32, f32)], smooth: f32) -> Vec<(f32, f32)> {
    let k = 1.0 - smooth.clamp(0.0, 0.95);
    let mut out: Vec<(f32, f32)> = Vec::with_capacity(raw.len() + 8);
    for &p in raw {
        match out.last() {
            None => out.push(p),
            Some(&(x, y)) => out.push((x + (p.0 - x) * k, y + (p.1 - y) * k)),
        }
    }

    if let (Some(&last), Some(&end)) = (out.last(), raw.last()) {
        for i in 1..=6 {
            let t = i as f32 / 6.0;
            out.push((last.0 + (end.0 - last.0) * t, last.1 + (end.1 - last.1) * t));
        }
    }
    out
}

pub fn simplify(p: &[(f32, f32)], eps: f32) -> Vec<(f32, f32)> {
    if p.len() < 3 {
        return p.to_vec();
    }
    let (a, b) = (p[0], p[p.len() - 1]);
    let (dx, dy) = (b.0 - a.0, b.1 - a.1);
    let len = (dx * dx + dy * dy).sqrt().max(1e-6);
    let (mut far, mut at) = (0.0, 0);
    for (i, q) in p.iter().enumerate().take(p.len() - 1).skip(1) {
        let d = ((q.0 - a.0) * dy - (q.1 - a.1) * dx).abs() / len;
        if d > far {
            far = d;
            at = i;
        }
    }
    if far <= eps {
        return vec![a, b];
    }
    let mut left = simplify(&p[..=at], eps);
    let right = simplify(&p[at..], eps);
    left.pop();
    left.extend(right);
    left
}

#[cfg(test)]
pub fn stroke(raw: &[(f32, f32)], b: &Brush) -> Option<(String, f32, f32, f32, f32)> {
    stroke_p(raw, &[], b)
}

pub fn stroke_p(raw: &[(f32, f32)], pr: &[f32], b: &Brush) -> Option<(String, f32, f32, f32, f32)> {
    if raw.is_empty() {
        return None;
    }
    let pts = simplify(&streamline(raw, b.smooth), 0.35);
    let r0 = b.size / 2.0;
    if pts.len() < 2 || (pts.len() == 2 && dist(pts[0], pts[1]) < 0.5) {
        let (x, y) = pts[0];
        let d = format!(
            "M0 {r0} A{r0} {r0} 0 1 1 {} {r0} A{r0} {r0} 0 1 1 0 {r0} Z",
            2.0 * r0
        );
        return Some((d, x - r0, y - r0, 2.0 * r0, 2.0 * r0));
    }

    let center = dense(&pts, (b.size / 4.0).clamp(0.75, 3.0));
    let mut along = vec![0.0f32];
    for w in center.windows(2) {
        along.push(along.last().unwrap() + dist(w[0], w[1]));
    }
    let total = *along.last().unwrap();
    let ramp = (total * b.taper.clamp(0.0, 0.5)).max(1e-3);

    let mean_step = raw.windows(2).map(|w| dist(w[0], w[1])).sum::<f32>() / raw.len().max(2) as f32;
    let pen = pr.len() == raw.len() && !pr.is_empty();
    let fast = if pen {
        1.0
    } else {
        1.0 - b.speed.clamp(0.0, 1.0) * 0.5 * (mean_step / (b.size * 3.0)).min(1.0)
    };

    let mut raw_along = vec![0.0f32];
    for w in raw.windows(2) {
        raw_along.push(raw_along.last().unwrap() + dist(w[0], w[1]));
    }
    let raw_total = raw_along.last().copied().unwrap_or(0.0).max(1e-3);
    let press = |frac: f32| -> f32 {
        if !pen {
            return 1.0;
        }
        let at = frac * raw_total;
        let i = raw_along.partition_point(|&d| d < at).min(pr.len() - 1);
        if i == 0 {
            return pr[0];
        }
        let (d0, d1) = (raw_along[i - 1], raw_along[i]);
        let t = if d1 > d0 { (at - d0) / (d1 - d0) } else { 1.0 };
        pr[i - 1] + (pr[i] - pr[i - 1]) * t
    };
    let width: Vec<f64> = along
        .iter()
        .map(|&s| {
            let ends = if b.taper > 0.0 {
                ((s / ramp).min((total - s) / ramp)).clamp(0.0, 1.0).sqrt()
            } else {
                1.0
            };
            let p = 0.12 + 0.88 * press(s / total.max(1e-3)).clamp(0.0, 1.0);
            (r0 * (0.15 + 0.85 * ends) * fast * p) as f64
        })
        .collect();
    let p: Vec<Point> = center
        .iter()
        .map(|&(x, y)| Point::new(x as f64, y as f64))
        .collect();
    let n = p.len();
    let mut left = Vec::with_capacity(n);
    let mut right = Vec::with_capacity(n);
    for i in 0..n {
        let dir = if i == 0 {
            p[1] - p[0]
        } else if i == n - 1 {
            p[i] - p[i - 1]
        } else {
            p[i + 1] - p[i - 1]
        };
        let dir = if dir.hypot() < 1e-9 {
            Vec2::new(1.0, 0.0)
        } else {
            dir / dir.hypot()
        };
        let nrm = Vec2::new(-dir.y, dir.x) * width[i];
        left.push(p[i] + nrm);
        right.push(p[i] - nrm);
    }

    let cap = |c: Point, from: Vec2, out: &mut Vec<Point>| {
        let (r, a0) = (from.hypot(), from.y.atan2(from.x));
        for k in 1..8 {
            let a = a0 - std::f64::consts::PI * k as f64 / 8.0;
            out.push(c + Vec2::new(a.cos(), a.sin()) * r);
        }
    };
    let mut ring = left.clone();
    cap(p[n - 1], left[n - 1] - p[n - 1], &mut ring);
    ring.extend(right.iter().rev());
    cap(p[0], right[0] - p[0], &mut ring);
    let mut path = BezPath::new();
    path.move_to(ring[0]);
    for q in &ring[1..] {
        path.line_to(*q);
    }
    path.close_path();
    let bb = path.bounding_box();
    let moved = kurbo::Affine::translate((-bb.x0, -bb.y0)) * path;
    Some((
        moved.to_svg(),
        bb.x0 as f32,
        bb.y0 as f32,
        bb.width().max(1.0) as f32,
        bb.height().max(1.0) as f32,
    ))
}

fn dense(p: &[(f32, f32)], step: f32) -> Vec<(f32, f32)> {
    let n = p.len();
    let mut out = vec![p[0]];
    for i in 0..n - 1 {
        let (p0, p1, p2, p3) = (
            p[i.saturating_sub(1)],
            p[i],
            p[i + 1],
            p[(i + 2).min(n - 1)],
        );
        let k = (dist(p1, p2) / step).ceil().max(1.0) as usize;
        for j in 1..=k {
            let t = j as f32 / k as f32;
            let (t2, t3) = (t * t, t * t * t);
            let f = |a: f32, b: f32, c: f32, d: f32| {
                0.5 * (2.0 * b
                    + (-a + c) * t
                    + (2.0 * a - 5.0 * b + 4.0 * c - d) * t2
                    + (-a + 3.0 * b - 3.0 * c + d) * t3)
            };
            out.push((f(p0.0, p1.0, p2.0, p3.0), f(p0.1, p1.1, p2.1, p3.1)));
        }
    }
    out
}

fn dist(a: (f32, f32), b: (f32, f32)) -> f32 {
    ((a.0 - b.0).powi(2) + (a.1 - b.1).powi(2)).sqrt()
}

#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Anchor {
    pub x: f32,
    pub y: f32,
    pub hin: (f32, f32),
    pub hout: (f32, f32),
}

pub fn pen_path(a: &[Anchor], closed: bool) -> Option<(String, f32, f32, f32, f32)> {
    if a.len() < 2 {
        return None;
    }
    let pt = |x: f32, y: f32| Point::new(x as f64, y as f64);
    let mut path = BezPath::new();
    path.move_to(pt(a[0].x, a[0].y));
    let seg = |path: &mut BezPath, p: &Anchor, q: &Anchor| {
        if p.hout == (0.0, 0.0) && q.hin == (0.0, 0.0) {
            path.line_to(pt(q.x, q.y));
        } else {
            path.curve_to(
                pt(p.x + p.hout.0, p.y + p.hout.1),
                pt(q.x + q.hin.0, q.y + q.hin.1),
                pt(q.x, q.y),
            );
        }
    };
    for w in a.windows(2) {
        seg(&mut path, &w[0], &w[1]);
    }
    if closed {
        seg(&mut path, &a[a.len() - 1], &a[0]);
        path.close_path();
    }
    let bb = path.bounding_box();
    let moved = kurbo::Affine::translate((-bb.x0, -bb.y0)) * path;
    Some((
        moved.to_svg(),
        bb.x0 as f32,
        bb.y0 as f32,
        bb.width().max(1.0) as f32,
        bb.height().max(1.0) as f32,
    ))
}

pub fn fit_path(d: &str, vw: f32, vh: f32, w: f32, h: f32) -> String {
    let Ok(p) = BezPath::from_svg(d) else {
        return d.to_string();
    };
    if vw <= 0.0 || vh <= 0.0 || ((vw - w).abs() < 1e-3 && (vh - h).abs() < 1e-3) {
        return d.to_string();
    }
    let a = kurbo::Affine::scale_non_uniform((w / vw) as f64, (h / vh.max(1e-3)) as f64);
    (a * p).to_svg()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pen_pressure_sets_width() {
        let raw: Vec<(f32, f32)> = (0..40).map(|i| (i as f32 * 10.0, 100.0)).collect();
        let b = Brush {
            size: 20.0,
            smooth: 0.0,
            taper: 0.0,
            speed: 0.0,
        };
        let light = stroke_p(&raw, &vec![0.1; 40], &b).unwrap();
        let hard = stroke_p(&raw, &vec![1.0; 40], &b).unwrap();
        assert!(
            light.4 < hard.4 * 0.4,
            "лёгкий {} против сильного {}",
            light.4,
            hard.4
        );
        assert!(
            (hard.4 - 20.0).abs() < 1.5,
            "полный нажим — полная толщина: {}",
            hard.4
        );

        let ramp: Vec<f32> = (0..40).map(|i| i as f32 / 39.0).collect();
        let (d, ..) = stroke_p(&raw, &ramp, &b).unwrap();
        let ys = |lo: f32, hi: f32| -> f32 {
            let nums: Vec<f32> = d
                .split(|c: char| !(c.is_ascii_digit() || c == '.' || c == '-'))
                .filter_map(|t| t.parse().ok())
                .collect();
            let pts: Vec<(f32, f32)> = nums
                .chunks(2)
                .filter(|c| c.len() == 2)
                .map(|c| (c[0], c[1]))
                .filter(|p| p.0 >= lo && p.0 <= hi)
                .collect();
            pts.iter().map(|p| p.1).fold(f32::MIN, f32::max)
                - pts.iter().map(|p| p.1).fold(f32::MAX, f32::min)
        };
        assert!(
            ys(300.0, 360.0) > ys(20.0, 80.0) * 2.0,
            "конец {} против начала {}",
            ys(300.0, 360.0),
            ys(20.0, 80.0)
        );
    }

    #[test]
    fn streamline_calms_jitter_and_reaches_the_end() {
        let raw: Vec<(f32, f32)> = (0..60)
            .map(|i| (i as f32 * 5.0, if i % 2 == 0 { 0.0 } else { 6.0 }))
            .collect();
        let s = streamline(&raw, 0.6);
        let jitter = |v: &[(f32, f32)]| {
            v.windows(2).map(|w| (w[1].1 - w[0].1).abs()).sum::<f32>() / v.len() as f32
        };
        assert!(
            jitter(&s) < jitter(&raw) * 0.4,
            "{} против {}",
            jitter(&s),
            jitter(&raw)
        );
        assert_eq!(*s.last().unwrap(), *raw.last().unwrap());
    }

    #[test]
    fn simplify_keeps_corners_and_drops_straight_points() {
        let line: Vec<(f32, f32)> = (0..50)
            .map(|i| (i as f32, 0.0))
            .chain((1..50).map(|i| (49.0, i as f32)))
            .collect();
        let s = simplify(&line, 0.5);
        assert_eq!(s, vec![(0.0, 0.0), (49.0, 0.0), (49.0, 49.0)]);
    }

    #[test]
    fn a_brush_stroke_becomes_a_tapered_outline() {
        let raw: Vec<(f32, f32)> = (0..80).map(|i| (100.0 + i as f32 * 4.0, 200.0)).collect();
        let b = Brush {
            size: 20.0,
            smooth: 0.3,
            taper: 0.3,
            speed: 0.0,
        };
        let (d, x, y, w, h) = stroke(&raw, &b).unwrap();
        assert!(
            (x - 100.0).abs() < 12.0 && (w - 316.0).abs() < 25.0,
            "рамка {x} {w}"
        );
        assert!(
            (y - 190.0).abs() < 2.0 && (h - 20.0).abs() < 2.0,
            "толщина {y} {h}"
        );
        let p = BezPath::from_svg(&d).unwrap();
        let mid = p.winding(Point::new(158.0, 10.0));
        let tip = p.winding(Point::new(4.0, 2.0));
        assert!(mid != 0 && tip == 0, "середина залита, кончик сужен");
        let dot = stroke(&[(50.0, 50.0)], &b).unwrap();
        assert_eq!((dot.1, dot.2, dot.3), (40.0, 40.0, 20.0));
        assert!(BezPath::from_svg(&dot.0).is_ok(), "{}", dot.0);
    }

    #[test]
    fn pen_anchors_make_lines_and_curves() {
        let a = [
            Anchor {
                x: 10.0,
                y: 10.0,
                ..Anchor::default()
            },
            Anchor {
                x: 110.0,
                y: 10.0,
                hin: (-30.0, 40.0),
                hout: (0.0, 0.0),
            },
            Anchor {
                x: 110.0,
                y: 110.0,
                ..Anchor::default()
            },
        ];
        let (d, x, y, w, _) = pen_path(&a, true).unwrap();
        assert_eq!((x, y), (10.0, 10.0));
        assert!((w - 100.0).abs() < 1e-3);
        assert!(
            d.contains('C') && d.contains('L') && d.ends_with('Z'),
            "{d}"
        );
        assert!(pen_path(&a[..1], false).is_none());
    }

    #[test]
    fn paths_scale_into_the_node_box() {
        let d = fit_path("M0 0 L100 0 L100 100 Z", 100.0, 100.0, 300.0, 50.0);
        let b = BezPath::from_svg(&d).unwrap().bounding_box();
        assert_eq!((b.width(), b.height()), (300.0, 50.0));
    }
}
