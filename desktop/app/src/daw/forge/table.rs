
use std::collections::HashMap;
use std::f64::consts::{PI, TAU};
use std::sync::{Arc, Mutex, OnceLock};

use super::fft::fft;

pub const N: usize = 2048;
pub const MIPS: usize = 11;
const ROW: usize = N + 3; // Three guard samples for cubic interpolation

pub struct Wavetable {
    pub name: String,
    pub frames: usize,
    data: Vec<f32>,
}

impl Wavetable {
    #[inline]
    fn row(&self, mip: usize, frame: usize) -> &[f32] {
        let at = (mip * self.frames + frame) * ROW;
        &self.data[at..at + ROW]
    }

    #[inline]
    pub fn mip_for(dt: f32) -> usize {
        let need = (N as f32 * dt.abs()).max(1.0);
        let bits = need.to_bits();
        let octave = ((bits >> 23) - 127) as usize;
        let fraction = bits & 0x7f_ffff;
        if fraction == 0 {
            return octave.min(MIPS - 1);
        }
        if fraction < 64 {
            return (need.log2().ceil() as usize).min(MIPS - 1);
        }
        (octave + 1).min(MIPS - 1)
    }

    #[inline]
    pub fn sample(&self, phase: f32, pos: f32, mip: usize) -> f32 {
        let fpos = pos.clamp(0.0, 1.0) * (self.frames - 1) as f32;
        let f0 = fpos as usize;
        let f1 = (f0 + 1).min(self.frames - 1);
        let mix = fpos - f0 as f32;
        let phase = if (0.0..1.0).contains(&phase) {
            phase
        } else {
            let wrapped = phase.rem_euclid(1.0);
            if wrapped < 1.0 { wrapped } else { 0.0 }
        };
        let x = phase * N as f32;
        let i = x as usize;
        let t = x - i as f32;
        let a = cubic(self.row(mip, f0), i, t);
        if mix <= 1e-4 || f0 == f1 {
            return a;
        }
        a + (cubic(self.row(mip, f1), i, t) - a) * mix
    }

    pub fn frame_curve(&self, pos: f32, points: usize) -> Vec<f32> {
        (0..points)
            .map(|k| self.sample(k as f32 / points as f32, pos, 0))
            .collect()
    }
}

#[inline]
fn cubic(row: &[f32], i: usize, t: f32) -> f32 {
    let (y0, y1, y2, y3) = (row[i], row[i + 1], row[i + 2], row[i + 3]);
    let c1 = 0.5 * (y2 - y0);
    let c2 = y0 - 2.5 * y1 + 2.0 * y2 - 0.5 * y3;
    let c3 = 0.5 * (y3 - y0) + 1.5 * (y1 - y2);
    ((c3 * t + c2) * t + c1) * t + y1
}

pub fn build(name: &str, frames: Vec<Vec<f64>>) -> Wavetable {
    let count = frames.len().max(1);
    let mut data = vec![0.0f32; MIPS * count * ROW];
    let mut spectra: Vec<(Vec<f64>, Vec<f64>)> = Vec::with_capacity(count);
    for frame in &frames {
        let mut re = resample(frame);
        let mut im = vec![0.0; N];
        fft(&mut re, &mut im, false);
        re[0] = 0.0;
        im[0] = 0.0;
        spectra.push((re, im));
    }
    let mut peak = 1e-9f64;
    let mut rows: Vec<Vec<f64>> = Vec::with_capacity(MIPS * count);
    for mip in 0..MIPS {
        let top = if mip == 0 {
            N / 2 - 1
        } else {
            ((N / 2) >> mip).max(1)
        };
        for (re0, im0) in &spectra {
            let (mut re, mut im) = (re0.clone(), im0.clone());
            for k in 0..N {
                let h = if k <= N / 2 { k } else { N - k };
                if h > top {
                    re[k] = 0.0;
                    im[k] = 0.0;
                }
            }
            fft(&mut re, &mut im, true);
            if mip == 0 {
                peak = re.iter().fold(peak, |m, x| m.max(x.abs()));
            }
            rows.push(re);
        }
    }
    let norm = 1.0 / peak;
    for (r, row) in rows.iter().enumerate() {
        let at = r * ROW;
        for i in 0..N {
            data[at + i + 1] = (row[i] * norm) as f32;
        }
        data[at] = data[at + N];
        data[at + N + 1] = data[at + 1];
        data[at + N + 2] = data[at + 2];
    }
    Wavetable {
        name: name.to_string(),
        frames: count,
        data,
    }
}

fn resample(frame: &[f64]) -> Vec<f64> {
    if frame.len() == N {
        return frame.to_vec();
    }
    (0..N)
        .map(|i| {
            let x = i as f64 * frame.len() as f64 / N as f64;
            let a = x as usize % frame.len();
            let b = (a + 1) % frame.len();
            let t = x - x.floor();
            frame[a] * (1.0 - t) + frame[b] * t
        })
        .collect()
}

fn additive(frames: usize, top: usize, amps: impl Fn(f64, usize) -> f64) -> Vec<Vec<f64>> {
    (0..frames)
        .map(|f| {
            let t = if frames > 1 {
                f as f64 / (frames - 1) as f64
            } else {
                0.0
            };
            let mut re = vec![0.0; N];
            let mut im = vec![0.0; N];
            for h in 1..top.min(N / 2) {
                let a = amps(t, h);
                if a != 0.0 {
                    im[h] = -a * N as f64 / 2.0;
                    im[N - h] = a * N as f64 / 2.0;
                }
            }
            fft(&mut re, &mut im, true);
            re
        })
        .collect()
}

fn timed(frames: usize, wave: impl Fn(f64, f64) -> f64) -> Vec<Vec<f64>> {
    (0..frames)
        .map(|f| {
            let t = if frames > 1 {
                f as f64 / (frames - 1) as f64
            } else {
                0.0
            };
            (0..N).map(|i| wave(t, i as f64 / N as f64)).collect()
        })
        .collect()
}

fn saw(x: f64) -> f64 {
    2.0 * x - 1.0
}

fn tri(x: f64) -> f64 {
    1.0 - 4.0 * (x - 0.5).abs()
}

fn vowel(v: f64, hz: f64) -> f64 {
    const F: [[f64; 3]; 5] = [
        [800.0, 1150.0, 2900.0],
        [500.0, 1700.0, 2500.0],
        [280.0, 2250.0, 2900.0],
        [450.0, 800.0, 2830.0],
        [325.0, 700.0, 2530.0],
    ];
    let v = v.clamp(0.0, 4.0);
    let a = v.floor() as usize;
    let b = (a + 1).min(4);
    let t = v - a as f64;
    let mut out = 0.02;
    for k in 0..3 {
        let f = F[a][k] * (1.0 - t) + F[b][k] * t;
        let bw = 80.0 + 40.0 * k as f64;
        out += [1.0, 0.6, 0.35][k] * (-((hz - f) / bw).powi(2)).exp();
    }
    out
}

pub const NAMES: [(&str, &str); 26] = [
    ("analog", "Analog"),
    ("pwm", "Pulse"),
    ("harmonic", "Harmonics"),
    ("formant", "Vowels"),
    ("growl", "Growl"),
    ("metal", "Metal"),
    ("sync", "Sync Saw"),
    ("fold", "Fold"),
    ("screech", "Screech"),
    ("digital", "Digital"),
    ("yoi", "Yoi"),
    ("tear", "Tear"),
    ("sub", "Sine"),
    ("nes", "NES"),
    ("sawsq", "Saw-Square"),
    ("user1", "User 1"),
    ("user2", "User 2"),
    ("user3", "User 3"),
    ("user4", "User 4"),
    ("user5", "User 5"),
    ("user6", "User 6"),
    ("user7", "User 7"),
    ("user8", "User 8"),
    ("throat", "Throat"),
    ("reed", "Reed"),
    ("alloy", "Alloy"),
];

pub const USER_SLOTS: usize = 8;

pub fn user_path(slot: usize) -> std::path::PathBuf {
    super::super::model::music_root().join(format!("tables/user{slot}.f32"))
}

pub fn user_frames(slot: usize) -> Vec<Vec<f32>> {
    use std::io::Read;
    let mut bytes = Vec::new();
    if let Ok(file) = std::fs::File::open(user_path(slot))
        && file
            .take((256 * N * 4) as u64)
            .read_to_end(&mut bytes)
            .is_err()
    {
        bytes.clear();
    }
    let mut frames = Vec::new();
    for frame in bytes.as_chunks::<{ N * 4 }>().0 {
        let samples = frame
            .as_chunks::<4>()
            .0
            .iter()
            .copied()
            .map(f32::from_le_bytes)
            .collect::<Vec<_>>();
        if samples.iter().all(|x| x.is_finite()) {
            frames.push(samples);
        }
    }
    if frames.is_empty() {
        vec![
            (0..N)
                .map(|i| (TAU * i as f64 / N as f64).sin() as f32)
                .collect(),
        ]
    } else {
        frames
    }
}

pub type PreparedTable = super::slots::Pending<(usize, Vec<Vec<f32>>)>;

pub fn prepare(slot: usize, frames: Vec<Vec<f32>>) -> Result<PreparedTable, String> {
    if !(1..=USER_SLOTS).contains(&slot) || !(1..=256).contains(&frames.len()) {
        return Err("Неверный слот или длина таблицы".into());
    }
    super::slots::Pending::prepare(user_path(slot), (slot, frames), |dest, (_, frames)| {
        let mut bytes = Vec::with_capacity(frames.len() * N * 4);
        for frame in frames {
            if frame.len() != N || frame.iter().any(|x| !x.is_finite()) {
                return Err("Повреждённый кадр волновой таблицы".into());
            }
            for x in frame {
                bytes.extend_from_slice(&x.to_le_bytes());
            }
        }
        std::fs::write(dest, bytes).map_err(|e| e.to_string())
    })
}

pub fn apply(job: PreparedTable) -> Result<Vec<Vec<f32>>, String> {
    let (slot, frames) = job.publish()?;
    invalidate(&format!("user{slot}"));
    Ok(frames)
}

pub fn save_user(slot: usize, frames: &[Vec<f32>]) -> Result<(), String> {
    apply(prepare(slot, frames.to_vec())?).map(|_| ())
}

pub fn invalidate(name: &str) {
    if let Some(cache) = CACHE.get() {
        cache.lock().unwrap_or_else(|e| e.into_inner()).remove(name);
    }
}

fn moving_spectrum(name: &str) -> Vec<Vec<f64>> {
    (0..96)
        .map(|frame| {
            let t = frame as f64 / 95.0;
            let (mut re, mut im) = (vec![0.; N], vec![0.; N]);
            for k in 1..=320 {
                let h = k as f64;
                let peak = |center: f64, width: f64| (-0.5 * ((h - center) / width).powi(2)).exp();
                let (gain, phase) = match name {
                    "throat" => {
                        let mouth = peak(3. + 10. * t, 1.3 + 1.2 * t)
                            + 0.53 * peak(29. - 12. * t, 2.3)
                            + 0.23 * peak(34. + 21. * t, 4.);
                        (
                            (0.32 / h + mouth) * if k % 2 == 0 { 0.25 + 0.7 * t } else { 1. },
                            0.032 * h * h + 0.35 * t * h,
                        )
                    }
                    "alloy" => {
                        let modes = peak(3. + 4. * t, 0.8)
                            + 0.66 * peak(8. + 11. * t, 1.1)
                            + 0.4 * peak(13. + 24. * t, 1.4);
                        (modes + 0.1 / h, 2.4 * h + 0.6 * h.sin() * t)
                    }
                    _ => {
                        let tilt = (-h / (6. + 114. * t * t)).exp() / h.powf(0.78);
                        (
                            tilt * (0.25 + 0.75 * (PI * h * (0.5 - 0.32 * t)).sin().abs()),
                            0.4 * (h * 0.76).sin() + 0.02 * h * t,
                        )
                    }
                };
                let (a, b) = if k == 1 { (1., 0.) } else { (gain, phase) };
                re[k] = a * b.sin();
                re[N - k] = re[k];
                im[k] = -a * b.cos();
                im[N - k] = -im[k];
            }
            fft(&mut re, &mut im, true);
            let norm = (N as f64 / re.iter().map(|v| v * v).sum::<f64>()).sqrt();
            for v in &mut re {
                *v *= norm;
            }
            re
        })
        .collect()
}

fn generate(name: &str) -> Vec<Vec<f64>> {
    match name {
        "throat" | "reed" | "alloy" => moving_spectrum(name),
        "analog" => timed(64, |t, x| {
            let s = (TAU * x).sin();
            let shapes = [s, tri(x), saw(x), if x < 0.5 { 1.0 } else { -1.0 }];
            let p = t * 3.0;
            let i = (p as usize).min(2);
            let f = p - i as f64;
            shapes[i] * (1.0 - f) + shapes[i + 1] * f
        }),
        "pwm" => timed(64, |t, x| if x < 0.5 - 0.47 * t { 1.0 } else { -1.0 }),
        "harmonic" => additive(64, 1024, |t, h| {
            let upto = 1.0 + t * 63.0;
            if (h as f64) <= upto {
                1.0 / (h as f64).sqrt()
            } else {
                0.0
            }
        }),
        "formant" => additive(64, 512, |t, h| {
            vowel(t * 4.0, h as f64 * 110.0) / (h as f64).powf(0.15)
        }),
        "growl" => {
            let fm = timed(64, |t, x| {
                let index = 0.5 + 7.5 * t * t;
                (TAU * x + index * (TAU * x).sin() + 0.6 * index * (2.0 * TAU * x).sin()).sin()
            });
            fm.into_iter()
                .enumerate()
                .map(|(f, frame)| {
                    let t = f as f64 / 63.0;
                    shape_by(&frame, |h| vowel(3.0 - 3.0 * t, h as f64 * 110.0) + 0.15)
                })
                .collect()
        }
        "metal" => timed(64, |t, x| {
            let ratio = 1.0 + 6.5 * t;
            let index = 2.0 + 4.0 * t;
            (TAU * x
                + index
                    * (TAU * ratio.round() * x + 0.3 * (TAU * (ratio * 1.5).round() * x).sin())
                        .sin())
            .sin()
        }),
        "sync" => timed(64, |t, x| {
            saw((x * (1.0 + 7.0 * t)).fract()) * (1.0 - x * 0.15)
        }),
        "fold" => timed(64, |t, x| {
            let g = 1.0 + 11.0 * t;
            ((TAU * x).sin() * g * PI / 2.0).sin()
        }),
        "screech" => timed(64, |t, x| {
            let s = saw((x * (1.0 + 5.0 * t)).fract());
            let p = if (x * (2.0 + 6.0 * t)).fract() < 0.3 {
                1.0
            } else {
                -1.0
            };
            0.6 * s + 0.4 * p
        }),
        "digital" => timed(32, |t, x| {
            let levels = (32.0 * (1.0 - t) + 2.0).round();
            let s = (TAU * x).sin();
            (s * levels / 2.0).round() / (levels / 2.0)
        }),
        "yoi" => additive(64, 512, |t, h| {
            let v = if t < 0.5 {
                3.0 - 2.0 * t
            } else {
                2.0 - 4.0 * (t - 0.5)
            };
            let peak = vowel(v.clamp(0.0, 4.0), h as f64 * 110.0);
            peak * peak / (h as f64).powf(0.1)
        }),
        "tear" => {
            let mut seed = 0x9e37_79b9u32;
            let mut rnd = move || {
                seed ^= seed << 13;
                seed ^= seed >> 17;
                seed ^= seed << 5;
                (seed as f64 / u32::MAX as f64) * 2.0 - 1.0
            };
            let a: Vec<f64> = (0..256).map(|_| rnd()).collect();
            let b: Vec<f64> = (0..256).map(|_| rnd()).collect();
            additive(64, 256, move |t, h| {
                let w = (t * PI).sin();
                (a[h] * (1.0 - t) + b[h] * t + 0.3 * w * a[(h * 7) % 256]) / (h as f64).powf(0.55)
            })
        }
        "nes" => {
            let mut out: Vec<Vec<f64>> = [0.125, 0.25, 0.5, 0.75]
                .iter()
                .map(|&w| {
                    (0..N)
                        .map(|i| if (i as f64 / N as f64) < w { 1.0 } else { -1.0 })
                        .collect()
                })
                .collect();
            out.push(
                (0..N)
                    .map(|i| {
                        let step = ((i * 32 / N) as i32).rem_euclid(32);
                        let level = if step < 16 { 15 - step } else { step - 16 };
                        level as f64 / 7.5 - 1.0
                    })
                    .collect(),
            );
            out
        }
        "sawsq" => timed(64, |t, x| {
            let s = saw(x);
            let q = if x < 0.5 { 1.0 } else { -1.0 };
            s * (1.0 - t) + q * t
        }),
        user if user.starts_with("user") => {
            let slot = user[4..].parse().unwrap_or(1);
            user_frames(slot)
                .into_iter()
                .map(|f| f.into_iter().map(|x| x as f64).collect())
                .collect()
        }
        _ => timed(1, |_t, x| (TAU * x).sin()),
    }
}

fn shape_by(frame: &[f64], gain: impl Fn(usize) -> f64) -> Vec<f64> {
    let mut re = resample(frame);
    let mut im = vec![0.0; N];
    fft(&mut re, &mut im, false);
    for k in 1..N {
        let h = if k <= N / 2 { k } else { N - k };
        let g = gain(h);
        re[k] *= g;
        im[k] *= g;
    }
    fft(&mut re, &mut im, true);
    re
}

type CachedTable = Arc<OnceLock<Arc<Wavetable>>>;
static CACHE: OnceLock<Mutex<HashMap<String, CachedTable>>> = OnceLock::new();

pub fn get(name: &str) -> Arc<Wavetable> {
    let cache = CACHE.get_or_init(Default::default);
    let cell = {
        let mut tables = cache.lock().unwrap_or_else(|e| e.into_inner());
        match tables.get(name) {
            Some(cell) => cell.clone(),
            None => tables.entry(name.to_owned()).or_default().clone(),
        }
    };
    let table = cell.get_or_init(|| Arc::new(build(name, generate(name))));
    debug_assert_eq!(table.name, name);
    table.clone()
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn concurrent_reads_share_one_build() {
        let barrier = std::sync::Barrier::new(4);
        let built = std::thread::scope(|s| {
            let jobs: Vec<_> = (0..4)
                .map(|_| {
                    s.spawn(|| {
                        barrier.wait();
                        get("harmonic")
                    })
                })
                .collect();
            jobs.into_iter()
                .map(|job| job.join().unwrap())
                .collect::<Vec<_>>()
        });
        assert!(built.iter().all(|t| Arc::ptr_eq(t, &built[0])));
    }

    #[test]
    fn invalid_input_cannot_replace_a_slot() {
        assert!(prepare(1, vec![vec![f32::NAN; N]]).is_err());
        assert!(prepare(0, vec![vec![0.; N]]).is_err());
        assert!(prepare(2, vec![vec![0.; N - 1]]).is_err());
    }

    #[test]
    fn mips_drop_harmonics_and_keep_level() {
        let t = get("analog");
        assert_eq!(t.frames, 64);
        let rich: Vec<f32> = (0..N)
            .map(|i| t.sample(i as f32 / N as f32, 2.0 / 3.0, 0))
            .collect();
        let poor: Vec<f32> = (0..N)
            .map(|i| t.sample(i as f32 / N as f32, 2.0 / 3.0, MIPS - 1))
            .collect();
        let peak = |v: &[f32]| v.iter().fold(0.0f32, |m, x| m.max(x.abs()));
        assert!(peak(&rich) > 0.8 && peak(&rich) <= 1.01);
        let jump = poor
            .windows(2)
            .fold(0.0f32, |m, w| m.max((w[1] - w[0]).abs()));
        assert!(jump < 0.01, "скачок {jump}");
    }

    #[test]
    fn mip_choice_tracks_pitch() {
        assert_eq!(Wavetable::mip_for(1.0 / 2048.0), 0);
        assert!(Wavetable::mip_for(1000.0 / 48000.0) >= 5);
        assert_eq!(Wavetable::mip_for(0.4), MIPS - 1);
    }

    #[test]
    fn wrapping_just_below_zero_stays_inside_the_cycle() {
        let t = build("cycle", vec![vec![0.25, 1.0, -0.25, -1.0]]);
        for mip in 0..MIPS {
            let start = t.sample(0.0, 0.0, mip);
            for phase in [-1e-9, -f32::MIN_POSITIVE, -1.0, 1.0, 2.0] {
                assert_eq!(t.sample(phase, 0.0, mip), start);
            }
            assert_eq!(t.sample(-0.25, 0.0, mip), t.sample(0.75, 0.0, mip));
        }
    }

    #[test]
    fn mip_boundaries_preserve_the_logarithmic_choice() {
        let reference =
            |dt: f32| (((N as f32 * dt.abs()).max(1.0).log2().ceil()) as usize).min(MIPS - 1);
        for level in 0..=MIPS {
            let edge = ((1 << level) as f32 / N as f32).to_bits();
            for bits in edge - 64..=edge + 64 {
                let dt = f32::from_bits(bits);
                assert_eq!(Wavetable::mip_for(dt), reference(dt));
                assert_eq!(Wavetable::mip_for(-dt), reference(dt));
            }
        }
        for dt in [0.0, f32::MIN_POSITIVE, 0.37, f32::INFINITY, f32::NAN] {
            assert_eq!(Wavetable::mip_for(dt), reference(dt));
        }
    }

    #[test]
    fn every_generator_builds() {
        for (name, _) in NAMES {
            let t = get(name);
            let v = t.sample(0.3, 0.5, 2);
            assert!(v.is_finite(), "{name}");
        }
    }
}
