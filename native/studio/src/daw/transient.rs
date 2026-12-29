//! Transient — DAW.
use super::fx::Split;

pub struct Transient {
    split: Split,
    fast: [f32; 3],
    slow: [f32; 3],
    gain: [f32; 3],
    k: Option<(u32, [f32; 4], f32)>,
}

impl Default for Transient {
    fn default() -> Self {
        Transient {
            split: Split::new(48_000),
            fast: [0.0; 3],
            slow: [0.0; 3],
            gain: [1.0; 3],
            k: None,
        }
    }
}

fn coef(sr: f32, ms: f32) -> f32 {
    1.0 - (-1.0 / (ms * 0.001 * sr).max(1.0)).exp()
}

impl Transient {
    pub fn process(
        &mut self,
        l: &mut [f32],
        r: &mut [f32],
        sr: f32,
        p: [f32; super::model::NP],
        mix: f32,
    ) {
        let srk = sr as u32;
        if self.k.is_none_or(|(s, _, _)| s != srk) {
            self.split = Split::new(srk);
            self.k = Some((
                srk,
                [
                    coef(sr, 0.5),
                    coef(sr, 30.0),
                    coef(sr, 25.0),
                    coef(sr, 250.0),
                ],
                coef(sr, 1.0),
            ));
        }
        let Some((_, [fa, fr, sa, srel], smooth)) = self.k else {
            return;
        };
        let (f1, f2) = (p[0], p[1].max(p[0] * 1.2));
        let att = [p[2], p[4], p[6]];
        let sus = [p[3], p[5], p[7]];
        let out = 10f32.powf(p[8] / 20.0);
        let flat = att.iter().chain(sus.iter()).all(|v| v.abs() < 1e-4);
        for (x, y) in l.iter_mut().zip(r.iter_mut()) {
            let (la, lb, lc) = self.split.tick(0, *x, f1, f2);
            let (ra, rb, rc) = self.split.tick(1, *y, f1, f2);
            let bands = [(la, ra), (lb, rb), (lc, rc)];
            let (mut ol, mut or) = (0.0f32, 0.0f32);
            for (b, &(bl, br)) in bands.iter().enumerate() {
                let level = bl.abs().max(br.abs());
                let f = &mut self.fast[b];
                *f += (level - *f) * if level > *f { fa } else { fr };
                let s = &mut self.slow[b];
                *s += (level - *s) * if level > *s { sa } else { srel };
                let target = if flat {
                    1.0
                } else {
                    let ratio = (self.fast[b] + 1e-6) / (self.slow[b] + 1e-6);
                    let g = if ratio > 1.0 {
                        ratio.powf(att[b] * 1.5)
                    } else {
                        ratio.powf(-sus[b] * 1.5)
                    };
                    g.clamp(0.06, 8.0)
                };
                self.gain[b] += (target - self.gain[b]) * smooth;
                ol += bl * self.gain[b];
                or += br * self.gain[b];
            }
            *x += (ol * out - *x) * mix;
            *y += (or * out - *y) * mix;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::daw::model::NP;

    fn hits() -> Vec<f32> {
        (0..48_000)
            .map(|i| {
                let t = (i % 12_000) as f32 / 48_000.0;
                (std::f32::consts::TAU * 80.0 * t).sin() * (-t * 9.0).exp() * 0.5
                    + if i % 12_000 < 48 { 0.6 } else { 0.0 }
            })
            .collect()
    }

    fn run(att: f32, sus: f32) -> Vec<f32> {
        let mut p = [0.0f32; NP];
        p[0] = 200.0;
        p[1] = 3000.0;
        for b in 0..3 {
            p[2 + b * 2] = att;
            p[3 + b * 2] = sus;
        }
        let mut t = Transient::default();
        let mut l = hits();
        let mut r = l.clone();
        t.process(&mut l, &mut r, 48_000.0, p, 1.0);
        l
    }

    fn tail_energy(x: &[f32]) -> f32 {
        (1..4)
            .map(|k| {
                x[k * 12_000 + 4_000..k * 12_000 + 11_000]
                    .iter()
                    .map(|v| v * v)
                    .sum::<f32>()
            })
            .sum()
    }

    fn crest(x: &[f32]) -> f32 {
        let tail = &x[12_000..];
        let peak = tail.iter().fold(0.0f32, |m, v| m.max(v.abs()));
        let rms = (tail.iter().map(|v| v * v).sum::<f32>() / tail.len() as f32).sqrt();
        peak / rms
    }

    #[test]
    fn neutral_knobs_pass_the_sound_through() {
        let dry = hits();
        let wet = run(0.0, 0.0);

        let e = |x: &[f32]| x.iter().map(|v| v * v).sum::<f32>();
        assert!((e(&wet) / e(&dry) - 1.0).abs() < 0.05);
    }

    #[test]
    fn punch_sharpens_and_sustain_cut_dries_the_tail() {
        assert!(
            crest(&run(0.8, 0.0)) > crest(&run(0.0, 0.0)) * 1.15,
            "атака не добавила удара"
        );
        assert!(
            tail_energy(&run(0.0, -0.8)) < tail_energy(&run(0.0, 0.0)) * 0.7,
            "хвост не стал короче"
        );
    }
}
