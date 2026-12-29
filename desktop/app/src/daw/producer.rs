
use std::sync::Arc;

use serde_json::{Value, json};

use super::assistant::{Ask, Proposal};
use super::{
    drum_kit, engine, harmony, library, mastering, model, project as pj, reference, shelf, voice,
};

const ROUNDS: usize = 3;

fn num(c: &Value, k: &str, d: f64) -> f64 {
    c[k].as_f64().unwrap_or(d)
}

fn bar_beat(p: &Value, bar: f64) -> f64 {
    (bar.max(1.0) - 1.0) * model::beats_per_bar(p)
}

fn tonic_of(p: &Value) -> (i32, String) {
    let declared = model::txt(&p["key"]);
    let key = if declared.trim().is_empty() {
        shelf::active_key(p)
    } else {
        declared
    };
    let key = if key.trim().is_empty() {
        "C".to_string()
    } else {
        key
    };
    (harmony::parse_key(&key).0.rem_euclid(12), key)
}

pub(super) fn context(p: &Value, at: f64, feedback: &[Value], round: usize) -> Value {
    let tracks: Vec<Value> = p["tracks"].as_array().into_iter().flatten().enumerate().take(48).map(|(i, t)| {
        let pads: Vec<String> = t["sampler"]["pads"].as_array().into_iter().flatten()
            .map(|x| model::txt(&x["name"])).filter(|n| !n.is_empty()).collect();
        json!({"id": i, "name": model::txt(&t["name"]), "instrument": model::txt(&t["instrument"]),
            "synth": t["ely"]["id"], "pads": pads})
    }).collect();
    json!({"key": shelf::active_key(p), "bpm": p["tempo"], "meter": p["meter"],
        "cursor_bar": 1.0 + (at / model::beats_per_bar(p)).floor(),
        "song_bars": (model::build(p, &model::Mode::Song, &[], &[]).length / model::beats_per_bar(p)).ceil(),
        "tracks": tracks, "round": round + 1, "feedback": feedback})
}

fn put_pattern(
    p: &mut Value,
    track: usize,
    bar: f64,
    bars: f64,
    notes: Vec<Value>,
    name: &str,
) -> i64 {
    let bpb = model::beats_per_bar(p);
    let id = pj::add_pattern(p, None);
    if let Some(pt) = pj::pattern_mut(p, id) {
        pt["name"] = json!(name);
        pt["beats"] = json!(bars.max(1.0) * bpb);
        pt["notes"] = json!(notes);
    }
    let start = bar_beat(p, bar);
    pj::arr(p, "clips")
        .push(json!({"pattern": id, "start": start, "lane": track, "beats": bars.max(1.0) * bpb}));
    id
}

pub(super) fn degree_pitch(key: &str, tonic: i32, degree: i64, octave: i64) -> u8 {
    let steps = harmony::scale_steps(key);
    let n = steps.len().max(1) as i64;
    let d = (degree.clamp(1, 7) - 1).rem_euclid(n);
    let wrap = (degree.clamp(1, 7) - 1) / n;
    let base = 60 + i64::from(if tonic > 6 { tonic - 12 } else { tonic });
    (base + i64::from(steps[d as usize]) + 12 * (octave.clamp(-2, 2) + wrap)).clamp(12, 115) as u8
}

fn drum_note(t: &Value, piece: &str) -> Option<u8> {
    if let Some(pads) = t["sampler"]["pads"].as_array() {
        let want: &[&str] = match piece {
            "kick" => &["бочка", "kick"],
            "snare" => &["малый", "snare"],
            "clap" => &["клэп", "хлопок", "clap"],
            "hat" => &["хэт", "hat"],
            "openhat" => &["хэт открытый", "open"],
            "perc" => &["перкуссия", "perc", "том"],
            "rim" => &["римшот", "rim"],
            "808" => &["808"],
            _ => &[],
        };
        let found = pads.iter().position(|x| {
            let n = model::txt(&x["name"]).to_lowercase();
            want.iter().any(|w| n.starts_with(w)) && (piece != "hat" || !n.contains("открыт"))
        });
        return found.map(|i| super::pads::ROOT + i as u8);
    }
    if t["instrument"].as_str() == Some("сэмплер") {
        return Some(t["root"].as_u64().unwrap_or(60).min(127) as u8);
    }
    Some(match piece {
        "kick" => 36,
        "snare" => 38,
        "clap" => 39,
        "hat" => 42,
        "openhat" => 46,
        "perc" => 45,
        "rim" => 37,
        _ => return None,
    })
}

fn metrics(p: &Value, bar: f64, bars: f64) -> Result<Value, String> {
    let start = bar_beat(p, bar);
    let end = start + bars.clamp(1.0, 32.0) * model::beats_per_bar(p);
    let song = model::build(p, &model::Mode::Song, &[], &[]);
    let mix = engine::render_span(Arc::new(song.clone()), start, end)?;
    if mix.peak < 1e-4 {
        return Ok(json!({"silent": true, "note": "на этом отрезке тишина"}));
    }
    let meter = mastering::Meter::read(&mix);
    let mut tp = mastering::LiveLoud::new(48_000);
    tp.feed(&mix.l, &mix.r);
    let mono = |s: &model::Sample| -> Vec<f32> {
        s.l.iter().zip(&s.r).map(|(a, b)| (a + b) * 0.5).collect()
    };
    let bands = reference::bands7(&mono(&mix), 48_000);
    let mut shares: Vec<(String, [f32; 7], f64)> = Vec::new();
    let active: Vec<usize> = (0..song.chans.len())
        .filter(|&i| !song.notes[i].is_empty() && !song.chans[i].mute)
        .take(8)
        .collect();
    for &ch in &active {
        let mut solo = song.clone();
        for (i, c) in solo.chans.iter_mut().enumerate() {
            c.mute = i != ch;
        }
        solo.audio.clear();
        if let Ok(s) = engine::render_span(Arc::new(solo), start, end) {
            let m = mono(&s);
            let energy: f64 = m.iter().map(|v| (*v as f64) * (*v as f64)).sum();
            shares.push((
                model::txt(&p["tracks"][ch]["name"]),
                reference::bands7(&m, 48_000),
                energy,
            ));
        }
    }
    let names = ["саб", "бас", "нижняя середина"];
    let mut conflicts = Vec::new();
    for b in 0..3 {
        let band_total: f64 = shares
            .iter()
            .map(|(_, bd, e)| f64::from(bd[b]) * e)
            .sum::<f64>()
            .max(1e-12);
        let strong: Vec<String> = shares
            .iter()
            .filter(|(_, bd, e)| f64::from(bd[b]) * e / band_total >= 0.25)
            .map(|(n, _, _)| n.clone())
            .collect();
        if strong.len() >= 2 {
            conflicts.push(json!({"band": names[b], "tracks": strong}));
        }
    }
    let pct = |v: f32| (v * 1000.0).round() / 10.0;
    Ok(json!({
        "integrated_lufs": (meter.loudness * 10.0).round() / 10.0,
        "true_peak_db": ((20.0 * tp.true_peak.max(1e-9).log10()) * 10.0).round() / 10.0,
        "crest_factor_db": ((meter.peak - meter.loudness) * 10.0).round() / 10.0,
        "bands_pct": {"sub": pct(bands[0]), "bass": pct(bands[1]), "low_mid": pct(bands[2]), "mid": pct(bands[3]),
            "presence": pct(bands[4]), "high": pct(bands[5]), "air": pct(bands[6])},
        "conflicts": conflicts,
    }))
}

pub(super) fn normalize(c: &Value) -> Value {
    let mut out = c.clone();
    if c["tool"].as_str() == Some("design_synth_patch") {
        return out;
    }
    if let Some(params) = c["params"].as_object() {
        for (k, v) in params {
            if out.get(k).is_none_or(Value::is_null) {
                out[k] = match (k.as_str(), v) {
                    (
                        "query" | "path" | "category" | "key" | "kind" | "name" | "asset_type",
                        Value::Number(n),
                    ) => json!(n.to_string()),
                    _ => v.clone(),
                };
            }
        }
        if let Some(o) = out.as_object_mut() {
            o.remove("params");
        }
    }
    out
}

pub(super) fn exec(p: &mut Value, c: &Value) -> Result<Value, String> {
    let c = &normalize(c);
    let tool = c["tool"].as_str().unwrap_or("");
    let track = c["track"].as_i64().unwrap_or(-1);
    let bar = num(c, "bar", 1.0);
    let bars = num(c, "bars", 4.0).clamp(1.0, 32.0);
    let n_tracks = p["tracks"].as_array().map_or(0, Vec::len);
    let need_track = |t: i64| -> Result<usize, String> {
        usize::try_from(t)
            .ok()
            .filter(|t| *t < n_tracks)
            .ok_or_else(|| format!("нет канала {t}"))
    };
    match tool {
        "search_cymatics" => {
            let s = library::Search {
                query: model::txt(&c["query"]),
                category: model::txt(&c["category"]),
                asset_type: model::txt(&c["asset_type"]),
                key: model::txt(&c["key"]),
                bpm_min: num(c, "bpm_min", 0.0) as f32,
                bpm_max: num(c, "bpm_max", 0.0) as f32,
            };
            let found: Vec<Value> = library::search(&s, 8).into_iter().map(|e| json!({
                "path": e.path, "name": e.name, "category": e.category, "asset": e.asset,
                "key": if e.root >= 0 { format!("{} {}", ["C","C#","D","D#","E","F","F#","G","G#","A","A#","B"][e.root as usize], e.scale) } else { String::new() },
                "bpm": e.bpm })).collect();
            Ok(json!({"found": found}))
        }
        "insert_from_library" => {
            let path = model::txt(&c["path"]);
            let e = library::entry_of(std::path::Path::new(&path))
                .filter(|_| std::path::Path::new(&path).is_file())
                .ok_or("такого файла нет в библиотеке — бери путь из search_cymatics")?;
            let auto_key = c["auto_key"].as_bool() != Some(false);
            let auto_tempo = c["auto_tempo"].as_bool() != Some(false);
            if e.asset == "midi" {
                let ch = need_track(track)?;
                let m = super::midi_in::read(std::path::Path::new(&path))?;
                let shift = if auto_key {
                    library::key_shift(e.root, &e.scale, &shelf::active_key(p))
                } else {
                    0
                };
                let mut notes = Vec::new();
                let mut last = 0.0f64;
                for part in m.parts.iter().filter(|x| !x.drums) {
                    for &(st, du, pitch, vel) in &part.notes {
                        last = last.max(st + du);
                        notes.push(json!({"track": ch, "pitch": (i32::from(pitch) + shift).clamp(0, 127), "start": st, "dur": du.max(1.0 / 64.0), "vel": vel}));
                    }
                }
                if notes.is_empty() {
                    return Err("в MIDI нет мелодических нот".into());
                }
                let bars = (last / model::beats_per_bar(p)).ceil().max(1.0);
                let id = put_pattern(p, ch, bar, bars, notes, &e.name);
                Ok(json!({"pattern": id, "bars": bars, "shift": shift}))
            } else {
                let lane = usize::try_from(track).unwrap_or(0);
                let sm = model::sample(&path).ok_or("файл не читается (нужен WAV)")?;
                let beats =
                    sm.l.len() as f64 / f64::from(sm.sr.max(1)) * num(p, "tempo", 120.0) / 60.0;
                let start = bar_beat(p, bar);
                let clips = pj::arr(p, "clips");
                clips.push(
                    json!({"path": path, "start": start, "beats": beats, "offset": 0, "lane": lane,
                    "name": e.name, "speed": 1, "pitch": 0, "gain": 1.0, "insert": 0}),
                );
                let idx = clips.len() - 1;
                let fit = library::fit_clip(p, idx, &e, &path, auto_key, auto_tempo);
                Ok(json!({"clip": idx, "fit": fit}))
            }
        }
        "write_melody_or_chords" => {
            let ch = need_track(track)?;
            let (tonic, key) = tonic_of(p);
            let steps = c["steps"].as_array().cloned().unwrap_or_default();
            if steps.is_empty() {
                return Err("нет ступеней".into());
            }
            let limit = bars * model::beats_per_bar(p) * 4.0;
            let notes: Vec<Value> = steps.iter().filter(|s| (s["step"].as_f64().unwrap_or(0.0)) < limit).map(|s| {
                let pitch = degree_pitch(&key, tonic, s["degree"].as_i64().unwrap_or(1), s["octave"].as_i64().unwrap_or(0));
                json!({"track": ch, "pitch": pitch, "start": s["step"].as_f64().unwrap_or(0.0) / 4.0,
                    "dur": s["dur"].as_f64().unwrap_or(1.0).max(1.0) / 4.0, "vel": s["vel"].as_i64().unwrap_or(96).clamp(1, 127)})
            }).collect();
            let n = notes.len();
            let id = put_pattern(p, ch, bar, bars, notes, "Партия Элизы");
            Ok(json!({"pattern": id, "notes": n, "key": key}))
        }
        "write_drum_pattern" => {
            let ch = need_track(track)?;
            let t = p["tracks"][ch].clone();
            let limit = bars * model::beats_per_bar(p) * 4.0;
            let mut missing = Vec::new();
            let notes: Vec<Value> = c["hits"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(|h| {
                    let piece = h["piece"].as_str().unwrap_or("");
                    let step = h["step"].as_f64().unwrap_or(0.0);
                    if step >= limit {
                        return None;
                    }
                    match drum_note(&t, piece) {
                        Some(note) => Some(
                            json!({"track": ch, "pitch": note, "start": step / 4.0, "dur": 0.25,
                        "vel": h["vel"].as_i64().unwrap_or(100).clamp(1, 127)}),
                        ),
                        None => {
                            missing.push(piece.to_string());
                            None
                        }
                    }
                })
                .collect();
            if notes.is_empty() {
                return Err(format!("на канале {ch} нет таких барабанов: {missing:?}"));
            }
            if let Some(sw) = c["swing"].as_f64() {
                p["rack"]["swing"] = json!((sw / 100.0).clamp(0.0, 1.0));
            }
            let n = notes.len();
            let id = put_pattern(p, ch, bar, bars, notes, "Ритм Элизы");
            missing.dedup();
            Ok(json!({"pattern": id, "hits": n, "missing": missing}))
        }
        "design_synth_patch" => {
            let synth = model::txt(&c["synth"]);
            if !voice::owns(&synth) {
                return Err(format!(
                    "нет синта «{synth}»; есть: {}",
                    voice::NATIVE
                        .iter()
                        .map(|x| x.0)
                        .collect::<Vec<_>>()
                        .join(", ")
                ));
            }
            let ch = if track < 0 {
                let ch = pj::add_channel(p, voice::title(&synth), "элизиум", "");
                p["tracks"][ch]["instrument"] = json!("элизиум");
                p["tracks"][ch]["ely"] =
                    json!({"id": synth, "params": voice::initial_patch(&synth), "preset": ""});
                ch
            } else {
                let ch = need_track(track)?;
                if p["tracks"][ch]["ely"]["id"].as_str() != Some(synth.as_str()) {
                    p["tracks"][ch]["instrument"] = json!("элизиум");
                    p["tracks"][ch]["ely"] =
                        json!({"id": synth, "params": voice::initial_patch(&synth), "preset": ""});
                }
                ch
            };
            let want = model::txt(&c["preset"]).replace(['_', '-'], " ");
            let mut preset = String::new();
            if !want.is_empty() {
                let list = voice::presets(&synth);
                let best = list
                    .iter()
                    .filter_map(|(n, v)| super::palette::score(n, &want).map(|s| (s, n, v)))
                    .max_by_key(|x| x.0);
                if let Some((_, n, v)) = best {
                    p["tracks"][ch]["ely"]["params"] = v.clone();
                    p["tracks"][ch]["ely"]["preset"] = json!(n);
                    preset = n.clone();
                }
            }
            let specs = voice::specs(&synth);
            let mut set = 0;
            for (k, v) in c["params"].as_object().into_iter().flatten() {
                if let (Some(sp), Some(v)) = (specs.iter().find(|s| &s.key == k), v.as_f64()) {
                    p["tracks"][ch]["ely"]["params"][k] = json!((v as f32).clamp(sp.min, sp.max));
                    set += 1;
                }
            }
            Ok(json!({"track": ch, "preset": preset, "params_set": set}))
        }
        "generate_sample" => {
            let kind = model::txt(&c["kind"]);
            let name = {
                let n = model::txt(&c["name"]);
                if n.is_empty() {
                    format!("Синтез {kind}")
                } else {
                    n
                }
            };
            let (tonic, _) = tonic_of(p);
            let rel = super::forge::render_offline::generate(&kind, &[], tonic, None, &name)?;
            let ch = pj::add_channel(p, &name, "сэмплер", &rel);
            Ok(json!({"track": ch, "file": rel}))
        }
        "build_drum_kit" => {
            let query = model::txt(&c["query"]);
            let (tonic, _) = tonic_of(p);
            let synth = |kind: &str| {
                super::forge::render_offline::generate(
                    kind,
                    &[],
                    tonic,
                    None,
                    &format!("Кит {kind}"),
                )
            };
            let (pads, made) = drum_kit::build(&query, tonic, &synth)?;
            let names: Vec<String> = pads.iter().map(|x| model::txt(&x["name"])).collect();
            let ch = pj::add_channel(p, &format!("Кит · {query}"), "сэмплер", "");
            p["tracks"][ch]["sampler"] = json!({ "pads": pads });
            super::pads::apply(&mut p["tracks"][ch])?;
            Ok(json!({"track": ch, "pads": names, "synthesized": made}))
        }
        "analyze_mix_metrics" => metrics(p, bar, bars),
        "done" => Ok(json!({"done": true})),
        other => Err(format!("неизвестный инструмент «{other}»")),
    }
}

fn line(c: &Value, res: &Result<Value, String>) -> String {
    let tool = c["tool"].as_str().unwrap_or("?");
    match res {
        Ok(v) => {
            let what = match tool {
                "search_cymatics" => {
                    format!("найдено {}", v["found"].as_array().map_or(0, Vec::len))
                }
                "analyze_mix_metrics" => format!(
                    "{} LUFS, пик-фактор {} дБ, конфликтов {}",
                    v["integrated_lufs"],
                    v["crest_factor_db"],
                    v["conflicts"].as_array().map_or(0, Vec::len)
                ),
                _ => v.to_string().chars().take(90).collect(),
            };
            format!("✓ {tool}: {what}")
        }
        Err(e) => format!("✗ {tool}: {e}"),
    }
}

pub(super) fn run(piece: &Value, at: f64, ask: &Ask<'_>) -> Result<Proposal, String> {
    let mut p = piece.clone();
    let mut log = Vec::new();
    let mut feedback = Vec::new();
    let mut summary = String::new();
    for round in 0..ROUNDS {
        let answer = ask("producer", context(&p, at, &feedback, round))?;
        summary = model::txt(&answer["summary"]);
        let calls = answer["calls"].as_array().cloned().unwrap_or_default();
        if calls.is_empty() {
            break;
        }
        feedback.clear();
        let mut wants_result = false;
        let mut finished = false;
        for c in calls.iter().take(12) {
            let tool = c["tool"].as_str().unwrap_or("");
            finished |= tool == "done";
            wants_result |= matches!(
                tool,
                "search_cymatics" | "analyze_mix_metrics" | "build_drum_kit" | "generate_sample"
            ) || (tool == "design_synth_patch"
                && c["track"].as_i64().unwrap_or(-1) < 0);
            let res = exec(&mut p, c);
            log.push(line(c, &res));
            feedback.push(match &res {
                Ok(v) => json!({"tool": tool, "result": v}),
                Err(e) => json!({"tool": tool, "error": e}),
            });
            wants_result |= res.is_err();
        }
        if finished || !wants_result {
            break;
        }
    }
    if log.is_empty() {
        return Err("Элиза не вызвала ни одного инструмента.".into());
    }
    let render = |x: &Value| {
        engine::audition_render(
            model::build(x, &model::Mode::Song, &[], &[]),
            at,
            mastering::SECONDS,
        )
    };
    let (a, b, warning) = match (render(piece), render(&p)) {
        (Ok(a), Ok(b)) if a.peak.max(b.peak) > 1e-5 => {
            (Some(Arc::new(a)), Some(Arc::new(b)), String::new())
        }
        (Ok(_), Ok(_)) => (
            None,
            None,
            "У курсора пока тишина — A/B не с чем сравнить.".into(),
        ),
        (Err(e), _) | (_, Err(e)) => (None, None, format!("Прослушивание недоступно. {e}")),
    };
    Ok(Proposal {
        piece: p,
        notes: None,
        a,
        b,
        text: if summary.is_empty() {
            "Co-Producer".into()
        } else {
            summary
        },
        details: log.join("\n"),
        warning,
        picture: None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn piece() -> Value {
        json!({"id": "прод", "title": "Тест", "key": "Am", "tempo": 140, "meter": [4, 4],
            "tracks": [{"name": "Кротос", "instrument": "элизиум", "ely": {"id": "udar", "params": {}}},
                       {"name": "Лид", "instrument": "элизиум", "ely": {"id": "sirin", "params": {}}}],
            "patterns": [], "clips": [], "mixer": {"master": {}, "inserts": []}})
    }

    #[test]
    #[ignore = "Music tool calls with a live daemon and model"]
    fn real_gemma_producer() {
        let client = crate::daemon::Client::new("http://127.0.0.1:8770");
        let p = piece();
        let prompt = "Мрачный трэп 140 BPM: собери кит, ритм на 2 такта, минорная гармония на 2 такта, замерь баланс";
        let ask = |mode: &str, context: Value| {
            let got = client.render_music(json!({"action": "studio_proposal", "mode": mode, "prompt": prompt, "context": context}))?;
            println!("── раунд {}: {}", context["round"], got["calls"]);
            Ok(got)
        };
        let t = std::time::Instant::now();
        let res = run(&p, 0.0, &ask);
        match res {
            Ok(got) => {
                println!(
                    "итог за {:.0} с: {}\n{}",
                    t.elapsed().as_secs_f32(),
                    got.text,
                    got.details
                );
                println!(
                    "паттернов {}, каналов {}",
                    got.piece["patterns"].as_array().map_or(0, Vec::len),
                    got.piece["tracks"].as_array().map_or(0, Vec::len)
                );
            }
            Err(e) => panic!("ошибка: {e}"),
        }
    }

    #[test]
    fn args_folded_into_params_are_unfolded() {
        let c = normalize(&json!({"tool": "build_drum_kit", "params": {"query": 143}}));
        assert_eq!(c["query"], json!("143"));
        assert!(c.get("params").is_none());
        let s = normalize(&json!({"tool": "design_synth_patch", "params": {"f1_cut": 900.0}}));
        assert_eq!(
            s["params"]["f1_cut"],
            json!(900.0),
            "ручки синта остаются в params"
        );
    }

    #[test]
    fn degrees_never_leave_the_scale() {
        let steps = harmony::scale_steps("Am");
        for deg in 1..=7 {
            for oct in -1..=1 {
                let pitch = degree_pitch("Am", 9, deg, oct);
                assert!(
                    steps.contains(&((i32::from(pitch) - 9).rem_euclid(12))),
                    "ступень {deg} → {pitch}"
                );
            }
        }
        assert_eq!(degree_pitch("C", 0, 1, 0), 60);
        assert_eq!(degree_pitch("C", 0, 5, 0), 67);
    }

    #[test]
    fn melody_drums_and_patch_land_in_the_piece() {
        let mut p = piece();
        let mel = exec(&mut p, &json!({"tool": "write_melody_or_chords", "track": 1, "bar": 2, "bars": 1,
            "steps": [{"degree": 1, "step": 0, "dur": 4}, {"degree": 3, "step": 0, "dur": 4}, {"degree": 5, "step": 4, "dur": 4}]})).unwrap();
        assert_eq!(mel["notes"], 3);
        let drums = exec(&mut p, &json!({"tool": "write_drum_pattern", "track": 0, "bar": 1, "bars": 1,
            "hits": [{"piece": "kick", "step": 0}, {"piece": "snare", "step": 4}, {"piece": "808", "step": 8}]})).unwrap();
        assert_eq!(drums["hits"], 2);
        assert_eq!(drums["missing"], json!(["808"]));
        assert_eq!(p["clips"].as_array().unwrap().len(), 2);
        assert_eq!(
            p["clips"][0]["start"],
            json!(4.0),
            "второй такт — с четвёртой доли"
        );
        let patch = exec(&mut p, &json!({"tool": "design_synth_patch", "track": -1, "synth": "razlom", "params": {"нет_такой": 1.0}})).unwrap();
        assert_eq!(patch["track"], 2);
        assert!(
            exec(
                &mut p,
                &json!({"tool": "design_synth_patch", "track": 0, "synth": "moog"})
            )
            .is_err()
        );
        assert!(exec(&mut p, &json!({"tool": "write_melody_or_chords", "track": 9, "steps": [{"degree": 1, "step": 0, "dur": 1}]})).is_err());
        assert!(
            exec(
                &mut p,
                &json!({"tool": "insert_from_library", "path": "/нет/файла.wav", "track": 0})
            )
            .is_err()
        );
    }

    #[test]
    fn the_loop_feeds_search_results_back_and_stops_on_done() {
        let p = piece();
        let rounds = std::cell::Cell::new(0);
        let got = run(&p, 0.0, &|mode, ctx| {
            assert_eq!(mode, "producer");
            rounds.set(rounds.get() + 1);
            if ctx["round"] == 1 {
                return Ok(json!({"summary": "ищу", "calls": [{"tool": "search_cymatics", "query": "kick", "category": "Kick"}]}));
            }
            assert_eq!(ctx["feedback"][0]["tool"], "search_cymatics", "результат поиска вернулся модели");
            Ok(json!({"summary": "ритм готов", "calls": [
                {"tool": "write_drum_pattern", "track": 0, "bar": 1, "bars": 1, "hits": [{"piece": "kick", "step": 0}, {"piece": "kick", "step": 8}]},
                {"tool": "done"}]}))
        }).unwrap();
        assert_eq!(rounds.get(), 2);
        assert_eq!(got.text, "ритм готов");
        assert!(got.details.contains("✓ write_drum_pattern"));
        assert_eq!(got.piece["patterns"].as_array().unwrap().len(), 1);
    }
}
