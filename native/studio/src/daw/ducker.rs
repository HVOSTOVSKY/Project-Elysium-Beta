//! Ducker — DAW.
pub const CURVES: [&str; 7] = [
    "Классика",
    "Линейная",
    "Резкая",
    "Медленная",
    "S-кривая",
    "Гейт",
    "Дыхание",
];

pub fn curve(kind: usize, t: f32) -> f32 {
    let t = t.clamp(0.0, 1.0);
    match kind {
        1 => t,
        2 => t.powf(0.4),
        3 => t * t,
        4 => t * t * (3.0 - 2.0 * t),
        5 => {
            if t < 0.85 {
                0.0
            } else {
                (t - 0.85) / 0.15
            }
        }
        6 => 0.5 - 0.5 * (std::f32::consts::PI * t).cos(),
        _ => 1.0 - (1.0 - t) * (1.0 - t),
    }
}

pub fn gain_at(p: &[f32], phase: f32) -> f32 {
    let depth = p[1].clamp(0.0, 1.0);
    let ret = p[2].clamp(0.05, 1.0);
    let kind = (p[4].round().max(0.0) as usize).min(CURVES.len() - 1);
    1.0 - depth * (1.0 - curve(kind, phase / ret))
}

use super::fx_pro::{Bq, butter};

#[derive(Default)]
pub struct Ducker {
    free: f64,
    since: f64,
    env: f32,
    armed: bool,
    gain: f32,
    xo: [[Bq; 4]; 2],
}

impl Ducker {
    #[allow(clippy::too_many_arguments)]
    pub fn process(
        &mut self,
        l: &mut [f32],
        r: &mut [f32],
        sr: f32,
        tempo: f64,
        song: Option<f64>,
        key: Option<(&[f32], &[f32])>,
        p: [f32; super::model::NP],
        mix: f32,
    ) {
        if self.gain == 0.0 {
            self.gain = 1.0;
            self.since = 1.0e9;
        }
        let rate = f64::from(p[0].max(0.0625));
        let per = tempo / 60.0 / f64::from(sr);
        let att = if p[5] <= 0.0 {
            1.0
        } else {
            1.0 - (-1.0 / (p[5] * 0.001 * sr)).exp()
        };
        let offset = f64::from(p[6].clamp(0.0, 0.5));
        let thr = 10f32.powf(p[7].min(0.0) / 20.0);
        let band = p[8];
        let split = (band > 20.0).then(|| butter(band, sr));
        let env_rel = (-1.0 / (0.03 * sr)).exp();
        let use_key = p[3] >= 0.5 && key.is_some();
        let base = song.unwrap_or(self.free);
        for i in 0..l.len() {
            let phase = if use_key {
                let (kl, kr) = key.unwrap_or((&[], &[]));
                let lvl = kl
                    .get(i)
                    .copied()
                    .unwrap_or(0.0)
                    .abs()
                    .max(kr.get(i).copied().unwrap_or(0.0).abs());
                self.env = if lvl > self.env {
                    lvl
                } else {
                    lvl + (self.env - lvl) * env_rel
                };
                if self.armed && self.env > thr {
                    self.since = 0.0;
                    self.armed = false;
                } else if self.env < thr * 0.5 {
                    self.armed = true;
                }
                self.since += per;
                (self.since / rate).min(1.0) as f32
            } else {
                let b = base + i as f64 * per;
                ((b / rate) - offset).rem_euclid(1.0) as f32
            };
            let want = gain_at(&p, phase);
            self.gain = if want < self.gain {
                self.gain + (want - self.gain) * att
            } else {
                want
            };
            let (x, y) = (l[i], r[i]);
            let (wx, wy) = if let Some((lo, hi)) = &split {
                let mut out = [0.0f32; 2];
                for (ch, v) in [x, y].into_iter().enumerate() {
                    let b = &mut self.xo[ch];
                    let l1 = b[0].tick(v, lo);
                    let low = b[1].tick(l1, lo);
                    let h1 = b[2].tick(v, hi);
                    let high = b[3].tick(h1, hi);
                    out[ch] = high + low * self.gain;
                }
                (out[0], out[1])
            } else {
                (x * self.gain, y * self.gain)
            };
            l[i] = x + (wx - x) * mix;
            r[i] = y + (wy - y) * mix;
        }
        self.free = base + l.len() as f64 * per;
    }
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::super::limiter::tests::run;

    fn tone(hz: f32, n: usize) -> Vec<f32> {
        (0..n)
            .map(|i| 0.5 * (std::f32::consts::TAU * hz * i as f32 / 48_000.0).sin())
            .collect()
    }

    fn rms(x: &[f32]) -> f32 {
        (x.iter().map(|v| v * v).sum::<f32>() / x.len().max(1) as f32).sqrt()
    }

    #[test]
    fn the_curve_dips_on_the_beat_and_returns() {
        let mut l = vec![0.5f32; 96_000];
        let mut r = l.clone();
        run(
            "pump",
            json!({"rate": 1.0, "depth": 1.0, "shape": 0.6, "curve": 0, "attack": 1.0}),
            &mut l,
            &mut r,
        );

        let early = l[24_000 + 1_000];
        let late = l[24_000 + 20_000];
        assert!(early < 0.15, "в начале доли не провалилось: {early}");
        assert!(late > 0.48, "к концу доли не вернулось: {late}");
    }

    #[test]
    fn the_dip_has_an_attack_not_a_click() {
        let mut l = vec![0.5f32; 72_000];
        let mut r = l.clone();
        run(
            "pump",
            json!({"rate": 1.0, "depth": 1.0, "shape": 0.5, "attack": 2.0}),
            &mut l,
            &mut r,
        );
        let jump = l
            .windows(2)
            .skip(100)
            .map(|w| (w[1] - w[0]).abs())
            .fold(0.0f32, f32::max);
        assert!(jump < 0.02, "скачок {jump}");
    }

    #[test]
    fn the_low_band_mode_leaves_the_top_alone() {
        let duck = |hz: f32| {
            let src = tone(hz, 48_000);
            let (mut l, mut r) = (src.clone(), src.clone());
            run(
                "pump",
                json!({"rate": 1.0, "depth": 1.0, "shape": 0.5, "band": 150.0}),
                &mut l,
                &mut r,
            );

            rms(&l[24_500..27_000]) / rms(&src[24_500..27_000])
        };
        assert!(duck(60.0) < 0.3, "бас не давится: {}", duck(60.0));
        assert!(duck(8_000.0) > 0.9, "верх давится: {}", duck(8_000.0));
    }

    #[test]
    fn every_curve_runs_from_the_floor_to_full() {
        for k in 0..super::CURVES.len() {
            assert!(
                super::curve(k, 0.0) < 0.01 && super::curve(k, 1.0) > 0.99,
                "кривая {k}"
            );
        }
    }
}
