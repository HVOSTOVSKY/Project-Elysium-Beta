
use super::*;

pub(super) fn menu_pick(app: &AppWindow, i: usize) {
    let Some((m, items)) = st(|x| x.menu.take()) else {
        return;
    };
    let label = items.get(i).cloned().unwrap_or_default();
    let p = PIECE.lock().unwrap()["piece"].clone();
    match m {
        Menu::Main => match i {
            0 => open_deliver(app, None, false),
            1 => open_deliver(app, None, true),
            2 => export_arrangement_midi(app),
            3 => act(app, "pat-add", 0, 0, 0.0, ""),
            4 => undo(app, true),
            5 => undo(app, false),
            6 => {
                st(|x| x.lib = pj::library());
                show(app);
                use std::sync::atomic::{AtomicBool, Ordering};
                static REFRESHING: AtomicBool = AtomicBool::new(false);
                if !REFRESHING.swap(true, Ordering::AcqRel) {
                    let weak = slint::ComponentHandle::as_weak(app);
                    std::thread::spawn(move || {
                        let res = crate::daw::starter::build(false);
                        REFRESHING.store(false, Ordering::Release);
                        if matches!(res, Ok(0)) {
                            return;
                        }
                        let _ = weak.upgrade_in_event_loop(move |app| {
                            match res {
                                Ok(n) => crate::toast(
                                    &app,
                                    &format!("«Стартовый набор» · добавлено сэмплов: {n}"),
                                    false,
                                ),
                                Err(e) => {
                                    crate::toast(&app, &format!("Набор не собран: {e}"), true)
                                }
                            }
                            st(|x| x.lib = pj::library());
                            show(&app);
                        });
                    });
                }
            }
            7 => open_device_menu(app, true),
            8 => open_device_menu(app, false),
            9 => {
                crate::daw::audio_win::open(app);
                app.set_daw_menu_open(false);
            }
            10 => act(app, "auto-last", 0, 0, 0.0, ""),
            11 => auto_clip(app, "tempo"),
            _ => app.invoke_music_back(),
        },
        Menu::Pattern => match i {
            0 => act(app, "pat-add", 0, 0, 0.0, ""),
            1 => {
                let src = st(|x| x.pat);
                let mut id = 0;
                change(app, |q| id = pj::add_pattern(q, Some(src)));
                act(app, "pat-select", id as i32, 0, 0.0, "");
            }
            2 => act(app, "rename-pattern", 0, 0, 0.0, ""),
            3 | 4 => {
                let id = st(|x| x.pat);
                let bpb = bar_of(&p);
                let d = if i == 3 { bpb } else { -bpb };
                change(app, |q| {
                    let cur = pj::pattern_beats(q, id);
                    if let Some(pt) = pj::pattern_mut(q, id) {
                        pt["beats"] = json!((cur + d).max(bpb));
                    }
                });
            }
            _ => {
                let id = st(|x| x.pat);
                if p["patterns"].as_array().map(|a| a.len()).unwrap_or(0) > 1 {
                    change(app, |q| pj::delete_pattern(q, id));
                } else {
                    crate::toast(
                        app,
                        "Последний паттерн не удаляю — в проекте должен быть хоть один.",
                        false,
                    );
                    show(app);
                }
            }
        },
        Menu::SnapPl => {
            st(|x| x.pl_snap = SNAPS[i.min(SNAPS.len() - 1)].1);
            show(app);
        }
        Menu::SnapRoll => {
            st(|x| {
                x.roll_snap = match SNAPS[i.min(SNAPS.len() - 1)].1 {
                    -2.0 => -3.0,
                    v => v,
                }
            });
            show(app);
        }
        Menu::Group => {
            st(|x| x.filter = if i == 0 { String::new() } else { label });
            show(app);
        }
        Menu::RollChan => act(app, "ch-sel", i as i32, 0, 0.0, ""),
        Menu::Pad(ch, k) => match i {
            0 => {
                st(|x| x.pad_pick = Some((ch, k)));
                open_menu(app, Menu::AddSampler(None), lib_items());
            }
            1 => set_pad(app, ch, k, |pd| {
                let g = pd["choke"].as_u64().unwrap_or(0);
                pd["choke"] = json!(if g > 0 { 0 } else { 1 });
            }),
            2 => set_pad(app, ch, k, |pd| {
                pd["name"] = json!("");
                pd["file"] = json!("");
            }),
            _ => {
                let pads: Vec<Value> = p["tracks"][ch]["sampler"]["pads"]
                    .as_array()
                    .cloned()
                    .unwrap_or_default();
                change(app, |q| {
                    let mut made = Vec::new();
                    for pd in &pads {
                        let f = txt(&pd["file"]);
                        made.push(
                            (!f.is_empty())
                                .then(|| pj::add_channel(q, &txt(&pd["name"]), "сэмплер", &f)),
                        );
                    }
                    for pt in q["patterns"].as_array_mut().into_iter().flatten() {
                        for n in pt["notes"].as_array_mut().into_iter().flatten() {
                            if n["track"].as_u64() != Some(ch as u64) {
                                continue;
                            }
                            let k =
                                n["pitch"].as_i64().unwrap_or(0) - crate::daw::pads::ROOT as i64;
                            if let Some(Some(to)) =
                                usize::try_from(k).ok().and_then(|k| made.get(k))
                            {
                                n["track"] = json!(to);
                                n["pitch"] = json!(60);
                            }
                        }
                    }
                });
            }
        },
        Menu::AddChannel => match i {
            0 => open_menu(app, Menu::AddSampler(None), lib_items()),
            1 => {
                if let Some(path) = rfd::FileDialog::new()
                    .set_title("Сэмпл")
                    .add_filter("WAV", &["wav"])
                    .pick_file()
                {
                    let name = path
                        .file_stem()
                        .map(|n| n.to_string_lossy().into_owned())
                        .unwrap_or_default();
                    let v = path.to_string_lossy().into_owned();
                    change(app, |q| {
                        pj::add_channel(q, &name, "сэмплер", &v);
                    });
                } else {
                    show(app);
                }
            }
            2 => change(app, |q| {
                pj::add_channel(q, "Элиза-синт", "синт", "");
            }),
            3 => open_menu(
                app,
                Menu::Instrument(None),
                faust::NATIVE
                    .iter()
                    .map(|(_, name)| name.to_string())
                    .collect(),
            ),
            4 => pick_vst(app, None),
            5 => {
                let mut made = None;
                change(app, |q| {
                    let ch = pj::add_channel(q, "Пэды", "сэмплер", "");
                    q["tracks"][ch]["sampler"] =
                        json!({ "pads": crate::daw::pads::default_pads() });
                    if let Err(e) = crate::daw::pads::apply(&mut q["tracks"][ch]) {
                        eprintln!("пэды: {e}");
                    }
                    made = Some(ch);
                });
                if let Some(ch) = made {
                    act(app, "ch-btn", ch as i32, 0, 0.0, "");
                }
            }
            _ => {
                let g = GM[(i - 6).min(GM.len() - 1)];
                change(app, |q| {
                    pj::add_channel(q, &capitalize(g), g, "");
                });
            }
        },
        Menu::AddSampler(target) => {
            let Some(path) = st(|x| x.lib.get(i).cloned()) else {
                return show(app);
            };
            if let Some((ch, k)) = st(|x| x.pad_pick.take()) {
                let p2 = path.clone();
                set_pad(app, ch, k, |pd| {
                    pd["name"] = json!(crate::daw::pads::name_of(&p2));
                    pd["file"] = json!(p2);
                });
                return;
            }
            let name = std::path::Path::new(&path)
                .file_stem()
                .map(|n| n.to_string_lossy().into_owned())
                .unwrap_or_default();
            change(app, |q| match target {
                Some(ch) => {
                    q["tracks"][ch]["instrument"] = json!("сэмплер");
                    q["tracks"][ch]["sample"] = json!(path);
                    if !q["tracks"][ch]["sampler"].is_object() {
                        q["tracks"][ch]["sampler"] = json!({ "fixed": true });
                    }
                }
                None => {
                    pj::add_channel(q, &name, "сэмплер", &path);
                }
            });
        }
        Menu::Replace(ch) => match i {
            0 => open_menu(app, Menu::AddSampler(Some(ch)), lib_items()),
            1 => change(app, |q| q["tracks"][ch]["instrument"] = json!("синт")),
            2 => open_menu(
                app,
                Menu::Instrument(Some(ch)),
                faust::NATIVE
                    .iter()
                    .map(|(_, name)| name.to_string())
                    .collect(),
            ),
            3 => pick_vst(app, Some(ch)),
            _ => {
                let g = GM[(i - 4).min(GM.len() - 1)];
                change(app, |q| q["tracks"][ch]["instrument"] = json!(g));
            }
        },
        Menu::Instrument(ch) => {
            let Some(&(id, _)) = faust::NATIVE.get(i) else {
                return show(app);
            };
            add_device(app, ch, id);
        }
        Menu::Vst(ch) => {
            if label.is_empty() {
                return show(app);
            }
            change(app, |q| {
                let k = ch.unwrap_or_else(|| pj::add_channel(q, &label, "vst", ""));
                q["tracks"][k]["instrument"] = json!("vst");
                q["tracks"][k]["vst"] = json!({"plugin": label, "params": {}});
            });
        }
        Menu::Preset(ch, items) => {
            let Some(item) = items.get(i) else {
                return show(app);
            };
            apply_device_patch(app, ch, i, item);
        }
        Menu::RollEdit => {
            if let Some((command, _)) = ROLL_EDITS.get(i) {
                key(app, command, 1);
            }
            show(app);
        }
        Menu::RollTools => roll_tool(app, i),
        Menu::DeviceChoice(id, values) => {
            if let Some(value) = values.get(i) {
                knob(app, &id, *value, true);
            }
        }
        Menu::DeviceAuto(ch, id, key, value) => {
            let target = format!("ely:{ch}:{id}:{key}");
            let len = bar_of(&p);
            let start = pj::snap_floor(cursor(), snap_val(&p, st(|x| x.pl_snap)));
            let lane = p["clips"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(|c| c["lane"].as_u64())
                .max()
                .map_or(0, |v| v + 1);
            let mut index = 0;
            change(app, |q| {
                let clips = pj::arr(q, "clips");
                index = clips.len();
                clips.push(json!({"start": start, "lane": lane, "beats": len,
                    "auto": {"target": target, "points": [[0.0, value], [len, value]]}}));
            });
            open_automation(app, index);
        }
        Menu::Channel(ch) => {
            let pid = st(|x| x.pat);
            let count = ((pj::pattern_beats(&p, pid) / pj::STEP).round() as usize).max(4);
            let rt = |f: &dyn Fn(&mut Value)| change(app, |q| f(q));
            use crate::daw::rack_tools as rk;
            let sub = |items: &[&str]| {
                open_menu(
                    app,
                    Menu::Channel(ch),
                    items.iter().map(|x| x.to_string()).collect(),
                )
            };
            let notes_of = |q: &Value| -> Vec<Value> {
                pattern(q, pid)
                    .and_then(|pt| pt["notes"].as_array().cloned())
                    .unwrap_or_default()
                    .into_iter()
                    .filter(|n| n["track"].as_u64() == Some(ch as u64))
                    .collect()
            };
            let clear = |q: &mut Value| {
                if let Some(pt) = pj::pattern_mut(q, pid) {
                    pj::arr(pt, "notes").retain(|n| n["track"].as_u64() != Some(ch as u64));
                }
            };
            match label.as_str() {
                "Мелодия ▸" => sub(&CHANNEL_MELODY),
                "Шаги ▸" => sub(&CHANNEL_STEPS),
                "Инструмент ▸" => sub(&CHANNEL_INST),
                "Канал ▸" => sub(&CHANNEL_MISC),
                "Копировать мелодию" | "Вырезать мелодию" => {
                    let got = notes_of(&p);
                    if got.is_empty() {
                        return crate::toast(app, "У канала нет нот в этом паттерне.", false);
                    }
                    let n = got.len();
                    st(|x| x.note_buf = got);
                    if label == "Вырезать мелодию" {
                        st(|x| x.sel_notes.clear());
                        change(app, clear);
                    }
                    crate::toast(app, &format!("Мелодия в буфере: нот {n}."), false);
                }
                "Вставить мелодию" => {
                    let buf = st(|x| x.note_buf.clone());
                    if buf.is_empty() {
                        return crate::toast(
                            app,
                            "Буфер мелодии пуст: сначала «Копировать мелодию» у канала.",
                            false,
                        );
                    }
                    st(|x| x.sel_notes.clear());
                    change(app, |q| {
                        clear(q);
                        let bar = bar_of(q);
                        let end = buf
                            .iter()
                            .map(|n| {
                                n["start"].as_f64().unwrap_or(0.0)
                                    + n["dur"].as_f64().unwrap_or(0.0)
                            })
                            .fold(0.0f64, f64::max);
                        if let Some(pt) = pj::pattern_mut(q, pid) {
                            let cur = pt["beats"].as_f64().unwrap_or(bar * 4.0);
                            pt["beats"] = json!(cur.max((end / bar).ceil() * bar));
                            pj::arr(pt, "notes").extend(buf.iter().map(|n| {
                                let mut n = n.clone();
                                n["track"] = json!(ch);
                                n
                            }));
                        }
                    });
                }
                "Очистить мелодию" => {
                    st(|x| x.sel_notes.clear());
                    change(app, clear);
                }
                "Импорт MIDI…" => {
                    st(|x| x.chan = ch);
                    import_midi(app, None, MidiAction::Replace);
                }
                "Пиано-ролл" => act(app, "ch-roll", ch as i32, 0, 0.0, ""),
                "Переименовать…" => open_prompt(
                    app,
                    Prompt::RenameChannel(ch),
                    "Имя канала",
                    &txt(&p["tracks"][ch]["name"]),
                ),
                "Цвет…" => open_menu(
                    app,
                    Menu::ChanColor(ch),
                    lanes::COLORS.iter().map(|c| c.0.to_string()).collect(),
                ),
                "Заменить инструмент ▸" => {
                    open_menu(app, Menu::Replace(ch), replace_items())
                }
                "Сэмпл ▸" => open_menu(app, Menu::AddSampler(Some(ch)), lib_items()),
                "Клонировать" => change(app, |q| {
                    pj::clone_channel(q, ch);
                }),
                "На свободную вставку (Ctrl+L)" => change(app, |q| {
                    pj::route_free(q, ch);
                }),
                "Группа…" => open_prompt(
                    app,
                    Prompt::Group(ch),
                    "Группа канала (фильтр стойки)",
                    &txt(&p["tracks"][ch]["group"]),
                ),
                "Вверх" if ch > 0 => change(app, |q| pj::swap_channels(q, ch, ch - 1)),
                "Вниз" => change(app, |q| pj::swap_channels(q, ch, ch + 1)),
                "Заморозить (в WAV)" => {
                    if crate::daw::freeze::is_frozen(&p["tracks"][ch]) {
                        return crate::toast(app, "Канал уже заморожен.", false);
                    }
                    crate::toast(app, "Замораживаю канал: рендер в фоне…", false);
                    let weak = slint::ComponentHandle::as_weak(app);
                    let snapshot = p.clone();
                    std::thread::spawn(move || {
                        let res = crate::daw::freeze::render(&snapshot, ch);
                        let _ = weak.upgrade_in_event_loop(move |app| match res {
                            Ok((path, beats)) => {
                                if !app.get_music_piece().open {
                                    return;
                                }
                                if st(|state| state.work.is_some())
                                    || !freeze_target(&snapshot, &PIECE.lock().unwrap()["piece"], ch)
                                {
                                    return crate::toast(&app, "Проект изменился. Заморозка не применена.", true);
                                }
                                change(&app, |q| crate::daw::freeze::mark(q, ch, &path, beats));
                                crate::toast(&app, "Канал заморожен: играет WAV, синт не считается. «Разморозить» вернёт правку.", false);
                            }
                            Err(e) => crate::toast(&app, &format!("Заморозка не вышла: {e}"), true),
                        });
                    });
                }
                "Разморозить" => {
                    if !crate::daw::freeze::is_frozen(&p["tracks"][ch]) {
                        return crate::toast(app, "Канал не заморожен.", false);
                    }
                    change(app, |q| crate::daw::freeze::unfreeze(q, ch));
                    crate::toast(app, "Канал разморожен: снова живой инструмент.", false);
                }
                "Заполнить каждый 2-й шаг" => {
                    rt(&|q| rk::fill(q, pid, ch, count, 2))
                }
                "Заполнить каждый 4-й шаг" => {
                    rt(&|q| rk::fill(q, pid, ch, count, 4))
                }
                "Заполнить каждый 8-й шаг" => {
                    rt(&|q| rk::fill(q, pid, ch, count, 8))
                }
                "Сдвинуть шаги влево" => rt(&|q| rk::shift(q, pid, ch, count, -1)),
                "Сдвинуть шаги вправо" => {
                    rt(&|q| rk::shift(q, pid, ch, count, 1))
                }
                "Обратить шаги" => rt(&|q| rk::invert(q, pid, ch, count)),
                "Случайный ритм" => {
                    let seed = std::time::SystemTime::now()
                        .duration_since(std::time::UNIX_EPOCH)
                        .map(|d| d.subsec_nanos())
                        .unwrap_or(7);
                    rt(&|q| rk::random(q, pid, ch, count, seed));
                }
                "Очистить шаги" => rt(&|q| rk::fill(q, pid, ch, count, 0)),
                "Удалить канал" => {
                    st(|x| x.settings = None);
                    change(app, |q| pj::delete_channel(q, ch));
                }
                _ => show(app),
            }
        }
        Menu::ChanColor(ch) => change(app, |q| {
            if let (Some(t), Some((_, c))) = (q["tracks"].get_mut(ch), lanes::COLORS.get(i)) {
                t["color"] = json!(format!("#{c:06x}"));
            }
        }),
        Menu::Clip(c) => match label.as_str() {
            "В чистовик: выделенный отрезок (без выделения — весь)" =>
            {
                let span = st(|x| x.range.span)
                    .map(|sp| sp.pair())
                    .unwrap_or((f64::MIN, f64::MAX));
                let tempo = p["tempo"].as_f64().unwrap_or(120.0);
                let xf = crate::daw::comp::XF_SECS * tempo / 60.0;
                let mut said = Ok(0);
                change(app, |q| {
                    let g = q["clips"][c]["take_group"].as_u64().unwrap_or(0);
                    let base = q["clips"][c]["name"]
                        .as_str()
                        .unwrap_or("Запись")
                        .rsplit(" · ")
                        .next()
                        .unwrap_or("Запись")
                        .to_string();
                    pj::ensure(q);
                    let have = q["playlist"]["tracks"]
                        .as_array()
                        .and_then(|t| t.iter().position(|l| l["comp_group"].as_u64() == Some(g)));
                    let lane = match have {
                        Some(l) => l,
                        None => {
                            let lanes_of: Vec<u64> = q["clips"]
                                .as_array()
                                .into_iter()
                                .flatten()
                                .filter(|x| x["take_group"].as_u64() == Some(g))
                                .filter_map(|x| x["lane"].as_u64())
                                .collect();
                            let head = lanes_of.iter().copied().min().unwrap_or(0) as usize;
                            let last = lanes_of.iter().copied().max().unwrap_or(0) as usize;
                            lanes::insert(q, head);
                            let tracks = pj::arr(&mut q["playlist"], "tracks");
                            tracks[head] =
                                json!({"name": format!("{base} · чистовик"), "comp_group": g});
                            for l in head + 1..=last + 1 {
                                if let Some(t) = tracks.get_mut(l) {
                                    t["child"] = json!(true);
                                }
                            }
                            head
                        }
                    };
                    said = crate::daw::comp::put(pj::arr(q, "clips"), c, span, lane as u64, xf);
                });
                match said {
                    Ok(_) => crate::toast(
                        app,
                        "Кусок в чистовике; дубли группы приглушены, стыки — с кроссфейдом.",
                        false,
                    ),
                    Err(e) => crate::toast(app, &e, true),
                }
            }
            "Выбрать этот дубль" => change(app, |q| {
                let g = q["clips"][c]["take_group"].clone();
                for (k, clip) in pj::arr(q, "clips").iter_mut().enumerate() {
                    if clip["take_group"] == g {
                        clip["mute"] = json!(k != c);
                    }
                }
            }),
            "Удалить" => {
                st(|x| x.sel_clips.clear());
                change(app, |q| {
                    pj::arr(q, "clips").remove(c);
                });
            }
            "Заглушить / включить" => change(app, |q| {
                let m = q["clips"][c]["mute"].as_bool() == Some(true);
                q["clips"][c]["mute"] = json!(!m);
            }),
            "Дублировать дальше" => change(app, |q| {
                let mut n = q["clips"][c].clone();
                let len = clip_beats(q, &n);
                n["start"] = json!(n["start"].as_f64().unwrap_or(0.0) + len);
                pj::arr(q, "clips").push(n);
            }),
            "Сделать уникальным" => {
                let mut id = None;
                change(app, |q| id = pj::make_unique(q, c));
                if let Some(id) = id {
                    act(app, "pat-select", id as i32, 0, 0.0, "");
                }
            }
            "Разделить по каналам" => {
                let mut made = 0;
                change(app, |q| made = pj::split_by_channel(q, c));
                if made == 0 {
                    crate::toast(
                        app,
                        "В этом паттерне играет один канал — делить нечего.",
                        false,
                    );
                }
            }
            "Открыть в ролле" => {
                if let Some(pid) = p["clips"][c]["pattern"].as_i64() {
                    open_roll_for(app, &p, pid);
                }
            }
            "Редактировать точки" => open_automation(app, c),
            "Редактор лупа" => open_sample(app, c),
            "Переименовать паттерн…" => {
                if let Some(pid) = p["clips"][c]["pattern"].as_i64() {
                    st(|x| x.pat = pid);
                    act(app, "rename-pattern", 0, 0, 0.0, "");
                }
            }
            _ => show(app),
        },
        Menu::PatchAdd(path, idx) => {
            if let Some(&j) = idx.get(i) {
                let (kind, key, _) = FX[j];
                let mut pv = json!({});
                for sp in fx_params(kind) {
                    pv[sp.key] = json!(sp.def);
                }
                change(app, |q| {
                    if let Some((chain, _)) = patch_slot(q, &path) {
                        chain.push(json!({ "type": key, "on": true, "mix": 1.0, "p": pv }));
                    }
                });
            }
        }
        Menu::MeterAt(marker) => change(app, |q| {
            if let Some(m) = q["playlist"]["markers"].get_mut(marker) {
                match METERS.get(i.wrapping_sub(1)) {
                    Some((n, d)) => m["meter"] = json!([n, d]),
                    None => {
                        if let Some(o) = m.as_object_mut() {
                            o.remove("meter");
                        }
                    }
                }
            }
        }),
        Menu::Marker(marker) => match i {
            0 => act(app, "marker-jump", marker as i32, 0, 0.0, ""),
            4 => {
                let mut items = vec!["Без смены размера".to_string()];
                items.extend(METERS.iter().map(|(n, d)| format!("{n}/{d}")));
                open_menu(app, Menu::MeterAt(marker), items)
            }
            1 => {
                let name = txt(&p["playlist"]["markers"][marker]["name"]);
                open_prompt(app, Prompt::RenameMarker(marker), "Имя части", &name);
            }
            2 => {
                let at = cursor().clamp(0.0, timeline::MARKER_MAX_BEAT);
                if timeline::marker_at(&p, at).is_some_and(|i| i != marker) {
                    show(app);
                    return crate::toast(app, "В позиции курсора уже есть метка.", false);
                }
                change(app, |q| {
                    if let Some(value) = q["playlist"]["markers"].get_mut(marker) {
                        value["beat"] = json!(at);
                    }
                });
            }
            3 => change(app, |q| {
                let markers = pj::arr(&mut q["playlist"], "markers");
                if marker < markers.len() {
                    markers.remove(marker);
                }
            }),
            _ => show(app),
        },
        Menu::Lane(l) => lanes::pick(app, &p, l, i),
        Menu::LaneColor(l) => lanes::pick_color(app, l, i),
        Menu::LaneIcon(l) => lanes::pick_icon(app, l, i),
        Menu::LaneHeight(l) => lanes::pick_height(app, l, i),
        Menu::SlotPick(k, slot) => {
            if FX_GROUPS.get(i) == Some(&"VST3") {
                let names = browser::vst_names();
                if names.is_empty() {
                    return crate::toast(
                        app,
                        "VST3 не найдены: положи их в $ELY_HOME/music/vst.",
                        true,
                    );
                }
                return open_menu(app, Menu::SlotVst(k, slot, names.clone()), names);
            }
            let (items, idx) = fx_group_items(i);
            open_menu(app, Menu::SlotPickIn(k, slot, idx), items);
        }
        Menu::SlotVst(k, slot, names) => {
            if let Some(name) = names.get(i) {
                let mut at = slot;
                change(app, |q| {
                    if let Some(v) = pj::insert_mut(q, k) {
                        let fx = pj::arr(v, "fx");
                        let item = json!({ "type": "vst3", "plugin": name, "on": true, "mix": 1.0, "p": {} });
                        if slot < fx.len() {
                            fx[slot] = item
                        } else {
                            fx.push(item);
                            at = fx.len() - 1;
                        }
                    }
                });
                st(|x| x.sel_slot = at);
                act(app, "slot", at as i32, 0, 0.0, "");
            }
        }
        Menu::SlotPickIn(k, slot, idx) => {
            if let Some(&j) = idx.get(i) {
                let (_, key, _) = FX[j];
                let at = insert_effect(app, k, slot, key);
                st(|x| {
                    x.sel_slot = at;
                    if !x.fx_wins.contains(&(k, at)) {
                        x.fx_wins.push((k, at));
                    }
                });
                show(app);
            }
        }
        Menu::SlotProfile(k, slot, kind) => {
            if let Some((_, values)) = model::fx_presets(kind).get(i) {
                change(app, |q| {
                    if let Some(fx) = pj::insert_mut(q, k).and_then(|v| v["fx"].get_mut(slot))
                        && fx["type"].as_str().and_then(model::fx_kind) == Some(kind)
                    {
                        let old = fx["p"].clone();
                        fx["p"] = Value::Object(
                            model::fx_params(kind)
                                .iter()
                                .map(|spec| {
                                    let v = values
                                        .iter()
                                        .find(|(key, _)| *key == spec.key)
                                        .map(|(_, v)| json!(v))
                                        .or_else(|| {
                                            crate::daw::fx_presets::ROUTING
                                                .contains(&spec.key)
                                                .then(|| old[spec.key].clone())
                                                .filter(|v| !v.is_null())
                                        })
                                        .unwrap_or_else(|| json!(spec.def));
                                    (spec.key.into(), v)
                                })
                                .collect(),
                        );
                    }
                });
            }
        }
        Menu::Slot(k, slot) => match i {
            0 => open_menu(app, Menu::SlotPick(k, slot), fx_items()),
            1 => act(app, "slot-on", slot as i32, 0, 0.0, ""),
            2 | 3 => change(app, |q| {
                if let Some(v) = pj::insert_mut(q, k) {
                    let fx = pj::arr(v, "fx");
                    let to = if i == 2 {
                        slot.checked_sub(1)
                    } else {
                        Some(slot + 1).filter(|t| *t < fx.len())
                    };
                    if let Some(t) = to {
                        fx.swap(slot, t);
                        st(|x| x.sel_slot = t);
                    }
                }
            }),
            _ => change(app, |q| {
                if let Some(v) = pj::insert_mut(q, k) {
                    let fx = pj::arr(v, "fx");
                    if slot < fx.len() {
                        fx.remove(slot);
                    }
                }
            }),
        },
        Menu::ClipInsert(clip) => {
            if (i == 0 || !pj::insert(&p, i).is_null()) && p["clips"][clip]["path"].is_string() {
                change(app, |q| q["clips"][clip]["insert"] = json!(i));
            }
        }
        Menu::Insert(k) => match i {
            0 if k > 0 => open_prompt(
                app,
                Prompt::RenameInsert(k),
                "Имя вставки",
                &txt(&pj::insert(&p, k)["name"]),
            ),
            1 => {
                let ch = st(|x| x.chan);
                change(app, |q| q["tracks"][ch]["insert"] = json!(k));
            }
            2 if k > 0 => act(app, "to-master", k as i32, 0, 0.0, ""),
            3 if k > 0 => {
                st(|x| x.sel_ins = 0);
                change(app, |q| pj::delete_insert(q, k));
            }
            4 if k > 0 => {
                let n = pj::n_inserts(&p);
                let targets: Vec<usize> = (1..=n).filter(|&g| g != k).collect();
                let labels = targets
                    .iter()
                    .map(|&g| {
                        let name = txt(&pj::insert(&p, g)["name"]);
                        if name.is_empty() {
                            format!("Вставка {g}")
                        } else {
                            format!("{g} · {name}")
                        }
                    })
                    .collect();
                open_menu(app, Menu::GroupTo(k, targets), labels);
            }
            5 => open_prompt(
                app,
                Prompt::SaveChain(k),
                "Имя цепочки",
                &txt(&pj::insert(&p, k)["name"]),
            ),
            6 => {
                let list = crate::daw::fx_rack::chains();
                if list.is_empty() {
                    crate::toast(
                        app,
                        "Сохранённых цепочек пока нет (папка music/chains).",
                        false,
                    );
                    return show(app);
                }
                let labels = list.iter().map(|(n, _)| n.clone()).collect();
                open_menu(
                    app,
                    Menu::LoadChain(k, list.into_iter().map(|(_, p)| p).collect()),
                    labels,
                );
            }
            _ => show(app),
        },
        Menu::Macro(k, m) => match i {
            0 => {
                let last = st(|x| x.last_knob.clone());
                let mut said = Ok(String::new());
                change(app, |q| said = crate::daw::fx_rack::link(q, k, m, &last));
                match said {
                    Ok(t) => crate::toast(app, &t, false),
                    Err(e) => crate::toast(app, &e, true),
                }
            }
            1 => change(app, |q| crate::daw::fx_rack::unlink_all(q, k, m)),
            2 => open_prompt(
                app,
                Prompt::RenameMacro(k, m),
                "Имя макро",
                &crate::daw::fx_rack::list(&p, k)[m.min(crate::daw::fx_rack::MACROS - 1)].0,
            ),
            _ => show(app),
        },
        Menu::LoadChain(k, files) => {
            if let Some(path) = files.get(i) {
                let mut err = None;
                change(app, |q| err = crate::daw::fx_rack::load(q, k, path).err());
                if let Some(e) = err {
                    crate::toast(app, &e, true);
                }
            } else {
                show(app);
            }
        }
        Menu::GroupTo(k, targets) => {
            if let Some(&g) = targets.get(i) {
                change(app, |q| pj::route_to_group(q, k, g));
            } else {
                show(app);
            }
        }
        Menu::Chord(chords) => {
            let Some(notes) = chords.get(i) else {
                return show(app);
            };
            let shape: Vec<i64> = notes
                .iter()
                .map(|&n| n as i64 - notes.first().copied().unwrap_or(0) as i64)
                .collect();
            let name = label
                .trim_start_matches("Штамп: ")
                .split(" · ")
                .next()
                .unwrap_or("")
                .to_string();
            st(|x| x.stamp = (!shape.is_empty()).then(|| (name.clone(), shape)));
            app.set_daw_roll_stamp(s(if notes.is_empty() {
                String::new()
            } else {
                name
            }));
            show(app);
        }
        Menu::Edison(clip) => {
            if let Some((_, op)) = crate::daw::edison::MENU.get(i) {
                edison(app, &p, clip, *op);
            }
        }
        Menu::RollScale => {
            if i < 3 {
                st(|x| x.roll_scale = i as i32);
                app.set_daw_roll_key(vm(harmony::key_rows(&crate::daw::shelf::active_key(&p))));
                app.set_daw_roll_scale(i as i32);
            } else {
                act(app, "key-menu", 0, 0, 0.0, "");
            }
        }
        Menu::ScaleRoot => open_menu(
            app,
            Menu::ScaleKind(i),
            harmony::SCALES
                .iter()
                .map(|(_, name, _, _)| format!("{} · {name}", harmony::ROOTS[i % 12]))
                .collect(),
        ),
        Menu::ScaleKind(root) => {
            let key = harmony::key_of(root, i);
            change(app, |q| {
                q["key"] = json!(key);
                q["key_lock"] = json!(true);
            });
        }
        Menu::SongKey(from_notes, keys) => {
            let Some(key) = keys.get(i).cloned() else {
                return show(app);
            };
            if key.is_empty() {
                return open_menu(
                    app,
                    Menu::ScaleRoot,
                    harmony::ROOTS
                        .iter()
                        .map(|r| format!("Тоника {r}"))
                        .collect(),
                );
            }
            let lock = !(from_notes && i == 0);
            change(app, |q| {
                q["key"] = json!(key);
                q["key_lock"] = json!(lock);
            });
        }
        Menu::AudioOut(names) => {
            choose_device(app, true, names.get(i).cloned().unwrap_or_default())
        }
        Menu::AudioIn(names) => {
            choose_device(app, false, names.get(i).cloned().unwrap_or_default())
        }
        Menu::Midi(target, tracks) => {
            let notes = tracks.get(i).cloned().unwrap_or_else(|| tracks.concat());
            put_midi(app, &target, notes);
        }
        Menu::Table(ch, osc) => {
            let t = TABLES[i.min(TABLES.len() - 1)];
            change(app, |q| {
                let key = if osc == 0 { "osc1" } else { "osc2" };
                if !q["tracks"][ch]["patch"].is_object() {
                    q["tracks"][ch]["patch"] = json!({});
                }
                if !q["tracks"][ch]["patch"][key].is_object() {
                    q["tracks"][ch]["patch"][key] = json!({});
                }
                q["tracks"][ch]["patch"][key]["table"] = json!(t);
            });
        }
    }
}


fn freeze_target(snapshot: &Value, current: &Value, ch: usize) -> bool {
    current["tracks"].get(ch).is_some_and(Value::is_object) && same_piece(snapshot, current)
}

#[test]
fn freeze_target_allows_only_the_same_score_and_save_acknowledgements() {
    let snapshot = json!({
        "id": "demo", "created": 1, "updated": 2,
        "tracks": [{"name": "Bass"}, {"name": "Lead"}],
        "patterns": [{"notes": [{"track": 0, "pitch": 48}]}]
    });
    let mut current = snapshot.clone();
    current["updated"] = json!(3);
    assert!(freeze_target(&snapshot, &current, 0));
    assert!(!freeze_target(&snapshot, &current, 2));
    for (field, value) in [
        ("id", json!("other")),
        ("created", json!(9)),
        ("tracks", json!([])),
        ("tracks", json!([{"name": "Lead"}, {"name": "Bass"}])),
        ("patterns", json!([{"notes": [{"track": 0, "pitch": 50}]}])),
    ] {
        let mut edited = current.clone();
        edited[field] = value;
        assert!(!freeze_target(&snapshot, &edited, 0), "{field}");
    }
}
