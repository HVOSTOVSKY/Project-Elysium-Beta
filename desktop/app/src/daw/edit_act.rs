
use super::*;

pub fn act(app: &AppWindow, what: &str, a: i32, b: i32, xv: f32, text: &str) {
    let p = PIECE.lock().unwrap()["piece"].clone();
    if p.is_null() {
        return;
    }
    let a_u = a.max(0) as usize;
    if what.starts_with("eq-") {
        return eq_act(app, &p, what, a_u, b.max(0) as usize, xv, text);
    }
    match what {
        "aud-window" => return crate::daw::audio_win::open(app),
        "roll-lane" => {
            st(|x| x.roll_lane = (x.roll_lane + 1) % pj::LANES.len());
            return show(app);
        }
        "keys-help" => return app.set_daw_keys_open(!app.get_daw_keys_open()),
        "auto-knob" => return auto_clip(app, text),
        "auto-last" => {
            let id = st(|x| x.last_knob.clone());
            if id.is_empty() {
                return crate::toast(
                    app,
                    "Сначала тронь ручку, которую хочешь автоматизировать.",
                    false,
                );
            }
            return auto_clip(app, &id);
        }
        w if w.starts_with("echo-") => {
            let name = &w["echo-".len()..];
            return match name {
                "close" => echo::close(app),
                "file" => echo::load_file(app, text),
                "wheel" => echo::wheel(app, xv as f64, a == 1),
                _ => echo::act(app, name, a, xv),
            };
        }
        "fx-close" => {
            st(|x| {
                if a_u < x.fx_wins.len() {
                    x.fx_wins.remove(a_u);
                }
            });
            return show(app);
        }
        "fx-focus" => {
            st(|x| {
                x.sel_ins = a_u;
                x.sel_slot = b.max(0) as usize;
            });
            return;
        }
        "edison-open" => {
            let p = piece();
            let sel = st(|x| x.sel_clips.clone());
            let audio = |i: &usize| p["clips"].get(*i).is_some_and(|c| c.get("path").is_some());
            let pick = sel
                .iter()
                .copied()
                .find(|i| audio(i))
                .or_else(|| {
                    p["clips"].as_array().and_then(|cs| {
                        cs.iter()
                            .enumerate()
                            .rev()
                            .find(|(_, c)| {
                                c["path"].as_str().is_some_and(|x| x.starts_with("takes/"))
                            })
                            .map(|(i, _)| i)
                    })
                })
                .or_else(|| {
                    p["clips"]
                        .as_array()
                        .and_then(|cs| cs.iter().rposition(|c| c.get("path").is_some()))
                });
            return echo::open(app, pick);
        }
        "aud-out" => return open_device_menu(app, true),
        "aud-in" => return open_device_menu(app, false),
        w if w.starts_with("aud-") && crate::daw::audio_win::act(app, w, a) => return,
        w if w.starts_with("exp-") && export_act(app, w, a) => return,
        _ => {}
    }
    match what {
        "assist-command" => {
            let scope = st(|x| {
                let channel = if a == 1 {
                    x.settings.unwrap_or(x.chan)
                } else {
                    x.chan
                };
                crate::daw::command_assistant::Scope {
                    channel,
                    pattern: x.pat,
                    notes: if channel == x.chan {
                        x.sel_notes.clone()
                    } else {
                        Vec::new()
                    },
                    insert: x.sel_ins,
                    song_mode: x.song_mode,
                    song_cursor: x.cursor,
                    roll_cursor: x.roll_cursor,
                    range: x.range.span,
                }
            });
            assistant::open(app, p, assistant::Target::Command(scope));
        }
        "assist-producer" => {
            let at = st(|x| x.cursor);
            assistant::open(app, p, assistant::Target::Producer { at });
        }
        "assist-sound" => {
            if let Some(ch) = st(|x| x.settings) {
                assistant::open(app, p, assistant::Target::Sound(ch));
            }
        }
        "assist-rack" => {
            let ch = st(|x| x.chan);
            if p["tracks"][ch]["ely"]["id"]
                .as_str()
                .is_some_and(faust::is_native)
            {
                assistant::open(app, p, assistant::Target::Sound(ch));
            } else {
                crate::toast(
                    app,
                    "Выбери канал со встроенным синтезатором для дизайна звука.",
                    false,
                );
            }
        }
        "assist-midi" => {
            let target = st(|x| assistant::Target::Midi {
                pattern: x.pat,
                channel: x.chan,
                selected: x.sel_notes.clone(),
                cursor: x.roll_cursor,
            });
            assistant::open(app, p, target);
        }
        "assist-arrange" => {
            let Some(span) = st(|x| x.range.span) else {
                return crate::toast(
                    app,
                    "Выдели фрагмент на линейке плейлиста, затем щёлкни линейку в месте вставки.",
                    false,
                );
            };
            let at = cursor();
            assistant::open(app, p, assistant::Target::Arrange { span, at });
        }
        "assist-vocal" => {
            let (insert, at) = st(|x| (x.sel_ins, x.cursor));
            if insert > 0 && !pj::insert(&p, insert).is_null() {
                assistant::open(app, p, assistant::Target::Vocal { insert, at });
            }
        }
        "clip-route" => {
            if let Some(clip) = st(|x| x.sample_edit) {
                let labels = st(|x| ins_model(&p, x))
                    .iter()
                    .map(|row| format!("{} · {}", row.n, row.name))
                    .collect();
                open_menu(app, Menu::ClipInsert(clip), labels);
            }
        }
        "assist-master" => {
            let target = st(|x| assistant::Target::Master {
                mode: if x.song_mode {
                    Mode::Song
                } else {
                    Mode::Pattern(x.pat)
                },
                at: if x.song_mode { x.cursor } else { x.roll_cursor },
            });
            assistant::open(app, p, target);
        }
        "assist-mix" => assistant::open(app, p, assistant::Target::Mix),
        "assist-submit" => assistant::submit(app, text, a_u),
        "assist-preview" => assistant::preview(app, a == 1),
        "assist-stop" => send(Cmd::Preview(None)),
        "assist-close" => assistant::close(app),
        "assist-apply" => match assistant::take(&p) {
            Ok(Some(mut result)) => {
                if let Some((pattern, channel, notes)) = result.notes {
                    st(|x| {
                        x.pat = pattern;
                        x.chan = channel;
                        x.sel_notes = notes;
                    });
                }
                result.piece["updated"] = p["updated"].clone();
                assistant::close(app);
                commit(app, p, result.piece);
            }
            Ok(None) => {}
            Err(error) => {
                assistant::close(app);
                crate::toast(app, &error, true);
            }
        },
        "browser-apply" => match browser::get(None) {
            Some(BrowserItem::Audio(path)) => {
                let target = if a == 1 {
                    let lane = p["clips"]
                        .as_array()
                        .into_iter()
                        .flatten()
                        .filter_map(|c| c["lane"].as_i64())
                        .max()
                        .map_or(0, |i| i + 1);
                    AudioTarget::Clip {
                        start: cursor(),
                        lane,
                    }
                } else {
                    AudioTarget::Channel
                };
                browser_audio(app, path, target);
            }
            Some(BrowserItem::Midi(path)) => {
                app.invoke_daw_show_window(s("roll"));
                import_midi(app, Some(path), MidiAction::Append);
            }
            Some(BrowserItem::Synth(id)) => {
                let ch = add_device(app, None, &id);
                app.invoke_daw_show_window(s("rack"));
                act(app, "ch-btn", ch as i32, 0, 0.0, "");
            }
            Some(BrowserItem::Effect(key)) => {
                let k = st(|x| x.sel_ins);
                let slot = pj::insert(&p, k)["fx"].as_array().map_or(0, Vec::len);
                if slot >= 10 {
                    return crate::toast(app, "На выбранной вставке уже 10 эффектов.", true);
                }
                let at = insert_effect(app, k, slot, &key);
                st(|x| {
                    x.sel_slot = at;
                    if !x.fx_wins.contains(&(k, at)) {
                        x.fx_wins.push((k, at));
                    }
                });
                show(app);
                app.invoke_daw_show_window(s("mix"));
            }
            _ => {}
        },
        "browser-drop" => {
            let lower = text.to_ascii_lowercase();
            if lower.ends_with(".mid") || lower.ends_with(".midi") {
                midi_drop::split(
                    app,
                    text.into(),
                    Some((a.max(0) as i64, xv.max(0.0) as f64)),
                );
            } else {
                let audio = [
                    ".wav", ".flac", ".ogg", ".aiff", ".aif", ".mp3", ".m4a", ".opus",
                ]
                .iter()
                .any(|ext| lower.ends_with(ext));
                if audio && a >= 0 && a < lanes_model(&p, None).len() as i32 {
                    let grid = if b == 1 {
                        0.0
                    } else {
                        snap_val(&p, st(|x| x.pl_snap))
                    };
                    browser_audio(
                        app,
                        text.into(),
                        AudioTarget::Clip {
                            start: pj::snap_floor(xv.max(0.0) as f64, grid),
                            lane: a as i64,
                        },
                    );
                }
            }
        }
        "notes-octave" => shift_octave(app, &p, a),
        "rack-drop" => drop_on_channel(app, a_u, text),
        what if what.starts_with("browser-") => browser::action(app, &p, what, a, text),
        "mode" => {
            st(|x| x.song_mode = a == 1);
            push_engine();
            show(app);
        }
        "pat-select" => {
            st(|x| {
                x.pat = a as i64;
                x.source = Source::Pattern(a as i64);
                x.sel_notes.clear();
            });
            app.set_daw_roll_lo(0);
            app.set_daw_roll_hi(0);
            push_engine();
            show(app);
        }
        "pat-step" => {
            let ids: Vec<i64> = p["patterns"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(|x| x["id"].as_i64())
                .collect();
            let cur = st(|x| x.pat);
            if let Some(i) = ids.iter().position(|v| *v == cur) {
                let j = (i as i32 + a).clamp(0, ids.len() as i32 - 1) as usize;
                act(app, "pat-select", ids[j] as i32, 0, 0.0, "");
            }
        }
        "pat-add" => {
            let mut id = 0;
            change(app, |q| id = pj::add_pattern(q, None));
            act(app, "pat-select", id as i32, 0, 0.0, "");
        }
        "pat-menu" => open_menu(
            app,
            Menu::Pattern,
            vec![
                "Новый паттерн".into(),
                "Клонировать".into(),
                "Переименовать…".into(),
                "Длина: +1 такт".into(),
                "Длина: −1 такт".into(),
                "Удалить паттерн".into(),
            ],
        ),
        "menu-main" => open_menu(
            app,
            Menu::Main,
            vec![
                "Свести микс (WAV, FLAC, MP3, OGG)…".into(),
                "Стемы по вставкам (любой формат)…".into(),
                "MIDI аранжировки…".into(),
                "Новый паттерн".into(),
                "Отменить (Ctrl+Z)".into(),
                "Повторить (Ctrl+Y)".into(),
                "Обновить библиотеку сэмплов".into(),
                "Выход звука…".into(),
                "Вход звука…".into(),
                "Звук: буфер, потоки, срывы…".into(),
                "Автоматизировать последнюю ручку".into(),
                "Автоматизация темпа (клип «Темп»)".into(),
                "Закрыть проект".into(),
            ],
        ),
        "tool-pl" => {
            st(|x| x.pl_tool = text.chars().next().unwrap_or('p'));
            show(app);
        }
        "stretch-resize" => {
            st(|x| x.by_length = !x.by_length);
            show(app);
        }
        "tool-roll" => {
            st(|x| x.roll_tool = text.chars().next().unwrap_or('p'));
            show(app);
        }
        "snap-pl" => open_menu(
            app,
            Menu::SnapPl,
            SNAPS.iter().map(|(n, _)| n.to_string()).collect(),
        ),
        "snap-roll" => open_menu(
            app,
            Menu::SnapRoll,
            SNAPS.iter().map(|(n, _)| n.to_string()).collect(),
        ),
        "roll-scale" => {
            let mode = st(|x| {
                x.roll_scale = (x.roll_scale + 1) % 3;
                x.roll_scale
            });
            app.set_daw_roll_key(vm(harmony::key_rows(&crate::daw::shelf::active_key(&p))));
            app.set_daw_roll_scale(mode);
        }
        "roll-scale-menu" => open_menu(
            app,
            Menu::RollScale,
            vec![
                "Лад выключен".into(),
                "Подсветка нот лада".into(),
                "Привязка нот к ладу".into(),
                format!(
                    "Другая тональность или лад… (сейчас {})",
                    harmony::key_title(&crate::daw::shelf::active_key(&p))
                ),
            ],
        ),
        "studio-full" => {
            let on = if a < 0 { !app.get_daw_wide() } else { a == 1 };
            app.set_daw_wide(on);
        }
        "roll-tools-menu" => open_menu(
            app,
            Menu::RollTools,
            ROLL_TOOLS.iter().map(|t| t.to_string()).collect(),
        ),
        "roll-edit-menu" => open_menu(
            app,
            Menu::RollEdit,
            ROLL_EDITS
                .iter()
                .map(|(_, title)| title.to_string())
                .collect(),
        ),
        "key-menu" => {
            let heard = crate::daw::shelf::detected(&p);
            let names = [
                "C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B", "Cm", "C#m", "Dm",
                "D#m", "Em", "Fm", "F#m", "Gm", "G#m", "Am", "A#m", "Bm",
            ];
            let mut keys = Vec::new();
            let mut labels = Vec::new();
            if let Some(key) = &heard {
                keys.push(key.clone());
                labels.push(format!("По нотам · {key}"));
            }
            for name in names {
                keys.push(name.into());
                labels.push(name.into());
            }
            keys.push(String::new());
            labels.push("Другой лад…".into());
            open_menu(app, Menu::SongKey(heard.is_some(), keys), labels);
        }
        "chord-menu" => {
            app.invoke_daw_show_window(s("roll"));
            let key = crate::daw::shelf::active_key(&p);
            let rows = harmony::chords(if key.is_empty() { "C" } else { &key });
            let mut notes: Vec<Vec<u8>> = vec![Vec::new()];
            let mut labels: Vec<String> = vec!["Без штампа (обычные ноты)".into()];
            notes.extend(rows.iter().map(|(_, n)| n.clone()));
            labels.extend(rows.into_iter().map(|(label, _)| format!("Штамп: {label}")));
            open_menu(app, Menu::Chord(notes), labels);
        }
        "spell-notes" => {
            let (pid, ch, selected, cursor) =
                st(|x| (x.pat, x.chan, x.sel_notes.clone(), x.roll_cursor));
            let pitches = pattern(&p, pid)
                .into_iter()
                .flat_map(|pt| pt["notes"].as_array().into_iter().flatten())
                .enumerate()
                .filter(|(i, note)| {
                    let channel = note["track"].as_u64().unwrap_or(0) as usize;
                    if !selected.is_empty() {
                        return channel == ch && selected.contains(i);
                    }
                    let track = &p["tracks"][channel];
                    let start = note["start"].as_f64().unwrap_or(0.0);
                    note["mute"] != true
                        && track["mute"] != true
                        && track["ely"]["id"] != "udar"
                        && track["instrument"] != "ударные"
                        && start <= cursor
                        && cursor < start + note["dur"].as_f64().unwrap_or(0.0)
                })
                .filter_map(|(_, n)| n["pitch"].as_i64().map(|v| v as i32))
                .collect::<Vec<_>>();
            let label = if pitches.is_empty() {
                "Под курсором нет звучащих нот.".into()
            } else {
                harmony::spell(&pitches)
            };
            crate::toast(app, &label, false);
        }
        "pick" | "pick-drop" => {
            let src = match a {
                0 => Source::Pattern(b as i64),
                1 => Source::Audio(st(|x| x.lib.get(b as usize).cloned()).unwrap_or_default()),
                _ => Source::Auto(b as usize),
            };
            if let Source::Pattern(id) = src {
                st(|x| {
                    if x.pat != id {
                        x.sel_notes.clear();
                        x.pat = id;
                    }
                });
                if what == "pick" {
                    push_engine();
                }
            }
            st(|x| x.source = src.clone());
            let mods = xv as i32;
            if what == "pick" && mods & 2 != 0 {
                let of = match &src {
                    Source::Pattern(id) => pj::clips_of(&p, Some(*id), None, None),
                    Source::Audio(path) => pj::clips_of(&p, None, Some(path), None),
                    Source::Auto(i) => pj::clips_of(&p, None, None, Some(*i)),
                    _ => Vec::new(),
                };
                let n = of.len();
                st(|x| {
                    if mods & 1 == 0 {
                        x.sel_clips.clear();
                    }
                    for c in of {
                        if !x.sel_clips.contains(&c) {
                            x.sel_clips.push(c);
                        }
                    }
                });
                show(app);
                crate::toast(app, &format!("Выделено клипов: {n}"), false);
                return;
            }
            if what == "pick-drop" {
                let grid = if xv.is_sign_negative() {
                    0.0
                } else {
                    snap_val(&p, st(|x| x.pl_snap))
                };
                let lane = text.parse::<i64>().unwrap_or(-1);
                if lane >= 0 && lane < lanes_model(&p, None).len() as i64 {
                    change(app, |q| {
                        if let Some(index) =
                            place_clip(q, &src, pj::snap_floor(xv.abs() as f64, grid), lane)
                        {
                            st(|x| x.sel_clips = vec![index]);
                        }
                    });
                }
            } else {
                show(app);
            }
        }
        "roll-cursor" => {
            ensure_mode(app, false);
            let grid = snap_val(&p, st(|x| x.roll_snap));
            let at = pj::snap_floor(xv.max(0.0) as f64, grid);
            st(|x| x.roll_cursor = at);
            app.set_daw_roll_cursor(at as f32);
        }
        "lane-mute" => change(app, |q| {
            pj::ensure(q);
            let t = pj::arr(&mut q["playlist"], "tracks");
            while t.len() <= a_u {
                t.push(json!({}));
            }
            let m = t[a_u]["mute"].as_bool() == Some(true);
            t[a_u]["mute"] = json!(!m);
        }),
        "lane-solo" => {
            let cur = st(|x| x.lane_solo);
            let n = lanes_model(&p, None).len();
            let on = cur != Some(a_u);
            st(|x| x.lane_solo = if on { Some(a_u) } else { None });
            change(app, |q| {
                let t = pj::arr(&mut q["playlist"], "tracks");
                while t.len() < n {
                    t.push(json!({}));
                }
                for (i, l) in t.iter_mut().enumerate() {
                    l["mute"] = json!(on && i != a_u);
                }
            });
        }
        "marker-add" => {
            let (at, snap) = st(|x| (if a == 0 { x.cursor } else { xv as f64 }, x.pl_snap));
            let grid = if a == 0 || b == 1 {
                0.0
            } else {
                snap_val(&p, snap)
            };
            let at = pj::snap(at, grid).clamp(0.0, timeline::MARKER_MAX_BEAT);
            if let Some(index) = timeline::marker_at(&p, at) {
                let name = txt(&p["playlist"]["markers"][index]["name"]);
                open_prompt(app, Prompt::RenameMarker(index), "Имя части", &name);
            } else if p["playlist"]["markers"].as_array().map_or(0, Vec::len)
                < timeline::MARKER_LIMIT
            {
                open_prompt(app, Prompt::NewMarker(at), "Метка части", "Новая часть");
            } else {
                crate::toast(app, "В аранжировке уже 128 меток.", false);
            }
        }
        "marker-jump" => {
            if let Some((_, at, _)) = timeline::markers(&p).find(|(i, _, _)| *i == a_u) {
                let switch = st(|x| {
                    let was_pattern = !x.song_mode;
                    x.song_mode = true;
                    was_pattern
                });
                if switch {
                    push_engine();
                }
                act(app, "seek", 0, 0, at as f32, "");
            }
        }
        "marker-menu" => {
            if timeline::markers(&p).any(|(i, _, _)| i == a_u) {
                open_menu(
                    app,
                    Menu::Marker(a_u),
                    vec![
                        "Перейти к метке".into(),
                        "Переименовать…".into(),
                        "Перенести к курсору".into(),
                        "Удалить метку".into(),
                        "Размер с этой метки ▸".into(),
                    ],
                );
            }
        }
        "lane-menu" => lanes::open(app, &p, a_u),
        "lane-rename" => lanes::rename(app, &p, a_u),
        "lane-height" => lanes::set_height(app, &p, a_u, xv),
        "lane-zoom" => lanes::zoom_all(app, &p, a),
        "lane-fold" => change(app, |q| {
            pj::ensure(q);
            let t = pj::arr(&mut q["playlist"], "tracks");
            while t.len() <= a_u {
                t.push(json!({}));
            }
            let f = t[a_u]["fold"].as_bool() == Some(true);
            t[a_u]["fold"] = json!(!f);
        }),
        "clip-menu" => {
            let is_pat = p["clips"][a_u].get("pattern").is_some();
            let mut items = vec![
                "Удалить".to_string(),
                "Заглушить / включить".into(),
                "Дублировать дальше".into(),
            ];
            if is_pat {
                items.extend([
                    "Сделать уникальным".to_string(),
                    "Разделить по каналам".into(),
                    "Открыть в ролле".into(),
                    "Переименовать паттерн…".into(),
                ]);
            } else if p["clips"][a_u].get("auto").is_some() {
                items.push("Редактировать точки".into());
            } else if p["clips"][a_u].get("path").is_some() {
                items.push("Редактор лупа".into());
                if p["clips"][a_u]["take_group"].is_u64() {
                    items.push("Выбрать этот дубль".into());
                    items.push("В чистовик: выделенный отрезок (без выделения — весь)".into());
                }
            }
            st(|x| x.sel_clips = vec![a_u]);
            open_menu(app, Menu::Clip(a_u), items);
        }
        "ch-btn" => {
            st(|x| {
                x.automation = None;
                x.sample_edit = None;
                x.settings = if x.settings == Some(a_u) {
                    None
                } else {
                    Some(a_u)
                };
                x.chan = a_u;
            });
            show(app);
            if st(|x| x.settings.is_some()) {
                app.invoke_daw_show_window(s("set"));
                let id = txt(&p["tracks"][a_u]["ely"]["id"]);
                if faust::is_native(&id) && !faust::is_forge(&id) {
                    refresh_device_patches(app, &id);
                }
            }
        }
        "ch-menu" => open_menu(
            app,
            Menu::Channel(a_u),
            CHANNEL_MENU.iter().map(|x| x.to_string()).collect(),
        ),
        "ch-sel" | "ch-roll" => {
            st(|x| {
                x.chan = a_u;
                x.sel_notes.clear();
            });
            app.set_daw_roll_lo(0);
            app.set_daw_roll_hi(0);
            show(app);
            if what == "ch-roll" {
                app.invoke_daw_show_window(s("roll"));
            }
        }
        "ch-mute" => change(app, |q| {
            let m = q["tracks"][a_u]["mute"].as_bool() == Some(true);
            q["tracks"][a_u]["mute"] = json!(!m);
        }),
        "ch-arm" => change(app, |q| {
            let tracks = match q["tracks"].as_array_mut() {
                Some(tracks) => tracks,
                None => return,
            };
            if a_u >= tracks.len() {
                return;
            }
            let on = tracks[a_u]["arm"].as_bool() == Some(true);
            for track in tracks.iter_mut() {
                track["arm"] = json!(false);
            }
            if !on {
                tracks[a_u]["arm"] = json!(true);
            }
        }),
        "ch-solo" => {
            st(|x| {
                let on = !x.solo_ch.get(a_u).copied().unwrap_or(false);
                x.solo_ch.iter_mut().for_each(|v| *v = false);
                if let Some(v) = x.solo_ch.get_mut(a_u) {
                    *v = on;
                }
            });
            push_engine();
            show(app);
        }
        "ch-add" => open_menu(app, Menu::AddChannel, add_items()),
        "pfx-add" => {
            let idx: Vec<usize> = (0..FX.len())
                .filter(|&i| !matches!(FX[i].0, model::FxKind::Patcher | model::FxKind::Vst3))
                .collect();
            let items = idx.iter().map(|&i| FX[i].2.to_string()).collect();
            open_menu(
                app,
                Menu::PatchAdd(format!("{text}:{}", a.clamp(0, 2)), idx),
                items,
            );
        }
        "pfx-del" | "pfx-on" => {
            let what = what.to_string();
            let path = text.to_string();
            change(app, |q| {
                if let Some((chain, Some(i))) = patch_slot(q, &path)
                    && i < chain.len()
                {
                    if what == "pfx-del" {
                        chain.remove(i);
                    } else {
                        let on = chain[i]["on"].as_bool() != Some(false);
                        chain[i]["on"] = json!(!on);
                    }
                }
            });
        }
        "pad-hit" => {
            send(Cmd::Audition(
                a_u,
                crate::daw::pads::ROOT + b.clamp(0, 15) as u8,
                110,
            ));
        }
        "pad-drop" => {
            let k = b.clamp(0, 15) as usize;
            let path = text.to_string();
            if model::sample(&path).is_none() {
                return crate::toast(app, "На пэд ложится только WAV.", true);
            }
            set_pad(app, a_u, k, |pd| {
                pd["name"] = json!(crate::daw::pads::name_of(&path));
                pd["file"] = json!(path);
            });
            send(Cmd::Audition(a_u, crate::daw::pads::ROOT + k as u8, 110));
        }
        "pad-menu" => {
            let k = b.clamp(0, 15) as usize;
            let choke = p["tracks"][a_u]["sampler"]["pads"][k]["choke"]
                .as_u64()
                .unwrap_or(0);
            open_menu(
                app,
                Menu::Pad(a_u, k),
                vec![
                    "Звук из библиотеки ▸".into(),
                    if choke > 0 {
                        "Не глушить хэты".into()
                    } else {
                        "Глушить как хэт (группа 1)".into()
                    },
                    "Очистить пэд".into(),
                    "Разложить пэды по каналам".into(),
                ],
            );
        }
        "group" => {
            let mut groups: Vec<String> = p["tracks"]
                .as_array()
                .into_iter()
                .flatten()
                .map(|t| txt(&t["group"]))
                .filter(|g| !g.is_empty())
                .collect();
            groups.sort();
            groups.dedup();
            let mut items = vec!["Все".to_string()];
            items.extend(groups);
            open_menu(app, Menu::Group, items);
        }
        "roll-chan" => {
            let pid = st(|x| x.pat);
            open_menu(
                app,
                Menu::RollChan,
                p["tracks"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .enumerate()
                    .map(|(i, t)| {
                        format!(
                            "{}{}",
                            if pj::chan_notes(&p, pid, i).is_empty() {
                                "    "
                            } else {
                                "✓ "
                            },
                            txt(&t["name"])
                        )
                    })
                    .collect(),
            );
        }
        "ins-sel" => {
            st(|x| {
                x.sel_ins = a_u;
                x.sel_slot = 0;
            });
            show(app);
        }
        "ins-mute" => change(app, |q| {
            if let Some(v) = pj::insert_mut(q, a_u) {
                let m = v["mute"].as_bool() == Some(true);
                v["mute"] = json!(!m);
            }
        }),
        "ins-solo" => {
            st(|x| {
                let on = !x.solo_ins.get(a_u).copied().unwrap_or(false);
                x.solo_ins.iter_mut().for_each(|v| *v = false);
                if let Some(v) = x.solo_ins.get_mut(a_u) {
                    *v = on;
                }
            });
            push_engine();
            show(app);
        }
        "ins-add" => {
            let mut k = 0;
            change(app, |q| k = pj::add_insert(q));
            act(app, "ins-sel", k as i32, 0, 0.0, "");
        }
        "ins-menu" => open_menu(
            app,
            Menu::Insert(a_u),
            vec![
                "Переименовать…".into(),
                "Направить сюда канал из ролла".into(),
                "Выход в мастер вкл/выкл".into(),
                "Удалить вставку".into(),
                "Направить в группу (шину) ▸".into(),
                "Сохранить цепочку как пресет…".into(),
                "Загрузить цепочку ▸".into(),
            ],
        ),
        "mac-menu" => {
            let k = st(|x| x.sel_ins);
            let last = st(|x| x.last_knob.clone());
            let bind = if last.starts_with(&format!("fx:{k}:")) {
                "Привязать последнюю тронутую ручку"
            } else {
                "Привязать… (сначала тронь ручку эффекта этой вставки)"
            };
            let now = crate::daw::fx_rack::links_text(&p, k, a_u);
            open_menu(
                app,
                Menu::Macro(k, a_u),
                vec![
                    bind.into(),
                    if now.is_empty() {
                        "Отвязать всё (связей нет)".into()
                    } else {
                        format!("Отвязать всё: {now}")
                    },
                    "Переименовать…".into(),
                ],
            );
        }
        "send" => {
            let from = st(|x| x.sel_ins);
            let has = pj::send_level(&p, from, a_u).is_some();
            change(app, |q| {
                pj::set_send(q, from, a_u, if has { None } else { Some(1.0) })
            });
        }
        "kit-ask" => open_prompt(
            app,
            Prompt::DrumKit,
            "Какой кит? (например: мрачный трэп)",
            "dark trap",
        ),
        "lib-rebuild" => {
            let weak = slint::ComponentHandle::as_weak(app);
            std::thread::spawn(move || {
                let result = crate::daw::library::rebuild().map(|v| v.len());
                let _ = weak.upgrade_in_event_loop(move |app| match result {
                    Ok(n) => {
                        crate::toast(&app, &format!("Библиотеки: {n} файлов в индексе."), false)
                    }
                    Err(e) => crate::toast(&app, &format!("Индекс не обновился. {e}"), true),
                });
            });
        }
        "snap" => {
            let Some(key) = crate::daw::mix_snap::KEYS.get(a_u).copied() else {
                return;
            };
            let have = p["mixer_snaps"][key].is_object();
            if xv > 0.5 || !have {
                change(app, |q| crate::daw::mix_snap::save(q, key));
                crate::toast(app, &format!("Снэпшот {key}: сведение сохранено."), false);
            } else {
                change(app, |q| {
                    crate::daw::mix_snap::recall(q, key);
                });
            }
        }
        "ref-pick" => {
            let Some(path) = rfd::FileDialog::new()
                .set_title("Эталонный трек")
                .add_filter("Звук", &crate::daw::forge::audio::EXTS)
                .pick_file()
            else {
                return show(app);
            };
            crate::toast(
                app,
                "Сравниваю с эталоном: свожу микс и меряю спектр…",
                false,
            );
            let weak = slint::ComponentHandle::as_weak(app);
            let song = model::build(&p, &model::Mode::Song, &[], &[]);
            std::thread::spawn(move || {
                let res = (|| -> Result<([f32; crate::daw::reference::BANDS], String), String> {
                    let (_, refx) = crate::daw::forge::audio::decode(&path, Some(48_000))?;
                    let mix = crate::daw::engine::render_mono(std::sync::Arc::new(song), 90.0)?;
                    let pr = crate::daw::reference::profile(&refx, 48_000)
                        .ok_or("Эталон слишком короткий.")?;
                    let pm = crate::daw::reference::profile(&mix, 48_000)
                        .ok_or("Микс слишком короткий или пустой.")?;
                    let d = crate::daw::reference::delta(&pm, &pr);
                    Ok((d, crate::daw::reference::summary(&d, &pm, &pr)))
                })();
                let name = path
                    .file_stem()
                    .map(|s| s.to_string_lossy().into_owned())
                    .unwrap_or_default();
                let _ = weak.upgrade_in_event_loop(move |app| match res {
                    Ok((d, text)) => {
                        st(|x| x.reference = Some((d, name.clone())));
                        app.set_daw_ref_name(s(name.clone()));
                        crate::toast(
                            &app,
                            &format!("Эталон «{name}». {text} Кривая — в окне EQ мастера."),
                            false,
                        );
                        show(&app);
                    }
                    Err(e) => crate::toast(&app, &format!("Сравнение не вышло: {e}"), true),
                });
            });
        }
        "ref-apply" => {
            let Some((d, name)) = st(|x| x.reference.clone()) else {
                return crate::toast(app, "Сначала «Эталон…» на мастере.", true);
            };
            let slot = pj::insert(&p, 0)["fx"]
                .as_array()
                .and_then(|v| v.iter().position(|f| f["type"] == "eq"));
            let slot = match slot {
                Some(k) => k,
                None => {
                    let at = pj::insert(&p, 0)["fx"].as_array().map_or(0, Vec::len);
                    if at >= 10 {
                        return crate::toast(app, "На мастере уже 10 эффектов.", true);
                    }
                    insert_effect(app, 0, at, "eq")
                }
            };
            let specs = fx_params(model::FxKind::Eq);
            change(app, |q| {
                if let Some(f) = pj::insert_mut(q, 0).and_then(|x| x["fx"].get_mut(slot)) {
                    if !f["p"].is_object() {
                        f["p"] = json!({});
                    }
                    for (i, v) in crate::daw::reference::match_eq(&d) {
                        if let Some(sp) = specs.get(i) {
                            f["p"][sp.key] = json!(v.clamp(sp.min, sp.max));
                        }
                    }
                }
            });
            st(|x| {
                if !x.fx_wins.contains(&(0, slot)) {
                    x.fx_wins.push((0, slot));
                }
            });
            show(app);
            app.invoke_daw_show_window(s("mix"));
            crate::toast(
                app,
                &format!(
                    "EQ мастера подогнан к «{name}» (с запасом: 0,7 разницы, не больше ±6 дБ)."
                ),
                false,
            );
        }
        "send-pre" => {
            let from = st(|x| x.sel_ins);
            change(app, |q| {
                pj::toggle_send_pre(q, from, a_u);
            });
        }
        "to-master" => change(app, |q| {
            if let Some(v) = pj::insert_mut(q, a_u) {
                let on = v["master"].as_bool() != Some(false);
                v["master"] = json!(!on);
            }
        }),
        "slot" => {
            let k = st(|x| x.sel_ins);
            let empty = pj::insert(&p, k)["fx"]
                .as_array()
                .map(|f| f.len() <= a_u)
                .unwrap_or(true);
            let f = pj::insert(&p, k)["fx"][a_u].clone();
            if f["type"].as_str() == Some("vst3") {
                st(|x| {
                    x.sel_slot = a_u;
                    x.fx_open = false;
                });
                let name = txt(&f["plugin"]);
                match crate::daw::browser::vst_path(&name) {
                    Some(path) => {
                        let (tx, rx) = std::sync::mpsc::channel();
                        crate::daw::vst3::open_editor(
                            path,
                            model::vst_state(&f),
                            model::vst_params(&f),
                            format!("{name} · вставка {k}"),
                            tx,
                        );
                        watch_editor(app, SLOT_BASE + k * 100 + a_u, rx);
                    }
                    None => crate::toast(
                        app,
                        &format!("VST3 «{name}» не найден в папках плагинов."),
                        true,
                    ),
                }
                return show(app);
            }
            st(|x| {
                x.sel_slot = a_u;
                if !empty && !x.fx_wins.contains(&(k, a_u)) {
                    if x.fx_wins.len() >= 6 {
                        x.fx_wins.remove(0);
                    }
                    x.fx_wins.push((k, a_u));
                }
            });
            if empty {
                open_menu(app, Menu::SlotPick(k, a_u), fx_items());
            } else {
                show(app);
            }
        }
        "slot-menu" => {
            let k = st(|x| x.sel_ins);
            st(|x| x.sel_slot = a_u);
            open_menu(
                app,
                Menu::Slot(k, a_u),
                vec![
                    "Заменить ▸".into(),
                    "Вкл / выкл".into(),
                    "Выше".into(),
                    "Ниже".into(),
                    "Убрать".into(),
                ],
            );
        }
        "slot-preset" => {
            let (k, slot) = st(|x| (x.sel_ins, x.sel_slot));
            if let Some(kind) = pj::insert(&p, k)["fx"][slot]["type"]
                .as_str()
                .and_then(model::fx_kind)
            {
                if kind == model::FxKind::Impulse {
                    return pick_impulse(app, k, slot);
                }
                let items: Vec<String> = model::fx_presets(kind)
                    .iter()
                    .map(|(name, _)| (*name).into())
                    .collect();
                if !items.is_empty() {
                    open_menu(app, Menu::SlotProfile(k, slot, kind), items);
                }
            }
        }
        "slot-on" => {
            let k = st(|x| x.sel_ins);
            change(app, |q| {
                if let Some(f) = pj::insert_mut(q, k).and_then(|v| v["fx"].get_mut(a_u)) {
                    let on = f["on"].as_bool() != Some(false);
                    f["on"] = json!(!on);
                }
            });
        }
        "set-close" => {
            st(|x| {
                x.settings = None;
                x.automation = None;
                x.sample_edit = None;
            });
            show(app);
        }
        "set-name" => {
            if let Some(i) = st(|x| x.settings) {
                let v = text.trim().to_string();
                if !v.is_empty() {
                    change(app, |q| q["tracks"][i]["name"] = json!(v));
                }
            }
        }
        "set-inst" => {
            if let Some(i) = st(|x| x.settings) {
                open_menu(app, Menu::Replace(i), replace_items());
            }
        }
        "preset-filter" => {
            st(|x| {
                if a == 1 {
                    x.preset_category = text.to_owned();
                } else {
                    x.preset_search = text.chars().take(120).collect();
                }
                show_preset_browser(app, &p, x);
            });
        }
        "set-preset" => {
            st(|x| {
                x.preset_search.clear();
                x.preset_category = "Все".into();
            });
            if let Some(ch) = st(|x| x.settings) {
                let items = device_patches(&txt(&p["tracks"][ch]["ely"]["id"]));
                let labels = items.iter().map(|(label, _)| label.clone()).collect();
                open_menu(app, Menu::Preset(ch, items), labels);
            }
        }
        "set-preset-step" => {
            if let Some(ch) = st(|x| x.settings) {
                let device = &p["tracks"][ch]["ely"];
                let items = device_patches(&txt(&device["id"]));
                let current = items
                    .iter()
                    .position(|item| device["preset"].as_str() == Some(&item.0))
                    .unwrap_or(0);
                let index = (current as i32 + a.signum()).rem_euclid(items.len() as i32) as usize;
                apply_device_patch(app, ch, index, &items[index]);
            }
        }
        "set-serum-import" => {
            if let Some(ch) = st(|x| x.settings) {
                serum_import::open(app, &p, ch);
            }
        }
        "set-preset-save" => {
            if let Some(ch) = st(|x| x.settings) {
                open_prompt(
                    app,
                    Prompt::SaveDevicePatch(ch),
                    "Имя пресета",
                    &txt(&p["tracks"][ch]["ely"]["preset"]),
                );
            }
        }
        "set-device-group" => {
            if let Some(ch) = st(|x| x.settings)
                && device_groups(&txt(&p["tracks"][ch]["ely"]["id"]))
                    .iter()
                    .any(|g| g == text)
            {
                st(|x| x.device_group = text.to_string());
                show(app);
            }
        }
        w if w.starts_with("forge-") || w.starts_with("tbl-") || w == "lfo-pt" => {
            forge_win::act(app, &p, w, a, b, xv, text);
        }
        "set-audition" => {
            if let (Some(ch), Ok(note)) = (st(|x| x.settings), u8::try_from(a)) {
                send(Cmd::Audition(ch, note.min(127), 105));
            }
        }
        "set-device-choice" => {
            if let Some(ch) = st(|x| x.settings) {
                let specs = faust::specs(&txt(&p["tracks"][ch]["ely"]["id"]));
                if let Some(sp) = specs.iter().chain(faust::effect_specs()).find(|sp| {
                    text.rsplit(':').next() == Some(sp.key.as_str()) && !sp.menu.is_empty()
                }) {
                    let (values, labels) = sp.menu.iter().cloned().unzip();
                    open_menu(app, Menu::DeviceChoice(text.to_owned(), values), labels);
                }
            }
        }
        "set-device-auto" => {
            if let Some(ch) = st(|x| x.settings) {
                let device = &p["tracks"][ch]["ely"];
                let id = txt(&device["id"]);
                let specs = faust::specs(&id);
                if let Some(sp) = specs
                    .iter()
                    .chain(faust::effect_specs())
                    .find(|sp| text.rsplit(':').next() == Some(sp.key.as_str()) && sp.automatable())
                {
                    let value = device["params"][&sp.key].as_f64().unwrap_or(sp.init as f64) as f32;
                    open_menu(
                        app,
                        Menu::DeviceAuto(ch, id, sp.key.clone(), sp.normalized(value)),
                        vec![format!("Создать клип · {}", sp.name)],
                    );
                }
            }
        }
        "set-vst-bounce" => {
            if let Some(ch) = st(|x| x.settings) {
                bounce_vst(app, p, ch);
            }
        }
        "set-vst-editor" => {
            if let Some(ch) = st(|x| x.settings) {
                let t = &p["tracks"][ch];
                let name = txt(&t["vst"]["plugin"]);
                match crate::daw::browser::vst_path(&name) {
                    Some(path) => {
                        let (tx, rx) = std::sync::mpsc::channel();
                        crate::daw::vst3::open_editor(
                            path,
                            model::vst_state(t),
                            model::vst_params(t),
                            format!("{name} · {}", txt(&t["name"])),
                            tx,
                        );
                        watch_editor(app, ch, rx);
                        crate::toast(
                            app,
                            "Окно плагина открыто. Ручки слышны сразу, пресет сохранится при закрытии окна.",
                            false,
                        );
                    }
                    None => crate::toast(
                        app,
                        &format!("VST3 «{name}» не найден в папках плагинов."),
                        true,
                    ),
                }
            }
        }
        "loop-toggle" => loop_act(app, &p, LoopAct::Toggle),
        "loop-fit" => loop_act(app, &p, LoopAct::Fit),
        "loop-chop" => loop_act(app, &p, LoopAct::Chop),
        "edison-menu" => {
            if let Some(clip) = st(|x| x.sample_edit) {
                open_menu(
                    app,
                    Menu::Edison(clip),
                    crate::daw::edison::MENU
                        .iter()
                        .map(|(t, _)| t.to_string())
                        .collect(),
                );
            }
        }
        "set-sample" => {
            if let Some(i) = st(|x| x.settings) {
                open_menu(app, Menu::AddSampler(Some(i)), lib_items());
            }
        }
        "set-file" => {
            if let Some(i) = st(|x| x.settings)
                && let Some(path) = rfd::FileDialog::new()
                    .set_title("Сэмпл")
                    .add_filter("WAV", &["wav"])
                    .pick_file()
            {
                let v = path.to_string_lossy().into_owned();
                change(app, |q| {
                    q["tracks"][i]["instrument"] = json!("сэмплер");
                    q["tracks"][i]["sample"] = json!(v);
                });
            }
        }
        "set-flag" => {
            if let Some(i) = st(|x| x.settings) {
                change(app, |q| {
                    let o = &mut q["tracks"][i]["sampler"];
                    if !o.is_object() {
                        *o = json!({});
                    }
                    let v = o[text].as_bool() == Some(true);
                    o[text] = json!(!v);
                });
            }
        }
        "set-num" => {
            if let Some(i) = st(|x| x.settings) {
                let n = pj::n_inserts(&p) as i64;
                change(app, |q| {
                    let t = &mut q["tracks"][i];
                    let (key, lo, hi) = match text {
                        "insert" => ("insert", 0, n),
                        "cut" => ("cut", 0, 32),
                        "cut_by" => ("cut_by", 0, 32),
                        _ => ("root", 0, 127),
                    };
                    let cur = t[key]
                        .as_i64()
                        .unwrap_or(if key == "root" { 60 } else { 0 });
                    t[key] = json!((cur + a as i64).clamp(lo, hi));
                });
            }
        }
        "set-table" => {
            if let Some(i) = st(|x| x.settings) {
                open_menu(
                    app,
                    Menu::Table(i, a_u),
                    TABLES.iter().map(|x| x.to_string()).collect(),
                );
            }
        }
        "set-filter-type" => {
            if let Some(i) = st(|x| x.settings) {
                change(app, |q| {
                    if !q["tracks"][i]["patch"].is_object() {
                        q["tracks"][i]["patch"] = json!({});
                    }
                    let f = &mut q["tracks"][i]["patch"]["filter"];
                    if !f.is_object() {
                        *f = json!({});
                    }
                    let next = match f["type"].as_str().unwrap_or("lp") {
                        "lp" => "hp",
                        "hp" => "bp",
                        "bp" => "notch",
                        _ => "lp",
                    };
                    f["type"] = json!(next);
                });
            }
        }
        "set-group" => {
            if let Some(i) = st(|x| x.settings) {
                open_prompt(
                    app,
                    Prompt::Group(i),
                    "Группа канала (фильтр стойки)",
                    &txt(&p["tracks"][i]["group"]),
                );
            }
        }
        "rename-pattern" => {
            let id = st(|x| x.pat);
            open_prompt(
                app,
                Prompt::RenamePattern(id),
                "Имя паттерна",
                &txt(&pattern(&p, id).cloned().unwrap_or(Value::Null)["name"]),
            );
        }
        "menu-close" => {
            st(|x| x.menu = None);
            show(app);
        }
        "menu-pick" => menu_pick(app, a_u),
        "prompt-ok" => {
            let pr = st(|x| x.prompt.take());
            let v = text.trim().to_string();
            match pr {
                Some(Prompt::RenamePattern(id)) if !v.is_empty() => change(app, |q| {
                    if let Some(pt) = pj::pattern_mut(q, id) {
                        pt["name"] = json!(v);
                    }
                }),
                Some(Prompt::RenameChannel(i)) if !v.is_empty() => {
                    change(app, |q| q["tracks"][i]["name"] = json!(v))
                }
                Some(Prompt::NewMarker(at)) if !v.is_empty() => change(app, |q| {
                    let entries = pj::arr(&mut q["playlist"], "markers");
                    if entries.len() < timeline::MARKER_LIMIT
                        && !entries
                            .iter()
                            .any(|m| m["beat"].as_f64().is_some_and(|b| (b - at).abs() < 1e-5))
                    {
                        let name: String = v.chars().take(70).collect();
                        entries.push(json!({"beat":at, "name":name}));
                    }
                }),
                Some(Prompt::RenameMarker(i)) if !v.is_empty() => change(app, |q| {
                    if let Some(marker) = q["playlist"]["markers"].get_mut(i) {
                        marker["name"] = json!(v.chars().take(70).collect::<String>());
                    }
                }),
                Some(Prompt::RenameLane(l)) => change(app, |q| {
                    let t = pj::arr(&mut q["playlist"], "tracks");
                    while t.len() <= l {
                        t.push(json!({}));
                    }
                    t[l]["name"] = json!(v);
                }),
                Some(Prompt::RenameInsert(k)) if k > 0 => change(app, |q| {
                    if let Some(x) = pj::insert_mut(q, k) {
                        x["name"] = json!(v);
                    }
                }),
                Some(Prompt::Group(i)) => change(app, |q| q["tracks"][i]["group"] = json!(v)),
                Some(Prompt::SaveDevicePatch(ch)) if !v.is_empty() => {
                    save_device_patch(app, p, ch, v)
                }
                Some(Prompt::RenameMacro(k, m)) => {
                    change(app, |q| crate::daw::fx_rack::rename(q, k, m, &v))
                }
                Some(Prompt::DrumKit) if !v.trim().is_empty() => {
                    drum_kit(app, v.trim().to_string())
                }
                Some(Prompt::SaveChain(k)) => match crate::daw::fx_rack::save(&p, k, &v) {
                    Ok(path) => crate::toast(
                        app,
                        &format!("Цепочка сохранена: {}", path.display()),
                        false,
                    ),
                    Err(e) => crate::toast(app, &e, true),
                },
                _ => show(app),
            }
        }
        "prompt-cancel" => {
            st(|x| x.prompt = None);
            show(app);
        }
        "range-toggle" => toggle_range(app, &p),
        "range-clear" => clear_range(app),
        "seek" => {
            let at = (xv as f64).max(0.0);
            let left_cycle = st(|x| {
                x.cursor = at;
                if x.song_mode && x.range.cycle().is_some_and(|span| !span.contains(at)) {
                    x.range.loop_on = false;
                    true
                } else {
                    false
                }
            });
            if left_cycle {
                update_song_loop();
            }
            if status().playing && song_mode() {
                send(Cmd::Play(at));
            }
            show(app);
        }
        "roll-import" => import_midi(app, None, MidiAction::Replace),
        "roll-drop" => {
            let lower = text.to_ascii_lowercase();
            if lower.ends_with(".mid") || lower.ends_with(".midi") {
                import_midi_at(app, Some(text.into()), MidiAction::Replace, 0.0);
            } else {
                crate::toast(
                    app,
                    "В пиано-ролл бросают MIDI. Звук — на канал стойки или в плейлист.",
                    false,
                );
            }
        }
        "rack-split" => {
            let lower = text.to_ascii_lowercase();
            if lower.ends_with(".mid") || lower.ends_with(".midi") {
                midi_drop::split(app, text.into(), None);
                app.invoke_daw_show_window(s("rack"));
            } else {
                crate::toast(
                    app,
                    "Отпусти звук над каналом стойки — он станет его сэмплом.",
                    false,
                );
            }
        }
        "kb-on" => {
            let ch = st(|x| x.chan);
            let fresh = st(|x| {
                if x.held.contains(&a) {
                    false
                } else {
                    x.held.push(a);
                    true
                }
            });
            if fresh && (0..128).contains(&a) {
                send(Cmd::KeyOn(ch, a as u8, 100));
            }
        }
        "kb-off" => {
            let ch = st(|x| x.chan);
            st(|x| x.held.retain(|k| *k != a));
            if (0..128).contains(&a) {
                send(Cmd::KeyOff(ch, a as u8));
            }
        }
        "key" => key(app, text, a),
        "export" => open_deliver(app, None, false),
        "export-range" => {
            if let Some(span) = st(|x| x.range.span) {
                open_deliver(app, Some(span), false);
            }
        }
        "undo" => undo(app, true),
        "redo" => undo(app, false),
        "save-now" => crate::music::save_forced(app, &client()),
        _ => {}
    }
}
