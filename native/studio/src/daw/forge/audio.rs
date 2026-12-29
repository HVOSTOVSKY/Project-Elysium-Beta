//! Audio — DAW.
use std::path::Path;

pub const EXTS: [&str; 9] = [
    "wav", "mp3", "flac", "ogg", "opus", "m4a", "aiff", "aif", "wv",
];

pub fn decode(path: &Path, rate: Option<u32>) -> Result<(u32, Vec<f32>), String> {
    let is_wav = path
        .extension()
        .is_some_and(|e| e.eq_ignore_ascii_case("wav"));
    if is_wav {
        if let Ok(got) = wav(path) {
            return Ok(match rate {
                Some(to) if to != got.0 => (to, resample(&got.1, got.0, to)),
                _ => got,
            });
        }
    }

    let sr = match rate {
        Some(r) => r,
        None => probe_rate(path).unwrap_or(48000),
    };
    let out = std::process::Command::new("ffmpeg")
        .args([
            "-v",
            "error",
            "-nostdin",
            "-protocol_whitelist",
            "file,pipe",
            "-i",
        ])
        .arg(path)
        .args(["-t", "60", "-vn", "-ac", "1", "-ar"])
        .arg(sr.to_string())
        .args(["-f", "f32le", "-"])
        .output()
        .map_err(|e| format!("не удалось запустить ffmpeg: {e}"))?;
    if !out.status.success() {
        return Err("ffmpeg не прочитал файл".into());
    }
    let v: Vec<f32> = out
        .stdout
        .chunks_exact(4)
        .map(|c| f32::from_le_bytes([c[0], c[1], c[2], c[3]]))
        .collect();
    if v.is_empty() {
        return Err("в файле нет звука".into());
    }
    Ok((sr, v))
}

fn probe_rate(path: &Path) -> Option<u32> {
    let out = std::process::Command::new("ffprobe")
        .args([
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=sample_rate",
            "-of",
            "csv=p=0",
        ])
        .arg(path)
        .output()
        .ok()?;
    String::from_utf8_lossy(&out.stdout).trim().parse().ok()
}

fn wav(path: &Path) -> Result<(u32, Vec<f32>), String> {
    let mut r = hound::WavReader::open(path).map_err(|e| e.to_string())?;
    let spec = r.spec();
    let ch = spec.channels.max(1) as usize;
    let raw: Vec<f32> = match spec.sample_format {
        hound::SampleFormat::Float => r.samples::<f32>().filter_map(Result::ok).collect(),
        hound::SampleFormat::Int => {
            let k = 1.0 / (1i64 << (spec.bits_per_sample.max(1) - 1)) as f32;
            r.samples::<i32>()
                .filter_map(Result::ok)
                .map(|v| v as f32 * k)
                .collect()
        }
    };
    let mono: Vec<f32> = raw
        .chunks(ch)
        .take(spec.sample_rate as usize * 60)
        .map(|c| c.iter().sum::<f32>() / c.len() as f32)
        .collect();
    if mono.is_empty() {
        return Err("в файле нет звука".into());
    }
    Ok((spec.sample_rate, mono))
}

fn resample(v: &[f32], from: u32, to: u32) -> Vec<f32> {
    crate::daw::interp::resample(v, from, to)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn mp3_and_wav_decode_to_the_same_tone() {
        let dir = std::env::temp_dir().join(format!("forge-audio-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let wav_path = dir.join("tone.wav");
        let spec = hound::WavSpec {
            channels: 1,
            sample_rate: 44100,
            bits_per_sample: 16,
            sample_format: hound::SampleFormat::Int,
        };
        let mut w = hound::WavWriter::create(&wav_path, spec).unwrap();
        for i in 0..44100 {
            w.write_sample(
                ((std::f32::consts::TAU * 440.0 * i as f32 / 44100.0).sin() * 16000.0) as i16,
            )
            .unwrap();
        }
        w.finalize().unwrap();
        let (sr, v) = decode(&wav_path, Some(48000)).unwrap();
        assert_eq!(sr, 48000);
        assert!((v.len() as i64 - 48000).abs() < 50);

        let mp3 = dir.join("tone.mp3");
        let made = std::process::Command::new("ffmpeg")
            .args(["-v", "error", "-y", "-i"])
            .arg(&wav_path)
            .arg(&mp3)
            .status();
        if made.is_ok_and(|s| s.success()) {
            let (sr2, m) = decode(&mp3, None).unwrap();
            assert_eq!(sr2, 44100);
            let rms = (m.iter().map(|x| x * x).sum::<f32>() / m.len() as f32).sqrt();
            assert!(rms > 0.2, "mp3 тихий: {rms}");
        }
        let _ = std::fs::remove_dir_all(&dir);
    }
}
