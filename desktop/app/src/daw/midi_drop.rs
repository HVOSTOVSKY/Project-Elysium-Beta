
use super::*;
use crate::daw::midi_in::{self, Choice, Part};
use std::path::PathBuf;

fn preset(id: &str, prefix: &str) -> Option<(String, Vec<(String, f32)>)> {
    let list = crate::daw::forge::presets::of(id);
    list.iter()
        .find(|(n, _)| !prefix.is_empty() && n.starts_with(prefix))
        .cloned()
        .or_else(|| list.into_iter().next())
}

fn channel_for(q: &mut Value, part: &Part, choice: &Choice) -> usize {
    let name: String = part.name.chars().take(40).collect();
    match choice {
        Choice::Gm(gm) => pj::add_channel(q, &name, gm, ""),
        Choice::Ely(id, prefix) => {
            let ch = pj::add_channel(q, &name, "элизиум", "");
            let (pname, kv) = preset(id, prefix).unwrap_or_default();
            let params: serde_json::Map<String, Value> =
                kv.into_iter().map(|(k, v)| (k, json!(v))).collect();
            q["tracks"][ch]["ely"] = json!({ "id": id, "params": if params.is_empty() { faust::initial_patch(id) } else { Value::Object(params) }, "preset": pname });
            ch
        }
        Choice::Orfey(stem) => {
            let ch = pj::add_channel(q, &name, "элизиум", "");
            let idx = crate::daw::forge::rompler::index_of(stem);
            let found = crate::daw::forge::presets::of("orfey")
                .into_iter()
                .find(|(_, kv)| {
                    kv.iter()
                        .any(|(k, v)| k == "or_inst" && (*v - idx).abs() < 0.5)
                });
            let (pname, kv) =
                found.unwrap_or_else(|| (String::new(), vec![("or_inst".into(), idx)]));
            let params: serde_json::Map<String, Value> =
                kv.into_iter().map(|(k, v)| (k, json!(v))).collect();
            q["tracks"][ch]["ely"] =
                json!({ "id": "orfey", "params": Value::Object(params), "preset": pname });
            ch
        }
    }
}

fn adopt_clock(q: &mut Value, midi: &midi_in::Midi) -> bool {
    let has_notes = q["patterns"]
        .as_array()
        .into_iter()
        .flatten()
        .chain(q["tracks"].as_array().into_iter().flatten())
        .any(|part| {
            part["notes"]
                .as_array()
                .is_some_and(|notes| !notes.is_empty())
        });
    let has_clips = q["clips"].as_array().is_some_and(|clips| !clips.is_empty());
    let has_clock_map = q["playlist"]["markers"]
        .as_array()
        .into_iter()
        .flatten()
        .any(|mark| mark.get("tempo").is_some() || mark.get("meter").is_some());
    if has_notes || has_clips || has_clock_map {
        return false;
    }
    q["tempo"] = json!((midi.tempo * 100.0).round() / 100.0);
    q["meter"] = json!([midi.meter.0, midi.meter.1]);
    let markers = pj::arr(&mut q["playlist"], "markers");
    for &(beat, bpm) in &midi.tempo_changes {
        if let Some(mark) = markers
            .iter_mut()
            .find(|m| m["beat"].as_f64() == Some(beat))
        {
            mark["tempo"] = json!(bpm);
            mark["name"] = json!(format!("MIDI · {bpm:.2} BPM"));
        } else {
            markers
                .push(json!({"beat": beat, "name": format!("MIDI · {bpm:.2} BPM"), "tempo": bpm}));
        }
    }
    for &(beat, (num, den)) in &midi.meter_changes {
        if let Some(mark) = markers
            .iter_mut()
            .find(|m| m["beat"].as_f64() == Some(beat))
        {
            mark["meter"] = json!([num, den]);
        } else {
            markers.push(
                json!({"beat": beat, "name": format!("MIDI · {num}/{den}"), "meter": [num, den]}),
            );
        }
    }
    markers.sort_by(|a, b| {
        a["beat"]
            .as_f64()
            .unwrap_or(0.0)
            .total_cmp(&b["beat"].as_f64().unwrap_or(0.0))
    });
    true
}

pub(super) fn split(app: &AppWindow, path: PathBuf, place: Option<(i64, f64)>) {
    let midi = match midi_in::read(&path) {
        Ok(m) => m,
        Err(e) => return crate::toast(app, &format!("MIDI: {e}"), true),
    };
    let orfey = crate::daw::forge::rompler::available();
    let title: String = path
        .file_stem()
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_else(|| "MIDI".into())
        .chars()
        .take(40)
        .collect();
    let mut made = Vec::new();
    let mut target_pat = st(|x| x.pat);
    let mut adopted = None;
    let mut preserved_clock = false;
    change(app, |q| {
        if adopt_clock(q, &midi) {
            adopted = Some(midi.tempo);
        } else if !midi.tempo_changes.is_empty() || !midi.meter_changes.is_empty() {
            preserved_clock = true;
        }
        if let Some((lane, beat)) = place {
            target_pat = pj::add_pattern(q, None);
            if let Some(pt) = pj::pattern_mut(q, target_pat) {
                pt["name"] = json!(title);
            }
            let grid = bar_of(q);
            let start = (beat / grid).floor().max(0.0) * grid;
            pj::arr(q, "clips")
                .push(json!({ "pattern": target_pat, "start": start, "lane": lane.max(0) }));
        }
        let mut end = 0.0f64;
        for part in &midi.parts {
            let choice = midi_in::choose(part, orfey);
            let ch = channel_for(q, part, &choice);
            made.push(q["tracks"][ch]["name"].as_str().unwrap_or("").to_string());
            let Some(pt) = pj::pattern_mut(q, target_pat) else {
                continue;
            };
            let ns = pj::arr(pt, "notes");
            for &(start, dur, pitch, vel) in &part.notes {
                end = end.max(start + dur);
                ns.push(json!({ "track": ch, "pitch": pitch, "start": start, "dur": dur.max(1.0 / 64.0), "vel": vel }));
            }
        }
        let bpb = bar_of(q);
        if let Some(pt) = pj::pattern_mut(q, target_pat) {
            let cur = pt["beats"].as_f64().unwrap_or(0.0);
            pt["beats"] = json!(cur.max((end / bpb).ceil() * bpb));
        }
    });
    st(|x| x.pat = target_pat);
    show(app);
    let tempo = adopted
        .map(|t| format!(", темп {t:.0}, размер {}/{}", midi.meter.0, midi.meter.1))
        .unwrap_or_default();
    let clock = if preserved_clock {
        ", карта темпа и размера проекта сохранена"
    } else if !midi.tempo_changes.is_empty() || !midi.meter_changes.is_empty() {
        ", карта изменений перенесена"
    } else {
        ""
    };
    crate::toast(
        app,
        &format!(
            "MIDI «{title}»: каналов {} ({}){tempo}{clock}.",
            made.len(),
            made.join(", ")
        ),
        false,
    );
}

#[cfg(test)]
mod tests {
    use super::*;

    fn midi(meter: (u8, u8)) -> midi_in::Midi {
        midi_in::Midi {
            tempo: 100.126,
            meter,
            tempo_changes: Vec::new(),
            meter_changes: Vec::new(),
            parts: vec![Part {
                notes: vec![(0.0, 3.0, 60, 100)],
                ..Default::default()
            }],
        }
    }

    #[test]
    fn empty_project_adopts_midi_tempo_and_meter_together() {
        for meter in [(3, 4), (6, 8), (7, 8)] {
            let mut p = json!({"tempo": 120, "meter": [4, 4],
                "patterns": [{"id": 1, "beats": 0, "notes": []}], "clips": []});
            assert!(adopt_clock(&mut p, &midi(meter)));
            assert_eq!(p["tempo"], json!(100.13));
            assert_eq!(p["meter"], json!([meter.0, meter.1]));
            assert_eq!(bar_of(&p), f64::from(meter.0) * 4.0 / f64::from(meter.1));
        }
    }

    #[test]
    fn empty_project_adopts_the_complete_clock_map() {
        let mut source = midi((3, 4));
        source.tempo_changes = vec![(0.0, 100.126), (4.0, 80.0), (8.0, 140.0)];
        source.meter_changes = vec![(0.0, (3, 4)), (4.0, (7, 8))];
        let mut p = json!({"tempo": 120, "meter": [4, 4],
            "patterns": [{"id": 1, "beats": 0, "notes": []}], "clips": []});

        assert!(adopt_clock(&mut p, &source));
        assert_eq!(p["tempo"], json!(100.13));
        assert_eq!(p["meter"], json!([3, 4]));
        let marks = p["playlist"]["markers"].as_array().unwrap();
        assert_eq!(marks.len(), 3);
        assert_eq!(marks[0]["tempo"], json!(100.126));
        assert_eq!(marks[0]["meter"], json!([3, 4]));
        assert_eq!(marks[1]["tempo"], json!(80.0));
        assert_eq!(marks[1]["meter"], json!([7, 8]));
        assert_eq!(marks[2]["beat"], json!(8.0));
        assert_eq!(marks[2]["tempo"], json!(140.0));

        let built = super::model::build(&p, &super::model::Mode::Song, &[], &[]);
        assert!((built.tempo_at(2.0) - 100.126).abs() < 0.001);
        assert!((built.tempo_at(4.0) - 80.0).abs() < 0.001);
        assert!((built.tempo_at(8.0) - 140.0).abs() < 0.001);
        assert_eq!(super::model::meter_map(&p), vec![(0.0, 3.0), (4.0, 3.5)]);
    }

    #[test]
    fn importing_midi_preserves_the_clock_of_audio_only_arrangements() {
        let mut p = json!({"tempo": 142, "meter": [7, 8],
            "patterns": [{"id": 1, "notes": []}],
            "clips": [{"path": "recording.wav", "start": 0, "beats": 14}]});
        let before = p.clone();
        assert!(!adopt_clock(&mut p, &midi((3, 4))));
        assert_eq!(p, before);
    }

    #[test]
    fn importing_midi_preserves_existing_notes_and_clock_maps() {
        for content in [
            json!({"patterns": [{"id": 1, "notes": [{"pitch": 60, "start": 0, "dur": 1}]}]}),
            json!({"playlist": {"markers": [{"beat": 0, "tempo": 90}, {"beat": 4, "meter": [5, 4]}]}}),
            json!({"tracks": [{"notes": [{"pitch": 64, "start": 0, "dur": 1}]}]}),
        ] {
            let mut p = json!({"tempo": 142, "meter": [7, 8], "patterns": [], "clips": []});
            for (key, value) in content.as_object().unwrap() {
                p[key] = value.clone();
            }
            let before = p.clone();
            assert!(!adopt_clock(&mut p, &midi((3, 4))));
            assert_eq!(p, before);
        }
    }
}
