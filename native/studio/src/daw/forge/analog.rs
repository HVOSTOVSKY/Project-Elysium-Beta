//! Analog — DAW.
use std::collections::HashMap;
use std::sync::{Arc, OnceLock};

use super::patch::P;

pub const PARTS: [&str; 2] = ["a", "b"];
pub const MODES: [&str; 2] = ["Layer", "Split"];
pub const FILTERS: [&str; 5] = ["LP 24", "LP 12", "BP", "HP", "Off"];
pub const LFO_SHAPES: [&str; 4] = ["Sine", "Triangle", "Square", "S&H"];
pub const CHORUS: [&str; 4] = ["Off", "I", "II", "I+II"];
const VOICES: usize = 8;
const MAX_UNI: usize = 8;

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
        let g = "Global";
        menu(&mut o, "au_mode", "Parts", g, &MODES, 0);
        knob(
            &mut o,
            "au_split",
            "Split Key",
            g,
            24.0,
            96.0,
            60.0,
            "",
            false,
        );
        menu(&mut o, "au_chorus", "Chorus", g, &CHORUS, 1);
        menu(&mut o, "au_mono", "Voice", g, &["Poly", "Mono"], 0);
        knob(&mut o, "au_glide", "Glide", g, 0.0, 0.5, 0.0, "s", false);
        for p in PARTS {
            let up = p.to_uppercase();

            let on = if p == "a" { 1.0 } else { 0.0 };
            let g = format!("{up} · Osc");
            knob(
                &mut o,
                &format!("au{p}_saw"),
                "Saw",
                &g,
                0.0,
                1.0,
                on,
                "",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_pulse"),
                "Pulse",
                &g,
                0.0,
                1.0,
                0.0,
                "",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_pw"),
                "Width",
                &g,
                0.05,
                0.5,
                0.5,
                "",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_pwm"),
                "PWM",
                &g,
                0.0,
                1.0,
                0.0,
                "",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_sub"),
                "Sub",
                &g,
                0.0,
                1.0,
                0.0,
                "",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_noise"),
                "Noise",
                &g,
                0.0,
                1.0,
                0.0,
                "",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_o2"),
                "Osc 2",
                &g,
                0.0,
                1.0,
                0.0,
                "",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_o2_semi"),
                "Osc 2 Semi",
                &g,
                -24.0,
                24.0,
                0.0,
                "st",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_o2_det"),
                "Osc 2 Fine",
                &g,
                -50.0,
                50.0,
                7.0,
                "ct",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_oct"),
                "Octave",
                &g,
                -2.0,
                2.0,
                0.0,
                "",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_uni"),
                "Unison",
                &g,
                1.0,
                MAX_UNI as f32,
                1.0,
                "",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_spread"),
                "Spread",
                &g,
                0.0,
                1.0,
                0.3,
                "",
                false,
            );
            let g = format!("{up} · Filter");
            menu(&mut o, &format!("au{p}_ftype"), "Type", &g, &FILTERS, 0);
            knob(
                &mut o,
                &format!("au{p}_hpf"),
                "HPF",
                &g,
                20.0,
                2000.0,
                20.0,
                "Hz",
                true,
            );
            knob(
                &mut o,
                &format!("au{p}_cut"),
                "Cutoff",
                &g,
                40.0,
                18_000.0,
                2500.0,
                "Hz",
                true,
            );
            knob(
                &mut o,
                &format!("au{p}_res"),
                "Resonance",
                &g,
                0.0,
                1.0,
                0.15,
                "",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_env"),
                "Env",
                &g,
                -1.0,
                1.0,
                0.3,
                "",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_kbd"),
                "Key Track",
                &g,
                0.0,
                1.0,
                0.5,
                "",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_lfo_cut"),
                "LFO",
                &g,
                0.0,
                1.0,
                0.0,
                "",
                false,
            );
            let g = format!("{up} · Filter Env");
            knob(
                &mut o,
                &format!("au{p}_fa"),
                "Attack",
                &g,
                0.001,
                8.0,
                0.005,
                "s",
                true,
            );
            knob(
                &mut o,
                &format!("au{p}_fd"),
                "Decay",
                &g,
                0.005,
                10.0,
                0.6,
                "s",
                true,
            );
            knob(
                &mut o,
                &format!("au{p}_fs"),
                "Sustain",
                &g,
                0.0,
                1.0,
                0.3,
                "",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_fr"),
                "Release",
                &g,
                0.005,
                10.0,
                0.4,
                "s",
                true,
            );
            let g = format!("{up} · Amp");
            knob(
                &mut o,
                &format!("au{p}_aa"),
                "Attack",
                &g,
                0.001,
                8.0,
                0.004,
                "s",
                true,
            );
            knob(
                &mut o,
                &format!("au{p}_ad"),
                "Decay",
                &g,
                0.005,
                10.0,
                1.0,
                "s",
                true,
            );
            knob(
                &mut o,
                &format!("au{p}_as"),
                "Sustain",
                &g,
                0.0,
                1.0,
                0.85,
                "",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_ar"),
                "Release",
                &g,
                0.005,
                10.0,
                0.35,
                "s",
                true,
            );
            knob(
                &mut o,
                &format!("au{p}_vel"),
                "Velocity",
                &g,
                0.0,
                1.0,
                0.4,
                "",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_vol"),
                "Volume",
                &g,
                0.0,
                1.5,
                0.8,
                "",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_pan"),
                "Pan",
                &g,
                -1.0,
                1.0,
                0.0,
                "",
                false,
            );
            let g = format!("{up} · LFO");
            menu(
                &mut o,
                &format!("au{p}_lfo_shape"),
                "Shape",
                &g,
                &LFO_SHAPES,
                1,
            );
            knob(
                &mut o,
                &format!("au{p}_lfo_rate"),
                "Rate",
                &g,
                0.05,
                20.0,
                4.0,
                "Hz",
                true,
            );
            knob(
                &mut o,
                &format!("au{p}_lfo_delay"),
                "Delay",
                &g,
                0.0,
                3.0,
                0.0,
                "s",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_lfo_pitch"),
                "Vibrato",
                &g,
                0.0,
                1.0,
                0.0,
                "st",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_lfo_amp"),
                "Tremolo",
                &g,
                0.0,
                1.0,
                0.0,
                "",
                false,
            );
            knob(
                &mut o,
                &format!("au{p}_drift"),
                "Drift",
                &g,
                0.0,
                1.0,
                0.3,
                "",
                false,
            );
        }
        Arc::new(o)
    })
    .clone()
}

#[derive(Clone, Copy, Default)]
struct Adsr {
    a: f32,
    d: f32,
    s: f32,
    r: f32,
}

#[derive(Clone, Copy, Default)]
struct PartP {
    saw: f32,
    pulse: f32,
    pw: f32,
    pwm: f32,
    sub: f32,
    noise: f32,
    o2: f32,
    o2_ratio: f32,
    oct: f32,
    uni: usize,
    spread: f32,
    ftype: usize,
    hpf: f32,
    cut: f32,
    res: f32,
    env: f32,
    kbd: f32,
    lfo_cut: f32,
    fenv: Adsr,
    aenv: Adsr,
    vel: f32,
    vol: f32,
    pan: f32,
    lfo_shape: usize,
    lfo_rate: f32,
    lfo_delay: f32,
    lfo_pitch: f32,
    lfo_amp: f32,
    drift: f32,
}

impl PartP {
    fn audible(&self) -> bool {
        self.vol > 0.0 && (self.saw + self.pulse + self.sub + self.noise + self.o2) > 0.0
    }
}

#[derive(Clone, Copy, Default)]
struct Env {
    stage: u8,
    v: f32,
}

impl Env {
    #[inline]
    fn tick(&mut self, p: &Adsr, dt: f32) -> f32 {
        match self.stage {
            1 => {
                self.v += (1.2 - self.v) * (1.0 - (-dt / (p.a * 0.55)).exp());
                if self.v >= 1.0 {
                    self.v = 1.0;
                    self.stage = 2;
                }
            }
            2 => self.v = p.s + (self.v - p.s) * (-dt / (p.d * 0.3)).exp(),
            3 => {
                self.v *= (-dt / (p.r * 0.3)).exp();
                if self.v < 1e-4 {
                    self.v = 0.0;
                    self.stage = 0;
                }
            }
            _ => {}
        }
        self.v
    }
}

#[inline]
fn blep(t: f32, dt: f32) -> f32 {
    if t < dt {
        let x = t / dt;
        x + x - x * x - 1.0
    } else if t > 1.0 - dt {
        let x = (t - 1.0) / dt;
        x * x + x + x + 1.0
    } else {
        0.0
    }
}

#[inline]
fn sat(x: f32) -> f32 {
    let x = x.clamp(-3.0, 3.0);
    x * (27.0 + x * x) / (27.0 + 9.0 * x * x)
}

#[derive(Clone, Copy, Default)]
struct Ladder {
    s: [f32; 4],
    hp: f32,
}

impl Ladder {
    #[inline]
    fn tick(&mut self, x: f32, kind: usize, cut: f32, res: f32, hpf: f32, sr: f32) -> f32 {
        let a = 1.0 - (-std::f32::consts::TAU * hpf / sr).exp();
        self.hp += (x - self.hp) * a;
        let x = x - self.hp;
        if kind == 4 {
            return x;
        }
        let g = (std::f32::consts::PI * cut.min(sr * 0.45) / sr).tan();
        let big_g = g / (1.0 + g);
        if kind == 2 || kind == 3 {
            let fb = res * 0.9 * self.s[2];
            let mut inp = sat(x - fb);
            let mut out = 0.0;
            for st in 0..2 {
                let v = (inp - self.s[st]) * big_g;
                let lp = v + self.s[st];
                self.s[st] = lp + v;
                let hp = inp - lp;
                out = if kind == 2 && st == 1 { lp } else { hp };
                inp = hp;
            }
            self.s[2] = out;
            return if kind == 2 { out * 2.0 } else { out };
        }
        let beta = 1.0 / (1.0 + g);
        let k = res * 4.0;
        let s_sum = big_g * big_g * big_g * beta * self.s[0]
            + big_g * big_g * beta * self.s[1]
            + big_g * beta * self.s[2]
            + beta * self.s[3];
        let g4 = big_g * big_g * big_g * big_g;
        let y4_est = (g4 * x + s_sum) / (1.0 + k * g4);

        let u = sat(x * (1.0 + 0.5 * res) - k * y4_est);
        let mut inp = u;
        let mut outs = [0.0f32; 4];
        for (i, st) in self.s.iter_mut().enumerate() {
            let v = (inp - *st) * big_g;
            let y = v + *st;
            *st = y + v;
            outs[i] = y;
            inp = y;
        }
        if kind == 0 { outs[3] } else { outs[1] }
    }
}

#[derive(Clone, Copy)]
struct Voice {
    part: usize,
    key: u8,
    vel: f32,
    gate: bool,
    stamp: u64,
    pitch: f32,
    target: f32,
    age: f32,
    ph: [f32; MAX_UNI],
    ph2: [f32; MAX_UNI],
    sub_ph: f32,
    noise: u32,
    flt: [Ladder; 2],
    fenv: Env,
    aenv: Env,
    drift: f32,
    drift_to: f32,
    drift_t: f32,
}

impl Voice {
    fn new(seed: u32) -> Self {
        Voice {
            part: 0,
            key: 0,
            vel: 0.0,
            gate: false,
            stamp: 0,
            pitch: 60.0,
            target: 60.0,
            age: 0.0,
            ph: [0.0; MAX_UNI],
            ph2: [0.0; MAX_UNI],
            sub_ph: 0.0,
            noise: seed | 1,
            flt: [Ladder::default(); 2],
            fenv: Env::default(),
            aenv: Env::default(),
            drift: 0.0,
            drift_to: 0.0,
            drift_t: 0.0,
        }
    }
    fn active(&self) -> bool {
        self.aenv.stage != 0
    }
    #[inline]
    fn rnd(&mut self) -> f32 {
        self.noise ^= self.noise << 13;
        self.noise ^= self.noise >> 17;
        self.noise ^= self.noise << 5;
        (self.noise as f32 / u32::MAX as f32) * 2.0 - 1.0
    }
}

struct Chorus {
    buf: Vec<f32>,
    at: usize,
    ph: f32,
}

impl Chorus {
    fn new(sr: f32) -> Self {
        Chorus {
            buf: vec![0.0; (sr * 0.02) as usize + 4],
            at: 0,
            ph: 0.0,
        }
    }
    #[inline]
    fn tick(&mut self, x: f32, mode: usize, sr: f32) -> (f32, f32) {
        let n = self.buf.len();
        self.buf[self.at] = x;
        let (rate, depth) = match mode {
            1 => (0.513, 1.0),
            2 => (0.863, 1.0),
            _ => (9.75, 0.25),
        };
        self.ph = (self.ph + rate / sr).fract();
        let tri = 1.0 - 4.0 * (self.ph - 0.5).abs();
        let read = |d_ms: f32, buf: &[f32], at: usize| {
            let d = d_ms * sr / 1000.0;
            let pos = (at as f32 - d).rem_euclid(n as f32);

            let i = (pos as usize) % n;
            let f = pos - pos.floor();
            buf[i] * (1.0 - f) + buf[(i + 1) % n] * f
        };
        let base = 3.5;
        let swing = 1.8 * depth;
        let l = read(base + swing * tri, &self.buf, self.at);
        let r = read(base - swing * tri, &self.buf, self.at);
        self.at = (self.at + 1) % n;
        (x * 0.6 + l * 0.55, x * 0.6 + r * 0.55)
    }
}

pub struct Analog {
    parts: [PartP; 2],
    mode: usize,
    split: u8,
    chorus_mode: usize,
    mono: bool,
    glide: f32,
    voices: Vec<Voice>,
    sr: f32,
    clock: u64,
    lfo_ph: [f32; 2],
    lfo_sh: [f32; 2],
    lfo_seed: u32,
    last: [Option<f32>; 2],
    chorus: Chorus,
    mono_buf: Vec<f32>,
}

impl Analog {
    pub fn new(sr: u32) -> Self {
        let sr = sr as f32;
        let mut a = Analog {
            parts: [PartP::default(); 2],
            mode: 0,
            split: 60,
            chorus_mode: 1,
            mono: false,
            glide: 0.0,
            voices: (0..VOICES * 2)
                .map(|i| Voice::new(0x9e37_79b9u32.wrapping_mul(i as u32 + 1)))
                .collect(),
            sr,
            clock: 0,
            lfo_ph: [0.0; 2],
            lfo_sh: [0.0; 2],
            lfo_seed: 0x1234_5679,
            last: [None; 2],
            chorus: Chorus::new(sr),
            mono_buf: Vec::new(),
        };
        a.set(&HashMap::new());
        a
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
        let i = |k: &str| g(k).round().max(0.0) as usize;
        self.mode = i("au_mode").min(MODES.len() - 1);
        self.split = g("au_split").round().clamp(0.0, 127.0) as u8;
        self.chorus_mode = i("au_chorus").min(CHORUS.len() - 1);
        self.mono = g("au_mono") >= 0.5;
        self.glide = g("au_glide");
        for (n, p) in PARTS.iter().enumerate() {
            let k = |s: &str| format!("au{p}_{s}");
            let ad = |a: &str, d: &str, s: &str, r: &str| Adsr {
                a: g(&k(a)).max(0.0005),
                d: g(&k(d)).max(0.002),
                s: g(&k(s)).clamp(0.0, 1.0),
                r: g(&k(r)).max(0.002),
            };
            self.parts[n] = PartP {
                saw: g(&k("saw")),
                pulse: g(&k("pulse")),
                pw: g(&k("pw")).clamp(0.02, 0.5),
                pwm: g(&k("pwm")),
                sub: g(&k("sub")),
                noise: g(&k("noise")),
                o2: g(&k("o2")),
                o2_ratio: 2f32.powf((g(&k("o2_semi")) + g(&k("o2_det")) / 100.0) / 12.0),
                oct: g(&k("oct")).round(),
                uni: (g(&k("uni")).round().max(1.0) as usize).min(MAX_UNI),
                spread: g(&k("spread")),
                ftype: i(&k("ftype")).min(FILTERS.len() - 1),
                hpf: g(&k("hpf")),
                cut: g(&k("cut")),
                res: g(&k("res")).clamp(0.0, 1.0),
                env: g(&k("env")),
                kbd: g(&k("kbd")),
                lfo_cut: g(&k("lfo_cut")),
                fenv: ad("fa", "fd", "fs", "fr"),
                aenv: ad("aa", "ad", "as", "ar"),
                vel: g(&k("vel")),
                vol: g(&k("vol")),
                pan: g(&k("pan")).clamp(-1.0, 1.0),
                lfo_shape: i(&k("lfo_shape")).min(LFO_SHAPES.len() - 1),
                lfo_rate: g(&k("lfo_rate")),
                lfo_delay: g(&k("lfo_delay")),
                lfo_pitch: g(&k("lfo_pitch")),
                lfo_amp: g(&k("lfo_amp")),
                drift: g(&k("drift")),
            };
        }
    }

    fn parts_for(&self, key: u8) -> [bool; 2] {
        let on = [self.parts[0].audible(), self.parts[1].audible()];
        if self.mode == 1 {
            [on[0] && key >= self.split, on[1] && key < self.split]
        } else {
            on
        }
    }

    pub fn note_on(&mut self, key: u8, vel: u8) {
        self.clock += 1;
        for part in 0..2 {
            if !self.parts_for(key)[part] {
                continue;
            }
            let base = part * VOICES;
            let idx = if self.mono {
                base
            } else {
                (base..base + VOICES)
                    .find(|&i| !self.voices[i].active())
                    .or_else(|| {
                        (base..base + VOICES)
                            .filter(|&i| !self.voices[i].gate)
                            .min_by_key(|&i| self.voices[i].stamp)
                    })
                    .unwrap_or_else(|| {
                        (base..base + VOICES)
                            .min_by_key(|&i| self.voices[i].stamp)
                            .unwrap_or(base)
                    })
            };
            let from = if self.glide > 0.0 {
                self.last[part]
            } else {
                None
            };
            let v = &mut self.voices[idx];
            let legato = self.mono && v.gate;
            v.part = part;
            v.key = key;
            v.vel = vel as f32 / 127.0;
            v.gate = true;
            v.stamp = self.clock;
            v.target = key as f32;
            v.pitch = from.unwrap_or(key as f32);
            if !legato {
                v.age = 0.0;
                v.fenv.stage = 1;
                v.aenv.stage = 1;

                let r = v.rnd();
                for (u, ph) in v.ph.iter_mut().enumerate() {
                    *ph = (0.5 + 0.5 * r + u as f32 * 0.37).fract();
                }
                v.ph2 = v.ph;
            }
            self.last[part] = Some(key as f32);
        }
    }

    pub fn note_off(&mut self, key: u8) {
        for v in self.voices.iter_mut().filter(|v| v.key == key && v.gate) {
            v.gate = false;
            v.fenv.stage = if v.fenv.stage != 0 { 3 } else { 0 };
            v.aenv.stage = if v.aenv.stage != 0 { 3 } else { 0 };
        }
    }

    pub fn all_off(&mut self) {
        for v in &mut self.voices {
            v.gate = false;
            if v.aenv.stage != 0 {
                v.aenv.stage = 3;
                v.fenv.stage = 3;
            }
        }
    }

    pub fn kill(&mut self) {
        for (i, v) in self.voices.iter_mut().enumerate() {
            *v = Voice::new(0x9e37_79b9u32.wrapping_mul(i as u32 + 1));
        }
    }

    pub fn render(&mut self, left: &mut [f32], right: &mut [f32]) {
        let sr = self.sr;
        let dt = 1.0 / sr;
        let n = left.len();
        if self.mono_buf.len() < n * 2 {
            self.mono_buf.resize(n * 2, 0.0);
        }
        let (dl, dr) = self.mono_buf.split_at_mut(n);
        dl.fill(0.0);
        dr[..n].fill(0.0);
        let glide_k = if self.glide > 0.0005 {
            1.0 - (-dt / (self.glide * 0.4)).exp()
        } else {
            1.0
        };
        for i in 0..n {
            let mut lfo = [0.0f32; 2];
            for part in 0..2 {
                let p = &self.parts[part];
                let before = self.lfo_ph[part];
                self.lfo_ph[part] = (before + p.lfo_rate * dt).fract();
                let t = self.lfo_ph[part];
                lfo[part] = match p.lfo_shape {
                    0 => (t * std::f32::consts::TAU).sin(),
                    1 => 1.0 - 4.0 * (t - 0.5).abs(),
                    2 => {
                        if t < 0.5 {
                            1.0
                        } else {
                            -1.0
                        }
                    }
                    _ => {
                        if self.lfo_ph[part] < before {
                            self.lfo_seed ^= self.lfo_seed << 13;
                            self.lfo_seed ^= self.lfo_seed >> 17;
                            self.lfo_seed ^= self.lfo_seed << 5;
                            self.lfo_sh[part] =
                                (self.lfo_seed as f32 / u32::MAX as f32) * 2.0 - 1.0;
                        }
                        self.lfo_sh[part]
                    }
                };
            }
            for v in self.voices.iter_mut().filter(|v| v.active()) {
                let p = self.parts[v.part];
                v.age += dt;
                v.pitch += (v.target - v.pitch) * glide_k;

                v.drift_t += dt;
                if v.drift_t > 0.6 {
                    v.drift_t = 0.0;
                    v.drift_to = v.rnd();
                }
                v.drift += (v.drift_to - v.drift) * (dt / 0.4).min(1.0);
                let fade = if p.lfo_delay > 0.0 {
                    (v.age / p.lfo_delay).min(1.0)
                } else {
                    1.0
                };
                let l = lfo[v.part] * fade;
                let pitch = v.pitch + 12.0 * p.oct + l * p.lfo_pitch + v.drift * p.drift * 0.08;
                let hz = 440.0 * 2f32.powf((pitch - 69.0) / 12.0);
                let pw = (p.pw + p.pwm * 0.45 * (0.5 + 0.5 * l)).clamp(0.03, 0.97);
                let mut x = 0.0f32;
                let nu = p.uni;
                for u in 0..nu {
                    let off = if nu > 1 {
                        (u as f32 / (nu - 1) as f32 - 0.5) * 2.0
                    } else {
                        0.0
                    };
                    let f = hz * 2f32.powf(off * p.spread * 30.0 / 1200.0);
                    let d = (f * dt).min(0.45);
                    v.ph[u] += d;
                    if v.ph[u] >= 1.0 {
                        v.ph[u] -= 1.0;
                    }
                    let t = v.ph[u];
                    if p.saw > 0.0 {
                        x += p.saw * (2.0 * t - 1.0 - blep(t, d));
                    }
                    if p.pulse > 0.0 {
                        let mut sq = if t < pw { 1.0 } else { -1.0 };
                        sq += blep(t, d);
                        sq -= blep((t - pw + 1.0).fract(), d);
                        x += p.pulse * sq;
                    }
                    if p.o2 > 0.0 {
                        let d2 = (f * p.o2_ratio * dt).min(0.45);
                        v.ph2[u] += d2;
                        if v.ph2[u] >= 1.0 {
                            v.ph2[u] -= 1.0;
                        }
                        let t2 = v.ph2[u];
                        x += p.o2 * (2.0 * t2 - 1.0 - blep(t2, d2));
                    }
                }
                x /= (nu as f32).sqrt();
                if p.sub > 0.0 {
                    v.sub_ph = (v.sub_ph + hz * 0.5 * dt).fract();
                    x += p.sub * if v.sub_ph < 0.5 { 0.8 } else { -0.8 };
                }
                if p.noise > 0.0 {
                    x += p.noise * 0.6 * v.rnd();
                }
                let fe = v.fenv.tick(&p.fenv, dt);
                let ae = v.aenv.tick(&p.aenv, dt);
                let oct = p.env * fe * 6.0
                    + p.kbd * (v.pitch - 60.0) / 12.0
                    + p.lfo_cut * l * 2.0
                    + v.drift * p.drift * 0.15;
                let cut = (p.cut * 2f32.powf(oct)).clamp(20.0, sr * 0.45);
                let y = v.flt[0].tick(x * 0.5, p.ftype, cut, p.res, p.hpf, sr);
                let vel_k = 1.0 - p.vel * (1.0 - v.vel);
                let trem = 1.0 - p.lfo_amp * (0.5 + 0.5 * l);
                let out = y * ae * vel_k * trem * p.vol * 0.6;
                let pan = (p.pan + 1.0) * std::f32::consts::FRAC_PI_4;
                dl[i] += out * pan.cos() * std::f32::consts::SQRT_2;
                dr[i] += out * pan.sin() * std::f32::consts::SQRT_2;
            }
        }

        for i in 0..n {
            if self.chorus_mode == 0 {
                left[i] += dl[i];
                right[i] += dr[i];
            } else {
                let (l, r) = self
                    .chorus
                    .tick(0.5 * (dl[i] + dr[i]), self.chorus_mode, sr);
                let side = 0.5 * (dl[i] - dr[i]);
                left[i] += l + side;
                right[i] += r - side;
            }
        }
    }
}

pub fn osc_path(v: &HashMap<String, f32>, part: &str) -> String {
    use std::fmt::Write as _;
    let g = |k: &str, d: f32| v.get(&format!("au{part}_{k}")).copied().unwrap_or(d);
    let (saw, pulse, pw, sub, o2) = (
        g("saw", 0.0),
        g("pulse", 0.0),
        g("pw", 0.5),
        g("sub", 0.0),
        g("o2", 0.0),
    );
    let norm = (saw + pulse + sub * 0.8 + o2).max(0.3);
    let mut out = String::new();
    for i in 0..=160 {
        let t = (i as f32 / 80.0).fract();
        let y = saw * (2.0 * t - 1.0)
            + pulse * if t < pw { 1.0 } else { -1.0 }
            + sub * if i < 80 { 0.8 } else { -0.8 }
            + o2 * (2.0 * (t * 2f32.powf(g("o2_semi", 0.0) / 12.0)).fract() - 1.0);
        let _ = write!(
            out,
            "{} {:.1} {:.1} ",
            if i == 0 { "M" } else { "L" },
            i as f32 * 2.0,
            50.0 - 42.0 * y / norm
        );
    }
    out
}

pub fn env_path(v: &HashMap<String, f32>, part: &str, amp: bool) -> String {
    use std::fmt::Write as _;
    let g = |k: &str, d: f32| v.get(&format!("au{part}_{k}")).copied().unwrap_or(d);
    let p = if amp {
        Adsr {
            a: g("aa", 0.004).max(0.0005),
            d: g("ad", 1.0).max(0.002),
            s: g("as", 0.85),
            r: g("ar", 0.35).max(0.002),
        }
    } else {
        Adsr {
            a: g("fa", 0.005).max(0.0005),
            d: g("fd", 0.6).max(0.002),
            s: g("fs", 0.3),
            r: g("fr", 0.4).max(0.002),
        }
    };
    let span = (p.a + p.d * 1.5 + p.r).clamp(0.2, 20.0);
    let dt = span / 160.0;
    let mut e = Env { stage: 1, v: 0.0 };
    let mut out = String::new();
    for i in 0..=160 {
        if i == 96 {
            e.stage = 3;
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
            94.0 - 86.0 * val.min(1.0)
        );
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn play(kv: &[(&str, f32)], keys: &[u8], total: usize) -> (Vec<f32>, Vec<f32>) {
        let mut a = Analog::new(48_000);
        a.set(&kv.iter().map(|(k, v)| (k.to_string(), *v)).collect());
        for &k in keys {
            a.note_on(k, 110);
        }
        let (mut l, mut r) = (vec![0.0f32; total], vec![0.0f32; total]);
        for (cl, cr) in l.chunks_mut(256).zip(r.chunks_mut(256)) {
            a.render(cl, cr);
        }
        (l, r)
    }

    fn rms(x: &[f32]) -> f32 {
        (x.iter().map(|v| v * v).sum::<f32>() / x.len().max(1) as f32).sqrt()
    }

    fn bright(x: &[f32]) -> f32 {
        rms(&x.windows(2).map(|w| w[1] - w[0]).collect::<Vec<_>>()) / rms(x).max(1e-9)
    }

    #[test]
    fn filter_off_is_not_a_highpass_and_cutoff_darkens() {
        let base = [("aua_env", 0.0), ("au_chorus", 0.0), ("aua_cut", 400.0)];
        let mut off = base.to_vec();
        off.push(("aua_ftype", 4.0));
        let mut hp = base.to_vec();
        hp.push(("aua_ftype", 3.0));
        let mut lp = base.to_vec();
        lp.push(("aua_ftype", 0.0));
        let (o, h, l) = (
            play(&off, &[48], 9_600).0,
            play(&hp, &[48], 9_600).0,
            play(&lp, &[48], 9_600).0,
        );
        assert!(
            rms(&o[4_800..]) > rms(&h[4_800..]) * 1.2,
            "выкл и ВЧ одинаковы: {} vs {}, НЧ {}",
            rms(&o[4_800..]),
            rms(&h[4_800..]),
            rms(&l[4_800..])
        );
        assert!(
            bright(&l[4_800..]) < bright(&o[4_800..]),
            "НЧ не темнее выкл"
        );
    }

    #[test]
    fn filter_envelope_opens_the_filter() {
        let base = [
            ("aua_cut", 200.0),
            ("aua_fa", 0.001),
            ("aua_fd", 2.0),
            ("aua_fs", 1.0),
            ("au_chorus", 0.0),
        ];
        let mut still = base.to_vec();
        still.push(("aua_env", 0.0));
        let mut open = base.to_vec();
        open.push(("aua_env", 0.8));
        assert!(
            bright(&play(&open, &[48], 6_000).0[2_000..])
                > bright(&play(&still, &[48], 6_000).0[2_000..]) * 1.3
        );
    }

    #[test]
    fn lfo_shapes_differ_and_tremolo_moves_level() {
        let base = [
            ("aua_lfo_rate", 7.0),
            ("aua_lfo_cut", 1.0),
            ("aua_cut", 500.0),
            ("au_chorus", 0.0),
        ];
        let mut sine = base.to_vec();
        sine.push(("aua_lfo_shape", 0.0));
        let mut sq = base.to_vec();
        sq.push(("aua_lfo_shape", 2.0));
        assert_ne!(
            play(&sine, &[48], 8_000).0,
            play(&sq, &[48], 8_000).0,
            "форма LFO всегда одна"
        );
        let still = play(&[("au_chorus", 0.0)], &[48], 9_600).0;
        let trem = play(
            &[
                ("au_chorus", 0.0),
                ("aua_lfo_amp", 0.9),
                ("aua_lfo_rate", 9.0),
            ],
            &[48],
            9_600,
        )
        .0;
        let env = |x: &[f32]| x.chunks(480).map(rms).collect::<Vec<_>>();
        let spread = |e: Vec<f32>| {
            e.iter().cloned().fold(0.0f32, f32::max) - e.iter().cloned().fold(f32::MAX, f32::min)
        };
        assert!(
            spread(env(&trem[4_800..])) > spread(env(&still[4_800..])) * 3.0,
            "тремоло не качает"
        );
    }

    #[test]
    fn unison_goes_beyond_four() {
        let four = play(
            &[("aua_uni", 4.0), ("aua_spread", 1.0), ("au_chorus", 0.0)],
            &[48],
            8_000,
        )
        .0;
        let six = play(
            &[("aua_uni", 6.0), ("aua_spread", 1.0), ("au_chorus", 0.0)],
            &[48],
            8_000,
        )
        .0;
        assert_ne!(four, six);
    }

    #[test]
    fn split_sends_low_notes_to_part_b_only() {
        let kv = [
            ("au_mode", 1.0),
            ("au_split", 60.0),
            ("aub_saw", 0.0),
            ("aub_sub", 1.0),
            ("aub_vol", 0.8),
            ("au_chorus", 0.0),
        ];
        let low = play(&kv, &[40], 6_000).0;
        let low_a_only = play(
            &[("au_mode", 1.0), ("au_split", 60.0), ("au_chorus", 0.0)],
            &[40],
            6_000,
        )
        .0;
        assert!(rms(&low) > 0.01, "часть B молчит ниже раздела");
        assert!(rms(&low_a_only) < 1e-4, "часть A звучит ниже раздела");
    }

    #[test]
    fn chorus_makes_it_stereo() {
        let (l, r) = play(&[("au_chorus", 1.0)], &[48, 55, 60], 9_600);
        let diff: f32 = l.iter().zip(&r).map(|(a, b)| (a - b).abs()).sum();
        assert!(diff > 1.0, "хорус не разводит каналы");
        let (l, r) = play(&[("au_chorus", 0.0)], &[48, 55, 60], 9_600);
        assert_eq!(l, r, "без хоруса и панорамы — моно");
    }

    #[test]
    fn everything_is_bounded() {
        for ft in 0..FILTERS.len() {
            let kv = [
                ("aua_ftype", ft as f32),
                ("aua_res", 1.0),
                ("aua_env", 1.0),
                ("aua_pulse", 1.0),
                ("aua_sub", 1.0),
                ("aua_noise", 1.0),
                ("aua_o2", 1.0),
                ("aua_uni", 8.0),
                ("au_chorus", 3.0),
            ];
            let (l, r) = play(&kv, &[24, 36, 48, 60, 72, 84, 96], 9_600);
            assert!(
                l.iter().chain(&r).all(|v| v.is_finite() && v.abs() < 4.0),
                "фильтр {ft}"
            );
        }
    }
}
