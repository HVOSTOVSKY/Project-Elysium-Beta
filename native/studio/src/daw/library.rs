//! Library — DAW.
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};

use serde::{Deserialize, Serialize};

use super::model;

const AUDIO: [&str; 3] = ["wav", "mp3", "flac"];
const MIDI: [&str; 2] = ["mid", "midi"];

#[derive(Clone, Debug, Default, Serialize, Deserialize, PartialEq)]
pub struct Entry {
    pub path: String,
    pub name: String,
    pub asset: String,
    pub category: String,
    pub root: i32,
    pub scale: String,
    pub bpm: f32,
    pub pack: String,
    pub tags: Vec<String>,
}

fn config() -> PathBuf {
    model::music_root().join("library-roots.json")
}

fn index_file() -> PathBuf {
    model::music_root().join("library-index.json")
}

pub fn roots() -> Vec<PathBuf> {
    let saved: Option<Vec<String>> = std::fs::read(config())
        .ok()
        .and_then(|b| serde_json::from_slice(&b).ok());
    let list = saved.unwrap_or_else(|| {
        let d: Vec<String> = vec![model::samples_root().to_string_lossy().into_owned()];
        let _ = std::fs::create_dir_all(model::music_root());
        let _ = std::fs::write(config(), serde_json::to_vec_pretty(&d).unwrap_or_default());
        d
    });
    list.into_iter()
        .map(PathBuf::from)
        .filter(|p| p.is_dir())
        .collect()
}

pub fn add_root(path: &Path) {
    let mut list: Vec<String> = roots()
        .iter()
        .map(|p| p.to_string_lossy().into_owned())
        .collect();
    let s = path.to_string_lossy().into_owned();
    if !list.contains(&s) {
        list.push(s);
        let _ = std::fs::write(
            config(),
            serde_json::to_vec_pretty(&list).unwrap_or_default(),
        );
        rebuild();
    }
}

const NOTES: [&str; 12] = [
    "C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B",
];

fn note_index(s: &str) -> Option<i32> {
    let s = s.trim();
    let base: i32 = match s.chars().next()?.to_ascii_uppercase() {
        'C' => 0,
        'D' => 2,
        'E' => 4,
        'F' => 5,
        'G' => 7,
        'A' => 9,
        'B' => 11,
        _ => return None,
    };
    let acc = match s.get(1..2) {
        Some("#") => 1,
        Some("b") => -1,
        _ => 0,
    };
    Some((base + acc).rem_euclid(12))
}

pub fn key_of(name: &str) -> (i32, String) {
    let words: Vec<&str> = name
        .split(|c: char| c.is_whitespace() || c == '_' || c == '-' || c == '.')
        .filter(|w| !w.is_empty())
        .collect();
    for w in words.windows(2) {
        let (a, b) = (w[0], w[1].to_ascii_lowercase());
        if a.len() <= 2
            && note_index(a).is_some()
            && a.chars().next().is_some_and(|c| c.is_ascii_uppercase())
        {
            let scale = if b.starts_with("min") {
                "Minor"
            } else if b.starts_with("maj") {
                "Major"
            } else {
                ""
            };
            if !scale.is_empty() {
                return (note_index(a).unwrap_or(-1), scale.into());
            }
        }
    }

    for w in &words {
        if (2..=3).contains(&w.len())
            && w.ends_with('m')
            && w.chars().next().is_some_and(|c| c.is_ascii_uppercase())
        {
            if let Some(n) = note_index(&w[..w.len() - 1]) {
                return (n, "Minor".into());
            }
        }
    }

    if let (Some(a), Some(b)) = (name.rfind('('), name.rfind(')')) {
        if b > a + 1 && b - a <= 3 {
            if let Some(n) = note_index(&name[a + 1..b]) {
                return (n, String::new());
            }
        }
    }
    (-1, String::new())
}

pub fn bpm_of(name: &str) -> f32 {
    super::stretch::bpm_in_name(name)
}

fn has(hay: &str, words: &[&str]) -> bool {
    words.iter().any(|w| hay.contains(w))
}

pub fn category_of(path: &Path, midi: bool) -> String {
    let lower = path.to_string_lossy().to_lowercase();
    let name = path
        .file_stem()
        .map(|s| s.to_string_lossy().into_owned())
        .unwrap_or_default();
    let upper_prefix = name
        .split(" - ")
        .nth(1)
        .and_then(|s| s.split_whitespace().next())
        .unwrap_or("");
    let c = if midi {
        if has(&lower, &["chord", "progression"]) {
            "Chord"
        } else if has(&lower, &["hihat", "hi-hat", "drum", "beat"]) {
            "Drums"
        } else if has(&lower, &["bass", "808"]) {
            "Bass"
        } else {
            "Melody"
        }
    } else if has(&lower, &["808"]) {
        "808"
    } else if has(&lower, &["kick"]) {
        "Kick"
    } else if has(&lower, &["snare", "snap", "rim"]) {
        "Snare"
    } else if has(&lower, &["clap"]) {
        "Clap"
    } else if has(&lower, &["open hat", "openhat", "open_hat"]) {
        "OpenHat"
    } else if has(&lower, &["hihat", "hi-hat", "hi hat", "/hats", " hat "]) {
        "Hihat"
    } else if has(
        &lower,
        &["drum loop", "drum loops", "drum fill", "/drum accents"],
    ) {
        "Drums"
    } else if has(
        &lower,
        &["percussion", "perc", "shaker", "tom", "conga", "bongo"],
    ) {
        "Perc"
    } else if has(&lower, &["vocal", "acapella", "vox"]) {
        "Vocal"
    } else if has(&lower, &["ambience", "atmos"]) {
        "Ambience"
    } else if upper_prefix == "PAD" || has(&lower, &["/pad", " pad ", "pads", "texture"]) {
        "Pad"
    } else if upper_prefix == "BASS" || has(&lower, &[" bass"]) {
        "Bass"
    } else if has(&lower, &["chord"]) {
        "Chord"
    } else if has(
        &lower,
        &[
            "/fx",
            " fx",
            "riser",
            "impact",
            "sweep",
            "ear candy",
            "foley",
            "transition",
        ],
    ) {
        "FX"
    } else if matches!(
        upper_prefix,
        "LEAD" | "KEYS" | "SYNTH" | "INSTR" | "PLUCK" | "BELL"
    ) || has(
        &lower,
        &[
            "melody", "lead", "keys", "piano", "guitar", "synth", "string", "brass", "flute",
            "bell", "pluck",
        ],
    ) {
        "Melody"
    } else {
        ""
    };
    c.to_string()
}

pub fn parse(path: &Path) -> Option<Entry> {
    let ext = path.extension()?.to_string_lossy().to_lowercase();
    let midi = MIDI.contains(&ext.as_str());
    if !midi && !AUDIO.contains(&ext.as_str()) {
        return None;
    }
    let name = path.file_stem()?.to_string_lossy().into_owned();
    let (root, scale) = key_of(&name);
    let pack = path
        .ancestors()
        .filter_map(|a| a.file_name())
        .map(|n| n.to_string_lossy().into_owned())
        .find(|n| n.starts_with("Cymatics - "))
        .unwrap_or_default();

    let mut tags: Vec<String> = path
        .parent()
        .into_iter()
        .flat_map(|p| p.components())
        .filter_map(|c| c.as_os_str().to_str())
        .rev()
        .take(3)
        .map(|s| s.to_lowercase())
        .filter(|s| !s.starts_with("cymatics") && s.len() < 24)
        .collect();
    tags.extend(
        name.split(|c: char| !c.is_alphanumeric())
            .filter(|w| {
                w.len() > 2
                    && !w.eq_ignore_ascii_case("cymatics")
                    && !w.eq_ignore_ascii_case("bpm")
                    && !w.eq_ignore_ascii_case("midi")
                    && w.parse::<f32>().is_err()
            })
            .map(|w| w.to_lowercase()),
    );
    tags.dedup();
    Some(Entry {
        path: path.to_string_lossy().into_owned(),
        name,
        asset: if midi { "midi" } else { "audio" }.into(),
        category: category_of(path, midi),
        root,
        scale,
        bpm: bpm_of(&path.file_name()?.to_string_lossy()),
        pack,
        tags,
    })
}

fn walk(dir: &Path, out: &mut Vec<Entry>, depth: usize) {
    if depth > 8 {
        return;
    }
    let Ok(rd) = std::fs::read_dir(dir) else {
        return;
    };
    for e in rd.flatten() {
        let p = e.path();
        if p.file_name()
            .is_some_and(|n| n.to_string_lossy().starts_with('.'))
        {
            continue;
        }
        if p.is_dir() {
            walk(&p, out, depth + 1);
        } else if let Some(entry) = parse(&p) {
            out.push(entry);
        }
    }
}

static INDEX: Mutex<Option<Arc<Vec<Entry>>>> = Mutex::new(None);

pub fn rebuild() -> Arc<Vec<Entry>> {
    let mut out = Vec::new();
    for r in roots() {
        walk(&r, &mut out, 0);
    }
    out.sort_by(|a, b| a.path.cmp(&b.path));
    let _ = std::fs::write(index_file(), serde_json::to_vec(&out).unwrap_or_default());
    let arc = Arc::new(out);
    *INDEX.lock().unwrap_or_else(|e| e.into_inner()) = Some(arc.clone());
    arc
}

pub fn index() -> Arc<Vec<Entry>> {
    if let Some(a) = INDEX.lock().unwrap_or_else(|e| e.into_inner()).clone() {
        return a;
    }
    let cached: Option<Vec<Entry>> = std::fs::read(index_file())
        .ok()
        .and_then(|b| serde_json::from_slice(&b).ok());
    match cached {
        Some(v) if !v.is_empty() => {
            let a = Arc::new(v);
            *INDEX.lock().unwrap_or_else(|e| e.into_inner()) = Some(a.clone());
            a
        }
        _ => rebuild(),
    }
}

pub fn entry_of(path: &Path) -> Option<Entry> {
    let s = path.to_string_lossy();
    index()
        .iter()
        .find(|e| e.path == s)
        .cloned()
        .or_else(|| parse(path))
}

#[derive(Clone, Debug, Default, Deserialize)]
#[serde(default)]
pub struct Search {
    pub query: String,
    pub category: String,
    pub asset_type: String,
    pub key: String,
    pub bpm_min: f32,
    pub bpm_max: f32,
}

pub fn canon_category(c: &str) -> String {
    let c = c.trim().to_lowercase();
    let known = [
        "kick", "snare", "clap", "hihat", "openhat", "perc", "808", "bass", "melody", "chord",
        "pad", "ambience", "fx", "vocal", "drums",
    ];
    let mapped = match c.as_str() {
        "hat" | "hats" | "hi-hat" | "closed hat" => "hihat",
        "open hat" | "open_hat" => "openhat",
        "percussion" => "perc",
        "drum" | "drum loop" | "drum loops" | "beat" => "drums",
        "lead" | "melodies" | "keys" | "synth" => "melody",
        "chords" | "progression" => "chord",
        "pads" | "atmos" | "texture" => "pad",
        "vocals" | "vox" => "vocal",
        "kicks" => "kick",
        "snares" => "snare",
        other => other,
    };
    if known.contains(&mapped) {
        mapped.to_string()
    } else {
        String::new()
    }
}

pub fn search(s: &Search, limit: usize) -> Vec<Entry> {
    let idx = index();
    let cat = canon_category(&s.category);
    let asset = s.asset_type.to_lowercase();
    let mut out: Vec<(i32, &Entry)> = idx
        .iter()
        .filter_map(|e| {
            if !cat.is_empty() && e.category.to_lowercase() != cat {
                return None;
            }
            if !asset.is_empty() && !e.asset.starts_with(&asset[..asset.len().min(4)]) {
                return None;
            }
            let mut score = 0;
            if !s.query.trim().is_empty() {
                let hay = format!("{} {} {} {}", e.name, e.pack, e.category, e.tags.join(" "));
                score += super::palette::score(&hay, &s.query)?;
            }
            if !s.key.is_empty() && e.root >= 0 {
                let k = format!(
                    "{}{}",
                    NOTES[e.root as usize],
                    if e.scale == "Minor" { "m" } else { "" }
                );
                if e.scale.is_empty() || super::shelf::near_key(&k, &s.key) {
                    score += 10
                } else {
                    return None;
                }
            }
            if s.bpm_max > 0.0 || s.bpm_min > 0.0 {
                if e.bpm <= 0.0 {
                    score -= 5;
                } else {
                    let lo = s.bpm_min.max(1.0);
                    let hi = if s.bpm_max > 0.0 { s.bpm_max } else { 999.0 };
                    let ok = [1.0f32, 2.0, 0.5]
                        .iter()
                        .any(|k| (lo..=hi).contains(&(e.bpm * k)));
                    if !ok {
                        return None;
                    }
                    score += 8;
                }
            }
            Some((score, e))
        })
        .collect();
    out.sort_by(|a, b| {
        b.0.cmp(&a.0)
            .then_with(|| a.1.name.len().cmp(&b.1.name.len()))
    });
    out.into_iter()
        .take(limit)
        .map(|(_, e)| e.clone())
        .collect()
}

pub fn key_shift(root: i32, scale: &str, project_key: &str) -> i32 {
    if root < 0 || project_key.trim().is_empty() {
        return 0;
    }
    let (proj, proj_minor) = super::harmony::parse_key(project_key);
    let target = match (scale, proj_minor) {
        ("Minor", false) => (proj + 9).rem_euclid(12),
        ("Major", true) => (proj + 3).rem_euclid(12),
        _ => proj.rem_euclid(12),
    };
    let d = (target - root).rem_euclid(12);
    if d > 6 { d - 12 } else { d }
}

pub fn fit_clip(
    p: &mut serde_json::Value,
    index: usize,
    e: &Entry,
    file: &str,
    auto_key: bool,
    auto_tempo: bool,
) -> String {
    use serde_json::json;
    let mut said = Vec::new();
    let tonal = !matches!(
        e.category.as_str(),
        "Kick" | "Snare" | "Clap" | "Hihat" | "OpenHat" | "Perc" | "Drums" | "FX" | ""
    );
    if auto_key && tonal && e.root >= 0 {
        let key = super::shelf::active_key(p);
        let shift = key_shift(e.root, &e.scale, &key);
        if shift != 0 {
            p["clips"][index]["pitch"] = json!(shift);
            said.push(format!("в тональность {key}: {shift:+} пт"));
        }
    }
    if auto_tempo && tempo_fit(e) {
        if let Some(sm) = model::sample(file) {
            let secs = sm.l.len() as f64 / sm.sr.max(1) as f64;
            let tempo = p["tempo"].as_f64().unwrap_or(120.0);
            let (speed, beats) =
                super::stretch::fit_to_tempo(secs, e.bpm, tempo, model::beats_per_bar(p));
            p["clips"][index]["speed"] = json!(speed);
            p["clips"][index]["beats"] = json!(beats);
            p["clips"][index]["src_bpm"] = json!(e.bpm);
            said.push(format!("в темп {tempo:.0} (из {:.0} BPM)", e.bpm));
        }
    }
    said.join(", ")
}

pub fn tempo_fit(e: &Entry) -> bool {
    e.asset == "audio" && e.bpm > 0.0 && !matches!(e.category.as_str(), "Pad" | "Ambience" | "FX")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cymatics_names_parse() {
        let e = parse(Path::new("/x/Cymatics - GENESIS/Production Suite/Melody Loops/Trap/Cymatics - Kudos - 170 BPM D Maj Bass.wav")).unwrap();
        assert_eq!(
            (e.root, e.scale.as_str(), e.bpm, e.asset.as_str()),
            (2, "Major", 170.0, "audio")
        );
        let e = parse(Path::new(
            "/x/Production Suite/Melodic One Shots/Cymatics - BASS Fumes (C).wav",
        ))
        .unwrap();
        assert_eq!(
            (e.root, e.scale.as_str(), e.category.as_str()),
            (0, "", "Bass")
        );
        let e = parse(Path::new(
            "/x/MIDI/Trap/Cymatics - Orange - MIDI - F Min.mid",
        ))
        .unwrap();
        assert_eq!(
            (
                e.root,
                e.scale.as_str(),
                e.asset.as_str(),
                e.category.as_str()
            ),
            (5, "Minor", "midi", "Melody")
        );
        let e = parse(Path::new("/x/Drum Kit/Kicks/Cymatics - Kick 12.wav")).unwrap();
        assert_eq!(e.category, "Kick");
        assert_eq!(
            parse(Path::new("/x/Drum Kit/Open Hats/Cymatics - Open Hat 3.wav"))
                .unwrap()
                .category,
            "OpenHat"
        );
        assert_eq!(
            parse(Path::new("/x/808s/Cymatics - 808 Low (F).wav"))
                .unwrap()
                .category,
            "808"
        );
        assert_eq!(
            parse(Path::new(
                "/x/Melody Loops/Ambient/Cymatics - Graveyards - 109 BPM C# Min String FX.wav"
            ))
            .unwrap()
            .root,
            1
        );
        assert!(parse(Path::new("/x/GENESIS.png")).is_none());
    }

    #[test]
    fn shift_goes_to_the_nearest_key_and_keeps_the_scale() {
        assert_eq!(key_shift(2, "Minor", "Am"), -5);
        assert_eq!(key_shift(9, "Minor", "C"), 0);
        assert_eq!(key_shift(0, "Major", "Am"), 0);
        assert_eq!(key_shift(7, "", "D"), -5);
        assert_eq!(key_shift(-1, "Minor", "C"), 0);
        assert!((-6..=6).contains(&key_shift(11, "Major", "F")));
    }

    #[test]
    #[ignore = "Full index rebuild on a real library"]
    fn real_cymatics_index() {
        let t = std::time::Instant::now();
        let idx = rebuild();
        let n = idx.len();
        let cat = idx.iter().filter(|e| !e.category.is_empty()).count();
        let key = idx.iter().filter(|e| e.root >= 0).count();
        let bpm = idx.iter().filter(|e| e.bpm > 0.0).count();
        let midi = idx.iter().filter(|e| e.asset == "midi").count();
        let mut by: std::collections::BTreeMap<&str, usize> = Default::default();
        for e in idx.iter() {
            *by.entry(e.category.as_str()).or_default() += 1;
        }
        println!(
            "файлов {n} (MIDI {midi}) за {:.1} с; категория {cat}, тональность {key}, темп {bpm}; {by:?}",
            t.elapsed().as_secs_f32()
        );
        let kick = search(
            &Search {
                category: "Kick".into(),
                ..Search::default()
            },
            3,
        );
        let dark = search(
            &Search {
                query: "dark".into(),
                key: "Am".into(),
                ..Search::default()
            },
            3,
        );
        println!(
            "бочки: {:?}\nмрачное в Am: {:?}",
            kick.iter().map(|e| &e.name).collect::<Vec<_>>(),
            dark.iter().map(|e| &e.name).collect::<Vec<_>>()
        );
        assert!(n > 10_000);
    }

    #[test]
    fn model_categories_map_or_drop() {
        assert_eq!(canon_category("loops"), "");
        assert_eq!(canon_category("Hats"), "hihat");
        assert_eq!(canon_category("Kick"), "kick");
        assert_eq!(canon_category("drum loops"), "drums");
    }

    #[test]
    fn tempo_is_fitted_only_for_rhythmic_loops() {
        let mut e = Entry {
            asset: "audio".into(),
            bpm: 140.0,
            category: "Drums".into(),
            ..Entry::default()
        };
        assert!(tempo_fit(&e));
        e.category = "Pad".into();
        assert!(!tempo_fit(&e));
    }
}
