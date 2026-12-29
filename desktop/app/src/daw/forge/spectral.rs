
use std::collections::HashMap;
use std::f64::consts::PI;
use std::sync::{Arc, Mutex, OnceLock};

use super::fft::fft;

pub const N: usize = 2048;
pub const HOP: usize = 512;
const BINS: usize = N / 2 + 1;

pub const WARPS: [&str; 5] = ["Off", "Comb", "Shift", "Blur", "Tilt"];

pub struct Spectrum {
    pub frames: Vec<Vec<f32>>,
}

pub fn analyse(buf: &[f32]) -> Spectrum {
    let win: Vec<f64> = (0..N)
        .map(|i| 0.5 - 0.5 * (2.0 * PI * i as f64 / N as f64).cos())
        .collect();
    let mut frames = Vec::new();
    let mut at = 0;
    while at + N <= buf.len() && frames.len() < 4000 {
        let mut re: Vec<f64> = (0..N).map(|i| buf[at + i] as f64 * win[i]).collect();
        let mut im = vec![0.0f64; N];
        fft(&mut re, &mut im, false);
        frames.push(
            (0..BINS)
                .map(|k| (re[k] * re[k] + im[k] * im[k]).sqrt() as f32)
                .collect(),
        );
        at += HOP;
    }
    if frames.is_empty() {
        frames.push(vec![0.0; BINS]);
    }
    Spectrum { frames }
}

static CACHE: OnceLock<Mutex<HashMap<String, Arc<Spectrum>>>> = OnceLock::new();

pub fn get(name: &str) -> Arc<Spectrum> {
    let c = CACHE.get_or_init(|| Mutex::new(HashMap::new()));
    if let Some(s) = c.lock().unwrap_or_else(|e| e.into_inner()).get(name) {
        return s.clone();
    }
    let s = Arc::new(analyse(&super::noise::get(name)));
    c.lock()
        .unwrap_or_else(|e| e.into_inner())
        .insert(name.to_string(), s.clone());
    s
}

#[derive(Clone)]
pub struct Voice {
    phase: Vec<f64>,
    out: Vec<f32>,
    acc: Vec<f32>,
    read: usize,
    scan: f32,
    mags: Vec<f32>,
    re: Vec<f64>,
    im: Vec<f64>,
    tmp: Vec<f32>,
    seed: u32,
    tilt: Vec<f32>,
    tilt_amt: f32,
}

impl Default for Voice {
    fn default() -> Self {
        Self {
            phase: vec![0.0; BINS],
            out: vec![0.0; HOP],
            acc: vec![0.0; N],
            read: HOP,
            scan: 0.0,
            mags: vec![0.0; BINS],
            re: vec![0.0; N],
            im: vec![0.0; N],
            tmp: vec![0.0; BINS],
            seed: 0x2545_f491,
            tilt: vec![1.0; BINS],
            tilt_amt: f32::NAN,
        }
    }
}

#[derive(Clone, Copy)]
pub struct Params {
    pub pos: f32,
    pub scan: f32,
    pub semi: f32,
    pub warp: usize,
    pub amt: f32,
}

impl Voice {
    pub fn start(&mut self) {
        for p in self.phase.iter_mut() {
            self.seed ^= self.seed << 13;
            self.seed ^= self.seed >> 17;
            self.seed ^= self.seed << 5;
            *p = self.seed as f64 / u32::MAX as f64 * 2.0 * PI;
        }
        self.acc.fill(0.0);
        self.read = HOP;
        self.scan = 0.0;
    }

    #[inline]
    pub fn tick(&mut self, sp: &Spectrum, p: &Params, pitch: f32) -> f32 {
        if self.read >= HOP {
            self.frame(sp, p, pitch);
            self.read = 0;
        }
        let v = self.out[self.read];
        self.read += 1;
        v
    }

    fn frame(&mut self, sp: &Spectrum, p: &Params, pitch: f32) {
        let nf = sp.frames.len();
        self.scan = (self.scan + p.scan * HOP as f32 / 48000.0).rem_euclid(1.0);
        let x = ((p.pos + self.scan).rem_euclid(1.0) * (nf - 1) as f32).max(0.0);
        let (i0, t) = (x as usize, x.fract());
        let (fa, fb) = (&sp.frames[i0.min(nf - 1)], &sp.frames[(i0 + 1).min(nf - 1)]);
        let r = 2f32.powf((pitch - 60.0 + p.semi) / 12.0);
        let shift = if p.warp == 2 {
            p.amt * 600.0 / (48000.0 / N as f32)
        } else {
            0.0
        };
        for (k, mag) in self.mags.iter_mut().take(BINS).enumerate().skip(1) {
            let src = (k as f32 - shift) / r;
            let m = if src < 1.0 || src >= (BINS - 1) as f32 {
                0.0
            } else {
                let (j, u) = (src as usize, src.fract());
                let a = fa[j] + (fa[j + 1] - fa[j]) * u;
                let b = fb[j] + (fb[j + 1] - fb[j]) * u;
                a + (b - a) * t
            };
            *mag = m;
        }
        self.mags[0] = 0.0;
        match p.warp {
            1 => {
                let per = (2.0 + (1.0 - p.amt) * 38.0) as usize;
                for (k, m) in self.mags.iter_mut().enumerate() {
                    if k % per < per / 2 {
                        *m *= 0.05;
                    }
                }
            }
            3 => {
                let w = (1.0 + p.amt * 31.0) as usize;
                self.tmp.copy_from_slice(&self.mags);
                let mut sum = 0.0f32;
                for k in 0..BINS {
                    sum += self.tmp[k];
                    if k >= w {
                        sum -= self.tmp[k - w];
                    }
                    self.mags[k] = sum / w as f32;
                }
            }
            4 => {
                if self.tilt_amt != p.amt {
                    self.tilt_amt = p.amt;
                    for (k, t) in self.tilt.iter_mut().enumerate() {
                        let f = k as f32 * 48000.0 / N as f32;
                        *t = (f / 1000.0).max(0.05).powf(2.0 * (p.amt - 0.5));
                    }
                }
                for (m, t) in self.mags.iter_mut().zip(self.tilt.iter()) {
                    *m *= t;
                }
            }
            _ => {}
        }
        self.re.fill(0.0);
        self.im.fill(0.0);
        for k in 0..BINS {
            self.phase[k] =
                (self.phase[k] + 2.0 * PI * k as f64 * HOP as f64 / N as f64) % (2.0 * PI);
            let m = self.mags[k] as f64;
            self.re[k] = m * self.phase[k].cos();
            self.im[k] = m * self.phase[k].sin();
            if k > 0 && k < N / 2 {
                self.re[N - k] = self.re[k];
                self.im[N - k] = -self.im[k];
            }
        }
        fft(&mut self.re, &mut self.im, true);
        for i in 0..N {
            let w = 0.5 - 0.5 * (2.0 * PI * i as f64 / N as f64).cos();
            self.acc[i] += (self.re[i] * w) as f32 / 1.5;
        }
        self.out.copy_from_slice(&self.acc[..HOP]);
        self.acc.copy_within(HOP.., 0);
        let tail = N - HOP;
        self.acc[tail..].fill(0.0);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn spectral_voice_sounds_and_pitch_moves_spectrum() {
        let sp = get("bell");
        let mut v = Voice::default();
        v.start();
        let p = Params {
            pos: 0.1,
            scan: 0.0,
            semi: 0.0,
            warp: 0,
            amt: 0.0,
        };
        let out: Vec<f32> = (0..24000).map(|_| v.tick(&sp, &p, 60.0)).collect();
        let rms = (out[4000..].iter().map(|x| x * x).sum::<f32>() / 20000.0).sqrt();
        assert!(rms > 0.01 && out.iter().all(|x| x.is_finite()), "rms {rms}");
        let zc = |o: &[f32]| o.windows(2).filter(|w| w[0] <= 0.0 && w[1] > 0.0).count();
        let mut v2 = Voice::default();
        v2.start();
        let up: Vec<f32> = (0..24000).map(|_| v2.tick(&sp, &p, 72.0)).collect();
        assert!(
            zc(&up[4000..]) as f32 > 1.5 * zc(&out[4000..]) as f32,
            "{} {}",
            zc(&up[4000..]),
            zc(&out[4000..])
        );
        for w in 1..WARPS.len() {
            let mut v3 = Voice::default();
            v3.start();
            let pw = Params {
                warp: w,
                amt: 0.6,
                ..p
            };
            assert!(
                (0..8000)
                    .map(|_| v3.tick(&sp, &pw, 60.0))
                    .all(|x| x.is_finite())
            );
        }
    }
}
