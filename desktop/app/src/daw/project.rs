
use serde_json::{Value, json};

use super::model::{beats_per_bar, clip_beats, pattern, sample, txt};

pub const STEP: f64 = 0.25;

pub fn arr<'a>(v: &'a mut Value, key: &str) -> &'a mut Vec<Value> {
    if !v[key].is_array() {
        v[key] = json!([]);
    }
    v[key].as_array_mut().unwrap()
}

pub fn pattern_mut(p: &mut Value, id: i64) -> Option<&mut Value> {
    p["patterns"]
        .as_array_mut()?
        .iter_mut()
        .find(|x| x["id"].as_i64() == Some(id))
}

pub fn new_pattern_id(p: &Value) -> i64 {
    p["patterns"]
        .as_array()
        .map(|a| a.iter().filter_map(|x| x["id"].as_i64()).max().unwrap_or(0))
        .unwrap_or(0)
        + 1
}

pub fn n_inserts(p: &Value) -> usize {
    p["mixer"]["inserts"]
        .as_array()
        .map(|a| a.len())
        .unwrap_or(0)
}

pub fn ensure(p: &mut Value) {
    if !p["mixer"].is_object() {
        p["mixer"] = json!({});
    }
    if !p["mixer"]["master"].is_object() {
        p["mixer"]["master"] = json!({ "vol": 0.8, "fx": [] });
    }
    arr(&mut p["mixer"], "inserts");
    if !p["playlist"].is_object() {
        p["playlist"] = json!({});
    }
    arr(&mut p["playlist"], "tracks");
    if !p["rack"].is_object() {
        p["rack"] = json!({});
    }
    arr(p, "clips");
    arr(p, "tracks");
    if arr(p, "patterns").is_empty() {
        let b = beats_per_bar(p);
        let _ = b;
        arr(p, "patterns").push(json!({ "id": 1, "name": "Паттерн 1", "beats": 0, "notes": [] }));
    }
}

pub fn pattern_beats(p: &Value, id: i64) -> f64 {
    super::model::pattern_len(p, id)
}

pub fn step_pitch(t: &Value) -> i64 {
    t["root"]
        .as_i64()
        .unwrap_or(if txt(&t["instrument"]) == "ударные" {
            36
        } else {
            60
        })
}

pub fn is_steps(p: &Value, id: i64, ch: usize) -> bool {
    let Some(pt) = pattern(p, id) else {
        return true;
    };
    let notes: Vec<&Value> = pt["notes"]
        .as_array()
        .map(|ns| {
            ns.iter()
                .filter(|n| n["track"].as_u64() == Some(ch as u64))
                .collect()
        })
        .unwrap_or_default();
    let Some(first) = notes.first() else {
        return true;
    };
    let pitch = first["pitch"].as_i64();
    notes.iter().all(|n| {
        let s = n["start"].as_f64().unwrap_or(0.0) / STEP;
        (s - s.round()).abs() < 1e-6
            && n["dur"].as_f64().unwrap_or(0.0) <= STEP + 1e-6
            && n["pitch"].as_i64() == pitch
    })
}

pub fn steps(p: &Value, id: i64, ch: usize, count: usize) -> Vec<bool> {
    let mut v = vec![false; count];
    if let Some(pt) = pattern(p, id) {
        for n in pt["notes"].as_array().into_iter().flatten() {
            if n["track"].as_u64() == Some(ch as u64) && n["mute"].as_bool() != Some(true) {
                let k = (n["start"].as_f64().unwrap_or(-1.0) / STEP).round();
                if k >= 0.0 && (k as usize) < count {
                    v[k as usize] = true;
                }
            }
        }
    }
    v
}

pub fn set_step(p: &mut Value, id: i64, ch: usize, k: usize, on: bool) -> bool {
    let pitch = p["tracks"].get(ch).map(step_pitch).unwrap_or(60);
    let Some(pt) = pattern_mut(p, id) else {
        return false;
    };
    let notes = arr(pt, "notes");
    let at = k as f64 * STEP;
    let hit = notes.iter().position(|n| {
        n["track"].as_u64() == Some(ch as u64)
            && (n["start"].as_f64().unwrap_or(-1.0) - at).abs() < 1e-6
    });
    match (hit, on) {
        (Some(_), true) | (None, false) => false,
        (Some(i), false) => {
            notes.remove(i);
            true
        }
        (None, true) => {
            notes
                .push(json!({ "track": ch, "pitch": pitch, "start": at, "dur": STEP, "vel": 100 }));
            true
        }
    }
}

pub fn add_channel(p: &mut Value, name: &str, instrument: &str, sample_path: &str) -> usize {
    let mut t = json!({ "name": name, "instrument": instrument, "volume": 0.78, "pan": 0.0, "insert": 0, "notes": [] });
    if instrument == "сэмплер" {
        t["sample"] = json!(sample_path);
        t["root"] = json!(60);
        let short = sample(sample_path)
            .map(|s| s.l.len() < s.sr as usize)
            .unwrap_or(true);
        t["sampler"] = json!({ "fixed": short });
    }
    let v = arr(p, "tracks");
    v.push(t);
    v.len() - 1
}

pub fn delete_channel(p: &mut Value, ch: usize) {
    if ch >= arr(p, "tracks").len() {
        return;
    }
    arr(p, "tracks").remove(ch);
    for pt in arr(p, "patterns").iter_mut() {
        let notes = arr(pt, "notes");
        notes.retain(|n| n["track"].as_u64() != Some(ch as u64));
        for n in notes.iter_mut() {
            if let Some(t) = n["track"].as_u64().filter(|t| *t as usize > ch) {
                n["track"] = json!(t - 1);
            }
        }
    }
    remap_channel_automation(p, |i| {
        if i == ch {
            None
        } else {
            Some(i - usize::from(i > ch))
        }
    });
}

pub fn swap_channels(p: &mut Value, a: usize, b: usize) {
    let n = arr(p, "tracks").len();
    if a >= n || b >= n || a == b {
        return;
    }
    arr(p, "tracks").swap(a, b);
    for pt in arr(p, "patterns").iter_mut() {
        for note in arr(pt, "notes").iter_mut() {
            match note["track"].as_u64().map(|x| x as usize) {
                Some(x) if x == a => note["track"] = json!(b),
                Some(x) if x == b => note["track"] = json!(a),
                _ => {}
            }
        }
    }
    remap_channel_automation(p, |i| {
        Some(if i == a {
            b
        } else if i == b {
            a
        } else {
            i
        })
    });
}

fn remap_channel_automation(p: &mut Value, remap: impl Fn(usize) -> Option<usize>) {
    arr(p, "clips").retain_mut(|clip| {
        let Some(target) = clip["auto"]["target"].as_str() else {
            return true;
        };
        let Some((kind, rest)) = target.split_once(':') else {
            return true;
        };
        if !matches!(kind, "ch" | "ely") {
            return true;
        }
        let Some((channel, control)) = rest.split_once(':') else {
            return true;
        };
        let Ok(channel) = channel.parse::<usize>() else {
            return true;
        };
        let Some(index) = remap(channel) else {
            return false;
        };
        if index != channel {
            clip["auto"]["target"] = json!(format!("{kind}:{index}:{control}"));
        }
        true
    });
}

pub fn clone_channel(p: &mut Value, ch: usize) -> Option<usize> {
    let mut t = p["tracks"].get(ch)?.clone();
    t["name"] = json!(format!("{} 2", txt(&t["name"])));
    t["notes"] = json!([]);
    arr(p, "tracks").push(t);
    let last = arr(p, "tracks").len() - 1;
    let mut i = last;
    while i > ch + 1 {
        swap_channels(p, i, i - 1);
        i -= 1;
    }
    Some(ch + 1)
}

pub fn route_free(p: &mut Value, ch: usize) -> usize {
    let name = txt(&p["tracks"][ch]["name"]);
    let ins = arr(&mut p["mixer"], "inserts");
    ins.push(json!({ "name": name, "vol": 0.8, "pan": 0.0, "fx": [] }));
    let k = ins.len();
    p["tracks"][ch]["insert"] = json!(k);
    k
}

pub fn add_insert(p: &mut Value) -> usize {
    let ins = arr(&mut p["mixer"], "inserts");
    ins.push(
        json!({ "name": format!("Вставка {}", ins.len() + 1), "vol": 0.8, "pan": 0.0, "fx": [] }),
    );
    ins.len()
}

pub fn delete_insert(p: &mut Value, k: usize) {
    let n = n_inserts(p);
    if k == 0 || k > n {
        return;
    }
    arr(&mut p["mixer"], "inserts").remove(k - 1);
    for t in arr(p, "tracks").iter_mut() {
        let i = t["insert"].as_u64().unwrap_or(0) as usize;
        if i == k {
            t["insert"] = json!(0);
        } else if i > k {
            t["insert"] = json!(i - 1);
        }
    }
    for x in arr(&mut p["mixer"], "inserts").iter_mut() {
        let sends = arr(x, "sends");
        sends.retain(|s| s["to"].as_u64() != Some(k as u64));
        for s in sends.iter_mut() {
            if let Some(t) = s["to"].as_u64().filter(|t| *t as usize > k) {
                s["to"] = json!(t - 1);
            }
        }
    }
}

pub fn insert_mut(p: &mut Value, k: usize) -> Option<&mut Value> {
    if k == 0 {
        Some(&mut p["mixer"]["master"])
    } else {
        p["mixer"]["inserts"].as_array_mut()?.get_mut(k - 1)
    }
}

pub fn insert(p: &Value, k: usize) -> &Value {
    if k == 0 {
        &p["mixer"]["master"]
    } else {
        &p["mixer"]["inserts"][k - 1]
    }
}

pub fn set_send(p: &mut Value, a: usize, b: usize, level: Option<f64>) {
    if a == 0 || b == 0 || a == b {
        return;
    }
    let Some(x) = insert_mut(p, a) else { return };
    let sends = arr(x, "sends");
    let keep_pre = sends
        .iter()
        .find(|s| s["to"].as_u64() == Some(b as u64))
        .and_then(|s| s["pre"].as_bool());
    sends.retain(|s| s["to"].as_u64() != Some(b as u64));
    if let Some(l) = level {
        sends.push(json!({ "to": b, "level": l.clamp(0.0, 1.0) }));
        if let Some(pre) = keep_pre
            && let Some(last) = sends.last_mut()
        {
            last["pre"] = json!(pre);
        }
    }
}

pub fn toggle_send_pre(p: &mut Value, a: usize, b: usize) -> Option<bool> {
    let x = insert_mut(p, a)?;
    let s = x["sends"]
        .as_array_mut()?
        .iter_mut()
        .find(|s| s["to"].as_u64() == Some(b as u64))?;
    let pre = s["pre"].as_bool() != Some(true);
    s["pre"] = json!(pre);
    Some(pre)
}

pub fn send_pre(p: &Value, a: usize, b: usize) -> bool {
    insert(p, a)["sends"]
        .as_array()
        .and_then(|v| v.iter().find(|s| s["to"].as_u64() == Some(b as u64)))
        .is_some_and(|s| s["pre"].as_bool() == Some(true))
}

pub fn route_to_group(p: &mut Value, from: usize, group: usize) {
    if from == 0 || group == 0 || from == group {
        return;
    }
    if let Some(x) = insert_mut(p, from) {
        x["master"] = json!(false);
    }
    set_send(p, from, group, Some(1.0));
}

pub fn send_level(p: &Value, a: usize, b: usize) -> Option<f64> {
    insert(p, a)["sends"]
        .as_array()?
        .iter()
        .find(|s| s["to"].as_u64() == Some(b as u64))
        .map(|s| s["level"].as_f64().unwrap_or(1.0))
}

pub fn add_pattern(p: &mut Value, clone_of: Option<i64>) -> i64 {
    let id = new_pattern_id(p);
    let mut pt = json!({ "id": id, "name": format!("Паттерн {id}"), "beats": 0, "notes": [] });
    if let Some(src) = clone_of.and_then(|s| pattern(p, s)).cloned() {
        pt["notes"] = src["notes"].clone();
        pt["beats"] = src["beats"].clone();
        pt["color"] = src["color"].clone();
        pt["name"] = json!(format!("{} ({id})", txt(&src["name"])));
    }
    arr(p, "patterns").push(pt);
    id
}

pub fn delete_pattern(p: &mut Value, id: i64) {
    arr(p, "patterns").retain(|x| x["id"].as_i64() != Some(id));
    arr(p, "clips").retain(|c| c["pattern"].as_i64() != Some(id));
}

pub fn make_unique(p: &mut Value, clip: usize) -> Option<i64> {
    let pid = p["clips"].get(clip)?["pattern"].as_i64()?;
    let id = add_pattern(p, Some(pid));
    p["clips"][clip]["pattern"] = json!(id);
    Some(id)
}

pub fn split_by_channel(p: &mut Value, clip: usize) -> usize {
    let Some(c) = p["clips"].get(clip).cloned() else {
        return 0;
    };
    let Some(pid) = c["pattern"].as_i64() else {
        return 0;
    };
    let Some(src) = pattern(p, pid).cloned() else {
        return 0;
    };
    let mut chans: Vec<u64> = src["notes"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|n| n["track"].as_u64())
        .collect();
    chans.sort();
    chans.dedup();
    if chans.len() < 2 {
        return 0;
    }
    let lane0 = c["lane"].as_u64().unwrap_or(0);
    let mut made = 0;
    for (k, ch) in chans.iter().enumerate() {
        let id = new_pattern_id(p);
        let name = format!(
            "{} — {}",
            txt(&src["name"]),
            txt(&p["tracks"][*ch as usize]["name"])
        );
        let notes: Vec<Value> = src["notes"]
            .as_array()
            .into_iter()
            .flatten()
            .filter(|n| n["track"].as_u64() == Some(*ch))
            .cloned()
            .collect();
        arr(p, "patterns").push(json!({ "id": id, "name": name, "beats": src["beats"], "color": src["color"], "notes": notes }));
        let mut nc = c.clone();
        nc["pattern"] = json!(id);
        nc["lane"] = json!(lane0 + k as u64);
        arr(p, "clips").push(nc);
        made += 1;
    }
    arr(p, "clips").remove(clip);
    made
}

pub fn slice_clip(p: &mut Value, clip: usize, at: f64) -> bool {
    let Some(c) = p["clips"].get(clip).cloned() else {
        return false;
    };
    let start = c["start"].as_f64().unwrap_or(0.0);
    let len = clip_beats(p, &c);
    if at <= start + 1e-6 || at >= start + len - 1e-6 {
        return false;
    }
    let off = c["offset"].as_f64().unwrap_or(0.0);
    let mut right = c.clone();
    right["start"] = json!(at);
    right["offset"] = json!(off + (at - start));
    right["beats"] = json!(start + len - at);
    p["clips"][clip]["beats"] = json!(at - start);
    arr(p, "clips").push(right);
    true
}

pub fn clip_at(p: &Value, beat: f64, lane: i64) -> Option<usize> {
    p["clips"]
        .as_array()?
        .iter()
        .enumerate()
        .rev()
        .find(|(_, c)| {
            let s = c["start"].as_f64().unwrap_or(0.0);
            c["lane"].as_i64().unwrap_or(0) == lane && beat >= s && beat < s + clip_beats(p, c)
        })
        .map(|(i, _)| i)
}

pub fn chan_notes(p: &Value, id: i64, ch: usize) -> Vec<usize> {
    pattern(p, id)
        .and_then(|pt| pt["notes"].as_array())
        .map(|ns| {
            ns.iter()
                .enumerate()
                .filter(|(_, n)| n["track"].as_u64() == Some(ch as u64))
                .map(|(i, _)| i)
                .collect()
        })
        .unwrap_or_default()
}

pub fn paste_notes(p: &mut Value, pid: i64, ch: usize, at: f64, notes: &[Value]) -> Vec<usize> {
    let Some(first) = notes
        .iter()
        .filter_map(|n| n["start"].as_f64())
        .reduce(f64::min)
    else {
        return Vec::new();
    };
    if p["tracks"].get(ch).is_none() {
        return Vec::new();
    }
    let Some(pt) = pattern_mut(p, pid) else {
        return Vec::new();
    };
    let dest = arr(pt, "notes");
    let from = dest.len();
    for note in notes {
        let Some(start) = note["start"].as_f64() else {
            continue;
        };
        let start = at.max(0.0) + start - first;
        let mut note = note.clone();
        note["start"] = json!(start);
        note["track"] = json!(ch);
        dest.push(note);
    }
    (from..dest.len()).collect()
}

pub fn note_at(p: &Value, id: i64, ch: usize, beat: f64, pitch: i64) -> Option<usize> {
    let pt = pattern(p, id)?;
    let ns = pt["notes"].as_array()?;
    chan_notes(p, id, ch).into_iter().rev().find(|&i| {
        let n = &ns[i];
        let s = n["start"].as_f64().unwrap_or(0.0);
        n["pitch"].as_i64() == Some(pitch)
            && beat >= s
            && beat < s + n["dur"].as_f64().unwrap_or(0.25).max(0.0625)
    })
}

pub fn note_edge_at(
    p: &Value,
    id: i64,
    ch: usize,
    beat: f64,
    pitch: i64,
    edge: f64,
) -> Option<usize> {
    let notes = pattern(p, id)?["notes"].as_array()?;
    let body = note_at(p, id, ch, beat, pitch);
    chan_notes(p, id, ch).into_iter().rev().find(|&i| {
        let note = &notes[i];
        let dur = note["dur"].as_f64().unwrap_or(0.25);
        let end = note["start"].as_f64().unwrap_or(0.0) + dur;
        note["pitch"].as_i64() == Some(pitch)
            && body.is_none_or(|j| j == i)
            && beat >= end - edge.min(dur * 0.4)
            && beat <= end + edge / 3.0
    })
}

pub fn snap(x: f64, grid: f64) -> f64 {
    if grid <= 0.0 {
        x
    } else {
        (x / grid).round() * grid
    }
}

pub fn snap_floor(x: f64, grid: f64) -> f64 {
    if grid <= 0.0 {
        x
    } else {
        (x / grid).floor() * grid
    }
}

pub fn group_shift(origin: &[(f64, i64)], db: f64, dl: i64) -> (f64, i64) {
    if origin.is_empty() {
        return (db, dl);
    }
    let earliest = origin
        .iter()
        .map(|o| o.0)
        .fold(f64::INFINITY, f64::min)
        .max(0.0);
    let top = origin.iter().map(|o| o.1).min().unwrap_or(0).max(0);
    (db.max(-earliest), dl.max(-top))
}

pub const GRID_MIN_PX: f64 = 12.0;

pub fn grid_step(ppb: f64, bpb: f64) -> f64 {
    let bpb = if bpb > 0.0 { bpb } else { 4.0 };
    for s in [0.0625, 0.125, 0.25, 0.5, 1.0] {
        if s * ppb >= GRID_MIN_PX {
            return s;
        }
    }
    for k in [1.0, 4.0, 16.0] {
        if bpb * k * ppb >= GRID_MIN_PX {
            return bpb * k;
        }
    }
    bpb * 64.0
}

pub fn library() -> Vec<String> {
    fn walk(dir: &std::path::Path, root: &std::path::Path, hide: bool, out: &mut Vec<String>) {
        let Ok(rd) = std::fs::read_dir(dir) else {
            return;
        };
        let mut items: Vec<_> = rd.flatten().collect();
        items.sort_by_key(|e| e.file_name());
        for e in items {
            let Ok(kind) = e.file_type() else { continue };
            let p = e.path();
            if kind.is_dir() {
                let name = p.file_name().and_then(|n| n.to_str()).unwrap_or("");
                if p.parent() == Some(root)
                    && (hide && super::shelf::factory_name(name)
                        || super::shelf::service_name(name))
                {
                    continue;
                }
                walk(&p, root, hide, out);
            } else if kind.is_file()
                && p.extension().is_some_and(|x| x.eq_ignore_ascii_case("wav"))
                && let Ok(rel) = p.strip_prefix(root)
            {
                out.push(rel.to_string_lossy().into_owned());
            }
        }
    }
    let root = super::model::samples_root();
    let hide = super::shelf::real_packs(&root);
    let mut out = Vec::new();
    walk(&root, &root, hide, &mut out);
    out
}

pub type Box4 = (f32, f32, f32, f32);

pub fn preview_notes(p: &Value, pid: i64, offset: f64, len: f64, only: Option<usize>) -> Vec<Box4> {
    let Some(pt) = pattern(p, pid) else {
        return Vec::new();
    };
    let notes: Vec<&Value> = pt["notes"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|n| only.is_none_or(|c| n["track"].as_u64() == Some(c as u64)))
        .collect();
    if notes.is_empty() || len <= 0.0 {
        return Vec::new();
    }
    let (lo, hi) = notes
        .iter()
        .filter_map(|n| n["pitch"].as_i64())
        .fold((127, 0), |(a, b), x| (a.min(x), b.max(x)));
    let span = (hi - lo).max(8) as f64;
    let rows = span + 1.0;
    let mut out = Vec::new();
    for n in notes.iter().take(800) {
        let st = n["start"].as_f64().unwrap_or(0.0) - offset;
        let du = n["dur"].as_f64().unwrap_or(0.25);
        if st + du <= 0.0 || st >= len {
            continue;
        }
        let x0 = st.max(0.0) / len;
        let x1 = (st + du).min(len) / len;
        let y = 1.0 - ((n["pitch"].as_i64().unwrap_or(60) - lo) as f64 + 1.0) / rows;
        out.push((
            x0 as f32,
            (x1 - x0).max(0.004) as f32,
            y as f32,
            (1.0 / rows).max(0.04) as f32,
        ));
    }
    out
}

pub fn preview_wave(path: &str, offset_secs: f64, len_secs: f64) -> Vec<Box4> {
    use super::file_cache::Previews;
    type Waves = Previews<(u64, u64), Vec<Box4>>;
    thread_local! {
        static WAVES: std::cell::RefCell<Waves> = std::cell::RefCell::new(Waves::new());
    }
    let range = (offset_secs.to_bits(), len_secs.to_bits());
    WAVES.with_borrow_mut(|cache| {
        cache
            .get(super::model::samples_root().join(path), range, || {
                let s = sample(path)?;
                Some(wave_boxes(&s, offset_secs, len_secs))
            })
            .unwrap_or_default()
    })
}

fn wave_boxes(s: &super::model::Sample, offset_secs: f64, len_secs: f64) -> Vec<Box4> {
    let a = (offset_secs.max(0.0) * s.sr as f64) as usize;
    let b = (((offset_secs + len_secs) * s.sr as f64) as usize).min(s.l.len());
    if b <= a {
        return Vec::new();
    }
    let cols = 160;
    let fill = ((b - a) as f64 / (len_secs * s.sr as f64)).min(1.0) as f32;
    (0..cols)
        .map(|c| {
            let i0 = a + (b - a) * c / cols;
            let i1 = (a + (b - a) * (c + 1) / cols).max(i0 + 1).min(b);
            let pk = s.l[i0..i1]
                .iter()
                .chain(s.r[i0..i1].iter())
                .fold(0.0f32, |m, x| m.max(x.abs()))
                .clamp(0.02, 1.0);
            (
                c as f32 / cols as f32 * fill,
                fill / cols as f32,
                0.5 - pk / 2.0,
                pk,
            )
        })
        .collect()
}

pub fn preview_wave_hd(path: &str) -> (Vec<Box4>, Vec<Box4>) {
    let Some(s) = sample(path) else {
        return Default::default();
    };
    let n = s.l.len();
    if n == 0 {
        return Default::default();
    }
    let cols = 600usize.min(n);
    let (mut peaks, mut rms) = (Vec::with_capacity(cols), Vec::with_capacity(cols));
    for c in 0..cols {
        let (i0, i1) = (
            n * c / cols,
            (n * (c + 1) / cols).max(n * c / cols + 1).min(n),
        );
        let (mut hi, mut lo, mut e) = (0.0f32, 0.0f32, 0.0f64);
        for i in i0..i1 {
            let m = (s.l[i] + s.r[i]) * 0.5;
            hi = hi.max(m);
            lo = lo.min(m);
            e += f64::from(m * m);
        }
        let r = ((e / (i1 - i0) as f64).sqrt() as f32).min(1.0);
        let (hi, lo) = (
            hi.clamp(0.0, 1.0).max(0.004),
            lo.clamp(-1.0, 0.0).min(-0.004),
        );
        let x = c as f32 / cols as f32;
        let w = 1.0 / cols as f32;
        peaks.push((x, w, 0.5 - hi / 2.0, (hi - lo) / 2.0));
        rms.push((x, w, 0.5 - r / 2.0, r));
    }
    (peaks, rms)
}

pub fn thin_marks(marks: &[f32], gap: f32) -> Vec<f32> {
    let mut out: Vec<f32> = Vec::new();
    for &m in marks {
        if out.last().is_none_or(|l| m - l >= gap) {
            out.push(m);
        }
    }
    out
}

pub fn preview_auto(c: &Value, len: f64) -> Vec<Box4> {
    let pts = super::model::automation_points(c);
    if pts.is_empty() || len <= 0.0 {
        return Vec::new();
    }
    let off = c["offset"].as_f64().unwrap_or(0.0).max(0.0);
    let mut out = Vec::new();
    for k in 0..120 {
        let t = off + len * k as f64 / 120.0;
        let v = super::model::automation_value(&pts, t).unwrap_or_default();
        out.push((k as f32 / 120.0, 1.0 / 120.0, 0.92 - v * 0.84, 0.06));
    }
    out
}

pub fn fit_clips(p: &Value, sel: &[usize]) -> Option<(f64, f64)> {
    let cs = p["clips"].as_array()?;
    let pick: Vec<&Value> = if sel.is_empty() {
        cs.iter().collect()
    } else {
        sel.iter().filter_map(|&i| cs.get(i)).collect()
    };
    span(pick.iter().map(|c| {
        let s = c["start"].as_f64().unwrap_or(0.0);
        (s, s + clip_beats(p, c))
    }))
}

pub fn fit_notes(p: &Value, pid: i64, ch: usize, sel: &[usize]) -> (f64, f64) {
    let notes = pattern(p, pid).and_then(|pt| pt["notes"].as_array());
    let idx = if sel.is_empty() {
        chan_notes(p, pid, ch)
    } else {
        sel.to_vec()
    };
    let got = notes.and_then(|ns| {
        span(idx.iter().filter_map(|&i| ns.get(i)).map(|n| {
            let s = n["start"].as_f64().unwrap_or(0.0);
            (s, s + n["dur"].as_f64().unwrap_or(0.25).max(0.01))
        }))
    });
    got.unwrap_or((0.0, pattern_beats(p, pid).max(1.0)))
}

fn at_bar(p: &Value, beat: f64) -> String {
    let bpb = beats_per_bar(p).max(1.0);
    let bar = (beat / bpb).floor();
    let inside = beat - bar * bpb;
    let b = inside.floor();
    let frac = inside - b;
    if frac.abs() < 1e-6 {
        format!("такт {}.{}", bar as i64 + 1, b as i64 + 1)
    } else {
        format!(
            "такт {}.{} +{:.0}%",
            bar as i64 + 1,
            b as i64 + 1,
            frac * 100.0
        )
    }
}

fn len_text(p: &Value, beats: f64) -> String {
    let bpb = beats_per_bar(p).max(1.0);
    let bars = beats / bpb;
    let n = |x: f64| {
        let t = format!("{x:.2}");
        t.trim_end_matches('0')
            .trim_end_matches('.')
            .replace('.', ",")
    };
    if (bars - bars.round()).abs() < 1e-6 && bars >= 1.0 {
        format!("{} {}", n(bars), plural(bars, "такт", "такта", "тактов"))
    } else if beats >= 1.0 {
        format!("{} {}", n(beats), plural(beats, "доля", "доли", "долей"))
    } else {
        format!("1/{:.0} доли", (1.0 / beats.max(1e-3)).round())
    }
}

fn plural(x: f64, one: &'static str, few: &'static str, many: &'static str) -> &'static str {
    if x.fract().abs() > 1e-6 {
        return few;
    }
    let n = x.abs() as i64;
    match (n % 10, n % 100) {
        (1, k) if k != 11 => one,
        (2..=4, k) if !(12..=14).contains(&k) => few,
        _ => many,
    }
}

pub fn clip_info(p: &Value, c: usize) -> Option<String> {
    let clip = p["clips"].get(c)?;
    let start = clip["start"].as_f64().unwrap_or(0.0);
    let len = clip_beats(p, clip);
    let mut parts = Vec::new();
    if let Some(pid) = clip["pattern"].as_i64() {
        let name = pattern(p, pid)
            .and_then(|pt| pt["name"].as_str())
            .filter(|s| !s.is_empty())
            .map(str::to_string)
            .unwrap_or_else(|| format!("Паттерн {pid}"));
        parts.push(name);
    } else if clip.get("auto").is_some() {
        parts.push(
            format!("Автоматизация {}", clip["name"].as_str().unwrap_or(""))
                .trim()
                .to_string(),
        );
    } else {
        parts.push(
            clip["name"]
                .as_str()
                .filter(|s| !s.is_empty())
                .unwrap_or("Аудио")
                .to_string(),
        );
        let gain = clip["gain"].as_f64().unwrap_or(1.0);
        let db = if gain > 1e-6 {
            20.0 * gain.log10()
        } else {
            f64::NEG_INFINITY
        };
        parts.push(if db.is_finite() {
            format!("{db:+.1} дБ").replace('.', ",").replace('-', "−")
        } else {
            "тишина".into()
        });
        let pitch = clip["pitch"].as_f64().unwrap_or(0.0);
        if pitch.abs() > 1e-3 {
            parts.push(format!("{pitch:+.0} пт").replace('-', "−"));
        }
        let speed = clip["speed"].as_f64().unwrap_or(1.0);
        if (speed - 1.0).abs() > 1e-3 {
            parts.push(format!("скорость ×{speed:.2}").replace('.', ","));
        }
    }
    if clip["mute"].as_bool() == Some(true) {
        parts.push("заглушён".into());
    }
    parts.push(format!("{} · {}", at_bar(p, start), len_text(p, len)));
    Some(parts.join(" · "))
}

pub fn note_info(p: &Value, pid: i64, n: usize) -> Option<String> {
    let note = pattern(p, pid)?["notes"].get(n)?;
    let pitch = note["pitch"].as_i64().unwrap_or(60);
    const NAMES: [&str; 12] = [
        "C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B",
    ];
    let name = format!(
        "{}{}",
        NAMES[pitch.rem_euclid(12) as usize],
        pitch.div_euclid(12) - 1
    );
    let vel = note["vel"].as_i64().unwrap_or(100);
    let dur = note["dur"].as_f64().unwrap_or(0.25);
    let start = note["start"].as_f64().unwrap_or(0.0);
    Some(format!(
        "{name} · сила {vel} · {} · {}",
        len_text(p, dur),
        at_bar(p, start)
    ))
}

pub const LANES: [(&str, &str); 6] = [
    ("vel", "Сила"),
    ("pan", "Панорама"),
    ("fine", "Тонкая высота"),
    ("cut", "Срез"),
    ("res", "Резонанс"),
    ("slide", "Слайд"),
];

pub fn lane_bi(lane: usize) -> bool {
    matches!(lane, 1..=4)
}

pub fn lane_value(n: &Value, lane: usize) -> f32 {
    let f = |k: &str, d: f64| n[k].as_f64().unwrap_or(d);
    (match lane {
        0 => f("vel", 100.0) / 127.0,
        1 => (f("pan", 0.0) + 1.0) / 2.0,
        2 => (f("fine", 0.0) + 100.0) / 200.0,
        3 => f("cut", 0.5),
        4 => f("res", 0.5),
        _ => {
            if n["slide"].as_bool() == Some(true) {
                1.0
            } else {
                0.0
            }
        }
    })
    .clamp(0.0, 1.0) as f32
}

pub fn set_lane(n: &mut Value, lane: usize, v: f64) {
    let v = v.clamp(0.0, 1.0);
    let Some(o) = n.as_object_mut() else { return };
    let mut put = |k: &str, x: Option<Value>| match x {
        Some(x) => {
            o.insert(k.into(), x);
        }
        None => {
            o.remove(k);
        }
    };
    match lane {
        0 => put("vel", Some(json!((v * 127.0).round().max(1.0)))),
        1 => {
            let x = v * 2.0 - 1.0;
            put(
                "pan",
                (x.abs() >= 0.04).then(|| json!((x * 100.0).round() / 100.0)),
            );
        }
        2 => {
            let x = (v * 200.0 - 100.0).round();
            put("fine", (x.abs() >= 3.0).then(|| json!(x)));
        }
        3 => put(
            "cut",
            ((v - 0.5).abs() >= 0.02).then(|| json!((v * 100.0).round() / 100.0)),
        ),
        4 => put(
            "res",
            ((v - 0.5).abs() >= 0.02).then(|| json!((v * 100.0).round() / 100.0)),
        ),
        _ => put("slide", (v > 0.5).then_some(Value::Bool(true))),
    }
}

pub fn reset_lane(n: &mut Value, lane: usize) {
    if lane > 0
        && let Some(o) = n.as_object_mut()
    {
        o.remove(LANES[lane.min(LANES.len() - 1)].0);
    }
}

pub fn hears(track: &Value, lane: usize) -> bool {
    if lane == 0 {
        return true;
    }
    match track["instrument"].as_str().unwrap_or("") {
        "сэмплер" => lane != 5,
        "синт" => true,
        "элизиум" => !super::forge::own::is_own(track["ely"]["id"].as_str().unwrap_or("")),
        "vst" | "запись" => false,
        _ => matches!(lane, 1 | 2),
    }
}

pub fn clips_of(
    p: &Value,
    pattern: Option<i64>,
    path: Option<&str>,
    auto: Option<usize>,
) -> Vec<usize> {
    let Some(cs) = p["clips"].as_array() else {
        return Vec::new();
    };
    let target = auto
        .and_then(|i| cs.get(i))
        .map(|c| c["auto"]["target"].clone())
        .filter(|t| !t.is_null());
    cs.iter()
        .enumerate()
        .filter(|(_, c)| {
            pattern.is_some_and(|id| c["pattern"].as_i64() == Some(id))
                || path.is_some_and(|f| !f.is_empty() && c["path"].as_str() == Some(f))
                || target.as_ref().is_some_and(|t| c["auto"]["target"] == *t)
        })
        .map(|(i, _)| i)
        .collect()
}

pub fn toggle_sel(sel: &mut Vec<usize>, c: usize) {
    match sel.iter().position(|&i| i == c) {
        Some(k) => {
            sel.remove(k);
        }
        None => sel.push(c),
    }
}

fn span(it: impl Iterator<Item = (f64, f64)>) -> Option<(f64, f64)> {
    it.fold(None, |acc: Option<(f64, f64)>, (a, b)| {
        Some(acc.map_or((a, b), |(x, y)| (x.min(a), y.max(b))))
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn note_property_lanes_round_trip() {
        let mut n = json!({"pitch": 60, "start": 0.0, "dur": 1.0, "vel": 100});
        assert!((lane_value(&n, 1) - 0.5).abs() < 1e-6 && lane_value(&n, 5) == 0.0);
        set_lane(&mut n, 1, 0.0);
        set_lane(&mut n, 2, 0.75);
        set_lane(&mut n, 5, 1.0);
        assert_eq!(
            (n["pan"].as_f64(), n["fine"].as_f64(), n["slide"].as_bool()),
            (Some(-1.0), Some(50.0), Some(true))
        );
        set_lane(&mut n, 1, 0.51);
        assert!(n.get("pan").is_none(), "у середины поле убирается");
        reset_lane(&mut n, 2);
        reset_lane(&mut n, 0);
        assert!(n.get("fine").is_none() && n["vel"] == 100);
        let t = |inst: &str, id: &str| json!({"instrument": inst, "ely": {"id": id}});
        assert!(hears(&t("элизиум", "razlom"), 3) && !hears(&t("элизиум", "orfey"), 1));
        assert!(hears(&t("сэмплер", ""), 3) && !hears(&t("сэмплер", ""), 5));
        assert!(
            hears(&t("пианино", ""), 1) && !hears(&t("пианино", ""), 3) && !hears(&t("vst", ""), 1)
        );
    }

    #[test]
    fn clips_of_one_source_and_shift_toggle() {
        let p = json!({"clips": [
            {"pattern": 1, "start": 0.0}, {"path": "a.wav", "start": 0.0}, {"pattern": 1, "start": 8.0},
            {"auto": {"target": "ins:2:vol"}, "start": 0.0}, {"path": "b.wav"}, {"auto": {"target": "ins:2:vol"}}, {"auto": {"target": "tempo"}}]});
        assert_eq!(clips_of(&p, Some(1), None, None), [0, 2]);
        assert_eq!(clips_of(&p, None, Some("a.wav"), None), [1]);
        assert_eq!(
            clips_of(&p, None, None, Some(3)),
            [3, 5],
            "та же цель автоматизации"
        );
        assert!(clips_of(&p, None, Some(""), None).is_empty());
        let mut sel = vec![0, 2];
        toggle_sel(&mut sel, 4);
        toggle_sel(&mut sel, 0);
        assert_eq!(sel, [2, 4]);
    }

    #[test]
    fn hover_info_reads_like_a_musician_would() {
        let p = json!({
            "tempo": 120, "meter": [4, 4],
            "patterns": [{"id": 7, "name": "Хук", "beats": 8.0, "notes": [{"track": 0, "pitch": 61, "start": 4.5, "dur": 0.25, "vel": 96}]}],
            "clips": [{"lane": 0, "pattern": 7, "start": 8.0, "beats": 8.0},
                      {"lane": 1, "name": "Вокал", "path": "x.wav", "start": 2.0, "beats": 3.0, "gain": 0.5, "pitch": -2.0, "speed": 1.25, "mute": true}],
        });
        assert_eq!(clip_info(&p, 0).unwrap(), "Хук · такт 3.1 · 2 такта");
        assert_eq!(
            clip_info(&p, 1).unwrap(),
            "Вокал · −6,0 дБ · −2 пт · скорость ×1,25 · заглушён · такт 1.3 · 3 доли"
        );
        assert_eq!(
            note_info(&p, 7, 0).unwrap(),
            "C#4 · сила 96 · 1/4 доли · такт 2.1 +50%"
        );
        assert!(clip_info(&p, 5).is_none());
        assert_eq!(len_text(&p, 20.0), "5 тактов");
        assert_eq!(len_text(&p, 1.5), "1,5 доли");
    }

    #[test]
    fn fitting_takes_the_selection_or_everything() {
        let p = json!({
            "tempo": 120, "meter": [4, 4],
            "patterns": [{"id": 1, "beats": 16.0, "notes": [
                {"track": 0, "pitch": 60, "start": 2.0, "dur": 1.0}, {"track": 1, "pitch": 40, "start": 0.0, "dur": 16.0},
                {"track": 0, "pitch": 62, "start": 9.0, "dur": 0.5}]}],
            "clips": [{"lane": 0, "pattern": 1, "start": 8.0, "beats": 8.0}, {"lane": 1, "pattern": 1, "start": 32.0, "beats": 4.0}],
        });
        assert_eq!(fit_clips(&p, &[]), Some((8.0, 36.0)), "вся песня");
        assert_eq!(fit_clips(&p, &[1]), Some((32.0, 36.0)), "выделенный клип");
        assert_eq!(fit_clips(&json!({"clips": []}), &[]), None);
        assert_eq!(
            fit_notes(&p, 1, 0, &[]),
            (2.0, 9.5),
            "все ноты канала, чужие не в счёт"
        );
        assert_eq!(fit_notes(&p, 1, 0, &[0]), (2.0, 3.0), "выделенная нота");
        assert_eq!(
            fit_notes(&p, 1, 5, &[]),
            (0.0, 16.0),
            "нот нет — весь паттерн"
        );
    }

    #[test]
    fn dense_hit_marks_are_thinned() {
        let marks: Vec<f32> = (0..200).map(|i| i as f32 * 0.002).collect();
        let thin = thin_marks(&marks, 0.012);
        assert!(thin.len() <= 35 && thin.len() >= 30, "{}", thin.len());
        assert!(thin.windows(2).all(|w| w[1] - w[0] >= 0.012 - 1e-6));
    }

    #[test]
    fn a_selection_hits_the_wall_together() {
        let origin = [(4.0, 2), (8.0, 3), (12.0, 5)];
        let (db, dl) = group_shift(&origin, -10.0, -4);
        assert_eq!((db, dl), (-4.0, -2));
        let moved: Vec<(f64, i64)> = origin.iter().map(|&(s, l)| (s + db, l + dl)).collect();
        assert_eq!(moved, vec![(0.0, 0), (4.0, 1), (8.0, 3)]);
        assert_eq!(group_shift(&origin, 3.0, 1), (3.0, 1));
    }

    #[test]
    fn the_grid_step_follows_the_zoom() {
        assert_eq!(grid_step(400.0, 4.0), 0.0625);
        assert_eq!(grid_step(64.0, 4.0), 0.25);
        assert_eq!(grid_step(18.0, 4.0), 1.0);
        assert_eq!(grid_step(5.0, 4.0), 4.0);
        assert_eq!(grid_step(1.0, 4.0), 16.0);
        assert_eq!(grid_step(0.1, 3.0), 192.0);
        for ppb in [0.05, 0.3, 2.0, 11.0, 30.0, 150.0, 900.0] {
            assert!(grid_step(ppb, 4.0) * ppb >= GRID_MIN_PX || grid_step(ppb, 4.0) == 256.0);
        }
    }

    #[test]
    fn changes_to_tracks_keep_automation_with_its_device() {
        let mut project = json!({"tracks": [{}, {}], "clips": [
            {"auto":{"target":"ely:0:sirin:f_cut"}},
            {"auto":{"target":"ch:1:pan"}},
            {"auto":{"target":"ins:1:pan"}}
        ]});
        swap_channels(&mut project, 0, 1);
        assert_eq!(project["clips"][0]["auto"]["target"], "ely:1:sirin:f_cut");
        assert_eq!(project["clips"][1]["auto"]["target"], "ch:0:pan");
        delete_channel(&mut project, 0);
        assert_eq!(project["clips"].as_array().unwrap().len(), 2);
        assert_eq!(project["clips"][0]["auto"]["target"], "ely:0:sirin:f_cut");
        assert_eq!(project["clips"][1]["auto"]["target"], "ins:1:pan");
    }

    fn p() -> Value {
        let mut p = json!({ "tempo": 120, "meter": [4, 4], "tracks": [
            { "name": "Бочка", "instrument": "сэмплер", "root": 60, "insert": 1 },
            { "name": "Бас", "instrument": "бас", "insert": 2 },
            { "name": "Хэт", "instrument": "сэмплер", "insert": 3 }
        ], "mixer": { "inserts": [{ "name": "1" }, { "name": "2", "sends": [{ "to": 3, "level": 0.5 }] }, { "name": "3" }] } });
        ensure(&mut p);
        p
    }

    #[test]
    fn steps_toggle_and_detect() {
        let mut p = p();
        assert!(set_step(&mut p, 1, 0, 4, true));
        assert!(!set_step(&mut p, 1, 0, 4, true), "второй раз — ничего");
        assert!(steps(&p, 1, 0, 16)[4]);
        assert!(is_steps(&p, 1, 0));
        pattern_mut(&mut p, 1).unwrap()["notes"]
            .as_array_mut()
            .unwrap()
            .push(json!({ "track": 1, "pitch": 40, "start": 0, "dur": 2, "vel": 90 }));
        assert!(!is_steps(&p, 1, 1));
    }

    #[test]
    fn delete_channel_shifts_ids() {
        let mut p = p();
        set_step(&mut p, 1, 0, 0, true);
        set_step(&mut p, 1, 2, 2, true);
        delete_channel(&mut p, 1);
        let ns = pattern(&p, 1).unwrap()["notes"].as_array().unwrap().clone();
        assert_eq!(
            ns.iter()
                .map(|n| n["track"].as_u64().unwrap())
                .collect::<Vec<_>>(),
            vec![0, 1]
        );
        assert_eq!(txt(&p["tracks"][1]["name"]), "Хэт");
    }

    #[test]
    fn delete_insert_reroutes() {
        let mut p = p();
        delete_insert(&mut p, 1);
        assert_eq!(
            p["tracks"][0]["insert"],
            json!(0),
            "канал с удалённой вставки — в мастер"
        );
        assert_eq!(p["tracks"][2]["insert"], json!(2));
        assert_eq!(
            p["mixer"]["inserts"][0]["sends"][0]["to"],
            json!(2),
            "посыл перенумерован"
        );
    }

    #[test]
    fn clips_slice_unique_split() {
        let mut p = p();
        set_step(&mut p, 1, 0, 0, true);
        set_step(&mut p, 1, 2, 1, true);
        arr(&mut p, "clips").push(json!({ "pattern": 1, "start": 0, "lane": 0 }));
        assert_eq!(clip_at(&p, 3.0, 0), Some(0));
        assert!(!slice_clip(&mut p, 0, 8.0), "за краем клипа не режем");
        assert!(slice_clip(&mut p, 0, 2.0));
        assert_eq!(p["clips"][1]["offset"], json!(2.0));
        assert_eq!(clip_beats(&p, &p["clips"][0]), 2.0);
        let id = make_unique(&mut p, 1).unwrap();
        assert_ne!(id, 1);
        assert_eq!(split_by_channel(&mut p, 0), 2);
        assert_eq!(p["clips"].as_array().unwrap().len(), 3);
    }

    #[test]
    fn swap_keeps_notes_with_channel() {
        let mut p = p();
        set_step(&mut p, 1, 0, 3, true);
        swap_channels(&mut p, 0, 1);
        assert!(steps(&p, 1, 1, 16)[3]);
        assert_eq!(txt(&p["tracks"][1]["name"]), "Бочка");
    }
}
