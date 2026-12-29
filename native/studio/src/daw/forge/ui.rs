//! Ui — DAW.
use std::fmt::Write;

use super::fft::fft;
use super::filter::{Filter, Kind};
use super::mods::{LfoParams, LfoShape};
use super::osc::Warp;
use super::table::{self, NAMES};

fn table_name(i: f32) -> &'static str {
    NAMES
        .get(i.round().max(0.0) as usize)
        .map(|(n, _)| *n)
        .unwrap_or("analog")
}

fn warped(w: Warp, amt: f32, p: f32) -> f32 {
    match w {
        Warp::Fm | Warp::FmSub => {
            (p + amt * 0.3 * (p * std::f32::consts::TAU).sin()).rem_euclid(1.0)
        }
        Warp::Off | Warp::Rm => p,
        _ => w.apply(p, amt).0,
    }
}

pub fn table_3d(idx: f32, pos: f32, warp: f32, amt: f32) -> (String, String) {
    let t = table::get(table_name(idx));
    let w = Warp::from_index(warp);
    let rows = t.frames.clamp(1, 24);
    let place = |k: f32, phase: f32, v: f32| -> (f32, f32) {
        let x = 14.0 + 232.0 * phase + 70.0 * k;
        let y = 118.0 - 74.0 * k - 26.0 * v;
        (x, y)
    };
    let mut back = String::new();
    for r in 0..rows {
        let k = if rows > 1 {
            r as f32 / (rows - 1) as f32
        } else {
            0.0
        };
        for i in 0..=96 {
            let ph = i as f32 / 96.0;
            let v = t.sample(warped(w, amt, ph), k, 2);
            let (x, y) = place(k, ph, v);
            let _ = write!(back, "{} {x:.1} {y:.1} ", if i == 0 { "M" } else { "L" });
        }
    }
    let mut front = String::new();
    let k = pos.clamp(0.0, 1.0);
    for i in 0..=160 {
        let ph = i as f32 / 160.0;
        let v = t.sample(warped(w, amt, ph), k, 0);
        let (x, y) = place(k, ph, v);
        let _ = write!(front, "{} {x:.1} {y:.1} ", if i == 0 { "M" } else { "L" });
    }
    (back, front)
}

pub fn table_front(idx: f32, pos: f32, warp: f32, amt: f32) -> String {
    let t = table::get(table_name(idx));
    let w = Warp::from_index(warp);
    let k = pos.clamp(0.0, 1.0);
    let mut front = String::new();
    for i in 0..=120 {
        let ph = i as f32 / 120.0;
        let v = t.sample(warped(w, amt, ph), k, 0);
        let x = 14.0 + 232.0 * ph + 70.0 * k;
        let y = 118.0 - 74.0 * k - 26.0 * v;
        let _ = write!(front, "{} {x:.1} {y:.1} ", if i == 0 { "M" } else { "L" });
    }
    front
}

pub fn filter_response(kind: f32, cut: f32, res: f32, drive: f32) -> String {
    let sr = 48000.0;
    let n = 4096;
    let k = Kind::from_index(kind);
    let mut f = Filter::default();
    let mut re = vec![0.0f64; n];
    let mut im = vec![0.0f64; n];
    for (i, slot) in re.iter_mut().enumerate() {
        let x = if i == 0 { 0.25 } else { 0.0 };
        *slot = f.tick(k, x, cut, res, drive * 0.0, sr) as f64 * 4.0;
    }
    fft(&mut re, &mut im, false);
    let mut path = String::new();
    for i in 0..=160 {
        let x = i as f32 / 160.0;
        let hz = 20.0 * 1000f32.powf(x);
        let bin = ((hz / sr) * n as f32)
            .round()
            .clamp(1.0, (n / 2 - 1) as f32) as usize;
        let mag = (re[bin] * re[bin] + im[bin] * im[bin]).sqrt().max(1e-6);
        let db = (20.0 * mag.log10()) as f32;
        let y = (40.0 - db * 1.25).clamp(2.0, 98.0);
        let _ = write!(
            path,
            "{} {:.1} {y:.1} ",
            if i == 0 { "M" } else { "L" },
            x * 320.0
        );
    }
    path
}

pub fn envelope(a: f32, h: f32, d: f32, s: f32, r: f32, curve: f32) -> String {
    let bend = |x: f32| -> f32 {
        if curve.abs() < 1e-3 {
            x
        } else {
            (1.0 - (-curve * 4.0 * x).exp()) / (1.0 - (-curve * 4.0).exp())
        }
    };

    let span = |t: f32| (t.max(0.0005).ln() - 0.0005f32.ln()) / (10f32.ln() - 0.0005f32.ln());
    let (wa, wh, wd, wr) = (
        span(a) * 80.0 + 4.0,
        span(h) * 40.0,
        span(d) * 80.0 + 4.0,
        span(r) * 80.0 + 4.0,
    );
    let ws = 320.0 - wa - wh - wd - wr;
    let y = |v: f32| 92.0 - 84.0 * v;
    let mut p = format!("M 0 {:.1} ", y(0.0));
    let mut x = 0.0;
    for i in 1..=24 {
        let t = i as f32 / 24.0;
        let _ = write!(p, "L {:.1} {:.1} ", x + wa * t, y(bend(t)));
    }
    x += wa;
    let _ = write!(p, "L {:.1} {:.1} ", x + wh, y(1.0));
    x += wh;
    for i in 1..=24 {
        let t = i as f32 / 24.0;
        let _ = write!(
            p,
            "L {:.1} {:.1} ",
            x + wd * t,
            y(1.0 - (1.0 - s) * bend(t))
        );
    }
    x += wd;
    let _ = write!(p, "L {:.1} {:.1} ", x + ws.max(10.0), y(s));
    x += ws.max(10.0);
    for i in 1..=24 {
        let t = i as f32 / 24.0;
        let _ = write!(
            p,
            "L {:.1} {:.1} ",
            (x + wr * t).min(320.0),
            y(s * (1.0 - bend(t)))
        );
    }
    p
}

pub fn lfo(p: &LfoParams) -> String {
    let rnd = [0.65f32, 0.15, 0.95, 0.4, 0.75, 0.05, 0.55, 0.85];
    let mut out = String::new();
    for i in 0..=320 {
        let x = i as f32 / 320.0;
        let v = match p.shape {
            LfoShape::SampleHold => rnd[((x * 8.0) as usize).min(7)],
            LfoShape::Smooth => {
                let f = x * 8.0;
                let i0 = (f as usize).min(7);
                let t = f - i0 as f32;
                let t = t * t * (3.0 - 2.0 * t);
                rnd[i0] + (rnd[(i0 + 1) % 8] - rnd[i0]) * t
            }
            _ => p.shape_at(x),
        };
        let _ = write!(
            out,
            "{} {:.1} {:.1} ",
            if i == 0 { "M" } else { "L" },
            x * 320.0,
            94.0 - 88.0 * v
        );
    }
    out
}

pub fn lfo_points(p: &LfoParams) -> Vec<(f32, f32)> {
    if p.shape != LfoShape::Custom {
        return Vec::new();
    }
    p.curve.pts[..p.curve.n]
        .iter()
        .map(|(x, y, _)| (x * 320.0, 94.0 - 88.0 * y))
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pictures_are_paths() {
        let (b, f) = table_3d(4.0, 0.5, 8.0, 0.4);
        assert!(b.starts_with('M') && f.starts_with('M') && b.len() > f.len());
        let lp = filter_response(1.0, 1000.0, 0.5, 0.0);
        assert!(lp.matches('L').count() == 160);
        assert!(envelope(0.01, 0.0, 0.3, 0.6, 0.5, 0.6).starts_with("M 0"));
        assert!(
            lfo(&LfoParams {
                shape: LfoShape::Riddim,
                ..Default::default()
            })
            .starts_with('M')
        );
    }
}
