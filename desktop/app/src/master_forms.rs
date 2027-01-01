mod contacts;
pub(crate) mod crew;
mod family;

use std::collections::HashMap;
use std::sync::Mutex;

use serde_json::{Value, json};

use crate::game_sheet::{btn_rows, kv, row, slider, sub, tile, txt};
use crate::master::pack;
use crate::labels::{fill, t as tr};
use crate::{SheetRow, SheetTile, model};

static PICK: Mutex<Option<HashMap<String, String>>> = Mutex::new(None);

pub fn set_pick(key: &str, value: &str) {
    PICK.lock()
        .unwrap()
        .get_or_insert_with(HashMap::new)
        .insert(key.to_string(), value.to_string());
}

fn pick(key: &str, default: &str) -> String {
    PICK.lock()
        .unwrap()
        .as_ref()
        .and_then(|m| m.get(key).cloned())
        .unwrap_or_else(|| default.to_string())
}

fn edit(label: impl AsRef<str>, op: Value) -> SheetTile {
    tile("", label, "", "edit", op.to_string(), false)
}

fn edit_on(label: impl AsRef<str>, op: Value, on: bool) -> SheetTile {
    tile("", label, "", "edit", op.to_string(), on)
}

fn act(label: impl AsRef<str>, body: Value) -> SheetTile {
    tile("", label, "", "actjson", body.to_string(), false)
}

fn chip(label: impl AsRef<str>, key: &str, value: &str, on: bool) -> SheetTile {
    tile("", label, "", "pick", format!("{key}|{value}"), on)
}

fn cheat(label: impl AsRef<str>, key: &str) -> SheetTile {
    tile("", label, "", "cheat", key, false)
}

fn field(label: impl AsRef<str>, current: impl AsRef<str>, hint: &str, tmpl: Value) -> SheetRow {
    let mut r = row("field", label, hint, 0.0, "editjson", tmpl.to_string());
    r.text = crate::s(current);
    r
}

fn ask(placeholder: impl AsRef<str>, button: &str, kind: &str, tmpl: Value) -> SheetRow {
    row("input", placeholder, button, 0.0, kind, tmpl.to_string())
}

fn h4(label: impl AsRef<str>) -> SheetRow {
    row("h", label, "", 0.0, "", "")
}

fn step(label: impl AsRef<str>) -> SheetRow {
    row("step", label, "", 0.0, "", "")
}

fn note(label: impl AsRef<str>) -> SheetRow {
    sub(label)
}

fn chips(out: &mut Vec<SheetRow>, list: Vec<SheetTile>) {
    pack(out, list, 0, crate::master::SECTION_W.with(|w| *w.borrow()));
}

fn arr(v: &Value) -> Vec<Value> {
    v.as_array().cloned().unwrap_or_default()
}

fn entry(
    title: impl AsRef<str>,
    text: impl AsRef<str>,
    meta: impl AsRef<str>,
    buttons: Vec<SheetTile>,
) -> SheetRow {
    let mut r = row("entry", title, meta, 0.0, "", "");
    r.text = crate::s(text);
    r.tiles = model(buttons);
    r
}

fn habit_controls(out: &mut Vec<SheetRow>, st: &Value) {
    let e = &st["edit"];
    let learning = &e["habit_learning"];
    let writable = st["ended"] != true && st["combat"] != true;
    let pending = pick("habit_confirm", "");
    let token =
        |action: &str| json!([st["party"], st["hero"]["name"], st["revision"], action]).to_string();
    let cancel = || chip(tr("cancel"), "habit_confirm", "", false);
    if let Some(title) = learning["title"].as_str() {
        out.push(h4(title));
        out.push(note(txt(&learning["help"])));
        let progress = arr(&learning["rows"]);
        for value in &progress {
            out.push(note(txt(value)));
        }
        if writable && !progress.is_empty() {
            let reset = token("reset");
            if pending == reset {
                chips(
                    out,
                    vec![
                        cancel(),
                        edit(txt(&learning["confirm"]), json!({"op":"habit_reset"})),
                    ],
                );
            } else {
                chips(
                    out,
                    vec![chip(
                        txt(&learning["reset"]),
                        "habit_confirm",
                        &reset,
                        false,
                    )],
                );
            }
        }
    }
    if !writable {
        return;
    }
    if e["habit_slots"] == 0 {
        out.push(note(tr("gm_master_habit_limit")));
        return;
    }
    let options = arr(&e["habit_templates"]);
    if options.is_empty() {
        return;
    }
    out.push(h4(tr("gm_master_habit_pack")));
    if options.len() as u64 <= e["habit_slots"].as_u64().unwrap_or(0) {
        let all = token("all");
        if pending == all {
            out.push(note(fill(
                "gm_master_habit_apply",
                &[&options.len().to_string(), &txt(&st["hero"]["name"])],
            )));
            chips(
                out,
                vec![
                    cancel(),
                    edit(
                        tr("gm_master_habit_accept"),
                        json!({"op":"habit_template","template":"all"}),
                    ),
                ],
            );
        } else {
            let label = format!("{} ({})", tr("gm_master_habit_all"), options.len());
            chips(out, vec![chip(label, "habit_confirm", &all, false)]);
        }
    }
    for group in options.chunk_by(|a, b| a["when"] == b["when"]) {
        out.push(step(txt(&group[0]["when"])));
        chips(
            out,
            group
                .iter()
                .map(|option| {
                    edit(
                        txt(&option["what"]),
                        json!({"op":"habit_template","template":option["key"]}),
                    )
                })
                .collect(),
        );
    }
}

fn term(value: &str) -> &str {
    match value {
        "женщина" => tr("gm_master_female"),
        "мужчина" => tr("gm_master_male"),
        "основной вид" => tr("gm_master_species"),
        "покров" => tr("gm_master_cover"),
        "передние конечности" => tr("gm_master_forelimbs"),
        "задние конечности" => tr("gm_master_hindlimbs"),
        "губы" => tr("gm_master_lips"),
        "веки" => tr("gm_master_eyelids"),
        "щёки" => tr("gm_master_cheeks"),
        "коралл" => tr("gm_master_coral"),
        "слива" => tr("gm_master_plum"),
        "роза" => tr("gm_master_rose"),
        "графит" => tr("gm_master_graphite"),
        "серебро" => tr("gm_master_silver"),
        "лаванда" => tr("gm_master_lavender"),
        "персик" => tr("gm_master_peach"),
        "цвет" => tr("gm_master_color"),
        "форма" => tr("gm_master_shape"),
        "длина" => tr("gm_master_length"),
        "прозрачный" => tr("gm_master_transparent"),
        "овал" => tr("gm_master_oval"),
        "квадрат" => tr("gm_master_square"),
        "миндаль" => tr("gm_master_almond"),
        "короткие" => tr("gm_master_short"),
        "средние" => tr("gm_master_medium"),
        "длинные" => tr("gm_master_long"),
        "дневной" => tr("gm_master_daytime"),
        "вечерний" => tr("gm_master_evening"),
        "сценический" => tr("gm_master_stage"),
        "нейтральный" => tr("gm_master_neutral"),
        "контрастный" => tr("gm_master_contrast"),
        "путается" => tr("gm_master_id_unsure"),
        _ => value,
    }
}

fn story(kind: &str, value: impl AsRef<str>) -> Value {
    json!({"op":"story","kind":kind,"value":value.as_ref()})
}

fn lock_label(locked: bool) -> &'static str {
    tr(if locked { "gm_master_unlock" } else { "gm_master_lock" })
}

pub fn form(st: &Value, id: &str) -> Option<Vec<SheetRow>> {
    let h = &st["hero"];
    let e = &st["edit"];
    let mut out = Vec::new();
    match id {
        "crew" => return Some(crew::rows(st)),
        "temper" => {
            for (name, label) in [
                ("тело", "gm_master_body"),
                ("ловкость", "gm_master_agility"),
                ("ум", "gm_master_mind"),
                ("дух", "gm_master_spirit"),
            ] {
                out.push(slider(
                    tr(label),
                    h["traits"][name].as_f64().unwrap_or(0.0),
                    -10.0,
                    10.0,
                    "trait",
                    name,
                ));
            }
        }
        "body" => {
            let form = &h["form"];
            if !txt(&form["brief"]).is_empty() {
                out.push(kv(tr("gm_master_form_brief"), txt(&form["brief"])));
            }
            for d in arr(&form["diagnostics"]) {
                out.push(row("alert", format!("⚠ {}", txt(&d)), "", 0.0, "", ""));
            }
            for l in arr(&form["limits"]) {
                out.push(note(format!("· {}", txt(&l))));
            }
            out.push(h4(tr("gm_master_sex")));
            let cur = txt(&h["body"]["пол"]);
            chips(
                &mut out,
                arr(&e["sexes"])
                    .iter()
                    .map(|x| {
                        edit_on(
                            term(&txt(x)),
                            json!({ "op": "sex", "value": txt(x) }),
                            txt(x) == cur,
                        )
                    })
                    .collect(),
            );
            out.push(h4(tr("gm_master_body_fields")));
            out.push(note(tr("gm_master_body_help")));
            for (k, v) in h["body"].as_object().cloned().unwrap_or_default() {
                if k == "пол" {
                    continue;
                }
                out.push(field(
                    term(&k),
                    txt(&v),
                    "",
                    json!({ "op": "body", "key": k, "value": "$v" }),
                ));
            }
            out.push(h4(tr("gm_master_body_more")));
            for k in [
                "основной вид",
                "покров",
                "передние конечности",
                "задние конечности",
            ] {
                if h["body"][k].is_null() {
                    out.push(field(
                        term(k),
                        "",
                        tr("gm_master_unchanged"),
                        json!({ "op": "body", "key": k, "value": "$v" }),
                    ));
                }
            }
            out.push(ask(
                tr("gm_master_body_hint"),
                "＋",
                "bodykv",
                json!({}),
            ));
        }
        "identity" => {
            let idn = &e["identity"];
            let sense = txt(&idn["value"]);
            let body = txt(&idn["body"]);
            out.push(note(fill("gm_master_identity_hint", &[if body.is_empty() {
                tr("gm_master_unspecified")
            } else {
                term(&body)
            }])));
            let opts = [
                ("мужчина", "gm_master_id_man"),
                ("женщина", "gm_master_id_woman"),
                ("путается", "gm_master_id_unsure"),
                ("по телу", "gm_master_id_auto"),
            ];
            chips(
                &mut out,
                opts.iter()
                    .map(|(v, l)| {
                        edit_on(
                            tr(l),
                            json!({ "op": "identity", "value": v }),
                            if *v == "по телу" {
                                sense.is_empty()
                            } else {
                                sense == *v
                            },
                        )
                    })
                    .collect(),
            );
            out.push(h4(tr("gm_master_id_contacts")));
            for n in arr(&e["npcs"]) {
                let name = txt(&n["name"]);
                let knows = n["identity_knows"].as_bool() == Some(true);
                out.push(entry(
                    &name,
                    if knows { term(&txt(&n["identity_call"])).to_owned() } else { String::new() },
                    "",
                    vec![
                        tile(
                            "",
                            tr("gm_master_id_yes"),
                            "",
                            "edit",
                            json!({ "op": "identity_npc", "name": name, "knows": "да" })
                                .to_string(),
                            knows,
                        ),
                        tile(
                            "",
                            tr("gm_master_id_no"),
                            "",
                            "edit",
                            json!({ "op": "identity_npc", "name": name, "knows": "нет" })
                                .to_string(),
                            !knows,
                        ),
                    ],
                ));
            }
        }
        "look" => {
            family::names(&mut out, &e["surname"]);
            let name = txt(&h["name"]);
            let (given, family) = name.split_once(' ').unwrap_or((&name, ""));
            let first = e["given_name"].as_str().unwrap_or(given);
            let last = e["family_name"].as_str().unwrap_or(family);
            out.push(field(
                tr("gm_master_first"),
                first,
                "",
                json!({ "op": "rename", "first": "$v" }),
            ));
            out.push(field(
                tr("gm_master_last"),
                last,
                tr("gm_master_blank"),
                json!({ "op": "rename", "last": "$v" }),
            ));
            for (f, l) in [
                ("role", "gm_master_role"),
                ("status", "gm_master_standing"),
                ("aka", "gm_master_alias"),
                ("look", "gm_master_look"),
                ("pose", "gm_master_pose"),
                ("makeup", "gm_master_makeup"),
                ("backstory", "gm_master_backstory"),
            ] {
                out.push(field(
                    tr(l),
                    txt(&h[f]),
                    "",
                    json!({ "op": "text", "field": f, "value": "$v" }),
                ));
            }
            out.push(note(tr("gm_master_look_tip")));
        }
        "story" => {
            if let Some(labels) = e["story_labels"].as_object() {
                let free = st["freeplay"].as_bool().unwrap_or(true);
                out.push(h4(txt(&st["story_line"])));
                chips(&mut out, vec![
                    edit_on(txt(&labels["free"]), json!({"op": "story_mode", "value": true}), free),
                    edit_on(txt(&labels["goal"]), json!({"op": "story_mode", "value": false}), !free),
                ]);
                if !free {
                    out.push(field(
                        txt(&labels["objective"]),
                        txt(&st["objective"]),
                        "",
                        json!({"op": "story_goal", "value": "$v"}),
                    ));
                }
                out.push(ask(
                    txt(&labels["outcome"]), labels["finish"].as_str().unwrap_or("✓"), "editjson",
                    json!({"op": "story_end", "value": "$v"}),
                ));
            }
            if let Some(label) = e["map_label"].as_str() {
                out.push(h4(label));
                for spot in arr(&e["locations"]) {
                    let key = txt(&spot["name"]);
                    out.push(field(
                        &key,
                        txt(&spot["value"]),
                        label,
                        json!({ "op": "map_place", "name": key, "value": "$v" }),
                    ));
                }
                out.push(ask(label, "+", "editjson", json!({ "op": "map_place", "value": "$v" })));
                let free = st["map_free"].as_bool().unwrap_or(true);
                chips(&mut out, vec![edit_on(
                    txt(&e["travel_label"]),
                    json!({ "op": "map_free", "value": !free }),
                    free,
                )]);
            }
            out.push(h4(tr("gm_master_quests")));
            let quests = arr(&st["quests"]);
            let closed = |q: &Value| matches!(q["статус"].as_str(), Some("завершено" | "провалено" | "в архиве"));
            if quests.iter().all(closed) {
                out.push(note(tr("gm_master_no_quests")));
            }
            for q in quests.iter().filter(|q| !closed(q)) {
                let t = txt(&q["название"]);
                let stages = arr(&q["этапы"]);
                let mut buttons = Vec::new();
                let current = stages.iter().any(|x| x["статус"] == "текущий");
                if current || stages.iter().any(|x| x["статус"] == "ожидает") {
                    buttons.push(edit(tr("gm_master_step"), story("задание", format!("шаг {t}"))));
                }
                buttons.push(edit(tr("gm_master_complete"), story("задание", format!("+ {t}"))));
                buttons.push(edit(tr("gm_master_fail"), story("задание", format!("! {t}"))));
                out.push(entry(&t, txt(&q["описание"]), "", buttons));
                for stage in stages {
                    let icon = match stage["статус"].as_str() {
                        Some("готово") => "✓",
                        Some("текущий") => "→",
                        _ => "·",
                    };
                    let mut line = format!("{icon} {}", txt(&stage["текст"]));
                    let who = txt(&stage["поручено"]);
                    if !who.is_empty() {
                        line.push_str(" · ");
                        line.push_str(&fill("gm_master_assigned", &[&who]));
                    }
                    out.push(note(line));
                }
                if current {
                    out.push(ask(tr("gm_master_assign"), "✓", "editjson",
                        story("задание", format!("поручить {t} | $v"))));
                }
                out.push(ask(tr("gm_master_new_step"), "+", "editjson",
                    story("задание", format!("этап {t} | $v"))));
            }
            out.push(ask(tr("gm_master_new_quest"), "+", "editjson", story("задание", "$v")));
            out.push(h4(tr("gm_master_clues")));
            let clues = arr(&st["clues"]);
            out.push(ask(tr("gm_master_new_clue"), "+", "editjson", story("зацепка", "$v")));
            if clues.len() >= 2 {
                out.push(ask(tr("gm_master_link_clues"), "+", "editjson", story("зацепка", "связать $v")));
            }
            for pair in arr(&st["clue_links"]) {
                out.push(note(format!("{} ↔ {}", txt(&pair[0]), txt(&pair[1]))));
            }
            for c in clues.iter().rev() {
                let t = txt(&c["название"]);
                let (status, buttons) = match c["статус"].as_str() {
                    Some("подтверждена") => (tr("gm_master_verified"), vec![]),
                    Some("опровергнута") => (tr("gm_master_refuted"), vec![]),
                    _ => (tr("gm_master_unverified"), vec![
                        edit(tr("gm_master_verify"), story("зацепка", format!("+ {t}"))),
                        edit(tr("gm_master_disprove"), story("зацепка", format!("! {t}"))),
                    ]),
                };
                let details = [txt(&c["описание"]),txt(&c["источник"])]
                    .into_iter().filter(|v| !v.is_empty() && v != "неизвестен").collect::<Vec<_>>().join(" · ");
                out.push(entry(&t, details, status, buttons));
            }
            out.push(h4(tr("gm_master_factions")));
            out.push(ask(tr("gm_master_new_faction"), "+", "editjson", story("фракция", "$v")));
            for (n, f) in st["factions"].as_object().cloned().unwrap_or_default() {
                out.push(h4(&n));
                for (kind, label) in [("влияние","gm_master_influence"), ("отношение","gm_master_attitude")] {
                    out.push(entry(tr(label), "", txt(&f[kind]), vec![
                        edit("−10", story("фракция", format!("{kind} | {n} | -10"))),
                        edit("+10", story("фракция", format!("{kind} | {n} | +10"))),
                    ]));
                }
            }
            if quests.iter().any(closed) {
                out.push(h4(tr("gm_master_closed")));
                for q in quests.iter().rev().filter(|q| closed(q)) {
                    let status = match q["статус"].as_str() {
                        Some("завершено") => "gm_master_completed",
                        Some("провалено") => "gm_master_failed",
                        _ => "gm_master_archived",
                    };
                    out.push(entry(txt(&q["название"]), txt(&q["описание"]), tr(status), vec![]));
                }
            }
        }
        "race" => {
            let ri = &e["race_info"];
            let lines = arr(&ri["lines"]);
            if lines.is_empty() {
                out.push(note(tr("gm_master_ancestry_unknown")));
            }
            for l in lines {
                let t = txt(&l);
                match t.split_once(':') {
                    Some((k, v)) => out.push(kv(k.trim(), v.trim())),
                    None => out.push(note(t)),
                }
            }
            out.push(h4(tr("gm_master_ancestry_now")));
            let cur = txt(&e["race"]);
            let mut groups: Vec<(String, Vec<SheetTile>)> = Vec::new();
            for r in arr(&e["races"]) {
                let g = txt(&r["group"]);
                if txt(&r["key"]) == cur {
                    continue;
                }
                let t = edit(
                    txt(&r["label"]),
                    json!({ "op": "race", "value": txt(&r["key"]) }),
                );
                match groups.iter_mut().find(|x| x.0 == g) {
                    Some(x) => x.1.push(t),
                    None => groups.push((g, vec![t])),
                }
            }
            for (g, list) in groups {
                out.push(note(g));
                chips(&mut out, list);
            }
            let fields = arr(&ri["fields"]);
            if !fields.is_empty() {
                out.push(h4(tr("gm_master_ancestry_fields")));
                out.push(note(tr("gm_master_ancestry_clear")));
                for f in fields {
                    let own = f["own"].as_bool() == Some(true);
                    out.push(field(
                        f["label"].as_str().unwrap_or_else(|| f["name"].as_str().unwrap_or_default()),
                        if own { txt(&f["value"]) } else { String::new() },
                        &txt(&f["value"]),
                        json!({ "op": "racefield", "field": txt(&f["name"]), "value": "$v" }),
                    ));
                }
            }
            if !arr(&ri["all_entries"]).is_empty() {
                out.push(h4(tr("gm_master_ancestry_signs")));
                let on: Vec<String> = arr(&ri["entries"]).iter().map(txt).collect();
                chips(
                    &mut out,
                    arr(&ri["all_entries"])
                        .iter()
                        .map(|x| {
                            let v = txt(x);
                            edit_on(
                                format!("{} {}", if on.contains(&v) { "✓" } else { "＋" },
                                    ri["sign_labels"][&v].as_str().unwrap_or(&v)),
                                json!({ "op": "raceentry", "value": v }),
                                on.contains(&v),
                            )
                        })
                        .collect(),
                );
            }
            if let Some(tf) = arr(&ri["tf"]).first() {
                out.push(h4(tr("gm_master_ancestry_progress")));
                out.push(note(format!("🦋 {}", txt(tf))));
                let paused = ri["paused"].as_bool() == Some(true);
                chips(
                    &mut out,
                    vec![
                        edit(tr("gm_master_advance"), json!({ "op": "racectl", "value": "+1" })),
                        edit(
                            if paused {
                                tr("gm_master_resume")
                            } else {
                                tr("gm_master_pause")
                            },
                            json!({ "op": "racectl", "value": if paused { "дальше" } else { "пауза" } }),
                        ),
                        edit(
                            tr("gm_master_back_stage"),
                            json!({ "op": "racectl", "value": "откат" }),
                        ),
                        edit(
                            tr("gm_master_revert"),
                            json!({ "op": "racectl", "value": "вернуть" }),
                        ),
                    ],
                );
            }
            if ri["can_revert"].as_bool() == Some(true) {
                btn_rows(
                    &mut out,
                    vec![edit(
                        tr("gm_master_previous"),
                        json!({ "op": "racectl", "value": "прежнее" }),
                    )],
                    1,
                );
            }
            out.push(h4(tr("gm_master_transform")));
            let pace = pick("race_pace", "быстро");
            out.push(step(tr("gm_master_pace")));
            chips(
                &mut out,
                [
                    ("быстро", tr("gm_master_one_day")),
                    ("медленно", tr("gm_master_three_days")),
                    ("сразу", tr("gm_master_instant_change")),
                ]
                .iter()
                .map(|(k, l)| chip(*l, "race_pace", k, pace == *k))
                .collect(),
            );
            out.push(step(tr("gm_master_target")));
            chips(
                &mut out,
                arr(&ri["targets"])
                    .iter()
                    .map(|r| {
                        edit(
                            txt(&r["label"]),
                            json!({ "op": "racetf", "value": txt(&r["key"]), "pace": pace }),
                        )
                    })
                    .collect(),
            );
        }
        "beauty" => {
            let bt = &e["beauty"];
            for (op, title, presets, slots, param) in [
                ("makeup", "gm_master_makeup", "looks", "slots", "slot"),
                ("nails", "gm_master_nails", "nail_looks", "nails", "field"),
            ] {
                let face = op == "makeup";
                out.push(h4(tr(title)));
                chips(&mut out, arr(&bt[presets]).iter().map(|x| {
                    edit(term(&txt(&x["label"])), json!({"op":op,"look":x["key"]}))
                }).collect());
                let mut has_style = false;
                for slot in arr(&bt[slots]) {
                    let key = &slot["key"];
                    let val = txt(&slot["value"]);
                    let locked = slot["perm"] == true;
                    let label = txt(&slot["label"]);
                    out.push(note(if locked {
                        format!("{} · 🔒 {}", term(&label), tr("gm_master_permanent"))
                    } else {
                        term(&label).to_string()
                    }));
                    let mut list = vec![edit_on(tr("gm_master_blank"),
                        json!({"op":op,(param):key,"value":"-"}), val.is_empty())];
                    list.extend(arr(&slot["options"]).iter().map(|o| {
                        edit_on(term(&txt(o)), json!({"op":op,(param):key,"value":o}), txt(o) == val)
                    }));
                    has_style |= !val.is_empty();
                    if face && !val.is_empty() {
                        list.push(edit(lock_label(locked), json!({"op":op,"slot":key,"perm":1})));
                    }
                    chips(&mut out, list);
                }
                if has_style {
                    if face {
                        btn_rows(&mut out, vec![edit(tr("gm_master_wash_face"),
                            json!({"op":op,"wash":1}))], 1);
                    } else {
                        btn_rows(&mut out, vec![
                            edit(lock_label(bt["nails_perm"] == true), json!({"op":op,"perm":1})),
                            edit(tr("gm_master_nails_off"), json!({"op":op,"clear":1})),
                        ], 2);
                    }
                }
            }
            if !txt(&bt["note"]).is_empty() {
                out.push(note(txt(&bt["note"])));
            }
        }
        "langs" => {
            let lg = &e["langs"];
            if let Some(enabled) = lg["barrier"].as_bool() {
                out.push(note(tr(if enabled {
                    "gm_master_barrier_on"
                } else {
                    "gm_master_barrier_off"
                })));
            }
            out.push(h4(tr("gm_master_known")));
            for x in arr(&lg["known"]) {
                out.push(entry(
                    txt(&x),
                    "",
                    "",
                    vec![edit(
                        tr("gm_master_forget_lang"),
                        json!({ "op": "lang", "value": format!("- {}", txt(&x)) }),
                    )],
                ));
            }
            out.push(ask(
                tr("gm_master_add_lang"),
                "＋",
                "editjson",
                json!({ "op": "lang", "value": "+ $v" }),
            ));
            out.push(h4(tr("gm_master_study")));
            for x in arr(&lg["learning"]) {
                out.push(slider(
                    txt(&x["lang"]),
                    x["level"].as_f64().unwrap_or(0.0),
                    0.0,
                    100.0,
                    "langlvl",
                    txt(&x["lang"]),
                ));
            }
            out.push(ask(
                tr("gm_master_study_hint"),
                "＋",
                "editjson",
                json!({ "op": "langlvl", "name": "$v", "value": 20 }),
            ));
            out.push(h4(tr("gm_master_near")));
            for n in arr(&lg["near"]) {
                let langs: Vec<String> = arr(&n["langs"]).iter().map(txt).collect();
                let name = txt(&n["name"]);
                if n["lost"].as_bool() == Some(true) {
                    out.push(note(format!("{name} · {}", tr("gm_master_lost"))));
                }
                out.push(field(
                    &name,
                    langs.join(", "),
                    tr("gm_master_languages_hint"),
                    json!({ "op": "lang", "name": txt(&n["name"]), "value": "$v" }),
                ));
            }
            chips(
                &mut out,
                arr(&lg["cheats"])
                    .iter()
                    .map(|c| cheat(txt(&c["label"]), &txt(&c["key"])))
                    .collect(),
            );
        }
        "love" => {
            let relation = |status: &str| match status {
                "дружба" => tr("gm_master_friends"),
                "симпатия" => tr("gm_master_crush"),
                "пара" => tr("gm_master_couple"),
                "помолвка" => tr("gm_master_engaged"),
                "брак" => tr("gm_master_married"),
                "расстались" => tr("gm_master_apart"),
                _ => tr("gm_master_custom"),
            };
            let statuses: Vec<String> = arr(&e["romance_statuses"]).iter().map(txt).collect();
            for r in arr(&e["romance"]) {
                let name = txt(&r["name"]);
                let cur = txt(&r["status"]);
                out.push(note(name.clone()));
                let mut list: Vec<SheetTile> = statuses
                    .iter()
                    .map(|x| {
                        edit_on(
                            relation(x),
                            json!({ "op": "romance", "name": name, "status": x }),
                            *x == cur,
                        )
                    })
                    .collect();
                list.push(edit(
                    tr("gm_master_clear_status"),
                    json!({ "op": "romance", "name": name, "status": "" }),
                ));
                chips(&mut out, list);
            }
            out.push(h4(tr("gm_master_new_pair")));
            let npcs: Vec<String> = arr(&e["npcs"]).iter().map(|n| txt(&n["name"])).collect();
            if let Some(first) = npcs.first() {
                let mut who = pick("love_npc", first);
                if !npcs.contains(&who) {
                    who.clone_from(first);
                }
                out.push(step(tr("gm_master_with")));
                chips(
                    &mut out,
                    npcs.iter()
                        .map(|n| chip(n, "love_npc", n, *n == who))
                        .collect(),
                );
                out.push(step(tr("gm_master_relation")));
                chips(
                    &mut out,
                    statuses
                        .iter()
                        .map(|x| {
                            edit(
                                format!("{who} · {}", relation(x)),
                                json!({ "op": "romance", "name": who, "status": x }),
                            )
                        })
                        .collect(),
                );
                family::relative(&mut out, &e["kinship"], &who);
                contacts::render(&mut out, st, &npcs, &who);
            } else {
                out.push(note(tr("gm_master_no_npcs")));
            }
            family::household(&mut out, &e["household"]);
        }
        "things" => {
            out.push(h4(tr("gm_master_bag")));
            for i in arr(&e["items"]) {
                out.push(entry(
                    txt(&i),
                    "",
                    "",
                    vec![edit(
                        "✕",
                        json!({ "op": "item", "name": txt(&i), "drop": 1 }),
                    )],
                ));
            }
            out.push(ask(
                tr("gm_master_bag_hint"),
                "＋",
                "editjson",
                json!({ "op": "item", "name": "$v" }),
            ));
            out.push(h4(tr("gm_sheet_wardrobe")));
            for i in arr(&e["stash"]) {
                out.push(entry(
                    txt(&i),
                    "",
                    "",
                    vec![edit(
                        "✕",
                        json!({ "op": "stash", "name": txt(&i), "drop": 1 }),
                    )],
                ));
            }
            out.push(ask(
                tr("gm_master_stash_hint"),
                "＋",
                "editjson",
                json!({ "op": "stash", "name": "$v" }),
            ));
        }
        "habits" => {
            let writable = st["combat"] != true && st["ended"] != true;
            for x in arr(&e["habits"]) {
                let idx = x["index"].as_i64().unwrap_or(0);
                let on = x["on"].as_bool().unwrap_or(true);
                let src = match txt(&x["source"]).as_str() {
                    "canon" => tr("gm_master_canon"),
                    "learned" => tr("gm_master_learned"),
                    "base" => tr("gm_master_template"),
                    "manual" => tr("gm_master_manual"),
                    o => {
                        if o.is_empty() {
                            ""
                        } else {
                            tr("gm_master_custom")
                        }
                    }
                }
                .to_string();
                out.push(entry(
                    format!(
                        "{} {} — {}",
                        if on { "☑" } else { "☐" },
                        x["when_label"].as_str().or_else(|| x["when"].as_str()).unwrap_or_default(),
                        txt(&x["what"])
                    ),
                    txt(&x["canon"]),
                    src,
                    if writable { vec![
                        edit(
                            if on {
                                tr("gm_master_disable")
                            } else {
                                tr("gm_master_enable")
                            },
                            json!({ "op": "habit", "index": idx }),
                        ),
                        edit("✕", json!({ "op": "habit", "index": idx, "delete": 1 })),
                    ] } else { Vec::new() },
                ));
            }
            if !writable {
                habit_controls(&mut out, st);
                return Some(out);
            }
            let triggers = arr(&e["habit_triggers"]);
            let selected = pick("habit_when", "");
            let Some(choice) = triggers.iter().find(|t| t["value"] == selected)
                .or_else(|| triggers.first()) else {
                habit_controls(&mut out, st);
                return Some(out);
            };
            out.push(h4(tr("gm_master_add_habit")));
            out.push(step(tr("gm_master_when")));
            chips(
                &mut out,
                triggers.iter().map(|t| chip(
                    txt(&t["label"]), "habit_when", &txt(&t["value"]), t == choice,
                )).collect(),
            );
            out.push(step(tr("gm_master_what")));
            out.push(ask(
                fill("gm_master_habit_prompt", &[&txt(&choice["label"])]),
                "＋",
                "editjson",
                json!({ "op": "habit", "add": 1, "when": choice["value"], "what": "$v" }),
            ));
            habit_controls(&mut out, st);
        }
        "body_art" => {
            out.push(note(tr("gm_master_art_note")));
            out.push(ask(
                tr("gm_master_tattoo_hint"),
                tr("gm_master_tattoo"),
                "actjson",
                json!({ "action": "body_art", "kind": "tattoo", "text": "$v" }),
            ));
            out.push(h4(tr("gm_master_piercing")));
            let sites = [
                ("уши", "gm_master_ears"),
                ("хрящ", "gm_master_cartilage"),
                ("нос", "gm_master_nose"),
                ("септум", "gm_master_septum"),
                ("бровь", "gm_master_brow"),
                ("губа", "gm_master_lip"),
                ("язык", "gm_master_tongue"),
                ("пупок", "gm_master_navel"),
            ];
            let location = |key: &str| {
                sites.iter().find(|(k, _)| *k == key)
                    .map(|(_, label)| tr(label)).unwrap_or_else(|| tr("gm_master_tattoo"))
            };
            let site = pick("pierce", "уши");
            out.push(step(tr("gm_master_site")));
            chips(
                &mut out,
                sites.iter().map(|(v, l)| chip(tr(l), "pierce", v, site == *v)).collect(),
            );
            out.push(step(tr("gm_master_jewel")));
            out.push(ask(
                fill("gm_master_jewel_hint", &[location(&site)]),
                tr("gm_master_add"),
                "actjson",
                json!({ "action": "body_art", "kind": "piercing_jewelry", "site": site, "text": "$v" }),
            ));
            out.push(h4(tr("gm_master_marks")));
            let marks = arr(&e["body_art"]["marks"]);
            if marks.is_empty() {
                out.push(note(tr("gm_master_no_marks")));
            }
            let healing = arr(&e["body_art"]["healing"]);
            for m in marks {
                let state = if healing.contains(&m["value"]) { tr("gm_master_healing") } else { "" };
                out.push(entry(
                    location(&txt(&m["part"])),
                    txt(&m["value"]),
                    state,
                    vec![act(tr("gm_master_remove"), json!({
                        "action": "body_art", "kind": "remove", "text": m["value"]
                    }))],
                ));
            }
        }
        "fixes" => {
            out.push(note(tr("gm_master_instant")));
            let fixes = [
                ("heal", "gm_master_heal"),
                ("sober", "gm_master_sober"),
                ("unmakeup", "gm_master_unmakeup"),
                ("nails", "gm_master_nails_off"),
                ("clothesfix", "gm_master_mend"),
                ("artheal", "gm_master_heal_art"),
                ("unbind", "gm_master_unbind"),
                ("mana", "gm_master_refill_mana"),
                ("acqall", "gm_master_meet_all"),
            ];
            chips(
                &mut out,
                fixes
                    .iter()
                    .map(|(k, l)| act(tr(l), json!({ "action": "fix", "code": k })))
                    .collect(),
            );
        }
        "history" => {
            let a = &e["history_analysis"];
            let labels = &a["labels"];
            out.push(note(txt(&labels["help"])));
            let mut stats = row("stats", "", "", 0.0, "", "");
            stats.tiles = model(["conversation_messages", "history_entries", "canon_facts", "visited_places"]
                .into_iter()
                .map(|k| tile("", txt(&a[k]), txt(&labels[k]), "", "", false))
                .collect());
            out.push(stats);
            for step in arr(&a["steps"]) {
                let need = step["need"].as_bool() == Some(true);
                let actions = if need {
                    vec![act(txt(&labels["apply"]), json!({"action":"history_sync", "step":step["key"]}))]
                } else {
                    vec![]
                };
                out.push(entry(
                    format!("{} {}", if need { "•" } else { "✓" }, txt(&step["title"])),
                    txt(&step["what"]), "", actions,
                ));
            }
            for item in arr(&a["family_candidates"]) {
                out.push(note(if item["safe"].as_bool() == Some(true) {
                    txt(&item["text"])
                } else {
                    format!("{} · {}", txt(&labels["uncertain"]), txt(&item["text"]))
                }));
            }
            for report in arr(&a["reports"]) {
                out.push(h4(txt(&report["hero"])));
                if let Some(scales) = report["recoverable_scales"].as_object() {
                    for (k, v) in scales {
                        out.push(kv(k, txt(v)));
                    }
                }
                for x in arr(&report["habit_candidates"]) {
                    let title = if x["safe"].as_bool() == Some(true) {
                        txt(&x["text"])
                    } else {
                        txt(&labels["uncertain"])
                    };
                    out.push(entry(title, txt(&x["evidence"]), txt(&x["reason"]), vec![]));
                }
            }
            if a["pending"].as_bool() == Some(true) {
                btn_rows(&mut out, vec![act(txt(&labels["sync"]), json!({"action":"history_sync"}))], 1);
            }
        }
        "party" => {
            let d20 = e["d20"].as_bool() == Some(true);
            chips(
                &mut out,
                vec![
                    edit_on(
                        tr("gm_master_max_roll"),
                        json!({ "op": "d20" }),
                        d20,
                    ),
                    edit(
                        tr("gm_master_wallet"),
                        json!({ "op": "money", "value": 5000 }),
                    ),
                    act(tr("gm_master_tidy"), json!({ "action": "tidy" })),
                    act(tr("gm_master_join"), json!({ "action": "seat" })),
                    act(tr("gm_master_leave"), json!({ "action": "stand" })),
                ],
            );
            if st["party_life"]["can_undo"].as_bool() == Some(true) {
                chips(
                    &mut out,
                    vec![
                        act(tr("gm_master_undo"), json!({ "action": "turn_undo" })),
                    ],
                );
                out.push(ask(
                    tr("gm_master_replacement"),
                    tr("gm_master_rewrite"),
                    "actjson",
                    json!({ "action": "turn_rewrite", "text": "$v" }),
                ));
            }
            out.push(h4(tr("gm_master_era")));
            let era = txt(&e["era"]);
            chips(
                &mut out,
                arr(&e["eras"])
                    .iter()
                    .map(|x| {
                        edit_on(
                            e["era_labels"][txt(x)].as_str().unwrap_or_default(),
                            json!({ "op": "era", "value": txt(x) }),
                            txt(x) == era,
                        )
                    })
                    .collect(),
            );
            if st["economy"]["mode"].as_str() == Some("barter") {
                out.push(note(txt(&e["barter_label"])));
            } else if e["coins"].as_bool() == Some(true) {
                out.push(note(tr("gm_master_coins")));
            } else {
                out.push(h4(tr("gm_master_currency")));
                let cur = txt(&e["currency"]);
                chips(
                    &mut out,
                    arr(&e["fiats"])
                        .iter()
                        .map(|x| {
                            edit_on(
                                txt(x),
                                json!({ "op": "currency", "value": txt(x) }),
                                txt(x) == cur,
                            )
                        })
                        .collect(),
                );
            }
            let pl = &st["party_life"];
            out.push(h4(tr("gm_master_party")));
            chips(
                &mut out,
                vec![
                    act(
                        fill("gm_master_mode", &[&txt(&pl["mode_label"])]),
                        json!({ "action": "party_mode" }),
                    ),
                    act(
                        tr("gm_master_drop_cast"),
                        json!({ "action": "people_drop" }),
                    ),
                ],
            );
            out.push(ask(
                fill("gm_master_title_hint", &[&txt(&pl["title"])]),
                tr("gm_master_rename"),
                "actjson",
                json!({ "action": "party_rename", "value": "$v" }),
            ));
            out.push(step(tr("gm_master_cast")));
            let people = txt(&pl["people"]);
            chips(
                &mut out,
                arr(&pl["people_modes"])
                    .iter()
                    .map(|m| {
                        tile(
                            "",
                            txt(&m["label"]),
                            "",
                            "actjson",
                            json!({ "action": "people_mode", "value": txt(&m["key"]) }).to_string(),
                            txt(&m["key"]) == people,
                        )
                    })
                    .collect(),
            );
            out.push(h4(tr("gm_master_storytelling")));
            out.push(step(tr("gm_master_style")));
            let preset = txt(&pl["preset"]);
            chips(
                &mut out,
                arr(&pl["presets"])
                    .iter()
                    .map(|p| {
                        let mut t = tile(
                            "",
                            txt(&p["label"]),
                            "",
                            "actjson",
                            json!({ "action": "conduct_preset", "value": txt(&p["key"]) })
                                .to_string(),
                            txt(&p["key"]) == preset,
                        );
                        t.about = crate::s(txt(&p["about"]));
                        t
                    })
                    .collect(),
            );
            for g in arr(&pl["conduct"]) {
                out.push(step(txt(&g["title"])));
                chips(
                    &mut out,
                    arr(&g["items"])
                        .iter()
                        .map(|i| {
                            tile(
                                "",
                                txt(&i["label"]),
                                "",
                                "actjson",
                                json!({ "action": "conduct_toggle", "value": txt(&i["key"]) })
                                    .to_string(),
                                i["on"].as_bool() == Some(true),
                            )
                        })
                        .collect(),
                );
            }
            chips(
                &mut out,
                vec![act(
                    tr("gm_master_default_style"),
                    json!({ "action": "conduct_reset" }),
                )],
            );
            out.push(h4(tr("gm_master_topics")));
            if pl["themes_all"].as_bool() == Some(true) {
                out.push(note(tr("gm_master_topics_all")));
            } else {
                chips(
                    &mut out,
                    arr(&pl["themes"])
                        .iter()
                        .map(|t| {
                            tile(
                                "",
                                format!("✕ {}", txt(&t["label"])),
                                "",
                                "actjson",
                                json!({ "action": "theme_toggle", "value": txt(&t["key"]) })
                                    .to_string(),
                                true,
                            )
                        })
                        .collect(),
                );
            }
            out.push(ask(
                tr("gm_master_toggle_topic"),
                tr("gm_master_toggle"),
                "actjson",
                json!({ "action": "theme_find", "value": "$v" }),
            ));
            out.push(h4(tr("gm_master_records")));
            let mut r = row(
                "textarea",
                tr("gm_master_example"),
                tr("gm_master_apply"),
                0.0,
                "actjson",
                json!({ "action": "records", "text": "$v" }).to_string(),
            );
            r.max = 160.0;
            out.push(r);
        }
        "life" => {
            let pl = &st["party_life"];
            out.push(h4(tr("gm_master_alarm")));
            let alarm = txt(&pl["alarm"]);
            out.push(note(if alarm.is_empty() {
                tr("gm_master_alarm_none").to_string()
            } else {
                fill("gm_master_alarm_at", &[&alarm])
            }));
            out.push(ask(
                tr("gm_master_alarm_hint"),
                tr("gm_master_set"),
                "actjson",
                json!({ "action": "alarm", "value": "$v" }),
            ));
            if !alarm.is_empty() {
                chips(&mut out, vec![act(tr("gm_master_alarm_off"), json!({
                    "action": "alarm", "value": "off"
                }))]);
            }
            let trig = arr(&pl["triggers"]);
            if !trig.is_empty() {
                out.push(h4(tr("gm_master_deadlines")));
                for t in trig {
                    out.push(entry(
                        txt(&t["text"]),
                        "",
                        "",
                        vec![act(
                            "✕",
                            json!({ "action": "trigger_remove", "value": t["id"].to_string() }),
                        )],
                    ));
                }
            }
            let dirty = arr(&pl["dirty"]);
            if !dirty.is_empty() {
                out.push(h4(tr("gm_master_laundry")));
                chips(
                    &mut out,
                    dirty
                        .iter()
                        .map(|d| {
                            act(
                                fill("gm_master_launder", &[&txt(d)]),
                                json!({ "action": "launder", "value": txt(d) }),
                            )
                        })
                        .collect(),
                );
            }
            let debt = pl["debt"].as_i64().unwrap_or(0);
            if debt > 0 {
                out.push(h4(format!("{} · {debt}", tr("gm_master_debt"))));
                chips(
                    &mut out,
                    vec![act(
                        tr("gm_master_repay"),
                        json!({ "action": "pay_debt" }),
                    )],
                );
            }
            let jobs = arr(&pl["jobs"]);
            if !jobs.is_empty() {
                out.push(h4(tr("gm_master_work")));
                for j in jobs {
                    let name = txt(&j["name"]);
                    out.push(entry(
                        &name,
                        txt(&j["place"]),
                        "",
                        vec![
                            act(tr("gm_master_shift"), json!({ "action": "job_shift", "value": name })),
                            act(tr("gm_master_quit"), json!({ "action": "job_quit", "value": name })),
                        ],
                    ));
                }
            }
            let stash = arr(&pl["stash"]);
            if !stash.is_empty() {
                out.push(h4(tr("gm_master_discard")));
                out.push(note(tr("gm_master_discard_note")));
                chips(
                    &mut out,
                    stash
                        .iter()
                        .map(|i| {
                            act(
                                format!("✕ {}", txt(i)),
                                json!({ "action": "stash_drop", "value": txt(i) }),
                            )
                        })
                        .collect(),
                );
            }
        }
        _ => return None,
    }
    Some(out)
}

pub fn people(st: &Value) -> Vec<SheetRow> {
    let e = &st["edit"];
    let mut out = Vec::new();
    let fields = &e["field_labels"];
    let caption = |key: &str| fields[key].as_str().unwrap_or_else(|| tr("gm_master_custom"));
    let tmpl = |name: &str, field: &str| json!({ "op": "npccard", "name": name, "field": field, "value": "$v" });
    for n in arr(&e["npcs"]) {
        let name = txt(&n["name"]);
        let card = &n["card"];
        let full = if txt(&n["full"]).is_empty() {
            name.clone()
        } else {
            txt(&n["full"])
        };
        out.push(h4(format!(
            "{full}{}",
            if txt(&n["who"]).is_empty() {
                String::new()
            } else {
                format!(" · {}", txt(&n["who"]))
            }
        )));
        if let Some(points) = n["attitude_points"].as_f64() {
            let mut r = slider(tr("gm_sheet_attitude"), points, -100.0, 100.0, "", "");
            r.action = crate::s("editjson");
            r.arg = crate::s(json!({"op":"npc","name":name,"points":"$n"}).to_string());
            out.push(r);
        } else {
            out.push(slider(
                tr("gm_sheet_attitude"),
                n["attitude"].as_f64().unwrap_or(0.0),
                -10.0,
                10.0,
                "npc",
                &name,
            ));
        }
        out.push(field(
            tr("gm_master_role"),
            txt(&n["who"]),
            tr("gm_master_role_hint"),
            json!({ "op": "npc", "name": name, "who": "$v" }),
        ));
        out.push(field(
            tr("gm_master_bond"),
            txt(&n["bond"]),
            tr("gm_master_bond_hint"),
            json!({ "op": "npc", "name": name, "bond": "$v" }),
        ));
        out.push(field(
            tr("gm_master_goal"),
            txt(&n["goal"]),
            "",
            json!({ "op": "npcwants", "name": name, "value": "$v" }),
        ));
        out.push(field(
            tr("gm_master_born"),
            txt(&n["birthday"]),
            "14.03",
            json!({ "op": "birthday", "name": name, "value": "$v" }),
        ));
        // Respect an explicit empty list. Older servers only sent field labels.
        let keys = match e["card_fields"].as_array() {
            Some(keys) => keys.iter().filter_map(Value::as_str).collect::<Vec<_>>(),
            None => [
                "полное_имя", "возраст", "облик", "телосложение", "характер", "профессия",
                "статус", "манера_речи", "занятие", "любит", "нельзя", "тайна", "заблуждение", "инвентарь",
            ].into_iter().filter(|&k| fields[k].is_string()).collect(),
        };
        for key in keys {
            if let Some(label) = fields[key].as_str().filter(|s| !s.trim().is_empty()) {
                out.push(field(label, txt(&card[key]), "", tmpl(&name, key)));
            }
        }
        for key in ["to_contact", "to_hero"] {
            if let Some(label) = fields[key].as_str() {
                out.push(field(label, txt(&card[key]), "", tmpl(&name, key)));
            }
        }
        for (key, column) in [
            ("голос", "voice"), ("мысли", "thinks"), ("место", "place"), ("поза", "pose"),
        ] {
            out.push(field(caption(key), txt(&n[column]), "", tmpl(&name, key)));
        }
        out.push(ask(
            tr("gm_master_new_fact"),
            tr("gm_master_add_fact"),
            "editjson",
            tmpl(&name, "факт"),
        ));
        for fact in arr(&n["facts"]) {
            out.push(note(txt(&fact)));
        }
        if let Some(label) = e["schedule_label"].as_str() {
            out.push(field(
                label,
                txt(&n["routine"]),
                "9-18 — …  /  auto  /  clear",
                json!({ "op": "npc_schedule", "name": name, "value": "$v" }),
            ));
        }
        if let Some(label) = e["plan_label"].as_str() {
            if let Some(goal) = n["project"]["goal"].as_str() {
                out.push(note(format!("{} · {}/{}", goal, txt(&n["project"]["done"]), arr(&n["project"]["steps"]).len())));
                let mut actions = vec![];
                if n["project"]["done"].as_u64().unwrap_or(0) < arr(&n["project"]["steps"]).len() as u64 {
                    actions.push(edit("✓ +1", json!({ "op": "npc_plan", "name": name, "value": "+1" })));
                }
                actions.push(edit(format!("× {label}"), json!({ "op": "npc_plan", "name": name, "value": "-" })));
                chips(&mut out, actions);
            } else {
                out.push(ask(label, "+", "editjson", json!({ "op": "npc_plan", "name": name, "value": "$v" })));
            }
        }
        let axes = &n["axes"];
        for ax in ["любовь", "доверие", "страх", "власть"] {
            let mut r = slider(
                caption(ax),
                axes[ax].as_f64().unwrap_or(0.0),
                if ax == "власть" { -100.0 } else { 0.0 },
                100.0,
                "",
                "",
            );
            r.action = crate::s("editjson");
            r.arg = crate::s(
                json!({ "op": "npccard", "name": name, "field": ax, "value": "$n" }).to_string(),
            );
            out.push(r);
        }
        let key = n["key"].as_bool() == Some(true);
        chips(
            &mut out,
            vec![
                edit_on(
                    if key {
                        tr("gm_master_key_npc")
                    } else {
                        tr("gm_master_mark_npc")
                    },
                    json!({ "op": "npc", "name": name, "key": "toggle" }),
                    key,
                ),
                tile(
                    "danger",
                    tr("gm_master_forget"),
                    "",
                    "edit",
                    json!({ "op": "npc", "name": name, "delete": 1 }).to_string(),
                    false,
                ),
            ],
        );
    }
    out.push(h4(tr("gm_master_new_npc")));
    out.push(ask(
        tr("gm_master_contact_hint"),
        tr("gm_master_add"),
        "npcadd",
        json!({}),
    ));
    out
}

#[cfg(test)]
mod currency_tests {
    use super::*;
    use slint::Model;

    #[test]
    fn address_fields_edit_one_direction_and_support_older_servers() {
        let mut st = json!({"edit":{"npcs":[{
            "name":"Mira","card":{"to_contact":"Beacon","to_hero":"Captain"}
        }]}});
        assert!(!people(&st).iter().any(|r| r.arg.contains("to_contact")));
        st["edit"]["field_labels"] = json!({"to_contact":"You call them","to_hero":"They call you"});
        let rows = people(&st);
        for (key, old) in [("to_contact", "Beacon"), ("to_hero", "Captain")] {
            let row = rows.iter().find(|r| r.arg.contains(key)).unwrap();
            assert_eq!(row.text.as_str(), old);
            assert_eq!(row.action.as_str(), "editjson");
            let mut edit = serde_json::from_str::<Value>(&row.arg).unwrap();
            crate::sections::fill(&mut edit, "Pilot");
            assert_eq!(edit, json!({"op":"npccard","name":"Mira","field":key,"value":"Pilot"}));
        }
    }

    #[test]
    fn precise_and_legacy_contact_sliders_use_distinct_units() {
        let st = json!({"edit":{"npcs":[
            {"name":"Lea","attitude":3.7,"attitude_points":37},
            {"name":"Kai","attitude":-3}
        ]}});
        let rows = people(&st);
        let r = rows.iter().find(|r| r.arg.contains("points")).unwrap();
        assert_eq!((r.num, r.min, r.max), (37.0, -100.0, 100.0));
        assert_eq!(r.action.as_str(), "editjson");
        let mut op = serde_json::from_str::<Value>(&r.arg).unwrap();
        crate::sections::fill(&mut op, "-72");
        assert_eq!(op, json!({"op":"npc","name":"Lea","points":-72.0}));
        let old = rows.iter().find(|r| r.arg == "npc|Kai").unwrap();
        assert_eq!((old.num, old.min, old.max), (-3.0, -10.0, 10.0));
    }

    #[test]
    fn currency_controls_follow_the_selected_economy() {
        let mut st = json!({"edit":{"currency":"JPY","fiats":["USD","JPY"],"coins":false}});
        let rows = form(&st, "party").unwrap();
        let choices: Vec<_> = rows.iter().flat_map(|r| r.tiles.iter())
            .filter(|t| t.arg.contains("currency")).collect();
        assert_eq!(choices.len(), 2);
        assert!(!choices[0].on && choices[1].on);
        assert_eq!(serde_json::from_str::<Value>(&choices[1].arg).unwrap()["value"], "JPY");
        for mode in ["coins", "barter"] {
            st["edit"]["coins"] = json!(mode == "coins");
            st["economy"] = json!({"mode":mode});
            let rows = form(&st, "party").unwrap();
            assert!(!rows.iter().flat_map(|r| r.tiles.iter()).any(|t| t.arg.contains("currency")));
        }
    }
}
