//! Geom — design.
pub type Rect = (f32, f32, f32, f32);

pub fn snap(b: Rect, others: &[Rect], tol: f32) -> (f32, f32, Vec<f32>, Vec<f32>) {
    let xs = |r: Rect| [r.0, r.0 + r.2 / 2.0, r.0 + r.2];
    let ys = |r: Rect| [r.1, r.1 + r.3 / 2.0, r.1 + r.3];
    let best = |mine: [f32; 3], theirs: &dyn Fn(Rect) -> [f32; 3]| -> Option<f32> {
        let mut out: Option<f32> = None;
        for o in others {
            for t in theirs(*o) {
                for m in mine {
                    let d = t - m;
                    if d.abs() <= tol && out.is_none_or(|v| d.abs() < v.abs()) {
                        out = Some(d);
                    }
                }
            }
        }
        out
    };
    let dx = best(xs(b), &xs).unwrap_or(0.0);
    let dy = best(ys(b), &ys).unwrap_or(0.0);
    let moved = (b.0 + dx, b.1 + dy, b.2, b.3);
    let near = |a: f32, b: f32| (a - b).abs() < 0.01;
    let mut vx: Vec<f32> = xs(moved)
        .into_iter()
        .filter(|m| others.iter().any(|o| xs(*o).iter().any(|t| near(*t, *m))))
        .collect();
    let mut hy: Vec<f32> = ys(moved)
        .into_iter()
        .filter(|m| others.iter().any(|o| ys(*o).iter().any(|t| near(*t, *m))))
        .collect();
    vx.dedup();
    hy.dedup();
    (dx, dy, vx, hy)
}

pub fn align(boxes: &[Rect], fw: f32, fh: f32, mode: &str) -> Vec<(f32, f32)> {
    if boxes.is_empty() {
        return Vec::new();
    }
    let (x0, y0, x1, y1) = if boxes.len() == 1 {
        (0.0, 0.0, fw, fh)
    } else {
        boxes
            .iter()
            .fold((f32::MAX, f32::MAX, f32::MIN, f32::MIN), |a, b| {
                (
                    a.0.min(b.0),
                    a.1.min(b.1),
                    a.2.max(b.0 + b.2),
                    a.3.max(b.1 + b.3),
                )
            })
    };
    match mode {
        "dist-h" | "dist-v" if boxes.len() >= 3 => {
            let h = mode == "dist-h";
            let mut order: Vec<usize> = (0..boxes.len()).collect();
            order.sort_by(|&a, &b| {
                if h {
                    boxes[a].0.total_cmp(&boxes[b].0)
                } else {
                    boxes[a].1.total_cmp(&boxes[b].1)
                }
            });
            let size: f32 = boxes.iter().map(|b| if h { b.2 } else { b.3 }).sum();
            let span = if h { x1 - x0 } else { y1 - y0 };
            let gap = (span - size) / (boxes.len() - 1) as f32;
            let mut out = vec![(0.0, 0.0); boxes.len()];
            let mut at = if h { x0 } else { y0 };
            for i in order {
                let b = boxes[i];
                out[i] = if h { (at - b.0, 0.0) } else { (0.0, at - b.1) };
                at += (if h { b.2 } else { b.3 }) + gap;
            }
            out
        }
        _ => boxes
            .iter()
            .map(|b| match mode {
                "left" => (x0 - b.0, 0.0),
                "hcenter" => ((x0 + x1) / 2.0 - (b.0 + b.2 / 2.0), 0.0),
                "right" => (x1 - (b.0 + b.2), 0.0),
                "top" => (0.0, y0 - b.1),
                "vcenter" => (0.0, (y0 + y1) / 2.0 - (b.1 + b.3 / 2.0)),
                "bottom" => (0.0, y1 - (b.1 + b.3)),
                _ => (0.0, 0.0),
            })
            .collect(),
    }
}

pub fn stack(
    sizes: &[(f32, f32)],
    row: bool,
    gap: f32,
    pad: f32,
    align: &str,
    box_: (f32, f32),
) -> (Vec<(f32, f32)>, (f32, f32)) {
    let main: f32 = sizes
        .iter()
        .map(|s| if row { s.0 } else { s.1 })
        .sum::<f32>()
        + gap * sizes.len().saturating_sub(1) as f32;
    let cross = sizes
        .iter()
        .map(|s| if row { s.1 } else { s.0 })
        .fold(0.0, f32::max);
    let hug = if row {
        (main + 2.0 * pad, cross + 2.0 * pad)
    } else {
        (cross + 2.0 * pad, main + 2.0 * pad)
    };
    let room = (if row { box_.1 } else { box_.0 }) - 2.0 * pad;
    let mut at = pad;
    let out = sizes
        .iter()
        .map(|&(w, h)| {
            let c = if row { h } else { w };
            let off = pad
                + match align {
                    "center" => (room - c) / 2.0,
                    "end" => room - c,
                    _ => 0.0,
                };
            let p = if row { (at, off) } else { (off, at) };
            at += (if row { w } else { h }) + gap;
            p
        })
        .collect();
    (out, hug)
}

pub fn angle(cx: f32, cy: f32, x: f32, y: f32) -> f32 {
    (x - cx).atan2(-(y - cy)).to_degrees()
}

pub fn hsv_hex(h: f32, s: f32, v: f32, a: f32) -> String {
    let (h, s, v) = (
        h.rem_euclid(360.0) / 60.0,
        s.clamp(0.0, 1.0),
        v.clamp(0.0, 1.0),
    );
    let c = v * s;
    let x = c * (1.0 - (h % 2.0 - 1.0).abs());
    let (r, g, b) = match h as i32 {
        0 => (c, x, 0.0),
        1 => (x, c, 0.0),
        2 => (0.0, c, x),
        3 => (0.0, x, c),
        4 => (x, 0.0, c),
        _ => (c, 0.0, x),
    };
    let m = v - c;
    let to = |u: f32| ((u + m) * 255.0).round().clamp(0.0, 255.0) as u8;
    let alpha = (a.clamp(0.0, 1.0) * 255.0).round() as u8;
    if alpha == 255 {
        format!("#{:02x}{:02x}{:02x}", to(r), to(g), to(b))
    } else {
        format!("#{:02x}{:02x}{:02x}{alpha:02x}", to(r), to(g), to(b))
    }
}

pub fn hex_hsv(hex: &str) -> (f32, f32, f32, f32) {
    let h = hex.trim_start_matches('#');
    let v = |i: usize| {
        u8::from_str_radix(h.get(i..i + 2).unwrap_or("00"), 16).unwrap_or(0) as f32 / 255.0
    };
    let (r, g, b) = (v(0), v(2), v(4));
    let a = if h.len() >= 8 { v(6) } else { 1.0 };
    let (mx, mn) = (r.max(g).max(b), r.min(g).min(b));
    let d = mx - mn;
    let hue = if d < 1e-6 {
        0.0
    } else if mx == r {
        60.0 * ((g - b) / d).rem_euclid(6.0)
    } else if mx == g {
        60.0 * ((b - r) / d + 2.0)
    } else {
        60.0 * ((r - g) / d + 4.0)
    };
    (hue, if mx > 0.0 { d / mx } else { 0.0 }, mx, a)
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Quick {
    Line(f32, f32, f32, f32),
    Ellipse(Rect),
    Rect(Rect),
}

pub fn quick_shape(p: &[(f32, f32)]) -> Option<Quick> {
    if p.len() < 6 {
        return None;
    }
    let (a, b) = (p[0], p[p.len() - 1]);
    let (x0, y0, x1, y1) = p
        .iter()
        .fold((f32::MAX, f32::MAX, f32::MIN, f32::MIN), |r, q| {
            (r.0.min(q.0), r.1.min(q.1), r.2.max(q.0), r.3.max(q.1))
        });
    let (w, h) = (x1 - x0, y1 - y0);
    let size = w.max(h).max(1.0);
    let chord = ((b.0 - a.0).powi(2) + (b.1 - a.1).powi(2)).sqrt();
    if chord > size * 0.6 {
        let far = p
            .iter()
            .map(|q| ((q.0 - a.0) * (b.1 - a.1) - (q.1 - a.1) * (b.0 - a.0)).abs() / chord)
            .fold(0.0, f32::max);
        return (far < chord * 0.06).then_some(Quick::Line(a.0, a.1, b.0, b.1));
    }
    if chord > size * 0.25 {
        return None;
    }

    let k = (0..p.len())
        .max_by(|&i, &j| {
            let d = |q: (f32, f32)| (q.0 - a.0).powi(2) + (q.1 - a.1).powi(2);
            d(p[i]).total_cmp(&d(p[j]))
        })
        .unwrap_or(0);
    let mut simple = super::brush::simplify(&p[..=k], size * 0.08);
    simple.extend(
        super::brush::simplify(&p[k..], size * 0.08)
            .into_iter()
            .skip(1),
    );
    let corners = if simple.len() >= 2 && {
        let (s, e) = (simple[0], simple[simple.len() - 1]);
        ((s.0 - e.0).powi(2) + (s.1 - e.1).powi(2)).sqrt() < size * 0.25
    } {
        simple.len() - 1
    } else {
        simple.len()
    };
    if corners == 4 {
        return Some(Quick::Rect((x0, y0, w, h)));
    }
    let (cx, cy) = (x0 + w / 2.0, y0 + h / 2.0);
    let err = p
        .iter()
        .map(|q| {
            let (dx, dy) = (
                (q.0 - cx) / (w / 2.0).max(1.0),
                (q.1 - cy) / (h / 2.0).max(1.0),
            );
            ((dx * dx + dy * dy).sqrt() - 1.0).abs()
        })
        .sum::<f32>()
        / p.len() as f32;
    (err < 0.12).then_some(Quick::Ellipse((x0, y0, w, h)))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn quick_shapes_are_recognised() {
        let line: Vec<(f32, f32)> = (0..40)
            .map(|i| (i as f32 * 5.0, 100.0 + if i % 2 == 0 { 2.0 } else { -2.0 }))
            .collect();
        assert!(matches!(quick_shape(&line), Some(Quick::Line(..))));
        let circle: Vec<(f32, f32)> = (0..=60)
            .map(|i| {
                let a = std::f32::consts::TAU * i as f32 / 60.0;
                let r = 80.0 + (i as f32 * 1.7).sin() * 3.0;
                (200.0 + r * a.cos(), 200.0 + r * a.sin())
            })
            .collect();
        assert!(
            matches!(quick_shape(&circle), Some(Quick::Ellipse(_))),
            "{:?}",
            quick_shape(&circle)
        );
        let mut sq = Vec::new();
        for i in 0..20 {
            sq.push((i as f32 * 5.0, 0.0));
        }
        for i in 0..20 {
            sq.push((100.0, i as f32 * 5.0));
        }
        for i in 0..20 {
            sq.push((100.0 - i as f32 * 5.0, 100.0));
        }
        for i in 0..=20 {
            sq.push((0.0, 100.0 - i as f32 * 5.0));
        }
        assert_eq!(
            quick_shape(&sq),
            Some(Quick::Rect((0.0, 0.0, 100.0, 100.0)))
        );
        let squiggle: Vec<(f32, f32)> = (0..50)
            .map(|i| (i as f32 * 4.0, (i as f32 * 0.7).sin() * 60.0))
            .collect();
        assert_eq!(quick_shape(&squiggle), None);
    }

    #[test]
    fn boxes_snap_to_neighbours_with_guides() {
        let others = [(100.0, 100.0, 200.0, 50.0)];
        let (dx, dy, vx, _) = snap((304.0, 400.0, 50.0, 50.0), &others, 6.0);
        assert_eq!((dx, dy), (-4.0, 0.0), "левый край к правому краю соседа");
        assert_eq!(vx, vec![300.0]);
        let (dx, _, _, _) = snap((178.0, 400.0, 50.0, 50.0), &others, 6.0);
        assert_eq!(dx, -3.0, "центр к центру (203 → 200)");
        let (dx, dy, vx, hy) = snap((500.0, 500.0, 10.0, 10.0), &others, 6.0);
        assert_eq!((dx, dy, vx.len(), hy.len()), (0.0, 0.0, 0, 0));
    }

    #[test]
    fn stacks_lay_children_out() {
        let (pos, hug) = stack(
            &[(100.0, 40.0), (60.0, 20.0)],
            true,
            10.0,
            8.0,
            "center",
            (400.0, 80.0),
        );
        assert_eq!(
            pos,
            vec![(8.0, 20.0), (118.0, 30.0)],
            "строка, по центру поперёк"
        );
        assert_eq!(hug, (186.0, 56.0));
        let (pos, _) = stack(
            &[(100.0, 40.0), (60.0, 20.0)],
            false,
            4.0,
            0.0,
            "end",
            (200.0, 0.0),
        );
        assert_eq!(pos, vec![(100.0, 0.0), (140.0, 44.0)], "колонка, к концу");
    }

    #[test]
    fn alignment_and_distribution() {
        let b = [
            (10.0, 10.0, 20.0, 20.0),
            (50.0, 40.0, 10.0, 10.0),
            (200.0, 0.0, 30.0, 30.0),
        ];
        assert_eq!(
            align(&b, 1000.0, 1000.0, "left"),
            vec![(0.0, 0.0), (-40.0, 0.0), (-190.0, 0.0)]
        );
        assert_eq!(
            align(&b[..1], 1000.0, 600.0, "hcenter"),
            vec![(480.0, 0.0)],
            "одна — к кадру (500 − центр 20)"
        );

        let d = align(&b, 0.0, 0.0, "dist-h");
        let xs: Vec<f32> = b.iter().zip(&d).map(|(b, d)| b.0 + d.0).collect();
        assert_eq!(xs, vec![10.0, 110.0, 200.0]);
    }

    #[test]
    fn colors_round_trip_through_hsv() {
        for hex in ["#7c5cff", "#ff0000", "#16121f", "#ffd27a80"] {
            let (h, s, v, a) = hex_hsv(hex);
            assert_eq!(hsv_hex(h, s, v, a), hex);
        }
        assert!(
            (angle(0.0, 0.0, 10.0, 0.0) - 90.0).abs() < 1e-4,
            "вправо — 90°"
        );
    }
}
