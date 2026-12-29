
use super::*;

pub(super) fn key(app: &AppWindow, k: &str, area: i32) {
    if st(|x| x.drag.is_some()) {
        return;
    }
    let tools = ['p', 'b', 'd', 't', 's', 'c', 'e'];
    match k {
        "ctrl+c" | "ctrl+x" | "ctrl+v" | "ctrl+b" if area == 1 => roll_clipboard(app, k),
        "ctrl+c" | "ctrl+x" | "ctrl+v" | "ctrl+b" => clip_clipboard(app, k),
        "ctrl+ins" | "ctrl+del" => range_space(app, k == "ctrl+ins"),
        "ctrl+d" => {
            st(|x| {
                if area == 1 {
                    x.sel_notes.clear()
                } else {
                    x.sel_clips.clear()
                }
            });
            show(app);
        }
        "nudge-left" | "nudge-right" | "nudge-up" | "nudge-down" if area != 1 => {
            nudge_clips(app, k)
        }
        "ctrl+q" | "ctrl+l" | "up" | "down" | "oct-up" | "oct-down" | "left" | "right"
            if area == 1 =>
        {
            transform_notes(app, k);
        }
        "Delete" => {
            if area == 1 {
                let (pid, ch, sel) = st(|x| (x.pat, x.chan, std::mem::take(&mut x.sel_notes)));
                change(app, |q| remove_notes(q, pid, ch, &sel));
            } else {
                let sel = st(|x| std::mem::take(&mut x.sel_clips));
                change(app, |q| {
                    let cs = pj::arr(q, "clips");
                    let mut sel = sel.clone();
                    sel.sort_unstable_by(|a, b| b.cmp(a));
                    for i in sel {
                        if i < cs.len() {
                            cs.remove(i);
                        }
                    }
                });
            }
        }
        "ctrl+a" => {
            let p = piece();
            if area == 1 {
                let (pid, ch) = st(|x| (x.pat, x.chan));
                let all = pj::chan_notes(&p, pid, ch);
                st(|x| x.sel_notes = all);
            } else {
                let n = p["clips"].as_array().map(|a| a.len()).unwrap_or(0);
                st(|x| x.sel_clips = (0..n).collect());
            }
            show(app);
        }
        "ctrl+s" => crate::music::save_forced(app, &client()),
        "ctrl+z" => undo(app, true),
        "ctrl+y" => undo(app, false),
        "fit" => fit_view(app, area),
        "ctrl+l" if area == 1 => roll_tool(app, 0),
        "ctrl+l" => {
            let ch = st(|x| x.chan);
            change(app, |q| {
                pj::route_free(q, ch);
            });
        }
        t if t.chars().count() == 1 && tools.contains(&t.chars().next().unwrap()) => {
            let c = t.chars().next().unwrap();
            st(|x| {
                if area == 1 {
                    if c != 's' {
                        x.roll_tool = c
                    }
                } else {
                    x.pl_tool = c
                }
            });
            show(app);
        }
        _ => {}
    }
}

pub(super) fn nudge_clips(app: &AppWindow, k: &str) {
    let p = piece();
    let sel = st(|x| x.sel_clips.clone());
    if sel.is_empty() {
        return;
    }
    let grid = snap_val(&p, st(|x| x.pl_snap));
    let step = if grid > 0.0 { grid } else { 0.25 };
    let (db, dl) = match k {
        "nudge-left" => (-step, 0),
        "nudge-right" => (step, 0),
        "nudge-up" => (0.0, -1),
        _ => (0.0, 1),
    };
    let origin: Vec<(f64, i64)> = sel
        .iter()
        .map(|&i| {
            (
                p["clips"][i]["start"].as_f64().unwrap_or(0.0),
                p["clips"][i]["lane"].as_i64().unwrap_or(0),
            )
        })
        .collect();
    let (db, dl) = pj::group_shift(&origin, db, dl);
    if db == 0.0 && dl == 0 {
        return;
    }
    change(app, |q| {
        for (k, &i) in sel.iter().enumerate() {
            if q["clips"].get(i).is_some() {
                q["clips"][i]["start"] = json!(origin[k].0 + db);
                q["clips"][i]["lane"] = json!(origin[k].1 + dl);
            }
        }
    });
}

fn roll_result(
    notes: &[Value],
    mine: &[usize],
    ch: usize,
    which: usize,
    grid: f64,
    pid: i64,
    key: &str,
) -> Vec<Value> {
    use crate::daw::roll_tools as rt;
    let picked: Vec<rt::Note> = mine
        .iter()
        .map(|&i| {
            let n = &notes[i];
            (
                n["start"].as_f64().unwrap_or(0.0),
                n["dur"].as_f64().unwrap_or(0.25),
                n["pitch"].as_u64().unwrap_or(60) as u8,
                n["vel"].as_u64().unwrap_or(100) as u8,
                i,
            )
        })
        .collect();
    let step = if grid > 0.0 { grid } else { 0.25 };
    let seed = (picked.len() as u32).wrapping_mul(2_654_435_761) ^ (pid as u32);
    let out = match which {
        0 => rt::legato(picked),
        1 => rt::arpeggiate(picked, 0.25),
        2 => rt::arpeggiate(picked, 0.5),
        3 => rt::strum(picked, 0.0625),
        4 => rt::chop(picked, step),
        5 => rt::glue(picked),
        6 => rt::flip_time(picked),
        7 => rt::flip_pitch(picked),
        8 => rt::humanize(picked, 0.015, 0.08, seed),
        9 => rt::limit_to_key(picked, key),
        10 => rt::scale_velocity(picked, 1.2),
        11 => rt::scale_velocity(picked, 0.8),
        13 => rt::arpeggiate(picked, 1.0 / 3.0),
        14 => rt::chop(picked, 1.0 / 6.0),
        15 => rt::groove(picked, step, 0.5, 0.5),
        16 => rt::groove(picked, 0.25, 0.58, 1.0),
        17 => rt::groove(picked, 0.5, 2.0 / 3.0, 1.0),
        _ => rt::humanize(picked, 0.0, 0.25, seed),
    };
    out.into_iter()
        .map(|(start, dur, pitch, vel, src)| {
            let mut n = notes[src].clone();
            n["track"] = json!(ch);
            n["start"] = json!(start);
            n["dur"] = json!(dur);
            n["pitch"] = json!(pitch);
            n["vel"] = json!(vel);
            n
        })
        .collect()
}

#[test]
fn studio_roll_keeps_expression() {
    let notes = vec![
        json!({"track":1,"pitch":64,"start":0.25,"dur":1.0,"vel":80,"fine":12,"pan":0.6,"mute":true}),
    ];
    let out = roll_result(&notes, &[0], 1, 4, 0.25, 1, "C");
    assert_eq!(out.len(), 4);
    assert!(
        out.iter()
            .all(|n| n["pan"] == 0.6 && n["fine"] == 12 && n["mute"] == true)
    );
}

pub(super) fn roll_tool(app: &AppWindow, which: usize) {
    let p = piece();
    let (pid, ch, sel, grid) = st(|x| (x.pat, x.chan, x.sel_notes.clone(), x.roll_snap));
    let grid = snap_val(&p, grid);
    let key = app.get_music_piece().key.to_string();
    let Some(pt) = pattern(&p, pid) else { return };
    let notes = pt["notes"].as_array().cloned().unwrap_or_default();
    let mine: Vec<usize> = notes
        .iter()
        .enumerate()
        .filter(|(i, n)| {
            n["track"].as_u64() == Some(ch as u64) && (sel.is_empty() || sel.contains(i))
        })
        .map(|(i, _)| i)
        .collect();
    if mine.is_empty() {
        return crate::toast(app, "У канала нет нот в этом паттерне.", false);
    }
    let out = roll_result(&notes, &mine, ch, which, grid, pid, &key);
    let count = out.len();
    let mut new_sel = Vec::new();
    change(app, |q| {
        let Some(pt) = pj::pattern_mut(q, pid) else {
            return;
        };
        let ns = pj::arr(pt, "notes");
        let mut i = 0;
        ns.retain(|_| {
            let keep = mine.binary_search(&i).is_err();
            i += 1;
            keep
        });
        let base = ns.len();
        ns.extend(out);
        new_sel = (base..base + count).collect();
        let end = ns
            .iter()
            .map(|n| n["start"].as_f64().unwrap_or(0.0) + n["dur"].as_f64().unwrap_or(0.0))
            .fold(0.0f64, f64::max);
        let bpb = model::beats_per_bar(q);
        let pt = pj::pattern_mut(q, pid).unwrap();
        let cur = pt["beats"].as_f64().unwrap_or(0.0);
        if cur > 0.0 && end > cur {
            pt["beats"] = json!((end / bpb).ceil() * bpb);
        }
    });
    if !sel.is_empty() {
        st(|x| x.sel_notes = new_sel);
    }
    show(app);
    crate::toast(
        app,
        &format!(
            "{}: нот {count}.",
            ROLL_TOOLS.get(which).unwrap_or(&"Готово")
        ),
        false,
    );
}

pub(super) fn roll_clipboard(app: &AppWindow, key: &str) {
    let (pid, ch, selected, cursor, snap) = st(|x| {
        (
            x.pat,
            x.chan,
            x.sel_notes.clone(),
            x.roll_cursor,
            x.roll_snap,
        )
    });
    let p = piece();
    let notes: Vec<Value> = pj::chan_notes(&p, pid, ch)
        .into_iter()
        .filter(|i| selected.contains(i))
        .map(|i| pattern(&p, pid).unwrap()["notes"][i].clone())
        .collect();
    match key {
        "ctrl+c" | "ctrl+x" if !notes.is_empty() => {
            let count = notes.len();
            st(|x| x.note_clipboard = notes);
            if key == "ctrl+x" {
                st(|x| x.sel_notes.clear());
                change(app, |q| remove_notes(q, pid, ch, &selected));
            }
            crate::toast(app, &format!("Нот в буфере: {count}"), false);
        }
        "ctrl+v" | "ctrl+b" => {
            let (at, phrase) = if key == "ctrl+v" {
                (cursor, st(|x| x.note_clipboard.clone()))
            } else {
                let end = notes
                    .iter()
                    .map(|n| n["start"].as_f64().unwrap_or(0.0) + n["dur"].as_f64().unwrap_or(0.25))
                    .fold(0.0, f64::max);
                let grid = snap_val(&p, snap);
                let at = if grid > 0.0 {
                    ((end / grid) - 1e-9).ceil() * grid
                } else {
                    end
                };
                (at, notes)
            };
            if !phrase.is_empty() {
                change(app, |q| {
                    let indices = pj::paste_notes(q, pid, ch, at, &phrase);
                    if !indices.is_empty() {
                        st(|x| {
                            x.sel_notes = indices;
                            x.roll_cursor = at;
                        });
                    }
                });
            }
        }
        _ => {}
    }
}

pub(super) fn transform_notes(app: &AppWindow, key: &str) {
    let (pid, ch, selected, snap) = st(|x| (x.pat, x.chan, x.sel_notes.clone(), x.roll_snap));
    change(app, |p| {
        let channel = pj::chan_notes(p, pid, ch);
        let indices: Vec<_> = channel
            .iter()
            .copied()
            .filter(|i| {
                selected.contains(i) || (selected.is_empty() && matches!(key, "ctrl+q" | "ctrl+l"))
            })
            .collect();
        let grid = snap_val(p, snap);
        let Some(pt) = pj::pattern_mut(p, pid) else {
            return;
        };
        let notes = pj::arr(pt, "notes");
        let start = |i: usize| notes[i]["start"].as_f64().unwrap_or(0.0);
        let earliest = indices
            .iter()
            .map(|&i| start(i))
            .fold(f64::INFINITY, f64::min);
        let shift_time = match key {
            "left" => -grid.max(0.0625).min(earliest),
            "right" => grid.max(0.0625),
            _ => 0.0,
        };
        let shift = match key {
            "up" => 1,
            "down" => -1,
            "oct-up" => 12,
            "oct-down" => -12,
            _ => 0,
        };
        if !indices
            .iter()
            .all(|&i| (0..=127).contains(&(notes[i]["pitch"].as_i64().unwrap_or(60) + shift)))
        {
            return;
        }
        let mut starts = Vec::new();
        if key == "ctrl+l" {
            starts = channel.iter().map(|&i| start(i)).collect();
            starts.sort_by(f64::total_cmp);
        }
        for i in indices {
            let note = &mut notes[i];
            let start = note["start"].as_f64().unwrap_or(0.0);
            if key == "ctrl+q" && grid > 0.0 {
                note["start"] = json!(pj::snap(start, grid).max(0.0));
            } else if key == "ctrl+l" {
                if let Some(next) = starts.get(starts.partition_point(|&at| at <= start + 1e-9)) {
                    note["dur"] = json!((next - start).max(0.001));
                }
            } else if shift_time != 0.0 {
                note["start"] = json!(start + shift_time);
            } else if shift != 0 {
                note["pitch"] = json!(note["pitch"].as_i64().unwrap_or(60) + shift);
            }
        }
    });
}

pub(super) fn clip_clipboard(app: &AppWindow, k: &str) {
    let p = piece();
    let sel = st(|x| x.sel_clips.clone());
    let picked: Vec<Value> = sel
        .iter()
        .filter_map(|&i| p["clips"].get(i).cloned())
        .collect();
    match k {
        "ctrl+c" | "ctrl+x" => {
            if picked.is_empty() {
                return crate::toast(app, "Выдели клипы (Ctrl — рамка), потом Ctrl+C.", false);
            }
            st(|x| x.clip_buf = picked);
            if k == "ctrl+x" {
                change(app, |q| {
                    let cs = pj::arr(q, "clips");
                    let mut sel = sel.clone();
                    sel.sort_unstable_by(|a, b| b.cmp(a));
                    for i in sel {
                        if i < cs.len() {
                            cs.remove(i);
                        }
                    }
                });
                st(|x| x.sel_clips.clear());
            }
        }
        "ctrl+v" => {
            let buf = st(|x| x.clip_buf.clone());
            if buf.is_empty() {
                return;
            }
            let at = st(|x| x.cursor);
            let first = buf
                .iter()
                .filter_map(|c| c["start"].as_f64())
                .fold(f64::INFINITY, f64::min);
            let n0 = p["clips"].as_array().map_or(0, Vec::len);
            change(app, |q| {
                let cs = pj::arr(q, "clips");
                for c in &buf {
                    let mut c = c.clone();
                    c["start"] = json!(at + c["start"].as_f64().unwrap_or(0.0) - first);
                    cs.push(c);
                }
            });
            st(|x| x.sel_clips = (n0..n0 + buf.len()).collect());
            show(app);
        }
        _ => {
            if picked.is_empty() {
                return;
            }
            let lo = picked
                .iter()
                .filter_map(|c| c["start"].as_f64())
                .fold(f64::INFINITY, f64::min);
            let hi = picked
                .iter()
                .map(|c| c["start"].as_f64().unwrap_or(0.0) + clip_beats(&p, c))
                .fold(0.0, f64::max);
            let bar = beats_per_bar(&p);
            let span = ((hi - lo) / bar).ceil().max(1.0) * bar;
            let n0 = p["clips"].as_array().map_or(0, Vec::len);
            change(app, |q| {
                let cs = pj::arr(q, "clips");
                for c in &picked {
                    let mut c = c.clone();
                    c["start"] = json!(c["start"].as_f64().unwrap_or(0.0) + span);
                    cs.push(c);
                }
            });
            st(|x| x.sel_clips = (n0..n0 + picked.len()).collect());
            show(app);
        }
    }
}

pub(super) fn range_space(app: &AppWindow, insert: bool) {
    let Some(span) = st(|x| x.range.display()) else {
        return crate::toast(app, "Сначала выдели отрезок на линейке плейлиста.", false);
    };
    let (a, len) = (span.start, span.end - span.start);
    if len <= 0.0 {
        return;
    }
    change(app, |q| {
        let cs = pj::arr(q, "clips");
        if insert {
            for c in cs.iter_mut() {
                let s0 = c["start"].as_f64().unwrap_or(0.0);
                if s0 >= a - 1e-9 {
                    c["start"] = json!(s0 + len);
                }
            }
        } else {
            cs.retain(|c| {
                let s0 = c["start"].as_f64().unwrap_or(0.0);
                !(s0 >= a - 1e-9 && s0 < a + len - 1e-9)
            });
            for c in cs.iter_mut() {
                let s0 = c["start"].as_f64().unwrap_or(0.0);
                if s0 >= a + len - 1e-9 {
                    c["start"] = json!(s0 - len);
                }
            }
        }
        for m in pj::arr(&mut q["playlist"], "markers").iter_mut() {
            let b = m["beat"].as_f64().unwrap_or(0.0);
            if insert && b >= a {
                m["beat"] = json!(b + len);
            } else if !insert && b >= a + len {
                m["beat"] = json!(b - len);
            }
        }
    });
    st(|x| x.sel_clips.clear());
}
