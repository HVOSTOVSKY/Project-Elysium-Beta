
use std::collections::HashMap;
use std::sync::{Arc, OnceLock};

use super::patch::{P, knob, labels as menu};

pub const MODELS: [&str; 5] = ["Pluck", "Bowed", "Blown", "Choir", "Mallet"];
pub const BODIES: [&str; 5] = ["None", "Guitar", "Violin", "Cello", "Harp"];
const VOICES: usize = 12;
const MAX_ENS: usize = 6;
const LINE: usize = 4096;

pub fn specs() -> Arc<Vec<P>> {
    static S: OnceLock<Arc<Vec<P>>> = OnceLock::new();
    S.get_or_init(|| {
        let mut o = Vec::new();
        let g = "Model";
        menu(&mut o, "ly_model", "Model", g, &MODELS, 0);
        menu(&mut o, "ly_body", "Body", g, &BODIES, 1);
        knob(
            &mut o,
            "ly_body_mix",
            "Body Mix",
            g,
            [0.0, 1.0, 0.5],
            "",
            false,
        );
        knob(&mut o, "ly_vol", "Volume", g, [0.0, 1.5, 0.8], "", false);
        let g = "Exciter";
        knob(&mut o, "ly_bridge", "Bridge", g, [0.0, 1.0, 0.0], "", false);
        knob(
            &mut o,
            "ly_bright",
            "Brightness",
            g,
            [0.0, 1.0, 0.6],
            "",
            false,
        );
        knob(
            &mut o,
            "ly_pos",
            "Position",
            g,
            [0.02, 0.5, 0.18],
            "",
            false,
        );
        knob(&mut o, "ly_force", "Force", g, [0.0, 1.0, 0.6], "", false);
        knob(&mut o, "ly_noise", "Breath", g, [0.0, 1.0, 0.15], "", false);
        knob(&mut o, "ly_vowel", "Vowel", g, [0.0, 4.0, 0.0], "", false);
        let g = "Resonator";
        knob(&mut o, "ly_decay", "Decay", g, [0.05, 20.0, 3.0], "s", true);
        knob(&mut o, "ly_damp", "Damping", g, [0.0, 1.0, 0.35], "", false);
        knob(
            &mut o,
            "ly_stiff",
            "Stiffness",
            g,
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        let g = "Ensemble";
        knob(
            &mut o,
            "ly_ens",
            "Players",
            g,
            [1.0, MAX_ENS as f32, 1.0],
            "",
            false,
        );
        knob(&mut o, "ly_det", "Detune", g, [0.0, 30.0, 6.0], "ct", false);
        knob(&mut o, "ly_width", "Width", g, [0.0, 1.0, 0.5], "", false);
        knob(
            &mut o,
            "ly_low",
            "Low Octave",
            g,
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(&mut o, "ly_chorus", "Chorus", g, [0.0, 1.0, 0.0], "", false);
        let g = "Envelope";
        knob(
            &mut o,
            "ly_attack",
            "Attack",
            g,
            [0.001, 4.0, 0.01],
            "s",
            true,
        );
        knob(
            &mut o,
            "ly_release",
            "Release",
            g,
            [0.005, 6.0, 0.3],
            "s",
            true,
        );
        knob(&mut o, "ly_vel", "Velocity", g, [0.0, 1.0, 0.6], "", false);
        knob(&mut o, "ly_vib", "Vibrato", g, [0.0, 1.0, 0.0], "st", false);
        knob(
            &mut o,
            "ly_vib_rate",
            "Vib Rate",
            g,
            [1.0, 9.0, 5.2],
            "Hz",
            false,
        );
        knob(
            &mut o,
            "ly_vib_delay",
            "Vib Delay",
            g,
            [0.0, 2.0, 0.4],
            "s",
            false,
        );
        Arc::new(o)
    })
    .clone()
}

#[derive(Clone, Copy, Default)]
struct Params {
    bridge: f32,
    model: usize,
    body: usize,
    body_mix: f32,
    vol: f32,
    bright: f32,
    pos: f32,
    force: f32,
    noise: f32,
    vowel: f32,
    decay: f32,
    damp: f32,
    stiff: f32,
    ens: usize,
    det: f32,
    width: f32,
    low: f32,
    chorus: f32,
    attack: f32,
    release: f32,
    vel: f32,
    vib: f32,
    vib_rate: f32,
    vib_delay: f32,
}

const VOWELS: [[f32; 3]; 5] = [
    [800.0, 1150.0, 2900.0],
    [500.0, 1700.0, 2500.0],
    [280.0, 2250.0, 2900.0],
    [450.0, 800.0, 2830.0],
    [325.0, 700.0, 2530.0],
];

const BODY: [[(f32, f32, f32); 3]; 5] = [
    [(100.0, 1.0, 0.0), (1000.0, 1.0, 0.0), (3000.0, 1.0, 0.0)],
    [(98.0, 6.0, 1.4), (204.0, 5.0, 1.1), (2400.0, 2.0, 0.5)],
    [(280.0, 8.0, 1.2), (460.0, 6.0, 1.0), (3000.0, 3.0, 0.9)],
    [(110.0, 7.0, 1.4), (220.0, 5.0, 1.0), (1500.0, 2.0, 0.5)],
    [(150.0, 4.0, 1.0), (520.0, 3.0, 0.7), (4500.0, 2.0, 0.4)],
];

#[derive(Clone, Copy, Default)]
struct Bp {
    a: f32,
    b: f32,
}

impl Bp {
    #[inline]
    fn tick(&mut self, x: f32, f: f32, q: f32, sr: f32) -> f32 {
        let g = (std::f32::consts::PI * f.min(sr * 0.45) / sr).tan();
        let k = 1.0 / q;
        let a1 = 1.0 / (1.0 + g * (g + k));
        let v1 = a1 * (self.a * 1.0 + g * (x - self.b));
        let v2 = self.b + g * v1;
        self.a = 2.0 * v1 - self.a;
        self.b = 2.0 * v2 - self.b;
        v1 * k
    }
}

#[derive(Clone)]
struct Player {
    line: Box<[f32]>,
    line2: Box<[f32]>,
    at: usize,
    at2: usize,
    lp: f32,
    ap: f32,
    ph: f32,
    formant: [Bp; 3],
    modes: [Bp; 5],
    exc: usize,
    detune: f32,
    pan: f32,
    noise: u32,
}

impl Player {
    fn new(seed: u32) -> Self {
        Player {
            line: vec![0.0; LINE].into_boxed_slice(),
            line2: vec![0.0; LINE].into_boxed_slice(),
            at: 0,
            at2: 0,
            lp: 0.0,
            ap: 0.0,
            ph: 0.0,
            formant: [Bp::default(); 3],
            modes: [Bp::default(); 5],
            exc: 0,
            detune: 1.0,
            pan: 0.0,
            noise: seed | 1,
        }
    }
    #[inline]
    fn rnd(&mut self) -> f32 {
        self.noise ^= self.noise << 13;
        self.noise ^= self.noise >> 17;
        self.noise ^= self.noise << 5;
        (self.noise as f32 / u32::MAX as f32) * 2.0 - 1.0
    }
    fn reset(&mut self) {
        self.line.fill(0.0);
        self.line2.fill(0.0);
        self.lp = 0.0;
        self.ap = 0.0;
        self.formant = [Bp::default(); 3];
        self.modes = [Bp::default(); 5];
        self.exc = 0;
    }
    #[inline]
    fn read(line: &[f32], at: usize, delay: f32) -> f32 {
        let pos = at as f32 - delay;
        let pos = pos.rem_euclid(LINE as f32);
        let i = (pos as usize) % LINE;
        let f = pos - pos.floor();
        line[i] * (1.0 - f) + line[(i + 1) % LINE] * f
    }
}

#[derive(Clone)]
struct Voice {
    key: u8,
    vel: f32,
    gate: bool,
    on: bool,
    stamp: u64,
    age: f32,
    env: f32,
    rel: bool,
    bridge: [Bp; 2],
    players: Vec<Player>,
}

pub struct Lira {
    p: Params,
    voices: Vec<Voice>,
    sr: f32,
    clock: u64,
    body: [[Bp; 3]; 2],
    chorus: Vec<f32>,
    ch_at: usize,
    ch_ph: f32,
    bus: Vec<f32>,
}

impl Lira {
    pub fn new(sr: u32) -> Self {
        let voices = (0..VOICES)
            .map(|v| Voice {
                key: 0,
                vel: 0.0,
                gate: false,
                on: false,
                stamp: 0,
                age: 0.0,
                env: 0.0,
                rel: false,
                bridge: [Bp::default(); 2],
                players: (0..MAX_ENS + 1)
                    .map(|i| Player::new(0x51ed_270bu32.wrapping_mul((v * 8 + i + 1) as u32)))
                    .collect(),
            })
            .collect();
        let mut l = Lira {
            p: Params::default(),
            voices,
            sr: sr as f32,
            clock: 0,
            body: [[Bp::default(); 3]; 2],
            chorus: vec![0.0; (sr as f32 * 0.03) as usize],
            ch_at: 0,
            ch_ph: 0.0,
            bus: vec![0.0; 2048],
        };
        l.set(&HashMap::new());
        l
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
            bridge: g("ly_bridge").clamp(0.0, 1.0),
            model: i("ly_model").min(MODELS.len() - 1),
            body: i("ly_body").min(BODIES.len() - 1),
            body_mix: g("ly_body_mix"),
            vol: g("ly_vol"),
            bright: g("ly_bright"),
            pos: g("ly_pos").clamp(0.02, 0.5),
            force: g("ly_force"),
            noise: g("ly_noise"),
            vowel: g("ly_vowel").clamp(0.0, 4.0),
            decay: g("ly_decay").max(0.02),
            damp: g("ly_damp"),
            stiff: g("ly_stiff"),
            ens: (g("ly_ens").round().max(1.0) as usize).min(MAX_ENS),
            det: g("ly_det"),
            width: g("ly_width"),
            low: g("ly_low"),
            chorus: g("ly_chorus"),
            attack: g("ly_attack").max(0.0005),
            release: g("ly_release").max(0.002),
            vel: g("ly_vel"),
            vib: g("ly_vib"),
            vib_rate: g("ly_vib_rate"),
            vib_delay: g("ly_vib_delay"),
        };
    }

    pub fn note_on(&mut self, key: u8, vel: u8) {
        self.clock += 1;
        let idx = (0..VOICES)
            .find(|&i| !self.voices[i].on)
            .or_else(|| {
                (0..VOICES)
                    .filter(|&i| !self.voices[i].gate)
                    .min_by_key(|&i| self.voices[i].stamp)
            })
            .unwrap_or_else(|| {
                (0..VOICES)
                    .min_by_key(|&i| self.voices[i].stamp)
                    .unwrap_or(0)
            });
        let p = self.p;
        let v = &mut self.voices[idx];
        v.key = key;
        v.vel = vel as f32 / 127.0;
        v.gate = true;
        v.on = true;
        v.rel = false;
        v.stamp = self.clock;
        v.bridge = [Bp::default(); 2];
        v.age = 0.0;
        v.env = 0.0;
        let n = p.ens;
        for (i, pl) in v.players.iter_mut().enumerate() {
            pl.reset();
            let off = if n > 1 && i < n {
                i as f32 / (n - 1) as f32 * 2.0 - 1.0
            } else {
                0.0
            };
            let jitter = pl.rnd() * 0.25;
            pl.detune = 2f32.powf((off + jitter) * p.det / 1200.0);
            pl.pan = (off * p.width).clamp(-1.0, 1.0);
            pl.exc = ((1.0 - p.bright) * 40.0 + 4.0) as usize;
        }
    }

    pub fn note_off(&mut self, key: u8) {
        for v in self.voices.iter_mut().filter(|v| v.key == key && v.gate) {
            v.gate = false;
            v.rel = true;
        }
    }

    pub fn all_off(&mut self) {
        for v in &mut self.voices {
            v.gate = false;
            v.rel = true;
        }
    }

    pub fn kill(&mut self) {
        for v in &mut self.voices {
            v.on = false;
            v.gate = false;
            for pl in &mut v.players {
                pl.reset();
            }
        }
    }

    pub fn render(&mut self, left: &mut [f32], right: &mut [f32]) {
        let p = self.p;
        let sr = self.sr;
        let dt = 1.0 / sr;
        let att_k = 1.0 - (-dt / (p.attack * 0.3)).exp();
        let rel_k = (-dt / (p.release * 0.3)).exp();
        let n = left.len();
        if self.bus.len() < 2 * n {
            self.bus.resize(2 * n, 0.0);
        }
        let (bl, br) = self.bus.split_at_mut(n);
        bl.fill(0.0);
        br[..n].fill(0.0);
        for v in self.voices.iter_mut().filter(|v| v.on) {
            let vel_k = 1.0 - p.vel * (1.0 - v.vel);
            for i in 0..n {
                v.age += dt;
                let sustained = matches!(p.model, 1..=3);
                if v.rel {
                    v.env *= rel_k;
                } else if sustained || v.age < 0.002 {
                    v.env += (1.0 - v.env) * att_k;
                } else {
                    v.env = 1.0;
                }
                let vib = if v.age > p.vib_delay {
                    p.vib * (std::f32::consts::TAU * p.vib_rate * (v.age - p.vib_delay)).sin()
                } else {
                    0.0
                };
                let base = 440.0 * 2f32.powf((v.key as f32 - 69.0 + vib) / 12.0);
                let mut sl = 0.0;
                let mut sr_ = 0.0;
                let count = p.ens + usize::from(p.low > 0.0);
                for k in 0..count {
                    let low = k == p.ens;
                    let pl = &mut v.players[k];
                    let f = base * pl.detune * if low { 0.5 } else { 1.0 };
                    let y = match p.model {
                        0 if p.bridge > 0.0 => {
                            let string = pluck(pl, &p, f, sr, v.gate);
                            pl.ph = (pl.ph + f / sr).fract();
                            let phase = std::f32::consts::TAU * pl.ph;
                            let ring = (-4.8 * v.age / p.decay.max(0.05)).exp();
                            let mut body = phase.sin();
                            if 2.0 * f < sr * 0.45 {
                                body += (2.0 * phase).sin() * ring * (0.5 - p.pos);
                            }
                            string * (1.0 - 0.63 * p.bridge) + body * p.bridge * ring * 0.69
                        }
                        0 => pluck(pl, &p, f, sr, v.gate),
                        1 => bowed(pl, &p, f, sr, v.gate || !v.rel, vel_k),
                        2 => blown(pl, &p, f, sr, vel_k),
                        3 => choir(pl, &p, f, sr),
                        _ => mallet(pl, &p, f, sr),
                    } * if low { p.low } else { 1.0 };
                    let a = (pl.pan + 1.0) * std::f32::consts::FRAC_PI_4;
                    sl += y * a.cos();
                    sr_ += y * a.sin();
                }
                if p.bridge > 0.0 {
                    let mid = (sl + sr_) * 0.5;
                    let a = v.bridge[0].tick(mid, (base * 2.01).min(sr * 0.4), 15.0, sr);
                    let b = v.bridge[1].tick(mid, (base * 3.005).min(sr * 0.4), 24.0, sr);
                    sl += p.bridge * (a + 0.48 * b);
                    sr_ += p.bridge * (0.68 * a + b);
                }
                let g = v.env * vel_k * p.vol / (count as f32).sqrt();
                bl[i] += sl * g;
                br[i] += sr_ * g;
            }
            if v.rel && v.env < 1e-4 {
                v.on = false;
            }
            if !v.rel && matches!(p.model, 0 | 4) && v.age > p.decay * 2.5 {
                v.on = false;
            }
        }
        let body = BODY[p.body];
        for i in 0..n {
            let (mut l, mut r) = (bl[i], br[i]);
            if p.body > 0 && p.body_mix > 0.0 {
                let mut bl_ = 0.0;
                let mut br_ = 0.0;
                for (j, &(f, q, gain)) in body.iter().enumerate() {
                    bl_ += self.body[0][j].tick(l, f, q, sr) * gain;
                    br_ += self.body[1][j].tick(r, f, q, sr) * gain;
                }
                l += bl_ * p.body_mix;
                r += br_ * p.body_mix;
            }
            if p.chorus > 0.0 {
                let len = self.chorus.len();
                self.chorus[self.ch_at] = 0.5 * (l + r);
                self.ch_ph = (self.ch_ph + 0.7 / sr).fract();
                let tri = 1.0 - 4.0 * (self.ch_ph - 0.5).abs();
                let tap = |d_ms: f32, buf: &[f32], at: usize| {
                    let pos = (at as f32 - d_ms * sr / 1000.0).rem_euclid(len as f32);
                    let i = (pos as usize) % len;
                    let f = pos - pos.floor();
                    buf[i] * (1.0 - f) + buf[(i + 1) % len] * f
                };
                let cl = tap(8.0 + 4.0 * tri, &self.chorus, self.ch_at);
                let cr = tap(8.0 - 4.0 * tri, &self.chorus, self.ch_at);
                self.ch_at = (self.ch_at + 1) % len;
                l += cl * p.chorus * 0.7;
                r += cr * p.chorus * 0.7;
            }
            left[i] += l;
            right[i] += r;
        }
    }
}

#[inline]
fn loss(f: f32, decay: f32) -> f32 {
    10f32.powf(-3.0 / (f.max(1.0) * decay))
}

fn pluck(pl: &mut Player, p: &Params, f: f32, sr: f32, gate: bool) -> f32 {
    let period = (sr / f).clamp(2.0, (LINE - 4) as f32);
    let mut x = 0.0;
    if pl.exc > 0 {
        pl.exc -= 1;
        let nz = pl.rnd();
        pl.ap += (nz - pl.ap) * (0.2 + 0.8 * p.bright);
        x = pl.ap * (0.5 + p.force);
    }
    let fb = Player::read(&pl.line, pl.at, period);
    let g = loss(f, if gate { p.decay } else { p.decay.min(0.3) });
    let damp = 0.05 + 0.9 * p.damp * p.damp;
    pl.lp += (fb - pl.lp) * (1.0 - damp);
    let pos_d = (period * p.pos).max(1.0);
    let comb = x - Player::read(&pl.line2, pl.at2, pos_d) * 0.9;
    pl.line2[pl.at2] = x;
    pl.at2 = (pl.at2 + 1) % LINE;
    let y = comb + pl.lp * g;
    pl.line[pl.at] = y;
    pl.at = (pl.at + 1) % LINE;
    y * 5.6
}

fn bowed(pl: &mut Player, p: &Params, f: f32, sr: f32, bowing: bool, vel_k: f32) -> f32 {
    let period = (sr / f).clamp(4.0, (LINE - 4) as f32);
    let neck_d = (period * (1.0 - p.pos)).max(1.0);
    let bridge_d = (period * p.pos).max(1.0);
    let neck = Player::read(&pl.line, pl.at, neck_d);
    let bridge = Player::read(&pl.line2, pl.at2, bridge_d);
    let damp = 0.1 + 0.8 * (1.0 - p.bright);
    pl.lp += (bridge - pl.lp) * (1.0 - damp);
    let bridge_ref = -pl.lp * 0.995;
    let neck_ref = -neck * loss(f, p.decay.max(0.5)).max(0.95);
    let string_v = bridge_ref + neck_ref;
    let bow_v = if bowing {
        0.03 + 0.17 * p.force * vel_k
    } else {
        0.0
    };
    let dv = bow_v - string_v;
    let slope = 5.0 - 4.0 * p.force;
    let t = ((dv + 0.001) * slope).abs() + 0.75;
    let fric = (t.powi(-4)).min(1.0);
    let out = dv * fric;
    pl.line[pl.at] = bridge_ref + out;
    pl.at = (pl.at + 1) % LINE;
    pl.line2[pl.at2] = neck_ref + out;
    pl.at2 = (pl.at2 + 1) % LINE;
    (pl.lp + pl.rnd() * p.noise * 0.01) * 0.75
}

fn blown(pl: &mut Player, p: &Params, f: f32, sr: f32, vel_k: f32) -> f32 {
    let bore = (sr / f).clamp(4.0, (LINE - 4) as f32);
    let jet_d = (bore * (0.32 + 0.3 * p.pos)).max(1.0);
    let breath = (0.6 + 0.35 * p.force) * vel_k + p.noise * 0.12 * pl.rnd();
    let bore_out = Player::read(&pl.line, pl.at, bore);
    pl.lp += (bore_out - pl.lp) * (0.3 + 0.6 * p.bright);
    let refl = -pl.lp * 0.95;
    let jet_in = breath - refl * 0.5;
    pl.line2[pl.at2] = jet_in;
    let jet = Player::read(&pl.line2, (pl.at2 + 1) % LINE, jet_d);
    pl.at2 = (pl.at2 + 1) % LINE;
    let j = jet.clamp(-1.0, 1.0);
    let y = j - j * j * j + refl * 0.5;
    pl.line[pl.at] = y;
    pl.at = (pl.at + 1) % LINE;
    if p.bridge > 0.0 {
        pl.ph = (pl.ph + f / sr).fract();
        let phase = std::f32::consts::TAU * pl.ph;
        let air = pl.formant[0].tick(pl.lp, f, 9.0, sr);
        let mut tone = phase.sin();
        if 2.0 * f < sr * 0.45 {
            tone += (phase * 2.0).sin() * p.bright * (0.12 + 0.3 * p.force);
        }
        if 3.0 * f < sr * 0.45 {
            tone += (phase * 3.0).sin() * (0.32 - 0.55 * p.pos);
        }
        return pl.lp * (0.17 * (1.0 - p.bridge)) + p.bridge * (air + tone * vel_k * 0.36);
    }
    pl.lp * 0.17
}

fn choir(pl: &mut Player, p: &Params, f: f32, sr: f32) -> f32 {
    pl.ph = (pl.ph + f / sr).fract();
    let t = pl.ph;
    let glottal = if t < 0.6 {
        (t / 0.6 * std::f32::consts::PI).sin()
    } else {
        0.0
    } - 0.38;
    let src = glottal * (1.0 - p.noise * 0.5) + pl.rnd() * p.noise * 0.3;
    let vi = p.vowel.clamp(0.0, 3.999);
    let (a, fr) = (vi as usize, vi.fract());
    let mut y = 0.0;
    for k in 0..3 {
        let fk = VOWELS[a][k] * (1.0 - fr) + VOWELS[a + 1][k] * fr;
        let q = 6.0 + 4.0 * k as f32 + 6.0 * p.bright;
        let gain = [1.0, 0.6, 0.3][k];
        y += pl.formant[k].tick(src, fk, q, sr) * gain;
    }
    y * 2.15
}

fn mallet(pl: &mut Player, p: &Params, f: f32, sr: f32) -> f32 {
    const FREE: [f32; 5] = [1.0, 2.756, 5.404, 8.933, 13.34];
    const TUNED: [f32; 5] = [1.0, 4.0, 10.0, 3.0, 6.0];
    let mut x = 0.0;
    if pl.exc > 0 {
        pl.exc -= 1;
        x = (1.0 + p.force) * if pl.exc.is_multiple_of(2) { 1.0 } else { -0.6 };
    }
    let mut y = 0.0;
    for k in 0..5 {
        let ratio = FREE[k] * (1.0 - p.stiff) + TUNED[k] * p.stiff;
        let fk = f * ratio;
        if fk > sr * 0.45 {
            continue;
        }
        let q = (std::f32::consts::PI * fk * p.decay / (1.0 + k as f32 * (1.0 + 4.0 * p.damp)))
            .clamp(2.0, 20_000.0);
        let gain = p.bright.powf(k as f32 * 0.7) / (1.0 + k as f32);
        y += pl.modes[k].tick(x, fk, q, sr) * q * gain;
    }
    y * 1.4
}

pub fn model_path(v: &HashMap<String, f32>) -> String {
    use std::fmt::Write as _;
    let model =
        (v.get("ly_model").copied().unwrap_or(0.0).round().max(0.0) as usize).min(MODELS.len() - 1);
    let pos = v.get("ly_pos").copied().unwrap_or(0.18);
    let mut out = String::new();
    match model {
        0 | 1 => {
            let _ = write!(
                out,
                "M 10 50 L 310 50 M {x:.0} 30 L {x:.0} 70",
                x = 10.0 + 300.0 * pos
            );
            for i in 0..=60 {
                let t = i as f32 / 60.0;
                let shape = if t < pos {
                    t / pos
                } else {
                    (1.0 - t) / (1.0 - pos)
                };
                let _ = write!(
                    out,
                    " {} {:.0} {:.1}",
                    if i == 0 { "M" } else { "L" },
                    10.0 + 300.0 * t,
                    50.0 - 30.0 * shape
                );
            }
        }
        2 => {
            let _ = write!(
                out,
                "M 20 35 L 300 35 L 300 65 L 20 65 Z M {x:.0} 35 L {x:.0} 22",
                x = 20.0 + 280.0 * pos
            );
        }
        3 => {
            let vi = v.get("ly_vowel").copied().unwrap_or(0.0).clamp(0.0, 3.999);
            let (a, fr) = (vi as usize, vi.fract());
            let _ = write!(out, "M 0 95");
            for i in 0..=160 {
                let hz = 100.0 * 2f32.powf(i as f32 / 160.0 * 5.3);
                let mut y = 0.0;
                for k in 0..3 {
                    let fk = VOWELS[a][k] * (1.0 - fr) + VOWELS[a + 1][k] * fr;
                    let d = (hz / fk).log2() * 5.0;
                    y += [1.0, 0.6, 0.3][k] / (1.0 + d * d);
                }
                let _ = write!(
                    out,
                    " L {:.0} {:.1}",
                    i as f32 * 2.0,
                    95.0 - 80.0 * y.min(1.1)
                );
            }
        }
        _ => {
            let _ = write!(
                out,
                "M 30 45 L 290 45 L 290 60 L 30 60 Z M 90 60 L 90 75 M 230 60 L 230 75"
            );
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn play(kv: &[(&str, f32)], key: u8, total: usize, off: Option<usize>) -> (Vec<f32>, Vec<f32>) {
        let mut l = Lira::new(48_000);
        l.set(&kv.iter().map(|(k, v)| (k.to_string(), *v)).collect());
        l.note_on(key, 100);
        let (mut a, mut b) = (vec![0.0f32; total], vec![0.0f32; total]);
        let mut at = 0;
        while at < total {
            if off.is_some_and(|o| o >= at && o < at + 256) {
                l.note_off(key);
            }
            let n = 256.min(total - at);
            l.render(&mut a[at..at + n], &mut b[at..at + n]);
            at += n;
        }
        (a, b)
    }

    fn rms(x: &[f32]) -> f32 {
        (x.iter().map(|v| v * v).sum::<f32>() / x.len().max(1) as f32).sqrt()
    }

    fn pitch(x: &[f32], sr: f32) -> f32 {
        let c = x.windows(2).filter(|w| w[0] <= 0.0 && w[1] > 0.0).count();
        c as f32 * sr / x.len() as f32
    }

    #[test]
    fn every_model_sounds_and_is_bounded() {
        for m in 0..MODELS.len() {
            for body in [0.0, 3.0] {
                let (l, r) = play(
                    &[
                        ("ly_model", m as f32),
                        ("ly_body", body),
                        ("ly_ens", 4.0),
                        ("ly_low", 1.0),
                        ("ly_chorus", 1.0),
                    ],
                    57,
                    24_000,
                    Some(16_000),
                );
                assert!(
                    l.iter().chain(&r).all(|v| v.is_finite() && v.abs() < 4.0),
                    "модель {m}, корпус {body}"
                );
                assert!(
                    rms(&l[2_000..12_000]) > 0.005,
                    "модель {m} молчит: {}",
                    rms(&l[2_000..12_000])
                );
            }
        }
    }

    #[test]
    fn pluck_has_the_right_pitch_and_decays() {
        let (l, _) = play(
            &[("ly_model", 0.0), ("ly_body", 0.0), ("ly_decay", 1.0)],
            57,
            48_000,
            None,
        );
        let hz = pitch(&l[2_000..14_000], 48_000.0);
        assert!((hz - 220.0).abs() < 15.0, "ля малой октавы: {hz} Гц");
        assert!(
            rms(&l[38_000..]) < rms(&l[1_000..9_000]) * 0.2,
            "струна не затухает"
        );
    }

    #[test]
    fn bridge_flute_has_a_pitched_fundamental() {
        let (l, _) = play(
            &[("ly_model", 2.0), ("ly_bridge", 0.5), ("ly_body", 0.0)],
            57,
            24000,
            None,
        );
        let projection = l[12000..]
            .iter()
            .enumerate()
            .map(|(i, x)| x * (i as f32 * std::f32::consts::TAU * 220.0 / 48000.0).sin())
            .sum::<f32>()
            / 12000.0;
        assert!(projection.abs() > 0.01, "основной тон: {projection}");
    }

    #[test]
    fn bowed_and_blown_sustain_while_held() {
        for m in [1.0, 2.0] {
            let (l, _) = play(&[("ly_model", m), ("ly_body", 0.0)], 60, 48_000, None);
            let (early, late) = (rms(&l[8_000..16_000]), rms(&l[38_000..46_000]));
            assert!(
                late > early * 0.5,
                "модель {m} не держит звук: {early} → {late}"
            );
        }
    }

    #[test]
    fn vowel_changes_the_choir() {
        let (a, _) = play(
            &[("ly_model", 3.0), ("ly_vowel", 0.0), ("ly_body", 0.0)],
            57,
            9_600,
            None,
        );
        let (i, _) = play(
            &[("ly_model", 3.0), ("ly_vowel", 2.0), ("ly_body", 0.0)],
            57,
            9_600,
            None,
        );
        assert_ne!(a, i);
    }

    #[test]
    fn ensemble_spreads_the_stereo() {
        let (l, r) = play(
            &[
                ("ly_model", 3.0),
                ("ly_ens", 5.0),
                ("ly_width", 1.0),
                ("ly_body", 0.0),
            ],
            57,
            9_600,
            None,
        );
        let diff: f32 = l.iter().zip(&r).map(|(a, b)| (a - b).abs()).sum();
        assert!(diff > 1.0, "ансамбль не разводит стерео");
    }

    #[test]
    fn low_octave_adds_low_end() {
        let (thin, _) = play(
            &[("ly_model", 3.0), ("ly_low", 0.0), ("ly_body", 0.0)],
            57,
            9_600,
            None,
        );
        let (deep, _) = play(
            &[("ly_model", 3.0), ("ly_low", 1.0), ("ly_body", 0.0)],
            57,
            9_600,
            None,
        );
        assert_ne!(thin, deep);
    }
}
