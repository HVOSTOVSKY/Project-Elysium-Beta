//! Osc — DAW.
use std::sync::Arc;

use super::table::Wavetable;

pub const MAX_UNISON: usize = 16;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Warp {
    Off,
    Sync,
    BendPlus,
    BendMinus,
    Pwm,
    Mirror,
    Asym,
    Quantize,
    Fm,
    Rm,
    FmSub,

    PdOsc,
    PdSub,
    SelfPd,
    AmOsc,
    AmSub,
    FmNoise,
    DistTube,
    DistSoft,
    DistClip,
    DistFold,
    FiltLp,
    FiltHp,
    EvenOdd,
    Flip,
    AddHarm,
}

impl Warp {
    pub const ALL: [(Warp, &'static str); 26] = [
        (Warp::Off, "Off"),
        (Warp::Sync, "Sync"),
        (Warp::BendPlus, "Bend +"),
        (Warp::BendMinus, "Bend −"),
        (Warp::Pwm, "PWM"),
        (Warp::Mirror, "Mirror"),
        (Warp::Asym, "Asym"),
        (Warp::Quantize, "Quantize"),
        (Warp::Fm, "FM (Osc)"),
        (Warp::Rm, "RM (Osc)"),
        (Warp::FmSub, "FM (Sub)"),
        (Warp::PdOsc, "PD (Osc)"),
        (Warp::PdSub, "PD (Sub)"),
        (Warp::SelfPd, "PD (Self)"),
        (Warp::AmOsc, "AM (Osc)"),
        (Warp::AmSub, "AM (Sub)"),
        (Warp::FmNoise, "FM (Noise)"),
        (Warp::DistTube, "Dist Tube"),
        (Warp::DistSoft, "Dist Soft"),
        (Warp::DistClip, "Dist Clip"),
        (Warp::DistFold, "Dist Fold"),
        (Warp::FiltLp, "Filter LP"),
        (Warp::FiltHp, "Filter HP"),
        (Warp::EvenOdd, "Odd Only"),
        (Warp::Flip, "Flip"),
        (Warp::AddHarm, "Add Octave"),
    ];

    pub fn from_index(i: f32) -> Warp {
        Warp::ALL
            .get(i.round().max(0.0) as usize)
            .map(|(w, _)| *w)
            .unwrap_or(Warp::Off)
    }

    #[inline]
    pub fn apply(self, p: f32, amt: f32) -> (f32, f32) {
        let a = amt.clamp(0.0, 1.0);
        match self {
            Warp::Sync => {
                let r = 1.0 + a * 15.0;
                ((p * r).fract(), r)
            }
            Warp::BendPlus => {
                let k = 1.0 + a * 7.0;
                (p.powf(1.0 / k), k)
            }
            Warp::BendMinus => {
                let k = 1.0 + a * 7.0;
                (1.0 - (1.0 - p).powf(1.0 / k), k)
            }
            Warp::Pwm => {
                let w = 0.5 - 0.48 * a;
                let q = if p < w {
                    0.5 * p / w
                } else {
                    0.5 + 0.5 * (p - w) / (1.0 - w)
                };
                (q, 0.5 / w)
            }
            Warp::Mirror => {
                let q = if p < 0.5 { p * 2.0 } else { (1.0 - p) * 2.0 };
                let mid = 0.5 + 0.5 * a;
                (q * mid, 2.0)
            }
            Warp::Asym => {
                let k = 1.0 + a * 4.0;
                let q = if p < 0.5 {
                    (p * 2.0).powf(k) * 0.5
                } else {
                    0.5 + ((p - 0.5) * 2.0).powf(1.0 / k) * 0.5
                };
                (q, k)
            }
            Warp::Quantize => {
                let steps = (64.0 * (1.0 - a) + 2.0).round();
                ((p * steps).floor() / steps, 1.0)
            }
            Warp::SelfPd => {
                let q = (p + a * 0.32 * (std::f32::consts::TAU * p).sin()).rem_euclid(1.0);
                (q, 1.0 + 3.0 * a)
            }
            _ => (p, 1.0),
        }
    }
}

#[derive(Clone, Copy, Debug)]
pub struct OscParams {
    pub on: bool,
    pub level: f32,
    pub pan: f32,
    pub octave: i32,
    pub semi: i32,
    pub fine: f32,
    pub pos: f32,
    pub unison: usize,
    pub detune: f32,
    pub blend: f32,
    pub stereo: f32,
    pub phase: f32,
    pub rand: f32,
    pub warp: Warp,
    pub warp_amt: f32,
    pub warp2: Warp,
    pub warp2_amt: f32,
    pub stack: u8,
    pub det_mode: u8,
}

pub const STACKS: [(&str, [f32; 2]); 6] = [
    ("Off", [0.0, 0.0]),
    ("Oct", [0.0, 12.0]),
    ("Octave Down", [0.0, -12.0]),
    ("Fifth", [0.0, 7.0]),
    ("Oct + Fifth", [12.0, 7.0]),
    ("2 Octaves", [12.0, 24.0]),
];
pub const DET_MODES: [&str; 4] = ["Linear", "Super", "Exp", "Random"];

impl Default for OscParams {
    fn default() -> Self {
        Self {
            on: true,
            level: 0.8,
            pan: 0.0,
            octave: 0,
            semi: 0,
            fine: 0.0,
            pos: 0.0,
            unison: 1,
            detune: 0.2,
            blend: 0.6,
            stereo: 0.8,
            phase: 0.0,
            rand: 1.0,
            warp: Warp::Off,
            warp_amt: 0.0,
            warp2: Warp::Off,
            warp2_amt: 0.0,
            stack: 0,
            det_mode: 0,
        }
    }
}

fn spread(n: usize, mode: u8, seed: u32) -> [f32; MAX_UNISON] {
    let mut out = [0.0f32; MAX_UNISON];
    if n <= 1 {
        return out;
    }
    let mut r = seed | 1;
    for (i, slot) in out.iter_mut().enumerate().take(n) {
        let x = -1.0 + 2.0 * i as f32 / (n - 1) as f32;
        *slot = match mode {
            1 => x.signum() * x.abs().powf(0.7),
            2 => x.signum() * (x.abs().powf(2.5)),
            3 => {
                r ^= r << 13;
                r ^= r >> 17;
                r ^= r << 5;
                if i == n / 2 && n % 2 == 1 {
                    0.0
                } else {
                    r as f32 / u32::MAX as f32 * 2.0 - 1.0
                }
            }
            _ => x.signum() * x.abs().powf(1.4),
        };
    }
    out
}

pub struct Osc {
    pub table: Arc<Wavetable>,
    phases: [f32; MAX_UNISON],
    seed: u32,
    flt: [f32; 2],
}

impl Osc {
    pub fn new(table: Arc<Wavetable>, seed: u32) -> Self {
        Self {
            table,
            phases: [0.0; MAX_UNISON],
            seed: seed | 1,
            flt: [0.0; 2],
        }
    }

    fn rnd(&mut self) -> f32 {
        self.seed ^= self.seed << 13;
        self.seed ^= self.seed >> 17;
        self.seed ^= self.seed << 5;
        self.seed as f32 / u32::MAX as f32
    }

    pub fn retrigger(&mut self, p: &OscParams) {
        for i in 0..MAX_UNISON {
            let r = self.rnd();
            self.phases[i] = (p.phase + p.rand * r).rem_euclid(1.0);
        }
    }

    #[inline]
    #[cfg(test)]
    pub fn tick(
        &mut self,
        p: &OscParams,
        hz: f32,
        sr: f32,
        pos: f32,
        warp_amt: f32,
        other: f32,
    ) -> (f32, f32) {
        self.tick_with(p, hz, sr, pos, warp_amt, other, 0.0)
    }

    #[inline]
    pub fn tick_with(
        &mut self,
        p: &OscParams,
        hz: f32,
        sr: f32,
        pos: f32,
        warp_amt: f32,
        other: f32,
        sub: f32,
    ) -> (f32, f32) {
        let n = p.unison.clamp(1, MAX_UNISON);
        let det = spread(n, p.det_mode, 0x2545_f491);
        let stack = STACKS[(p.stack as usize).min(STACKS.len() - 1)].1;
        let base = hz * 2f32.powf(p.octave as f32 + (p.semi as f32 + p.fine / 100.0) / 12.0);
        let (mut l, mut r) = (0.0f32, 0.0f32);

        let centre_gain = 1.0 - 0.75 * p.blend;
        let side_gain = 0.25 + 0.75 * p.blend;
        let norm = 1.0 / (1.0 + (n as f32 - 1.0) * side_gain * side_gain).sqrt();
        for (i, &d) in det.iter().enumerate().take(n) {
            let st = if n > 1 && p.stack > 0 && i != n / 2 {
                stack[i % 2]
            } else {
                0.0
            };
            let f = base * 2f32.powf((d * p.detune + st) / 12.0);
            let dt = (f / sr).clamp(0.0, 0.49);
            self.phases[i] = (self.phases[i] + dt).fract();
            let mut ph = self.phases[i];
            let mut squeeze = 1.0;
            let mut fm_spread = 1.0;
            let mut ring = None;

            let mut post = [(Warp::Off, 0.0f32); 2];
            let mut np = 0;
            for (w, amt) in [(p.warp, warp_amt), (p.warp2, p.warp2_amt)] {
                match w {
                    Warp::Fm | Warp::FmSub | Warp::FmNoise => {
                        let m = match w {
                            Warp::Fm => other,
                            Warp::FmSub => sub,
                            _ => 2.0 * self.rnd() - 1.0,
                        };
                        ph = (ph + amt * 2.0 * m).rem_euclid(1.0);
                        fm_spread *= 1.0 + 6.0 * amt;
                    }
                    Warp::PdOsc | Warp::PdSub => {
                        let m = if w == Warp::PdOsc { other } else { sub };
                        ph = (ph + amt * (0.5 + 0.5 * m)).rem_euclid(1.0);
                        fm_spread *= 1.0 + 4.0 * amt;
                    }
                    Warp::Rm => ring = Some(amt),
                    Warp::Off => {}
                    Warp::AmOsc
                    | Warp::AmSub
                    | Warp::DistTube
                    | Warp::DistSoft
                    | Warp::DistClip
                    | Warp::DistFold
                    | Warp::FiltLp
                    | Warp::FiltHp
                    | Warp::EvenOdd
                    | Warp::Flip
                    | Warp::AddHarm => {
                        post[np] = (w, amt);
                        np += 1;
                    }
                    w => {
                        let (q, k) = w.apply(ph, amt);
                        ph = q;
                        squeeze *= k;
                    }
                }
            }
            let mip = Wavetable::mip_for(dt * squeeze * fm_spread);
            let mut v = self.table.sample(ph, pos, mip);
            if let Some(amt) = ring {
                v *= 1.0 - amt + amt * other;
            }
            for (w, amt) in &post[..np] {
                let a = amt.clamp(0.0, 1.0);
                v = match w {
                    Warp::AmOsc => v * (1.0 - a + a * (0.5 + 0.5 * other)),
                    Warp::AmSub => v * (1.0 - a + a * (0.5 + 0.5 * sub)),
                    Warp::DistTube => {
                        let y = v * (1.0 + 8.0 * a);
                        ((y + 0.15).tanh() - 0.15f32.tanh()) / (1.0 + 2.0 * a).sqrt()
                    }
                    Warp::DistSoft => (v * (1.0 + 8.0 * a)).tanh(),
                    Warp::DistClip => (v * (1.0 + 10.0 * a)).clamp(-1.0, 1.0),
                    Warp::DistFold => (v * (1.0 + 6.0 * a) * std::f32::consts::FRAC_PI_2).sin(),
                    Warp::EvenOdd => {
                        let opp = self.table.sample((ph + 0.5).fract(), pos, mip);
                        v * (1.0 - a) + 0.5 * (v - opp) * a
                    }
                    Warp::Flip => {
                        if ph > 1.0 - 0.5 * a {
                            -v
                        } else {
                            v
                        }
                    }
                    Warp::AddHarm => {
                        let up = self.table.sample(
                            (ph * 2.0).fract(),
                            pos,
                            Wavetable::mip_for(dt * 2.0 * squeeze),
                        );
                        (v + 0.7 * a * up) / (1.0 + 0.4 * a)
                    }
                    _ => v,
                };
            }
            let g = if n > 1 && (d.abs() > 1e-6 || n % 2 == 0) {
                side_gain
            } else {
                centre_gain
            };
            let pan = if n > 1 {
                (d * p.stereo).clamp(-1.0, 1.0)
            } else {
                0.0
            };
            let pan = (pan + p.pan).clamp(-1.0, 1.0);
            let a = (pan + 1.0) * std::f32::consts::FRAC_PI_4;
            l += v * g * a.cos();
            r += v * g * a.sin();
        }

        for (w, amt) in [(p.warp, warp_amt), (p.warp2, p.warp2_amt)] {
            if matches!(w, Warp::FiltLp | Warp::FiltHp) {
                let a = amt.clamp(0.0, 1.0);
                let harm = if w == Warp::FiltLp {
                    1.0 + 48.0 * (1.0 - a) * (1.0 - a)
                } else {
                    1.0 + 24.0 * a * a
                };
                let fc = (base * harm).min(sr * 0.45);
                let g = (std::f32::consts::PI * fc / sr).tan();
                let c = g / (1.0 + g);
                for (x, st) in [&mut l, &mut r].into_iter().zip(self.flt.iter_mut()) {
                    let v = (*x - *st) * c;
                    let y = v + *st;
                    *st = y + v;
                    *x = if w == Warp::FiltLp { y } else { *x - y };
                }
            }
        }
        let k = norm * p.level * std::f32::consts::SQRT_2;
        (l * k, r * k)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::daw::forge::table;

    #[test]
    fn unison_is_wide_and_bounded() {
        let mut o = Osc::new(table::get("analog"), 7);
        let p = OscParams {
            unison: 9,
            detune: 0.4,
            pos: 2.0 / 3.0,
            ..Default::default()
        };
        o.retrigger(&p);
        let mut diff = 0.0f32;
        let mut peak = 0.0f32;
        for _ in 0..48000 {
            let (l, r) = o.tick(&p, 110.0, 48000.0, p.pos, 0.0, 0.0);
            diff += (l - r).abs();
            peak = peak.max(l.abs()).max(r.abs());
        }
        assert!(diff > 1000.0, "унисон не расходится по стерео");
        assert!(peak < 3.0, "пик {peak}");
    }

    #[test]
    fn warps_stay_finite() {
        let mut o = Osc::new(table::get("growl"), 3);
        for (w, _) in Warp::ALL {
            let p = OscParams {
                warp: w,
                warp_amt: 0.8,
                unison: 4,
                ..Default::default()
            };
            for i in 0..2000 {
                let (l, r) = o.tick(
                    &p,
                    55.0 * (1 + i % 7) as f32,
                    96000.0,
                    0.5,
                    0.8,
                    (i as f32 * 0.01).sin(),
                );
                assert!(l.is_finite() && r.is_finite(), "{w:?}");
            }
        }
    }
}
