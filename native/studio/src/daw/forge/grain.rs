//! Grain — DAW.
use std::sync::Arc;

pub const MAX_GRAINS: usize = 48;

#[derive(Clone, Copy, Debug)]
pub struct GrainParams {
    pub on: bool,
    pub level: f32,
    pub pan: f32,
    pub pos: f32,
    pub scan: f32,
    pub density: f32,
    pub len: f32,
    pub semi: f32,
    pub keytrack: bool,
    pub rand_pos: f32,
    pub rand_pitch: f32,
    pub rand_pan: f32,
    pub dir: u8,
    pub mode: u8,
}

impl Default for GrainParams {
    fn default() -> Self {
        Self {
            on: false,
            level: 0.7,
            pan: 0.0,
            pos: 0.3,
            scan: 0.0,
            density: 30.0,
            len: 0.08,
            semi: 0.0,
            keytrack: true,
            rand_pos: 0.05,
            rand_pitch: 0.0,
            rand_pan: 0.3,
            dir: 0,
            mode: 0,
        }
    }
}

#[derive(Clone, Copy, Default)]
struct Grain {
    at: f32,
    step: f32,
    age: f32,
    len: f32,
    gl: f32,
    gr: f32,
    live: bool,
}

#[derive(Clone)]
pub struct Granulator {
    grains: [Grain; MAX_GRAINS],
    wait: f32,
    scan: f32,
    seed: u32,
    head: f32,
    back: bool,
    started: bool,
}

impl Granulator {
    pub fn new(seed: u32) -> Self {
        Self {
            grains: [Grain::default(); MAX_GRAINS],
            wait: 0.0,
            scan: 0.0,
            seed: seed | 1,
            head: 0.0,
            back: false,
            started: false,
        }
    }

    fn rnd(&mut self) -> f32 {
        self.seed ^= self.seed << 13;
        self.seed ^= self.seed >> 17;
        self.seed ^= self.seed << 5;
        self.seed as f32 / u32::MAX as f32 * 2.0 - 1.0
    }

    pub fn retrigger(&mut self) {
        for g in &mut self.grains {
            g.live = false;
        }
        self.wait = 0.0;
        self.scan = 0.0;
        self.started = false;
        self.back = false;
    }

    #[allow(clippy::too_many_arguments)]
    pub fn tick(
        &mut self,
        buf: &Arc<Vec<f32>>,
        p: &GrainParams,
        pitch: f32,
        sr: f32,
        src_sr: f32,
        pos_mod: f32,
        dens_mod: f32,
        len_mod: f32,
        semi_mod: f32,
    ) -> (f32, f32) {
        let n = buf.len();
        if n < 2 {
            return (0.0, 0.0);
        }
        if p.mode > 0 {
            return self.sampler(buf, p, pitch, sr, src_sr, pos_mod, semi_mod);
        }

        self.scan = (self.scan + p.scan / sr).rem_euclid(1.0);
        let density = (p.density * 2f32.powf(dens_mod * 7.0)).clamp(0.5, 400.0);
        let len = (p.len * 2f32.powf(len_mod * 8.0)).clamp(0.005, 2.0);
        self.wait -= 1.0;
        if self.wait <= 0.0 {
            self.wait += sr / density * (1.0 + 0.15 * self.rnd());
            let pos = (p.pos + pos_mod + self.scan + p.rand_pos * self.rnd()).rem_euclid(1.0);
            let key = if p.keytrack { pitch - 60.0 } else { 0.0 };
            let semi = p.semi + semi_mod * 96.0 + key + p.rand_pitch * 12.0 * self.rnd();
            let mut step = 2f32.powf(semi / 12.0) * src_sr / sr;
            let back = match p.dir {
                1 => true,
                2 => self.rnd() > 0.0,
                _ => false,
            };
            if back {
                step = -step;
            }
            let pan = (p.pan + p.rand_pan * self.rnd()).clamp(-1.0, 1.0);
            let a = (pan + 1.0) * std::f32::consts::FRAC_PI_4;
            if let Some(g) = self.grains.iter_mut().find(|g| !g.live) {
                *g = Grain {
                    at: pos * (n - 1) as f32,
                    step,
                    age: 0.0,
                    len: len * sr,
                    gl: a.cos(),
                    gr: a.sin(),
                    live: true,
                };
            }
        }

        let overlap = (density * len).max(1.0);
        let norm = 1.0 / overlap.sqrt();
        let (mut l, mut r) = (0.0f32, 0.0f32);
        for g in self.grains.iter_mut().filter(|g| g.live) {
            let t = g.age / g.len;
            if t >= 1.0 {
                g.live = false;
                continue;
            }
            let w = (std::f32::consts::PI * t).sin().powi(2);
            let x = g.at.rem_euclid((n - 1) as f32);
            let i = x as usize;
            let v = buf[i] + (buf[i + 1] - buf[i]) * x.fract();
            l += v * w * g.gl;
            r += v * w * g.gr;
            g.at += g.step;
            g.age += 1.0;
        }
        let k = norm * p.level * std::f32::consts::SQRT_2;
        (l * k, r * k)
    }
}

impl Granulator {
    fn sampler(
        &mut self,
        buf: &Arc<Vec<f32>>,
        p: &GrainParams,
        pitch: f32,
        sr: f32,
        src_sr: f32,
        pos_mod: f32,
        semi_mod: f32,
    ) -> (f32, f32) {
        let n = buf.len();
        let start = ((p.pos + pos_mod).clamp(0.0, 0.999) * (n - 1) as f32).floor();
        if !self.started {
            self.head = start;
            self.started = true;
        }
        let key = if p.keytrack { pitch - 60.0 } else { 0.0 };
        let step = 2f32.powf((p.semi + semi_mod * 96.0 + key) / 12.0) * src_sr / sr;
        let end = (n - 2) as f32;
        if self.head > end || self.head < start {
            match p.mode {
                1 => self.head = start + (self.head - start).rem_euclid((end - start).max(1.0)),
                2 => {
                    self.back = !self.back;
                    self.head = self.head.clamp(start, end);
                }
                _ => return (0.0, 0.0),
            }
        }
        let i = self.head as usize;
        let v = buf[i] + (buf[i + 1] - buf[i]) * self.head.fract();
        self.head += if self.back { -step } else { step };
        let a = (p.pan.clamp(-1.0, 1.0) + 1.0) * std::f32::consts::FRAC_PI_4;
        let k = p.level * std::f32::consts::SQRT_2;
        (v * a.cos() * k, v * a.sin() * k)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn grains_sound_bounded_and_follow_density() {
        let buf = super::super::noise::get("choir");
        let p = GrainParams {
            on: true,
            density: 60.0,
            len: 0.05,
            ..Default::default()
        };
        let mut g = Granulator::new(7);
        g.retrigger();
        let (mut e, mut peak) = (0.0f32, 0.0f32);
        for _ in 0..48000 {
            let (l, r) = g.tick(&buf, &p, 60.0, 48000.0, 48000.0, 0.0, 0.0, 0.0, 0.0);
            assert!(l.is_finite() && r.is_finite());
            e += l * l + r * r;
            peak = peak.max(l.abs()).max(r.abs());
        }
        assert!(e > 10.0, "тихо: {e}");
        assert!(peak < 3.0, "пик {peak}");
    }
}
