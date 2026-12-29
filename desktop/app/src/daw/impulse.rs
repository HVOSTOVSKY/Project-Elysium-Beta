
use super::forge::conv::Conv;
use std::path::Path;

#[derive(Debug, PartialEq)]
pub struct Impulse {
    rate: u32,
    left: Vec<f32>,
    right: Option<Vec<f32>>,
}

impl Impulse {
    pub fn load(path: &Path) -> Result<Self, String> {
        let err = |e: hound::Error| format!("Импульс {}: {e}", path.display());
        let mut wav = hound::WavReader::open(path).map_err(err)?;
        let spec = wav.spec();
        if !(1..=2).contains(&spec.channels) || !(8_000..=192_000).contains(&spec.sample_rate) {
            return Err("Для импульса нужен моно- или стерео-WAV с частотой 8–192 кГц.".into());
        }
        let n = wav.duration() as usize;
        if n == 0 || n > spec.sample_rate as usize * 4 {
            return Err("Длина импульса должна быть больше нуля и не более четырёх секунд.".into());
        }
        let mut left = Vec::with_capacity(n);
        let mut right = (spec.channels == 2).then(|| Vec::with_capacity(n));
        super::pcm::visit(&mut wav, n, |channel, value| match right.as_mut() {
            Some(r) if channel == 1 => r.push(value),
            _ => left.push(value),
        })?;
        if !left.iter().chain(right.iter().flatten()).any(|&x| x != 0.) {
            return Err("В импульсе WAV только тишина.".into());
        }
        Ok(Self {
            rate: spec.sample_rate,
            left,
            right,
        })
    }
}

pub fn cached(path: &str) -> Option<std::sync::Arc<Impulse>> {
    static CACHE: super::file_cache::Files<Impulse> = super::file_cache::Files::new();
    CACHE.get(Path::new(path), |p| Impulse::load(p).ok())
}

fn resample(src: &[f32], from: u32, to: u32) -> Vec<f32> {
    let ratio = f64::from(from) / f64::from(to);
    let cutoff = 1.0_f64.min(1.0 / ratio);
    let radius = (12.0 / cutoff).ceil() as isize;
    const PHASES: usize = 256;
    let weights: Vec<Vec<f32>> = (0..=PHASES)
        .map(|phase| {
            let frac = phase as f64 / PHASES as f64;
            let mut row: Vec<f32> = (-radius..=radius)
                .map(|tap| {
                    let x = tap as f64 - frac;
                    let px = std::f64::consts::PI * x;
                    let sinc = if px.abs() < 1e-12 {
                        cutoff
                    } else {
                        (cutoff * px).sin() / px
                    };
                    let window = if x.abs() > radius as f64 {
                        0.
                    } else {
                        0.5 + 0.5 * (px / radius as f64).cos()
                    };
                    (sinc * window) as f32
                })
                .collect();
            let gain = ratio as f32 / row.iter().sum::<f32>();
            row.iter_mut().for_each(|v| *v *= gain);
            row
        })
        .collect();
    let n = ((src.len() as f64 / ratio).ceil() as usize).max(1);
    (0..n)
        .map(|i| {
            let at = i as f64 * ratio;
            let a = at.floor() as isize - radius;
            let row = &weights[(at.fract() * PHASES as f64).round() as usize];
            let skip = (-a).max(0) as usize;
            row.iter()
                .skip(skip)
                .zip(&src[a.max(0) as usize..])
                .map(|(w, x)| w * x)
                .sum()
        })
        .collect()
}

const HEAD: usize = 64;
struct Channel {
    head: Vec<f32>,
    history: [f32; 2 * HEAD],
    tail: Vec<Conv>,
    cursor: usize,
}

impl Channel {
    fn new(ir: &[f32]) -> Self {
        let head = ir[..ir.len().min(HEAD)].to_vec();
        let mut tail = Vec::new();
        for (start, end) in [(HEAD, 256), (256, 1024), (1024, 4096), (4096, usize::MAX)] {
            if start >= ir.len() {
                break;
            }
            tail.push(Conv::with_block(&ir[start..ir.len().min(end)], start));
        }
        Self {
            head,
            history: [0.; 2 * HEAD],
            tail,
            cursor: 0,
        }
    }

    fn tick(&mut self, input: f32) -> f32 {
        self.cursor = self.cursor.wrapping_sub(1) & (HEAD - 1);
        self.history[self.cursor] = input;
        self.history[self.cursor + HEAD] = input;
        let direct: f32 = self
            .head
            .iter()
            .zip(&self.history[self.cursor..])
            .map(|(tap, x)| tap * x)
            .sum();
        self.tail
            .iter_mut()
            .fold(direct, |sum, part| sum + part.tick(input))
    }
}

pub struct Convolver {
    left: Channel,
    right: Channel,
}

impl Convolver {
    pub fn new(ir: &Impulse, rate: u32) -> Self {
        let channel = |raw: &[f32]| {
            if ir.rate == rate {
                Channel::new(raw)
            } else {
                Channel::new(&resample(raw, ir.rate, rate))
            }
        };
        Self {
            left: channel(&ir.left),
            right: channel(ir.right.as_deref().unwrap_or(&ir.left)),
        }
    }

    pub fn process(&mut self, l: &mut [f32], r: &mut [f32], mix: f32) {
        for (l, r) in l.iter_mut().zip(r) {
            *l += (self.left.tick(*l) - *l) * mix;
            *r += (self.right.tick(*r) - *r) * mix;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn cache_fixture(label: &str, len: usize) -> std::path::PathBuf {
        use hound::{SampleFormat, WavSpec, WavWriter};
        let path = std::env::temp_dir().join(format!("ely-ir-{}-{label}.wav", std::process::id()));
        let mut wav = WavWriter::create(
            &path,
            WavSpec {
                channels: 1,
                sample_rate: 48_000,
                bits_per_sample: 16,
                sample_format: SampleFormat::Int,
            },
        )
        .unwrap();
        for _ in 0..len {
            wav.write_sample(8000i16).unwrap();
        }
        wav.finalize().unwrap();
        path
    }

    #[test]
    fn closing_last_project_releases_the_impulse() {
        let path = cache_fixture("release", 120);
        let ir = cached(path.to_str().unwrap()).unwrap();
        let watch = std::sync::Arc::downgrade(&ir);
        drop(ir);
        std::fs::remove_file(path).unwrap();
        assert!(watch.upgrade().is_none());
    }

    #[test]
    fn new_length_invalidates_cache_even_with_preserved_timestamp() {
        let path = cache_fixture("replace", 120);
        let timestamp = path.metadata().unwrap().modified().unwrap();
        let ir = cached(path.to_str().unwrap()).unwrap();
        cache_fixture("replace", 257);
        std::fs::File::options()
            .write(true)
            .open(&path)
            .unwrap()
            .set_modified(timestamp)
            .unwrap();
        let fresh = cached(path.to_str().unwrap()).unwrap();
        std::fs::remove_file(path).unwrap();
        assert_eq!(ir.left.len(), 120);
        assert_eq!(fresh.left.len(), 257);
    }

    #[test]
    fn stereo_reflections_keep_timing_at_every_partition_boundary() {
        let taps = [0usize, 4, 61, 63, 64, 65, 255, 256, 257, 1023, 1024, 1345];
        let mut left = vec![0.; 1400];
        let mut right = vec![0.; 1400];
        for (i, &n) in taps.iter().enumerate() {
            left[n] = 0.2 + i as f32 / 50.;
            right[n + 3] = -left[n] * 0.25;
        }
        let ir = Impulse {
            rate: 48_000,
            left: left.clone(),
            right: Some(right.clone()),
        };
        let mut fx = Convolver::new(&ir, 48_000);
        let mut l = vec![0.; 1500];
        let mut r = l.clone();
        l[0] = 1.;
        r[0] = 0.5;
        for (lb, rb) in l.chunks_mut(37).zip(r.chunks_mut(37)) {
            fx.process(lb, rb, 0.75);
        }
        for i in 0..1500 {
            let dry = if i == 0 { 0.25 } else { 0. };
            let expected = dry + left.get(i).copied().unwrap_or_default() * 0.75;
            let expected_r = dry * 0.5 + right.get(i).copied().unwrap_or_default() * 0.375;
            assert!((l[i] - expected).abs() < 1e-5, "левый {i}");
            assert!((r[i] - expected_r).abs() < 1e-5, "правый {i}");
        }
    }

    #[test]
    fn slot_reads_its_wav_once_and_survives_a_missing_file() {
        use super::super::model::{FxDef, FxKind};
        use hound::{SampleFormat, WavSpec, WavWriter};
        let path =
            std::env::temp_dir().join(format!("ely-impulse-{}-slot.wav", std::process::id()));
        let mut wav = WavWriter::create(
            &path,
            WavSpec {
                channels: 1,
                sample_rate: 48_000,
                bits_per_sample: 16,
                sample_format: SampleFormat::Int,
            },
        )
        .unwrap();
        for i in 0..64 {
            wav.write_sample(if i == 3 { 8000i16 } else { 0 }).unwrap();
        }
        wav.finalize().unwrap();
        let file = path.to_string_lossy().to_string();
        let a = FxDef::from_json(&serde_json::json!({"type": "impulse", "ir": file})).unwrap();
        let b = FxDef::from_json(&serde_json::json!({"type": "impulse", "ir": file})).unwrap();
        std::fs::remove_file(&path).unwrap();
        assert_eq!(a.kind, FxKind::Impulse);
        assert!(std::sync::Arc::ptr_eq(
            a.ir.as_ref().unwrap(),
            b.ir.as_ref().unwrap()
        ));
        let gone = FxDef::from_json(&serde_json::json!({"type": "impulse", "ir": file})).unwrap();
        assert!(gone.ir.is_none());
        let carrier =
            FxDef::from_json(&serde_json::json!({"type": "carrier", "p": {"medium": 1}})).unwrap();
        assert_eq!(
            (carrier.kind, carrier.p[0], carrier.ir.is_none()),
            (FxKind::Carrier, 1.0, true)
        );
    }

    #[test]
    fn mono_wav_keeps_pre_delay_when_exporting_at_another_rate() {
        use hound::{SampleFormat, WavSpec, WavWriter};
        let path =
            std::env::temp_dir().join(format!("ely-impulse-{}-resample.wav", std::process::id()));
        let mut wav = WavWriter::create(
            &path,
            WavSpec {
                channels: 1,
                sample_rate: 24_000,
                bits_per_sample: 16,
                sample_format: SampleFormat::Int,
            },
        )
        .unwrap();
        for i in 0..300 {
            wav.write_sample(if i == 120 { 16000i16 } else { 0 })
                .unwrap();
        }
        wav.finalize().unwrap();
        let ir = Impulse::load(&path).unwrap();
        std::fs::remove_file(path).unwrap();
        let mut fx = Convolver::new(&ir, 48_000);
        let mut l = vec![0.; 650];
        let mut r = l.clone();
        r[0] = 1.;
        fx.process(&mut l, &mut r, 1.);
        assert!(l.iter().all(|&x| x.abs() < 1e-5));
        assert_eq!(
            r.iter()
                .enumerate()
                .max_by(|a, b| a.1.total_cmp(b.1))
                .unwrap()
                .0,
            240
        );
        assert!((r.iter().sum::<f32>() - 16000. / 32768.).abs() < 0.002);
    }
}
