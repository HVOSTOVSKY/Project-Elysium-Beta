//! Io — DAW.
use std::collections::VecDeque;
use std::path::PathBuf;
use std::sync::Mutex;

use cpal::traits::{DeviceTrait, HostTrait};

#[derive(Clone, Default, Debug, PartialEq)]
pub struct Route {
    pub output: String,
    pub input: String,
}

pub struct Endpoint {
    pub device: cpal::Device,
    pub config: cpal::StreamConfig,
    pub format: cpal::SampleFormat,
}

pub struct Queue {
    q: Mutex<VecDeque<f32>>,
    cap: usize,
}

impl Queue {
    pub fn new(cap: usize) -> Self {
        Self {
            q: Mutex::new(VecDeque::new()),
            cap: cap.max(2),
        }
    }

    pub fn push(&self, samples: &[f32]) {
        let mut q = self.q.lock().unwrap_or_else(|e| e.into_inner());
        q.extend(samples);
        let extra = q.len().saturating_sub(self.cap);
        if extra > 0 {
            q.drain(0..extra);
        }
    }

    pub fn pop(&self, n: usize) -> Vec<f32> {
        let mut q = self.q.lock().unwrap_or_else(|e| e.into_inner());
        let mut out = Vec::with_capacity(n);
        for _ in 0..n {
            out.push(q.pop_front().unwrap_or(0.0));
        }
        out
    }
}

pub fn first_channel(interleaved: &[f32], channels: usize) -> Vec<f32> {
    let channels = channels.max(1);
    interleaved
        .chunks(channels)
        .filter_map(|frame| frame.first().copied())
        .collect()
}

pub fn beats_for(samples: usize, sr: u32, tempo: f64) -> f64 {
    if sr == 0 {
        return 0.0;
    }
    samples as f64 / f64::from(sr) * tempo / 60.0
}

pub struct Follow {
    buf: VecDeque<f32>,
    pos: f64,
    step: f64,
}

impl Follow {
    pub fn new(input_sr: u32, output_sr: u32) -> Self {
        let step = if output_sr == 0 {
            1.0
        } else {
            f64::from(input_sr.max(1)) / f64::from(output_sr)
        };
        Self {
            buf: VecDeque::new(),
            pos: 0.0,
            step,
        }
    }

    pub fn push(&mut self, frame: &[f32]) -> Vec<f32> {
        if (self.step - 1.0).abs() < 1e-6 {
            return frame.to_vec();
        }
        self.buf.extend(frame);
        let mut out = Vec::new();
        while self.pos + 1.0 < self.buf.len() as f64 {
            let i = self.pos.floor() as usize;
            let frac = (self.pos - i as f64) as f32;
            let a = self.buf[i];
            let b = self.buf[i + 1];
            out.push(a + (b - a) * frac);
            self.pos += self.step;
        }
        let drop = (self.pos.floor() as usize).min(self.buf.len());
        if drop > 0 {
            self.buf.drain(0..drop);
            self.pos -= drop as f64;
        }
        out
    }
}

fn devices_path() -> PathBuf {
    super::model::samples_root()
        .parent()
        .map(|p| p.join("devices.json"))
        .unwrap_or_else(|| PathBuf::from("devices.json"))
}

fn read_devices() -> serde_json::Value {
    std::fs::read_to_string(devices_path())
        .ok()
        .and_then(|t| serde_json::from_str(&t).ok())
        .filter(serde_json::Value::is_object)
        .unwrap_or_else(|| serde_json::json!({}))
}

fn write_devices(edit: impl FnOnce(&mut serde_json::Value)) {
    let path = devices_path();
    if let Some(dir) = path.parent() {
        let _ = std::fs::create_dir_all(dir);
    }
    let mut v = read_devices();
    edit(&mut v);
    let _ = std::fs::write(path, v.to_string());
}

pub fn load_route() -> Route {
    let v = read_devices();
    Route {
        output: v["output"].as_str().unwrap_or("").to_string(),
        input: v["input"].as_str().unwrap_or("").to_string(),
    }
}

pub fn save_route(route: &Route) {
    write_devices(|v| {
        v["output"] = serde_json::json!(route.output);
        v["input"] = serde_json::json!(route.input);
    });
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Setup {
    pub buffer: u32,
    pub threads: u32,
    pub lead: u32,
}

impl Default for Setup {
    fn default() -> Self {
        Setup {
            buffer: 512,
            threads: 0,
            lead: 2,
        }
    }
}

pub const BUFFERS: [u32; 6] = [64, 128, 256, 512, 1024, 2048];

pub fn load_setup() -> Setup {
    let v = read_devices();
    let d = Setup::default();
    let n = |k: &str, def: u32| v["audio"][k].as_u64().map(|x| x as u32).unwrap_or(def);
    Setup {
        buffer: n("buffer", d.buffer).clamp(BUFFERS[0], BUFFERS[BUFFERS.len() - 1]),
        threads: n("threads", d.threads).min(64),
        lead: n("lead", d.lead).clamp(1, 8),
    }
}

pub fn save_setup(s: &Setup) {
    write_devices(|v| {
        v["audio"] = serde_json::json!({"buffer": s.buffer, "threads": s.threads, "lead": s.lead})
    });
}

pub struct Ring {
    buf: Box<[std::sync::atomic::AtomicU32]>,
    head: std::sync::atomic::AtomicUsize,
    tail: std::sync::atomic::AtomicUsize,
}

impl Ring {
    pub fn new(frames: usize) -> Ring {
        Ring {
            buf: (0..frames * 2)
                .map(|_| std::sync::atomic::AtomicU32::new(0))
                .collect(),
            head: Default::default(),
            tail: Default::default(),
        }
    }
    pub fn capacity(&self) -> usize {
        self.buf.len() / 2
    }
    pub fn ready(&self) -> usize {
        use std::sync::atomic::Ordering::Acquire;
        self.head
            .load(Acquire)
            .wrapping_sub(self.tail.load(Acquire))
    }
    pub fn push(&self, l: &[f32], r: &[f32]) -> usize {
        use std::sync::atomic::Ordering::{Acquire, Relaxed, Release};
        let head = self.head.load(Relaxed);
        let room = self.capacity() - head.wrapping_sub(self.tail.load(Acquire));
        let n = l.len().min(room);
        let cap = self.capacity();
        for i in 0..n {
            let at = (head + i) % cap * 2;
            self.buf[at].store(l[i].to_bits(), Relaxed);
            self.buf[at + 1].store(r[i].to_bits(), Relaxed);
        }
        self.head.store(head.wrapping_add(n), Release);
        n
    }
    pub fn pop(&self, out: &mut [f32], chans: usize) -> usize {
        use std::sync::atomic::Ordering::{Acquire, Relaxed, Release};
        let tail = self.tail.load(Relaxed);
        let have = self.head.load(Acquire).wrapping_sub(tail);
        let n = (out.len() / chans.max(1)).min(have);
        let cap = self.capacity();
        for i in 0..n {
            let at = (tail + i) % cap * 2;
            let o = i * chans;
            out[o] = f32::from_bits(self.buf[at].load(Relaxed));
            if chans > 1 {
                out[o + 1] = f32::from_bits(self.buf[at + 1].load(Relaxed));
            }
            for c in 2..chans {
                out[o + c] = 0.0;
            }
        }
        self.tail.store(tail.wrapping_add(n), Release);
        n
    }
    pub fn clear(&self) {
        use std::sync::atomic::Ordering::{Acquire, Release};
        self.tail.store(self.head.load(Acquire), Release);
    }
}

pub fn output_names() -> Vec<String> {
    names(true)
}

pub fn input_names() -> Vec<String> {
    names(false)
}

fn device_name(device: &cpal::Device) -> Option<String> {
    device
        .description()
        .ok()
        .map(|info| info.name().to_string())
}

fn names(output: bool) -> Vec<String> {
    let host = cpal::default_host();
    let list = if output {
        host.output_devices()
    } else {
        host.input_devices()
    };
    list.ok()
        .map(|it| it.filter_map(|device| device_name(&device)).collect())
        .unwrap_or_default()
}

pub fn open_output(name: &str, buffer: u32) -> Result<Endpoint, String> {
    let device = find(true, name)?;
    let supported = device.default_output_config().map_err(|e| e.to_string())?;
    let mut config = supported.config();
    if let cpal::SupportedBufferSize::Range { min, max } = supported.buffer_size() {
        config.buffer_size = cpal::BufferSize::Fixed(buffer.clamp(*min, *max));
    }
    Ok(Endpoint {
        config,
        format: supported.sample_format(),
        device,
    })
}

pub fn open_input(name: &str, rate: u32) -> Result<Endpoint, String> {
    let device = find(false, name)?;
    let ranges: Vec<_> = device
        .supported_input_configs()
        .map_err(|e| e.to_string())?
        .collect();
    let mut best = None;
    for range in ranges {
        let f32 = range.sample_format() == cpal::SampleFormat::F32;
        let i16 = range.sample_format() == cpal::SampleFormat::I16;
        if !f32 && !i16 {
            continue;
        }
        let sr = rate.clamp(range.min_sample_rate(), range.max_sample_rate());
        let score = (sr == rate) as i32 * 8 + f32 as i32 * 4;
        if best.as_ref().map(|(have, _)| score > *have).unwrap_or(true) {
            best = Some((score, range.with_sample_rate(sr)));
        }
    }
    let cfg = best.ok_or("вход не открывается в f32 или i16")?.1;
    Ok(Endpoint {
        format: cfg.sample_format(),
        config: cfg.config(),
        device,
    })
}

fn find(output: bool, name: &str) -> Result<cpal::Device, String> {
    let host = cpal::default_host();
    if !name.is_empty() {
        let list = if output {
            host.output_devices()
        } else {
            host.input_devices()
        };
        if let Some(dev) = list
            .map_err(|e| e.to_string())?
            .find(|d| device_name(d).as_deref() == Some(name))
        {
            return Ok(dev);
        }
    }
    let fallback = if output {
        host.default_output_device()
    } else {
        host.default_input_device()
    };
    fallback.ok_or_else(|| {
        if output {
            "нет устройства вывода".to_string()
        } else {
            "нет устройства ввода".to_string()
        }
    })
}

pub fn write_stereo(path: &std::path::Path, sr: u32, mono: &[f32]) -> Result<(), String> {
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    }
    let spec = hound::WavSpec {
        channels: 2,
        sample_rate: sr,
        bits_per_sample: 32,
        sample_format: hound::SampleFormat::Float,
    };
    let mut writer = hound::WavWriter::create(path, spec).map_err(|e| e.to_string())?;
    for &sample in mono {
        let sample = if sample.is_finite() { sample } else { 0.0 };
        writer.write_sample(sample).map_err(|e| e.to_string())?;
        writer.write_sample(sample).map_err(|e| e.to_string())?;
    }
    writer.finalize().map_err(|e| e.to_string())
}

#[cfg(test)]
mod ring_tests {
    use super::Ring;

    #[test]
    fn ring_keeps_order_and_refuses_overflow() {
        let r = Ring::new(8);
        assert_eq!(r.push(&[1.0, 2.0, 3.0], &[-1.0, -2.0, -3.0]), 3);
        let mut out = [0.0f32; 4];
        assert_eq!(r.pop(&mut out, 2), 2);
        assert_eq!(out, [1.0, -1.0, 2.0, -2.0]);
        assert_eq!(
            r.push(&[0.5; 10], &[0.5; 10]),
            7,
            "в кольце осталось место на 7 кадров"
        );
        assert_eq!(r.ready(), 8);
        let mut big = [0.0f32; 40];
        assert_eq!(r.pop(&mut big, 2), 8);
        assert_eq!(&big[..2], &[3.0, -3.0]);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn first_input_is_the_xlr_channel() {
        let stereo = [0.2, 0.9, -0.4, 0.1, 0.5, -0.7];
        assert_eq!(first_channel(&stereo, 2), vec![0.2, -0.4, 0.5]);
        assert_eq!(first_channel(&[0.3, -0.2], 1), vec![0.3, -0.2]);
    }

    #[test]
    fn queue_drops_the_oldest_when_the_mic_runs_ahead() {
        let q = Queue::new(4);
        q.push(&[1.0, 2.0, 3.0, 4.0, 5.0]);
        assert_eq!(q.pop(4), vec![2.0, 3.0, 4.0, 5.0]);
        assert_eq!(q.pop(2), vec![0.0, 0.0]);
    }

    #[test]
    fn one_second_at_120_is_two_beats() {
        assert!((beats_for(48_000, 48_000, 120.0) - 2.0).abs() < 1e-9);
    }

    #[test]
    fn matching_rates_keep_every_sample() {
        let mut follow = Follow::new(48_000, 48_000);
        assert_eq!(follow.push(&[0.1, 0.2, 0.3]), vec![0.1, 0.2, 0.3]);
    }
}
