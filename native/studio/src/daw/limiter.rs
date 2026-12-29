//! Limiter — DAW.
use std::collections::VecDeque;

pub struct Limiter {
    la: usize,
    delay: Vec<[f32; 2]>,
    at: usize,
    hold: VecDeque<(u64, f32)>,
    t: u64,
    boxbuf: Vec<f32>,
    bat: usize,
    bsum: f64,
    smooth: f32,
    hist: [[f32; 2 * K]; 2],
    hat: usize,
    pub gr: f32,
}

const K: usize = 12;

fn phases() -> &'static [[f32; 2 * K]; 3] {
    static T: std::sync::OnceLock<[[f32; 2 * K]; 3]> = std::sync::OnceLock::new();
    T.get_or_init(|| {
        let mut t = [[0.0f32; 2 * K]; 3];
        for (ph, row) in t.iter_mut().enumerate() {
            let frac = (ph + 1) as f64 / 4.0;
            for (j, v) in row.iter_mut().enumerate() {
                let d = (j as f64 - (K as f64 - 1.0)) - frac;
                let sinc = if d.abs() < 1e-9 {
                    1.0
                } else {
                    (std::f64::consts::PI * d).sin() / (std::f64::consts::PI * d)
                };
                let w = 0.5 + 0.5 * (std::f64::consts::PI * d / K as f64).cos();
                *v = (sinc * w) as f32;
            }
        }
        t
    })
}

#[inline]
pub fn ring_peak(ring: &[f32; 2 * K], at: usize) -> f32 {
    let n = 2 * K;
    let get = |j: usize| ring[(at + j) % n];
    let mut pk = get(K - 1).abs().max(get(K).abs());
    for row in phases() {
        let mut acc = 0.0f32;
        for (j, c) in row.iter().enumerate() {
            acc += get(j) * c;
        }
        pk = pk.max(acc.abs());
    }
    pk
}

pub const RING: usize = 2 * K;

impl Limiter {
    pub fn new(sr: f32, lookahead_ms: f32) -> Self {
        let la = ((lookahead_ms.clamp(0.5, 10.0) * 0.001 * sr).round() as usize).max(1);
        Limiter {
            la,
            delay: vec![[0.0; 2]; la + K],
            at: 0,
            hold: VecDeque::with_capacity(la + 4),
            t: 0,
            boxbuf: vec![1.0; la + 1],
            bat: 0,
            bsum: (la + 1) as f64,
            smooth: 1.0,
            hist: [[0.0; 2 * K]; 2],
            hat: 0,
            gr: 0.0,
        }
    }

    pub fn lookahead(&self) -> usize {
        self.la
    }

    pub fn latency(&self) -> usize {
        self.la + K
    }

    #[inline]
    pub fn tick(&mut self, x: f32, y: f32, ceil: f32, rel: f32) -> (f32, f32) {
        let n = 2 * K;
        self.hist[0][self.hat] = x;
        self.hist[1][self.hat] = y;
        self.hat = (self.hat + 1) % n;
        let mut pk = 0.0f32;
        for h in &self.hist {
            let at = |j: usize| h[(self.hat + j) % n];
            pk = pk.max(at(K - 1).abs()).max(at(K).abs());
            for row in phases() {
                let mut acc = 0.0f32;
                for (j, c) in row.iter().enumerate() {
                    acc += at(j) * c;
                }
                pk = pk.max(acc.abs());
            }
        }

        let pk = pk * 1.006;
        let need = if pk > ceil { ceil / pk } else { 1.0 };

        while self.hold.back().is_some_and(|b| b.1 >= need) {
            self.hold.pop_back();
        }
        self.hold.push_back((self.t, need));
        let win = (self.la + 2) as u64;
        while self.hold.front().is_some_and(|f| f.0 + win <= self.t) {
            self.hold.pop_front();
        }
        self.t += 1;
        let held = self.hold.front().map_or(1.0, |f| f.1);
        self.smooth = if held < self.smooth {
            held
        } else {
            self.smooth + (held - self.smooth) * (1.0 - rel)
        };
        let b = self.boxbuf.len();
        self.bsum += f64::from(self.smooth) - f64::from(self.boxbuf[self.bat]);
        self.boxbuf[self.bat] = self.smooth;
        self.bat = (self.bat + 1) % b;
        if self.bat == 0 {
            self.bsum = self.boxbuf.iter().map(|v| f64::from(*v)).sum();
        }
        let g = (self.bsum / b as f64).min(1.0) as f32;
        let [dx, dy] = self.delay[self.at];
        self.delay[self.at] = [x, y];
        self.at = (self.at + 1) % self.delay.len();
        if g < 1.0 {
            self.gr = self.gr.max(-20.0 * g.max(1e-6).log10());
        }
        ((dx * g).clamp(-ceil, ceil), (dy * g).clamp(-ceil, ceil))
    }
}

#[derive(Default)]
pub struct Lag {
    buf: Vec<[f32; 2]>,
    at: usize,
}

impl Lag {
    pub fn is_empty(&self) -> bool {
        self.buf.is_empty()
    }

    #[inline]
    pub fn tick(&mut self, x: f32, y: f32, n: usize) -> (f32, f32) {
        if self.buf.len() != n {
            self.buf = vec![[0.0; 2]; n];
            self.at = 0;
        }
        if n == 0 {
            return (x, y);
        }
        let [a, b] = self.buf[self.at];
        self.buf[self.at] = [x, y];
        self.at = (self.at + 1) % n;
        (a, b)
    }
}

pub fn release_coef(ms: f32, sr: f32) -> f32 {
    (-1.0 / (ms.max(1.0) * 0.001 * sr)).exp()
}

#[cfg(test)]
pub(super) mod tests {
    use serde_json::json;

    use super::super::engine::fx_run;
    use super::super::model::FxDef;

    pub fn true_peak_db(x: &[f32]) -> f32 {
        const OS: usize = 8;
        const HALF: isize = 16;
        let mut peak = x.iter().fold(0.0f32, |m, v| m.max(v.abs()));
        for n in HALF as usize..x.len().saturating_sub(HALF as usize) {
            for k in 1..OS {
                let frac = k as f32 / OS as f32;
                let mut acc = 0.0f32;
                for j in -HALF + 1..=HALF {
                    let t = j as f32 - frac;
                    let sinc = if t.abs() < 1e-6 {
                        1.0
                    } else {
                        (std::f32::consts::PI * t).sin() / (std::f32::consts::PI * t)
                    };
                    let w = 0.5 + 0.5 * (std::f32::consts::PI * t / HALF as f32).cos();
                    acc += x[(n as isize + j) as usize] * sinc * w;
                }
                peak = peak.max(acc.abs());
            }
        }
        20.0 * peak.max(1e-9).log10()
    }

    pub fn sine(hz: f32, amp: f32, phase: f32, n: usize) -> Vec<f32> {
        (0..n)
            .map(|i| (i as f32 * hz / 48_000.0 * std::f32::consts::TAU + phase).sin() * amp)
            .collect()
    }

    pub fn run(kind: &str, p: serde_json::Value, l: &mut [f32], r: &mut [f32]) {
        fx_run(
            &FxDef::from_json(&json!({"type": kind, "p": p})).unwrap(),
            l,
            r,
        );
    }

    #[test]
    fn the_limiter_holds_the_true_peak_ceiling() {
        let mut l = sine(12_000.0, 1.4, std::f32::consts::FRAC_PI_4, 24_000);
        let mut r = l.clone();
        run(
            "limiter",
            json!({"ceiling": -1.0, "input": 0.0, "release": 85.0}),
            &mut l,
            &mut r,
        );
        let tp = true_peak_db(&l[4_800..]);
        assert!(tp <= -0.9, "истинный пик {tp:.2} дБ выше потолка −1");
    }

    #[test]
    fn a_sudden_hit_never_passes_the_ceiling() {
        let n = 24_000;
        let mut l: Vec<f32> = (0..n)
            .map(|i| {
                if i < 6_000 {
                    0.0
                } else {
                    let t = (i - 6_000) as f32 / 48_000.0;
                    4.0 * (-t * 18.0).exp() * (t * 55.0 * std::f32::consts::TAU + 1.0).sin()
                        + 0.5 * (t * 9_000.0 * std::f32::consts::TAU).sin()
                }
            })
            .collect();
        let mut r = l.clone();
        run(
            "limiter",
            json!({"ceiling": -1.0, "release": 60.0}),
            &mut l,
            &mut r,
        );
        let tp = true_peak_db(&l);
        assert!(tp <= -0.95, "истинный пик {tp:.2}");
    }

    #[test]
    fn below_the_ceiling_the_limiter_only_delays() {
        let src = sine(440.0, 0.3, 0.0, 9_600);
        let (mut l, mut r) = (src.clone(), src.clone());
        run("limiter", json!({"ceiling": -1.0}), &mut l, &mut r);
        let lag = (0..600)
            .min_by(|a, b| {
                let e = |d: usize| {
                    src[..8_000]
                        .iter()
                        .zip(&l[d..d + 8_000])
                        .map(|(x, y)| (x - y).powi(2))
                        .sum::<f32>()
                };
                e(*a).total_cmp(&e(*b))
            })
            .unwrap();
        let err = src[..8_000]
            .iter()
            .zip(&l[lag..lag + 8_000])
            .fold(0.0f32, |m, (x, y)| m.max((x - y).abs()));
        assert!(err < 1e-4, "ошибка {err} при сдвиге {lag}");
    }

    #[test]
    fn master_bands_split_steeply_and_move() {
        use super::super::model::FxDef;
        let resp = |p: serde_json::Value, f: f32| {
            let def = FxDef::from_json(&json!({"type": "master", "p": p})).unwrap();
            super::super::engine::fx_response(&def, &[f])[0]
        };
        let base = json!({"density": 0.0, "low": -6.0, "high": 0.0, "width": 1.0, "ceiling": 0.0, "loud": 0.0});
        let at250 = resp(base.clone(), 250.0);
        let at40 = resp(base.clone(), 40.0);
        assert!(at250 > -0.3, "250 Гц задело: {at250}");
        assert!((at40 + 6.0).abs() < 0.8, "40 Гц: {at40}");
        let mut moved = base.clone();
        moved["x_low"] = json!(400.0);
        let at250m = resp(moved, 250.0);
        assert!(at250m < -4.0, "раздел 400 Гц не сдвинулся: {at250m}");
    }

    #[test]
    fn the_master_is_clean_when_it_has_nothing_to_do() {
        let n = 48_000;
        let mut l = sine(1_000.0, 0.5, 0.0, n);
        let mut r = l.clone();
        run(
            "master",
            json!({"density": 0.0, "low": 0.0, "high": 0.0, "width": 1.0, "ceiling": -1.0, "loud": 0.0}),
            &mut l,
            &mut r,
        );
        let tail = &l[n / 2..];
        let amp = |hz: f32| {
            let (mut c, mut s) = (0.0f64, 0.0f64);
            for (i, v) in tail.iter().enumerate() {
                let ph = f64::from(i as f32 * hz / 48_000.0) * std::f64::consts::TAU;
                c += f64::from(*v) * ph.cos();
                s += f64::from(*v) * ph.sin();
            }
            (c * c + s * s).sqrt() * 2.0 / tail.len() as f64
        };
        let h3 = 20.0 * (amp(3_000.0) / amp(1_000.0)).log10();
        assert!(h3 < -70.0, "третья гармоника {h3:.1} дБ");
    }

    #[test]
    fn a_loud_master_holds_the_true_peak() {
        let n = 48_000;
        let bass = sine(55.0, 0.5, 0.0, n);
        let top = sine(11_500.0, 0.3, 0.3, n);
        let mut l: Vec<f32> = bass.iter().zip(&top).map(|(a, b)| a + b).collect();
        let mut r = l.clone();
        run(
            "master",
            json!({"density": 0.5, "ceiling": -1.0, "loud": 9.0}),
            &mut l,
            &mut r,
        );
        let tp = true_peak_db(&l[9_600..]).max(true_peak_db(&r[9_600..]));
        assert!(tp <= -0.9, "истинный пик {tp:.2}");
    }
}
