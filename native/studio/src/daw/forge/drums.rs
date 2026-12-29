//! Drums — DAW.
use std::collections::HashMap;
use std::sync::{Arc, OnceLock};

use super::patch::P;

pub const PIECES: [(&str, &str, u8); 9] = [
    ("kick", "Бочка", 36),
    ("snare", "Малый", 38),
    ("clap", "Клэп", 39),
    ("chat", "Хэт закрытый", 42),
    ("ohat", "Хэт открытый", 46),
    ("crash", "Тарелка", 49),
    ("tom", "Томы", 45),
    ("rim", "Римшот", 37),
    ("bell", "Ковбелл", 56),
];

fn knob(
    o: &mut Vec<P>,
    key: String,
    name: &str,
    group: &str,
    min: f32,
    max: f32,
    def: f32,
    unit: &'static str,
    log: bool,
) {
    o.push(P {
        key,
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

pub fn specs() -> Arc<Vec<P>> {
    static S: OnceLock<Arc<Vec<P>>> = OnceLock::new();
    S.get_or_init(|| {
        let mut o = Vec::new();
        for (p, title, _) in PIECES {
            let (tune, tmin, tmax, decay, punch) = match p {
                "kick" => (52.0, 30.0, 120.0, 0.45, 0.6),
                "snare" => (190.0, 120.0, 320.0, 0.18, 0.4),
                "clap" => (1100.0, 600.0, 2500.0, 0.22, 0.5),
                "chat" => (1.0, 0.5, 2.0, 0.05, 0.5),
                "ohat" => (1.0, 0.5, 2.0, 0.4, 0.5),
                "crash" => (1.0, 0.5, 2.0, 1.4, 0.5),
                "tom" => (110.0, 60.0, 300.0, 0.35, 0.5),
                "rim" => (800.0, 400.0, 1600.0, 0.05, 0.6),
                _ => (1.0, 0.5, 2.0, 0.25, 0.5),
            };
            let unit = if tmax <= 2.0 { "×" } else { "Hz" };
            knob(
                &mut o,
                format!("{p}_tune"),
                "Tune",
                title,
                tmin,
                tmax,
                tune,
                unit,
                tmax > 2.0,
            );
            knob(
                &mut o,
                format!("{p}_punch"),
                "Punch",
                title,
                0.0,
                1.0,
                punch,
                "",
                false,
            );
            knob(
                &mut o,
                format!("{p}_decay"),
                "Decay",
                title,
                0.01,
                4.0,
                decay,
                "s",
                true,
            );
            knob(
                &mut o,
                format!("{p}_tone"),
                "Tone",
                title,
                0.0,
                1.0,
                0.5,
                "",
                false,
            );
            knob(
                &mut o,
                format!("{p}_drive"),
                "Drive",
                title,
                0.0,
                1.0,
                0.0,
                "",
                false,
            );
            knob(
                &mut o,
                format!("{p}_level"),
                "Level",
                title,
                0.0,
                1.5,
                0.8,
                "",
                false,
            );
            knob(
                &mut o,
                format!("{p}_pan"),
                "Pan",
                title,
                -1.0,
                1.0,
                0.0,
                "",
                false,
            );
        }
        knob(
            &mut o,
            "kit_vol".into(),
            "Kit Volume",
            "Кит",
            0.0,
            1.5,
            0.8,
            "",
            false,
        );
        Arc::new(o)
    })
    .clone()
}

pub fn piece_for(key: u8) -> Option<usize> {
    let name = match key {
        35 | 36 => "kick",
        38 | 40 => "snare",
        39 => "clap",
        42 | 44 => "chat",
        46 => "ohat",
        49 | 51 | 52 | 55 | 57 | 59 => "crash",
        41 | 43 | 45 | 47 | 48 | 50 => "tom",
        37 => "rim",
        56 => "bell",
        _ => return None,
    };
    PIECES.iter().position(|(p, _, _)| *p == name)
}

#[derive(Clone, Copy, Default)]
struct Params {
    tune: f32,
    punch: f32,
    decay: f32,
    tone: f32,
    drive: f32,
    level: f32,
    pan: f32,
}

const METAL: [f32; 6] = [205.3, 304.4, 369.6, 522.7, 540.0, 800.0];

#[derive(Clone, Default)]
struct Hit {
    piece: usize,
    t: f32,
    vel: f32,
    on: bool,
    phase: [f32; 6],
    noise: u32,
    bp: [f32; 2],
    hp: f32,
    lp: f32,
    pitch_hz: f32,
}

impl Hit {
    #[inline]
    fn white(&mut self) -> f32 {
        self.noise ^= self.noise << 13;
        self.noise ^= self.noise >> 17;
        self.noise ^= self.noise << 5;
        self.noise as f32 / u32::MAX as f32 * 2.0 - 1.0
    }

    #[inline]
    fn band(&mut self, x: f32, hz: f32, q: f32, sr: f32) -> f32 {
        let g = (std::f32::consts::PI * hz.min(sr * 0.45) / sr).tan();
        let k = 1.0 / q;
        let a1 = 1.0 / (1.0 + g * (g + k));
        let v3 = x - self.bp[1];
        let v1 = a1 * self.bp[0] + g * a1 * v3;
        let v2 = self.bp[1] + g * v1;
        self.bp[0] = 2.0 * v1 - self.bp[0];
        self.bp[1] = 2.0 * v2 - self.bp[1];
        v1
    }

    fn tick(&mut self, name: &str, p: &Params, sr: f32) -> f32 {
        let dt = 1.0 / sr;
        let t = self.t;
        self.t += dt;
        let env = |d: f32| (-t / d.max(0.005)).exp();
        let tau = std::f32::consts::TAU;
        let out = match name {
            "kick" => {
                let drop = 1.0 + 12.0 * p.punch;
                let f = p.tune * (1.0 + (drop - 1.0) * (-t / 0.035).exp());
                self.phase[0] = (self.phase[0] + f * dt).fract();
                let body = (self.phase[0] * tau).sin() * env(p.decay);
                let click = self.white() * (-t / 0.004).exp() * p.tone * 0.6;
                body + click
            }
            "snare" | "tom" | "rim" => {
                let f1 = p.tune * (1.0 + 0.5 * p.punch * (-t / 0.02).exp());
                self.phase[0] = (self.phase[0] + f1 * dt).fract();
                self.phase[1] = (self.phase[1] + f1 * 1.74 * dt).fract();
                let tone = ((self.phase[0] * tau).sin() + 0.5 * (self.phase[1] * tau).sin())
                    * env(p.decay * 0.6);
                if name == "snare" {
                    let n = self.white();
                    let snap = self.band(n, 2000.0 + 5000.0 * p.tone, 0.8, sr) * env(p.decay);
                    0.55 * tone + 0.9 * snap
                } else if name == "rim" {
                    tone * 0.8 + self.white() * (-t / 0.003).exp() * 0.5
                } else {
                    tone
                }
            }
            "clap" => {
                let burst = (0..3)
                    .map(|k| {
                        let s = t - k as f32 * 0.011;
                        if s >= 0.0 { (-s / 0.006).exp() } else { 0.0 }
                    })
                    .sum::<f32>();
                let tail = if t > 0.03 {
                    (-(t - 0.03) / p.decay.max(0.02)).exp() * 0.6
                } else {
                    0.0
                };
                let n = self.white();
                self.band(n, p.tune, 1.5, sr) * (burst + tail) * 1.6
            }
            "chat" | "ohat" | "crash" | "bell" => {
                let mut m = 0.0;
                let count = if name == "bell" { 2 } else { 6 };
                for k in 0..count {
                    let base = if name == "bell" {
                        [540.0, 800.0][k]
                    } else {
                        METAL[k]
                    };
                    self.phase[k] = (self.phase[k] + base * p.tune * dt).fract();
                    m += if self.phase[k] < 0.5 { 1.0 } else { -1.0 };
                }
                m /= count as f32;
                if name == "crash" {
                    m = 0.6 * m + 0.4 * self.white();
                }
                let centre = match name {
                    "bell" => 900.0,
                    "crash" => 7000.0 + 4000.0 * p.tone,
                    _ => 9000.0 + 3000.0 * p.tone,
                };
                let b = self.band(m, centre, if name == "bell" { 2.5 } else { 0.9 }, sr);

                let a = (-tau * 6000.0 / sr).exp();
                let y = b - self.hp;
                self.hp = b * (1.0 - a) + self.hp * a;
                let shaped = if name == "bell" { b } else { y + 0.3 * b };
                shaped * env(p.decay) * 1.8
            }
            _ => 0.0,
        };
        let out = if p.drive > 0.0 {
            (out * (1.0 + 6.0 * p.drive)).tanh() / (1.0 + p.drive)
        } else {
            out
        };

        let cut = 800.0 + 18000.0 * p.tone;
        let k = 1.0 - (-tau * cut.min(sr * 0.45) / sr).exp();
        self.lp += (out - self.lp) * k;
        if t > p.decay * 8.0 + 0.05 {
            self.on = false;
        }
        let _ = self.pitch_hz;
        self.lp * p.level * self.vel
    }
}

pub struct Kit {
    params: Vec<Params>,
    hits: Vec<Hit>,
    sr: f32,
    vol: f32,
    seed: u32,
}

impl Kit {
    pub fn new(sr: u32) -> Self {
        let mut k = Self {
            params: vec![Params::default(); PIECES.len()],
            hits: Vec::new(),
            sr: sr as f32,
            vol: 0.8,
            seed: 0x1357_9bdf,
        };
        k.set(&HashMap::new());
        k
    }

    pub fn set(&mut self, given: &HashMap<String, f32>) {
        let spec = specs();
        let get = |k: &str| {
            given.get(k).copied().unwrap_or_else(|| {
                spec.iter()
                    .find(|p| p.key == k)
                    .map(|p| p.def)
                    .unwrap_or(0.0)
            })
        };
        for (i, (p, _, _)) in PIECES.iter().enumerate() {
            self.params[i] = Params {
                tune: get(&format!("{p}_tune")),
                punch: get(&format!("{p}_punch")),
                decay: get(&format!("{p}_decay")),
                tone: get(&format!("{p}_tone")),
                drive: get(&format!("{p}_drive")),
                level: get(&format!("{p}_level")),
                pan: get(&format!("{p}_pan")),
            };
        }
        self.vol = get("kit_vol");
    }

    pub fn note_on(&mut self, key: u8, vel: u8) {
        let Some(piece) = piece_for(key) else { return };
        let name = PIECES[piece].0;

        if name == "chat" {
            self.hits.retain(|h| PIECES[h.piece].0 != "ohat");
        }

        let mut tune_mul = 1.0;
        if name == "tom" {
            tune_mul = 2f32.powf((key as f32 - 45.0) / 12.0 * 2.0);
        }
        self.seed = self.seed.wrapping_mul(1664525).wrapping_add(1013904223);
        let mut h = Hit {
            piece,
            vel: (vel as f32 / 127.0).max(0.05),
            on: true,
            noise: self.seed | 1,
            ..Default::default()
        };
        h.pitch_hz = tune_mul;
        if self.hits.len() >= 24 {
            self.hits.remove(0);
        }
        self.hits.push(h);
    }

    pub fn kill(&mut self) {
        self.hits.clear();
    }

    pub fn render(&mut self, left: &mut [f32], right: &mut [f32]) {
        let sr = self.sr;
        for h in self.hits.iter_mut() {
            let mut p = self.params[h.piece];
            if PIECES[h.piece].0 == "tom" {
                p.tune *= h.pitch_hz;
            }
            let a = (p.pan.clamp(-1.0, 1.0) + 1.0) * std::f32::consts::FRAC_PI_4;
            let (gl, gr) = (
                a.cos() * std::f32::consts::SQRT_2,
                a.sin() * std::f32::consts::SQRT_2,
            );
            let name = PIECES[h.piece].0;
            for i in 0..left.len() {
                if !h.on {
                    break;
                }
                let y = h.tick(name, &p, sr) * self.vol;
                left[i] += y * gl;
                right[i] += y * gr;
            }
        }
        self.hits.retain(|h| h.on);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_piece_sounds_and_ends() {
        for (p, _, key) in PIECES {
            let mut k = Kit::new(48000);
            k.note_on(key, 120);
            let (mut l, mut r) = (vec![0.0f32; 48000 * 14], vec![0.0f32; 48000 * 14]);
            k.render(&mut l, &mut r);
            let peak = l.iter().fold(0.0f32, |m, x| m.max(x.abs()));
            assert!(peak > 0.05 && peak < 3.0, "{p}: пик {peak}");
            assert!(k.hits.is_empty(), "{p}: удар не закончился");
        }
    }

    #[test]
    fn closed_hat_chokes_open() {
        let mut k = Kit::new(48000);
        k.note_on(46, 100);
        k.note_on(42, 100);
        assert_eq!(k.hits.len(), 1);
    }
}
