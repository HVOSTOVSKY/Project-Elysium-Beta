
use std::path::Path;

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Fmt {
    Wav,
    Flac,
    Mp3,
    Ogg,
}

impl Fmt {
    pub fn ext(self) -> &'static str {
        match self {
            Fmt::Wav => "wav",
            Fmt::Flac => "flac",
            Fmt::Mp3 => "mp3",
            Fmt::Ogg => "ogg",
        }
    }

    pub fn title(self) -> &'static str {
        match self {
            Fmt::Wav => "WAV",
            Fmt::Flac => "FLAC",
            Fmt::Mp3 => "MP3",
            Fmt::Ogg => "OGG Vorbis",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Delivery {
    pub rate: u32,
    pub bits: u16,
    pub float: bool,
    pub ceiling_db: f32,
    pub fmt: Fmt,
    pub bitrate: u16,
    pub vorbis_quality: u8,
    pub dither: bool,
}

const fn d(rate: u32, bits: u16, float: bool, fmt: Fmt) -> Delivery {
    Delivery {
        rate,
        bits,
        float,
        ceiling_db: -1.0,
        fmt,
        bitrate: 320,
        vorbis_quality: 8,
        dither: bits == 16,
    }
}

pub const MIXES: [(&str, Delivery); 10] = [
    ("WAV · 16 бит · 48 кГц", d(48_000, 16, false, Fmt::Wav)),
    ("WAV · 24 бит · 48 кГц", d(48_000, 24, false, Fmt::Wav)),
    ("WAV · 32 float · 48 кГц", d(48_000, 32, true, Fmt::Wav)),
    ("WAV · 16 бит · 44.1 кГц", d(44_100, 16, false, Fmt::Wav)),
    ("WAV · 24 бит · 44.1 кГц", d(44_100, 24, false, Fmt::Wav)),
    ("WAV · 32 float · 44.1 кГц", d(44_100, 32, true, Fmt::Wav)),
    ("FLAC · 24 бит · 48 кГц", d(48_000, 24, false, Fmt::Flac)),
    ("FLAC · 16 бит · 44.1 кГц", d(44_100, 16, false, Fmt::Flac)),
    ("MP3 · 320 кбит/с · 44.1 кГц", d(44_100, 32, true, Fmt::Mp3)),
    (
        "OGG Vorbis · q8 (~256 кбит/с) · 48 кГц",
        d(48_000, 32, true, Fmt::Ogg),
    ),
];

#[derive(Clone, Copy, serde::Serialize, serde::Deserialize)]
#[serde(default)]
pub struct Settings {
    pub format: i32,
    pub rate: i32,
    pub depth: i32,
    pub mp3: i32,
    pub vorbis: i32,
    pub ceiling: i32,
    pub tail: i32,
    pub dither: bool,
}

impl Default for Settings {
    fn default() -> Self {
        Self {
            format: 0,
            rate: 1,
            depth: 1,
            mp3: 3,
            vorbis: 3,
            ceiling: 2,
            tail: 1,
            dither: true,
        }
    }
}

impl Settings {
    pub fn delivery(self) -> Delivery {
        let fmt = [Fmt::Wav, Fmt::Flac, Fmt::Mp3, Fmt::Ogg][self.format.clamp(0, 3) as usize];
        let depth = [16, 24, 32][self.depth.clamp(0, 2) as usize];
        let bits = match fmt {
            Fmt::Wav => depth,
            Fmt::Flac => depth.min(24),
            Fmt::Mp3 | Fmt::Ogg => 32,
        };
        Delivery {
            fmt,
            bits,
            float: bits == 32,
            rate: if self.rate == 0 { 44_100 } else { 48_000 },
            dither: bits == 16 && self.dither,
            ceiling_db: [f32::INFINITY, 0.0, -1.0, -3.0, -6.0][self.ceiling.clamp(0, 4) as usize],
            bitrate: [128, 192, 256, 320][self.mp3.clamp(0, 3) as usize],
            vorbis_quality: [2, 4, 6, 8, 10][self.vorbis.clamp(0, 4) as usize],
        }
    }

    pub fn bounds(self, length: f64, selection: Option<(f64, f64)>) -> (f64, f64) {
        selection.unwrap_or_else(|| {
            (
                0.0,
                length + [0.0, 2.0, 4.0, 8.0][self.tail.clamp(0, 3) as usize],
            )
        })
    }

    pub fn load(path: &Path) -> Self {
        std::fs::read(path)
            .ok()
            .and_then(|s| serde_json::from_slice(&s).ok())
            .unwrap_or_default()
    }

    pub fn save(self, path: &Path) -> Result<(), String> {
        let data = serde_json::to_vec(&self).map_err(|e| e.to_string())?;
        crate::atomic_file::write(path, &data).map_err(|e| e.to_string())
    }
}

pub(super) use crate::atomic_file::Scratch;

pub fn ceiling_gain(peak: f32, ceiling_db: f32) -> f32 {
    let ceiling = 10f32.powf(ceiling_db / 20.0);
    if !peak.is_finite() || peak <= ceiling || peak <= 1e-8 {
        1.0
    } else {
        ceiling / peak
    }
}

pub struct Dither {
    state: u32,
}

impl Dither {
    pub fn new(seed: u32) -> Self {
        Self { state: seed.max(1) }
    }

    fn unit(&mut self) -> f32 {
        self.state = self.state.wrapping_mul(1664525).wrapping_add(1013904223);
        (self.state >> 8) as f32 / 16_777_216.0 - 0.5
    }

    pub fn tpdf(&mut self) -> f32 {
        self.unit() + self.unit()
    }
}

pub fn quantize_i16(sample: f32, dither: Option<&mut Dither>) -> i16 {
    let scaled = sample * 32_767.0;
    let noise = dither.map(|d| d.tpdf()).unwrap_or(0.0);
    (scaled + noise).round().clamp(-32_767.0, 32_767.0) as i16
}

pub fn quantize_i24(sample: f32) -> i32 {
    (sample * 8_388_607.0)
        .round()
        .clamp(-8_388_607.0, 8_388_607.0) as i32
}

pub fn write_mix(path: &Path, interleaved: &[f32], delivery: Delivery) -> Result<(), String> {
    let job = Scratch::beside(path)?;
    let wav = job.0.join("mix.wav");
    write_wav(&wav, interleaved, delivery)?;
    let finished = if delivery.fmt == Fmt::Wav {
        wav
    } else {
        let encoded = job.0.join(format!("mix.{}", delivery.fmt.ext()));
        let mut command = std::process::Command::new("ffmpeg");
        command
            .args(["-nostdin", "-hide_banner", "-loglevel", "error", "-i"])
            .arg(&wav);
        match delivery.fmt {
            Fmt::Flac => {
                command.args(["-c:a", "flac", "-compression_level", "8"]);
            }
            Fmt::Mp3 => {
                command
                    .args(["-c:a", "libmp3lame", "-b:a"])
                    .arg(format!("{}k", delivery.bitrate));
            }
            Fmt::Ogg => {
                command
                    .args(["-c:a", "libvorbis", "-q:a"])
                    .arg(delivery.vorbis_quality.to_string());
            }
            Fmt::Wav => unreachable!(),
        }
        let out = command
            .arg(&encoded)
            .output()
            .map_err(|e| format!("Нужен ffmpeg для {}: {e}", delivery.fmt.title()))?;
        if !out.status.success() {
            return Err(format!(
                "ffmpeg: {}",
                String::from_utf8_lossy(&out.stderr)
                    .lines()
                    .last()
                    .unwrap_or("ошибка кодирования")
            ));
        }
        encoded
    };
    std::fs::rename(finished, path).map_err(|e| e.to_string())
}

fn write_wav(path: &Path, interleaved: &[f32], delivery: Delivery) -> Result<(), String> {
    let peak =
        interleaved.iter().copied().fold(
            0.0f32,
            |m, x| if x.is_finite() { m.max(x.abs()) } else { m },
        );
    let gain = ceiling_gain(peak, delivery.ceiling_db);
    let spec = hound::WavSpec {
        channels: 2,
        sample_rate: delivery.rate,
        bits_per_sample: if delivery.float { 32 } else { delivery.bits },
        sample_format: if delivery.float {
            hound::SampleFormat::Float
        } else {
            hound::SampleFormat::Int
        },
    };
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    }
    let mut writer = hound::WavWriter::create(path, spec).map_err(|e| e.to_string())?;
    let mut dither = Dither::new(0x4c31_0001);
    for &sample in interleaved {
        let sample = if sample.is_finite() {
            sample * gain
        } else {
            0.0
        };
        if delivery.float {
            writer.write_sample(sample).map_err(|e| e.to_string())?;
        } else if delivery.bits == 24 {
            writer
                .write_sample(quantize_i24(sample))
                .map_err(|e| e.to_string())?;
        } else {
            writer
                .write_sample(quantize_i16(sample, delivery.dither.then_some(&mut dither)))
                .map_err(|e| e.to_string())?;
        }
    }
    writer.finalize().map_err(|e| e.to_string())
}

#[cfg(test)]
pub fn write_midi(
    path: &Path,
    tempo: f64,
    tracks: &[Vec<(f64, f64, u8, u8)>],
) -> Result<(), String> {
    let parts: Vec<MidiPart> = tracks
        .iter()
        .map(|n| MidiPart {
            name: String::new(),
            program: None,
            drums: false,
            notes: n.clone(),
        })
        .collect();
    write_midi_parts(path, tempo, (4, 4), &parts)
}

pub struct MidiPart {
    pub name: String,
    pub program: Option<u8>,
    pub drums: bool,
    pub notes: Vec<(f64, f64, u8, u8)>,
}

pub fn channels(drums: &[bool]) -> Vec<u8> {
    let mut next = 0u8;
    drums
        .iter()
        .map(|&d| {
            if d {
                return 9;
            }
            let c = next;
            next = if next == 8 { 10 } else { (next + 1) % 16 };
            c
        })
        .collect()
}

#[cfg(test)]
pub fn write_midi_parts(
    path: &Path,
    tempo: f64,
    meter: (u8, u8),
    parts: &[MidiPart],
) -> Result<(), String> {
    write_tracks(path, tempo_track(tempo, meter, None)?, parts)
}

pub(super) fn write_song_midi(
    path: &Path,
    song: &super::model::Project,
    parts: &[MidiPart],
) -> Result<(), String> {
    write_tracks(
        path,
        tempo_track(song.tempo, song.meter, Some(song))?,
        parts,
    )
}

fn write_tracks(path: &Path, tempo_track: Vec<u8>, parts: &[MidiPart]) -> Result<(), String> {
    let mut body = Vec::new();
    let chans = channels(&parts.iter().map(|p| p.drums).collect::<Vec<_>>());
    let music: Vec<Vec<u8>> = parts
        .iter()
        .zip(&chans)
        .map(|(part, &ch)| note_track(ch, part))
        .collect();
    let count = 1 + music.len() as u16;
    body.extend_from_slice(b"MThd");
    body.extend_from_slice(&6u32.to_be_bytes());
    body.extend_from_slice(&1u16.to_be_bytes());
    body.extend_from_slice(&count.to_be_bytes());
    body.extend_from_slice(&480u16.to_be_bytes());
    push_track(&mut body, &tempo_track);
    for track in &music {
        push_track(&mut body, track);
    }
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    }
    std::fs::write(path, body).map_err(|e| e.to_string())
}

fn tempo_track(
    tempo: f64,
    meter: (u8, u8),
    song: Option<&super::model::Project>,
) -> Result<Vec<u8>, String> {
    use super::model::Target;
    use std::collections::BTreeMap;
    let tick = |at: f64| (at.max(0.) * 480.).round() as u32;
    let mut tempos = BTreeMap::from([(0, tempo)]);
    let mut meters = BTreeMap::from([(0, meter)]);
    if let Some(p) = song {
        for &(at, signature) in &p.meters {
            meters.insert(tick(at), signature);
        }
        let mut curves: Vec<_> = p
            .autos
            .iter()
            .filter(|a| a.target == Target::Tempo)
            .collect();
        curves.sort_by(|a, b| a.start.total_cmp(&b.start));
        for (i, a) in curves.iter().enumerate() {
            let end = (a.start + a.len).min(curves.get(i + 1).map_or(p.length, |n| n.start));
            if end <= a.start {
                continue;
            }
            let bpm = |t: f64| {
                super::model::automation_value(&a.points, a.offset + (t - a.start).clamp(0., a.len))
                    .map_or(p.tempo, |v| {
                        super::model::TEMPO_LO
                            + v as f64 * (super::model::TEMPO_HI - super::model::TEMPO_LO)
                    })
            };
            tempos.insert(tick(a.start), bpm(a.start));
            if a.points.windows(2).any(|w| w[0].1 != w[1].1) {
                let n = ((end - a.start) * 32.).ceil() as usize;
                if n > 400_000 || tempos.len() + n > 400_000 {
                    return Err("Слишком длинная карта темпа для MIDI.".into());
                }
                for k in 1..=n {
                    let t = (a.start + k as f64 / 32.).min(end);
                    tempos.insert(tick(t), bpm(t));
                }
            }
        }
    }
    let mut events = BTreeMap::new();
    let mut last = None;
    for (t, bpm) in tempos {
        let micros = (60_000_000.0 / bpm.max(20.0))
            .round()
            .clamp(1., 16_777_215.) as u32;
        if last == Some(micros) {
            continue;
        }
        last = Some(micros);
        let [_, a, b, c] = micros.to_be_bytes();
        events.insert((t, 0), vec![0xff, 0x51, 3, a, b, c]);
    }
    for (t, (num, den)) in meters {
        let den = if den.is_power_of_two() {
            den.min(32)
        } else {
            4
        };
        events.insert(
            (t, 1),
            vec![0xff, 0x58, 4, num.max(1), den.trailing_zeros() as u8, 24, 8],
        );
    }
    let mut bytes = Vec::new();
    let mut prev = 0;
    for ((at, _), data) in events {
        if at - prev > 0x0fff_ffff {
            return Err("Метка вне диапазона времени MIDI.".into());
        }
        bytes.extend(varlen(at - prev));
        bytes.extend(data);
        prev = at;
    }
    bytes.extend([0, 0xff, 0x2f, 0]);
    Ok(bytes)
}

fn note_track(channel: u8, part: &MidiPart) -> Vec<u8> {
    let mut events = Vec::new();
    for &(start, dur, pitch, vel) in &part.notes {
        let on = (start.max(0.0) * 480.0).round() as u32;
        let off = ((start + dur.max(0.01)) * 480.0)
            .round()
            .max(on as f64 + 1.0) as u32;
        events.push((on, 1, pitch.min(127), vel.clamp(1, 127)));
        events.push((off, 0, pitch.min(127), 0));
    }
    events.sort_by(|a, b| a.0.cmp(&b.0).then(a.1.cmp(&b.1)));
    let mut out = Vec::new();
    if !part.name.is_empty() {
        let name = part.name.as_bytes();
        out.extend_from_slice(&[0x00, 0xFF, 0x03]);
        out.extend(varlen(name.len() as u32));
        out.extend_from_slice(name);
    }
    if let Some(pr) = part.program.filter(|_| !part.drums) {
        out.extend_from_slice(&[0x00, 0xC0 | channel, pr.min(127)]);
    }
    let mut clock = 0u32;
    for (tick, kind, pitch, vel) in events {
        out.extend(varlen(tick.saturating_sub(clock)));
        clock = tick;
        out.push(if kind == 1 {
            0x90 | channel
        } else {
            0x80 | channel
        });
        out.push(pitch);
        out.push(vel);
    }
    out.extend(varlen(0));
    out.extend_from_slice(&[0xFF, 0x2F, 0x00]);
    out
}

fn push_track(body: &mut Vec<u8>, events: &[u8]) {
    body.extend_from_slice(b"MTrk");
    body.extend_from_slice(&(events.len() as u32).to_be_bytes());
    body.extend_from_slice(events);
}

fn varlen(mut n: u32) -> Vec<u8> {
    let mut bytes = vec![n as u8 & 0x7F];
    n >>= 7;
    while n > 0 {
        bytes.push((n as u8 & 0x7F) | 0x80);
        n >>= 7;
    }
    bytes.reverse();
    bytes
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn render_choices_reach_the_encoder_and_respect_the_selection() {
        let options = Settings {
            format: 2,
            rate: 0,
            depth: 2,
            mp3: 1,
            ceiling: 0,
            ..Settings::default()
        };
        let delivery = options.delivery();
        assert_eq!(
            (delivery.fmt, delivery.rate, delivery.bitrate),
            (Fmt::Mp3, 44_100, 192)
        );
        assert!(delivery.float && !delivery.dither);
        assert_eq!(ceiling_gain(1.5, delivery.ceiling_db), 1.0);
        assert_eq!(options.bounds(18.0, Some((4.0, 6.0))), (4.0, 6.0));
        assert_eq!(options.bounds(18.0, None), (0.0, 20.0));
        let flac = Settings {
            format: 1,
            ..options
        }
        .delivery();
        assert_eq!((flac.bits, flac.float, flac.dither), (24, false, false));
    }

    #[test]
    fn encoding_preserves_neighboring_recording() {
        let dir = std::env::temp_dir().join(format!("ely-export-neighbor-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let original = dir.join("припев.ely-tmp.wav");
        std::fs::write(&original, b"existing recording").unwrap();
        write_mix(&dir.join("припев.flac"), &[0.1; 2048], MIXES[6].1).unwrap();
        assert_eq!(std::fs::read(original).unwrap(), b"existing recording");
        std::fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn every_format_writes_a_playable_file() {
        let dir = std::env::temp_dir().join(format!("ely-formats-{}", std::process::id()));
        let sig: Vec<f32> = (0..48_00)
            .flat_map(|i| {
                let x = (i as f32 * 0.05).sin() * 0.5;
                [x, x]
            })
            .collect();
        for (name, d) in MIXES {
            let path = dir.join(format!("t.{}", d.fmt.ext()));
            write_mix(&path, &sig, d).unwrap_or_else(|e| panic!("{name}: {e}"));
            let len = std::fs::metadata(&path).map(|m| m.len()).unwrap_or(0);
            assert!(len > 1000, "{name}: файл {len} байт");
            assert!(
                !path.with_extension("ely-tmp.wav").exists(),
                "{name}: промежуточный WAV остался"
            );
        }
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn tenth_melodic_track_skips_the_drum_channel() {
        let ch = channels(&[false; 11]);
        assert_eq!(ch[8], 8);
        assert_eq!(ch[9], 10, "десятая мелодическая — не на барабанный канал");
        assert!(!ch.contains(&9));
        assert_eq!(channels(&[false, true, false]), vec![0, 9, 1]);
    }

    #[test]
    fn ceiling_lowers_only_a_hot_mix() {
        assert!((ceiling_gain(1.0, -6.0) - 0.501187).abs() < 1e-3);
        assert_eq!(ceiling_gain(0.2, -1.0), 1.0);
    }

    #[test]
    fn dither_is_only_needed_to_keep_the_quiet_tail() {
        let mut dither = Dither::new(7);
        let mut values = Vec::new();
        for _ in 0..24 {
            values.push(quantize_i16(0.1, Some(&mut dither)));
        }
        let plain = quantize_i16(0.1, None);
        assert!(
            values.iter().any(|v| *v != plain),
            "дизеринг не шевелит младший бит"
        );
    }

    #[test]
    fn sixteen_bit_file_respects_the_ceiling() {
        let folder = std::env::temp_dir().join(format!("ely-deliver-{}", std::process::id()));
        std::fs::create_dir_all(&folder).unwrap();
        let path = folder.join("mix.wav");
        let tone: Vec<f32> = (0..200)
            .map(|i| if i % 2 == 0 { 1.0 } else { -1.0 })
            .collect();
        write_wav(&path, &tone, MIXES[0].1).unwrap();
        let mut reader = hound::WavReader::open(&path).unwrap();
        assert_eq!(reader.spec().sample_rate, 48_000);
        assert_eq!(reader.spec().bits_per_sample, 16);
        let ceiling = 10f32.powf(-1.0 / 20.0);
        let limit = (ceiling * 32_767.0).round() as i32 + 2;
        let peak = reader
            .samples::<i16>()
            .map(Result::unwrap)
            .map(|s| s.unsigned_abs() as i32)
            .max()
            .unwrap();
        assert!(peak <= limit, "пик {peak} выше потолка {limit}");
        let _ = std::fs::remove_dir_all(folder);
    }

    #[test]
    fn arrangement_midi_carries_the_note_and_the_tempo() {
        let folder = std::env::temp_dir().join(format!("ely-midi-{}", std::process::id()));
        std::fs::create_dir_all(&folder).unwrap();
        let path = folder.join("song.mid");
        write_midi(&path, 120.0, &[vec![(0.0, 1.0, 60, 100)]]).unwrap();
        let bytes = std::fs::read(&path).unwrap();
        assert_eq!(&bytes[..4], b"MThd");
        assert!(
            bytes.windows(3).any(|w| w == [0x90, 60, 100]),
            "нет взятия ноты"
        );
        assert!(
            bytes.windows(4).any(|w| w == [0x07, 0xA1, 0x20, 0x00])
                || bytes.windows(3).any(|w| w == [0x07, 0xA1, 0x20]),
            "нет темпа 120"
        );
        let _ = std::fs::remove_dir_all(folder);
    }
}
