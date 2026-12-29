
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, AtomicU64, AtomicUsize, Ordering};
use std::time::{Duration, Instant};

use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};

static OUTPUT: AtomicU64 = AtomicU64::new(0);

pub struct Source(std::sync::Mutex<Ticket>);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Ticket(u64);

impl Source {
    pub const fn new() -> Self {
        Self(std::sync::Mutex::new(Ticket(0)))
    }

    pub fn current(&self) -> Ticket {
        *self.0.lock().unwrap_or_else(|e| e.into_inner())
    }

    pub fn reserve(&self) -> Ticket {
        let mut selected = self.0.lock().unwrap_or_else(|e| e.into_inner());
        let mut current = OUTPUT.load(Ordering::Acquire);
        let ticket = loop {
            let next = (current & !1).wrapping_add(2);
            match OUTPUT.compare_exchange_weak(current, next, Ordering::AcqRel, Ordering::Acquire) {
                Ok(_) => break next,
                Err(observed) => current = observed,
            }
        };
        *selected = Ticket(ticket);
        Ticket(ticket)
    }

    pub fn stop(&self) {
        let mut selected = self.0.lock().unwrap_or_else(|e| e.into_inner());
        selected.cancel();
        *selected = Ticket(0);
    }

    pub fn release(&self, ticket: Ticket) -> bool {
        let mut selected = self.0.lock().unwrap_or_else(|e| e.into_inner());
        if *selected != ticket || ticket.0 == 0 {
            return false;
        }
        *selected = Ticket(0);
        ticket.cancel();
        true
    }
}

impl Ticket {
    pub fn live(self) -> bool {
        self.0 != 0 && OUTPUT.load(Ordering::Acquire) & !1 == self.0
    }

    fn cancel(self) {
        if self.0 != 0 {
            let mut current = OUTPUT.load(Ordering::Acquire);
            while current & !1 == self.0 {
                match OUTPUT.compare_exchange_weak(
                    current,
                    self.0.wrapping_add(2),
                    Ordering::AcqRel,
                    Ordering::Acquire,
                ) {
                    Ok(_) => break,
                    Err(observed) => current = observed,
                }
            }
        }
    }

    fn start(self) -> bool {
        self.0 != 0
            && OUTPUT
                .compare_exchange(self.0, self.0 | 1, Ordering::AcqRel, Ordering::Acquire)
                .is_ok()
    }

    fn finish(self) {
        let _ = OUTPUT.compare_exchange(self.0 | 1, self.0, Ordering::AcqRel, Ordering::Acquire);
    }

    fn audible(self) -> bool {
        OUTPUT.load(Ordering::Relaxed) == self.0 | 1
    }

    pub fn play(self, samples: Vec<f32>, rate: u32, stride: usize) -> Result<(), String> {
        if !self.live() {
            return Ok(());
        }
        let device = cpal::default_host()
            .default_output_device()
            .ok_or("Нет устройства вывода звука")?;
        let supported = device
            .default_output_config()
            .map_err(|e| format!("Настройки звука — {e}"))?;
        let config = supported.config();
        let channels = config.channels.max(1) as usize;
        let out_rate = config.sample_rate;
        let data = resample(samples, rate, out_rate, stride)?;
        if !self.live() {
            return Ok(());
        }
        let position = Arc::new(AtomicUsize::new(0));
        let failed = Arc::new(AtomicBool::new(false));
        let error_flag = failed.clone();
        let err = move |_: cpal::Error| error_flag.store(true, Ordering::Release);
        let cursor = position.clone();
        let end = data.len() + stride * out_rate as usize / 5;
        let mut source = Frames {
            data,
            next: 0,
            stride,
            channels,
        };
        let stream = match supported.sample_format() {
            cpal::SampleFormat::F32 => device.build_output_stream::<f32, _, _>(
                config,
                move |out, _| {
                    source.fill(out, self.audible(), |v| v);
                    cursor.store(source.next, Ordering::Release);
                },
                err,
                None,
            ),
            cpal::SampleFormat::I16 => device.build_output_stream::<i16, _, _>(
                config,
                move |out, _| {
                    source.fill(out, self.audible(), |v| {
                        (v.clamp(-1.0, 1.0) * 32767.0) as i16
                    });
                    cursor.store(source.next, Ordering::Release);
                },
                err,
                None,
            ),
            other => return Err(format!("Не поддерживается формат звука {other:?}")),
        }
        .map_err(|e| format!("Не удалось открыть аудиовыход — {e}"))?;
        if !self.start() {
            return Ok(());
        }
        let result = stream
            .play()
            .map_err(|e| format!("Не удалось включить звук — {e}"))
            .and_then(|()| {
                let mut progress = 0;
                let mut changed = Instant::now();
                while self.audible() {
                    if failed.load(Ordering::Acquire) {
                        return Err("Аудиоустройство прервало воспроизведение".into());
                    }
                    let current = position.load(Ordering::Acquire);
                    if current >= end {
                        break;
                    }
                    if progress != current {
                        progress = current;
                        changed = Instant::now();
                    } else if changed.elapsed() >= Duration::from_secs(5) {
                        return Err("Аудиоустройство перестало отвечать".into());
                    }
                    std::thread::sleep(Duration::from_millis(25));
                }
                Ok(())
            });
        self.finish();
        result
    }
}

pub fn playing() -> bool {
    OUTPUT.load(Ordering::Acquire) & 1 != 0
}

pub fn output_rate() -> Option<u32> {
    Some(
        cpal::default_host()
            .default_output_device()?
            .default_output_config()
            .ok()?
            .config()
            .sample_rate,
    )
}

fn resample(
    samples: Vec<f32>,
    rate: u32,
    out_rate: u32,
    stride: usize,
) -> Result<Vec<f32>, String> {
    if rate == 0
        || out_rate == 0
        || !matches!(stride, 1 | 2)
        || samples.is_empty()
        || !samples.len().is_multiple_of(stride)
    {
        return Err("Неверная частота или размер аудиобуфера".into());
    }
    if rate == out_rate {
        return Ok(samples);
    }
    let ratio = rate as f64 / out_rate as f64;
    let frames = ((samples.len() / stride) as f64 / ratio) as usize;
    let mut out = Vec::new();
    let length = frames.checked_mul(stride).ok_or("Слишком много отсчётов")?;
    out.try_reserve_exact(length)
        .map_err(|_| "Недостаточно памяти для звука")?;
    for i in 0..length {
        let p = (i / stride) as f64 * ratio;
        let j = p as usize * stride + i % stride;
        let a = samples[j];
        let b = samples.get(j + stride).copied().unwrap_or(a);
        out.push(a + (b - a) * p.fract() as f32);
    }
    Ok(out)
}

struct Frames {
    data: Vec<f32>,
    next: usize,
    stride: usize,
    channels: usize,
}

impl Frames {
    fn fill<T: Copy>(&mut self, out: &mut [T], active: bool, convert: impl Fn(f32) -> T) {
        if !active {
            out.fill(convert(0.0));
            return;
        }
        for frame in out.chunks_mut(self.channels) {
            let input = self
                .data
                .get(self.next..self.next + self.stride)
                .unwrap_or_default();
            copy_frame(frame, input, &convert);
            self.next += self.stride;
        }
    }
}

fn copy_frame<T: Copy>(frame: &mut [T], input: &[f32], convert: impl Fn(f32) -> T) {
    let finite = |v: f32| if v.is_finite() { v } else { 0.0 };
    match input {
        [mono] => frame.fill(convert(finite(*mono))),
        [left, right] if frame.len() == 1 => {
            frame[0] = convert(finite(*left) * 0.5 + finite(*right) * 0.5)
        }
        [left, right] => {
            frame[0] = convert(finite(*left));
            frame[1] = convert(finite(*right));
            frame[2..].fill(convert(0.0));
        }
        _ => frame.fill(convert(0.0)),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn preview_ticket_only_stops_its_own_stream() {
        let first = Source::new();
        let second = Source::new();
        let old = first.reserve();
        assert!(old.start());
        let next = second.reserve();
        assert!(!old.live() && !old.start());
        assert!(next.start());
        first.stop();
        old.finish();
        assert!(next.audible());
        let latest = second.reserve();
        assert!(!second.release(next));
        assert!(latest.start());
        latest.finish();
        assert!(latest.live() && !playing());
        assert!(second.release(latest));
        assert!(!latest.live());
        std::thread::scope(|workers| {
            for _ in 0..4 {
                workers.spawn(|| {
                    for _ in 0..1000 {
                        first.reserve();
                    }
                });
            }
        });
        assert!(first.current().live());
        first.stop();
    }

    #[test]
    fn stereo_keeps_left_and_right_separate() {
        let mut stereo = [0.0; 2];
        copy_frame(&mut stereo, &[0.75, -0.25], |v| v);
        assert_eq!(stereo, [0.75, -0.25]);
        copy_frame(&mut stereo, &[0.4], |v| v);
        assert_eq!(stereo, [0.4, 0.4]);
        let mut mono = [0.0];
        copy_frame(&mut mono, &[0.75, -0.25], |v| v);
        assert_eq!(mono, [0.25]);
    }

    #[test]
    fn preview_output_silences_cancelled_invalid_and_remaining_frames() {
        let mut samples = Frames {
            data: vec![f32::NAN, 1., -1., 0.4],
            stride: 2,
            channels: 2,
            next: 0,
        };
        let mut out = [1i16; 6];
        samples.fill(&mut out, true, |v| (v * 100.) as i16);
        assert_eq!(out, [0, 100, -100, 40, 0, 0]);
        samples.next = 0;
        samples.fill(&mut out, false, |v| (v * 100.) as i16);
        assert_eq!(out, [0; 6]);
    }

    #[test]
    fn preview_rejects_incomplete_frames_and_keeps_channels_during_conversion() {
        assert!(resample(vec![1.], 0, 48000, 1).is_err());
        assert!(resample(vec![1.], 48000, 48000, 2).is_err());
        assert_eq!(
            resample(vec![-1., 1., 1., -1.], 24000, 48000, 2).unwrap(),
            [-1., 1., 0., 0., 1., -1., 1., -1.]
        );
    }
}
