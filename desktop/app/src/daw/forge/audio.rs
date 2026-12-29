
use std::path::Path;

pub const EXTS: [&str; 9] = [
    "wav", "mp3", "flac", "ogg", "opus", "m4a", "aiff", "aif", "wv",
];

pub fn decode(path: &Path, rate: Option<u32>) -> Result<(u32, Vec<f32>), String> {
    let is_wav = path
        .extension()
        .is_some_and(|e| e.eq_ignore_ascii_case("wav"));
    if is_wav && let Ok(mut reader) = hound::WavReader::open(path) {
        let spec = reader.spec();
        let sr = spec.sample_rate;
        let channels = usize::from(spec.channels);
        let mut sum = 0.;
        let mut mono = Vec::new();
        super::super::pcm::visit(
            &mut reader,
            (sr as usize).saturating_mul(60),
            |channel, value| {
                sum += value;
                if channel + 1 == channels {
                    mono.push(sum / channels as f32);
                    sum = 0.;
                }
            },
        )?;
        if mono.iter().any(|x| !x.is_finite()) {
            return Err("Повреждённый стереосигнал WAV".into());
        }
        return Ok(match rate {
            Some(to) if to != sr => (to, resample(&mono, sr, to)),
            _ => (sr, mono),
        });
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
    let (frames, rest) = out.stdout.as_chunks::<4>();
    let v: Vec<f32> = frames.iter().copied().map(f32::from_le_bytes).collect();
    if v.is_empty() || !rest.is_empty() || v.iter().any(|x| !x.is_finite()) {
        return Err("Нет звука или повреждены отсчёты".into());
    }
    Ok((sr, v))
}

pub fn decode_linked(path: &Path, rate: Option<u32>) -> Result<(u32, Vec<f32>), String> {
    if !path
        .extension()
        .is_some_and(|e| e.eq_ignore_ascii_case("flac"))
    {
        return decode(path, rate);
    }
    let mut reader = claxon::FlacReader::open(path).map_err(|e| e.to_string())?;
    let info = reader.streaminfo();
    let sr = info.sample_rate;
    if !(8000..=384000).contains(&sr)
        || !(1..=8).contains(&info.channels)
        || !(4..=32).contains(&info.bits_per_sample)
    {
        return Err("Некорректный заголовок FLAC".into());
    }
    let scale = 1.0 / ((1i64 << (info.bits_per_sample - 1)) as f32 * info.channels as f32);
    let mut mono = Vec::new();
    let mut sum = 0.0;
    for (i, sample) in reader
        .samples()
        .take((sr * 60 * info.channels) as usize)
        .enumerate()
    {
        sum += sample.map_err(|e| e.to_string())? as f32;
        if (i + 1) % info.channels as usize == 0 {
            mono.push(sum * scale);
            sum = 0.0;
        }
    }
    if mono.len() < 2 {
        return Err("Пустой FLAC".into());
    }
    Ok(match rate {
        Some(to) if to != sr => (to, resample(&mono, sr, to)),
        _ => (sr, mono),
    })
}

fn probe_rate(path: &Path) -> Option<u32> {
    let out = std::process::Command::new("ffprobe")
        .args([
            "-v",
            "error",
            "-protocol_whitelist",
            "file,pipe",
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
    if !out.status.success() {
        return None;
    }
    String::from_utf8_lossy(&out.stdout).trim().parse().ok()
}

fn resample(v: &[f32], from: u32, to: u32) -> Vec<f32> {
    crate::daw::interp::resample(v, from, to)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn corrupt_audio_cannot_reach_the_oscillator() {
        use hound::{SampleFormat, WavSpec, WavWriter};
        let file = std::env::temp_dir().join(format!("ely-voice-{}.wav", std::process::id()));
        let spec = WavSpec {
            channels: 2,
            sample_rate: 48_000,
            bits_per_sample: 32,
            sample_format: SampleFormat::Float,
        };
        let mut wave = WavWriter::create(&file, spec).unwrap();
        for v in [0_f32, 0.5, f32::NAN, -1.] {
            wave.write_sample(v).unwrap();
        }
        wave.finalize().unwrap();
        let corrupt = decode(&file, None);
        let mut wave = WavWriter::create(&file, spec).unwrap();
        for v in [0_f32, 0.5, 1., -1.] {
            wave.write_sample(v).unwrap();
        }
        wave.finalize().unwrap();
        assert_eq!(decode(&file, None).unwrap().1, vec![0.25, 0.]);
        let size = file.metadata().unwrap().len();
        std::fs::File::options()
            .write(true)
            .open(&file)
            .unwrap()
            .set_len(size - 4)
            .unwrap();
        let partial = decode(&file, None);
        std::fs::remove_file(file).unwrap();
        assert!(corrupt.is_err());
        assert!(partial.is_err());
    }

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
