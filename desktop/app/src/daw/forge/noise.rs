
use std::collections::HashMap;
use std::f32::consts::{PI, TAU};
use std::path::PathBuf;
use std::sync::{Arc, Mutex, OnceLock};

pub const SR: f32 = 48000.0;

pub const NOISES: [(&str, &str); 14] = [
    ("white", "White"),
    ("pink", "Pink"),
    ("brown", "Brown"),
    ("vinyl", "Vinyl"),
    ("tape", "Tape Hiss"),
    ("rain", "Rain"),
    ("wind", "Wind"),
    ("digital", "Digital"),
    ("geiger", "Geiger"),
    ("hum", "AC Hum"),
    ("noise1", "User 1"),
    ("noise2", "User 2"),
    ("noise3", "User 3"),
    ("noise4", "User 4"),
];

pub const GRAINS: [(&str, &str); 14] = [
    ("choir", "Choir"),
    ("bell", "Bell"),
    ("metal", "Metal"),
    ("string", "String"),
    ("glass", "Glass"),
    ("rain", "Rain"),
    ("wind", "Wind"),
    ("vinyl", "Vinyl"),
    ("grain1", "User 1"),
    ("grain2", "User 2"),
    ("grain3", "User 3"),
    ("grain4", "User 4"),
    ("grain5", "User 5"),
    ("grain6", "User 6"),
];

pub fn user_path(name: &str) -> PathBuf {
    let home = super::super::model::music_root();
    match name.strip_prefix("noise") {
        Some(n) => home.join(format!("noises/user{n}.wav")),
        None => home.join(format!(
            "grains/user{}.wav",
            name.trim_start_matches("grain")
        )),
    }
}

struct Rng(u32);

impl Rng {
    fn next(&mut self) -> f32 {
        self.0 ^= self.0 << 13;
        self.0 ^= self.0 >> 17;
        self.0 ^= self.0 << 5;
        self.0 as f32 / u32::MAX as f32 * 2.0 - 1.0
    }
    fn unit(&mut self) -> f32 {
        0.5 + 0.5 * self.next()
    }
}

fn normalize(v: &mut [f32], peak: f32) {
    let m = v.iter().fold(0.0f32, |a, x| a.max(x.abs()));
    if m > 1e-9 {
        for x in v.iter_mut() {
            *x *= peak / m;
        }
    }
}

struct Bp {
    z1: f32,
    z2: f32,
}

impl Bp {
    fn tick(&mut self, x: f32, f: f32, q: f32) -> f32 {
        let w = TAU * f / SR;
        let r = (-w / (2.0 * q)).exp();
        let y = x * (1.0 - r) + 2.0 * r * w.cos() * self.z1 - r * r * self.z2;
        self.z2 = self.z1;
        self.z1 = y;
        y
    }
}

fn generate(name: &str) -> Vec<f32> {
    let n = (SR * 3.0) as usize;
    let mut r = Rng(0x9e37_79b9
        ^ name
            .bytes()
            .fold(0u32, |a, b| a.wrapping_mul(31).wrapping_add(b as u32)));
    let mut v = vec![0.0f32; n];
    match name {
        "white" => v.iter_mut().for_each(|x| *x = r.next()),
        "pink" => {
            let mut b = [0.0f32; 7];
            for x in v.iter_mut() {
                let w = r.next();
                b[0] = 0.99886 * b[0] + w * 0.0555179;
                b[1] = 0.99332 * b[1] + w * 0.0750759;
                b[2] = 0.96900 * b[2] + w * 0.153_852;
                b[3] = 0.86650 * b[3] + w * 0.3104856;
                b[4] = 0.55000 * b[4] + w * 0.5329522;
                b[5] = -0.7616 * b[5] - w * 0.0168980;
                *x = b.iter().sum::<f32>() + b[6] + w * 0.5362;
                b[6] = w * 0.115926;
            }
        }
        "brown" => {
            let mut s = 0.0f32;
            for x in v.iter_mut() {
                s = (s + 0.02 * r.next()) * 0.998;
                *x = s;
            }
        }
        "vinyl" => {
            let mut hp = 0.0f32;
            let mut click = 0.0f32;
            for (i, x) in v.iter_mut().enumerate() {
                let w = r.next();
                hp += (w - hp) * 0.2;
                if r.unit() < 9.0 / SR {
                    click = r.next() * (0.3 + 0.7 * r.unit());
                }
                click *= 0.92;
                *x = 0.08 * (w - hp) + click + 0.02 * (TAU * 33.0 * i as f32 / SR).sin();
            }
        }
        "tape" => {
            let mut lp = 0.0f32;
            for (i, x) in v.iter_mut().enumerate() {
                let w = r.next();
                lp += (w - lp) * 0.5;
                let flutter = 1.0
                    + 0.25 * (TAU * 0.7 * i as f32 / SR).sin()
                    + 0.1 * (TAU * 5.3 * i as f32 / SR).sin();
                *x = (w - lp) * flutter;
            }
        }
        "rain" => {
            let mut drops: Vec<(f32, f32, Bp)> = Vec::new();
            for x in v.iter_mut() {
                if r.unit() < 400.0 / SR {
                    drops.push((
                        0.2 + 0.8 * r.unit(),
                        1500.0 + 4500.0 * r.unit(),
                        Bp { z1: 0.0, z2: 0.0 },
                    ));
                }
                let mut y = 0.04 * r.next();
                for d in drops.iter_mut() {
                    y += d.2.tick(d.0 * r.next(), d.1, 12.0);
                    d.0 *= 0.993;
                }
                drops.retain(|d| d.0 > 0.002);
                *x = y;
            }
        }
        "wind" => {
            let mut bp = Bp { z1: 0.0, z2: 0.0 };
            for (i, x) in v.iter_mut().enumerate() {
                let t = i as f32 / SR;
                let f =
                    500.0 + 350.0 * (TAU * 0.13 * t).sin() + 200.0 * (TAU * 0.31 * t + 1.0).sin();
                let gust = 0.5 + 0.5 * (TAU * 0.21 * t).sin().powi(2);
                *x = bp.tick(r.next(), f, 4.0) * gust;
            }
        }
        "digital" => {
            let mut hold = 0.0f32;
            let mut left = 0usize;
            for x in v.iter_mut() {
                if left == 0 {
                    hold = (r.next() * 8.0).round() / 8.0;
                    left = 1 + (r.unit() * 60.0) as usize;
                }
                left -= 1;
                *x = hold;
            }
        }
        "geiger" => {
            let mut c = 0.0f32;
            for x in v.iter_mut() {
                if r.unit() < 40.0 / SR {
                    c = if r.next() > 0.0 { 1.0 } else { -1.0 } * (0.4 + 0.6 * r.unit());
                }
                *x = c;
                c *= 0.55;
            }
        }
        "hum" => {
            let ph: Vec<f32> = (0..40).map(|_| r.unit() * TAU).collect();
            for (i, x) in v.iter_mut().enumerate() {
                let t = i as f32 / SR;
                let am = 1.0 + 0.15 * (TAU * 0.4 * t).sin();
                let mut y = 0.0;
                for (k, p) in ph.iter().enumerate() {
                    let h = (k + 1) as f32;
                    y += (TAU * 50.0 * h * t + p).sin() / h.powf(0.8);
                }
                *x = y * am + 0.08 * r.next();
            }
        }
        "choir" => {
            let mut bps: Vec<Bp> = (0..3).map(|_| Bp { z1: 0.0, z2: 0.0 }).collect();
            let mut ph = [0.0f32; 5];
            for (i, x) in v.iter_mut().enumerate() {
                let t = i as f32 / n as f32;
                let mut saw = 0.0;
                for (k, p) in ph.iter_mut().enumerate() {
                    *p = (*p + 220.0 * (1.0 + (k as f32 - 2.0) * 0.004) / SR).fract();
                    saw += 2.0 * *p - 1.0;
                }
                let f = [
                    800.0 + (500.0 - 800.0) * t,
                    1150.0 + (900.0 - 1150.0) * t,
                    2900.0 + (2600.0 - 2900.0) * t,
                ];
                *x = bps[0].tick(saw, f[0], 8.0)
                    + 0.6 * bps[1].tick(saw, f[1], 9.0)
                    + 0.3 * bps[2].tick(saw, f[2], 10.0);
            }
        }
        "bell" => {
            for (i, x) in v.iter_mut().enumerate() {
                let t = i as f32 / SR;
                let env = (-t * 1.2).exp();
                *x = env * (TAU * 440.0 * t + 4.0 * env * (TAU * 1540.0 * t).sin()).sin();
            }
        }
        "metal" => {
            let parts = [
                (220.0, 1.0, 0.8),
                (531.0, 0.7, 1.4),
                (872.0, 0.5, 2.0),
                (1243.0, 0.45, 2.8),
                (1817.0, 0.3, 3.5),
                (2652.0, 0.2, 5.0),
            ];
            for (i, x) in v.iter_mut().enumerate() {
                let t = i as f32 / SR;
                *x = parts
                    .iter()
                    .map(|(f, a, d)| a * (-t * d).exp() * (TAU * f * t).sin())
                    .sum();
            }
        }
        "string" => {
            let len = (SR / 110.0) as usize;
            let mut line: Vec<f32> = (0..len).map(|_| r.next()).collect();
            let mut at = 0;
            for x in v.iter_mut() {
                let nxt = (at + 1) % len;
                let y = 0.4985 * (line[at] + line[nxt]);
                *x = line[at];
                line[at] = y;
                at = nxt;
            }
        }
        "glass" => {
            for (i, x) in v.iter_mut().enumerate() {
                let t = i as f32 / SR;
                *x = (TAU * 1320.0 * t).sin() * (0.6 + 0.4 * (TAU * 2.0 * t).sin())
                    + 0.5 * (TAU * 1983.0 * t).sin() * (-t * 0.8).exp()
                    + 0.3 * (TAU * 2647.0 * t + PI / 3.0).sin();
            }
        }
        _ => v.iter_mut().for_each(|x| *x = r.next()),
    }
    let mean = v.iter().sum::<f32>() / n as f32;
    v.iter_mut().for_each(|x| *x -= mean);
    normalize(&mut v, 0.89);
    v
}

pub fn read_wav(path: &std::path::Path) -> Result<Vec<f32>, String> {
    let (_, mut out) = super::audio::decode(path, Some(SR as u32))?;
    out.truncate((SR * 20.0) as usize);
    normalize(&mut out, 0.89);
    Ok(out)
}

static CACHE: OnceLock<Mutex<HashMap<String, Arc<Vec<f32>>>>> = OnceLock::new();

pub fn get(name: &str) -> Arc<Vec<f32>> {
    let cache = CACHE.get_or_init(|| Mutex::new(HashMap::new()));
    if let Some(b) = cache.lock().unwrap_or_else(|e| e.into_inner()).get(name) {
        return b.clone();
    }
    let buf = if name.starts_with("noise") || name.starts_with("grain") {
        read_wav(&user_path(name)).unwrap_or_else(|_| generate("white"))
    } else {
        generate(name)
    };
    let buf = Arc::new(buf);
    cache
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .entry(name.to_string())
        .or_insert(buf)
        .clone()
}

pub type Recording = super::slots::Pending<(&'static str, Arc<Vec<f32>>)>;

pub fn prepare(name: &'static str, from: &std::path::Path) -> Result<Recording, String> {
    if !NOISES
        .iter()
        .chain(GRAINS.iter())
        .any(|(id, _)| *id == name && (id.starts_with("noise") || id.starts_with("grain")))
    {
        return Err("Неизвестный слот звука".into());
    }
    let samples = Arc::new(read_wav(from)?);
    super::slots::Pending::prepare(user_path(name), (name, samples), |to, (_, samples)| {
        let spec = hound::WavSpec {
            channels: 1,
            sample_rate: SR as u32,
            bits_per_sample: 32,
            sample_format: hound::SampleFormat::Float,
        };
        let mut w = hound::WavWriter::create(to, spec).map_err(|e| e.to_string())?;
        for s in samples.iter() {
            w.write_sample(*s).map_err(|e| e.to_string())?;
        }
        w.finalize().map_err(|e| e.to_string())
    })
}

pub fn apply(job: Recording) -> Result<(), String> {
    let (name, samples) = job.publish()?;
    CACHE
        .get_or_init(Default::default)
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .insert(name.into(), samples);
    Ok(())
}

pub fn overview(buf: &[f32]) -> String {
    use std::fmt::Write;
    let mut top = String::new();
    let cols = 160;
    let step = (buf.len() / cols).max(1);
    let peaks: Vec<f32> = (0..cols)
        .map(|c| {
            buf[c * step..((c + 1) * step).min(buf.len())]
                .iter()
                .fold(0.0f32, |m, x| m.max(x.abs()))
        })
        .collect();
    for (c, p) in peaks.iter().enumerate() {
        let _ = write!(
            top,
            "{} {:.1} {:.1} ",
            if c == 0 { "M" } else { "L" },
            c as f32 * 2.0,
            50.0 - 46.0 * p
        );
    }
    for (c, p) in peaks.iter().enumerate().rev() {
        let _ = write!(top, "L {:.1} {:.1} ", c as f32 * 2.0, 50.0 + 46.0 * p);
    }
    top.push('Z');
    top
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_noise_and_grain_source_is_finite_and_audible() {
        for (name, _) in NOISES.iter().chain(GRAINS.iter()) {
            let b = generate(name);
            assert!(b.iter().all(|x| x.is_finite()), "{name}");
            let rms = (b.iter().map(|x| x * x).sum::<f32>() / b.len() as f32).sqrt();
            assert!(rms > 0.01, "{name}: тихо {rms}");
        }
    }

    #[test]
    fn pink_is_darker_than_white() {
        let hi = |b: &[f32]| {
            b.windows(2).map(|w| (w[1] - w[0]).powi(2)).sum::<f32>()
                / b.iter().map(|x| x * x).sum::<f32>()
        };
        assert!(hi(&generate("pink")) < 0.5 * hi(&generate("white")));
    }
}
