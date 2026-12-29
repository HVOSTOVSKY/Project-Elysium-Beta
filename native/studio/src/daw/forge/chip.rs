//! Chip — DAW.
use std::collections::HashMap;
use std::sync::{Arc, OnceLock};

use super::patch::P;

pub const WAVES: [&str; 8] = [
    "Pulse 12.5%",
    "Pulse 25%",
    "Pulse 50%",
    "Pulse 75%",
    "Triangle 4-bit",
    "Noise Long",
    "Noise Short",
    "Wave 4-bit",
];
pub const DUTY_SEQ: [&str; 4] = ["Off", "12.5→25→50", "50→25→12.5", "Cycle"];
pub const GB_WAVES: [&str; 6] = ["Saw", "Sine", "Square-ish", "Organ", "Bass", "Buzzy"];
pub const ENVS: [&str; 5] = ["Hold", "Decay", "Swell", "Pluck", "Echo"];
pub const ARPS: [(&str, &[i32]); 10] = [
    ("Off", &[0]),
    ("Major", &[0, 4, 7]),
    ("Minor", &[0, 3, 7]),
    ("Octave", &[0, 12]),
    ("Power", &[0, 7, 12]),
    ("Dim", &[0, 3, 6]),
    ("Sus4", &[0, 5, 7]),
    ("Maj7", &[0, 4, 7, 11]),
    ("Min7", &[0, 3, 7, 10]),
    ("Up 12+24", &[0, 12, 24]),
];
pub const TICKS: [&str; 5] = ["60 Hz", "50 Hz", "1/16", "1/32", "1/24"];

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
        let g = "Channel";
        menu(&mut o, "ir_wave", "Wave", g, &WAVES, 2);
        menu(&mut o, "ir_duty_seq", "Duty Seq", g, &DUTY_SEQ, 0);
        menu(&mut o, "ir_gb", "GB Wave", g, &GB_WAVES, 0);
        knob(
            &mut o,
            "ir_detune",
            "Detune",
            g,
            -50.0,
            50.0,
            0.0,
            "ct",
            false,
        );
        knob(&mut o, "ir_oct", "Oct", g, -2.0, 2.0, 0.0, "", false);

        menu(
            &mut o,
            "ir_wave2",
            "Layer",
            g,
            &[
                "Off",
                "Pulse 12.5%",
                "Pulse 25%",
                "Pulse 50%",
                "Triangle 4-bit",
                "Noise Short",
            ],
            0,
        );
        knob(
            &mut o,
            "ir_layer_semi",
            "Layer Semi",
            g,
            -24.0,
            24.0,
            12.0,
            "st",
            false,
        );
        knob(
            &mut o,
            "ir_layer_lvl",
            "Layer Level",
            g,
            0.0,
            1.0,
            0.5,
            "",
            false,
        );
        let g = "Envelope";
        menu(&mut o, "ir_env", "Shape", g, &ENVS, 1);
        knob(&mut o, "ir_decay", "Decay", g, 0.02, 4.0, 0.5, "s", true);
        knob(
            &mut o,
            "ir_release",
            "Release",
            g,
            0.0,
            2.0,
            0.05,
            "s",
            false,
        );
        let g = "Arp";
        menu(
            &mut o,
            "ir_arp",
            "Chord",
            g,
            &ARPS.iter().map(|(n, _)| *n).collect::<Vec<_>>(),
            0,
        );
        menu(&mut o, "ir_tick", "Speed", g, &TICKS, 0);
        let g = "Pitch";
        knob(&mut o, "ir_vib", "Vibrato", g, 0.0, 1.0, 0.0, "st", false);
        knob(
            &mut o,
            "ir_vib_rate",
            "Vib Rate",
            g,
            1.0,
            12.0,
            6.0,
            "Hz",
            false,
        );
        knob(
            &mut o,
            "ir_vib_delay",
            "Vib Delay",
            g,
            0.0,
            1.0,
            0.2,
            "s",
            false,
        );
        knob(
            &mut o, "ir_sweep", "Sweep", g, -36.0, 36.0, 0.0, "st", false,
        );
        knob(
            &mut o,
            "ir_sweep_time",
            "Sweep Time",
            g,
            0.01,
            2.0,
            0.15,
            "s",
            true,
        );
        knob(&mut o, "ir_glide", "Glide", g, 0.0, 0.5, 0.0, "s", false);
        menu(&mut o, "ir_mono", "Voice", g, &["Poly", "Mono"], 0);
        let g = "Hardware";
        knob(&mut o, "ir_bits", "Bits", g, 2.0, 16.0, 16.0, "", false);
        knob(&mut o, "ir_rate", "Lo-Fi", g, 0.0, 1.0, 0.0, "", false);
        menu(&mut o, "ir_clean", "Mode", g, &["Clean", "Raw"], 0);
        knob(&mut o, "ir_vol", "Volume", g, 0.0, 1.5, 0.7, "", false);
        Arc::new(o)
    })
    .clone()
}

#[derive(Clone, Copy, Default)]
struct Params {
    wave: usize,
    duty_seq: usize,
    gb: usize,
    detune: f32,
    oct: f32,
    wave2: usize,
    layer_semi: f32,
    layer_lvl: f32,
    env: usize,
    decay: f32,
    release: f32,
    arp: usize,
    tick: usize,
    vib: f32,
    vib_rate: f32,
    vib_delay: f32,
    sweep: f32,
    sweep_time: f32,
    glide: f32,
    mono: bool,
    bits: f32,
    rate: f32,
    clean: bool,
    vol: f32,
}

fn gb_wave(kind: usize, i: usize) -> f32 {
    let x = i as f32 / 32.0;
    let v = match kind {
        0 => x * 15.0,
        1 => 7.5 + 7.5 * (x * std::f32::consts::TAU).sin(),
        2 => {
            if x < 0.5 {
                13.0
            } else {
                2.0
            }
        }
        3 => {
            7.5 + 4.0 * (x * std::f32::consts::TAU).sin()
                + 3.0 * (x * 2.0 * std::f32::consts::TAU).sin()
        }
        4 => 7.5 + 7.0 * (x * std::f32::consts::TAU).sin() * (1.0 - x),
        _ => {
            if (i % 8) < 3 {
                15.0
            } else {
                (i % 5) as f32
            }
        }
    };
    (v.round().clamp(0.0, 15.0) / 7.5) - 1.0
}

fn env_at(env: usize, decay: f32, age: f32) -> f32 {
    match env {
        0 => 1.0,
        1 => (1.0 - age / decay).max(0.0),
        2 => (age / decay).min(1.0),
        3 => {
            if age < decay * 0.2 {
                1.0
            } else {
                0.45
            }
        }
        _ => (1.0 - age / decay).max(0.0) * (0.6 + 0.4 * ((age * 8.0).floor() % 2.0)),
    }
}

pub fn wave_path(v: &HashMap<String, f32>) -> String {
    use std::fmt::Write as _;
    let g = |k: &str| v.get(k).copied().unwrap_or(0.0).round().max(0.0) as usize;
    let (wave, gb) = (g("ir_wave").min(7), g("ir_gb").min(5));
    let duty = [0.125, 0.25, 0.5, 0.75][wave.min(3)];
    let mut lfsr: u16 = 0x2b1;
    let mut out = String::new();
    let mut last = f32::NAN;
    for i in 0..64 {
        let p = (i % 32) as f32 / 32.0;
        let y = match wave {
            0..=3 => {
                if p < duty {
                    1.0
                } else {
                    -1.0
                }
            }
            4 => {
                let step = i % 32;
                (if step < 16 { 15 - step } else { step - 16 }) as f32 / 7.5 - 1.0
            }
            5 | 6 => {
                let tap = if wave == 6 { 6 } else { 1 };
                let bit = (lfsr ^ (lfsr >> tap)) & 1;
                lfsr = (lfsr >> 1) | (bit << 14);
                if lfsr & 1 == 0 { 0.8 } else { -0.8 }
            }
            _ => gb_wave(gb, i % 32),
        };
        let (x0, yy) = (i as f32 * 5.0, 50.0 - 42.0 * y);
        if i == 0 {
            let _ = write!(out, "M 0 {yy:.1} ");
        } else if yy != last {
            let _ = write!(out, "L {x0:.1} {last:.1} L {x0:.1} {yy:.1} ");
        }
        last = yy;
    }
    let _ = write!(out, "L 320 {last:.1}");
    out
}

pub fn env_path(v: &HashMap<String, f32>) -> String {
    use std::fmt::Write as _;
    let env = v.get("ir_env").copied().unwrap_or(1.0).round().max(0.0) as usize;
    let decay = v.get("ir_decay").copied().unwrap_or(0.5).max(0.02);
    let span = (decay * 1.6).max(0.3);
    let mut out = String::new();
    let mut last = f32::NAN;
    for i in 0..=64 {
        let lvl = (env_at(env.min(4), decay, span * i as f32 / 64.0) * 15.0).round() / 15.0;
        let (x, y) = (i as f32 * 5.0, 94.0 - 86.0 * lvl);
        if i == 0 {
            let _ = write!(out, "M 0 {y:.1} ");
        } else if y != last {
            let _ = write!(out, "L {x:.1} {last:.1} L {x:.1} {y:.1} ");
        }
        last = y;
    }
    let _ = write!(out, "L 320 {last:.1}");
    out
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

#[derive(Clone, Copy)]
struct Osc {
    phase: f32,
    lfsr: u16,
    noise_acc: f32,
    noise_out: f32,
}

impl Default for Osc {
    fn default() -> Self {
        Self {
            phase: 0.0,
            lfsr: 1,
            noise_acc: 0.0,
            noise_out: 1.0,
        }
    }
}

impl Osc {
    #[inline]
    fn tick(&mut self, wave: usize, duty: f32, gb: usize, hz: f32, sr: f32, clean: bool) -> f32 {
        let dt = (hz / sr).min(0.49);
        self.phase += dt;
        if self.phase >= 1.0 {
            self.phase -= 1.0;
        }
        let p = self.phase;
        match wave {
            0..=3 => {
                let mut v = if p < duty { 1.0 } else { -1.0 };
                if clean {
                    v += blep(p, dt);
                    v -= blep((p - duty + 1.0).fract(), dt);
                }
                v * 0.6
            }
            4 => {
                let step = (p * 32.0) as i32;
                let lvl = if step < 16 { 15 - step } else { step - 16 };
                (lvl as f32 / 7.5 - 1.0) * 0.8
            }
            5 | 6 => {
                self.noise_acc += hz * 16.0 / sr;
                while self.noise_acc >= 1.0 {
                    self.noise_acc -= 1.0;
                    let tap = if wave == 6 { 6 } else { 1 };
                    let bit = (self.lfsr ^ (self.lfsr >> tap)) & 1;
                    self.lfsr = (self.lfsr >> 1) | (bit << 14);
                    self.noise_out = if self.lfsr & 1 == 0 { 1.0 } else { -1.0 };
                }
                self.noise_out * 0.5
            }
            _ => gb_wave(gb, (p * 32.0) as usize % 32) * 0.7,
        }
    }
}

#[derive(Clone, Copy, Default)]
struct Voice {
    on: bool,
    gate: bool,
    key: u8,
    vel: f32,
    pitch: f32,
    target: f32,
    age: f32,
    since_off: f32,
    level: f32,
    tick_acc: f32,
    tick_n: u32,
    a: Osc,
    b: Osc,
    hold: f32,
    hold_n: f32,
    stamp: u64,
}

pub struct Chip {
    p: Params,
    voices: [Voice; 8],
    sr: f32,
    pub bpm: f32,
    clock: u64,
    last_pitch: Option<f32>,
}

impl Chip {
    pub fn new(sr: u32) -> Self {
        let mut c = Self {
            p: Params::default(),
            voices: [Voice::default(); 8],
            sr: sr as f32,
            bpm: 120.0,
            clock: 0,
            last_pitch: None,
        };
        c.set(&HashMap::new());
        c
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
        self.p = Params {
            wave: i("ir_wave").min(7),
            duty_seq: i("ir_duty_seq").min(3),
            gb: i("ir_gb").min(5),
            detune: g("ir_detune"),
            oct: g("ir_oct").round(),
            wave2: i("ir_wave2").min(5),
            layer_semi: g("ir_layer_semi").round(),
            layer_lvl: g("ir_layer_lvl"),
            env: i("ir_env").min(4),
            decay: g("ir_decay"),
            release: g("ir_release"),
            arp: i("ir_arp").min(ARPS.len() - 1),
            tick: i("ir_tick").min(TICKS.len() - 1),
            vib: g("ir_vib"),
            vib_rate: g("ir_vib_rate"),
            vib_delay: g("ir_vib_delay"),
            sweep: g("ir_sweep"),
            sweep_time: g("ir_sweep_time").max(0.01),
            glide: g("ir_glide"),
            mono: g("ir_mono") >= 0.5,
            bits: g("ir_bits").clamp(2.0, 16.0),
            rate: g("ir_rate"),
            clean: g("ir_clean") < 0.5,
            vol: g("ir_vol"),
        };
    }

    pub fn note_on(&mut self, key: u8, vel: u8) {
        self.clock += 1;
        let idx = if self.p.mono {
            0
        } else {
            (0..8)
                .find(|&i| !self.voices[i].on)
                .unwrap_or_else(|| (0..8).min_by_key(|&i| self.voices[i].stamp).unwrap_or(0))
        };
        let from = if self.p.glide > 0.0 {
            self.last_pitch
        } else {
            None
        };
        let v = &mut self.voices[idx];
        let legato = self.p.mono && v.on && v.gate;
        v.key = key;
        v.vel = vel as f32 / 127.0;
        v.target = key as f32;
        v.pitch = from.unwrap_or(key as f32);
        v.gate = true;
        v.stamp = self.clock;
        if !legato {
            v.on = true;
            v.age = 0.0;
            v.tick_n = 0;
            v.tick_acc = 0.0;
            v.level = if self.p.env == 2 { 0.0 } else { 1.0 };
        }
        self.last_pitch = Some(key as f32);
    }

    pub fn note_off(&mut self, key: u8) {
        for v in self.voices.iter_mut().filter(|v| v.key == key && v.gate) {
            v.gate = false;
            v.since_off = 0.0;
        }
    }

    pub fn all_off(&mut self) {
        for v in self.voices.iter_mut().filter(|v| v.gate) {
            v.gate = false;
            v.since_off = 0.0;
        }
    }

    pub fn kill(&mut self) {
        for v in self.voices.iter_mut() {
            *v = Voice::default();
        }
    }

    pub fn render(&mut self, left: &mut [f32], right: &mut [f32]) {
        let p = self.p;
        let sr = self.sr;
        let dt = 1.0 / sr;
        let tick_hz = match p.tick {
            0 => 60.0,
            1 => 50.0,
            2 => self.bpm / 60.0 * 4.0,
            3 => self.bpm / 60.0 * 8.0,
            _ => self.bpm / 60.0 * 6.0,
        };
        let chord = ARPS[p.arp].1;
        let q = 2f32.powf(p.bits - 1.0);
        for v in self.voices.iter_mut().filter(|v| v.on) {
            for i in 0..left.len() {
                v.age += dt;

                v.tick_acc += tick_hz * dt;
                if v.tick_acc >= 1.0 {
                    v.tick_acc -= 1.0;
                    v.tick_n += 1;
                }

                if p.glide > 0.0005 {
                    v.pitch += (v.target - v.pitch) * (1.0 - (-dt / (p.glide * 0.4)).exp());
                } else {
                    v.pitch = v.target;
                }
                let arp = chord[v.tick_n as usize % chord.len()] as f32;
                let vib = if v.age > p.vib_delay {
                    p.vib * (std::f32::consts::TAU * p.vib_rate * (v.age - p.vib_delay)).sin()
                } else {
                    0.0
                };
                let sweep = p.sweep * (1.0 - v.age / p.sweep_time).max(0.0);
                let note = v.pitch + arp + vib + sweep + p.oct * 12.0 + p.detune / 100.0;
                let hz = 440.0 * 2f32.powf((note - 69.0) / 12.0);
                let duty = match (p.wave, p.duty_seq) {
                    (0..=3, 1) => [0.125, 0.25, 0.5][(v.tick_n as usize).min(2)],
                    (0..=3, 2) => [0.5, 0.25, 0.125][(v.tick_n as usize).min(2)],
                    (0..=3, 3) => [0.125, 0.25, 0.5, 0.75][v.tick_n as usize % 4],
                    (w, _) => [0.125, 0.25, 0.5, 0.75].get(w).copied().unwrap_or(0.5),
                };
                let mut s = v.a.tick(p.wave, duty, p.gb, hz, sr, p.clean);
                if p.wave2 > 0 {
                    let (w2, d2) = match p.wave2 {
                        1 => (0, 0.125),
                        2 => (1, 0.25),
                        3 => (2, 0.5),
                        4 => (4, 0.5),
                        _ => (6, 0.5),
                    };
                    let hz2 = hz * 2f32.powf(p.layer_semi / 12.0);
                    s += p.layer_lvl * v.b.tick(w2, d2, p.gb, hz2, sr, p.clean);
                }

                let target = env_at(p.env, p.decay, v.age);
                let mut lvl = if v.gate {
                    target
                } else {
                    target * (1.0 - v.since_off / p.release.max(0.005)).max(0.0)
                };
                if !v.gate {
                    v.since_off += dt;
                }
                lvl = (lvl * 15.0).round() / 15.0;
                v.level = lvl;
                let mut y = s * lvl * (0.4 + 0.6 * v.vel);

                if p.bits < 15.9 {
                    y = (y * q).round() / q;
                }
                if p.rate > 0.001 {
                    let step = 1.0 + p.rate * 24.0;
                    v.hold_n += 1.0;
                    if v.hold_n >= step {
                        v.hold_n -= step;
                        v.hold = y;
                    }
                    y = v.hold;
                }
                y *= p.vol;
                left[i] += y;
                right[i] += y;
                if !v.gate && lvl <= 0.0 {
                    v.on = false;
                    break;
                }
                if p.env == 1 && lvl <= 0.0 && v.age > p.decay {
                    v.on = false;
                    break;
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_wave_sounds_and_stays_bounded() {
        for w in 0..WAVES.len() {
            let mut c = Chip::new(48000);
            let mut m = HashMap::new();
            m.insert("ir_wave".to_string(), w as f32);
            m.insert("ir_env".to_string(), 0.0);
            c.set(&m);
            c.note_on(60, 110);
            let (mut l, mut r) = (vec![0.0f32; 9600], vec![0.0f32; 9600]);
            c.render(&mut l, &mut r);
            let peak = l.iter().fold(0.0f32, |a, x| a.max(x.abs()));
            assert!(
                peak > 0.05 && peak < 2.0 && l.iter().all(|x| x.is_finite()),
                "{}: {peak}",
                WAVES[w]
            );
        }
    }

    #[test]
    fn arp_steps_the_pitch_on_ticks() {
        let mut c = Chip::new(48000);
        let mut m = HashMap::new();
        m.insert("ir_arp".to_string(), 3.0);
        m.insert("ir_env".to_string(), 0.0);
        m.insert("ir_wave".to_string(), 2.0);
        c.set(&m);
        c.note_on(57, 110);
        let (mut l, mut r) = (vec![0.0f32; 4800], vec![0.0f32; 4800]);
        c.render(&mut l, &mut r);

        let zc = l.windows(2).filter(|w| w[0] <= 0.0 && w[1] > 0.0).count();
        assert!(zc > 26 && zc < 42, "{zc}");
    }
}
