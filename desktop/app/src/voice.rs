
use std::io::Cursor;
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::mpsc;
use std::sync::{Arc, Mutex};
use std::time::Instant;

use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};

pub const LIMIT_SECS: f32 = 48.0;
const RATE: u32 = 16_000;

struct Take {
    samples: Arc<Mutex<Vec<f32>>>,
    rate: u32,
    stop: mpsc::Sender<()>,
    started: Instant,
}

static TAKE: Mutex<Option<Take>> = Mutex::new(None);
static LEVEL: AtomicU32 = AtomicU32::new(0);
static FAILED: AtomicBool = AtomicBool::new(false);

pub fn level() -> f32 {
    f32::from_bits(LEVEL.load(Ordering::Relaxed))
}

pub fn seconds() -> f32 {
    TAKE.lock()
        .ok()
        .and_then(|t| t.as_ref().map(|t| t.started.elapsed().as_secs_f32()))
        .unwrap_or(0.0)
}

pub fn failed() -> bool {
    FAILED.load(Ordering::Relaxed)
}

pub fn start() -> Result<(), String> {
    let mut slot = TAKE.lock().map_err(|_| "запись заклинило")?;
    if slot.is_some() {
        return Ok(());
    }
    FAILED.store(false, Ordering::Relaxed);
    LEVEL.store(0, Ordering::Relaxed);
    let samples = Arc::new(Mutex::new(Vec::<f32>::with_capacity(48_000 * 50)));
    let (stop_tx, stop_rx) = mpsc::channel::<()>();
    let (ready_tx, ready_rx) = mpsc::channel::<Result<u32, String>>();
    let sink = samples.clone();
    std::thread::Builder::new()
        .name("ely-mic".into())
        .spawn(move || {
            let opened = open(sink);
            match opened {
                Ok((stream, rate)) => {
                    let _ = ready_tx.send(Ok(rate));
                    let _ = stop_rx.recv(); // Wait for the stop command or channel closure.
                    drop(stream);
                }
                Err(e) => {
                    let _ = ready_tx.send(Err(e));
                }
            }
        })
        .map_err(|e| e.to_string())?;
    let rate = ready_rx
        .recv()
        .map_err(|_| "нить микрофона умерла".to_string())??;
    *slot = Some(Take {
        samples,
        rate,
        stop: stop_tx,
        started: Instant::now(),
    });
    Ok(())
}

fn open(sink: Arc<Mutex<Vec<f32>>>) -> Result<(cpal::Stream, u32), String> {
    let host = cpal::default_host();
    let device = host.default_input_device().ok_or("микрофон не найден")?;
    let supported = device
        .default_input_config()
        .map_err(|e| format!("микрофон: {e}"))?;
    let format = supported.sample_format();
    let config = supported.config();
    let channels = config.channels.max(1) as usize;
    let rate = config.sample_rate;
    let err = |e: cpal::Error| {
        eprintln!("микрофон: {e}");
        FAILED.store(true, Ordering::Relaxed);
    };
    fn push<T: Copy>(data: &[T], channels: usize, sink: &Mutex<Vec<f32>>, conv: fn(T) -> f32) {
        let mut peak = 0f32;
        if let Ok(mut buf) = sink.lock() {
            for frame in data.chunks(channels) {
                let v = frame.iter().map(|&s| conv(s)).sum::<f32>() / channels as f32;
                peak = peak.max(v.abs());
                buf.push(v);
            }
        }
        let old = f32::from_bits(LEVEL.load(Ordering::Relaxed));
        let new = if peak > old {
            peak
        } else {
            old * 0.85 + peak * 0.15
        };
        LEVEL.store(new.min(1.0).to_bits(), Ordering::Relaxed);
    }
    let stream = match format {
        cpal::SampleFormat::F32 => device.build_input_stream::<f32, _, _>(
            config,
            move |d: &[f32], _: &_| push(d, channels, &sink, |s| s),
            err,
            None,
        ),
        cpal::SampleFormat::I16 => device.build_input_stream::<i16, _, _>(
            config,
            move |d: &[i16], _: &_| push(d, channels, &sink, |s| s as f32 / 32768.0),
            err,
            None,
        ),
        cpal::SampleFormat::I32 => device.build_input_stream::<i32, _, _>(
            config,
            move |d: &[i32], _: &_| push(d, channels, &sink, |s| s as f32 / 2_147_483_648.0),
            err,
            None,
        ),
        other => return Err(format!("формат микрофона {other:?} не поддержан")),
    }
    .map_err(|e| format!("микрофон не открылся: {e}"))?;
    stream
        .play()
        .map_err(|e| format!("микрофон не запустился: {e}"))?;
    Ok((stream, rate))
}

pub fn cancel() {
    if let Ok(mut slot) = TAKE.lock()
        && let Some(take) = slot.take()
    {
        let _ = take.stop.send(());
    }
    LEVEL.store(0, Ordering::Relaxed);
}

pub fn finish() -> Result<Option<Vec<u8>>, String> {
    let take = TAKE.lock().map_err(|_| "запись заклинило")?.take();
    LEVEL.store(0, Ordering::Relaxed);
    let Some(take) = take else { return Ok(None) };
    let _ = take.stop.send(());
    let raw = std::mem::take(&mut *take.samples.lock().map_err(|_| "запись заклинило")?);
    if raw.len() < (take.rate as usize) / 3 {
        return Ok(None);
    }
    let mono = resample(&raw, take.rate, RATE);
    let limit = (LIMIT_SECS * RATE as f32) as usize;
    Ok(Some(wav(&mono[..mono.len().min(limit)])?))
}

fn resample(src: &[f32], from: u32, to: u32) -> Vec<f32> {
    if from == to || src.is_empty() {
        return src.to_vec();
    }
    let ratio = from as f64 / to as f64;
    let n = ((src.len() as f64) / ratio).floor() as usize;
    let mut out = Vec::with_capacity(n);
    for i in 0..n {
        let start = i as f64 * ratio;
        let end = ((i + 1) as f64 * ratio).min(src.len() as f64);
        let (a, b) = (start.floor() as usize, (end.ceil() as usize).min(src.len()));
        if ratio > 1.0 && b > a {
            out.push(src[a..b].iter().sum::<f32>() / (b - a) as f32);
        } else {
            let j = start.floor() as usize;
            let t = (start - j as f64) as f32;
            let x0 = src[j.min(src.len() - 1)];
            let x1 = src[(j + 1).min(src.len() - 1)];
            out.push(x0 + (x1 - x0) * t);
        }
    }
    out
}

fn wav(samples: &[f32]) -> Result<Vec<u8>, String> {
    let peak = samples.iter().fold(0f32, |m, s| m.max(s.abs())).max(1e-4);
    let gain = (0.9 / peak).clamp(1.0, 8.0);
    let spec = hound::WavSpec {
        channels: 1,
        sample_rate: RATE,
        bits_per_sample: 16,
        sample_format: hound::SampleFormat::Int,
    };
    let mut cur = Cursor::new(Vec::new());
    {
        let mut w = hound::WavWriter::new(&mut cur, spec).map_err(|e| e.to_string())?;
        for s in samples {
            w.write_sample(((s * gain).clamp(-1.0, 1.0) * 32767.0) as i16)
                .map_err(|e| e.to_string())?;
        }
        w.finalize().map_err(|e| e.to_string())?;
    }
    Ok(cur.into_inner())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn resample_keeps_duration() {
        let one_sec = vec![0.1f32; 48_000];
        let out = resample(&one_sec, 48_000, 16_000);
        assert_eq!(out.len(), 16_000);
        assert!((out[100] - 0.1).abs() < 1e-6);
    }

    #[test]
    #[ignore = "Record 1.5 seconds of live microphone input"]
    fn mic_live() {
        start().unwrap();
        std::thread::sleep(std::time::Duration::from_millis(1500));
        let lvl = level();
        let wav = finish().unwrap().expect("запись пустая");
        eprintln!("уровень {lvl:.3}, WAV {} байт", wav.len());
        assert!(wav.len() > 30_000);
    }

    #[test]
    fn wav_is_riff_16k_mono() {
        let w = wav(&vec![0.0f32; 1600]).unwrap();
        assert_eq!(&w[..4], b"RIFF");
        let r = hound::WavReader::new(Cursor::new(w)).unwrap();
        assert_eq!(r.spec().sample_rate, 16_000);
        assert_eq!(r.spec().channels, 1);
        assert_eq!(r.len(), 1600);
    }
}
