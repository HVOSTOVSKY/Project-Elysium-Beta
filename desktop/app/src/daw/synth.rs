
use std::collections::HashMap;
use std::f32::consts::TAU;
use std::sync::{Arc, Mutex};

use serde_json::Value;

const N: usize = 2048;
const FRAMES: usize = 16;
const MIPS: usize = 10;
const BASE_HZ: f32 = 20.0;

#[derive(Clone, Debug)]
pub struct Osc {
    pub on: bool,
    pub table: String,
    pub pos: f32,
    pub oct: f32,
    pub semi: f32,
    pub fine: f32,
    pub level: f32,
    pub unison: usize,
    pub detune: f32,
    pub spread: f32,
}

#[derive(Clone, Copy, Debug)]
pub struct Adsr {
    pub a: f32,
    pub d: f32,
    pub s: f32,
    pub r: f32,
}

#[derive(Clone, Debug)]
pub struct Lfo {
    pub shape: String,
    pub rate: f32,
    pub depth: f32,
    pub target: String,
}

#[derive(Clone, Debug)]
pub struct Patch {
    pub osc: [Osc; 2],
    pub sub_on: bool,
    pub sub_square: bool,
    pub sub_level: f32,
    pub noise: f32,
    pub filter_on: bool,
    pub ftype: u8,
    pub cutoff: f32,
    pub res: f32,
    pub fdrive: f32,
    pub fenv_amt: f32,
    pub key: f32,
    pub fenv: Adsr,
    pub amp: Adsr,
    pub lfo: [Lfo; 2],
    pub volume: f32,
    pub sig: String,
}

fn f(v: &Value, k: &str, d: f32, lo: f32, hi: f32) -> f32 {
    v[k].as_f64().map(|x| x as f32).unwrap_or(d).clamp(lo, hi)
}

impl Patch {
    pub fn from_json(p: &Value) -> Patch {
        let osc = |k: &str, on: bool, level: f32| {
            let o = &p[k];
            Osc {
                on: o["on"].as_bool().unwrap_or(on),
                table: o["table"].as_str().unwrap_or("basic").to_string(),
                pos: f(o, "pos", 0.66, 0.0, 1.0),
                oct: f(o, "oct", 0.0, -3.0, 3.0),
                semi: f(o, "semi", 0.0, -12.0, 12.0),
                fine: f(o, "fine", 0.0, -1.0, 1.0),
                level: f(o, "level", level, 0.0, 1.0),
                unison: f(o, "unison", 1.0, 1.0, 8.0) as usize,
                detune: f(o, "detune", 0.15, 0.0, 1.0),
                spread: f(o, "spread", 0.6, 0.0, 1.0),
            }
        };
        let env = |k: &str, a: f32, d: f32, s: f32, r: f32| {
            let e = &p[k];
            Adsr {
                a: f(e, "a", a, 0.001, 8.0),
                d: f(e, "d", d, 0.001, 8.0),
                s: f(e, "s", s, 0.0, 1.0),
                r: f(e, "r", r, 0.001, 10.0),
            }
        };
        let lfo = |k: &str, shape: &str, rate: f32, target: &str| {
            let l = &p[k];
            Lfo {
                shape: l["shape"].as_str().unwrap_or(shape).to_string(),
                rate: f(l, "rate", rate, 0.01, 30.0),
                depth: f(l, "depth", 0.0, 0.0, 1.0),
                target: l["target"].as_str().unwrap_or(target).to_string(),
            }
        };
        let fl = &p["filter"];
        Patch {
            osc: [osc("osc1", true, 0.8), osc("osc2", false, 0.5)],
            sub_on: p["sub"]["on"].as_bool().unwrap_or(false),
            sub_square: p["sub"]["shape"].as_str() == Some("square"),
            sub_level: f(&p["sub"], "level", 0.5, 0.0, 1.0),
            noise: f(&p["noise"], "level", 0.0, 0.0, 1.0),
            filter_on: fl["on"].as_bool().unwrap_or(true),
            ftype: match fl["type"].as_str().unwrap_or("lp") {
                "hp" => 1,
                "bp" => 2,
                "notch" => 3,
                _ => 0,
            },
            cutoff: f(fl, "cutoff", 8000.0, 20.0, 20000.0),
            res: f(fl, "res", 0.15, 0.0, 0.95),
            fdrive: f(fl, "drive", 0.0, 0.0, 1.0),
            fenv_amt: f(fl, "env", 0.0, -1.0, 1.0),
            key: f(fl, "key", 0.3, 0.0, 1.0),
            fenv: env("fenv", 0.005, 0.3, 0.0, 0.3),
            amp: env("amp", 0.005, 0.2, 0.8, 0.25),
            lfo: [
                lfo("lfo1", "sine", 4.0, "cutoff"),
                lfo("lfo2", "triangle", 0.3, "pitch"),
            ],
            volume: f(p, "volume", 0.8, 0.0, 1.0),
            sig: p.to_string(),
        }
    }
}

pub struct Table {
    frames: Vec<Vec<Vec<f32>>>,
}

static TABLES: Mutex<Option<HashMap<String, Arc<Table>>>> = Mutex::new(None);

fn time_frame(bank: &str, t: f32) -> Option<Vec<f32>> {
    let x = |n: usize| n as f32 / N as f32;
    let mk = |g: &dyn Fn(f32) -> f32| Some((0..N).map(|n| g(x(n))).collect());
    match bank {
        "basic" => mk(&|x| {
            let sine = (TAU * x).sin();
            let tri = 1.0 - 4.0 * (((x + 0.25) % 1.0) - 0.5).abs();
            let saw = 2.0 * ((x + 0.5) % 1.0) - 1.0;
            let sq = if x < 0.5 { 1.0 } else { -1.0 };
            let shapes = [sine, tri, saw, sq];
            let pos = t * 3.0;
            let i = (pos as usize).min(2);
            let u = pos - i as f32;
            shapes[i] * (1.0 - u) + shapes[i + 1] * u
        }),
        "pwm" => mk(&|x| if x < 0.5 - 0.46 * t { 1.0 } else { -1.0 }),
        "sync" => mk(&|x| 2.0 * ((x * (1.0 + 5.0 * t)) % 1.0) - 1.0),
        "fm" => mk(&|x| (TAU * x + 6.0 * t.powf(1.3) * (TAU * x).sin()).sin()),
        "fold" => mk(&|x| {
            let s = (1.0 + 7.0 * t) * (TAU * x).sin();
            (((s - 1.0).rem_euclid(4.0)) - 2.0).abs() - 1.0
        }),
        _ => None,
    }
}

fn spectrum(bank: &str, t: f32, count: usize) -> Vec<f32> {
    (1..=count)
        .map(|k| {
            let kf = k as f32;
            match bank {
                "harmonic" => (1.0 / kf.powf(0.7)) * (1.0 + t * 40.0 - kf + 1.0).clamp(0.0, 1.0),
                "formant" => {
                    let vowels = [
                        (800.0, 1150.0),
                        (500.0, 1700.0),
                        (300.0, 2300.0),
                        (450.0, 800.0),
                        (325.0, 700.0),
                    ];
                    let pos = t * 4.0;
                    let i = (pos as usize).min(3);
                    let u = pos - i as f32;
                    let f1 = vowels[i].0 * (1.0 - u) + vowels[i + 1].0 * u;
                    let f2 = vowels[i].1 * (1.0 - u) + vowels[i + 1].1 * u;
                    let hz = 110.0 * kf;
                    (-((hz - f1) / 130.0).powi(2)).exp()
                        + 0.6 * (-((hz - f2) / 190.0).powi(2)).exp()
                        + 0.04 / kf
                }
                "metal" => {
                    let strong = [1, 3, 5, 9, 13, 21, 34, 55, 89].contains(&k);
                    let bright = [9, 13, 21, 34, 55, 89].contains(&k);
                    (1.0 / kf)
                        * if strong { 1.0 } else { 0.15 * t }
                        * (1.0 + if bright { t } else { 0.0 })
                }
                _ => (1.0 / kf) * (1.0 + t * 0.5 * (kf % 2.0)),
            }
        })
        .collect()
}

fn harmonics_for(mip: usize) -> usize {
    let top = BASE_HZ * 2f32.powi(mip as i32 + 1);
    ((20_000.0 / top) as usize).clamp(1, N / 2 - 1)
}

fn build_table(bank: &str) -> Table {
    build_table_frames(bank, FRAMES, MIPS, harmonics_for)
}

fn build_table_frames(
    bank: &str,
    frames: usize,
    mips: usize,
    harmonics: impl Fn(usize) -> usize,
) -> Table {
    let sin: Vec<f32> = (0..N).map(|n| (TAU * n as f32 / N as f32).sin()).collect();
    let cos: Vec<f32> = (0..N).map(|n| (TAU * n as f32 / N as f32).cos()).collect();
    let kmax = harmonics(0);
    let frames = (0..frames)
        .map(|fi| {
            let t = fi as f32 / (frames - 1) as f32;
            let coef: Vec<(f32, f32)> = match time_frame(bank, t) {
                Some(w) => {
                    let mean = w.iter().sum::<f32>() / N as f32;
                    (1..=kmax)
                        .map(|k| {
                            let (mut a, mut b) = (0.0f32, 0.0f32);
                            for (n, &x) in w.iter().enumerate() {
                                let i = (k * n) % N;
                                a += (x - mean) * cos[i];
                                b += (x - mean) * sin[i];
                            }
                            (a * 2.0 / N as f32, b * 2.0 / N as f32)
                        })
                        .collect()
                }
                None => spectrum(bank, t, kmax)
                    .into_iter()
                    .map(|a| (0.0, a))
                    .collect(),
            };
            let mut mips: Vec<Vec<f32>> = (0..mips)
                .map(|m| {
                    let h = harmonics(m).min(kmax);
                    (0..N)
                        .map(|n| {
                            let mut s = 0.0;
                            for k in 1..=h {
                                let (a, b) = coef[k - 1];
                                let i = (k * n) % N;
                                s += a * cos[i] + b * sin[i];
                            }
                            s
                        })
                        .collect()
                })
                .collect();
            let peak = mips[0].iter().fold(0.0f32, |m, x| m.max(x.abs())).max(1e-6);
            for w in &mut mips {
                for x in w.iter_mut() {
                    *x /= peak;
                }
            }
            mips
        })
        .collect();
    Table { frames }
}

pub(super) fn sirin_samples() -> Vec<f32> {
    [
        "basic", "pwm", "sync", "fm", "fold", "harmonic", "formant", "metal",
    ]
    .into_iter()
    .flat_map(|bank| {
        build_table_frames(bank, 8, 8, |m| {
            (18_000.0 / (27.5 * 2.0f32.powi(m as i32 + 1))) as usize
        })
        .frames
        .into_iter()
        .flatten()
        .flatten()
    })
    .collect()
}

pub fn table(bank: &str) -> Arc<Table> {
    let mut g = TABLES.lock().unwrap();
    let m = g.get_or_insert_with(HashMap::new);
    m.entry(bank.to_string())
        .or_insert_with(|| Arc::new(build_table(bank)))
        .clone()
}

impl Table {
    #[inline]
    pub(super) fn read(&self, pos: f32, freq: f32, phase: f32) -> f32 {
        let fp = pos.clamp(0.0, 1.0) * (FRAMES - 1) as f32;
        let f0 = (fp as usize).min(FRAMES - 2);
        let u = fp - f0 as f32;
        let mip = ((freq.max(BASE_HZ) / BASE_HZ).log2() as usize).min(MIPS - 1);
        let p = phase * N as f32;
        let i = p as usize % N;
        let j = (i + 1) % N;
        let w = p - p.floor();
        let a = &self.frames[f0][mip];
        let b = &self.frames[f0 + 1][mip];
        let sa = a[i] + (a[j] - a[i]) * w;
        let sb = b[i] + (b[j] - b[i]) * w;
        sa + (sb - sa) * u
    }
}

#[derive(Clone, Copy, PartialEq)]
enum Stage {
    A,
    D,
    S,
    R,
    Off,
}

#[derive(Clone, Copy)]
struct Env {
    stage: Stage,
    v: f32,
}

impl Env {
    fn new() -> Self {
        Env {
            stage: Stage::A,
            v: 0.0,
        }
    }
    #[inline]
    fn tick(&mut self, e: &Adsr, dt: f32) -> f32 {
        match self.stage {
            Stage::A => {
                self.v += dt / e.a;
                if self.v >= 1.0 {
                    self.v = 1.0;
                    self.stage = Stage::D;
                }
            }
            Stage::D => {
                self.v -= (1.0 - e.s) * dt / e.d;
                if self.v <= e.s {
                    self.v = e.s;
                    self.stage = Stage::S;
                }
            }
            Stage::S => self.v = e.s,
            Stage::R => {
                self.v *= (-6.9 * dt / e.r).exp();
                if self.v < 1e-4 {
                    self.v = 0.0;
                    self.stage = Stage::Off;
                }
            }
            Stage::Off => self.v = 0.0,
        }
        self.v
    }
}

#[derive(Clone, Copy, Default)]
pub struct Svf {
    ic1: f32,
    ic2: f32,
}

impl Svf {
    #[inline]
    pub fn tick(&mut self, x: f32, cutoff: f32, res: f32, sr: f32, kind: u8) -> f32 {
        let g = (std::f32::consts::PI * (cutoff / sr).clamp(0.0001, 0.49)).tan();
        let k = 2.0 - 2.0 * res.clamp(0.0, 0.98);
        let a1 = 1.0 / (1.0 + g * (g + k));
        let a2 = g * a1;
        let a3 = g * a2;
        let v3 = x - self.ic2;
        let v1 = a1 * self.ic1 + a2 * v3;
        let v2 = self.ic2 + a2 * self.ic1 + a3 * v3;
        self.ic1 = 2.0 * v1 - self.ic1;
        self.ic2 = 2.0 * v2 - self.ic2;
        match kind {
            1 => x - k * v1 - v2,
            2 => v1,
            3 => x - k * v1,
            _ => v2,
        }
    }
}

struct Voice {
    key: u8,
    vel: f32,
    pan: f32,
    fine: f32,
    bend: f32,
    cut_oct: f32,
    res_add: f32,
    phases: [[f32; 8]; 2],
    sub: f32,
    amp: Env,
    fenv: Env,
    filt: [Svf; 2],
    age: u64,
}

pub struct SynthRt {
    p: Arc<Patch>,
    tables: [Arc<Table>; 2],
    voices: Vec<Voice>,
    sr: f32,
    lfo: [f32; 2],
    rng: u32,
    clock: u64,
}

fn lfo_val(shape: &str, ph: f32) -> f32 {
    match shape {
        "triangle" => 1.0 - 4.0 * ((ph + 0.25) % 1.0 - 0.5).abs(),
        "saw" => 2.0 * ph - 1.0,
        "square" => {
            if ph < 0.5 {
                1.0
            } else {
                -1.0
            }
        }
        _ => (TAU * ph).sin(),
    }
}

impl SynthRt {
    pub fn new(p: Arc<Patch>, sr: u32) -> Self {
        let tables = [table(&p.osc[0].table), table(&p.osc[1].table)];
        SynthRt {
            p,
            tables,
            voices: Vec::new(),
            sr: sr as f32,
            lfo: [0.0; 2],
            rng: 0x1234_5678,
            clock: 0,
        }
    }

    #[cfg(test)]
    pub fn note_on(&mut self, key: u8, vel: u8) {
        self.note_on_x(key, vel, &super::model::NoteX::default());
    }

    pub fn note_on_x(&mut self, key: u8, vel: u8, x: &super::model::NoteX) {
        let from = self
            .voices
            .iter()
            .max_by_key(|v| v.age)
            .map(|v| v.key as f32 + v.fine + v.bend);
        self.clock += 1;
        if self.voices.len() >= 16 {
            if let Some(i) = self
                .voices
                .iter()
                .enumerate()
                .min_by_key(|(_, v)| v.age)
                .map(|(i, _)| i)
            {
                self.voices.remove(i);
            }
        }
        let mut phases = [[0.0f32; 8]; 2];
        for (o, row) in phases.iter_mut().enumerate() {
            for (u, ph) in row.iter_mut().enumerate() {
                *ph = ((u * 7 + o * 3) as f32 * 0.137) % 1.0;
            }
        }
        let fine = x.fine / 100.0;
        let bend = if x.slide {
            from.map_or(0.0, |f| f - key as f32 - fine)
        } else {
            0.0
        };
        self.voices.push(Voice {
            key,
            vel: vel as f32 / 127.0,
            pan: x.pan,
            fine,
            bend,
            cut_oct: (x.cut - 0.5) * 8.0,
            res_add: (x.res - 0.5) * 0.9,
            phases,
            sub: 0.0,
            amp: Env::new(),
            fenv: Env::new(),
            filt: [Svf::default(); 2],
            age: self.clock,
        });
    }

    pub fn note_off(&mut self, key: u8) {
        for v in &mut self.voices {
            if v.key == key && v.amp.stage != Stage::R {
                v.amp.stage = Stage::R;
                v.fenv.stage = Stage::R;
            }
        }
    }

    pub fn all_off(&mut self) {
        for v in &mut self.voices {
            v.amp.stage = Stage::R;
            v.fenv.stage = Stage::R;
        }
    }

    pub fn kill(&mut self) {
        self.voices.clear();
    }

    pub fn render(&mut self, l: &mut [f32], r: &mut [f32]) {
        let p = self.p.clone();
        let dt = 1.0 / self.sr;
        for i in 0..l.len() {
            let mut m_cut = 0.0;
            let mut m_pitch = 0.0;
            let mut m_amp = 1.0;
            let mut m_pan = 0.0;
            let mut m_wt = [0.0f32; 2];
            let mut m_res = 0.0;
            for k in 0..2 {
                let lf = &p.lfo[k];
                self.lfo[k] = (self.lfo[k] + lf.rate * dt) % 1.0;
                if lf.depth <= 0.0 {
                    continue;
                }
                let v = lfo_val(&lf.shape, self.lfo[k]) * lf.depth;
                match lf.target.as_str() {
                    "cutoff" => m_cut += v * 2.0,
                    "pitch" => m_pitch += v * 2.0,
                    "amp" => m_amp *= 1.0 - lf.depth * 0.5 * (1.0 - v / lf.depth.max(1e-6)),
                    "pan" => m_pan += v,
                    "wt1" => m_wt[0] += v * 0.5,
                    "wt2" => m_wt[1] += v * 0.5,
                    "res" => m_res += v * 0.5,
                    _ => {}
                }
            }
            let (mut ol, mut or) = (0.0f32, 0.0f32);
            let slide_k = 1.0 - (-dt / 0.02f32).exp();
            for v in &mut self.voices {
                v.bend -= v.bend * slide_k;
                let a = v.amp.tick(&p.amp, dt);
                let fe = v.fenv.tick(&p.fenv, dt);
                let mut sl = 0.0f32;
                let mut sr_ = 0.0f32;
                for o in 0..2 {
                    let osc = &p.osc[o];
                    if !osc.on || osc.level <= 0.0 {
                        continue;
                    }
                    let semis = v.key as f32 + v.fine + v.bend - 69.0
                        + osc.oct * 12.0
                        + osc.semi
                        + osc.fine
                        + m_pitch;
                    let base = 440.0 * 2f32.powf(semis / 12.0);
                    let n = osc.unison.clamp(1, 8);
                    let norm = osc.level / (n as f32).sqrt();
                    for (u, phase) in v.phases[o].iter_mut().take(n).enumerate() {
                        let spread_u = if n > 1 {
                            u as f32 / (n - 1) as f32 * 2.0 - 1.0
                        } else {
                            0.0
                        };
                        let fr = base * 2f32.powf(spread_u * osc.detune * 0.5 / 12.0);
                        let s = self.tables[o].read(osc.pos + m_wt[o], fr, *phase) * norm;
                        *phase = (*phase + fr * dt) % 1.0;
                        let pan = spread_u * osc.spread;
                        sl += s * (1.0 - pan.max(0.0));
                        sr_ += s * (1.0 + pan.min(0.0));
                    }
                }
                if p.sub_on {
                    let fr = 440.0 * 2f32.powf((v.key as f32 - 81.0) / 12.0);
                    v.sub = (v.sub + fr * dt) % 1.0;
                    let s = if p.sub_square {
                        if v.sub < 0.5 { 1.0 } else { -1.0 }
                    } else {
                        (TAU * v.sub).sin()
                    } * p.sub_level;
                    sl += s;
                    sr_ += s;
                }
                if p.noise > 0.0 {
                    self.rng ^= self.rng << 13;
                    self.rng ^= self.rng >> 17;
                    self.rng ^= self.rng << 5;
                    let s = (self.rng as f32 / u32::MAX as f32 * 2.0 - 1.0) * p.noise;
                    sl += s;
                    sr_ += s;
                }
                if p.filter_on {
                    let oct = p.fenv_amt * fe * 5.0
                        + m_cut
                        + v.cut_oct
                        + (v.key as f32 - 60.0) / 12.0 * p.key;
                    let cut = (p.cutoff * 2f32.powf(oct)).clamp(20.0, 20_000.0);
                    let res = (p.res + m_res + v.res_add).clamp(0.0, 0.95);
                    if p.fdrive > 0.0 {
                        let g = 1.0 + p.fdrive * 4.0;
                        sl = (sl * g).tanh();
                        sr_ = (sr_ * g).tanh();
                    }
                    sl = v.filt[0].tick(sl, cut, res, self.sr, p.ftype);
                    sr_ = v.filt[1].tick(sr_, cut, res, self.sr, p.ftype);
                }
                let g = a * v.vel * m_amp * p.volume * 0.35;
                let pan = (m_pan + v.pan).clamp(-1.0, 1.0);
                ol += sl * g * (1.0 - pan.max(0.0));
                or += sr_ * g * (1.0 + pan.min(0.0));
            }
            l[i] += ol;
            r[i] += or;
        }
        self.voices.retain(|v| v.amp.stage != Stage::Off);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn plays_and_releases() {
        let p = Arc::new(Patch::from_json(
            &json!({ "osc1": { "unison": 3 }, "amp": { "r": 0.05 } }),
        ));
        let mut s = SynthRt::new(p, 48_000);
        s.note_on(60, 100);
        let (mut l, mut r) = (vec![0f32; 4800], vec![0f32; 4800]);
        s.render(&mut l, &mut r);
        let e: f32 = l.iter().map(|x| x * x).sum();
        assert!(e > 1.0, "звучит: {e}");
        s.note_off(60);
        for _ in 0..10 {
            l.fill(0.0);
            r.fill(0.0);
            s.render(&mut l, &mut r);
        }
        assert!(s.voices.is_empty(), "после спада голос освобождён");
    }

    #[test]
    fn note_properties_reach_the_synth_voice() {
        use crate::daw::model::NoteX;
        let p = Arc::new(Patch::from_json(&json!({})));
        let mut s = SynthRt::new(p.clone(), 48_000);
        s.note_on_x(
            60,
            100,
            &NoteX {
                pan: 0.9,
                ..NoteX::default()
            },
        );
        let (mut l, mut r) = (vec![0f32; 4800], vec![0f32; 4800]);
        s.render(&mut l, &mut r);
        let e = |v: &[f32]| v.iter().map(|x| x * x).sum::<f32>();
        assert!(e(&r) > e(&l) * 10.0, "панорама: {} / {}", e(&l), e(&r));
        let mut s = SynthRt::new(p, 48_000);
        s.note_on(60, 100);
        s.note_on_x(
            67,
            100,
            &NoteX {
                slide: true,
                fine: 50.0,
                ..NoteX::default()
            },
        );
        let v = s.voices.last().unwrap();
        assert!(
            (v.key as f32 + v.fine + v.bend - 60.0).abs() < 1e-4 && (v.fine - 0.5).abs() < 1e-6,
            "слайд начинается с 60"
        );
        s.render(&mut l, &mut r);
        s.render(&mut l, &mut r);
        assert!(
            s.voices.last().unwrap().bend.abs() < 0.01,
            "и приходит в свою высоту"
        );
    }

    #[test]
    fn tables_are_band_limited() {
        let t = table("basic");
        let top = &t.frames[10][MIPS - 1];
        let peak = top.iter().fold(0.0f32, |m, x| m.max(x.abs()));
        assert!(peak > 0.1 && peak < 1.5);
    }
}
