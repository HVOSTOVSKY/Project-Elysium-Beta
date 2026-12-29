
use super::*;

#[allow(clippy::too_many_arguments)]
pub fn pointer(
    app: &AppWindow,
    area: &str,
    kind: &str,
    btn: i32,
    beat: f32,
    row: f32,
    mods: i32,
    ppb: f32,
) {
    let beat = (beat as f64).max(0.0);
    let row64 = row as f64;
    let alt = mods & 4 != 0;
    let shift = mods & 1 != 0;
    let ctrl = mods & 2 != 0;
    let edge = 6.0 / (ppb.max(1.0) as f64);
    match area {
        "pl" => st(|x| x.pl_ppb = f64::from(ppb.max(0.01))),
        "roll" => st(|x| x.roll_ppb = f64::from(ppb.max(0.01))),
        _ => {}
    }
    let p = piece();
    if p.is_null() {
        return;
    }
    if kind == "down" {
        match area {
            "pl" | "range" | "loop" | "ruler" => ensure_mode(app, true),
            "roll" | "vel" | "keys" | "steps" | "stepvel" => ensure_mode(app, false),
            _ => {}
        }
    }
    match area {
        "ruler" if kind == "down" || kind == "move" => {
            act(app, "seek", 0, 0, (beat - beat % 0.25) as f32, "")
        }
        "range" => {
            let grid = if alt {
                0.0
            } else {
                snap_val(&p, st(|x| x.pl_snap))
            };
            let at = pj::snap(beat, grid);
            match kind {
                "down" => st(|x| x.range.begin(at)),
                "move" => st(|x| x.range.drag(at)),
                "up" => {
                    if let Some(span) = st(|x| x.range.finish(at)) {
                        return activate_range(app, span);
                    }
                }
                "cancel" => st(|x| x.range.cancel_drag()),
                _ => {}
            }
            show_range(app);
        }
        "keys" if kind == "down" => {
            let ch = st(|x| x.chan);
            send(Cmd::Audition(
                ch,
                (row64.floor() as i64).clamp(0, 127) as u8,
                100,
            ));
        }
        "pl" => pl_pointer(
            app,
            &p,
            kind,
            btn,
            beat,
            row64.floor() as i64,
            alt,
            shift,
            ctrl,
            edge,
        ),
        "loop" => loop_region(app, &p, kind, beat),
        "roll" => roll_pointer(
            app,
            &p,
            kind,
            btn,
            beat,
            row64.floor() as i64,
            alt,
            shift,
            ctrl,
            edge,
        ),
        "auto" => auto_pointer(app, &p, kind, btn, beat, row.clamp(0.0, 1.0), edge),
        "vel" => vel_pointer(app, &p, kind, btn, beat, row64, edge),
        "steps" => steps_pointer(app, &p, kind, btn, beat, row64),
        "echo" => echo::pointer(app, kind, beat),
        "stepvel" => stepvel_pointer(app, &p, kind, beat, row.clamp(0.0, 1.0)),
        _ => {}
    }
}

pub(super) fn auto_pointer(
    app: &AppWindow,
    p: &Value,
    kind: &str,
    btn: i32,
    x: f64,
    value: f32,
    hit_radius: f64,
) {
    let Some(i) = st(|s| s.automation) else {
        return;
    };
    let clip = &p["clips"][i];
    if clip.get("auto").is_none() {
        return;
    }
    let len = clip_beats(p, clip).max(0.0625);
    let offset = clip["offset"].as_f64().unwrap_or(0.0).max(0.0);
    let time = offset + x.clamp(0.0, 1.0) * len;
    match kind {
        "down" => {
            let mut points = model::automation_points(clip);
            let point = points.iter().position(|&(t, v)| {
                (offset..=offset + len).contains(&t)
                    && (t - time).abs() <= hit_radius * len
                    && (v - value).abs() <= 0.07
            });
            if btn == 1 {
                if let Some(point) = point.filter(|_| points.len() > 1) {
                    points.remove(point);
                    change(app, |q| q["clips"][i]["auto"]["points"] = json!(points));
                }
            } else if btn == 0 {
                let point =
                    point.or_else(|| points.iter().position(|&(t, _)| (t - time).abs() <= 1e-7));
                let mut w = begin(p);
                let at = point.unwrap_or(points.len());
                if at == points.len() {
                    points.push((time, value));
                    w["clips"][i]["auto"]["points"] = json!(points);
                }
                st(|s| {
                    s.drag = Some(Drag::AutoPoint {
                        clip: i,
                        point: at,
                        points,
                    })
                });
                set_work(app, w);
            }
        }
        "move" => {
            if let Some(Drag::AutoPoint {
                clip,
                point,
                mut points,
            }) = st(|s| s.drag.clone())
            {
                points[point] = (time, value);
                points.sort_by(|a, b| a.0.total_cmp(&b.0));
                let mut w = begin(p);
                w["clips"][clip]["auto"]["points"] = json!(points);
                set_work(app, w);
            }
        }
        "up" if matches!(st(|s| s.drag.clone()), Some(Drag::AutoPoint { .. })) => finish(app),
        _ => {}
    }
}

#[allow(clippy::too_many_arguments)]
pub(super) fn pl_pointer(
    app: &AppWindow,
    p: &Value,
    kind: &str,
    btn: i32,
    beat: f64,
    lane: i64,
    alt: bool,
    shift: bool,
    ctrl: bool,
    edge: f64,
) {
    let grid = if alt {
        0.0
    } else {
        snap_val(p, st(|x| x.pl_snap))
    };
    let tool = st(|x| x.pl_tool);
    let hit = pj::clip_at(p, beat, lane);
    let on_edge = |c: usize| {
        let start = p["clips"][c]["start"].as_f64().unwrap_or(0.0);
        let len = clip_beats(p, &p["clips"][c]);
        beat > start + len - edge || beat < start + edge
    };
    if kind == "hover" || kind == "leave" {
        let edge_now = kind == "hover"
            && !ctrl
            && !matches!(tool, 'd' | 't' | 'c' | 's')
            && hit.is_some_and(on_edge);
        if app.get_daw_pl_edge() != edge_now {
            app.set_daw_pl_edge(edge_now);
        }
        let over = kind == "hover" && !edge_now && hit.is_some();
        if app.get_daw_pl_over() != over {
            app.set_daw_pl_over(over);
        }
        hover_hint(
            app,
            if kind == "hover" {
                hit.and_then(|c| pj::clip_info(p, c))
            } else {
                None
            },
        );
        return;
    }
    match kind {
        "dbl" => {
            if let Some(c) = hit {
                if let Some(pid) = p["clips"][c]["pattern"].as_i64() {
                    open_roll_for(app, p, pid);
                } else if p["clips"][c].get("auto").is_some() {
                    open_automation(app, c);
                } else if p["clips"][c].get("path").is_some() {
                    open_sample(app, c);
                }
            }
        }
        "down" => {
            if btn == 1 {
                let mut w = begin(p);
                if let Some(c) = hit {
                    pj::arr(&mut w, "clips").remove(c);
                }
                st(|x| {
                    x.drag = Some(Drag::ClipErase);
                    x.sel_clips.clear();
                });
                set_work(app, w);
                return;
            }
            if btn != 0 {
                return;
            }
            if ctrl || tool == 'e' {
                st(|x| {
                    x.drag = Some(Drag::Rect {
                        area: "pl".into(),
                        b0: beat,
                        r0: lane as f64,
                    })
                });
                app.invoke_set_daw_rect(
                    s("pl"),
                    beat as f32,
                    lane as f32,
                    beat as f32,
                    lane as f32,
                );
                return;
            }
            match (tool, hit) {
                ('d', h) => {
                    let mut w = begin(p);
                    if let Some(c) = h {
                        pj::arr(&mut w, "clips").remove(c);
                    }
                    st(|x| x.drag = Some(Drag::ClipErase));
                    set_work(app, w);
                }
                ('t', Some(c)) => {
                    let mut w = begin(p);
                    let m = w["clips"][c]["mute"].as_bool() == Some(true);
                    w["clips"][c]["mute"] = json!(!m);
                    st(|x| x.drag = Some(Drag::ClipMute { done: vec![c] }));
                    set_work(app, w);
                }
                ('c', _) => {
                    let at = pj::snap(beat, grid.clamp(0.0, 1.0));
                    st(|x| x.drag = Some(Drag::Slice { at, l0: lane }));
                    app.invoke_set_daw_rect(
                        s("pl"),
                        at as f32,
                        lane as f32,
                        (at + 0.03) as f32,
                        lane as f32,
                    );
                }
                ('s', Some(c)) => {
                    begin(p);
                    let off0 = p["clips"][c]["offset"].as_f64().unwrap_or(0.0);
                    st(|x| {
                        x.drag = Some(Drag::ClipSlip {
                            idx: c,
                            off0,
                            b0: beat,
                        })
                    });
                }
                (_, Some(c)) => {
                    let start = p["clips"][c]["start"].as_f64().unwrap_or(0.0);
                    let len = clip_beats(p, &p["clips"][c]);
                    if p["clips"][c].get("path").is_some() {
                        let src = clip_template(&p["clips"][c]);
                        st(|x| x.source = src);
                    }
                    if let Some(pid) = p["clips"][c]["pattern"].as_i64() {
                        let changed = st(|x| {
                            x.source = Source::Pattern(pid);
                            let changed = x.pat != pid;
                            if changed {
                                x.sel_notes.clear();
                            }
                            x.pat = pid;
                            changed && !x.song_mode
                        });
                        if changed {
                            push_engine();
                        }
                    }
                    begin(p);
                    let by_length = st(|x| x.by_length);
                    let item = |i: usize| {
                        let clip = &p["clips"][i];
                        let stretch = clip.get("path").is_some() && by_length;
                        EdgeItem {
                            idx: i,
                            start0: clip["start"].as_f64().unwrap_or(0.0),
                            off0: clip["offset"].as_f64().unwrap_or(0.0),
                            len0: clip_beats(p, clip),
                            speed0: clip["speed"].as_f64().unwrap_or(1.0),
                            room: if stretch { 1.0e6 } else { file_room(p, clip) },
                            stretch,
                        }
                    };
                    let edge_items = || {
                        let sel = st(|x| x.sel_clips.clone());
                        let mut v = vec![item(c)];
                        if sel.contains(&c) {
                            v.extend(
                                sel.iter()
                                    .filter(|&&i| i != c && p["clips"].get(i).is_some())
                                    .map(|&i| item(i)),
                            );
                        }
                        v
                    };
                    if beat > start + len - edge {
                        let items = edge_items();
                        st(|x| x.drag = Some(Drag::ClipRight { items, b0: beat }));
                    } else if beat < start + edge {
                        let items = edge_items();
                        st(|x| x.drag = Some(Drag::ClipLeft { items, b0: beat }));
                    } else {
                        let sel = st(|x| x.sel_clips.clone());
                        let idxs = if sel.contains(&c) { sel } else { vec![c] };
                        let origin = idxs
                            .iter()
                            .map(|&i| {
                                (
                                    p["clips"][i]["start"].as_f64().unwrap_or(0.0),
                                    p["clips"][i]["lane"].as_i64().unwrap_or(0),
                                )
                            })
                            .collect();
                        st(|x| {
                            if !x.sel_clips.contains(&c) && !shift {
                                x.sel_clips.clear();
                            }
                            x.drag = Some(Drag::ClipMove {
                                idxs,
                                origin,
                                b0: beat,
                                l0: lane,
                                copy: shift,
                            });
                        });
                    }
                    show(app);
                }
                (_, None) => {
                    let src = st(|x| x.source.clone());
                    let mut w = begin(p);
                    let at = pj::snap_floor(beat, grid);
                    if let Some(i) = place_clip(&mut w, &src, at, lane) {
                        st(|x| {
                            x.sel_clips.clear();
                            x.drag = Some(if tool == 'b' || shift {
                                Drag::ClipPaint { last: at }
                            } else {
                                Drag::ClipMove {
                                    idxs: vec![i],
                                    origin: vec![(at, lane)],
                                    b0: beat,
                                    l0: lane,
                                    copy: false,
                                }
                            });
                        });
                        set_work(app, w);
                    } else {
                        crate::toast(
                            app,
                            "Выбери слева, что ставить: паттерн, сэмпл или автоматизацию.",
                            false,
                        );
                        st(|x| {
                            x.before = None;
                            x.work = None;
                        });
                    }
                }
            }
        }
        "move" => {
            let Some(d) = st(|x| x.drag.clone()) else {
                return;
            };
            if let Drag::Rect { area, b0, r0 } = &d {
                app.invoke_set_daw_rect(
                    s(area.clone()),
                    *b0 as f32,
                    *r0 as f32,
                    beat as f32,
                    lane as f32,
                );
                return;
            }
            if let Drag::Slice { at, l0 } = d {
                app.invoke_set_daw_rect(
                    s("pl"),
                    at as f32,
                    l0 as f32,
                    (at + 0.03) as f32,
                    lane as f32,
                );
                return;
            }
            let mut w = begin(p);
            match d {
                Drag::ClipErase => {
                    if let Some(c) = pj::clip_at(&w, beat, lane) {
                        pj::arr(&mut w, "clips").remove(c);
                    }
                }
                Drag::ClipMute { mut done } => {
                    if let Some(c) = pj::clip_at(&w, beat, lane).filter(|c| !done.contains(c)) {
                        let m = w["clips"][c]["mute"].as_bool() == Some(true);
                        w["clips"][c]["mute"] = json!(!m);
                        done.push(c);
                        st(|x| x.drag = Some(Drag::ClipMute { done }));
                    }
                }
                Drag::ClipPaint { last } => {
                    let src = st(|x| x.source.clone());
                    let len = match &src {
                        Source::Pattern(id) => pj::pattern_beats(&w, *id),
                        Source::Clip(c) => clip_beats(&w, c).max(grid.max(0.25)),
                        _ => grid.max(bar_of(&w)),
                    };
                    let mut at = last + len;
                    let mut last = last;
                    while beat >= at {
                        place_clip(&mut w, &src, at, lane);
                        last = at;
                        at += len;
                    }
                    st(|x| x.drag = Some(Drag::ClipPaint { last }));
                }
                Drag::ClipMove {
                    idxs,
                    origin,
                    b0,
                    l0,
                    copy,
                } => {
                    let (db, dl) = pj::group_shift(&origin, pj::snap(beat - b0, grid), lane - l0);
                    let mut targets = idxs.clone();
                    if copy {
                        w = st(|x| x.before.clone()).unwrap_or_else(|| p.clone());
                        targets.clear();
                        for &i in &idxs {
                            let c = w["clips"][i].clone();
                            let v = pj::arr(&mut w, "clips");
                            v.push(c);
                            targets.push(v.len() - 1);
                        }
                    }
                    for (k, &i) in targets.iter().enumerate() {
                        let (s0, ln0) = origin[k];
                        w["clips"][i]["start"] = json!((s0 + db).max(0.0));
                        w["clips"][i]["lane"] = json!((ln0 + dl).max(0));
                    }
                    st(|x| x.sel_clips = targets);
                }
                Drag::ClipRight { items, b0 } => {
                    let Some(g) = items.first() else { return };
                    let shortest = grid.max(0.25);
                    let proposed = pj::snap(g.start0 + g.len0 + beat - b0, grid)
                        .max(g.start0 + shortest)
                        - g.start0;
                    let delta = proposed - g.len0;
                    for it in &items {
                        let len = (it.len0 + delta).max(shortest);
                        if it.stretch {
                            let (beats, speed) =
                                crate::daw::stretch::length_speed(it.speed0 as f32, it.len0, len);
                            w["clips"][it.idx]["beats"] = json!(beats);
                            w["clips"][it.idx]["speed"] = json!(speed);
                        } else {
                            w["clips"][it.idx]["beats"] =
                                json!(crate::daw::stretch::window_beats(0.0, len, it.room, 1.0));
                        }
                    }
                }
                Drag::ClipLeft { items, b0 } => {
                    let Some(g) = items.first() else { return };
                    let shortest = grid.max(0.25);
                    let d = pj::snap(g.start0 + beat - b0, grid) - g.start0;
                    for it in &items {
                        if it.stretch {
                            let (beats, speed) = crate::daw::stretch::length_speed(
                                it.speed0 as f32,
                                it.len0,
                                it.len0 - d,
                            );
                            w["clips"][it.idx]["start"] = json!(it.start0 + (it.len0 - beats));
                            w["clips"][it.idx]["beats"] = json!(beats);
                            w["clips"][it.idx]["speed"] = json!(speed);
                        } else {
                            let d = d.max(-it.off0).max(-it.start0).min(it.len0 - shortest);
                            w["clips"][it.idx]["start"] = json!(it.start0 + d);
                            w["clips"][it.idx]["offset"] = json!(it.off0 + d);
                            w["clips"][it.idx]["beats"] = json!(it.len0 - d);
                        }
                    }
                }
                Drag::ClipSlip { idx, off0, b0 } => {
                    let d = pj::snap(beat - b0, grid.clamp(0.0, 0.25));
                    w["clips"][idx]["offset"] = json!((off0 - d).max(0.0));
                }
                _ => return,
            }
            set_work(app, w);
        }
        "up" => {
            if let Some(Drag::ClipMove {
                copy: true, b0, l0, ..
            }) = st(|x| x.drag.clone())
                && (beat - b0).abs() < 0.05
                && lane == l0
                && let Some(c) = pj::clip_at(p, b0, l0)
            {
                st(|x| {
                    pj::toggle_sel(&mut x.sel_clips, c);
                    x.drag = None;
                    x.before = None;
                    x.work = None;
                });
                show(app);
                return;
            }
            if let Some(Drag::Slice { at, l0 }) = st(|x| x.drag.clone()) {
                let (lo, hi) = (l0.min(lane), l0.max(lane));
                let mut w = p.clone();
                let hits: Vec<usize> = w["clips"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .enumerate()
                    .filter(|(_, c)| {
                        let l = c["lane"].as_i64().unwrap_or(0);
                        let s0 = c["start"].as_f64().unwrap_or(0.0);
                        l >= lo && l <= hi && at > s0 && at < s0 + clip_beats(p, c)
                    })
                    .map(|(i, _)| i)
                    .collect();
                let mut cut = false;
                for c in hits {
                    cut |= pj::slice_clip(&mut w, c, at);
                }
                st(|x| x.drag = None);
                app.invoke_set_daw_rect(s(""), 0.0, 0.0, 0.0, 0.0);
                if cut {
                    commit(app, p.clone(), w);
                } else {
                    show(app);
                }
                return;
            }
            if let Some(Drag::Rect { b0, r0, .. }) = st(|x| x.drag.clone()) {
                let (b_lo, b_hi) = (b0.min(beat), b0.max(beat));
                let (l_lo, l_hi) = (r0.min(lane as f64) as i64, r0.max(lane as f64) as i64);
                let sel: Vec<usize> = p["clips"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .enumerate()
                    .filter(|(_, c)| {
                        let s0 = c["start"].as_f64().unwrap_or(0.0);
                        let l = c["lane"].as_i64().unwrap_or(0);
                        l >= l_lo && l <= l_hi && s0 < b_hi && s0 + clip_beats(p, c) > b_lo
                    })
                    .map(|(i, _)| i)
                    .collect();
                st(|x| {
                    x.sel_clips = sel;
                    x.drag = None;
                });
                app.invoke_set_daw_rect(s(""), 0.0, 0.0, 0.0, 0.0);
                show(app);
                return;
            }
            finish(app);
        }
        _ => {}
    }
}

#[allow(clippy::too_many_arguments)]
pub(super) fn roll_pointer(
    app: &AppWindow,
    p: &Value,
    kind: &str,
    btn: i32,
    beat: f64,
    pitch: i64,
    alt: bool,
    shift: bool,
    ctrl: bool,
    edge: f64,
) {
    let (pid, ch, tool, snapv, last_len) =
        st(|x| (x.pat, x.chan, x.roll_tool, x.roll_snap, x.last_len));
    let grid = if alt { 0.0 } else { snap_val(p, snapv) };
    if p["tracks"].get(ch).is_none() || pattern(p, pid).is_none() {
        return;
    }
    let hit = pj::note_at(p, pid, ch, beat, pitch);
    let fit = |pitch: i64, low, high| {
        if !alt && st(|x| x.roll_scale) == 2 {
            let key = crate::daw::shelf::active_key(&PIECE.lock().unwrap()["piece"]);
            harmony::snap_pitch(&key, pitch, low, high)
        } else {
            pitch.clamp(low, high)
        }
    };
    let resize = if !shift && !ctrl && matches!(tool, 'p' | 'b') && matches!(kind, "hover" | "down")
    {
        pj::note_edge_at(p, pid, ch, beat, pitch, edge)
    } else {
        None
    };
    match kind {
        "hover" | "leave" => {
            app.set_daw_roll_edge(resize.is_some());
            app.set_daw_roll_over(
                kind == "hover"
                    && resize.is_none()
                    && pj::note_at(p, pid, ch, beat, pitch).is_some(),
            );
            hover_hint(
                app,
                if kind == "hover" {
                    hit.and_then(|n| pj::note_info(p, pid, n))
                } else {
                    None
                },
            );
            return;
        }
        "cancel" => {
            st(|x| {
                if let Some(before) = x.before.take() {
                    let valid = pj::chan_notes(&before, pid, ch);
                    x.sel_notes.retain(|i| valid.contains(i));
                }
                x.work = None;
                x.drag = None;
            });
            app.invoke_set_daw_rect(s(""), 0.0, 0.0, 0.0, 0.0);
            app.set_daw_roll_edge(false);
            show(app);
            return;
        }
        _ => {}
    }
    match kind {
        "down" => {
            if btn == 1 && hit.is_none() {
                let ghost = pattern(p, pid).and_then(|pt| {
                    pt["notes"].as_array().and_then(|ns| {
                        ns.iter()
                            .find(|n| {
                                let s0 = n["start"].as_f64().unwrap_or(0.0);
                                n["pitch"].as_i64() == Some(pitch)
                                    && n["track"].as_u64() != Some(ch as u64)
                                    && beat >= s0
                                    && beat < s0 + n["dur"].as_f64().unwrap_or(0.25)
                            })
                            .and_then(|n| n["track"].as_u64())
                    })
                });
                if let Some(other) = ghost {
                    let now = std::time::Instant::now();
                    let twice = st(|x| {
                        let twice = x.ghost_tap.is_some_and(|(c, t)| {
                            c == other as usize && now.duration_since(t).as_millis() < 450
                        });
                        x.ghost_tap = if twice {
                            None
                        } else {
                            Some((other as usize, now))
                        };
                        twice
                    });
                    if twice {
                        return act(app, "ch-sel", other as i32, 0, 0.0, "");
                    }
                    return;
                }
            }
            if btn == 1 {
                let mut w = begin(p);
                if let Some(i) = hit
                    && let Some(pt) = pj::pattern_mut(&mut w, pid)
                {
                    pj::arr(pt, "notes").remove(i);
                }
                st(|x| {
                    x.drag = Some(Drag::NoteErase);
                    x.sel_notes.clear();
                });
                set_work(app, w);
                return;
            }
            if btn != 0 {
                return;
            }
            if hit.is_none()
                && matches!(tool, 'p' | 'b')
                && let Some((_, shape)) = st(|x| x.stamp.clone())
            {
                let at = pj::snap_floor(beat.max(0.0), grid);
                let len = if last_len > 0.0 {
                    last_len
                } else {
                    grid.max(0.25)
                };
                let root = fit(pitch, 0, 127);
                let mut w = begin(p);
                let mut placed = Vec::new();
                if let Some(pt) = pj::pattern_mut(&mut w, pid) {
                    let ns = pj::arr(pt, "notes");
                    for d in &shape {
                        let k = root + d;
                        if (0..=127).contains(&k) {
                            placed.push(ns.len());
                            ns.push(json!({ "track": ch, "pitch": k, "start": at, "dur": len, "vel": 96 }));
                            send(Cmd::Audition(ch, k as u8, 96));
                        }
                    }
                }
                st(|x| x.sel_notes = placed);
                set_work(app, w);
                finish(app);
                return;
            }
            if ctrl || tool == 'e' {
                st(|x| {
                    x.drag = Some(Drag::Rect {
                        area: "roll".into(),
                        b0: beat,
                        r0: pitch as f64,
                    })
                });
                app.invoke_set_daw_rect(
                    s("roll"),
                    beat as f32,
                    pitch as f32,
                    beat as f32,
                    pitch as f32,
                );
                return;
            }
            match (tool, resize.or(hit)) {
                ('d', h) => {
                    let mut w = begin(p);
                    if let (Some(i), Some(pt)) = (h, pj::pattern_mut(&mut w, pid)) {
                        pj::arr(pt, "notes").remove(i);
                    }
                    st(|x| {
                        x.sel_notes.clear();
                        x.drag = Some(Drag::NoteErase);
                    });
                    set_work(app, w);
                }
                ('t', Some(i)) => {
                    let mut w = begin(p);
                    if let Some(pt) = pj::pattern_mut(&mut w, pid) {
                        let m = pt["notes"][i]["mute"].as_bool() == Some(true);
                        pt["notes"][i]["mute"] = json!(!m);
                    }
                    st(|x| x.drag = Some(Drag::NoteMute { done: vec![i] }));
                    set_work(app, w);
                }
                ('c', Some(i)) => {
                    let mut w = begin(p);
                    if let Some(pt) = pj::pattern_mut(&mut w, pid) {
                        let n = pt["notes"][i].clone();
                        let st0 = n["start"].as_f64().unwrap_or(0.0);
                        let du = n["dur"].as_f64().unwrap_or(0.25);
                        let at = pj::snap(beat, grid.max(0.0625));
                        if at > st0 && at < st0 + du {
                            pt["notes"][i]["dur"] = json!(at - st0);
                            let mut r = n.clone();
                            r["start"] = json!(at);
                            r["dur"] = json!(st0 + du - at);
                            pj::arr(pt, "notes").push(r);
                        }
                    }
                    set_work(app, w);
                    finish(app);
                }
                (_, Some(i)) => {
                    let n = pattern(p, pid).unwrap()["notes"][i].clone();
                    let du = n["dur"].as_f64().unwrap_or(0.25);
                    st(|x| x.last_len = du);
                    send(Cmd::Audition(
                        ch,
                        pitch.clamp(0, 127) as u8,
                        n["vel"].as_u64().unwrap_or(100).min(127) as u8,
                    ));
                    let w = begin(p);
                    let mut sel = st(|x| x.sel_notes.clone());
                    let valid = pj::chan_notes(p, pid, ch);
                    sel.retain(|k| valid.contains(k));
                    let idxs = if sel.contains(&i) { sel } else { vec![i] };
                    let pt = pattern(&w, pid).unwrap();
                    if resize == Some(i) {
                        let dur0 = idxs
                            .iter()
                            .map(|&k| pt["notes"][k]["dur"].as_f64().unwrap_or(0.25))
                            .collect();
                        st(|x| {
                            x.drag = Some(Drag::NoteRight {
                                idxs: idxs.clone(),
                                dur0,
                                b0: beat,
                            })
                        });
                    } else {
                        let origin = idxs
                            .iter()
                            .map(|&k| {
                                (
                                    pt["notes"][k]["start"].as_f64().unwrap_or(0.0),
                                    pt["notes"][k]["pitch"].as_i64().unwrap_or(60),
                                )
                            })
                            .collect();
                        st(|x| {
                            x.drag = Some(Drag::NoteMove {
                                idxs: idxs.clone(),
                                origin,
                                b0: beat,
                                p0: pitch,
                                copy: shift,
                            })
                        });
                    }
                    st(|x| x.sel_notes = idxs);
                    set_work(app, w);
                }
                (_, None) => {
                    let mut w = begin(p);
                    let at = pj::snap_floor(beat, grid);
                    let len = if grid > 0.0 {
                        last_len.max(grid)
                    } else {
                        last_len
                    };
                    let pt = pj::pattern_mut(&mut w, pid).unwrap();
                    let ns = pj::arr(pt, "notes");
                    let placed = fit(pitch, 0, 127);
                    ns.push(json!({ "track": ch, "pitch": placed, "start": at, "dur": len, "vel": 100 }));
                    let i = ns.len() - 1;
                    send(Cmd::Audition(ch, placed as u8, 100));
                    st(|x| {
                        x.sel_notes = vec![i];
                        x.drag = Some(if tool == 'b' || shift {
                            Drag::NotePaint { last: at }
                        } else {
                            Drag::NoteMove {
                                idxs: vec![i],
                                origin: vec![(at, placed)],
                                b0: beat,
                                p0: pitch,
                                copy: false,
                            }
                        });
                    });
                    set_work(app, w);
                }
            }
        }
        "move" => {
            let Some(d) = st(|x| x.drag.clone()) else {
                return;
            };
            if let Drag::Rect { area, b0, r0 } = &d {
                app.invoke_set_daw_rect(
                    s(area.clone()),
                    *b0 as f32,
                    *r0 as f32,
                    beat as f32,
                    pitch as f32,
                );
                return;
            }
            let mut w = begin(p);
            match d {
                Drag::NoteErase => {
                    if let Some(i) = pj::note_at(&w, pid, ch, beat, pitch)
                        && let Some(pt) = pj::pattern_mut(&mut w, pid)
                    {
                        pj::arr(pt, "notes").remove(i);
                    }
                }
                Drag::NoteMute { mut done } => {
                    if let Some(i) =
                        pj::note_at(&w, pid, ch, beat, pitch).filter(|i| !done.contains(i))
                    {
                        if let Some(pt) = pj::pattern_mut(&mut w, pid) {
                            let m = pt["notes"][i]["mute"].as_bool() == Some(true);
                            pt["notes"][i]["mute"] = json!(!m);
                        }
                        done.push(i);
                        st(|x| x.drag = Some(Drag::NoteMute { done }));
                    }
                }
                Drag::NotePaint { last } => {
                    let len = if grid > 0.0 {
                        last_len.max(grid)
                    } else {
                        last_len.max(0.0625)
                    };
                    let mut at = last + len;
                    let mut last = last;
                    let pt = pj::pattern_mut(&mut w, pid).unwrap();
                    let placed = fit(pitch, 0, 127);
                    while beat >= at {
                        pj::arr(pt, "notes").push(json!({ "track": ch, "pitch": placed, "start": at, "dur": len, "vel": 100 }));
                        last = at;
                        at += len;
                    }
                    st(|x| x.drag = Some(Drag::NotePaint { last }));
                }
                Drag::NoteMove {
                    mut idxs,
                    origin,
                    b0,
                    p0,
                    copy,
                } => {
                    let earliest = origin
                        .iter()
                        .map(|&(start, _)| start)
                        .fold(f64::INFINITY, f64::min);
                    let low = origin.iter().map(|&(_, pitch)| pitch).min().unwrap_or(0);
                    let high = origin.iter().map(|&(_, pitch)| pitch).max().unwrap_or(127);
                    let db = pj::snap(beat - b0, grid).max(-earliest);
                    let anchor = origin
                        .iter()
                        .find(|&&(_, key)| key == p0)
                        .unwrap_or(&origin[0])
                        .1;
                    let dp = if pitch == p0 {
                        0
                    } else {
                        fit(anchor + pitch - p0, anchor - low, anchor + 127 - high) - anchor
                    };
                    let pt = pj::pattern_mut(&mut w, pid).unwrap();
                    if copy {
                        if db.abs() < 1e-6 && dp == 0 {
                            return;
                        }
                        let notes = pj::arr(pt, "notes");
                        for i in &mut idxs {
                            notes.push(notes[*i].clone());
                            *i = notes.len() - 1;
                        }
                        st(|x| {
                            x.sel_notes = idxs.clone();
                            x.drag = Some(Drag::NoteMove {
                                idxs: idxs.clone(),
                                origin: origin.clone(),
                                b0,
                                p0,
                                copy: false,
                            });
                        });
                    }
                    for (k, &i) in idxs.iter().enumerate() {
                        let (s0, p_0) = origin[k];
                        pt["notes"][i]["start"] = json!(s0 + db);
                        pt["notes"][i]["pitch"] = json!(p_0 + dp);
                    }
                }
                Drag::NoteRight { idxs, dur0, b0 } => {
                    let d = pj::snap(beat - b0, grid);
                    let pt = pj::pattern_mut(&mut w, pid).unwrap();
                    for (k, &i) in idxs.iter().enumerate() {
                        let nd = (dur0[k] + d).max(if grid > 0.0 { grid } else { 0.0625 });
                        pt["notes"][i]["dur"] = json!(nd);
                        st(|x| x.last_len = nd);
                    }
                }
                _ => return,
            }
            set_work(app, w);
        }
        "up" => {
            if let Some(Drag::Rect { b0, r0, .. }) = st(|x| x.drag.clone()) {
                let (b_lo, b_hi) = (b0.min(beat), b0.max(beat));
                let (p_lo, p_hi) = (r0.min(pitch as f64) as i64, r0.max(pitch as f64) as i64);
                let pt = pattern(p, pid).cloned().unwrap_or(Value::Null);
                let sel: Vec<usize> = pj::chan_notes(p, pid, ch)
                    .into_iter()
                    .filter(|&i| {
                        let n = &pt["notes"][i];
                        let s0 = n["start"].as_f64().unwrap_or(0.0);
                        let k = n["pitch"].as_i64().unwrap_or(0);
                        k >= p_lo
                            && k <= p_hi
                            && s0 < b_hi
                            && s0 + n["dur"].as_f64().unwrap_or(0.0) > b_lo
                    })
                    .collect();
                st(|x| {
                    x.sel_notes = sel;
                    x.drag = None;
                });
                app.invoke_set_daw_rect(s(""), 0.0, 0.0, 0.0, 0.0);
                show(app);
                return;
            }
            finish(app);
        }
        _ => {}
    }
}

pub(super) fn vel_pointer(
    app: &AppWindow,
    p: &Value,
    kind: &str,
    btn: i32,
    beat: f64,
    value: f64,
    edge: f64,
) {
    let (pid, ch, lane) = st(|x| (x.pat, x.chan, x.roll_lane));
    match kind {
        "down" | "move" => {
            if kind == "down" {
                if btn != 0 {
                    if lane == 0 {
                        return;
                    }
                    st(|x| x.drag = Some(Drag::Vel));
                } else {
                    st(|x| x.drag = Some(Drag::Vel));
                }
            }
            if !matches!(st(|x| x.drag.clone()), Some(Drag::Vel)) {
                return;
            }
            let mut w = begin(p);
            let sel = st(|x| x.sel_notes.clone());
            let Some(pt) = pj::pattern_mut(&mut w, pid) else {
                return;
            };
            let reset = btn != 0 || st(|x| x.vel_reset);
            if kind == "down" {
                st(|x| x.vel_reset = btn != 0);
            }
            for (i, n) in pj::arr(pt, "notes").iter_mut().enumerate() {
                if n["track"].as_u64() != Some(ch as u64) {
                    continue;
                }
                let s0 = n["start"].as_f64().unwrap_or(0.0);
                if (beat - s0).abs() <= edge.max(0.04) && (sel.is_empty() || sel.contains(&i)) {
                    if reset {
                        pj::reset_lane(n, lane)
                    } else {
                        pj::set_lane(n, lane, value)
                    }
                }
            }
            set_work(app, w);
        }
        "up" => {
            st(|x| x.vel_reset = false);
            finish(app)
        }
        _ => {}
    }
}

pub(super) fn steps_pointer(app: &AppWindow, p: &Value, kind: &str, btn: i32, step: f64, row: f64) {
    let pid = st(|x| x.pat);
    let (_, map) = ST.with(|c| chans_model(p, &c.borrow(), 0));
    let Some(&ch) = map.get(row.floor().max(0.0) as usize) else {
        if kind == "up" {
            finish(app);
        }
        return;
    };
    let k = step.floor().max(0.0) as usize;
    match kind {
        "down" => {
            let cur = pj::steps(p, pid, ch, k + 1)[k];
            let on = btn == 0 && !cur;
            let mut w = begin(p);
            pj::set_step(&mut w, pid, ch, k, on);
            if on {
                let pitch = p["tracks"].get(ch).map(pj::step_pitch).unwrap_or(60);
                send(Cmd::Audition(ch, pitch.clamp(0, 127) as u8, 100));
            }
            st(|x| {
                x.drag = Some(Drag::Steps {
                    on,
                    channel: ch,
                    last: k,
                });
                x.chan = ch;
            });
            set_work(app, w);
        }
        "move" => {
            if let Some(Drag::Steps { on, channel, last }) = st(|x| x.drag.clone()) {
                let mut w = begin(p);
                let mut changed = false;
                let last = if channel == ch { last } else { k };
                for j in last.min(k)..=last.max(k) {
                    changed |= pj::set_step(&mut w, pid, ch, j, on);
                }
                st(|x| {
                    x.drag = Some(Drag::Steps {
                        on,
                        channel: ch,
                        last: k,
                    })
                });
                if changed {
                    set_work(app, w);
                }
            }
        }
        "up" => finish(app),
        _ => {}
    }
}

pub(super) fn stepvel_pointer(app: &AppWindow, p: &Value, kind: &str, step: f64, v: f32) {
    if kind == "up" {
        return finish(app);
    }
    let (pid, ch) = st(|x| (x.pat, x.chan));
    let k = step.floor().max(0.0) as usize;
    let mut w = begin(p);
    if crate::daw::rack_tools::set_vel(&mut w, pid, ch, k, v) {
        set_work(app, w);
    }
}
