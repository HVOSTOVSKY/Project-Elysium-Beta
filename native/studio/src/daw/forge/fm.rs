//! Fm — DAW.
use std::collections::HashMap;
use std::sync::{Arc, OnceLock};

use super::patch::P;

pub const OPS: usize = 4;
pub const WAVES: [&str; 8] = [
    "Sine",
    "Half Sine",
    "Abs Sine",
    "Quarter",
    "Alt Sine",
    "Camel",
    "Square",
    "Saw",
];
pub struct Alg {
    pub name: &'static str,
    pub links: &'static [(usize, usize)],
    pub carriers: &'static [usize],
}

pub const ALGS: [Alg; 8] = [
    Alg {
        name: "4→3→2→1",
        links: &[(3, 2), (2, 1), (1, 0)],
        carriers: &[0],
    },
    Alg {
        name: "(4+3)→2→1",
        links: &[(3, 1), (2, 1), (1, 0)],
        carriers: &[0],
    },
    Alg {
        name: "4→3→1 + 2→1",
        links: &[(3, 2), (2, 0), (1, 0)],
        carriers: &[0],
    },
    Alg {
        name: "4→3, 2→1",
        links: &[(3, 2), (1, 0)],
        carriers: &[0, 2],
    },
    Alg {
        name: "4→3→2 + 1",
        links: &[(3, 2), (2, 1)],
        carriers: &[0, 1],
    },
    Alg {
        name: "4→(1,2,3)",
        links: &[(3, 0), (3, 1), (3, 2)],
        carriers: &[0, 1, 2],
    },
    Alg {
        name: "4→3 + 2 + 1",
        links: &[(3, 2)],
        carriers: &[0, 1, 2],
    },
    Alg {
        name: "1+2+3+4",
        links: &[],
        carriers: &[0, 1, 2, 3],
    },
];

const VOICES: usize = 16;

fn knob(
    o: &mut Vec<P>,
    key: &str,
    name: &str,
    group: &str,
    min: f32,
    max: f32,
    def: f32,
    unit: &'static str,
    log: bool,
) {
    o.push(P {
        key: key.into(),
        name: name.into(),
        group: group.into(),
        min,
        max,
        def,
        log,
        unit,
        menu: vec![],
    });
}

fn menu(o: &mut Vec<P>, key: &str, name: &str, group: &str, items: &[&str], def: usize) {
    o.push(P {
        key: key.into(),
        name: name.into(),
        group: group.into(),
        min: 0.0,
        max: (items.len() - 1) as f32,
        def: def as f32,
        log: false,
        unit: "",
        menu: items.iter().map(|s| s.to_string()).collect(),
    });
}

pub fn specs() -> Arc<Vec<P>> {
    static S: OnceLock<Arc<Vec<P>>> = OnceLock::new();
    S.get_or_init(|| {
        let mut o = Vec::new();
        let g = "Algorithm";
        menu(
            &mut o,
            "nx_alg",
            "Algorithm",
            g,
            &ALGS.iter().map(|a| a.name).collect::<Vec<_>>(),
            0,
        );
        knob(&mut o, "nx_fb", "Feedback", g, 0.0, 1.0, 0.0, "", false);
        menu(&mut o, "nx_mono", "Voice", g, &["Poly", "Mono"], 0);
        knob(&mut o, "nx_glide", "Glide", g, 0.0, 0.5, 0.0, "s", false);
        knob(&mut o, "nx_vol", "Volume", g, 0.0, 1.5, 0.7, "", false);
        for n in 1..=OPS {
            let g = format!("Op {n}");

            let (ratio, level) = match n {
                1 => (1.0, 1.0),
                2 => (1.0, 0.35),
                _ => (1.0, 0.0),
            };
            knob(
                &mut o,
                &format!("nx{n}_ratio"),
                "Ratio",
                &g,
                0.5,
                16.0,
                ratio,
                "×",
                true,
            );
            knob(
                &mut o,
                &format!("nx{n}_det"),
                "Detune",
                &g,
                -50.0,
                50.0,
                0.0,
                "ct",
                false,
            );
            knob(
                &mut o,
                &format!("nx{n}_level"),
                "Level",
                &g,
                0.0,
                1.0,
                level,
                "",
                false,
            );
            menu(&mut o, &format!("nx{n}_wave"), "Wave", &g, &WAVES, 0);
            knob(
                &mut o,
                &format!("nx{n}_a"),
                "Attack",
                &g,
                0.0005,
                5.0,
                0.002,
                "s",
                true,
            );
            knob(
                &mut o,
                &format!("nx{n}_d"),
                "Decay",
                &g,
                0.01,
                10.0,
                if n == 1 { 1.5 } else { 0.6 },
                "s",
                true,
            );
            knob(
                &mut o,
                &format!("nx{n}_s"),
                "Sustain",
                &g,
                0.0,
                1.0,
                if n == 1 { 0.5 } else { 0.2 },
                "",
                false,
            );
            knob(
                &mut o,
                &format!("nx{n}_r"),
                "Release",
                &g,
                0.005,
                8.0,
                0.4,
                "s",
                true,
            );
            knob(
                &mut o,
                &format!("nx{n}_vel"),
                "Velocity",
                &g,
                0.0,
                1.0,
                if n == 1 { 0.4 } else { 0.7 },
                "",
                false,
            );
            knob(
                &mut o,
                &format!("nx{n}_key"),
                "Key Scale",
                &g,
                0.0,
                1.0,
                0.2,
                "",
                false,
            );
        }
        let g = "LFO";
        knob(
            &mut o,
            "nx_lfo_rate",
            "Rate",
            g,
            0.05,
            12.0,
            5.0,
            "Hz",
            true,
        );
        knob(
            &mut o,
            "nx_lfo_pitch",
            "Vibrato",
            g,
            0.0,
            1.0,
            0.0,
            "st",
            false,
        );
        knob(&mut o, "nx_lfo_amp", "Tremolo", g, 0.0, 1.0, 0.0, "", false);
        knob(
            &mut o,
            "nx_lfo_delay",
            "Delay",
            g,
            0.0,
            2.0,
            0.3,
            "s",
            false,
        );
        Arc::new(o)
    })
    .clone()
}

#[derive(Clone, Copy, Default)]
struct OpP {
    ratio: f32,
    level: f32,
    wave: usize,
    a: f32,
    d: f32,
    s: f32,
    r: f32,
    vel: f32,
    key: f32,
}

#[derive(Clone, Copy, Default)]
struct Params {
    alg: usize,
    fb: f32,
    mono: bool,
    glide: f32,
    vol: f32,
    ops: [OpP; OPS],
    lfo_rate: f32,
    lfo_pitch: f32,
    lfo_amp: f32,
    lfo_delay: f32,
}

#[inline]
pub fn wave(kind: usize, ph: f32) -> f32 {
    let t = ph - ph.floor();
    let s = (t * std::f32::consts::TAU).sin();
    match kind {
        0 => s,
        1 => s.max(0.0) * 2.0 - 0.64,
        2 => s.abs() * 2.0 - 1.27,
        3 => {
            (if (t * 4.0) as i32 % 2 == 0 {
                s.abs()
            } else {
                0.0
            }) * 2.0
                - 0.64
        }
        4 => {
            if t < 0.5 {
                (t * 2.0 * std::f32::consts::TAU).sin()
            } else {
                0.0
            }
        }
        5 => {
            (if t < 0.5 {
                (t * 2.0 * std::f32::consts::TAU).sin().abs()
            } else {
                0.0
            }) * 2.0
                - 0.64
        }

        6 => {
            s + (3.0 * t * std::f32::consts::TAU).sin() / 3.0
                + (5.0 * t * std::f32::consts::TAU).sin() / 5.0
        }
        _ => {
            s + (2.0 * t * std::f32::consts::TAU).sin() / 2.0
                + (3.0 * t * std::f32::consts::TAU).sin() / 3.0
        }
    }
}

#[derive(Clone, Copy, Default)]
struct Env {
    stage: u8,
    v: f32,
}

impl Env {
    fn gate(&mut self) {
        self.stage = 1;
    }
    fn release(&mut self) {
        if self.stage != 0 {
            self.stage = 4;
        }
    }
    #[inline]
    fn tick(&mut self, p: &OpP, dt: f32) -> f32 {
        match self.stage {
            1 => {
                self.v += (1.0 - self.v) * (1.0 - (-dt / (p.a * 0.25)).exp()) + dt / p.a * 0.02;
                if self.v >= 0.999 {
                    self.v = 1.0;
                    self.stage = 2;
                }
            }
            2 => {
                self.v = p.s + (self.v - p.s) * (-dt / (p.d * 0.25)).exp();
                if (self.v - p.s).abs() < 1e-4 {
                    self.stage = 3;
                }
            }
            3 => self.v = p.s,
            4 => {
                self.v *= (-dt / (p.r * 0.25)).exp();
                if self.v < 1e-5 {
                    self.v = 0.0;
                    self.stage = 0;
                }
            }
            _ => {}
        }
        self.v
    }
}

#[derive(Clone, Copy, Default)]
struct Voice {
    key: u8,
    vel: f32,
    gate: bool,
    stamp: u64,
    pitch: f32,
    target: f32,
    age: f32,
    phase: [f32; OPS],
    env: [Env; OPS],
    out: [f32; OPS],
    fb: [f32; 2],
    lvl: [f32; OPS],
}

impl Voice {
    fn active(&self) -> bool {
        self.env.iter().any(|e| e.stage != 0)
    }
}

pub struct Fm {
    p: Params,
    det: [f32; OPS],
    voices: [Voice; VOICES],
    sr: f32,
    clock: u64,
    lfo_ph: f32,
    last: Option<f32>,
}

impl Fm {
    pub fn new(sr: u32) -> Self {
        let mut f = Fm {
            p: Params::default(),
            det: [1.0; OPS],
            voices: [Voice::default(); VOICES],
            sr: sr as f32,
            clock: 0,
            lfo_ph: 0.0,
            last: None,
        };
        f.set(&HashMap::new());
        f
    }

    pub fn set(&mut self, given: &HashMap<String, f32>) {
        let spec = specs();
        let g = |k: &str| {
            given.get(k).copied().unwrap_or_else(|| {
                spec.iter()
                    .find(|p| p.key == k)
                    .map(|p| p.def)
                    .unwrap_or(0.0)
            })
        };
        let mut ops = [OpP::default(); OPS];
        for (i, op) in ops.iter_mut().enumerate() {
            let n = i + 1;
            *op = OpP {
                ratio: g(&format!("nx{n}_ratio")).max(0.01),
                level: g(&format!("nx{n}_level")).clamp(0.0, 1.0),
                wave: (g(&format!("nx{n}_wave")).round().max(0.0) as usize).min(WAVES.len() - 1),
                a: g(&format!("nx{n}_a")).max(0.0002),
                d: g(&format!("nx{n}_d")).max(0.002),
                s: g(&format!("nx{n}_s")).clamp(0.0, 1.0),
                r: g(&format!("nx{n}_r")).max(0.002),
                vel: g(&format!("nx{n}_vel")).clamp(0.0, 1.0),
                key: g(&format!("nx{n}_key")).clamp(0.0, 1.0),
            };
            self.det[i] = 2f32.powf(g(&format!("nx{n}_det")) / 1200.0);
        }
        self.p = Params {
            alg: (g("nx_alg").round().max(0.0) as usize).min(ALGS.len() - 1),
            fb: g("nx_fb"),
            mono: g("nx_mono") >= 0.5,
            glide: g("nx_glide"),
            vol: g("nx_vol"),
            ops,
            lfo_rate: g("nx_lfo_rate"),
            lfo_pitch: g("nx_lfo_pitch"),
            lfo_amp: g("nx_lfo_amp"),
            lfo_delay: g("nx_lfo_delay"),
        };
    }

    pub fn note_on(&mut self, key: u8, vel: u8) {
        self.clock += 1;
        let idx = if self.p.mono {
            0
        } else {
            (0..VOICES)
                .find(|&i| !self.voices[i].active())
                .or_else(|| {
                    (0..VOICES)
                        .filter(|&i| !self.voices[i].gate)
                        .min_by_key(|&i| self.voices[i].stamp)
                })
                .unwrap_or_else(|| {
                    (0..VOICES)
                        .min_by_key(|&i| self.voices[i].stamp)
                        .unwrap_or(0)
                })
        };
        let from = if self.p.glide > 0.0 { self.last } else { None };
        let p = self.p;
        let v = &mut self.voices[idx];
        let legato = p.mono && v.gate;
        v.key = key;
        v.vel = vel as f32 / 127.0;
        v.gate = true;
        v.stamp = self.clock;
        v.target = key as f32;
        v.pitch = from.unwrap_or(key as f32);
        for (i, op) in p.ops.iter().enumerate() {
            let vel_k = 1.0 - op.vel * (1.0 - v.vel);
            let key_k = (1.0 - op.key * ((key as f32 - 60.0) / 36.0).max(0.0)).clamp(0.05, 1.0);
            v.lvl[i] = op.level * vel_k * key_k;
        }
        if !legato {
            v.age = 0.0;
            for i in 0..OPS {
                v.env[i] = Env::default();
                v.env[i].gate();
                v.phase[i] = 0.0;
                v.out[i] = 0.0;
            }
            v.fb = [0.0; 2];
        }
        self.last = Some(key as f32);
    }

    pub fn note_off(&mut self, key: u8) {
        for v in self.voices.iter_mut().filter(|v| v.key == key && v.gate) {
            v.gate = false;
            for e in &mut v.env {
                e.release();
            }
        }
    }

    pub fn all_off(&mut self) {
        for v in &mut self.voices {
            v.gate = false;
            for e in &mut v.env {
                e.release();
            }
        }
    }

    pub fn kill(&mut self) {
        self.voices = [Voice::default(); VOICES];
    }

    pub fn render(&mut self, left: &mut [f32], right: &mut [f32]) {
        let p = self.p;
        let sr = self.sr;
        let dt = 1.0 / sr;
        let alg = &ALGS[p.alg];
        let carriers = alg.carriers.len() as f32;

        const DEPTH: f32 = 1.5;
        let glide_k = if p.glide > 0.0005 {
            1.0 - (-dt / (p.glide * 0.4)).exp()
        } else {
            1.0
        };
        let lfo_dt = p.lfo_rate * dt;
        for i in 0..left.len() {
            self.lfo_ph = (self.lfo_ph + lfo_dt).fract();
            let lfo = 1.0 - 4.0 * (self.lfo_ph - 0.5).abs();
            for v in self.voices.iter_mut().filter(|v| v.active()) {
                v.age += dt;
                v.pitch += (v.target - v.pitch) * glide_k;
                let fade = if p.lfo_delay > 0.0 {
                    (v.age / p.lfo_delay).min(1.0)
                } else {
                    1.0
                };
                let hz = 440.0 * 2f32.powf((v.pitch - 69.0 + lfo * p.lfo_pitch * fade) / 12.0);
                let mut m = [0.0f32; OPS];

                for op in (0..OPS).rev() {
                    let e = v.env[op].tick(&p.ops[op], dt);
                    v.phase[op] = (v.phase[op] + hz * p.ops[op].ratio * self.det[op] * dt).fract();
                    let mut ph = v.phase[op] + m[op];
                    if op == 3 && p.fb > 0.0 {
                        ph += p.fb * 0.6 * (v.fb[0] + v.fb[1]) * 0.5;
                    }
                    let y = wave(p.ops[op].wave, ph) * e * v.lvl[op];
                    v.out[op] = y;
                    if op == 3 {
                        v.fb = [y, v.fb[0]];
                    }
                    for &(src, dst) in alg.links {
                        if src == op {
                            m[dst] += y * DEPTH;
                        }
                    }
                }
                let mut s = 0.0;
                for &c in alg.carriers {
                    s += v.out[c];
                }
                let trem = 1.0 - p.lfo_amp * fade * (0.5 + 0.5 * lfo);
                let y = s / carriers.sqrt() * trem * p.vol * 0.5;
                left[i] += y;
                right[i] += y;
            }
        }
    }
}

pub fn alg_path(v: &HashMap<String, f32>) -> String {
    use std::fmt::Write as _;
    let a = &ALGS
        [(v.get("nx_alg").copied().unwrap_or(0.0).round().max(0.0) as usize).min(ALGS.len() - 1)];

    let depth = |op: usize| -> usize {
        let mut d = 0;
        let mut cur = op;
        while let Some(&(_, dst)) = a.links.iter().find(|(s, _)| *s == cur) {
            d += 1;
            cur = dst;
            if d > 4 {
                break;
            }
        }
        d
    };
    let pos = |op: usize| -> (f32, f32) {
        let d = depth(op) as f32;
        (40.0 + op as f32 * 75.0, 78.0 - d * 22.0)
    };
    let mut out = String::new();
    for op in 0..OPS {
        let (x, y) = pos(op);
        let _ = write!(
            out,
            "M {:.0} {:.0} L {:.0} {:.0} L {:.0} {:.0} L {:.0} {:.0} Z ",
            x - 9.0,
            y - 7.0,
            x + 9.0,
            y - 7.0,
            x + 9.0,
            y + 7.0,
            x - 9.0,
            y + 7.0
        );
    }
    for &(s, d) in a.links {
        let ((x1, y1), (x2, y2)) = (pos(s), pos(d));
        let _ = write!(out, "M {x1:.0} {:.0} L {x2:.0} {:.0} ", y1 + 7.0, y2 - 7.0);
    }
    for &c in a.carriers {
        let (x, y) = pos(c);
        let _ = write!(out, "M {x:.0} {:.0} L {x:.0} 96 ", y + 7.0);
    }
    let _ = write!(out, "M 20 96 L 300 96");
    out
}

pub fn env_path(v: &HashMap<String, f32>, n: usize) -> String {
    use std::fmt::Write as _;
    let g = |k: &str, d: f32| v.get(&format!("nx{n}_{k}")).copied().unwrap_or(d);
    let p = OpP {
        a: g("a", 0.002).max(0.0002),
        d: g("d", 1.0).max(0.002),
        s: g("s", 0.5),
        r: g("r", 0.4).max(0.002),
        ..Default::default()
    };
    let span = (p.a + p.d * 1.2 + p.r).clamp(0.2, 12.0);
    let dt = span / 160.0;
    let mut e = Env::default();
    e.gate();
    let mut out = String::new();
    for i in 0..=160 {
        if i == 96 {
            e.release();
        }
        let mut val = 0.0;
        for _ in 0..8 {
            val = e.tick(&p, dt / 8.0);
        }
        let _ = write!(
            out,
            "{} {:.1} {:.1} ",
            if i == 0 { "M" } else { "L" },
            i as f32 * 2.0,
            94.0 - 86.0 * val
        );
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn play(kv: &[(&str, f32)], key: u8, vel: u8, total: usize, off: Option<usize>) -> Vec<f32> {
        let mut f = Fm::new(48_000);
        f.set(&kv.iter().map(|(k, v)| (k.to_string(), *v)).collect());
        f.note_on(key, vel);
        let mut out = vec![0.0f32; total];
        let mut r = vec![0.0f32; 64];
        let mut at = 0;
        while at < total {
            if off.is_some_and(|o| o >= at && o < at + 64) {
                f.note_off(key);
            }
            let n = 64.min(total - at);
            f.render(&mut out[at..at + n], &mut r[..n]);
            at += n;
        }
        out
    }

    fn rms(x: &[f32]) -> f32 {
        (x.iter().map(|v| v * v).sum::<f32>() / x.len().max(1) as f32).sqrt()
    }

    fn bright(x: &[f32]) -> f32 {
        rms(&x.windows(2).map(|w| w[1] - w[0]).collect::<Vec<_>>()) / rms(x).max(1e-9)
    }

    #[test]
    fn modulator_level_brightens_the_carrier() {
        let base = [("nx_alg", 0.0), ("nx3_level", 0.0), ("nx4_level", 0.0)];
        let mut dull = base.to_vec();
        dull.push(("nx2_level", 0.0));
        let mut lit = base.to_vec();
        lit.push(("nx2_level", 0.8));
        let (a, b) = (
            play(&dull, 60, 100, 4_800, None),
            play(&lit, 60, 100, 4_800, None),
        );
        assert!(
            bright(&b) > bright(&a) * 1.5,
            "модулятор не ярче: {} vs {}",
            bright(&b),
            bright(&a)
        );
    }

    #[test]
    fn modulator_sustain_is_its_own_envelope() {
        let base = [
            ("nx2_level", 0.9),
            ("nx2_d", 0.03),
            ("nx1_s", 1.0),
            ("nx1_d", 5.0),
        ];
        let mut die = base.to_vec();
        die.push(("nx2_s", 0.0));
        let mut hold = base.to_vec();
        hold.push(("nx2_s", 1.0));
        let (a, b) = (
            play(&die, 60, 100, 9_600, None),
            play(&hold, 60, 100, 9_600, None),
        );
        assert!(bright(&b[7_000..]) > bright(&a[7_000..]) * 1.3);
    }

    #[test]
    fn detune_and_ratio_move_the_pitch() {
        let a = play(
            &[("nx2_level", 0.0), ("nx1_det", -30.0)],
            60,
            100,
            4_800,
            None,
        );
        let b = play(
            &[("nx2_level", 0.0), ("nx1_det", 30.0)],
            60,
            100,
            4_800,
            None,
        );
        assert_ne!(a, b, "расстройка не слышна");
        let c = play(
            &[("nx2_level", 0.0), ("nx1_ratio", 2.0)],
            60,
            100,
            4_800,
            None,
        );
        let zero = |x: &[f32]| x.windows(2).filter(|w| w[0] <= 0.0 && w[1] > 0.0).count();
        let (za, zc) = (zero(&a), zero(&c));
        assert!(
            zc as f32 > za as f32 * 1.8,
            "отношение 2 — октава выше: {za} → {zc}"
        );
    }

    #[test]
    fn high_notes_are_softer_on_modulators() {
        let kv = [("nx2_level", 0.9), ("nx2_key", 1.0)];
        let low = bright(&play(&kv, 48, 100, 4_800, None));
        let high = bright(&play(&kv, 96, 100, 4_800, None));

        let high_flat = bright(&play(
            &[("nx2_level", 0.9), ("nx2_key", 0.0)],
            96,
            100,
            4_800,
            None,
        ));
        assert!(
            high < high_flat,
            "масштаб по высоте не смягчил: {high} vs {high_flat} (низ {low})"
        );
    }

    #[test]
    fn every_algorithm_and_wave_is_bounded() {
        for alg in 0..ALGS.len() {
            for w in 0..WAVES.len() {
                let kv = [
                    ("nx_alg", alg as f32),
                    ("nx_fb", 1.0),
                    ("nx1_wave", w as f32),
                    ("nx4_wave", w as f32),
                    ("nx2_level", 1.0),
                    ("nx3_level", 1.0),
                    ("nx4_level", 1.0),
                ];
                let x = play(&kv, 60, 127, 4_800, Some(2_400));
                assert!(
                    x.iter().all(|v| v.is_finite() && v.abs() < 3.0),
                    "алгоритм {alg}, волна {w}"
                );
                assert!(rms(&x) > 0.01, "тишина: алгоритм {alg}, волна {w}");
            }
        }
    }

    #[test]
    fn release_frees_the_voice() {
        let mut f = Fm::new(48_000);
        f.set(
            &[("nx1_r".to_string(), 0.05), ("nx2_r".to_string(), 0.05)]
                .into_iter()
                .collect(),
        );
        f.note_on(60, 100);
        f.note_off(60);
        let (mut l, mut r) = (vec![0.0; 48_000], vec![0.0; 48_000]);
        f.render(&mut l, &mut r);
        assert!(!f.voices.iter().any(|v| v.active()), "голос не освободился");
    }
}
