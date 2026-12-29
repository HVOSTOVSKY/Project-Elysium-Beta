//! Filter — DAW.
use std::f32::consts::PI;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Kind {
    Lp12,
    Lp24,
    Hp12,
    Hp24,
    Bp,
    Notch,
    Peak,
    Ladder,
    CombPlus,
    CombMinus,
    Formant,
    Diffuser,

    Lp6,
    Lp18,
    Hp6,
    Hp18,
    Ladder6,
    Ladder12,
    Ladder18,
    Acid,
    Dirty,
    PhaseF,
    Ring,
    Scream,
    Dj,
}

impl Kind {
    pub const ALL: [(Kind, &'static str); 25] = [
        (Kind::Lp12, "LP 12"),
        (Kind::Lp24, "LP 24"),
        (Kind::Hp12, "HP 12"),
        (Kind::Hp24, "HP 24"),
        (Kind::Bp, "BP"),
        (Kind::Notch, "Notch"),
        (Kind::Peak, "Peak"),
        (Kind::Ladder, "Ladder 24"),
        (Kind::CombPlus, "Comb +"),
        (Kind::CombMinus, "Comb −"),
        (Kind::Formant, "Formant"),
        (Kind::Diffuser, "Diffuser"),
        (Kind::Lp6, "LP 6"),
        (Kind::Lp18, "LP 18"),
        (Kind::Hp6, "HP 6"),
        (Kind::Hp18, "HP 18"),
        (Kind::Ladder6, "Ladder 6"),
        (Kind::Ladder12, "Ladder 12"),
        (Kind::Ladder18, "Ladder 18"),
        (Kind::Acid, "Acid 18"),
        (Kind::Dirty, "Dirty Ladder"),
        (Kind::PhaseF, "Phaser"),
        (Kind::Ring, "Ring Mod"),
        (Kind::Scream, "Scream"),
        (Kind::Dj, "DJ (LP ← → HP)"),
    ];

    pub fn from_index(i: f32) -> Kind {
        Kind::ALL
            .get(i.round().max(0.0) as usize)
            .map(|(k, _)| *k)
            .unwrap_or(Kind::Lp24)
    }
}

#[derive(Clone, Copy, Default)]
struct Svf {
    ic1: f32,
    ic2: f32,
}

impl Svf {
    #[inline]
    fn tick(&mut self, x: f32, g: f32, k: f32) -> (f32, f32, f32) {
        let a1 = 1.0 / (1.0 + g * (g + k));
        let a2 = g * a1;
        let a3 = g * a2;
        let v3 = x - self.ic2;
        let v1 = a1 * self.ic1 + a2 * v3;
        let v2 = self.ic2 + a2 * self.ic1 + a3 * v3;
        self.ic1 = 2.0 * v1 - self.ic1;
        self.ic2 = 2.0 * v2 - self.ic2;
        let hp = x - k * v1 - v2;
        (v2, v1, hp)
    }
}

const COMB_MAX: usize = 4096;

#[derive(Clone)]
pub struct Filter {
    a: Svf,
    b: Svf,
    f: [Svf; 3],
    ladder: [f32; 4],
    comb: Box<[f32]>,
    comb_at: usize,
    comb_lp: f32,
    diff: [f32; 8],
    diff_fb: f32,
    one: f32,
    ring: f32,
}

impl Default for Filter {
    fn default() -> Self {
        Self {
            a: Svf::default(),
            b: Svf::default(),
            f: [Svf::default(); 3],
            ladder: [0.0; 4],
            comb: vec![0.0; COMB_MAX].into_boxed_slice(),
            comb_at: 0,
            comb_lp: 0.0,
            diff: [0.0; 8],
            diff_fb: 0.0,
            one: 0.0,
            ring: 0.0,
        }
    }
}

const VOWELS: [[f32; 3]; 5] = [
    [800.0, 1150.0, 2900.0],
    [500.0, 1700.0, 2500.0],
    [280.0, 2250.0, 2900.0],
    [450.0, 800.0, 2830.0],
    [325.0, 700.0, 2530.0],
];

#[inline]
fn soft(x: f32) -> f32 {
    let x = x.clamp(-3.0, 3.0);
    x * (27.0 + x * x) / (27.0 + 9.0 * x * x)
}

impl Filter {
    pub fn reset(&mut self) {
        *self = Self {
            comb: std::mem::take(&mut self.comb),
            ..Default::default()
        };
        self.comb.fill(0.0);
    }

    #[inline]
    pub fn tick(&mut self, kind: Kind, x: f32, cutoff: f32, res: f32, drive: f32, sr: f32) -> f32 {
        let cutoff = cutoff.clamp(16.0, sr * 0.49);
        let res = res.clamp(0.0, 1.0);
        let x = if drive > 0.001 {
            soft(x * (1.0 + 6.0 * drive)) / (1.0 + 1.5 * drive)
        } else {
            x
        };
        let g = (PI * cutoff / sr).tan();
        let k = 2.0 - 1.96 * res;
        match kind {
            Kind::Lp12 => self.a.tick(x, g, k).0,
            Kind::Hp12 => self.a.tick(x, g, k).2,
            Kind::Bp => self.a.tick(x, g, k).1 * k,
            Kind::Notch => {
                let (lp, _, hp) = self.a.tick(x, g, k);
                lp + hp
            }
            Kind::Peak => {
                let (lp, _, hp) = self.a.tick(x, g, k);
                lp - hp
            }
            Kind::Lp24 => {
                let y = self.a.tick(x, g, 1.414).0;
                self.b.tick(y, g, k).0
            }
            Kind::Hp24 => {
                let y = self.a.tick(x, g, 1.414).2;
                self.b.tick(y, g, k).2
            }
            Kind::Ladder => self.ladder(x, g, res),
            Kind::CombPlus | Kind::CombMinus => {
                self.comb(x, cutoff, res, sr, kind == Kind::CombMinus)
            }
            Kind::Formant => self.formant(x, cutoff, res, sr),
            Kind::Diffuser => self.diffuser(x, cutoff, res, sr),
            Kind::Lp6 => {
                let v = (x - self.one) * g / (1.0 + g);
                let y = v + self.one;
                self.one = y + v;
                y
            }
            Kind::Hp6 => {
                let v = (x - self.one) * g / (1.0 + g);
                let y = v + self.one;
                self.one = y + v;
                x - y
            }
            Kind::Lp18 => {
                let v = (x - self.one) * g / (1.0 + g);
                let y1 = v + self.one;
                self.one = y1 + v;
                self.a.tick(y1, g, k).0
            }
            Kind::Hp18 => {
                let v = (x - self.one) * g / (1.0 + g);
                let y1 = v + self.one;
                self.one = y1 + v;
                self.a.tick(x - y1, g, k).2
            }
            Kind::Ladder6 => self.ladder_tap(x, g, res, 1, 0.0),
            Kind::Ladder12 => self.ladder_tap(x, g, res, 2, 0.0),
            Kind::Ladder18 => self.ladder_tap(x, g, res, 3, 0.0),

            Kind::Acid => self.ladder_tap(x * 1.3, g, res * 0.92, 3, 1.0) * 0.85,

            Kind::Dirty => self.ladder_tap(x * 2.2, g, res, 4, 2.5) * 0.6,
            Kind::PhaseF => {
                let t = g;
                let a = (t - 1.0) / (t + 1.0);
                let mut y = x + self.diff_fb * res * 0.9;
                for st in self.diff.iter_mut().take(4) {
                    let v = a * y + *st;
                    *st = y - a * v;
                    y = v;
                }
                self.diff_fb = soft(y);
                0.5 * (x + y)
            }
            Kind::Ring => {
                self.ring = (self.ring + cutoff / sr).fract();
                x * (std::f32::consts::TAU * self.ring).sin() * (1.0 + res)
            }
            Kind::Scream => {
                let fb = self.diff_fb * res * 1.6;
                let y = self
                    .a
                    .tick(soft(x * 3.0 + fb), g, 0.35 + 0.6 * (1.0 - res))
                    .1;
                self.diff_fb = soft(y * 1.5);
                y * 0.7
            }
            Kind::Dj => {
                let p = ((cutoff.ln() - 20f32.ln()) / (20000f32.ln() - 20f32.ln())).clamp(0.0, 1.0);
                if p < 0.48 {
                    let fc = 20.0 * 1000f32.powf(p / 0.48);
                    let gg = (PI * fc.min(sr * 0.49) / sr).tan();
                    self.a.tick(x, gg, k).0
                } else if p > 0.52 {
                    let fc = 20.0 * 1000f32.powf((p - 0.52) / 0.48);
                    let gg = (PI * fc.min(sr * 0.49) / sr).tan();
                    self.a.tick(x, gg, k).2
                } else {
                    x
                }
            }
        }
    }

    #[inline]
    fn ladder(&mut self, x: f32, g: f32, res: f32) -> f32 {
        let big_g = g / (1.0 + g);
        let k = res * 4.2;
        let s = &mut self.ladder;
        let b = 1.0 / (1.0 + g);
        let sigma = big_g * big_g * big_g * s[0] * b
            + big_g * big_g * s[1] * b
            + big_g * s[2] * b
            + s[3] * b;
        let g4 = big_g * big_g * big_g * big_g;
        let u = soft((x - k * sigma) / (1.0 + k * g4));
        let mut y = u;
        for st in s.iter_mut() {
            let v = (y - *st) * big_g;
            let out = v + *st;
            *st = out + v;
            y = out;
        }

        y * (1.0 + 0.6 * res)
    }

    #[inline]
    fn ladder_tap(&mut self, x: f32, g: f32, res: f32, taps: usize, heat: f32) -> f32 {
        let big_g = g / (1.0 + g);
        let k = res * 4.2;
        let s = &mut self.ladder;
        let b = 1.0 / (1.0 + g);
        let sigma = big_g * big_g * big_g * s[0] * b
            + big_g * big_g * s[1] * b
            + big_g * s[2] * b
            + s[3] * b;
        let g4 = big_g * big_g * big_g * big_g;
        let u = soft((x - k * sigma) / (1.0 + k * g4));
        let mut y = u;
        let mut tap = u;
        for (i, st) in s.iter_mut().enumerate() {
            let inp = if heat > 0.0 {
                soft(y * (1.0 + heat)) / (1.0 + 0.3 * heat)
            } else {
                y
            };
            let v = (inp - *st) * big_g;
            let out = v + *st;
            *st = out + v;
            y = out;
            if i + 1 == taps {
                tap = out;
            }
        }
        tap * (1.0 + 0.6 * res)
    }

    #[inline]
    fn comb(&mut self, x: f32, hz: f32, res: f32, sr: f32, minus: bool) -> f32 {
        let delay = (sr / hz).clamp(2.0, (COMB_MAX - 2) as f32);
        let fb = (0.98 * res) * if minus { -1.0 } else { 1.0 };
        let read = self.comb_at as f32 + COMB_MAX as f32 - delay;
        let i = read as usize;
        let t = read - i as f32;
        let a = self.comb[i % COMB_MAX];
        let b2 = self.comb[(i + 1) % COMB_MAX];
        let delayed = a + (b2 - a) * t;
        self.comb_lp += (delayed - self.comb_lp) * 0.6;
        let y = x + fb * self.comb_lp;
        self.comb_at = (self.comb_at + 1) % COMB_MAX;
        self.comb[self.comb_at] = soft(y);
        0.5 * (x + delayed * if minus { -1.0 } else { 1.0 })
    }

    fn diffuser(&mut self, x: f32, hz: f32, res: f32, sr: f32) -> f32 {
        const SPREAD: [f32; 8] = [0.45, 0.62, 0.8, 1.0, 1.25, 1.6, 2.05, 2.7];
        let mut y = x + self.diff_fb * res * 0.85;
        for (i, st) in self.diff.iter_mut().enumerate() {
            let f = (hz * SPREAD[i]).clamp(20.0, sr * 0.45);
            let t = (PI * f / sr).tan();
            let a = (t - 1.0) / (t + 1.0);
            let v = a * y + *st;
            *st = y - a * v;
            y = v;
        }
        self.diff_fb = soft(y);
        y
    }

    #[inline]
    fn formant(&mut self, x: f32, hz: f32, res: f32, sr: f32) -> f32 {
        let v = ((hz.ln() - 20f32.ln()) / (20000f32.ln() - 20f32.ln()) * 4.0).clamp(0.0, 4.0);
        let a = v.floor() as usize;
        let b = (a + 1).min(4);
        let t = v - a as f32;
        let q = 4.0 + 16.0 * res;
        let mut y = 0.0;
        for i in 0..3 {
            let f = VOWELS[a][i] * (1.0 - t) + VOWELS[b][i] * t;
            let g = (PI * f.min(sr * 0.45) / sr).tan();

            let bp = self.f[i].tick(x, g, 1.0 / q).1 / q;
            y += bp * [1.0, 0.7, 0.45][i];
        }

        y * (1.0 + 0.5 * q.sqrt())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn gain(kind: Kind, hz: f32, cutoff: f32, res: f32) -> f32 {
        let sr = 96000.0;
        let mut f = Filter::default();
        let mut e = 0.0;
        for i in 0..19200 {
            let x = (2.0 * PI * hz * i as f32 / sr).sin();
            let y = f.tick(kind, x, cutoff, res, 0.0, sr);
            if i > 9600 {
                e += y * y;
            }
        }
        (e / 9600.0 * 2.0).sqrt()
    }

    #[test]
    fn lowpasses_pass_low_and_cut_high() {
        for k in [Kind::Lp12, Kind::Lp24, Kind::Ladder] {
            let low = gain(k, 100.0, 2000.0, 0.0);
            let high = gain(k, 10000.0, 2000.0, 0.0);
            assert!(low > 0.6, "{k:?} низ {low}");
            assert!(high < 0.1, "{k:?} верх {high}");
        }
        assert!(gain(Kind::Hp24, 100.0, 2000.0, 0.0) < 0.05);
    }

    #[test]
    fn resonance_peaks_and_stays_stable() {
        let at = gain(Kind::Lp24, 1000.0, 1000.0, 0.9);
        assert!(at > 1.5, "резонанс {at}");

        let lad = gain(Kind::Ladder, 1000.0, 1000.0, 1.0);
        assert!(lad.is_finite() && lad < 10.0);
        let comb = gain(Kind::CombPlus, 220.0, 220.0, 1.0);
        assert!(comb.is_finite() && comb < 10.0);
        let fm = gain(Kind::Formant, 110.0, 500.0, 0.8);
        assert!(fm.is_finite());
    }

    #[test]
    fn new_filters_stay_bounded_and_slopes_order() {
        for (k, _) in Kind::ALL {
            let mut f = Filter::default();
            let mut peak = 0.0f32;
            for i in 0..19200 {
                let x = (2.0 * PI * 220.0 * i as f32 / 96000.0).sin()
                    + 0.3 * (2.0 * PI * 3100.0 * i as f32 / 96000.0).sin();
                let y = f.tick(k, x, 900.0, 0.8, 0.2, 96000.0);
                assert!(y.is_finite(), "{k:?}");
                peak = peak.max(y.abs());
            }
            assert!(peak < 8.0, "{k:?} пик {peak}");
        }

        let (a, b, c) = (
            gain(Kind::Lp6, 8000.0, 1000.0, 0.0),
            gain(Kind::Lp18, 8000.0, 1000.0, 0.0),
            gain(Kind::Lp24, 8000.0, 1000.0, 0.0),
        );
        assert!(a > b && b > c, "{a} {b} {c}");
        let (l6, l18) = (
            gain(Kind::Ladder6, 8000.0, 1000.0, 0.0),
            gain(Kind::Ladder18, 8000.0, 1000.0, 0.0),
        );
        assert!(l6 > l18, "{l6} {l18}");
    }
}
