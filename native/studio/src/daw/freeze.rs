//! Freeze — DAW.
use std::path::PathBuf;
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

fn cache_path(p: &Value, ch: usize) -> PathBuf {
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
    model::music_root()
        .join("cache/freeze")
        .join(format!("{id}-ch{ch}-{stamp}.wav"))
}

pub fn render(p: &Value, ch: usize) -> Result<(PathBuf, f64), String> {
    let pr = solo_project(p, ch)?;
    let beats = pr.length;
    let sample = super::engine::render_raw(Arc::new(pr), beats)?;
    let path = cache_path(p, ch);
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    }
    let spec = hound::WavSpec {
        channels: 2,
        sample_rate: sample.sr,
        bits_per_sample: 32,
        sample_format: hound::SampleFormat::Float,
    };
    let mut w = hound::WavWriter::create(&path, spec).map_err(|e| e.to_string())?;
    for (l, r) in sample.l.iter().zip(&sample.r) {
        w.write_sample(*l).map_err(|e| e.to_string())?;
        w.write_sample(*r).map_err(|e| e.to_string())?;
    }
    w.finalize().map_err(|e| e.to_string())?;
    Ok((path, beats))
}

pub fn mark(p: &mut Value, ch: usize, path: &std::path::Path, beats: f64) {
    p["tracks"][ch]["frozen"] = json!({ "path": path.to_string_lossy(), "beats": beats });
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
    for (i, t) in tracks.iter().enumerate() {
        if !is_frozen(t) || i >= chans.len() {
            continue;
        }
        let Some(sample) = model::sample(&model::txt(&t["frozen"]["path"])) else {
            continue;
        };
        notes[i].clear();
        if chans[i].mute {
            continue;
        }
        let beats = t["frozen"]["beats"].as_f64().unwrap_or(0.0).max(0.25);
        audio.push(AudioDef {
            sample,
            start: 0.0,
            offset: 0.0,
            len: beats,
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
        let song = model::build(&p, &Mode::Song, &[], &[]);
        assert!(
            song.notes[0].is_empty(),
            "замороженный канал не считает синт"
        );
        assert!(!song.notes[1].is_empty(), "соседний канал жив");
        assert_eq!(song.audio.len(), 1, "вместо нот — клип заморозки");
        unfreeze(&mut p, 0);
        let back = model::build(&p, &Mode::Song, &[], &[]);
        assert!(
            !back.notes[0].is_empty() && back.audio.is_empty(),
            "разморозка возвращает ноты"
        );
        let _ = std::fs::remove_file(&path);
    }
}
