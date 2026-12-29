
use super::forge::fft::fft;

#[derive(Default)]
pub struct Audio {
    pub l: Vec<f32>,
    pub r: Vec<f32>,
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Op {
    Trim,
    Cut,
    Silence,
    FadeIn,
    FadeOut,
    Normalize,
    Reverse,
    Gain(f32),
    Denoise,
}

pub const MENU: [(&str, Op); 10] = [
    ("Оставить только выделение", Op::Trim),
    ("Вырезать выделение", Op::Cut),
    ("Тишина в выделении", Op::Silence),
    ("Нарастание (fade in) на выделении", Op::FadeIn),
    ("Затухание (fade out) на выделении", Op::FadeOut),
    ("Нормализовать (−0,3 дБ)", Op::Normalize),
    ("Развернуть выделение", Op::Reverse),
    ("Громче на 3 дБ", Op::Gain(3.0)),
    ("Тише на 3 дБ", Op::Gain(-3.0)),
    ("Убрать шум (выделение — образец шума)", Op::Denoise),
];

impl Audio {
    fn len(&self) -> usize {
        self.l.len().min(self.r.len())
    }

    pub fn apply(&mut self, op: Op, a: f64, b: f64) -> f64 {
        let n = self.len();
        let (lo, hi) = (a.min(b).clamp(0.0, 1.0), a.max(b).clamp(0.0, 1.0));
        let (s, e) = ((lo * n as f64) as usize, ((hi * n as f64) as usize).min(n));
        let whole = e <= s;
        let (s, e) = if whole { (0, n) } else { (s, e) };
        match op {
            Op::Trim => {
                self.l = self.l[s..e].to_vec();
                self.r = self.r[s..e].to_vec();
            }
            Op::Cut => {
                if !whole {
                    self.l.drain(s..e);
                    self.r.drain(s..e);
                }
            }
            Op::Silence => {
                self.l[s..e].fill(0.0);
                self.r[s..e].fill(0.0);
            }
            Op::FadeIn | Op::FadeOut => {
                let m = (e - s).max(1) as f32;
                for k in s..e {
                    let t = (k - s) as f32 / m;
                    let g = if op == Op::FadeIn {
                        (t * std::f32::consts::FRAC_PI_2).sin()
                    } else {
                        (t * std::f32::consts::FRAC_PI_2).cos()
                    };
                    self.l[k] *= g;
                    self.r[k] *= g;
                }
            }
            Op::Normalize => {
                let peak = self.l[s..e]
                    .iter()
                    .chain(&self.r[s..e])
                    .fold(0.0f32, |m, x| m.max(x.abs()));
                if peak > 1e-6 {
                    let g = 10f32.powf(-0.3 / 20.0) / peak;
                    self.l[s..e]
                        .iter_mut()
                        .chain(self.r[s..e].iter_mut())
                        .for_each(|x| *x *= g);
                }
            }
            Op::Reverse => {
                self.l[s..e].reverse();
                self.r[s..e].reverse();
            }
            Op::Gain(db) => {
                let g = 10f32.powf(db / 20.0);
                self.l[s..e]
                    .iter_mut()
                    .chain(self.r[s..e].iter_mut())
                    .for_each(|x| *x *= g);
            }
            Op::Denoise => {
                if !whole {
                    let print_l = profile(&self.l[s..e]);
                    let print_r = profile(&self.r[s..e]);
                    self.l = subtract(&self.l, &print_l);
                    self.r = subtract(&self.r, &print_r);
                }
            }
        }
        if n == 0 {
            1.0
        } else {
            self.len() as f64 / n as f64
        }
    }
}

const N: usize = 2048;
const HOP: usize = N / 4;

fn hann() -> Vec<f64> {
    (0..N)
        .map(|i| 0.5 - 0.5 * (2.0 * std::f64::consts::PI * i as f64 / N as f64).cos())
        .collect()
}

fn profile(x: &[f32]) -> Vec<f64> {
    let w = hann();
    let mut sum = vec![0.0; N / 2 + 1];
    let mut frames = 0;
    let mut at = 0;
    while at + N <= x.len().max(N) {
        let (mut re, mut im) = (vec![0.0; N], vec![0.0; N]);
        for i in 0..N {
            re[i] = x.get(at + i).copied().unwrap_or(0.0) as f64 * w[i];
        }
        fft(&mut re, &mut im, false);
        for k in 0..=N / 2 {
            sum[k] += (re[k] * re[k] + im[k] * im[k]).sqrt();
        }
        frames += 1;
        at += HOP;
        if x.len() < N {
            break;
        }
    }
    sum.iter().map(|v| v / frames.max(1) as f64).collect()
}

fn subtract(x: &[f32], noise: &[f64]) -> Vec<f32> {
    let w = hann();
    let mut out = vec![0.0f64; x.len() + N];
    let mut norm = vec![0.0f64; x.len() + N];
    let mut at = 0;
    while at < x.len() {
        let (mut re, mut im) = (vec![0.0; N], vec![0.0; N]);
        for i in 0..N {
            re[i] = x.get(at + i).copied().unwrap_or(0.0) as f64 * w[i];
        }
        fft(&mut re, &mut im, false);
        for k in 0..N {
            let bin = if k <= N / 2 { k } else { N - k };
            let mag = (re[k] * re[k] + im[k] * im[k]).sqrt();
            let keep = if mag > 1e-12 {
                ((mag - 1.5 * noise[bin]) / mag).max(0.063)
            } else {
                0.0
            };
            re[k] *= keep;
            im[k] *= keep;
        }
        fft(&mut re, &mut im, true);
        for i in 0..N {
            out[at + i] += re[i] * w[i];
            norm[at + i] += w[i] * w[i];
        }
        at += HOP;
    }
    (0..x.len())
        .map(|i| {
            if norm[i] > 1e-6 {
                (out[i] / norm[i]) as f32
            } else {
                0.0
            }
        })
        .collect()
}

pub fn save(audio: &Audio, sr: u32, name: &str) -> Result<String, String> {
    let root = super::model::samples_root();
    let dir = root.join("Правки");
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let stem: String = name
        .chars()
        .map(|c| if c == '/' || c == '\\' { '-' } else { c })
        .collect();
    let mut k = 1;
    let path = loop {
        let p = dir.join(format!("{stem}-{k}.wav"));
        if !p.exists() {
            break p;
        }
        k += 1;
    };
    let spec = hound::WavSpec {
        channels: 2,
        sample_rate: sr,
        bits_per_sample: 32,
        sample_format: hound::SampleFormat::Float,
    };
    let mut w = hound::WavWriter::create(&path, spec).map_err(|e| e.to_string())?;
    for i in 0..audio.len() {
        w.write_sample(audio.l[i]).map_err(|e| e.to_string())?;
        w.write_sample(audio.r[i]).map_err(|e| e.to_string())?;
    }
    w.finalize().map_err(|e| e.to_string())?;
    Ok(path
        .strip_prefix(&root)
        .map(|p| p.to_string_lossy().to_string())
        .unwrap_or_else(|_| path.to_string_lossy().to_string()))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tone(n: usize) -> Audio {
        let l: Vec<f32> = (0..n).map(|i| (i as f32 * 0.05).sin() * 0.5).collect();
        Audio { r: l.clone(), l }
    }

    #[test]
    fn trim_cut_and_fades() {
        let mut a = tone(1000);
        assert!((a.apply(Op::Trim, 0.25, 0.75) - 0.5).abs() < 1e-9);
        assert_eq!(a.l.len(), 500);
        let mut b = tone(1000);
        b.apply(Op::Cut, 0.0, 0.1);
        assert_eq!(b.l.len(), 900);
        let mut c = tone(1000);
        c.apply(Op::FadeIn, 0.0, 0.5);
        assert_eq!(c.l[0], 0.0);
        assert!(
            (c.l[700] - tone(1000).l[700]).abs() < 1e-9,
            "за выделением не тронуто"
        );
        let mut d = tone(1000);
        d.apply(Op::Normalize, 0.0, 0.0);
        let peak = d.l.iter().fold(0.0f32, |m, x| m.max(x.abs()));
        assert!((peak - 0.966).abs() < 0.01, "{peak}");
    }

    #[test]
    fn denoise_keeps_the_tone_and_drops_the_hiss() {
        let n = 48_000;
        let mut r = 1u32;
        let mut hiss = || {
            r ^= r << 13;
            r ^= r >> 17;
            r ^= r << 5;
            (r as f32 / u32::MAX as f32 - 0.5) * 0.05
        };
        let l: Vec<f32> = (0..n)
            .map(|i| {
                hiss()
                    + if i > n / 4 {
                        (i as f32 * 0.0577).sin() * 0.4
                    } else {
                        0.0
                    }
            })
            .collect();
        let mut a = Audio { r: l.clone(), l };
        let rms = |x: &[f32]| (x.iter().map(|v| v * v).sum::<f32>() / x.len() as f32).sqrt();
        let before_noise = rms(&a.l[2_000..10_000]);
        let before_tone = rms(&a.l[30_000..40_000]);
        a.apply(Op::Denoise, 0.0, 0.25);
        let after_noise = rms(&a.l[2_000..10_000]);
        let after_tone = rms(&a.l[30_000..40_000]);
        assert!(
            after_noise < before_noise * 0.25,
            "шум {before_noise} → {after_noise}"
        );
        assert!(
            after_tone > before_tone * 0.85,
            "тон {before_tone} → {after_tone}"
        );
    }
}
