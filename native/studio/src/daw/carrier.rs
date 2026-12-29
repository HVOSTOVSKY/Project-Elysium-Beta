//! Carrier — DAW.
use super::model::NP;
use std::f32::consts::TAU;

pub struct Carrier {
    rate: f32,
    ring: Vec<[f32; 2]>,
    head: usize,
    phase: [f32; 2],
    tone: [f32; 2],
    sub: [[f32; 2]; 2],
    delta_sub: [f32; 2],
    sample_clock: f32,
    held: [f32; 2],
    click: f32,
    rng: u32,
}

impl Carrier {
    pub fn new(sr: u32) -> Self {
        Self {
            rate: sr.max(1) as f32,
            ring: vec![[0.; 2]; (sr as usize / 80 + 4).max(4)],
            head: 0,
            phase: [0.; 2],
            tone: [0.; 2],
            sub: [[0.; 2]; 2],
            delta_sub: [0.; 2],
            sample_clock: 1.,
            held: [0.; 2],
            click: 0.,
            rng: 0x54d1_6b81,
        }
    }

    fn random(&mut self) -> f32 {
        self.rng ^= self.rng << 13;
        self.rng ^= self.rng >> 17;
        self.rng ^= self.rng << 5;
        (self.rng >> 8) as f32 / 8_388_608. - 1.
    }

    fn delayed(&self, delay: f32) -> [f32; 2] {
        let n = self.ring.len();
        let whole = delay as usize;
        let frac = delay - whole as f32;
        let a = (self.head + n - whole) % n;
        let b = (a + n - 1) % n;
        std::array::from_fn(|i| self.ring[a][i] + frac * (self.ring[b][i] - self.ring[a][i]))
    }

    pub fn process(&mut self, l: &mut [f32], r: &mut [f32], p: &[f32; NP], mix: f32) {
        let mode = p[0].round().clamp(0., 2.) as u8;
        let wear = p[1].clamp(0., 1.);
        let motion = p[2].clamp(0., 1.);
        let noise = p[3].clamp(0., 1.);
        let protect = p[4].clamp(0., self.rate * 0.45);
        let mix = mix.clamp(0., 1.);
        let tape = mode == 1;
        let cutoff = 18_000. * (if tape { 0.13_f32 } else { 0.22_f32 }).powf(wear);
        let filter = 1. - (-TAU * cutoff.min(self.rate * 0.45) / self.rate).exp();
        let split = 1. - (-TAU * protect / self.rate).exp();
        let slow_step = (if tape { 0.83 } else { 33.333 / 60. }) / self.rate;
        let fast_step = (if tape { 6.7 } else { 3.1 }) / self.rate;
        let depth = self.rate * motion * (if tape { 0.0045 } else { 0.0028 });
        let steps = 2.0_f32.powf((15. - 11. * wear).round());
        let digital_rate = (1.0 / 16.0_f32).powf(motion);
        let click_chance = 2. * (3. + 22. * wear) / self.rate;

        for (left, right) in l.iter_mut().zip(r) {
            let dry = [*left, *right];

            let mut source = dry;
            if protect > 0. {
                for ch in 0..2 {
                    for stage in &mut self.sub {
                        stage[ch] += split * (source[ch] - stage[ch]);
                        source[ch] -= stage[ch];
                    }
                }
            }
            self.ring[self.head] = source;
            let mut wet;
            if mode == 2 {
                if self.sample_clock >= 1. {
                    self.sample_clock -= 1.;
                    self.held = source.map(|x| {
                        if wear > 0. {
                            (x * steps).round() / steps
                        } else {
                            x
                        }
                    });
                }
                self.sample_clock += digital_rate;
                wet = self.held;
            } else {
                let wow = (TAU * self.phase[0]).sin();
                let flutter = (TAU * self.phase[1]).sin();
                wet = self.delayed(depth * (1. + 0.85 * wow + 0.15 * flutter).max(0.));
                let mid = (wet[0] + wet[1]) * 0.5;
                for (ch, x) in wet.iter_mut().enumerate() {
                    *x += (mid - *x) * wear * if tape { 0.35 } else { 0.65 };
                    self.tone[ch] += filter * (*x - self.tone[ch]);
                    *x += wear * (self.tone[ch] - *x);
                    if tape {
                        let sat = (*x * (1. + 3. * wear)).tanh() / (1. + 1.6 * wear);
                        *x += wear * (sat - *x);
                    }
                }
                self.phase[0] = (self.phase[0] + slow_step).fract();
                self.phase[1] = (self.phase[1] + fast_step).fract();
            }
            self.head = (self.head + 1) % self.ring.len();

            if noise > 0. {
                if mode == 0 && self.random() + 1. < click_chance {
                    self.click = self.random() * (0.04 + 0.15 * wear);
                }
                for x in &mut wet {
                    let floor = match mode {
                        0 => self.click + 0.008 * self.random(),
                        1 => 0.035 * self.random(),
                        _ => self.random() / steps.max(64.),
                    };
                    *x += noise * floor;
                }
            }
            self.click *= 0.58;
            let mut delta = [wet[0] - source[0], wet[1] - source[1]];
            if protect > 0. {
                for (ch, x) in delta.iter_mut().enumerate() {
                    self.delta_sub[ch] += split * (*x - self.delta_sub[ch]);
                    *x -= self.delta_sub[ch];
                }
            }
            *left += mix * delta[0];
            *right += mix * delta[1];
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const RATE: u32 = 48_000;

    fn settings(mode: usize, wear: f32, motion: f32, noise: f32, protect: f32) -> [f32; NP] {
        let mut p = [0.; NP];
        p[..5].copy_from_slice(&[mode as f32, wear, motion, noise, protect]);
        p
    }

    fn render(input: &[f32], p: &[f32; NP], mix: f32, block: usize) -> Vec<f32> {
        let mut fx = Carrier::new(RATE);
        let (mut l, mut r) = (input.to_vec(), input.to_vec());
        for (l, r) in l.chunks_mut(block).zip(r.chunks_mut(block)) {
            fx.process(l, r, p, mix);
        }
        l
    }

    fn tone(hz: f32) -> Vec<f32> {
        (0..16_384)
            .map(|i| 0.4 * (std::f32::consts::TAU * hz * i as f32 / RATE as f32).sin())
            .collect()
    }

    fn error(a: &[f32], b: &[f32]) -> f32 {
        a.iter()
            .zip(b)
            .skip(1024)
            .map(|(a, b)| (a - b).powi(2))
            .sum::<f32>()
            / (a.len() - 1024) as f32
    }

    #[test]
    fn each_medium_has_a_distinct_sound_and_dry_mix_is_exact() {
        let dry = tone(1373.);
        let renders: Vec<_> = (0..3)
            .map(|m| {
                let p = settings(m, 0.85, 0.7, 0., 0.);
                assert_eq!(render(&dry, &p, 0., 64), dry);
                let wet = render(&dry, &p, 1., 64);
                assert!(error(&dry, &wet) > 0.0001);
                wet
            })
            .collect();
        for (i, j) in [(0, 1), (1, 2), (0, 2)] {
            assert!(error(&renders[i], &renders[j]) > 0.0001);
        }
    }

    #[test]
    fn no_noise_means_silence_even_at_maximum_wear() {
        let silence = vec![0.; 8192];
        for m in 0..3 {
            assert_eq!(
                render(&silence, &settings(m, 1., 1., 0., 145.), 1., 49),
                silence
            );
            assert!(
                render(&silence, &settings(m, 1., 1., 1., 145.), 1., 49)
                    .iter()
                    .any(|x| x.abs() > 0.001)
            );
        }
    }

    #[test]
    fn sub_protection_preserves_bass_and_noise_is_block_invariant() {
        let bass = tone(38.);
        for m in 0..3 {
            let exposed = render(&bass, &settings(m, 1., 1., 0., 0.), 1., 64);
            let protected = render(&bass, &settings(m, 1., 1., 0., 165.), 1., 64);
            assert!(error(&bass, &protected) < 0.18 * error(&bass, &exposed));
            let p = settings(m, 0.8, 0.5, 0.7, 120.);
            assert_eq!(render(&bass, &p, 1., 96), render(&bass, &p, 1., 311));
        }
    }
}
