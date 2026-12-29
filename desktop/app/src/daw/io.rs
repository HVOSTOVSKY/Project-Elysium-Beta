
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
        let cap = cap.max(2);
        Self {
            q: Mutex::new(VecDeque::with_capacity(cap)),
            cap,
        }
    }

    pub fn push(&self, samples: &[f32]) {
        let samples = &samples[samples.len().saturating_sub(self.cap)..];
        let mut q = self.q.lock().unwrap_or_else(|e| e.into_inner());
        let extra = q.len().saturating_sub(self.cap - samples.len());
        q.drain(..extra);
        q.extend(samples);
    }

    pub fn pop_into(&self, out: &mut [f32]) {
        let mut q = self.q.lock().unwrap_or_else(|e| e.into_inner());
        let take = out.len().min(q.len());
        let (head, tail) = q.as_slices();
        let first = take.min(head.len());
        out[..first].copy_from_slice(&head[..first]);
        out[first..take].copy_from_slice(&tail[..take - first]);
        q.drain(..take);
        drop(q);
        out[take..].fill(0.0);
    }
}

pub fn beats_for(samples: usize, sr: u32, tempo: f64) -> f64 {
    if sr == 0 {
        return 0.0;
    }
    samples as f64 / f64::from(sr) * tempo / 60.0
}

pub struct Follow {
    previous: Option<f32>,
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
            previous: None,
            pos: 0.0,
            step,
        }
    }

    pub fn capture<T: Copy>(
        &mut self,
        input: &[T],
        channels: usize,
        convert: impl Fn(T) -> f32,
        q: &Queue,
    ) {
        let channels = channels.max(1);
        let mut block = [0.0; 256];
        let mut used = 0;
        let mut emit = |value| {
            block[used] = value;
            used += 1;
            if used == block.len() {
                q.push(&block);
                used = 0;
            }
        };
        if (self.step - 1.0).abs() < 1e-6 {
            for &sample in input.iter().step_by(channels) {
                emit(convert(sample));
            }
        } else {
            let offset = usize::from(self.previous.is_some());
            let len = offset + input.len().div_ceil(channels);
            let sample = |i: usize| {
                if i < offset {
                    self.previous.unwrap_or_default()
                } else {
                    convert(input[(i - offset) * channels])
                }
            };
            while self.pos + 1.0 < len as f64 {
                let i = self.pos as usize;
                let frac = (self.pos - i as f64) as f32;
                let a = sample(i);
                emit(a + (sample(i + 1) - a) * frac);
                self.pos += self.step;
            }
            let consumed = (self.pos as usize).min(len);
            self.previous = (consumed < len).then(|| sample(consumed));
            self.pos -= consumed as f64;
        }
        if used > 0 {
            q.push(&block[..used]);
        }
    }
}

fn devices_path() -> PathBuf {
    super::model::samples_root()
        .parent()
        .map(|p| p.join("devices.json"))
        .unwrap_or_else(|| PathBuf::from("devices.json"))
}

fn read_devices(path: &std::path::Path) -> Result<serde_json::Value, String> {
    if path.is_symlink() {
        return Err("Ссылка вместо файла настроек звука".to_owned());
    }
    let raw = match std::fs::read(path) {
        Ok(raw) => raw,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => return Ok(serde_json::json!({})),
        Err(e) => return Err(e.to_string()),
    };
    let v: serde_json::Value =
        serde_json::from_slice(&raw).map_err(|e| format!("devices.json повреждён. {e}"))?;
    if !v.is_object() {
        return Err("В devices.json нужен объект настроек".to_owned());
    }
    Ok(v)
}

fn write_devices(
    path: &std::path::Path,
    edit: impl FnOnce(&mut serde_json::Value),
) -> Result<(), String> {
    use std::io::Write;
    let job = super::deliver::Scratch::beside(path)?;
    let lock = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(path.with_extension("lock"))
        .map_err(|e| e.to_string())?;
    lock.try_lock()
        .map_err(|e| format!("Настройки звука заняты. {e}"))?;
    let mut v = read_devices(path)?;
    edit(&mut v);
    let tmp = job.0.join("devices.json");
    let mut file = std::fs::File::create(&tmp).map_err(|e| e.to_string())?;
    file.write_all(v.to_string().as_bytes())
        .map_err(|e| e.to_string())?;
    file.sync_all().map_err(|e| e.to_string())?;
    drop(file);
    std::fs::rename(tmp, path).map_err(|e| e.to_string())
}

pub fn load_route() -> Route {
    let v = read_devices(&devices_path()).unwrap_or_default();
    Route {
        output: v["output"].as_str().unwrap_or("").to_string(),
        input: v["input"].as_str().unwrap_or("").to_string(),
    }
}

pub fn save_route(route: &Route) -> Result<(), String> {
    write_devices(&devices_path(), |v| {
        v["output"] = serde_json::json!(route.output);
        v["input"] = serde_json::json!(route.input);
    })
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
    let v = read_devices(&devices_path()).unwrap_or_default();
    let d = Setup::default();
    let n = |k: &str, def: u32| {
        v["audio"][k]
            .as_u64()
            .and_then(|x| u32::try_from(x).ok())
            .unwrap_or(def)
    };
    Setup {
        buffer: n("buffer", d.buffer).clamp(BUFFERS[0], BUFFERS[BUFFERS.len() - 1]),
        threads: n("threads", d.threads).min(64),
        lead: n("lead", d.lead).clamp(1, 8),
    }
}

pub fn save_setup(s: &Setup) -> Result<(), String> {
    write_devices(&devices_path(), |v| {
        if !v["audio"].is_object() {
            v["audio"] = serde_json::json!({});
        }
        v["audio"]["buffer"] = s.buffer.into();
        v["audio"]["threads"] = s.threads.into();
        v["audio"]["lead"] = s.lead.into();
    })
}

#[cfg(test)]
#[test]
fn device_settings_keep_unknown_keys_and_damaged_original() {
    let folder = super::deliver::Scratch::beside(&std::env::temp_dir().join("settings")).unwrap();
    let path = folder.0.join("devices.json");
    std::fs::write(&path, b"{invalid").unwrap();
    assert!(write_devices(&path, |v| v["input"] = "Mic".into()).is_err());
    assert_eq!(std::fs::read(&path).unwrap(), b"{invalid");
    std::fs::write(&path, r#"{"output":"Speakers","future":42}"#).unwrap();
    write_devices(&path, |v| v["input"] = "Mic".into()).unwrap();
    let value = read_devices(&path).unwrap();
    assert_eq!(
        value,
        serde_json::json!({"input":"Mic","output":"Speakers","future":42})
    );
    let guard = std::fs::File::create(path.with_extension("lock")).unwrap();
    guard.lock().unwrap();
    assert!(write_devices(&path, |v| v["input"] = "Other".into()).is_err());
    assert_eq!(read_devices(&path).unwrap(), value);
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
        let n = l.len().min(r.len()).min(room);
        let cap = self.capacity();
        for i in 0..n {
            let at = head.wrapping_add(i) % cap * 2;
            self.buf[at].store(l[i].to_bits(), Relaxed);
            self.buf[at + 1].store(r[i].to_bits(), Relaxed);
        }
        self.head.store(head.wrapping_add(n), Release);
        n
    }
    pub fn pop(&self, out: &mut [f32], chans: usize) -> usize {
        self.read(out, chans, |v| v)
    }

    pub fn pop_i16(&self, out: &mut [i16], chans: usize) -> usize {
        self.read(out, chans, |v| (v.clamp(-1.0, 1.0) * 32767.0) as i16)
    }

    fn read<T: Default + Copy>(
        &self,
        out: &mut [T],
        chans: usize,
        convert: impl Fn(f32) -> T,
    ) -> usize {
        use std::sync::atomic::Ordering::{Acquire, Relaxed, Release};
        let tail = self.tail.load(Relaxed);
        let have = self.head.load(Acquire).wrapping_sub(tail);
        let chans = chans.max(1);
        let n = (out.len() / chans).min(have);
        let cap = self.capacity();
        for (i, frame) in out.chunks_exact_mut(chans).take(n).enumerate() {
            let at = tail.wrapping_add(i) % cap * 2;
            frame[0] = convert(f32::from_bits(self.buf[at].load(Relaxed)));
            if chans > 1 {
                frame[1] = convert(f32::from_bits(self.buf[at + 1].load(Relaxed)));
                frame[2..].fill(T::default());
            }
        }
        out[n * chans..].fill(T::default());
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
    fn signed_output_clamps_and_silences_unused_channels_and_missing_frames() {
        let ring = Ring::new(4);
        ring.push(&[2.0, -0.5], &[-1.5, 0.5]);
        let mut out = [77_i16; 10];
        assert_eq!(ring.pop_i16(&mut out, 3), 2);
        assert_eq!(out, [32767, -32767, 0, -16383, 16383, 0, 0, 0, 0, 0]);
    }

    #[test]
    fn unequal_channels_write_only_complete_frames() {
        let ring = Ring::new(4);
        assert_eq!(ring.push(&[1.0, 2.0], &[-1.0]), 1);
        assert_eq!(ring.ready(), 1);
    }

    #[test]
    fn ring_survives_counter_wrap() {
        use std::sync::atomic::Ordering::Relaxed;

        let ring = Ring::new(4);
        ring.head.store(usize::MAX, Relaxed);
        ring.tail.store(usize::MAX, Relaxed);
        assert_eq!(ring.push(&[1.0, 0.5], &[-1.0, -0.5]), 2);
        let mut out = [0.0; 4];
        assert_eq!(ring.pop(&mut out, 2), 2);
        assert_eq!(out, [1.0, -1.0, 0.5, -0.5]);
        assert_eq!(ring.ready(), 0);
    }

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

    fn read<const N: usize>(queue: &Queue) -> [f32; N] {
        let mut out = [f32::NAN; N];
        queue.pop_into(&mut out);
        out
    }

    #[test]
    fn microphone_queue_keeps_capacity_for_large_device_blocks() {
        let queue = Queue::new(4);
        let capacity = queue.q.lock().unwrap().capacity();
        queue.push(&[1.0; 8192]);
        queue.push(&[2.0, 3.0]);
        assert_eq!(queue.q.lock().unwrap().capacity(), capacity);
    }

    #[test]
    fn first_input_is_the_xlr_channel() {
        let stereo = [0.2, 0.9, -0.4, 0.1, 0.5, -0.7];
        let q = Queue::new(5);
        let mut follow = Follow::new(48_000, 48_000);
        follow.capture(&stereo, 2, |s| s, &q);
        follow.capture(&[0.3, -0.2], 1, |s| s, &q);
        assert_eq!(read::<5>(&q), [0.2, -0.4, 0.5, 0.3, -0.2]);
    }

    #[test]
    fn queue_drops_the_oldest_when_the_mic_runs_ahead() {
        let q = Queue::new(4);
        q.push(&[1.0, 2.0, 3.0, 4.0, 5.0]);
        assert_eq!(read::<4>(&q), [2.0, 3.0, 4.0, 5.0]);
        assert_eq!(read::<2>(&q), [0.0, 0.0]);
    }

    #[test]
    fn one_second_at_120_is_two_beats() {
        assert!((beats_for(48_000, 48_000, 120.0) - 2.0).abs() < 1e-9);
    }

    #[test]
    fn matching_rates_keep_every_sample() {
        let mut follow = Follow::new(48_000, 48_000);
        let q = Queue::new(3);
        follow.capture(&[0.1, 0.2, 0.3], 1, |s| s, &q);
        assert_eq!(read::<3>(&q), [0.1, 0.2, 0.3]);
    }

    #[test]
    fn signed_input_interpolates_across_callbacks() {
        let q = Queue::new(6);
        let mut follow = Follow::new(24_000, 48_000);
        for buf in [vec![i16::MIN, 7], vec![], vec![0, 7, 16384, 7, 0, 7]] {
            follow.capture(&buf, 2, |s| f32::from(s) / 32768.0, &q);
        }
        assert_eq!(read::<6>(&q), [-1.0, -0.5, 0.0, 0.25, 0.5, 0.25]);
    }

    #[test]
    fn downsampling_can_skip_an_entire_small_callback() {
        let q = Queue::new(4);
        let mut follow = Follow::new(192_000, 48_000);
        for i in 0..15 {
            follow.capture(&[i as f32], 1, |s| s, &q);
        }
        assert_eq!(read::<4>(&q), [0.0, 4.0, 8.0, 12.0]);
    }
}
