use std::fs;
use std::io::{self, BufWriter};
use std::path::{Path, PathBuf};
use std::sync::Arc;

use serde_json::{Value, json};

use super::model::{self, AudioDef, ChanDef, InsertDef, Mode, NoteEv, Target};

const TAIL_BEATS: f64 = 4.0;

pub fn is_frozen(t: &Value) -> bool {
    t["frozen"]["path"].as_str().is_some_and(|p| !p.is_empty())
}

pub fn solo_project(p: &Value, ch: usize) -> Result<model::Project, String> {
    let mut pr = model::build(p, &Mode::Song, &[], &[]);
    if ch >= pr.chans.len() {
        return Err("Нет такого канала.".into());
    }
    if pr.notes[ch].is_empty() {
        return Err("У канала нет нот в песне — замораживать нечего.".into());
    }
    for (i, c) in pr.chans.iter_mut().enumerate() {
        c.mute = i != ch;
        c.solo = false;
        if i == ch {
            c.mute = false;
            c.insert = 0;
        }
    }
    pr.inserts = vec![InsertDef {
        to_master: false,
        ..InsertDef::default()
    }];
    pr.audio.clear();
    pr.autos.retain(|a| {
        matches!(
            a.target,
            Target::ChanVol(_) | Target::ChanPan(_) | Target::DeviceParam(..) | Target::Tempo
        )
    });
    pr.length += TAIL_BEATS;
    Ok(pr)
}

// A legacy path is a cache identifier only. Never open its original directory.
fn freeze_name(raw: &str) -> Option<String> {
    let path = raw.replace('\\', "/");
    if path.contains('\0') || path.split('/').any(|part| matches!(part, "." | "..")) {
        return None;
    }
    let (dir, name) = path.rsplit_once('/')?;
    let drive = dir.as_bytes().first()?.is_ascii_alphabetic() && dir[1..].starts_with(":/");
    if dir != "cache/freeze" && !((dir.starts_with('/') || drive) && dir.ends_with("/cache/freeze"))
    {
        return None;
    }
    let (stem, stamp) = name.strip_suffix(".wav")?.rsplit_once('-')?;
    let (id, channel) = stem.rsplit_once("-ch")?;
    let digits = |s: &str| !s.is_empty() && s.bytes().all(|b| b.is_ascii_digit());
    (digits(channel) && digits(stamp) && id.chars().all(|c| c.is_alphanumeric() || c == '-'))
        .then(|| name.to_owned())
}

fn cache_dir(root: &Path, allowed: Option<&Path>, create: bool) -> io::Result<PathBuf> {
    let invalid = || io::Error::other("Недопустимый путь к каталогу заморозки");
    let mut path = root.to_owned();
    if root.is_symlink() {
        let target = allowed.ok_or_else(invalid)?;
        if !target.is_absolute()
            || target.parent().is_none()
            || root.read_link()? != target
            || target.canonicalize()? != target
        {
            return Err(invalid());
        }
        path = target.to_owned();
    }
    for part in ["", "cache", "freeze"] {
        if !part.is_empty() {
            path.push(part);
        }
        if create && !path.try_exists()? {
            match fs::create_dir(&path) {
                Err(e) if e.kind() != io::ErrorKind::AlreadyExists => return Err(e),
                _ => {}
            }
        }
        if !fs::symlink_metadata(&path)?.is_dir() {
            return Err(invalid());
        }
    }
    Ok(path)
}

fn active_cache(create: bool) -> io::Result<PathBuf> {
    let allowed = std::env::var_os("ELY_MUSIC_ROOT").map(PathBuf::from);
    cache_dir(&model::music_root(), allowed.as_deref(), create)
}

fn cache_name(p: &Value, ch: usize) -> String {
    let id = model::txt(&p["id"]);
    let stamp = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_or(0, |d| d.as_millis());
    let id = if id.is_empty() {
        "проект".to_string()
    } else {
        id.chars()
            .filter(|c| c.is_alphanumeric() || *c == '-')
            .collect()
    };
    format!("{id}-ch{ch}-{stamp}.wav")
}

pub fn render(p: &Value, ch: usize) -> Result<(PathBuf, f64), String> {
    let pr = solo_project(p, ch)?;
    let beats = pr.length;
    let sample = super::engine::render_raw(Arc::new(pr), beats)?;
    let path = active_cache(true)
        .map_err(|e| e.to_string())?
        .join(cache_name(p, ch));
    let spec = hound::WavSpec {
        channels: 2,
        sample_rate: sample.sr,
        bits_per_sample: 32,
        sample_format: hound::SampleFormat::Float,
    };
    let file = fs::File::create_new(&path).map_err(|e| e.to_string())?;
    let mut w = hound::WavWriter::new(BufWriter::new(file), spec).map_err(|e| e.to_string())?;
    for (l, r) in sample.l.iter().zip(&sample.r) {
        w.write_sample(*l).map_err(|e| e.to_string())?;
        w.write_sample(*r).map_err(|e| e.to_string())?;
    }
    w.finalize().map_err(|e| e.to_string())?;
    Ok((path, beats))
}

pub fn mark(p: &mut Value, ch: usize, path: &std::path::Path, beats: f64) {
    if let Some(name) = path.file_name().and_then(|n| n.to_str()) {
        p["tracks"][ch]["frozen"] =
            json!({ "path": format!("cache/freeze/{name}"), "beats": beats });
    }
}

pub fn unfreeze(p: &mut Value, ch: usize) {
    if let Some(t) = p["tracks"].get_mut(ch).and_then(Value::as_object_mut) {
        t.remove("frozen");
    }
}

pub fn splice(
    tracks: &[Value],
    chans: &mut [ChanDef],
    notes: &mut [Vec<NoteEv>],
    audio: &mut Vec<AudioDef>,
) {
    let mut cache = None;
    for (i, t) in tracks.iter().enumerate() {
        let frozen = &t["frozen"];
        let Some(beats) = frozen["beats"]
            .as_f64()
            .filter(|b| *b > 0.0 && b.is_finite())
        else {
            continue;
        };
        let Some(name) = frozen["path"].as_str().and_then(freeze_name) else {
            continue;
        };
        let Ok(dir) = cache.get_or_insert_with(|| active_cache(false)) else {
            return;
        };
        let path = dir.join(name);
        if i >= chans.len()
            || i >= notes.len()
            || !fs::symlink_metadata(&path).is_ok_and(|m| m.is_file())
        {
            continue;
        }
        let Some(sample) = model::sample_file(&path) else {
            continue;
        };
        notes[i].clear();
        if chans[i].mute {
            continue;
        }
        audio.push(AudioDef {
            sample,
            start: 0.0,
            offset: 0.0,
            len: beats.max(0.25),
            gain: 1.0,
            fade_in: 0.0,
            fade_out: 0.0,
            pan: 0.0,
            insert: chans[i].insert,
            pitch: 0.0,
            speed: 1.0,
            loop_on: false,
            loop_a: 0.0,
            loop_b: 1.0,
            warps: Vec::new(),
            tonal: false,
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn piece() -> Value {
        json!({
            "id": "тест-заморозки", "tempo": 120,
            "tracks": [
                { "name": "Синт", "instrument": "синт", "volume": 0.8 },
                { "name": "Второй", "instrument": "синт", "volume": 0.8 }
            ],
            "patterns": [{ "id": 1, "beats": 4, "notes": [
                { "track": 0, "start": 0.0, "dur": 1.0, "pitch": 60, "vel": 100 },
                { "track": 1, "start": 0.0, "dur": 1.0, "pitch": 64, "vel": 100 }
            ] }],
            "clips": [{ "pattern": 1, "start": 0, "lane": 0 }],
            "mixer": { "master": {}, "inserts": [] }
        })
    }

    #[test]
    fn frozen_channel_plays_its_wav_and_unfreezes_back() {
        let mut p = piece();
        let (path, beats) = render(&p, 0).expect("рендер канала");
        let wav = hound::WavReader::open(&path).unwrap();
        assert_eq!(wav.spec().sample_format, hound::SampleFormat::Float);
        assert_eq!(wav.spec().bits_per_sample, 32);
        let peak = wav
            .into_samples::<f32>()
            .filter_map(Result::ok)
            .fold(0.0f32, |m, x| m.max(x.abs()));
        assert!(peak > 0.01, "в заморозке тишина");
        mark(&mut p, 0, &path, beats);
        let name = path.file_name().unwrap().to_str().unwrap();
        assert_eq!(
            p["tracks"][0]["frozen"]["path"],
            format!("cache/freeze/{name}")
        );
        let song = model::build(&p, &Mode::Song, &[], &[]);
        assert!(
            song.notes[0].is_empty(),
            "замороженный канал не считает синт"
        );
        assert!(!song.notes[1].is_empty(), "соседний канал жив");
        assert_eq!(song.audio.len(), 1, "вместо нот — клип заморозки");
        p["tracks"][0]["frozen"]["path"] = json!(format!(r"C:\old\music\cache\freeze\{name}"));
        let moved = model::build(&p, &Mode::Song, &[], &[]);
        assert_eq!(moved.audio.len(), 1);
        assert!(Arc::ptr_eq(&song.audio[0].sample, &moved.audio[0].sample));
        for invalid in [json!(0), json!(-2), Value::Null, json!("8")] {
            p["tracks"][0]["frozen"]["beats"] = invalid;
            let fallback = model::build(&p, &Mode::Song, &[], &[]);
            assert!(!fallback.notes[0].is_empty() && fallback.audio.is_empty());
        }
        mark(&mut p, 0, &path, beats);
        std::fs::remove_file(&path).unwrap();
        let missing = model::build(&p, &Mode::Song, &[], &[]);
        assert!(!missing.notes[0].is_empty() && missing.audio.is_empty());
        assert!(is_frozen(&p["tracks"][0]));
        unfreeze(&mut p, 0);
        let back = model::build(&p, &Mode::Song, &[], &[]);
        assert!(
            !back.notes[0].is_empty() && back.audio.is_empty(),
            "разморозка возвращает ноты"
        );
        assert!(p["tracks"][0].get("frozen").is_none());
    }

    #[test]
    fn accepts_only_freeze_cache_references() {
        let name = "пьеса-ch1-123.wav";
        for prefix in ["", "/archive/old/music/", "C:/archive/"] {
            assert_eq!(
                freeze_name(&format!("{prefix}cache/freeze/{name}")).as_deref(),
                Some(name)
            );
        }
        for bad in [
            "samples/take.wav",
            "cache/freeze/../a-ch1-123.wav",
            "/cache/freezer/a-ch1-123.wav",
            "cache/freeze/not-a-freeze.wav",
            "cache/freeze/a-chx-123.wav",
            "/old/../cache/freeze/a-ch1-123.wav",
            "cache/freeze/else/a-ch1-123.wav",
            "old/cache/freeze/a-ch1-123.wav",
        ] {
            assert_eq!(freeze_name(bad), None, "{bad}");
        }
    }

    #[cfg(unix)]
    #[test]
    fn only_the_directly_trusted_music_root_can_be_a_link() {
        use std::os::unix::fs::symlink;
        let base = std::env::temp_dir()
            .canonicalize()
            .unwrap()
            .join(format!("freeze-test-{}", std::process::id()));
        let music = base.join("music");
        let disk = base.join("disk");
        std::fs::create_dir_all(&disk).unwrap();
        symlink(&disk, &music).unwrap();
        assert!(cache_dir(&music, None, true).is_err());
        assert!(cache_dir(&music, Some(&base), false).is_err());
        assert!(!disk.join("cache").exists());
        let good = cache_dir(&music, Some(&disk), true).unwrap();
        assert_eq!(good, disk.join("cache/freeze"));
        assert_eq!(cache_dir(&music, Some(&disk), false).unwrap(), good);
        std::fs::remove_dir(&good).unwrap();
        symlink(&base, &good).unwrap();
        for create in [true, false] {
            assert!(cache_dir(&music, Some(&disk), create).is_err());
        }
        std::fs::remove_dir_all(base).unwrap();
    }
}
