use std::collections::{BTreeSet, HashMap};
use std::sync::Mutex;

use serde_json::{Value, json};

use crate::game_sheet::{row, sub, tile, txt};
use crate::labels::t as tr;
use crate::{SheetRow, SheetTile, model, s};

static HERO: Mutex<String> = Mutex::new(String::new());
pub static PARTIES: Mutex<Value> = Mutex::new(Value::Null);

pub fn hero() -> String {
    HERO.lock().unwrap().clone()
}

pub fn set_hero(name: &str) {
    *HERO.lock().unwrap() = name.to_string();
}

fn entry(
    title: impl AsRef<str>,
    text: impl AsRef<str>,
    meta: impl AsRef<str>,
    buttons: Vec<SheetTile>,
) -> SheetRow {
    let mut r = row("entry", title, meta, 1.0, "", "");
    r.text = s(text);
    r.tiles = model(buttons);
    r
}

fn act(label: impl AsRef<str>, body: Value, main: bool) -> SheetTile {
    tile("", label, "", "actjson", body.to_string(), main)
}

fn offers<'a>(st: &'a Value, hist: &'a Value) -> &'a Value {
    if st.get("revision").is_some() {
        st
    } else {
        hist
    }
}

fn theme_question(t: &Value, later: Option<&str>) -> SheetRow {
    let answer = |yes: i32| json!({"action":"theme_offer", "value":t["key"], "yes":yes});
    let mut choices = vec![
        act(txt(&t["yes"]), answer(1), true),
        act(txt(&t["no"]), answer(0), false),
    ];
    if let Some(key) = later {
        choices.push(later_tile(key));
        entry(txt(&t["question"]), "", "", choices)
    } else {
        entry(
            txt(&t["question"]),
            txt(&t["about"]),
            txt(&t["title"]),
            choices,
        )
    }
}

fn choice_rows(card: &Value, variants: &[Value], hero: &str) -> Vec<SheetRow> {
    variants.iter().enumerate().map(|(index, option)| {
        let buttons = if option["available"] == true {
            vec![act(
                txt(&option["button"]),
                json!({"action":"choice_card", "index":index, "hero":hero, "tag":card["tag"], "_play":true}),
                false,
            )]
        } else {
            vec![]
        };
        entry(txt(&option["label"]), "", "", buttons)
    }).collect()
}

pub fn cards(st: &Value, hist: &Value) -> Vec<SheetRow> {
    let mut out = Vec::new();
    let heroes = st["heroes"].as_array().cloned().unwrap_or_default();
    if heroes.len() > 1 {
        let cur = txt(&st["hero"]["name"]);
        let mut r = row("btnrow", "", "", 0.0, "", "");
        r.tiles = model(
            heroes
                .iter()
                .map(|h| {
                    tile(
                        "",
                        format!("👤 {}", txt(&h["name"])),
                        "",
                        "hero",
                        txt(&h["name"]),
                        txt(&h["name"]) == cur,
                    )
                })
                .collect(),
        );
        out.push(sub(tr("gm_sheet_pick")));
        out.push(r);
    }
    let t = &offers(st, hist)["theme_offer"];
    if t["key"].is_string() {
        out.push(theme_question(t, None));
    }
    let c = &offers(st, hist)["choice_card"];
    let variants = c["варианты"].as_array().cloned().unwrap_or_default();
    if !variants.is_empty() {
        let q = if txt(&c["вопрос"]).is_empty() {
            tr("gm_notice_choice").to_string()
        } else {
            txt(&c["вопрос"])
        };
        let hero = if txt(&c["герой"]).is_empty() {
            hero()
        } else {
            txt(&c["герой"])
        };
        if c["kind"] == "jobs" || c["kind"] == "education" {
            out.push(sub(q));
            out.extend(choice_rows(c, &variants, &hero));
        } else if c["kind"] == "barter" {
            out.push(sub(q));
            for (i, offer) in variants.iter().enumerate() {
                let buttons = if offer["available"] == true {
                    vec![act(
                        txt(&c["вопрос"]),
                        json!({"action":"choice_card","index":i,"hero":hero,"tag":c["tag"],"_play":true}),
                        false,
                    )]
                } else {
                    vec![]
                };
                out.push(entry(txt(&offer["label"]), "", "", buttons));
            }
        } else {
            out.push(entry(q, "", "", variants.iter().enumerate().map(|(i, v)| {
                act(txt(&v["label"]), json!({ "action": "choice_card", "index": i, "hero": hero, "tag": c["tag"], "_play": true }), i == 0)
            }).collect()));
        }
    }
    let shop = &offers(st, hist)["shop_card"];
    let goods = shop["goods"].as_array().cloned().unwrap_or_default();
    if !goods.is_empty() {
        let open = shop["open"].as_bool() == Some(true);
        let name = txt(&shop["shop"]);
        let mut r = row(
            "group",
            format!("🛍 {name}"),
            if open {
                format!("{} {}", txt(&shop["funds_label"]), txt(&shop["money"]))
                    .trim()
                    .to_owned()
            } else {
                tr("gm_sheet_closed").to_owned()
            },
            if crate::game_sheet::is_open("shop") {
                1.0
            } else {
                0.0
            },
            "toggle",
            "shop",
        );
        r.depth = 0;
        out.push(r);
        if crate::game_sheet::is_open("shop") {
            for g in goods {
                let item = txt(&g["item"]);
                let short = matches!(
                    (txt(&shop["money"]).parse::<i64>(), txt(&g["price"]).parse::<i64>()),
                    (Ok(wallet), Ok(price)) if wallet < price
                );
                let b = if open && !short {
                    vec![act(
                        tr("gm_sheet_buy"),
                        json!({ "action": "shop_buy", "shop": name, "item": item, "hero": txt(&st["hero"]["name"]) }),
                        false,
                    )]
                } else {
                    vec![]
                };
                let label = shop["item_labels"][item.as_str()].as_str().unwrap_or(&item);
                let note = if open && short {
                    tr("gm_sheet_insufficient")
                } else {
                    ""
                };
                let mut e = entry(label, note, txt(&g["price"]), b);
                e.num = 0.0;
                out.push(e);
            }
        }
    }
    out
}

pub static PROMPT: Mutex<Option<String>> = Mutex::new(None);
static LATER: Mutex<BTreeSet<String>> = Mutex::new(BTreeSet::new());

pub fn later(key: &str) {
    LATER.lock().unwrap().insert(key.to_string());
}

fn later_tile(key: &str) -> SheetTile {
    tile("", tr("gm_hero_later"), "", "prompt_later", key, false)
}

pub(crate) fn clue_source(clue: &Value) -> String {
    let source = match clue["источник"].as_str() {
        None | Some("" | "неизвестен") => tr("gm_sheet_unknown"),
        Some(source) => source,
    };
    format!("{} · {source}", tr("gm_sheet_source"))
}

pub fn prompt(st: &Value, hist: &Value) -> Option<(String, String, String, Vec<SheetRow>)> {
    if st["ended"] == true
        || st["ended"].as_str().is_some_and(|s| !s.is_empty())
        || st["awaiting_hero"] == true
    {
        return None;
    }
    let key_for =
        |kind: &str, item: Value| json!([st["party"], st["created_at"], kind, item]).to_string();
    let skip = LATER.lock().unwrap();
    let t = &offers(st, hist)["theme_offer"];
    let key = key_for("theme", json!(t["key"]));
    if t["key"].is_string() && !skip.contains(&key) {
        let rows = vec![theme_question(t, Some(&key))];
        return Some((key, txt(&t["title"]), txt(&t["about"]), rows));
    }
    let c = &offers(st, hist)["choice_card"];
    let variants = c["варианты"].as_array().cloned().unwrap_or_default();
    let key = key_for("choice", json!([c["tag"], c["герой"]]));
    if c["kind"] != "barter" && !variants.is_empty() && !skip.contains(&key) {
        let q = if txt(&c["вопрос"]).is_empty() {
            tr("gm_notice_choice").to_string()
        } else {
            txt(&c["вопрос"])
        };
        let hero = if txt(&c["герой"]).is_empty() {
            hero()
        } else {
            txt(&c["герой"])
        };
        if c["kind"] == "jobs" || c["kind"] == "education" {
            let mut rows = choice_rows(c, &variants, &hero);
            rows.push(entry("", "", "", vec![later_tile(&key)]));
            return Some((key, q, String::new(), rows));
        }
        let mut b: Vec<SheetTile> = variants.iter().enumerate().map(|(i, v)| act(txt(&v["label"]), json!({ "action": "choice_card", "index": i, "hero": hero, "tag": c["tag"], "_play": true }), i == 0)).collect();
        b.push(later_tile(&key));
        return Some((key, q, String::new(), vec![entry("", "", "", b)]));
    }
    for x in st["lore"].as_array().into_iter().flatten() {
        if x["pinned"].as_bool() == Some(true) || txt(&x["status"]) != "preliminary" {
            continue;
        }
        let id = x["id"].as_i64().unwrap_or(0).to_string();
        let key = key_for("canon", json!([id, x["text"]]));
        if skip.contains(&key) {
            continue;
        }
        let rows = vec![entry(
            txt(&x["text"]),
            "",
            format!("#{id}"),
            vec![
                tile("", tr("gm_master_verify"), "", "canon_confirm", &id, true),
                tile("", tr("gm_notice_dispute"), "", "canon_dispute", &id, false),
                tile("", tr("gm_notice_pin"), "", "canon_pin", &id, false),
                later_tile(&key),
            ],
        )];
        return Some((
            key,
            tr("gm_notice_lore").into(),
            tr("gm_notice_lore_hint").into(),
            rows,
        ));
    }
    for c in st["clues"].as_array().into_iter().flatten() {
        if txt(&c["статус"]) != "непроверена" {
            continue;
        }
        let name = txt(&c["название"]);
        let key = key_for("clue", json!([c["id"], name]));
        if skip.contains(&key) {
            continue;
        }
        let rows = vec![entry(
            &name,
            txt(&c["описание"]),
            clue_source(c),
            vec![
                act(
                    tr("gm_master_verify"),
                    json!({ "action": "clue_confirm", "name": name }),
                    true,
                ),
                act(
                    tr("gm_master_disprove"),
                    json!({ "action": "clue_refute", "name": name }),
                    false,
                ),
                later_tile(&key),
            ],
        )];
        return Some((
            key,
            tr("gm_notice_clue").into(),
            tr("gm_notice_clue_hint").into(),
            rows,
        ));
    }
    None
}

#[derive(Default)]
struct Form {
    text: HashMap<String, String>,
    pick: HashMap<String, String>,
    themes: BTreeSet<String>,
    conduct: BTreeSet<String>,
    sandbox: bool,
    routes_only: bool,
    model_cast: bool,
}

static FORM: Mutex<Option<Form>> = Mutex::new(None);

pub fn form_reset() {
    *FORM.lock().unwrap() = Some(Form {
        sandbox: true,
        ..Default::default()
    });
}

fn with<R>(f: impl FnOnce(&mut Form) -> R) -> R {
    let mut g = FORM.lock().unwrap();
    f(g.get_or_insert_with(|| Form {
        sandbox: true,
        ..Default::default()
    }))
}

pub fn form_text(field: &str, value: &str) {
    with(|f| f.text.insert(field.to_string(), value.to_string()));
}

pub fn form_pick(arg: &str) {
    let (k, v) = arg.split_once('|').unwrap_or((arg, ""));
    with(|f| match k {
        "theme" => {
            if !f.themes.remove(v) {
                f.themes.insert(v.to_string());
            }
        }
        "conduct" => {
            if !f.conduct.remove(v) {
                for group in [
                    &["slow_scene", "fast_cut"][..],
                    &["long_reply", "short_reply", "brief"],
                ] {
                    if group.contains(&v) {
                        f.conduct.retain(|k| !group.contains(&k.as_str()));
                    }
                }
                f.conduct.insert(v.to_string());
            }
        }
        "sandbox" => f.sandbox = !f.sandbox,
        "map_free" => f.routes_only = !f.routes_only,
        "model_cast" => f.model_cast = !f.model_cast,
        "people" if v == "none" => {
            f.model_cast = false;
            f.pick.insert(k.into(), v.into());
        }
        _ => {
            f.pick.insert(k.to_string(), v.to_string());
        }
    });
}

fn choices(out: &mut Vec<SheetRow>, title: &str, key: &str, opts: &[(&str, &str)], cur: &str) {
    out.push(sub(title));
    let list: Vec<SheetTile> = opts
        .iter()
        .map(|(v, l)| tile("", *l, "", "np", format!("{key}|{v}"), cur == *v))
        .collect();
    crate::master::pack(out, list, 0, 780.0);
}

fn area(out: &mut Vec<SheetRow>, label: &str, field: &str, current: &str, height: f32) {
    let mut r = row("textarea", label, "", 0.0, "np_text", field);
    r.text = s(current);
    r.max = height;
    out.push(r);
}

pub fn form_rows() -> Vec<SheetRow> {
    let meta = PARTIES.lock().unwrap().clone();
    with(|f| {
        let t = |k: &str| f.text.get(k).cloned().unwrap_or_default();
        let p = |k: &str, d: &str| f.pick.get(k).cloned().unwrap_or_else(|| d.to_string());
        let mut out = Vec::new();
        let setup = &meta["setup"];
        for (label, key, height) in [
            ("gm_new_hero", "hero", 100.0),
            ("gm_sheet_world", "world", 80.0),
            ("gm_new_story", "story", 80.0),
            ("gm_new_name", "title", 44.0),
            ("gm_new_facts", "facts", 92.0),
        ] {
            area(&mut out, tr(label), key, &t(key), height);
        }
        choices(
            &mut out,
            tr("gm_new_tone"),
            "tone",
            &[
                ("пополам", tr("gm_new_balanced")),
                ("всерьёз", tr("gm_new_serious")),
                ("комедия", tr("gm_new_comic")),
            ],
            &p("tone", "пополам"),
        );
        let mut eras = vec![("", tr("gm_new_auto"))];
        if let Some(labels) = setup["eras"].as_object() {
            for (key, label) in labels {
                if let Some(label) = label.as_str() {
                    eras.push((key.as_str(), label));
                }
            }
        }
        choices(&mut out, tr("gm_master_era"), "era", &eras, &p("era", ""));
        for (k, key, label, default) in [
            ("people_modes", "people", "gm_master_cast", "few"),
            ("presets", "style", "gm_master_style", ""),
        ] {
            let mut options = Vec::new();
            if key == "style" {
                options.push(("", tr("gm_new_auto")));
            }
            for item in setup[k].as_array().into_iter().flatten() {
                if let (Some(id), Some(label)) = (item["key"].as_str(), item["label"].as_str()) {
                    options.push((id, label));
                }
            }
            choices(&mut out, tr(label), key, &options, &p(key, default));
            if key == "people" && p(key, default) != "none" {
                out.push(row(
                    "toggle",
                    tr("gm_new_generate"),
                    "",
                    f.model_cast as u8 as f32,
                    "np",
                    "model_cast|",
                ));
                if f.model_cast {
                    out.push(sub(tr("gm_new_consent")));
                }
            }
        }
        let chats: Vec<String> = meta["chats"]
            .as_array()
            .map(|a| a.iter().map(txt).collect())
            .unwrap_or_default();
        if !chats.is_empty() {
            let cur = p("scope", &chats[0]);
            let opts: Vec<(String, String)> = chats
                .iter()
                .map(|c| {
                    (
                        c.clone(),
                        if c == "Local" {
                            tr("gm_new_local").to_owned()
                        } else {
                            c.clone()
                        },
                    )
                })
                .collect();
            let refs: Vec<(&str, &str)> =
                opts.iter().map(|(a, b)| (a.as_str(), b.as_str())).collect();
            choices(&mut out, tr("gm_new_scope"), "scope", &refs, &cur);
        }
        out.push(row(
            "toggle",
            tr("gm_new_free"),
            "",
            if f.sandbox { 1.0 } else { 0.0 },
            "np",
            "sandbox|",
        ));
        if !f.sandbox {
            area(
                &mut out,
                tr("gm_new_goal"),
                "objective",
                &t("objective"),
                80.0,
            );
        }
        out.push(row(
            "toggle",
            tr("gm_new_routes"),
            "",
            f.routes_only as u8 as f32,
            "np",
            "map_free|",
        ));
        for (kind, groups, selected) in [
            ("conduct", &setup["conduct"], &f.conduct),
            ("theme", &meta["themes"], &f.themes),
        ] {
            for group in groups.as_array().into_iter().flatten() {
                out.push(sub(txt(&group["title"])));
                let list = group["items"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .map(|item| {
                        let key = txt(&item["key"]);
                        tile(
                            "",
                            txt(&item["label"]),
                            "",
                            "np",
                            format!("{kind}|{key}"),
                            selected.contains(&key),
                        )
                    })
                    .collect();
                crate::master::pack(&mut out, list, 0, 780.0);
            }
        }
        let mut go = row("btnrow", "", "", 0.0, "", "");
        go.tiles = model(vec![tile("", tr("gm_new_start"), "", "np_send", "", true)]);
        out.push(go);
        out
    })
}

pub fn form_body() -> Option<Value> {
    with(|f| {
        let t = |k: &str| f.text.get(k).cloned().unwrap_or_default();
        let p = |k: &str| f.pick.get(k).cloned().unwrap_or_default();
        if t("hero").trim().is_empty() {
            return None;
        }
        let facts: Vec<_> = t("facts")
            .lines()
            .map(str::trim)
            .filter(|v| !v.is_empty())
            .map(str::to_owned)
            .collect();
        let chats: Vec<String> = PARTIES.lock().unwrap()["chats"]
            .as_array()
            .map(|a| a.iter().map(txt).collect())
            .unwrap_or_default();
        let scope = if p("scope").is_empty() {
            chats.first().cloned().unwrap_or_default()
        } else {
            p("scope")
        };
        let mut body = json!({
            "scope": scope, "hero": t("hero"), "world": t("world"), "story": t("story"), "title": t("title"),
            "facts":facts, "map_free":!f.routes_only,
            "model_cast":f.model_cast && p("people")!="none",
            "tone": if p("tone").is_empty() { "пополам".into() } else { p("tone") },
            "era": p("era"), "people": if p("people").is_empty() { "few".into() } else { p("people") },
            "style": p("style"), "freeplay": f.sandbox,
        });
        if !f.sandbox && !t("objective").trim().is_empty() {
            body["objective"] = json!(t("objective"));
        }
        if !f.conduct.is_empty() {
            body["conduct"] = json!(f.conduct);
        }
        if !f.themes.is_empty() {
            body["themes"] = json!(f.themes.iter().cloned().collect::<Vec<_>>());
        }
        Some(body)
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use slint::Model;

    #[test]
    fn education_rows_preserve_subject_indices_across_read_only_grades() {
        let st = json!({"party":"bay", "revision":9, "choice_card":{
            "kind":"education", "tag":"study-9", "герой":"Iris", "вопрос":"Study",
            "варианты":[
                {"available":false, "label":"History 5"},
                {"available":true, "button":"Submit", "label":"Essay"}
            ]
        }});
        let (_, _, _, rows) = prompt(&st, &Value::Null).unwrap();
        assert_eq!(rows[0].tiles.row_count(), 0);
        let tile = rows[1].tiles.row_data(0).unwrap();
        assert_eq!(tile.title, "Submit");
        assert_eq!(serde_json::from_str::<Value>(&tile.arg).unwrap(),
            json!({"action":"choice_card","index":1,"hero":"Iris","tag":"study-9","_play":true}));
        let sheet = cards(&st, &Value::Null);
        assert!(sheet.iter().any(|row| row.tiles.iter().any(|t| t.arg == tile.arg)));
    }

    #[test]
    fn contract_rows_preserve_the_hero_and_skip_unavailable_shifts() {
        let st = json!({"party":"pier", "revision":7, "choice_card":{
            "kind":"jobs", "tag":"job-7", "герой":"Kai", "вопрос":"Work",
            "варианты":[
                {"available":false, "label":"Porter"},
                {"available":true, "button":"Shift", "label":"Runner"}
            ]
        }});
        let (_, _, _, rows) = prompt(&st, &Value::Null).unwrap();
        assert_eq!(rows[0].tiles.row_count(), 0);
        let tile = rows[1].tiles.row_data(0).unwrap();
        assert_eq!(tile.title, "Shift");
        assert_eq!(serde_json::from_str::<Value>(&tile.arg).unwrap(),
            json!({"action":"choice_card","index":1,"hero":"Kai","tag":"job-7","_play":true}));
        let sheet = cards(&st, &Value::Null);
        assert!(sheet.iter().any(|row| row.tiles.iter().any(|t| t.arg == tile.arg)));
    }

    #[test]
    fn deferred_prompts_only_belong_to_one_campaign_and_entry() {
        for record in [
            json!({"clues":[{"название":"Ring","id":"r1","статус":"непроверена"}]}),
            json!({"lore":[{"id":1,"text":"Ring","status":"preliminary"}]}),
            json!({"choice_card":{"tag":"same","варианты":[{"label":"Go"}]}}),
            json!({"theme_offer":{"key":"trade"}}),
        ] {
            let mut state = record;
            state["revision"] = json!(4);
            state["party"] = json!("harbour");
            state["created_at"] = json!(101);
            let (key, _, _, _) = prompt(&state, &Value::Null).unwrap();
            later(&key);
            state["revision"] = json!(5);
            assert!(prompt(&state, &Value::Null).is_none());
            state["party"] = json!("forest");
            assert!(prompt(&state, &Value::Null).is_some());
            state["party"] = json!("harbour");
            state["created_at"] = json!(102);
            assert!(prompt(&state, &Value::Null).is_some());
            state["ended"] = json!("Over");
            assert!(prompt(&state, &Value::Null).is_none());
        }
    }

    #[test]
    fn clue_prompt_tracks_the_id_and_translates_actions() {
        let mut state = json!({"party":"guild","clues":[{"id":"k1","название":"Key","статус":"непроверена","источник":"неизвестен"}]});
        let (key, title, _, rows) = prompt(&state, &Value::Null).unwrap();
        later(&key);
        state["clues"][0]["id"] = json!("k2");
        let (next, _, _, _) = prompt(&state, &Value::Null).unwrap();
        assert_ne!(next, key);
        assert_eq!(title, tr("gm_notice_clue"));
        assert!(
            rows[0]
                .tiles
                .iter()
                .any(|t| t.title == tr("gm_master_verify"))
        );
        assert!(!rows[0].value.contains("неизвестен"));
    }

    #[test]
    fn campaign_setup_preserves_world_facts_and_resets_model_choice() {
        form_reset();
        assert!(form_body().is_none());
        form_text("hero", "Jo");
        form_text("facts", "Gate closed\n\n Visit at dawn  ");
        form_pick("map_free|");
        form_pick("model_cast|");
        form_pick("conduct|slow_scene");
        form_pick("conduct|fast_cut");
        let first = form_body().unwrap();
        assert_eq!(first["conduct"], json!(["fast_cut"]));
        assert_eq!(first["facts"], json!(["Gate closed", "Visit at dawn"]));
        assert_eq!(first["model_cast"], true);
        assert_eq!(first["map_free"], false);
        assert!(first.get("rating").is_none());
        form_pick("people|none");
        form_pick("people|town");
        assert_eq!(form_body().unwrap()["model_cast"], false);
        form_reset();
        form_text("hero", "Mira");
        let next = form_body().unwrap();
        assert_eq!(next["facts"], json!([]));
        assert_eq!(next["map_free"], true);
        assert_eq!(next["model_cast"], false);
        assert!(
            form_rows()
                .iter()
                .any(|row| row.arg == "facts" && row.kind == "textarea")
        );
    }
}
