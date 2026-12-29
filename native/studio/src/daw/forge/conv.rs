//! Conv — DAW.
use std::f32::consts::TAU;

use super::fft::fft;

pub const IRS: [&str; 6] = ["Plate", "Spring", "Metal", "Cabinet", "Box", "Big Hall"];

const B: usize = 256;

pub fn impulse(kind: usize, size: f32, tone: f32, sr: f32) -> Vec<f32> {
    let mut seed = 0x9e37_79b9u32 ^ (kind as u32 * 7919);
    let mut rnd = move || {
        seed ^= seed << 13;
        seed ^= seed >> 17;
        seed ^= seed << 5;
        seed as f32 / u32::MAX as f32 * 2.0 - 1.0
    };
    let secs = match kind {
        0 => 0.4 + 0.6 * size,
        1 => 0.5 + 0.5 * size,
        2 => 0.3 + 0.7 * size,
        3 => 0.03 + 0.05 * size,
        4 => 0.08 + 0.25 * size,
        _ => 1.0,
    };
    let n = ((secs * sr) as usize).clamp(64, sr as usize);
    let mut v = vec![0.0f32; n];
    match kind {
        0 => {
            for (i, x) in v.iter_mut().enumerate() {
                let t = i as f32 / n as f32;
                *x = rnd() * (-6.9 * t).exp();
            }
        }

        1 => {
            let gap = (0.028 * sr) as usize;
            let mut amp = 1.0f32;
            let mut at = 0usize;
            while at < n {
                for k in 0..(0.02 * sr) as usize {
                    if at + k >= n {
                        break;
                    }
                    let t = k as f32 / sr;
                    let f = 3200.0 * (-t * 90.0).exp() + 300.0;
                    v[at + k] += amp * (TAU * f * t).sin() * (-t * 120.0).exp();
                }
                amp *= 0.72;
                at += gap + (rnd().abs() * 40.0) as usize;
            }
            for x in v.iter_mut() {
                *x += 0.05 * rnd();
            }
        }

        2 => {
            let modes: Vec<(f32, f32)> = (0..24)
                .map(|i| {
                    let f = 180.0 * (1.0 + i as f32).powf(1.37) * (1.0 + 0.02 * rnd());
                    (f, 1.0 / (1.0 + i as f32 * 0.25))
                })
                .collect();
            for (i, x) in v.iter_mut().enumerate() {
                let t = i as f32 / sr;
                let env = (-t * (3.0 + 6.0 * (1.0 - size))).exp();
                *x = env
                    * modes
                        .iter()
                        .map(|(f, a)| a * (TAU * f * t).sin())
                        .sum::<f32>();
            }
        }

        3 => {
            for (i, x) in v.iter_mut().enumerate() {
                let t = i as f32 / sr;
                *x = rnd() * (-t * 160.0).exp()
                    + 0.6 * (TAU * 1800.0 * t).sin() * (-t * 300.0).exp();
            }
        }

        4 => {
            v[0] = 1.0;
            for _ in 0..18 {
                let at = (rnd().abs() * 0.03 * sr) as usize;
                if at < n {
                    v[at] += 0.6 * rnd();
                }
            }
            for (i, x) in v.iter_mut().enumerate() {
                let t = i as f32 / n as f32;
                *x += 0.25 * rnd() * (-5.0 * t).exp();
            }
        }

        _ => {
            let mut lp = 0.0f32;
            for (i, x) in v.iter_mut().enumerate() {
                let t = i as f32 / n as f32;
                lp += (rnd() - lp) * (0.6 - 0.45 * t);
                *x = lp * (-4.0 * t).exp();
            }
        }
    }

    if tone < 0.99 {
        let fc = 1500.0 * 12f32.powf(tone);
        let a = 1.0 - (-TAU * fc / sr).exp();
        let mut s = 0.0;
        for x in v.iter_mut() {
            s += (*x - s) * a;
            *x = s;
        }
    }
    let e = v.iter().map(|x| x * x).sum::<f32>().sqrt().max(1e-9);
    v.iter_mut().for_each(|x| *x /= e);
    v
}

#[derive(Clone)]
pub struct Conv {
    parts: Vec<(Vec<f64>, Vec<f64>)>,
    fdl: Vec<(Vec<f64>, Vec<f64>)>,
    head: usize,
    inbuf: Vec<f32>,
    outbuf: Vec<f32>,
    overlap: Vec<f64>,
    fill: usize,
    acc_re: Vec<f64>,
    acc_im: Vec<f64>,
}

impl Conv {
    pub fn new(ir: &[f32]) -> Self {
        Self::with_block(ir, B)
    }

    pub(crate) fn with_block(ir: &[f32], block: usize) -> Self {
        debug_assert!(block.is_power_of_two());
        let n = 2 * block;
        let parts: Vec<(Vec<f64>, Vec<f64>)> = ir
            .chunks(block)
            .map(|c| {
                let mut re = vec![0.0f64; n];
                let mut im = vec![0.0f64; n];
                for (i, x) in c.iter().enumerate() {
                    re[i] = *x as f64;
                }
                fft(&mut re, &mut im, false);
                (re, im)
            })
            .collect();
        let p = parts.len().max(1);
        Self {
            parts,
            fdl: vec![(vec![0.0; n], vec![0.0; n]); p],
            head: 0,
            inbuf: vec![0.0; block],
            outbuf: vec![0.0; block],
            overlap: vec![0.0; block],
            fill: 0,
            acc_re: vec![0.0; n],
            acc_im: vec![0.0; n],
        }
    }

    #[inline]
    pub fn tick(&mut self, x: f32) -> f32 {
        let y = self.outbuf[self.fill];
        self.inbuf[self.fill] = x;
        self.fill += 1;
        if self.fill == self.inbuf.len() {
            self.fill = 0;
            self.block();
        }
        y
    }

    fn block(&mut self) {
        if self.parts.is_empty() {
            self.outbuf.fill(0.0);
            return;
        }
        let p = self.parts.len();
        let block = self.inbuf.len();
        self.head = (self.head + p - 1) % p;
        {
            let (re, im) = &mut self.fdl[self.head];
            re.fill(0.0);
            im.fill(0.0);
            for i in 0..block {
                re[i] = self.inbuf[i] as f64;
            }
            fft(re, im, false);
        }
        self.acc_re.fill(0.0);
        self.acc_im.fill(0.0);
        for (k, (hr, hi)) in self.parts.iter().enumerate() {
            let (xr, xi) = &self.fdl[(self.head + k) % p];
            for b in 0..self.acc_re.len() {
                self.acc_re[b] += xr[b] * hr[b] - xi[b] * hi[b];
                self.acc_im[b] += xr[b] * hi[b] + xi[b] * hr[b];
            }
        }

        fft(&mut self.acc_re, &mut self.acc_im, true);
        for i in 0..block {
            self.outbuf[i] = (self.acc_re[i] + self.overlap[i]) as f32;
            self.overlap[i] = self.acc_re[i + block];
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn convolution_matches_direct_sum() {
        let ir: Vec<f32> = (0..700)
            .map(|i| ((i * 37 % 101) as f32 / 50.0 - 1.0) * (-(i as f32) / 200.0).exp())
            .collect();
        let x: Vec<f32> = (0..3000)
            .map(|i| (i * 13 % 29) as f32 / 14.0 - 1.0)
            .collect();
        let mut c = Conv::new(&ir);
        let y: Vec<f32> = x.iter().map(|&v| c.tick(v)).collect();

        for n in [300usize, 900, 1700, 2600] {
            let want: f32 = (0..ir.len())
                .filter(|&k| k <= n - B)
                .map(|k| ir[k] * x[n - B - k])
                .sum();
            assert!(
                (y[n] - want).abs() < 1e-3,
                "n={n}: {} против {}",
                y[n],
                want
            );
        }
    }

    #[test]
    fn every_impulse_is_finite_and_normalized() {
        for k in 0..IRS.len() {
            let ir = impulse(k, 0.5, 0.7, 48000.0);
            assert!(ir.iter().all(|x| x.is_finite()));
            let e: f32 = ir.iter().map(|x| x * x).sum();
            assert!((e - 1.0).abs() < 1e-3, "{}: {e}", IRS[k]);
        }
    }
}
