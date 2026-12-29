//! Clipper — DAW.
use std::sync::{Arc, Mutex};

use super::forge::os::Quad;

pub fn os_latency() -> usize {
    static L: std::sync::OnceLock<usize> = std::sync::OnceLock::new();
    *L.get_or_init(|| {
        let mut q = Quad::default();
        (0..256)
            .map(|i| q.process(if i == 0 { 1.0 } else { 0.0 }, |v| v).abs())
            .enumerate()
            .fold(
                (0, 0.0f32),
                |best, (i, v)| if v > best.1 { (i, v) } else { best },
            )
            .0
    })
}

pub const TAP_STEP: usize = 128;
pub const TAP_POINTS: usize = 750;

pub struct Clipper {
    os: [Quad; 2],
    acc: (f32, f32, usize),
    pub tap: Arc<Mutex<Vec<f32>>>,
    pub gr: f32,
    cap: f32,
    drive: f32,
    start: f32,
    width: f32,
}

impl Default for Clipper {
    fn default() -> Self {
        Clipper {
            os: [Quad::default(), Quad::default()],
            acc: (0.0, 0.0, 0),
            tap: Arc::new(Mutex::new(Vec::with_capacity(TAP_POINTS * 2))),
            gr: 0.0,
            cap: 1.0,
            drive: 1.0,
            start: 1.0,
            width: 0.0,
        }
    }
}

#[inline]
fn shape(v: f32, cap: f32, start: f32, width: f32) -> f32 {
    let magnitude = v.abs();
    if width <= 0.000_001 || magnitude <= start {
        v.clamp(-cap, cap)
    } else {
        let top = (1.0 - (magnitude - start) / (2.0 * width)).max(0.0);
        v.signum() * (cap - width * top * top)
    }
}

impl Clipper {
    pub fn set(&mut self, p: &[f32]) {
        self.cap = 10f32.powf(p[0] / 20.0);
        self.drive = 10f32.powf(p[1] / 20.0);
        self.start = self.cap * (1.0 - p[2].clamp(0.0, 1.0));
        self.width = self.cap - self.start;
    }

    #[inline]
    pub fn tick(&mut self, x: f32, y: f32, tap: bool) -> (f32, f32) {
        let (cap, start, width) = (self.cap, self.start, self.width);
        let (xi, yi) = (x * self.drive, y * self.drive);
        let xo = self.os[0]
            .process(xi, |s| shape(s, cap, start, width))
            .clamp(-cap, cap);
        let yo = self.os[1]
            .process(yi, |s| shape(s, cap, start, width))
            .clamp(-cap, cap);
        let peak_in = xi.abs().max(yi.abs());
        let peak_out = xo.abs().max(yo.abs());
        if peak_in > cap && peak_out > 1e-9 {
            self.gr = self.gr.max(20.0 * (peak_in / peak_out).log10());
        }
        if tap {
            self.acc.0 = self.acc.0.max(peak_in);
            self.acc.1 = self.acc.1.max(peak_out);
            self.acc.2 += 1;
            if self.acc.2 >= TAP_STEP {
                if let Ok(mut b) = self.tap.try_lock() {
                    b.push(self.acc.0);
                    b.push(self.acc.1);
                    let over = b.len().saturating_sub(TAP_POINTS * 2);
                    if over > 0 {
                        b.drain(..over);
                    }
                }
                self.acc = (0.0, 0.0, 0);
            }
        }
        (xo, yo)
    }
}

pub fn paths(tap: &[f32], ceiling_db: f32) -> (String, String) {
    use std::fmt::Write as _;
    let y = |v: f32| {
        let d = 20.0 * v.max(1e-6).log10();
        (((6.0 - d.clamp(-24.0, 6.0)) / 30.0) * 96.0 + 2.0).clamp(1.0, 99.0)
    };
    let n = tap.len() / 2;
    let (mut out, mut inp) = (String::new(), String::new());
    for i in 0..n {
        let x = i as f32 / (TAP_POINTS - 1) as f32 * 300.0;
        let _ = write!(
            out,
            "{}{x:.1} {:.1} ",
            if i == 0 { "M" } else { "L" },
            y(tap[i * 2 + 1])
        );
        let _ = write!(
            inp,
            "{}{x:.1} {:.1} ",
            if i == 0 { "M" } else { "L" },
            y(tap[i * 2])
        );
    }
    let cy = y(10f32.powf(ceiling_db / 20.0));
    let _ = write!(inp, "M0 {cy:.1} L300 {cy:.1} ");
    (out, inp)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tone(hz: f32, n: usize, amp: f32) -> Vec<f32> {
        (0..n)
            .map(|i| (std::f32::consts::TAU * hz * i as f32 / 48_000.0).sin() * amp)
            .collect()
    }

    fn band(x: &[f32], hz: f32) -> f32 {
        let w = std::f32::consts::TAU * hz / 48_000.0;
        let c = 2.0 * w.cos();
        let (mut s1, mut s2) = (0.0f32, 0.0f32);
        for &v in x {
            let s0 = v + c * s1 - s2;
            s2 = s1;
            s1 = s0;
        }
        (s1 * s1 + s2 * s2 - c * s1 * s2).sqrt()
    }

    #[test]
    fn never_over_the_ceiling_and_reports_reduction() {
        let mut c = Clipper::default();
        c.set(&[-1.0, 12.0, 0.0]);
        let x = tone(1000.0, 4800, 0.8);
        let cap = 10f32.powf(-1.0 / 20.0);
        let out: Vec<f32> = x.iter().map(|v| c.tick(*v, *v, true).0).collect();
        assert!(out.iter().all(|v| v.abs() <= cap + 1e-6));
        assert!(c.gr > 6.0, "подавление {}", c.gr);
        assert!(
            !c.tap.lock().unwrap().is_empty(),
            "бегущий график наполняется"
        );
    }

    #[test]
    fn oversampling_folds_less_than_plain_clipping() {
        let x = tone(7000.0, 48_000, 2.0);
        let mut c = Clipper::default();
        c.set(&[-1.0, 0.0, 0.0]);
        let os: Vec<f32> = x.iter().map(|v| c.tick(*v, *v, false).0).collect();
        let cap = 10f32.powf(-1.0 / 20.0);
        let plain: Vec<f32> = x.iter().map(|v| v.clamp(-cap, cap)).collect();
        let fold_os = band(&os[4800..], 13_000.0);
        let fold_plain = band(&plain[4800..], 13_000.0);
        assert!(
            fold_os < fold_plain * 0.5,
            "завёрнутое: 4× {fold_os}, без {fold_plain}"
        );
    }
}
