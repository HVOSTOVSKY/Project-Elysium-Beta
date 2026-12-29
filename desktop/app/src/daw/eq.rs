
use super::model::NP;

pub mod k {
    pub const LO: usize = 0;
    pub const MID: usize = 1;
    pub const HI: usize = 2;
    pub const HP_F: usize = 3;
    pub const HP_SLOPE: usize = 4;
    pub const LO_F: usize = 5;
    pub const P1_G: usize = 6;
    pub const P1_F: usize = 7;
    pub const P1_Q: usize = 8;
    pub const MID_F: usize = 9;
    pub const MID_Q: usize = 10;
    pub const P3_G: usize = 11;
    pub const P3_F: usize = 12;
    pub const P3_Q: usize = 13;
    pub const HI_F: usize = 14;
    pub const LP_F: usize = 15;
    pub const THR: [usize; 3] = [16, 18, 20];
    pub const RNG: [usize; 3] = [17, 19, 21];
    pub const ATT: usize = 22;
    pub const REL: usize = 23;
    pub const SC: usize = 24;
}

pub const HP_OFF: f32 = 20.5;
pub const LP_OFF: f32 = 19_900.0;

#[derive(Clone, Copy, Debug, PartialEq)]
enum Shape {
    Peak,
    LowShelf,
    HighShelf,
    HighPass,
    LowPass,
}

#[derive(Clone, Copy, Debug, Default)]
struct Coef {
    b0: f32,
    b1: f32,
    b2: f32,
    a1: f32,
    a2: f32,
}

fn coef(shape: Shape, f: f32, gain_db: f32, q: f32, sr: f32) -> Coef {
    let f = f.clamp(10.0, sr * 0.49);
    let w = std::f64::consts::TAU * f as f64 / sr as f64;
    let (sn, cs) = w.sin_cos();
    let q = q.max(0.05) as f64;
    let alpha = sn / (2.0 * q);
    let a = 10f64.powf(gain_db as f64 / 40.0);
    let (b0, b1, b2, a0, a1, a2) = match shape {
        Shape::Peak => (
            1.0 + alpha * a,
            -2.0 * cs,
            1.0 - alpha * a,
            1.0 + alpha / a,
            -2.0 * cs,
            1.0 - alpha / a,
        ),
        Shape::LowShelf => {
            let s = 2.0 * a.sqrt() * alpha;
            (
                a * ((a + 1.0) - (a - 1.0) * cs + s),
                2.0 * a * ((a - 1.0) - (a + 1.0) * cs),
                a * ((a + 1.0) - (a - 1.0) * cs - s),
                (a + 1.0) + (a - 1.0) * cs + s,
                -2.0 * ((a - 1.0) + (a + 1.0) * cs),
                (a + 1.0) + (a - 1.0) * cs - s,
            )
        }
        Shape::HighShelf => {
            let s = 2.0 * a.sqrt() * alpha;
            (
                a * ((a + 1.0) + (a - 1.0) * cs + s),
                -2.0 * a * ((a - 1.0) + (a + 1.0) * cs),
                a * ((a + 1.0) + (a - 1.0) * cs - s),
                (a + 1.0) - (a - 1.0) * cs + s,
                2.0 * ((a - 1.0) - (a + 1.0) * cs),
                (a + 1.0) - (a - 1.0) * cs - s,
            )
        }
        Shape::HighPass => (
            (1.0 + cs) / 2.0,
            -(1.0 + cs),
            (1.0 + cs) / 2.0,
            1.0 + alpha,
            -2.0 * cs,
            1.0 - alpha,
        ),
        Shape::LowPass => (
            (1.0 - cs) / 2.0,
            1.0 - cs,
            (1.0 - cs) / 2.0,
            1.0 + alpha,
            -2.0 * cs,
            1.0 - alpha,
        ),
    };
    Coef {
        b0: (b0 / a0) as f32,
        b1: (b1 / a0) as f32,
        b2: (b2 / a0) as f32,
        a1: (a1 / a0) as f32,
        a2: (a2 / a0) as f32,
    }
}

fn mag_db(c: &Coef, f: f32, sr: f32) -> f32 {
    let w = std::f64::consts::TAU * f as f64 / sr as f64;
    let (s1, c1) = w.sin_cos();
    let (s2, c2) = (2.0 * w).sin_cos();
    let num_re = c.b0 as f64 + c.b1 as f64 * c1 + c.b2 as f64 * c2;
    let num_im = -(c.b1 as f64 * s1 + c.b2 as f64 * s2);
    let den_re = 1.0 + c.a1 as f64 * c1 + c.a2 as f64 * c2;
    let den_im = -(c.a1 as f64 * s1 + c.a2 as f64 * s2);
    let num = num_re * num_re + num_im * num_im;
    let den = (den_re * den_re + den_im * den_im).max(1e-30);
    (10.0 * (num / den).max(1e-30).log10()) as f32
}

fn stages(p: &[f32], sr: f32) -> Vec<Coef> {
    let g = |i: usize| p.get(i).copied().unwrap_or(0.0);
    let mut out = Vec::with_capacity(8);
    let hp = g(k::HP_F);
    if hp > HP_OFF {
        if g(k::HP_SLOPE) >= 0.5 {
            out.push(coef(Shape::HighPass, hp, 0.0, 0.541_196, sr));
            out.push(coef(Shape::HighPass, hp, 0.0, 1.306_563, sr));
        } else {
            out.push(coef(
                Shape::HighPass,
                hp,
                0.0,
                std::f32::consts::FRAC_1_SQRT_2,
                sr,
            ));
        }
    }
    if g(k::LO).abs() > 0.01 {
        out.push(coef(
            Shape::LowShelf,
            g(k::LO_F),
            g(k::LO),
            std::f32::consts::FRAC_1_SQRT_2,
            sr,
        ));
    }
    for (b, (gain, f, q)) in [
        (k::P1_G, k::P1_F, k::P1_Q),
        (k::MID, k::MID_F, k::MID_Q),
        (k::P3_G, k::P3_F, k::P3_Q),
    ]
    .into_iter()
    .enumerate()
    {
        if g(gain).abs() > 0.01 || g(k::RNG[b]).abs() > 0.01 {
            out.push(coef(Shape::Peak, g(f), g(gain), g(q), sr));
        }
    }
    if g(k::HI).abs() > 0.01 {
        out.push(coef(
            Shape::HighShelf,
            g(k::HI_F),
            g(k::HI),
            std::f32::consts::FRAC_1_SQRT_2,
            sr,
        ));
    }
    let lp = g(k::LP_F);
    if lp > 0.0 && lp < LP_OFF {
        out.push(coef(
            Shape::LowPass,
            lp,
            0.0,
            std::f32::consts::FRAC_1_SQRT_2,
            sr,
        ));
    }
    out
}

pub fn response_db(p: &[f32], sr: f32, f: f32) -> f32 {
    stages(p, sr).iter().map(|c| mag_db(c, f, sr)).sum()
}

#[derive(Clone, Copy, Default)]
struct Det {
    c: Coef,
    f: f32,
    q: f32,
    z: [(f32, f32); 2],
    env: f32,
    delta: f32,
}

#[derive(Clone, Default)]
pub struct Eq {
    det: [Det; 3],
    coefs: Vec<Coef>,
    z: [Vec<(f32, f32)>; 2],
    last: Option<([f32; NP], u32)>,
}

impl Eq {
    pub fn dynamics(
        &mut self,
        p: &[f32; NP],
        sr: f32,
        l: &[f32],
        r: &[f32],
        key: Option<(&[f32], &[f32])>,
    ) -> [f32; NP] {
        let mut out = *p;
        let att = 1.0 - (-1.0 / (p[k::ATT].max(0.1) * 0.001 * sr)).exp();
        let rel = 1.0 - (-1.0 / (p[k::REL].max(1.0) * 0.001 * sr)).exp();
        let (sl, sr_) = match key {
            Some((a, b)) if p[k::SC] >= 0.5 => (a, b),
            _ => (l, r),
        };
        for (b, &(gain, fk, qk)) in [
            (k::P1_G, k::P1_F, k::P1_Q),
            (k::MID, k::MID_F, k::MID_Q),
            (k::P3_G, k::P3_F, k::P3_Q),
        ]
        .iter()
        .enumerate()
        {
            let range = p[k::RNG[b]];
            let d = &mut self.det[b];
            if range.abs() <= 0.01 {
                d.env = 0.0;
                d.delta = 0.0;
                continue;
            }
            if d.f != p[fk] || d.q != p[qk] {
                d.f = p[fk];
                d.q = p[qk];
                let w = std::f64::consts::TAU * d.f.clamp(10.0, sr * 0.49) as f64 / sr as f64;
                let alpha = w.sin() / (2.0 * d.q.max(0.05) as f64);
                let a0 = 1.0 + alpha;
                d.c = Coef {
                    b0: (alpha / a0) as f32,
                    b1: 0.0,
                    b2: (-alpha / a0) as f32,
                    a1: (-2.0 * w.cos() / a0) as f32,
                    a2: ((1.0 - alpha) / a0) as f32,
                };
            }
            for (&x, &y) in sl.iter().zip(sr_.iter()) {
                let mut lvl = 0.0f32;
                for (ch, v) in [x, y].into_iter().enumerate() {
                    let s = &mut d.z[ch];
                    let o = d.c.b0 * v + s.0;
                    s.0 = d.c.b1 * v - d.c.a1 * o + s.1;
                    s.1 = d.c.b2 * v - d.c.a2 * o;
                    lvl = lvl.max(o.abs());
                }
                d.env += (lvl - d.env) * if lvl > d.env { att } else { rel };
            }
            let over = 20.0 * d.env.max(1e-6).log10() - p[k::THR[b]];
            let target = range * (over / 12.0).clamp(0.0, 1.0);
            d.delta = (target * 10.0).round() / 10.0;
            out[gain] = (p[gain] + d.delta).clamp(-24.0, 24.0);
        }
        out
    }

    pub fn live_delta(&self) -> [f32; 3] {
        [self.det[0].delta, self.det[1].delta, self.det[2].delta]
    }

    pub fn set(&mut self, p: &[f32; NP], sr: f32) {
        let key = (*p, sr as u32);
        if self.last.as_ref() == Some(&key) {
            return;
        }
        let coefs = stages(p, sr);
        if coefs.len() != self.coefs.len() {
            self.z = [vec![(0.0, 0.0); coefs.len()], vec![(0.0, 0.0); coefs.len()]];
        }
        self.coefs = coefs;
        self.last = Some(key);
    }

    #[inline]
    pub fn tick(&mut self, side: usize, x: f32) -> f32 {
        let mut y = x;
        let z = &mut self.z[side & 1];
        for (c, s) in self.coefs.iter().zip(z.iter_mut()) {
            let out = c.b0 * y + s.0;
            s.0 = c.b1 * y - c.a1 * out + s.1;
            s.1 = c.b2 * y - c.a2 * out;
            y = out;
        }
        y
    }
}


pub const NODES: [(usize, Option<usize>, Option<usize>); 7] = [
    (k::HP_F, None, None),
    (k::LO_F, Some(k::LO), None),
    (k::P1_F, Some(k::P1_G), Some(k::P1_Q)),
    (k::MID_F, Some(k::MID), Some(k::MID_Q)),
    (k::P3_F, Some(k::P3_G), Some(k::P3_Q)),
    (k::HI_F, Some(k::HI), None),
    (k::LP_F, None, None),
];

pub fn x_of(f: f32) -> f32 {
    ((f.max(20.0) / 20.0).ln() / 1000f32.ln()).clamp(0.0, 1.0)
}

pub fn f_of(x: f32) -> f32 {
    20.0 * 1000f32.powf(x.clamp(0.0, 1.0))
}

pub fn y_of(gain_db: f32) -> f32 {
    0.5 - gain_db.clamp(-18.0, 18.0) / 36.0 * 0.92
}

pub fn gain_of(y: f32) -> f32 {
    ((0.5 - y) / 0.92 * 36.0).clamp(-18.0, 18.0)
}

pub fn nodes(p: &[f32]) -> Vec<(f32, f32)> {
    NODES
        .iter()
        .map(|&(f, g, _)| (x_of(p[f]), g.map_or(0.5, |g| y_of(p[g]))))
        .collect()
}

pub fn pick(p: &[f32], x: f32, y: f32) -> Option<usize> {
    nodes(p)
        .into_iter()
        .enumerate()
        .map(|(i, (nx, ny))| (i, ((nx - x) * 1.6).hypot(ny - y)))
        .filter(|(_, d)| *d < 0.08)
        .min_by(|a, b| a.1.total_cmp(&b.1))
        .map(|(i, _)| i)
}

pub fn drag(node: usize, x: f32, y: f32) -> Vec<(usize, f32)> {
    let specs = super::model::fx_params(super::model::FxKind::Eq);
    let Some(&(f, g, _)) = NODES.get(node) else {
        return Vec::new();
    };
    let clamp = |i: usize, v: f32| specs.get(i).map_or(v, |s| v.clamp(s.min, s.max));
    let mut out = vec![(f, clamp(f, f_of(x)))];
    if let Some(g) = g {
        out.push((g, clamp(g, gain_of(y))));
    }
    out
}

pub fn wheel(p: &[f32], node: usize, up: bool) -> Option<(usize, f32)> {
    let specs = super::model::fx_params(super::model::FxKind::Eq);
    let &(_, _, q) = NODES.get(node)?;
    match q {
        Some(q) => {
            let s = specs.get(q)?;
            let v = if up { p[q] * 1.15 } else { p[q] / 1.15 };
            Some((q, v.clamp(s.min, s.max)))
        }
        None if node == 0 => Some((k::HP_SLOPE, if up { 1.0 } else { 0.0 })),
        None => None,
    }
}

pub fn curve_path(p: &[f32], sr: f32) -> String {
    use std::fmt::Write as _;
    let mut d = String::new();
    let n = 160;
    for i in 0..n {
        let x = i as f32 / (n - 1) as f32;
        let y = (y_of(response_db(p, sr, f_of(x))) * 100.0).clamp(1.0, 99.0);
        let _ = write!(
            d,
            "{}{:.1} {:.1} ",
            if i == 0 { "M" } else { "L" },
            x * 300.0,
            y
        );
    }
    d
}

pub fn defaults() -> [f32; NP] {
    let mut p = [0.0f32; NP];
    for (i, s) in super::model::fx_params(super::model::FxKind::Eq)
        .iter()
        .enumerate()
    {
        p[i] = s.def;
    }
    p
}

#[cfg(test)]
mod tests {
    use super::*;

    const SR: f32 = 48_000.0;

    fn sine(hz: f32, n: usize) -> Vec<f32> {
        (0..n)
            .map(|i| (std::f32::consts::TAU * hz * i as f32 / SR).sin())
            .collect()
    }

    fn gain_through(p: &[f32; NP], hz: f32) -> f32 {
        let mut eq = Eq::default();
        eq.set(p, SR);
        let x = sine(hz, 48_000);
        let y: Vec<f32> = x.iter().map(|v| eq.tick(0, *v)).collect();
        let rms = |v: &[f32]| (v.iter().map(|a| a * a).sum::<f32>() / v.len() as f32).sqrt();
        20.0 * (rms(&y[24_000..]) / rms(&x[24_000..])).log10()
    }

    #[test]
    fn flat_eq_passes_the_signal_untouched() {
        let p = defaults();
        let mut eq = Eq::default();
        eq.set(&p, SR);
        for v in sine(440.0, 1000) {
            assert_eq!(eq.tick(0, v), v);
        }
    }

    #[test]
    fn a_bell_lifts_its_frequency_and_leaves_the_rest() {
        let mut p = defaults();
        p[k::P1_G] = 6.0;
        p[k::P1_F] = 1000.0;
        p[k::P1_Q] = 1.0;
        assert!((response_db(&p, SR, 1000.0) - 6.0).abs() < 0.05);
        assert!(response_db(&p, SR, 100.0).abs() < 0.3);
        assert!(
            (gain_through(&p, 1000.0) - 6.0).abs() < 0.1,
            "{}",
            gain_through(&p, 1000.0)
        );
    }

    #[test]
    fn low_cut_24_is_steeper_than_12() {
        let mut p = defaults();
        p[k::HP_F] = 90.0;
        p[k::HP_SLOPE] = 0.0;
        let gentle = response_db(&p, SR, 30.0);
        p[k::HP_SLOPE] = 1.0;
        let steep = response_db(&p, SR, 30.0);
        assert!(steep < gentle - 10.0, "{steep} vs {gentle}");
        assert!(steep < -30.0);
        assert!(response_db(&p, SR, 1000.0).abs() < 0.2);
    }

    #[test]
    fn dragging_a_node_moves_its_frequency_and_gain() {
        let p = defaults();
        let pos = nodes(&p);
        let (x, y) = pos[2]; // First bell at 300 Hz, 0 dB
        assert_eq!(pick(&p, x + 0.01, y - 0.01), Some(2));
        let moved = drag(2, x_of(1000.0), y_of(6.0));
        assert!(
            moved
                .iter()
                .any(|&(i, v)| i == k::P1_F && (v - 1000.0).abs() < 1.0),
            "{moved:?}"
        );
        assert!(
            moved
                .iter()
                .any(|&(i, v)| i == k::P1_G && (v - 6.0).abs() < 0.01),
            "{moved:?}"
        );
        assert_eq!(drag(0, x_of(120.0), 0.1).len(), 1);
        assert!(pick(&p, 0.5, 0.05).is_none(), "пустое место — не узел");
    }

    #[test]
    fn wheel_narrows_and_widens_a_bell() {
        let p = defaults();
        let (i, wider) = wheel(&p, 2, false).unwrap();
        assert_eq!(i, k::P1_Q);
        assert!(wider < p[k::P1_Q]);
        assert_eq!(wheel(&p, 0, true), Some((k::HP_SLOPE, 1.0)));
    }

    #[test]
    fn sidechain_ducks_a_bell_only_when_the_key_hits() {
        let mut p = defaults();
        p[k::P1_F] = 100.0;
        p[k::P1_Q] = 1.0;
        p[k::THR[0]] = -30.0;
        p[k::RNG[0]] = -9.0;
        p[k::ATT] = 2.0;
        p[k::REL] = 120.0;
        p[k::SC] = 1.0;
        let bass = sine(100.0, 4_800);
        let kick: Vec<f32> = sine(100.0, 4_800).iter().map(|v| v * 0.8).collect();
        let quiet = vec![0.0f32; 4_800];
        let mut eq = Eq::default();
        let loud = eq.dynamics(&p, SR, &bass, &bass, Some((&kick, &kick)));
        assert!(loud[k::P1_G] < -8.0, "под бочкой: {}", loud[k::P1_G]);
        let mut eq = Eq::default();
        let calm = eq.dynamics(&p, SR, &bass, &bass, Some((&quiet, &quiet)));
        assert!(calm[k::P1_G].abs() < 0.2, "без бочки: {}", calm[k::P1_G]);
        assert_eq!(stages(&calm, SR).len(), 1);
    }

    #[test]
    fn old_three_knob_project_still_shapes_lows_mids_and_highs() {
        let mut p = defaults();
        p[k::LO] = 4.0;
        p[k::MID] = -3.0;
        p[k::HI] = 5.0;
        assert!(response_db(&p, SR, 60.0) > 3.0);
        assert!(response_db(&p, SR, 1000.0) < -2.0);
        assert!(response_db(&p, SR, 12_000.0) > 4.0);
    }
}
