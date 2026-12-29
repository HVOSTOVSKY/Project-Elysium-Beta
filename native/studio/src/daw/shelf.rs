//! Shelf — DAW.
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Mutex;

use serde_json::{Value, json};

use super::harmony;
use super::stretch;

const NAMES: [&str; 12] = [
    "C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B",
];
const MAJOR: [f32; 12] = [
    6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88,
];
const MINOR: [f32; 12] = [
    6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17,
];
const FACTORY: [&str; 2] = ["Элизиум — жанры", "Элиза-кит"];
const STRONG_RHYTHM: f32 = 3.0;
const CARD_VERSION: u64 = 2;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Kind {
    Loop,
    Drum,
    Oneshot,
    Tone,
}

#[derive(Clone, Debug, PartialEq)]
pub struct Card {
    pub bpm: f32,
    pub drift: bool,
    pub key: String,
    pub kind: Kind,
}

pub fn analyze(mono: &[f32], sr: u32) -> Card {
    let secs = if sr == 0 {
        0.0
    } else {
        mono.len() as f32 / sr as f32
    };
    if secs < 0.85 || sr == 0 {
        return Card {
            bpm: 0.0,
            drift: false,
            key: String::new(),
            kind: Kind::Oneshot,
        };
    }
    let mid = mono.len() / 2;
    let early = stretch::detect_bpm(&mono[..mid], sr);
    let late = stretch::detect_bpm(&mono[mid..], sr);

    let (whole, contrast) = stretch::rhythm(mono, sr);
    let bpm = if whole > 0.0 {
        whole
    } else if early > 0.0 {
        early
    } else {
        late
    };
    let key = pitch_key(&chroma(mono, sr)).unwrap_or_default();
    let kind = if key.is_empty() && bpm > 0.0 {
        Kind::Drum
    } else if !key.is_empty() && bpm > 0.0 {
        Kind::Loop
    } else if !key.is_empty() {
        Kind::Tone
    } else {
        Kind::Oneshot
    };

    let rhythmic = matches!(kind, Kind::Drum) || contrast >= STRONG_RHYTHM;
    let drift = rhythmic && early > 0.0 && late > 0.0 && !bpm_same(early, late);
    Card {
        bpm,
        drift,
        key,
        kind,
    }
}

pub fn label(card: &Card) -> String {
    let key = if card.key.is_empty() {
        String::new()
    } else {
        format!(" · {}", card.key)
    };
    match card.kind {
        Kind::Oneshot => "ваншот".into(),
        Kind::Drum if card.drift => "ударные · плавает".into(),
        Kind::Drum => format!("ударные · {:.0}", card.bpm),
        Kind::Tone if card.key.is_empty() => "тон".into(),
        Kind::Tone => card.key.clone(),
        Kind::Loop if card.drift => format!("плавает{key}"),
        Kind::Loop if card.key.is_empty() => format!("{:.0} BPM", card.bpm),
        Kind::Loop => format!("{:.0} BPM{key}", card.bpm),
    }
}

pub fn fits(card: &Card, tempo: f64, key: &str) -> bool {
    if card.drift || matches!(card.kind, Kind::Oneshot) {
        return false;
    }
    let tempo_ok = card.bpm > 0.0 && bpm_same(card.bpm, tempo as f32);
    match card.kind {
        Kind::Drum => tempo_ok,
        Kind::Loop => tempo_ok && !card.key.is_empty() && near_key(&card.key, key),
        Kind::Tone => !card.key.is_empty() && near_key(&card.key, key),
        Kind::Oneshot => false,
    }
}

pub fn near_key(sample: &str, song: &str) -> bool {
    let (a, a_minor) = harmony::parse_key(sample);
    let (b, b_minor) = harmony::parse_key(song);
    if a == b && a_minor == b_minor {
        return true;
    }
    let rel = |tonic: i32, minor: bool| {
        if minor {
            (tonic + 3) % 12
        } else {
            (tonic + 9) % 12
        }
    };
    if !a_minor && b_minor && rel(a, false) == b {
        return true;
    }
    if a_minor && !b_minor && rel(b, false) == a {
        return true;
    }
    a_minor == b_minor && ((a - b).rem_euclid(12) == 7 || (b - a).rem_euclid(12) == 7)
}

fn bpm_same(a: f32, b: f32) -> bool {
    let (a, b) = (fold_bpm(a), fold_bpm(b));
    if a <= 0.0 || b <= 0.0 {
        return false;
    }
    (a - b).abs() / a < 0.06
}

fn fold_bpm(bpm: f32) -> f32 {
    let mut bpm = bpm;
    if bpm <= 1.0 {
        return 0.0;
    }
    while bpm < 90.0 {
        bpm *= 2.0;
    }
    while bpm >= 180.0 {
        bpm *= 0.5;
    }
    bpm
}

fn chroma(mono: &[f32], sr: u32) -> [f32; 12] {
    let mut bins = [0.0f32; 12];
    let step = (mono.len() / (sr as usize * 6)).max(1);
    for midi in 36..84 {
        let hz = 440.0 * 2.0f32.powf((midi as f32 - 69.0) / 12.0);
        let mut re = 0.0f32;
        let mut im = 0.0f32;
        let w = std::f32::consts::TAU * hz / sr as f32;
        let mut n = 0.0f32;
        let mut i = 0;
        while i < mono.len() {
            let t = i as f32;
            re += mono[i] * (w * t).cos();
            im += mono[i] * (w * t).sin();
            n += 1.0;
            i += step;
        }
        bins[(midi as usize) % 12] += (re * re + im * im).sqrt() / n.max(1.0);
    }
    bins
}

pub fn pitch_key(bins: &[f32; 12]) -> Option<String> {
    let sum: f32 = bins.iter().sum();
    let peak = bins.iter().copied().fold(0.0f32, f32::max);
    if sum < 1e-6 || peak / sum < 0.16 {
        return None;
    }
    let mut ordered = *bins;
    ordered.sort_by(|a, b| a.total_cmp(b));
    if peak < ordered[6] * 2.5 {
        return None;
    }
    let strong = bins.iter().filter(|bin| **bin > peak * 0.45).count();
    if strong > 6 {
        return None;
    }
    let mut best = 0.0f32;
    let mut name = String::new();
    for tonic in 0..12 {
        for (minor, profile) in [(false, &MAJOR), (true, &MINOR)] {
            let mut score = 0.0f32;
            for (i, weight) in bins.iter().enumerate() {
                score += weight * profile[(i + 12 - tonic) % 12];
            }
            if score > best {
                best = score;
                name = format!("{}{}", NAMES[tonic], if minor { "m" } else { "" });
            }
        }
    }
    (!name.is_empty()).then_some(name)
}

pub fn detected(piece: &Value) -> Option<String> {
    heard_key(piece)
}

pub fn active_key(piece: &Value) -> String {
    if piece["key_lock"].as_bool() == Some(true) {
        let key = piece["key"].as_str().unwrap_or("C");
        return if key.is_empty() {
            "C".into()
        } else {
            key.into()
        };
    }
    heard_key(piece).unwrap_or_else(|| {
        let key = piece["key"].as_str().unwrap_or("C");
        if key.is_empty() {
            "C".into()
        } else {
            key.into()
        }
    })
}

fn heard_key(piece: &Value) -> Option<String> {
    let mut bins = [0.0f32; 12];
    let drums = drum_tracks(piece);
    let patterns: Vec<i64> = piece["clips"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|clip| clip["pattern"].as_i64())
        .collect();
    let use_all = patterns.is_empty();
    for pattern in piece["patterns"].as_array().into_iter().flatten() {
        let id = pattern["id"].as_i64().unwrap_or(-1);
        if !use_all && !patterns.contains(&id) {
            continue;
        }
        for note in pattern["notes"].as_array().into_iter().flatten() {
            let track = note["track"].as_u64().unwrap_or(0) as usize;
            if drums.contains(&track) {
                continue;
            }
            let pitch = note["pitch"].as_u64().unwrap_or(60) as usize % 12;
            let weight = note["dur"].as_f64().unwrap_or(0.25).max(0.05) as f32;
            bins[pitch] += weight;
        }
    }
    for clip in piece["clips"].as_array().into_iter().flatten() {
        let Some(path) = clip["path"].as_str() else {
            continue;
        };
        let Some(card) = cached_rel(path) else {
            continue;
        };
        if !matches!(card.kind, Kind::Loop | Kind::Tone) || card.key.is_empty() {
            continue;
        }
        let (tonic, minor) = harmony::parse_key(&card.key);
        let profile = if minor { &MINOR } else { &MAJOR };
        let weight = clip["beats"].as_f64().unwrap_or(4.0).max(0.5) as f32 * 0.15;
        for (i, value) in profile.iter().enumerate() {
            bins[(i + tonic as usize) % 12] += value * weight;
        }
    }
    pitch_key(&bins)
}

fn drum_tracks(piece: &Value) -> Vec<usize> {
    piece["tracks"]
        .as_array()
        .into_iter()
        .flatten()
        .enumerate()
        .filter_map(|(i, track)| {
            let instrument = track["instrument"].as_str().unwrap_or("");
            let ely = track["ely"]["id"].as_str().unwrap_or("");

            let pads = track["sampler"]["pads"].is_array();
            (instrument == "ударные" || ely == "udar" || pads).then_some(i)
        })
        .collect()
}

pub fn suggest(piece: &Value) -> Vec<PathBuf> {
    let tempo = piece["tempo"].as_f64().unwrap_or(120.0);
    let key = active_key(piece);
    let root = super::model::samples_root();
    let hide = real_packs(&root);
    let mut out = Vec::new();
    let mut files = Vec::new();
    collect(&root, &root, hide, &mut files);
    for path in files {
        let card = index_file(&path);
        if fits(&card, tempo, &key) {
            out.push(path);
        }
        if out.len() >= 200 {
            break;
        }
    }
    out
}

pub fn real_packs(root: &Path) -> bool {
    let mut found = false;
    let _ = walk(root, &mut |path| {
        let Ok(rel) = path.strip_prefix(root) else {
            return true;
        };
        let top = rel
            .components()
            .next()
            .and_then(|c| c.as_os_str().to_str())
            .unwrap_or("");
        if !FACTORY.contains(&top)
            && path
                .extension()
                .is_some_and(|ext| ext.eq_ignore_ascii_case("wav"))
        {
            found = true;
            return false;
        }
        true
    });
    found
}

pub fn factory_name(name: &str) -> bool {
    FACTORY.contains(&name)
}

pub fn service_name(name: &str) -> bool {
    name == "Пэды"
}

pub fn index_file(path: &Path) -> Card {
    if let Some(card) = cached(path) {
        return card;
    }
    let card = read_mono(path)
        .map(|(mono, sr)| analyze(&mono, sr))
        .unwrap_or(Card {
            bpm: 0.0,
            drift: false,
            key: String::new(),
            kind: Kind::Oneshot,
        });
    store(path, &card);
    card
}

pub fn cached(path: &Path) -> Option<Card> {
    let key = cache_key(path)?;
    let mtime = mtime_of(path)?;
    with_index(|map| {
        let row = map.get(&key)?;
        (row["mtime"].as_u64() == Some(mtime) && row["v"].as_u64() == Some(CARD_VERSION))
            .then(|| card_of(row))
    })
}

pub fn card_for(path: &Path, mono: &[f32], sr: u32) -> Card {
    if let Some(card) = cached(path) {
        return card;
    }
    let card = analyze(mono, sr);
    store(path, &card);
    card
}

fn cached_rel(rel: &str) -> Option<Card> {
    cached(&super::model::samples_root().join(rel))
}

fn cache_key(path: &Path) -> Option<String> {
    let root = super::model::samples_root();
    path.strip_prefix(&root)
        .ok()
        .map(|rel| rel.to_string_lossy().into_owned())
        .or_else(|| Some(path.to_string_lossy().into_owned()))
}

fn mtime_of(path: &Path) -> Option<u64> {
    path.metadata()
        .ok()?
        .modified()
        .ok()?
        .duration_since(std::time::UNIX_EPOCH)
        .ok()
        .map(|d| d.as_secs())
}

fn card_of(row: &Value) -> Card {
    let kind = match row["kind"].as_str().unwrap_or("") {
        "loop" => Kind::Loop,
        "drum" => Kind::Drum,
        "tone" => Kind::Tone,
        _ => Kind::Oneshot,
    };
    Card {
        bpm: row["bpm"].as_f64().unwrap_or(0.0) as f32,
        drift: row["drift"].as_bool() == Some(true),
        key: row["key"].as_str().unwrap_or("").into(),
        kind,
    }
}

fn store(path: &Path, card: &Card) {
    let Some(key) = cache_key(path) else { return };
    let Some(mtime) = mtime_of(path) else { return };
    let kind = match card.kind {
        Kind::Loop => "loop",
        Kind::Drum => "drum",
        Kind::Tone => "tone",
        Kind::Oneshot => "oneshot",
    };
    with_index(|map| {
        map.insert(key, json!({"v": CARD_VERSION, "mtime": mtime, "bpm": card.bpm, "drift": card.drift, "key": card.key, "kind": kind}));
        let path = index_path();
        if let Some(dir) = path.parent() {
            let _ = std::fs::create_dir_all(dir);
        }
        let _ = std::fs::write(path, serde_json::to_vec(&*map).unwrap_or_default());
    });
}

pub fn indexed() -> Vec<String> {
    let mut out: Vec<String> = with_index(|map| {
        map.keys()
            .filter(|k| !k.starts_with('/'))
            .cloned()
            .collect()
    });
    out.sort();
    out
}

fn with_index<T>(body: impl FnOnce(&mut HashMap<String, Value>) -> T) -> T {
    static INDEX: Mutex<Option<HashMap<String, Value>>> = Mutex::new(None);
    let mut slot = INDEX.lock().unwrap_or_else(|e| e.into_inner());
    if slot.is_none() {
        let loaded = std::fs::read(index_path())
            .ok()
            .and_then(|bytes| serde_json::from_slice(&bytes).ok())
            .unwrap_or_default();
        *slot = Some(loaded);
    }
    body(slot.as_mut().unwrap())
}

fn index_path() -> PathBuf {
    super::model::music_root().join("sample-index.json")
}

fn read_mono(path: &Path) -> Option<(Vec<f32>, u32)> {
    let mut reader = hound::WavReader::open(path).ok()?;
    let spec = reader.spec();
    if spec.sample_rate == 0 || spec.channels == 0 {
        return None;
    }
    let channels = spec.channels as usize;
    let limit = spec.sample_rate as usize * 16 * channels;
    let samples: Vec<f32> = match spec.sample_format {
        hound::SampleFormat::Float => reader
            .samples::<f32>()
            .filter_map(Result::ok)
            .take(limit)
            .collect(),
        hound::SampleFormat::Int => {
            let scale = 1.0 / (1i64 << (spec.bits_per_sample.max(1) - 1).min(31)) as f32;
            reader
                .samples::<i32>()
                .filter_map(Result::ok)
                .take(limit)
                .map(|s| s as f32 * scale)
                .collect()
        }
    };
    if samples.len() < channels {
        return None;
    }
    let mono: Vec<f32> = samples
        .chunks(channels)
        .map(|frame| frame.iter().sum::<f32>() / channels as f32)
        .collect();
    Some((mono, spec.sample_rate))
}

fn collect(dir: &Path, root: &Path, hide: bool, out: &mut Vec<PathBuf>) {
    let _ = walk(dir, &mut |path| {
        if hide {
            if let Ok(rel) = path.strip_prefix(root) {
                let top = rel
                    .components()
                    .next()
                    .and_then(|c| c.as_os_str().to_str())
                    .unwrap_or("");
                if FACTORY.contains(&top) {
                    return true;
                }
            }
        }
        if path
            .extension()
            .is_some_and(|ext| ext.eq_ignore_ascii_case("wav"))
        {
            out.push(path.to_path_buf());
        }
        out.len() < 800
    });
}

fn walk(dir: &Path, visit: &mut dyn FnMut(&Path) -> bool) -> bool {
    let Ok(entries) = dir.read_dir() else {
        return true;
    };
    for entry in entries.flatten() {
        let path = entry.path();
        let name = path.file_name().and_then(|n| n.to_str()).unwrap_or("");
        if name.starts_with('.') {
            continue;
        }
        if entry.file_type().is_ok_and(|kind| kind.is_dir()) {
            if !walk(&path, visit) {
                return false;
            }
        } else if !visit(&path) {
            return false;
        }
    }
    true
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tone(hz: f32, secs: f32) -> Vec<f32> {
        (0..(48_000.0 * secs) as usize)
            .map(|i| (std::f32::consts::TAU * hz * i as f32 / 48_000.0).sin() * 0.3)
            .collect()
    }

    fn mix(parts: &[Vec<f32>]) -> Vec<f32> {
        let n = parts.iter().map(|p| p.len()).min().unwrap_or(0);
        (0..n).map(|i| parts.iter().map(|p| p[i]).sum()).collect()
    }

    #[test]
    fn major_chord_is_c_and_a_click_loop_is_drums() {
        let chord = mix(&[tone(261.63, 2.0), tone(329.63, 2.0), tone(392.0, 2.0)]);
        let card = analyze(&chord, 48_000);
        assert_eq!(card.key, "C");
        assert_ne!(card.kind, Kind::Drum);
        let mut clicks = vec![0.0f32; 48_000 * 2];
        for i in (0..clicks.len()).step_by(24_000) {
            clicks[i] = 1.0;
        }
        let drums = analyze(&clicks, 48_000);
        assert_eq!(drums.kind, Kind::Drum);
        assert!(bpm_same(drums.bpm, 120.0), "{}", drums.bpm);
        assert!(drums.key.is_empty());
    }

    #[test]
    fn short_noise_is_a_oneshot_and_a_speeding_loop_drifts() {
        let noise: Vec<f32> = (0..8_000)
            .map(|i| ((i * 17) % 11) as f32 / 11.0 - 0.5)
            .collect();
        assert_eq!(analyze(&noise, 48_000).kind, Kind::Oneshot);
        let mut slow = vec![0.0f32; 48_000 * 2];
        for i in (0..slow.len()).step_by(48_000 * 60 / 100) {
            slow[i] = 1.0;
        }
        let mut fast = vec![0.0f32; 48_000 * 2];
        for i in (0..fast.len()).step_by(48_000 * 60 / 150) {
            fast[i] = 1.0;
        }
        slow.extend(fast);
        let card = analyze(&slow, 48_000);
        assert!(card.drift, "ранний {} ", card.bpm);
    }

    #[test]
    fn a_pad_is_tonal_and_does_not_drift() {
        let sr = 48_000u32;
        let mut seed = 7u32;
        let x: Vec<f32> = (0..sr as usize * 6)
            .map(|i| {
                let t = i as f32 / sr as f32;
                let swell = 0.55 + 0.45 * (std::f32::consts::TAU * 0.23 * t).sin();
                seed = seed.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
                let noise = (seed >> 9) as f32 / (1u32 << 23) as f32 - 0.5;
                ([196.0f32, 233.08, 293.66]
                    .iter()
                    .map(|hz| (std::f32::consts::TAU * hz * t).sin())
                    .sum::<f32>()
                    * 0.15
                    + noise * 0.02)
                    * swell
            })
            .collect();
        let card = analyze(&x, sr);
        assert!(!card.drift, "{card:?}");
        assert_eq!(card.kind, Kind::Tone, "{card:?}");
    }

    #[test]
    fn fifth_and_relative_fit_a_tritone_does_not() {
        let am = Card {
            bpm: 140.0,
            drift: false,
            key: "Am".into(),
            kind: Kind::Loop,
        };
        assert!(fits(&am, 140.0, "Am"));
        assert!(fits(&am, 140.0, "C"));
        assert!(fits(&am, 70.0, "Em"));
        assert!(!fits(&am, 140.0, "F#"));
        let drums = Card {
            bpm: 174.0,
            drift: false,
            key: String::new(),
            kind: Kind::Drum,
        };
        assert!(fits(&drums, 174.0, "C"));
        assert!(!fits(&Card { drift: true, ..am }, 140.0, "Am"));
    }

    #[test]
    fn pad_kit_notes_do_not_vote_for_the_key() {
        let piece = json!({
            "key": "Am",
            "tracks": [{"instrument": "сэмплер", "sampler": {"pads": [{"name": "Бочка"}]}},
                       {"instrument": "элизиум", "ely": {"id": "sirin"}}],
            "patterns": [{"id": 1, "notes": [
                {"track": 0, "pitch": 39, "dur": 4.0}, {"track": 0, "pitch": 46, "dur": 4.0}, {"track": 0, "pitch": 43, "dur": 4.0},
                {"track": 1, "pitch": 57, "dur": 1.0}, {"track": 1, "pitch": 60, "dur": 1.0}, {"track": 1, "pitch": 64, "dur": 1.0}
            ]}],
            "clips": [{"pattern": 1}]
        });
        assert_eq!(active_key(&piece), "Am");
    }

    #[test]
    fn drums_do_not_vote_and_a_loop_key_does() {
        let piece = json!({
            "key": "C",
            "tracks": [{"instrument": "элизиум", "ely": {"id": "sirin"}}, {"instrument": "ударные"}],
            "patterns": [{"id": 1, "notes": [
                {"track": 0, "pitch": 69, "dur": 1.0},
                {"track": 0, "pitch": 72, "dur": 1.0},
                {"track": 0, "pitch": 76, "dur": 1.0},
                {"track": 1, "pitch": 36, "dur": 4.0}
            ]}],
            "clips": [{"pattern": 1}]
        });
        assert_eq!(active_key(&piece), "Am");
    }
}
