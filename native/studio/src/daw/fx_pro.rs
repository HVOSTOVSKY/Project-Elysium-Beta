//! Fx pro — DAW.
use super::forge::drive::{Shape, shape};
use super::forge::os::Quad;
use super::synth::Svf;

#[inline]
fn db(v: f32) -> f32 {
    10f32.powf(v / 20.0)
}

#[inline]
fn one_pole(hz: f32, sr: f32) -> f32 {
    1.0 - (-std::f32::consts::TAU * hz.max(1.0) / sr).exp()
}

#[derive(Default, Clone, Copy)]
pub struct Bq {
    z1: f32,
    z2: f32,
}

impl Bq {
    #[inline]
    pub fn tick(&mut self, x: f32, c: &[f32; 5]) -> f32 {
        let y = c[0] * x + self.z1;
        self.z1 = c[1] * x - c[3] * y + self.z2;
        self.z2 = c[2] * x - c[4] * y;
        y
    }
}

pub fn butter(f: f32, sr: f32) -> ([f32; 5], [f32; 5]) {
    let w = std::f32::consts::TAU * f.clamp(20.0, sr * 0.45) / sr;
    let (sn, cs) = w.sin_cos();
    let alpha = sn / std::f32::consts::SQRT_2;
    let a0 = 1.0 + alpha;
    let (a1, a2) = (-2.0 * cs / a0, (1.0 - alpha) / a0);
    let lo = [
        (1.0 - cs) / 2.0 / a0,
        (1.0 - cs) / a0,
        (1.0 - cs) / 2.0 / a0,
        a1,
        a2,
    ];
    let hi = [
        (1.0 + cs) / 2.0 / a0,
        -(1.0 + cs) / a0,
        (1.0 + cs) / 2.0 / a0,
        a1,
        a2,
    ];
    (lo, hi)
}

#[derive(Default, Clone, Copy)]
pub struct Lr4 {
    b: [Bq; 4],
}

impl Lr4 {
    #[inline]
    pub fn split(&mut self, x: f32, c: &([f32; 5], [f32; 5])) -> (f32, f32) {
        let l1 = self.b[0].tick(x, &c.0);
        let lo = self.b[1].tick(l1, &c.0);
        let h1 = self.b[2].tick(x, &c.1);
        let hi = self.b[3].tick(h1, &c.1);
        (lo, hi)
    }
}

pub struct Chorus {
    buf: [Vec<f32>; 2],
    i: usize,
    ph: f32,
    fb: [f32; 2],
    lp: [f32; 2],
    hp: [f32; 2],
}

impl Chorus {
    pub fn new(sr: u32) -> Self {
        let n = (sr as usize / 10).max(64);
        Chorus {
            buf: [vec![0.0; n], vec![0.0; n]],
            i: 0,
            ph: 0.0,
            fb: [0.0; 2],
            lp: [0.0; 2],
            hp: [0.0; 2],
        }
    }

    pub fn process(&mut self, l: &mut [f32], r: &mut [f32], sr: f32, p: &[f32], mix: f32) {
        let n = self.buf[0].len();
        let (depth, rate) = (p[0].clamp(0.0, 1.0), p[1].max(0.01));
        let voices = (p[2].round() as usize).clamp(1, 4);
        let base = p[3].clamp(2.0, 40.0) * 0.001 * sr;
        let swing = 0.006 * depth * sr;
        let width = p[4].clamp(0.0, 1.0);
        let fb = p[5].clamp(-0.9, 0.9);
        let a_lp = if p[6] >= 19_999.0 {
            1.0
        } else {
            one_pole(p[6], sr)
        };
        let a_hp = if p[7] <= 20.01 {
            0.0
        } else {
            one_pole(p[7], sr)
        };
        let (dry, wet) = (p[8], p[9]);
        let norm = 1.0 / (voices as f32).sqrt();
        for k in 0..l.len() {
            let (x, y) = (l[k], r[k]);
            self.buf[0][self.i] = x + self.fb[0] * fb;
            self.buf[1][self.i] = y + self.fb[1] * fb;
            self.ph = (self.ph + rate / sr) % 1.0;
            let mut out = [0.0f32; 2];
            for (s, o) in out.iter_mut().enumerate() {
                for v in 0..voices {
                    let ph = self.ph + v as f32 / voices as f32 + s as f32 * 0.25 * width;
                    let d = (base + swing * (std::f32::consts::TAU * ph).sin())
                        .clamp(1.0, (n - 2) as f32);
                    let pos = (self.i as f32 - d).rem_euclid(n as f32);
                    let a = pos as usize % n;
                    let w = pos - pos.floor();
                    let b = &self.buf[s];
                    *o += b[a] + (b[(a + 1) % n] - b[a]) * w;
                }
                *o *= norm;
            }
            self.fb = out;
            for (ch, o) in out.iter_mut().enumerate() {
                self.lp[ch] += (*o - self.lp[ch]) * a_lp;
                self.hp[ch] += (self.lp[ch] - self.hp[ch]) * a_hp;
                *o = self.lp[ch] - if a_hp > 0.0 { self.hp[ch] } else { 0.0 };
            }

            let (m, sd) = ((out[0] + out[1]) * 0.5, (out[0] - out[1]) * 0.5 * width);
            let (wl, wr) = (x * dry + (m + sd) * wet, y * dry + (m - sd) * wet);
            l[k] = x + (wl - x) * mix;
            r[k] = y + (wr - y) * mix;
            self.i = (self.i + 1) % n;
        }
    }
}

pub const DRIVE_TYPES: [&str; 17] = [
    "Классика",
    "Лампа",
    "Мягкий клип",
    "Жёсткий клип",
    "Диод",
    "Синус-фолд",
    "Лин-фолд",
    "Асимметрия",
    "Выпрямитель",
    "Даунсэмпл",
    "Биткраш",
    "Грязь",
    "Крик",
    "Лента",
    "Педаль",
    "Ноль-квадрат",
    "X-шейпер",
];

#[derive(Default)]
pub struct Drive {
    os: [Quad; 2],
    xo: [Lr4; 2],
    tilt: [f32; 2],
    hold: [f32; 2],
    count: f32,
}

impl Drive {
    pub fn process(&mut self, l: &mut [f32], r: &mut [f32], sr: f32, p: &[f32], mix: f32) {
        let amount = p[0].clamp(0.0, 1.0);
        let out = db(p[1]);
        let kind = (p[2].round().max(0.0) as usize).min(DRIVE_TYPES.len() - 1);
        let tone = p[3].clamp(-1.0, 1.0);
        let split = (p[4] > 20.5).then(|| butter(p[4], sr));
        let wet = p[5].clamp(0.0, 1.0);
        let a_tilt = one_pole(1200.0, sr);
        let (g_lo, g_hi) = (db(-6.0 * tone), db(6.0 * tone));
        let hold_n = 1.0 + amount * 31.0;
        let bits = 16.0 - amount * 14.0;
        let q = 2f32.powf(bits - 1.0);
        for k in 0..l.len() {
            let src = [l[k], r[k]];

            self.count += 1.0;
            let take = self.count >= hold_n;
            if take {
                self.count -= hold_n;
            }
            let mut res = [0.0f32; 2];
            for ch in 0..2 {
                let x = src[ch];

                let (low, hi) = match &split {
                    Some(c) => self.xo[ch].split(x, c),
                    None => (0.0, x),
                };
                let y = match kind {
                    0 => self.os[ch].process(hi, |v| (v * (1.0 + amount * 12.0)).tanh()),
                    9 => {
                        if take {
                            self.hold[ch] = hi;
                        }
                        self.hold[ch]
                    }
                    10 => (hi * q).round() / q,
                    _ => {
                        let s = Shape::ALL[kind - 1].0;
                        self.os[ch].process(hi, |v| shape(s, v, amount))
                    }
                };

                self.tilt[ch] += (y - self.tilt[ch]) * a_tilt;
                let t = self.tilt[ch] * g_lo + (y - self.tilt[ch]) * g_hi;
                let shaped = (low + t) * out;
                res[ch] = x + (shaped - x) * wet;
            }
            l[k] = src[0] + (res[0] - src[0]) * mix;
            r[k] = src[1] + (res[1] - src[1]) * mix;
        }
    }
}

#[derive(Default)]
pub struct Filter {
    f: [[Svf; 2]; 2],
    env: f32,
    free: f64,
}

impl Filter {
    #[allow(clippy::too_many_arguments)]
    pub fn process(
        &mut self,
        l: &mut [f32],
        r: &mut [f32],
        sr: f32,
        tempo: f64,
        song: Option<f64>,
        p: &[f32],
        mix: f32,
    ) {
        let kind = (p[0].round().max(0.0) as u8).min(3);
        let (cut, res) = (p[1].clamp(20.0, 20_000.0), p[2].clamp(0.0, 0.95));
        let steep = p[3] >= 0.5;
        let drive = p[4].clamp(0.0, 1.0);
        let (lfo_len, lfo_oct, env_oct) = (f64::from(p[5].max(0.0)), p[6], p[7]);
        let per = tempo / 60.0 / f64::from(sr);
        let base = song.unwrap_or(self.free);
        let (att, rel) = ((-1.0 / (0.005 * sr)).exp(), (-1.0 / (0.12 * sr)).exp());
        let pre = 1.0 + drive * 8.0;
        for k in 0..l.len() {
            let (x, y) = (l[k], r[k]);
            let lvl = x.abs().max(y.abs());
            let a = if lvl > self.env { att } else { rel };
            self.env = lvl + (self.env - lvl) * a;
            let mut oct = env_oct * self.env.min(1.0);
            if lfo_len > 0.01 && lfo_oct != 0.0 {
                let b = base + k as f64 * per;
                oct += lfo_oct * (std::f64::consts::TAU * b / lfo_len).sin() as f32 * 0.5;
            }
            let f = (cut * 2f32.powf(oct)).clamp(20.0, 20_000.0);
            let mut out = [0.0f32; 2];
            for (ch, v) in [x, y].into_iter().enumerate() {
                let v = if drive > 0.0 {
                    (v * pre).tanh() / pre.tanh()
                } else {
                    v
                };
                let mut o = self.f[0][ch].tick(v, f, res, sr, kind);
                if steep {
                    o = self.f[1][ch].tick(o, f, res * 0.5, sr, kind);
                }
                out[ch] = o;
            }
            l[k] = x + (out[0] - x) * mix;
            r[k] = y + (out[1] - y) * mix;
        }
        self.free = base + l.len() as f64 * per;
    }
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::super::fx_bench::spectrum;
    use super::super::limiter::tests::run;

    fn tone(hz: f32, amp: f32, n: usize) -> Vec<f32> {
        (0..n)
            .map(|i| amp * (std::f32::consts::TAU * hz * i as f32 / 48_000.0).sin())
            .collect()
    }

    fn rms(x: &[f32]) -> f32 {
        (x.iter().map(|v| v * v).sum::<f32>() / x.len().max(1) as f32).sqrt()
    }

    #[test]
    fn drive_is_oversampled() {
        let mut l = tone(7_000.0, 0.8, 24_000);
        let mut r = l.clone();
        run("drive", json!({"amount": 0.8, "out": 0.0}), &mut l, &mut r);

        let sp = spectrum(&l[12_000..16_800], 50.0, 20_000.0);
        let at = |f: f32| {
            sp.iter()
                .filter(|(x, _)| (*x - f).abs() < 120.0)
                .map(|(_, a)| *a)
                .fold(0.0f32, f32::max)
        };
        let alias = at(13_000.0) / at(7_000.0);
        assert!(alias < 0.03, "отражение 13 кГц: {alias}");
    }

    #[test]
    fn drive_keeps_the_sub_clean() {
        let src = tone(50.0, 0.8, 48_000);
        let (mut l, mut r) = (src.clone(), src.clone());
        run(
            "drive",
            json!({"amount": 1.0, "out": 0.0, "clean": 200.0}),
            &mut l,
            &mut r,
        );
        let sp = spectrum(&l[24_000..33_600], 10.0, 400.0);
        let at = |f: f32| {
            sp.iter()
                .filter(|(x, _)| (*x - f).abs() < 6.0)
                .map(|(_, a)| *a)
                .fold(0.0f32, f32::max)
        };
        assert!(
            at(150.0) / at(50.0) < 0.15,
            "саб перегружен: 3-я гармоника {}",
            at(150.0) / at(50.0)
        );
    }

    #[test]
    fn the_steep_filter_cuts_harder() {
        let cut = |slope: f32| {
            let src = tone(4_000.0, 0.5, 24_000);
            let (mut l, mut r) = (src.clone(), src.clone());
            run(
                "filter",
                json!({"type": 0, "cutoff": 1_000.0, "res": 0.2, "slope": slope}),
                &mut l,
                &mut r,
            );
            rms(&l[12_000..]) / rms(&src[12_000..])
        };
        assert!(
            cut(1.0) < cut(0.0) * 0.3,
            "24 дБ {} против 12 дБ {}",
            cut(1.0),
            cut(0.0)
        );
    }

    #[test]
    fn the_filter_lfo_moves_the_cutoff() {
        let src = tone(2_000.0, 0.5, 96_000);
        let (mut l, mut r) = (src.clone(), src.clone());
        run(
            "filter",
            json!({"type": 0, "cutoff": 1_500.0, "res": 0.1, "lfo_rate": 2.0, "lfo_depth": 3.0}),
            &mut l,
            &mut r,
        );
        let parts: Vec<f32> = l.chunks(4_800).map(rms).collect();
        let (lo, hi) = parts
            .iter()
            .fold((f32::MAX, 0.0f32), |(a, b), v| (a.min(*v), b.max(*v)));
        assert!(hi > lo * 3.0, "срез не ходит: {lo}…{hi}");
    }

    #[test]
    fn chorus_voices_and_dry_knob_work() {
        let src = tone(440.0, 0.5, 48_000);
        let corr = |voices: f32| {
            let (mut l, mut r) = (src.clone(), src.clone());
            run(
                "chorus",
                json!({"depth": 0.8, "rate": 0.7, "voices": voices, "dry": 0.0, "wet": 1.0}),
                &mut l,
                &mut r,
            );
            let (a, b) = (&l[24_000..], &r[24_000..]);
            let num: f32 = a.iter().zip(b).map(|(x, y)| x * y).sum();
            num / (rms(a) * rms(b) * a.len() as f32).max(1e-9)
        };
        assert!(corr(1.0) < 0.999, "хорус моно");
        assert!(corr(4.0).is_finite());
    }
}
