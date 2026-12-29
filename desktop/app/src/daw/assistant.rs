use std::cell::RefCell;
use std::collections::HashSet;
use std::sync::Arc;
use std::sync::atomic::{AtomicU64, Ordering};

use serde_json::{Value, json};
use slint::ComponentHandle;

use super::{
    engine::{self, Cmd},
    mastering,
    model::{self, Mode, Sample},
    project, voice as faust,
};
use crate::{AppWindow, DAssist, DBox, model as ui_model, s};

#[derive(Clone)]
pub(super) enum Target {
    Command(super::command_assistant::Scope),
    Sound(usize),
    Vocal {
        insert: usize,
        at: f64,
    },
    Arrange {
        span: super::timeline::Span,
        at: f64,
    },
    Midi {
        pattern: i64,
        channel: usize,
        selected: Vec<usize>,
        cursor: f64,
    },
    Master {
        mode: Mode,
        at: f64,
    },
    Producer {
        at: f64,
    },
    Mix,
}

struct Session {
    id: u64,
    snapshot: Value,
    target: Target,
    view: DAssist,
    result: Option<Proposal>,
}

pub(super) struct Proposal {
    pub piece: Value,
    pub notes: Option<(i64, usize, Vec<usize>)>,
    pub(super) a: Option<Arc<Sample>>,
    pub(super) b: Option<Arc<Sample>>,
    pub(super) text: String,
    pub(super) details: String,
    pub(super) warning: String,
    pub(super) picture: Option<(Vec<DBox>, Vec<DBox>)>,
}

thread_local! { static SESSION: RefCell<Option<Session>> = const { RefCell::new(None) }; }
static NEXT_ID: AtomicU64 = AtomicU64::new(1);

fn ui(app: &AppWindow, session: impl FnOnce(&mut Session)) {
    SESSION.with_borrow_mut(|slot| {
        if let Some(x) = slot {
            session(x);
            app.set_daw_assist(x.view.clone());
        }
    });
}

pub fn close(app: &AppWindow) {
    if SESSION.with_borrow_mut(Option::take).is_some() {
        engine::send(Cmd::Preview(None));
    }
    app.set_daw_assist(DAssist::default());
}

pub(super) fn open(app: &AppWindow, snapshot: Value, target: Target) {
    close(app);
    let (kind, title, subject, default) = match &target {
        Target::Command(_) => (
            6,
            "Проект",
            model::txt(&snapshot["title"]),
            "«Убавь бас на 3 дБ и сдвинь лид влево» или «Допиши мелодию на канале Лид».",
        ),
        Target::Producer { at } => {
            let bar = 1 + (at / model::beats_per_bar(&snapshot)).floor() as u64;
            (
                7,
                "Co-Producer",
                format!("{} · с такта {bar}", model::txt(&snapshot["title"])),
                "«Мрачный трэп 143: кит, ритм, 808 с бочкой, минорная гармония на 8 тактов» — Элиза соберёт и замерит.",
            )
        }
        Target::Vocal { insert, at } => {
            let name = model::txt(&project::insert(&snapshot, *insert)["name"]);
            let bar = 1 + (at / model::beats_per_bar(&snapshot)).floor() as u64;
            (
                5,
                "Вокальная цепочка",
                format!("Вставка {insert} · {name} / с такта {bar}"),
                "Пожелание необязательно. Например: смягчи шипящие, сохрани тихие окончания фраз.",
            )
        }
        Target::Arrange { span, at } => (
            4,
            "Аранжировка",
            format!(
                "{:.2}–{:.2} долей → курсор на {:.2}",
                span.start + 1.0,
                span.end + 1.0,
                at + 1.0
            ),
            "Например: возьми из выделенного фрагмента только бас и ударные для следующей секции.",
        ),
        Target::Sound(ch) => (
            1,
            "Дизайн звука",
            model::txt(&snapshot["tracks"][*ch]["name"]),
            "Например: сухой нейрофанк-бас, металлическая середина, короткая атака.",
        ),
        Target::Midi {
            pattern,
            channel,
            selected,
            ..
        } => {
            let name = model::txt(&snapshot["tracks"][*channel]["name"]);
            let scope = if selected.is_empty() {
                "канал паттерна".into()
            } else {
                format!("выделено нот: {}", selected.len())
            };
            let pat = model::pattern(&snapshot, *pattern)
                .map(|p| model::txt(&p["name"]))
                .unwrap_or_default();
            (
                2,
                "Мелодия и MIDI",
                format!("{name}  /  {pat}  /  {scope}"),
                "Например: сохрани мотив и сделай ответ во второй половине фразы.",
            )
        }
        Target::Mix => (
            8,
            "Сведение",
            format!(
                "{} · шины, баланс, посыл, мастер −14 LUFS",
                model::txt(&snapshot["title"])
            ),
            "Пожелание необязательно. Жанр — кнопками выше; можно добавить: «вокал громче», «темнее».",
        ),
        Target::Master { mode, at } => {
            let bar = 1 + (at / model::beats_per_bar(&snapshot)).floor() as u64;
            let mode = if matches!(mode, Mode::Song) {
                "Плейлист"
            } else {
                "Паттерн"
            };
            (
                3,
                "Мастеринг",
                format!("{mode}  /  с такта {bar}  /  до 12 секунд"),
                "Пожелание к звучанию (необязательно). Например: теплее и чуть уже.",
            )
        }
    };
    let view = DAssist {
        kind,
        title: s(title),
        subject: s(subject),
        placeholder: s(default),
        ..Default::default()
    };
    app.set_daw_assist(view.clone());
    SESSION.with_borrow_mut(|slot| {
        *slot = Some(Session {
            id: NEXT_ID.fetch_add(1, Ordering::Relaxed),
            snapshot,
            target,
            view,
            result: None,
        })
    });
}

pub(super) fn submit(app: &AppWindow, prompt: &str, profile: usize) {
    let prompt = prompt.trim();
    let request = SESSION.with_borrow_mut(|slot| {
        let x = slot.as_mut()?;
        if x.view.busy {
            return None;
        }
        if prompt.chars().count() > 1200 || (!matches!(x.view.kind, 3 | 5 | 8) && prompt.is_empty())
        {
            x.view.warning = s("Опиши задачу для Элизы (до 1200 знаков).");
            app.set_daw_assist(x.view.clone());
            return None;
        }
        x.result = None;
        x.view.ready = false;
        x.view.busy = true;
        x.view.summary = s("");
        x.view.warning = s("");
        x.view.details = s("");
        x.view.wave_a = ui_model(Vec::new());
        x.view.wave_b = ui_model(Vec::new());
        app.set_daw_assist(x.view.clone());
        Some((x.id, x.snapshot.clone(), x.target.clone()))
    });
    let Some((id, snapshot, target)) = request else {
        return;
    };
    engine::send(Cmd::Preview(None));
    let prompt = prompt.to_owned();
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let client = super::edit::client();
        let ask = |mode: &str, context| {
            client.render_music(json!({"action":"studio_proposal", "mode": mode, "prompt": prompt, "context": context}))
        };
        let output = propose(&snapshot, target, profile, &prompt, &ask);
        let _ = weak.upgrade_in_event_loop(move |app| {
            ui(&app, |x| {
                if x.id != id {
                    return;
                }
                x.view.busy = false;
                match output {
                    Ok(result) => {
                        x.view.ready = true;
                        x.view.can_apply = !super::edit::same_piece(&x.snapshot, &result.piece);
                        x.view.has_a = result.a.is_some();
                        x.view.has_b = result.b.is_some();
                        x.view.summary = s(&result.text);
                        x.view.details = s(&result.details);
                        x.view.warning = s(&result.warning);
                        let (a, b) = result
                            .picture
                            .clone()
                            .unwrap_or_else(|| (wave(&result.a), wave(&result.b)));
                        x.view.wave_a = ui_model(a);
                        x.view.wave_b = ui_model(b);
                        x.result = Some(result);
                    }
                    Err(e) => x.view.warning = s(e),
                }
            })
        });
    });
}

pub(super) fn preview(app: &AppWindow, after: bool) {
    let audio = SESSION.with_borrow(|slot| {
        let result = slot.as_ref()?.result.as_ref()?;
        if after {
            result.b.clone()
        } else {
            result.a.clone()
        }
    });
    if let Some(audio) = audio {
        crate::music::stop(app);
        engine::send(Cmd::Compare(audio));
    }
}

pub(super) fn take(current: &Value) -> Result<Option<Proposal>, String> {
    SESSION.with_borrow_mut(|slot| {
        let Some(x) = slot else { return Ok(None) };
        if !super::edit::same_piece(&x.snapshot, current) {
            return Err("Проект изменился. Открой Элизу заново для текущей версии.".into());
        }
        Ok(x.result
            .take()
            .filter(|p| !super::edit::same_piece(current, &p.piece)))
    })
}

fn wave(source: &Option<Arc<Sample>>) -> Vec<DBox> {
    let Some(audio) = source else {
        return Vec::new();
    };
    let chunk = audio.l.len().div_ceil(90).max(1);
    let count = audio.l.len().div_ceil(chunk).max(1) as f32;
    audio
        .l
        .chunks(chunk)
        .zip(audio.r.chunks(chunk))
        .enumerate()
        .map(|(i, (l, r))| {
            let size = l
                .iter()
                .chain(r)
                .map(|v| v.abs())
                .fold(0.0, f32::max)
                .sqrt()
                * 0.9;
            DBox {
                x: i as f32 / count,
                w: 0.58 / count,
                y: 0.5 - size / 2.0,
                h: size,
            }
        })
        .collect()
}

fn audition(
    p: &Value,
    ch: usize,
    notes: &[Value],
    from: f64,
    through: f64,
) -> Result<Sample, String> {
    let mut track = p["tracks"][ch].clone();
    track["insert"] = json!(0);
    track["mute"] = json!(false);
    track["volume"] = json!(0.8);
    track["pan"] = json!(0);
    let tempo = p["tempo"].as_f64().unwrap_or(120.0).clamp(20.0, 400.0);
    let notes: Vec<Value> = notes
        .iter()
        .map(|n| {
            let mut value = n.clone();
            value["track"] = json!(0);
            value["start"] = json!((n["start"].as_f64().unwrap_or(from) - from).max(0.0));
            value
        })
        .collect();
    let excerpt = json!({"tempo": tempo, "meter": p["meter"], "tracks": [track],
        "patterns":[{"id":1,"notes":notes,"beats":(through-from).max(1.0)}]});
    engine::audition_render(
        model::build(&excerpt, &Mode::Pattern(1), &[], &[]),
        0.0,
        (through - from + 1.5) * 60.0 / tempo,
    )
}

pub(super) type Ask<'a> = dyn Fn(&str, Value) -> Result<Value, String> + 'a;

pub(super) fn propose(
    snapshot: &Value,
    target: Target,
    profile: usize,
    prompt: &str,
    ask: &Ask<'_>,
) -> Result<Proposal, String> {
    match target {
        Target::Command(scope) => super::command_assistant::run(snapshot, &scope, prompt, ask),
        Target::Producer { at } => super::producer::run(snapshot, at, ask),
        Target::Sound(channel) => sound(snapshot, channel, prompt, ask),
        Target::Vocal { insert, at } => {
            super::vocal_assistant::propose(snapshot, insert, at, profile, prompt, ask)
        }
        Target::Arrange { span, at } => super::arrange_assistant::arrange(snapshot, span, at, ask),
        Target::Midi {
            pattern,
            channel,
            selected,
            cursor,
        } => midi(
            snapshot,
            pattern,
            channel,
            &selected,
            cursor,
            profile == 1,
            ask,
        ),
        Target::Master { mode, at } => master(snapshot, &mode, at, profile, prompt, ask),
        Target::Mix => {
            let genre = ["поп", "трэп", "электроника"][profile.min(2)];
            let got = super::automix::propose(snapshot, &format!("{genre} {prompt}"))?;
            let report = format!("{}\n{}", got.text, got.details);
            let _ = super::edit::client()
                .post("/api/notify", json!({"from": "studio", "text": report}));
            Ok(got)
        }
    }
}

fn sound(p: &Value, ch: usize, prompt: &str, ask: &Ask<'_>) -> Result<Proposal, String> {
    let device = &p["tracks"][ch]["ely"];
    let id = device["id"]
        .as_str()
        .filter(|id| faust::is_native(id))
        .ok_or("Выбери встроенный синтезатор.")?;
    let specs = faust::specs(id);
    let display = faust::NATIVE
        .iter()
        .find(|(key, _)| *key == id)
        .map_or(id, |(_, name)| *name);
    let words = prompt.to_lowercase();
    let words: HashSet<_> = words
        .split(|c: char| !c.is_alphanumeric() && c != '_')
        .filter(|w| !w.is_empty())
        .collect();
    let mut visible: Vec<_> = specs.iter().filter(|sp| !sp.hidden).collect();
    visible.sort_by_cached_key(|sp| {
        let key = sp.key.as_str();
        let label = format!("{} {}", sp.group, sp.name).to_lowercase();
        let relevant = label.split_whitespace().any(|w| words.contains(w))
            || [
                ("ревер", "rv_"),
                ("эхо", "dl_"),
                ("диле", "dl_"),
                ("хорус", "ch_"),
                ("бас", "sub_"),
                ("фильтр", "f1_"),
                ("дист", "dist_"),
                ("компресс", "cmp_"),
                ("фейзер", "ph_"),
                ("панч", "fx_color_"),
                ("атак", "fx_color_"),
                ("середин", "fx_color_"),
                ("сатурац", "fx_color_"),
                ("punch", "fx_color_"),
                ("saturation", "fx_color_"),
                ("attack", "fx_color_"),
                ("mids", "fx_color_"),
            ]
            .iter()
            .any(|(term, part)| {
                words.iter().any(|word| word.starts_with(*term)) && key.contains(*part)
            });
        (
            !words.contains(key),
            !relevant,
            key.starts_with("fx2_"),
            key.starts_with("fx_"),
            key.starts_with('m') && key.as_bytes().get(1).is_some_and(u8::is_ascii_digit),
        )
    });
    let mut controls = Vec::new();
    let mut remaining = 15000usize;
    for sp in visible.into_iter().take(160) {
        let value = (device["params"][&sp.key]
            .as_f64()
            .unwrap_or(f64::from(sp.init)) as f32)
            .clamp(sp.min, sp.max);
        let mut label = format!("{} / {} {}", sp.group, sp.name, sp.unit);
        if !sp.menu.is_empty() {
            for (v, name) in &sp.menu {
                if label.chars().count() > 110 {
                    label.push('…');
                    break;
                }
                label.push_str(&format!(" {v}={name}"));
            }
        }
        let row = json!([
            sp.key,
            label.chars().take(155).collect::<String>(),
            sp.min,
            sp.max,
            value
        ]);
        let Some(rest) = remaining.checked_sub(row.to_string().chars().count() + 1) else {
            break;
        };
        remaining = rest;
        controls.push(row);
    }
    let response = ask(
        "sound",
        json!({"instrument":display,"controls":controls,"bpm":p["tempo"]}),
    )?;
    let mut after = p.clone();
    let values = response["params"]
        .as_object()
        .ok_or("Элиза не вернула ручки синтезатора.")?;
    let mut names = Vec::new();
    for (key, raw) in values {
        let sp = specs
            .iter()
            .find(|sp| sp.key == *key && !sp.hidden)
            .ok_or("Элиза указала неизвестную ручку.")?;
        let lo = f64::from(sp.min);
        let hi = f64::from(sp.max);
        let v = raw
            .as_f64()
            .filter(|v| v.is_finite() && *v >= lo - 1e-6 && *v <= hi + 1e-6)
            .ok_or("Параметр Элизы вне диапазона синтезатора.")?
            .clamp(lo, hi);
        let v = if sp.step >= 1.0 || sp.button {
            (lo + ((v - lo) / f64::from(sp.step.max(1.0))).round() * f64::from(sp.step.max(1.0)))
                .clamp(lo, hi)
        } else {
            v
        };
        let old = device["params"][key].as_f64().unwrap_or(f64::from(sp.init));
        if (v - old).abs() < 1e-6 {
            continue;
        }
        after["tracks"][ch]["ely"]["params"][key] = json!(v);
        names.push(format!("{} {:.2} → {:.2}", sp.name, old, v));
    }
    if names.is_empty() {
        return Err("Элиза оставила все настройки прежними. Уточни, что поменять.".into());
    }
    after["tracks"][ch]["ely"]["preset"] = json!("");
    let [first, second, third] = match id {
        "udar" => [36, 38, 42],
        "razlom" | "kislota" => [36, 43, 48],
        "orfey" => {
            let idx = device["params"]["or_inst"]
                .as_f64()
                .unwrap_or_default()
                .round() as usize;
            let k = super::forge::rompler::center_key(idx);
            [k, k, k]
        }
        _ => [48, 55, 60],
    };
    let test = [
        json!({"start":0,"pitch":first,"dur":0.85,"vel":105}),
        json!({"start":1,"pitch":second,"dur":0.6,"vel":92}),
        json!({"start":2,"pitch":third,"dur":1.35,"vel":112}),
    ];
    let a = audition(p, ch, &test, 0.0, 3.5)?;
    let b = audition(&after, ch, &test, 0.0, 3.5)?;
    if b.peak < 1e-5 {
        return Err("Предложенный тембр не звучит на пробной фразе. Уточни запрос.".into());
    }
    let mut details = names
        .iter()
        .take(5)
        .cloned()
        .collect::<Vec<_>>()
        .join("   ·   ");
    if names.len() > 5 {
        details.push_str(&format!("   + ещё {}", names.len() - 5));
    }
    Ok(Proposal {
        piece: after,
        notes: None,
        text: model::txt(&response["summary"]),
        details,
        a: Some(Arc::new(a)),
        b: Some(Arc::new(b)),
        warning: String::new(),
        picture: None,
    })
}

fn note_map(notes: &[Value], from: f64, span: f64, low: f64, pitch_span: f64) -> Vec<DBox> {
    notes
        .iter()
        .map(|n| DBox {
            x: ((n["start"].as_f64().unwrap_or(from) - from) / span) as f32,
            w: (n["dur"].as_f64().unwrap_or(0.125) / span) as f32,
            y: (0.82 - 0.68 * (n["pitch"].as_f64().unwrap_or(low) - low) / pitch_span) as f32,
            h: 0.1,
        })
        .collect()
}

fn midi(
    p: &Value,
    pid: i64,
    ch: usize,
    selected: &[usize],
    cursor: f64,
    insert: bool,
    ask: &Ask<'_>,
) -> Result<Proposal, String> {
    if p["tracks"].get(ch).is_none() {
        return Err("Выбери канал в пианоролле.".into());
    }
    let pat = model::pattern(p, pid).ok_or("Паттерн больше не существует.")?;
    let all = pat["notes"]
        .as_array()
        .ok_or("Паттерн не содержит списка нот.")?;
    let wanted: HashSet<usize> = selected.iter().copied().collect();
    let picked: HashSet<usize> = project::chan_notes(p, pid, ch)
        .into_iter()
        .filter(|i| {
            !insert
                && (wanted.is_empty() || wanted.contains(i))
                && all[*i]["mute"].as_bool() != Some(true)
        })
        .collect();
    if !insert && picked.is_empty() && !wanted.is_empty() {
        return Err("В выделении нет звучащих нот.".into());
    }
    if picked.len() > 64 {
        return Err("Выдели фразу до 64 звучащих нот.".into());
    }
    let notes: Vec<_> = all
        .iter()
        .enumerate()
        .filter(|(i, _)| picked.contains(i))
        .map(|(_, n)| n.clone())
        .collect();
    let bpb = model::beats_per_bar(p);
    let start = notes
        .iter()
        .filter_map(|n| n["start"].as_f64())
        .reduce(f64::min)
        .unwrap_or(cursor)
        .max(0.0);
    let max_beats = bpb * 400.0;
    let end = notes
        .iter()
        .map(|n| n["start"].as_f64().unwrap_or(start) + n["dur"].as_f64().unwrap_or(0.25))
        .reduce(f64::max)
        .unwrap_or(start + bpb * 4.0)
        .min(max_beats);
    let span = (end - start).max(0.25).min(max_beats - start);
    if !(0.25..=128.0).contains(&span) {
        return Err("Выдели фразу длиной до 128 долей в пределах проекта.".into());
    }
    let block = |n: &Value| {
        json!({"start": n["start"].as_f64().unwrap_or(start)-start,
        "dur": n["dur"], "pitch": n["pitch"], "vel": n["vel"]})
    };
    let mut harmony: Vec<_> = all
        .iter()
        .enumerate()
        .filter_map(|(i, n)| {
            let beat = n["start"].as_f64()?;
            let dur = n["dur"].as_f64().unwrap_or(0.0);
            (!picked.contains(&i)
                && n["mute"].as_bool() != Some(true)
                && beat < start + span
                && beat + dur > start)
                .then_some(n)
        })
        .collect();
    harmony.sort_by(|a, b| {
        a["start"]
            .as_f64()
            .unwrap_or(0.0)
            .total_cmp(&b["start"].as_f64().unwrap_or(0.0))
    });
    let response = ask(
        "midi",
        json!({"tempo":p["tempo"],"meter":p["meter"],"key":p["key"],
        "edit": if insert { "compose" } else { "revise" },
        "bar_phase":start.rem_euclid(bpb),"duration":span,"instrument":p["tracks"][ch]["name"],
        "notes":notes.iter().map(block).collect::<Vec<_>>(),
        "harmony":harmony.into_iter().take(48).map(block).collect::<Vec<_>>()}),
    )?;
    let got = response["notes"]
        .as_array()
        .filter(|n| (1..=64).contains(&n.len()))
        .ok_or("Элиза не вернула фразу.")?;
    let output = got
        .iter()
        .map(|n| {
            let at = n["start"]
                .as_f64()
                .filter(|v| *v >= 0.0)
                .ok_or("Неверная позиция MIDI.")?;
            let dur = n["dur"]
                .as_f64()
                .filter(|v| *v >= 1.0 / 96.0 && at + *v <= span + 1e-6)
                .ok_or("Нота выходит за выбранный отрывок.")?;
            let pitch = n["pitch"]
                .as_i64()
                .filter(|v| (0..=127).contains(v))
                .ok_or("Неверная высота MIDI.")?;
            let vel = n["vel"]
                .as_i64()
                .filter(|v| (1..=127).contains(v))
                .ok_or("Неверная сила MIDI.")?;
            Ok::<_, String>(json!({"track":ch,"start":start+at,"dur":dur,"pitch":pitch,"vel":vel}))
        })
        .collect::<Result<Vec<_>, _>>()?;

    let mut after = p.clone();
    let pat = project::pattern_mut(&mut after, pid).ok_or("Паттерн не найден.")?;
    let target = project::arr(pat, "notes");
    let mut index = 0;
    target.retain(|_| {
        let keep = !picked.contains(&index);
        index += 1;
        keep
    });
    let selected = (target.len()..target.len() + output.len()).collect();
    target.extend(output.iter().cloned());
    let pitches = notes
        .iter()
        .chain(&output)
        .filter_map(|n| n["pitch"].as_f64());
    let low = pitches.clone().reduce(f64::min).unwrap_or(60.0);
    let spread = (pitches.reduce(f64::max).unwrap_or(low) - low).max(1.0);
    let a = (!notes.is_empty())
        .then(|| audition(p, ch, &notes, start, start + span))
        .transpose();
    let b = audition(&after, ch, &output, start, start + span);
    let (a, b, warning) = match (a, b) {
        (Ok(a), Ok(b)) => {
            let limit = span * 60.0 / p["tempo"].as_f64().unwrap_or(120.0) > 12.0;
            (
                a.map(Arc::new),
                Some(Arc::new(b)),
                if limit {
                    "Прослушивание ограничено первыми 12 секундами.".into()
                } else {
                    String::new()
                },
            )
        }
        (Err(e), _) | (_, Err(e)) => (None, None, format!("Предпрослушивание недоступно: {e}")),
    };
    Ok(Proposal {
        piece: after,
        notes: Some((pid, ch, selected)),
        a,
        b,
        text: model::txt(&response["summary"]),
        details: format!(
            "{} → {} нот   ·   {:.2} долей",
            notes.len(),
            output.len(),
            span
        ),
        warning,
        picture: Some((
            note_map(&notes, start, span, low, spread),
            note_map(&output, start, span, low, spread),
        )),
    })
}

fn master(
    p: &Value,
    mode: &Mode,
    at: f64,
    profile: usize,
    prompt: &str,
    ask: &Ask<'_>,
) -> Result<Proposal, String> {
    let target = mastering::TARGETS[profile.min(mastering::TARGETS.len() - 1)];
    let (a, before) = mastering::analyze(p, mode, at)?;
    let mut after = p.clone();
    let answer = if prompt.is_empty() {
        Value::Null
    } else {
        ask(
            "master",
            json!({"measurements":before.context(),"target_lufs":target,"seconds":mastering::SECONDS}),
        )?
    };
    let (b, measured, chain) =
        mastering::fit(&mut after, mode, at, target, before, &answer["tone"])?;
    let text = format!(
        "Цель {target:.0} LUFS   ·   {:.1} → {:.1} LUFS   ·   пик {:.1} → {:.1} dBFS",
        before.loudness, measured.loudness, before.peak, measured.peak
    );
    let note = model::txt(&answer["summary"]);
    let details = if note.is_empty() {
        chain
    } else {
        format!("{chain}\n{note}")
    };
    let warning = if (target - measured.loudness).abs() > 1.0 {
        "Фрагмент не достиг цели в пределах регулировки лимитера.".into()
    } else {
        String::new()
    };
    Ok(Proposal {
        piece: after,
        notes: None,
        a: Some(Arc::new(a)),
        b: Some(Arc::new(b)),
        text,
        details,
        warning,
        picture: None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn example() -> Value {
        json!({
            "id": "assistant-test", "updated": 1, "tempo": 120, "meter": [4,4], "key": "Cm",
            "tracks": [{"name":"Пиксель", "instrument":"элизиум", "ely":{"id":"pixel", "params":{}}},
                {"name":"Бас", "instrument":"элизиум", "ely":{"id":"razlom", "params":{}}}],
            "patterns":[{"id":1,"notes":[
                {"track":0,"pitch":60,"start":0,"dur":1,"vel":110},
                {"track":1,"pitch":48,"start":0,"dur":2,"vel":85},
                {"track":0,"pitch":65,"start":9,"dur":1,"vel":92},
                {"track":0,"pitch":67,"start":9,"dur":1,"vel":92,"mute":true}
            ]}]
        })
    }

    #[test]
    fn midi_edits_only_selected_notes_at_their_original_position() {
        let piece = example();
        let propose = |mode: &str, context: Value| {
            assert_eq!(mode, "midi");
            assert_eq!(context["notes"][0]["start"], 0.0);
            Ok(json!({"summary":"Мелодия", "notes":[{"pitch":68,"start":0.25,"dur":0.5,"vel":96}]}))
        };
        let got = midi(&piece, 1, 0, &[2, 3], 0.0, false, &propose).unwrap();
        let out = got.piece["patterns"][0]["notes"].as_array().unwrap();
        assert_eq!(out.len(), 4);
        for (i, old) in [0, 1, 3].into_iter().enumerate() {
            assert_eq!(out[i], piece["patterns"][0]["notes"][old]);
        }
        assert_eq!(out[3]["start"], 9.25);
        assert_eq!(out[3]["pitch"], 68);
        assert_eq!(got.notes, Some((1, 0, vec![3])));
        assert!(got.a.unwrap().peak > 0.0 && got.b.unwrap().peak > 0.0);
    }

    #[test]
    fn midi_writes_a_new_phrase_at_the_cursor_without_replacing_existing_notes() {
        let piece = example();
        let got = midi(&piece, 1, 0, &[2], 32.0, true, &|_, context| {
            assert_eq!(context["edit"], "compose");
            assert_eq!(context["notes"], json!([]));
            Ok(json!({"summary":"Новая фраза", "notes":[{"pitch":60,"start":0.5,"dur":1,"vel":94}]}))
        }).unwrap();
        let old = piece["patterns"][0]["notes"].as_array().unwrap();
        let new = got.piece["patterns"][0]["notes"].as_array().unwrap();
        assert_eq!(&new[..old.len()], old);
        assert_eq!(new.last().unwrap()["start"], 32.5);
        assert!(got.a.is_none() && got.b.unwrap().peak > 0.0);
    }

    #[test]
    fn sound_uses_actual_controls_and_leaves_other_channels_intact() {
        let piece = example();
        let proposal = sound(&piece, 0, "", &|mode, context| {
            assert_eq!(mode, "sound");
            assert_eq!(context["instrument"], "Талос");
            let controls = context["controls"].as_array().unwrap();
            let c = controls
                .iter()
                .find(|v| v[0] == "pulse1_width")
                .unwrap_or(&controls[0]);
            let target = if c[4] == c[2] {
                c[3].clone()
            } else {
                c[2].clone()
            };
            let mut params = serde_json::Map::new();
            params.insert(c[0].as_str().unwrap().into(), target);
            Ok(json!({"summary":"Патч", "params":params}))
        })
        .unwrap();
        assert_ne!(piece["tracks"][0], proposal.piece["tracks"][0]);
        assert_eq!(piece["tracks"][1], proposal.piece["tracks"][1]);
        assert_ne!(proposal.a.unwrap().l, proposal.b.unwrap().l);
    }

    #[test]
    fn master_uses_measured_audio_and_keeps_existing_slot_indexes() {
        let mut piece = example();
        let existing = json!({"type":"gain","on":true,"mix":1,"p":{"db":-8}});
        piece["mixer"]["master"]["fx"] = json!([existing.clone()]);
        let job = master(&piece, &Mode::Pattern(1), 0.0, 1, "", &|_, _| {
            panic!("Чистый авто-мастеринг не требует модели")
        })
        .unwrap();
        let chain = job.piece["mixer"]["master"]["fx"].as_array().unwrap();
        assert_eq!(chain[0], existing);
        assert_eq!(chain.last().unwrap()["type"], "limiter");
        let a = mastering::Meter::read(&job.a.unwrap());
        let b = mastering::Meter::read(&job.b.unwrap());
        assert!((b.loudness + 14.0).abs() < (a.loudness + 14.0).abs());
        assert!(b.peak.is_finite() && b.peak <= 0.0);
        let vol = job.piece["mixer"]["master"]["vol"].as_f64().unwrap_or(0.8);
        assert!(
            (vol - f64::from(super::super::engine::MASTER_UNITY)).abs() < 1e-3,
            "фейдер мастера {vol}"
        );
    }
}

#[test]
fn sound_context_fits_studio_for_each_native() {
    for (id, _) in faust::NATIVE {
        let mut p = json!({"tempo":140,"tracks":[{"ely":{"id":id}}]});
        p["tracks"][0]["ely"]["params"] = faust::initial_patch(id);
        let _ = sound(&p, 0, "fx2_rv_mix, с ревербом", &|_, ctx| {
            let count = ctx["controls"].as_array().unwrap().len();
            let len = ctx.to_string().chars().count();
            println!("{id}: {count}, {len}");
            assert!(count > 0);
            if id == "sirin" {
                assert_eq!(ctx["controls"][0][0], "fx2_rv_mix");
                assert!(
                    ctx["controls"]
                        .as_array()
                        .unwrap()
                        .iter()
                        .any(|r| r[0] == "fx_rv_on")
                );
            }
            if count > 180 || len > 16000 {
                panic!("Oversized: {id} {count}, {len}")
            }
            Err("stop".into())
        });
    }
}

#[test]
fn studio_color_proposals_reach_every_instrument() {
    for (id, _) in faust::NATIVE {
        let p = json!({"tempo":140, "tracks":[{"ely":{"id":id, "params":{}}}]});
        for prompt in [
            "локально панч",
            "мягкая атака",
            "сатурация",
            "плотная середина",
        ] {
            let probe = sound(&p, 0, prompt, &|_, ctx| {
                let rows = ctx["controls"].as_array().unwrap();
                assert_eq!(
                    rows.iter()
                        .filter(|r| r[0].as_str().unwrap().starts_with("fx_color_"))
                        .count(),
                    8,
                    "{id} · {prompt}"
                );
                Err("проверено".into())
            });
            assert_eq!(probe.err().as_deref(), Some("проверено"));
        }
    }
}
