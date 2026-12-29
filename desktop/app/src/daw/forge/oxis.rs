
use std::collections::HashMap;
use std::sync::{Arc, OnceLock};

use super::drive::{Shape, shape};
use super::os::{Double, Halfband};
use super::patch::{P, knob, labels as menu};

pub const FILTERS: [&str; 3] = ["Diode 18 (303)", "Ladder 24", "Devil Fish"];
pub const SLIDES: [&str; 3] = ["Overlap", "Always", "Off"];
pub const DRIVES: [(&str, Option<Shape>); 6] = [
    ("Off", None),
    ("Tube", Some(Shape::Tube)),
    ("Diode", Some(Shape::Diode)),
    ("Fuzz", Some(Shape::Hard)),
    ("Fold", Some(Shape::SineFold)),
    ("Rat", Some(Shape::Stomp)),
];

pub fn specs() -> Arc<Vec<P>> {
    static S: OnceLock<Arc<Vec<P>>> = OnceLock::new();
    S.get_or_init(|| {
        let mut o = Vec::new();
        let g = "Osc";
        knob(
            &mut o,
            "ox_shape",
            "Saw ↔ Square",
            g,
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(&mut o, "ox_sub", "Sub", g, [0.0, 1.0, 0.0], "", false);
        knob(
            &mut o,
            "ox_tune",
            "Tune",
            g,
            [-12.0, 12.0, 0.0],
            "st",
            false,
        );
        knob(
            &mut o,
            "ox_fine",
            "Fine",
            g,
            [-50.0, 50.0, 0.0],
            "ct",
            false,
        );
        let g = "Filter";
        menu(&mut o, "ox_type", "Type", g, &FILTERS, 0);
        knob(
            &mut o,
            "ox_cut",
            "Cutoff",
            g,
            [40.0, 12_000.0, 520.0],
            "Hz",
            true,
        );
        knob(
            &mut o,
            "ox_res",
            "Resonance",
            g,
            [0.0, 1.0, 0.65],
            "",
            false,
        );
        knob(&mut o, "ox_env", "Env Mod", g, [0.0, 1.0, 0.55], "", false);
        knob(&mut o, "ox_decay", "Decay", g, [0.05, 3.0, 0.35], "s", true);
        knob(
            &mut o,
            "ox_track",
            "Key Track",
            g,
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        let g = "Accent";
        knob(&mut o, "ox_accent", "Accent", g, [0.0, 1.0, 0.6], "", false);
        knob(
            &mut o,
            "ox_acc_vel",
            "Threshold",
            g,
            [1.0, 127.0, 100.0],
            "vel",
            false,
        );
        knob(
            &mut o,
            "ox_bark",
            "Acid Bite",
            g,
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(&mut o, "ox_sweep", "Sweep", g, [0.0, 1.0, 0.5], "", false);
        let g = "Amp";
        knob(
            &mut o,
            "ox_attack",
            "Attack",
            g,
            [0.0005, 0.05, 0.003],
            "s",
            true,
        );
        knob(
            &mut o,
            "ox_amp_decay",
            "Decay",
            g,
            [0.1, 8.0, 2.5],
            "s",
            true,
        );
        knob(
            &mut o,
            "ox_release",
            "Release",
            g,
            [0.003, 1.0, 0.012],
            "s",
            true,
        );
        let g = "Slide";
        knob(&mut o, "ox_slide", "Time", g, [0.01, 0.5, 0.06], "s", true);
        menu(&mut o, "ox_slide_mode", "Mode", g, &SLIDES, 0);
        let g = "Drive";
        menu(
            &mut o,
            "ox_drive_type",
            "Type",
            g,
            &DRIVES.iter().map(|(n, _)| *n).collect::<Vec<_>>(),
            0,
        );
        knob(&mut o, "ox_drive", "Drive", g, [0.0, 1.0, 0.0], "", false);
        knob(&mut o, "ox_tone", "Tone", g, [0.0, 1.0, 0.75], "", false);
        knob(&mut o, "ox_vol", "Volume", g, [0.0, 1.5, 0.8], "", false);
        Arc::new(o)
    })
    .clone()
}

#[derive(Clone, Copy, Default)]
struct Params {
    bark: f32,
    shape: f32,
    sub: f32,
    tune: f32,
    kind: usize,
    cut: f32,
    res: f32,
    env: f32,
    decay: f32,
    track: f32,
    accent: f32,
    acc_vel: f32,
    sweep: f32,
    attack: f32,
    amp_decay: f32,
    release: f32,
    slide: f32,
    slide_mode: usize,
    drive: Option<Shape>,
    drive_amt: f32,
    tone: f32,
    vol: f32,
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

pub struct Oxis {
    p: Params,
    sr: f32,
    held: Vec<u8>,
    gate: bool,
    on: bool,
    pitch: f32,
    target: f32,
    accented: bool,
    phase: f32,
    sub_flip: bool,
    sq_lp: f32,
    st: [f32; 4],
    fb_hp: f32,
    fb_x: f32,
    meg: f32,
    meg_tc: f32,
    acc_cap: f32,
    amp: f32,
    amp_stage: u8,
    down: Halfband,
    dist: Double,
    tone_lp: f32,
}

impl Oxis {
    pub fn new(sr: u32) -> Self {
        let mut o = Oxis {
            p: Params::default(),
            sr: sr as f32,
            held: Vec::with_capacity(16),
            gate: false,
            on: false,
            pitch: 36.0,
            target: 36.0,
            accented: false,
            phase: 0.0,
            sub_flip: false,
            sq_lp: 0.0,
            st: [0.0; 4],
            fb_hp: 0.0,
            fb_x: 0.0,
            meg: 0.0,
            meg_tc: 0.3,
            acc_cap: 0.0,
            amp: 0.0,
            amp_stage: 0,
            down: Halfband::default(),
            dist: Double::default(),
            tone_lp: 0.0,
        };
        o.set(&HashMap::new());
        o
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
            bark: g("ox_bark").clamp(0.0, 1.0),
            shape: g("ox_shape").clamp(0.0, 1.0),
            sub: g("ox_sub"),
            tune: g("ox_tune") + g("ox_fine") / 100.0,
            kind: i("ox_type").min(FILTERS.len() - 1),
            cut: g("ox_cut").clamp(20.0, 20_000.0),
            res: g("ox_res").clamp(0.0, 1.0),
            env: g("ox_env"),
            decay: g("ox_decay").max(0.01),
            track: g("ox_track"),
            accent: g("ox_accent"),
            acc_vel: g("ox_acc_vel"),
            sweep: g("ox_sweep"),
            attack: g("ox_attack").max(0.0002),
            amp_decay: g("ox_amp_decay").max(0.02),
            release: g("ox_release").max(0.002),
            slide: g("ox_slide").max(0.002),
            slide_mode: i("ox_slide_mode").min(SLIDES.len() - 1),
            drive: DRIVES[i("ox_drive_type").min(DRIVES.len() - 1)].1,
            drive_amt: g("ox_drive"),
            tone: g("ox_tone"),
            vol: g("ox_vol"),
        };
    }

    pub fn note_on(&mut self, key: u8, vel: u8) {
        let slide = match self.p.slide_mode {
            0 => self.gate && !self.held.is_empty(),
            1 => self.on,
            _ => false,
        };
        self.held.retain(|&k| k != key);
        self.held.push(key);
        self.target = key as f32;
        self.accented = vel as f32 >= self.p.acc_vel;
        self.gate = true;
        if slide {
            return;
        }
        self.pitch = self.target;
        self.on = true;
        self.amp_stage = 0;
        self.meg = 1.0;
        self.meg_tc = if self.accented {
            0.2_f32.min(self.p.decay)
        } else {
            self.p.decay
        };
    }

    pub fn note_off(&mut self, key: u8) {
        let was_top = self.held.last() == Some(&key);
        self.held.retain(|&k| k != key);
        if !was_top {
            return;
        }
        match self.held.last() {
            Some(&back) if self.p.slide_mode != 2 => self.target = back as f32,
            _ => {
                self.gate = false;
                self.amp_stage = 2;
            }
        }
    }

    pub fn all_off(&mut self) {
        self.held.clear();
        self.gate = false;
        self.amp_stage = 2;
    }

    pub fn kill(&mut self) {
        self.held.clear();
        self.gate = false;
        self.on = false;
        self.amp = 0.0;
        self.meg = 0.0;
        self.acc_cap = 0.0;
        self.st = [0.0; 4];
        self.fb_hp = 0.0;
        self.fb_x = 0.0;
    }

    #[inline]
    fn tick2(&mut self, hz: f32, cut: f32, sr2: f32) -> f32 {
        let p = self.p;
        let dt = (hz / sr2).min(0.45);
        self.phase += dt;
        if self.phase >= 1.0 {
            self.phase -= 1.0;
            self.sub_flip = !self.sub_flip;
        }
        let t = self.phase;
        let saw = 2.0 * t - 1.0 - blep(t, dt);
        let mut sq = if t < 0.5 { 1.0 } else { -1.0 };
        sq += blep(t, dt);
        sq -= blep((t + 0.5).fract(), dt);
        self.sq_lp += (sq - self.sq_lp) * 0.6;
        let mut x = saw * (1.0 - p.shape) + self.sq_lp * p.shape * 0.85;
        if p.sub > 0.0 {
            x += p.sub * if self.sub_flip { 0.7 } else { -0.7 };
        }
        let g = 1.0 - (-std::f32::consts::TAU * cut / sr2).exp();
        let (k, drive, out_stage) = match p.kind {
            0 => (p.res * 3.9, 1.0, 2),
            1 => (p.res * 4.1, 1.0, 3),
            _ => (p.res * 4.4, 1.8, 3),
        };
        let y4 = self.st[3] + p.bark * self.meg * 0.42 * (self.st[2] - self.st[3]);
        let a = 1.0 - (-std::f32::consts::TAU * 90.0 / sr2).exp();
        self.fb_hp += (y4 - self.fb_hp) * a;
        let fb = y4 - self.fb_hp;
        let inp = x * drive * (1.0 + 0.3 * k) - k * fb;
        let s0 = sat(inp);
        self.st[0] += g * (s0 - sat(self.st[0]));
        self.st[1] += g * (sat(self.st[0]) - sat(self.st[1]));
        self.st[2] += g * (sat(self.st[1]) - sat(self.st[2]));
        self.st[3] += g * (sat(self.st[2]) - sat(self.st[3]));
        self.st[out_stage] / drive.sqrt()
    }

    pub fn render(&mut self, left: &mut [f32], right: &mut [f32]) {
        if !self.on {
            return;
        }
        let p = self.p;
        let sr = self.sr;
        let sr2 = sr * 2.0;
        let dt = 1.0 / sr;
        let slide_k = 1.0 - (-dt / (p.slide * 0.45)).exp();
        let meg_k = (-dt / (self.meg_tc * 0.35)).exp();
        let cap_up = 1.0 - (-dt / (0.02 + 0.1 * p.sweep)).exp();
        let cap_down = 1.0 - (-dt / (0.15 + 0.7 * p.sweep)).exp();
        let att_k = 1.0 - (-dt / p.attack).exp();
        let dec_k = (-dt / (p.amp_decay * 0.3)).exp();
        let rel_k = (-dt / (p.release * 0.3)).exp();
        let acc = if self.accented { p.accent } else { 0.0 };
        let tone_hz = 900.0 * 2f32.powf(p.tone * 4.4);
        let tone_k = 1.0 - (-std::f32::consts::TAU * tone_hz / sr).exp();
        for i in 0..left.len() {
            self.pitch += (self.target - self.pitch) * slide_k;
            let hz = 440.0 * 2f32.powf((self.pitch + p.tune - 69.0) / 12.0);
            self.meg *= meg_k;
            let spike = acc * self.meg;
            let a = if spike > self.acc_cap {
                cap_up
            } else {
                cap_down
            };
            self.acc_cap += (spike - self.acc_cap) * a;
            let bark = p.bark * (0.4 + acc) * self.meg * (1.0 - self.meg);
            let oct = bark * 4.8
                + p.env * self.meg * 5.5
                + self.acc_cap * 4.5
                + p.track * (self.pitch - 57.0) / 12.0;
            let cut = (p.cut * 2f32.powf(oct)).clamp(20.0, sr2 * 0.42);
            let y0 = self.tick2(hz, cut, sr2);
            let y1 = self.tick2(hz, cut, sr2);
            let mut y = self.down.down(y0, y1);
            match self.amp_stage {
                0 => {
                    self.amp += (1.0 - self.amp) * att_k;
                    if self.amp > 0.995 {
                        self.amp_stage = 1;
                    }
                }
                1 => self.amp = (self.amp * dec_k).max(0.0),
                _ => self.amp *= rel_k,
            }
            y *= self.amp * (1.0 + 0.9 * acc);
            if let Some(sh) = p.drive {
                let d = p.drive_amt;
                y = self.dist.process(y, |x| shape(sh, x, d) / (1.0 + 2.0 * d));
            }
            self.tone_lp += (y - self.tone_lp) * tone_k;
            let out = self.tone_lp * p.vol;
            left[i] += out;
            right[i] += out;
            if !self.gate && self.amp < 1e-4 {
                self.on = false;
                self.amp = 0.0;
                break;
            }
        }
    }
}

pub fn wave_path(v: &HashMap<String, f32>) -> String {
    use std::fmt::Write as _;
    let sh = v.get("ox_shape").copied().unwrap_or(0.0).clamp(0.0, 1.0);
    let sub = v.get("ox_sub").copied().unwrap_or(0.0);
    let mut out = String::new();
    for i in 0..=160 {
        let t = (i as f32 / 80.0).fract();
        let saw = 2.0 * t - 1.0;
        let sq = if t < 0.5 { 1.0 } else { -1.0 };
        let sb = if i < 80 { 0.7 } else { -0.7 };
        let y = (saw * (1.0 - sh) + sq * sh * 0.85 + sub * sb) / (1.0 + 0.7 * sub);
        let _ = write!(
            out,
            "{} {:.1} {:.1} ",
            if i == 0 { "M" } else { "L" },
            i as f32 * 2.0,
            50.0 - 42.0 * y
        );
    }
    out
}

pub fn amp_path(v: &HashMap<String, f32>) -> String {
    use std::fmt::Write as _;
    let g = |k: &str, d: f32| v.get(k).copied().unwrap_or(d);
    let (att, dec, rel) = (
        g("ox_attack", 0.003).max(0.0002),
        g("ox_amp_decay", 2.5).max(0.02),
        g("ox_release", 0.012).max(0.002),
    );
    let mut out = String::new();
    let mut lvl = 0.0f32;
    let dt = 1.0 / 160.0;
    for i in 0..=160 {
        let t = i as f32 * dt;
        lvl = if t < 0.5 {
            (1.0 - (-t / att).exp()) * (-(t - att).max(0.0) / (dec * 0.3)).exp()
        } else {
            lvl * (-dt / (rel * 0.3)).exp()
        };
        let _ = write!(
            out,
            "{} {:.1} {:.1} ",
            if i == 0 { "M" } else { "L" },
            i as f32 * 2.0,
            94.0 - 86.0 * lvl
        );
    }
    out
}

pub fn response_kind(v: &HashMap<String, f32>) -> f32 {
    use super::filter::Kind;
    let want = if v.get("ox_type").copied().unwrap_or(0.0).round() as i32 == 0 {
        Kind::Acid
    } else {
        Kind::Ladder
    };
    Kind::ALL.iter().position(|(k, _)| *k == want).unwrap_or(0) as f32
}

#[cfg(test)]
mod tests {
    use super::*;

    fn play(
        kv: &[(&str, f32)],
        notes: &[(usize, u8, u8, Option<usize>)],
        total: usize,
    ) -> Vec<f32> {
        let mut o = Oxis::new(48_000);
        o.set(&kv.iter().map(|(k, v)| (k.to_string(), *v)).collect());
        let mut out = vec![0.0f32; total];
        let mut at = 0;
        while at < total {
            let mut n = 64.min(total - at);
            for &(on, _, _, off) in notes {
                for e in [Some(on), off].into_iter().flatten() {
                    if e > at && e < at + n {
                        n = e - at;
                    }
                }
            }
            for &(_, key, _, off) in notes {
                if off == Some(at) {
                    o.note_off(key);
                }
            }
            for &(on, key, vel, _) in notes {
                if on == at {
                    o.note_on(key, vel);
                }
            }
            let mut r = vec![0.0; n];
            o.render(&mut out[at..at + n], &mut r);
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
    fn accent_is_louder_and_brighter() {
        let soft = play(&[], &[(0, 36, 80, Some(9_000))], 6_000);
        let hard = play(&[], &[(0, 36, 127, Some(9_000))], 6_000);
        assert!(
            rms(&hard) > rms(&soft) * 1.3,
            "громкость: {} vs {}",
            rms(&hard),
            rms(&soft)
        );
        assert!(
            bright(&hard[200..3_000]) > bright(&soft[200..3_000]),
            "акцент не открыл фильтр"
        );
    }

    #[test]
    fn repeated_accents_open_the_filter_more() {
        let notes: Vec<_> = (0..4)
            .map(|i| (i * 3_000, 36u8, 127u8, Some(i * 3_000 + 2_000)))
            .collect();
        let x = play(&[("ox_sweep", 0.8)], &notes, 12_000);
        let first = bright(&x[100..1_500]);
        let last = bright(&x[9_100..10_500]);
        assert!(last > first * 1.05, "первый {first}, четвёртый {last}");
    }

    #[test]
    fn overlapping_note_slides_without_retrigger() {
        let slid = play(
            &[("ox_env", 1.0), ("ox_decay", 0.08)],
            &[(0, 36, 90, Some(6_400)), (6_000, 48, 90, Some(12_000))],
            9_000,
        );
        let fresh = play(
            &[("ox_env", 1.0), ("ox_decay", 0.08)],
            &[(0, 36, 90, Some(5_000)), (6_000, 48, 90, Some(12_000))],
            9_000,
        );
        let (a, b) = (bright(&slid[6_200..7_200]), bright(&fresh[6_200..7_200]));
        assert!(
            b > a * 1.2,
            "слайд перезапустил огибающую среза: слайд {a}, новая нота {b}"
        );
    }

    #[test]
    fn one_voice_only() {
        let one = play(&[("ox_res", 0.2)], &[(0, 48, 90, None)], 4_000);
        let two = play(
            &[("ox_res", 0.2)],
            &[(0, 36, 90, None), (0, 48, 90, None)],
            4_000,
        );
        assert!(
            rms(&two[1_000..]) < rms(&one[1_000..]) * 1.4,
            "две ноты звучат вместе"
        );
    }

    #[test]
    fn every_filter_and_drive_is_bounded() {
        for kind in 0..FILTERS.len() {
            for d in 0..DRIVES.len() {
                let x = play(
                    &[
                        ("ox_type", kind as f32),
                        ("ox_res", 1.0),
                        ("ox_drive_type", d as f32),
                        ("ox_drive", 1.0),
                        ("ox_accent", 1.0),
                    ],
                    &[(0, 24, 127, Some(8_000)), (4_000, 60, 127, None)],
                    10_000,
                );
                assert!(
                    x.iter().all(|v| v.is_finite() && v.abs() < 4.0),
                    "фильтр {kind}, дисторшн {d}"
                );
                assert!(rms(&x) > 0.01, "тишина: фильтр {kind}, дисторшн {d}");
            }
        }
    }
}
