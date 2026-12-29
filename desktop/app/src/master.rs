use std::collections::HashMap;
use std::sync::Mutex;

use serde_json::{Value, json};

use crate::game_sheet::{btn_rows, edit_btn, input, kv, slider, sub, tile, tiles, txt};
use crate::labels::{fill, t as tr};
use crate::{SheetRow, SheetTile};

thread_local! {
    pub static SECTION_W: std::cell::RefCell<f32> = const { std::cell::RefCell::new(820.0) };
}

pub(crate) const SECTIONS: [(&str, &str); 24] = [
    ("needs", "gm_hero_needs"),
    ("crew", "gm_crew_title"),
    ("vitals", "gm_master_vitals"),
    ("scales", "gm_hero_scales"),
    ("temper", "gm_master_temper"),
    ("skills", "gm_hero_skills"),
    ("body", "gm_hero_body"),
    ("identity", "gm_master_identity"),
    ("look", "gm_hero_look"),
    ("time", "gm_master_time"),
    ("place", "gm_master_place"),
    ("people", "gm_sheet_people"),
    ("love", "gm_master_love"),
    ("things", "gm_sheet_items"),
    ("habits", "gm_hero_habits"),
    ("langs", "gm_master_langs"),
    ("beauty", "gm_master_beauty"),
    ("body_art", "gm_master_body_art"),
    ("race", "gm_master_race"),
    ("story", "gm_master_story"),
    ("fixes", "gm_master_fixes"),
    ("history", "gm_hero_history"),
    ("party", "gm_master_party"),
    ("life", "gm_master_life"),
];

#[derive(Default, Clone)]
pub struct Nav {
    pub group: String,
    pub section: String,
    pub query: String,
    pub width: f32,
}

pub static NAV: Mutex<Option<Nav>> = Mutex::new(None);

pub fn nav() -> Nav {
    NAV.lock().unwrap().clone().unwrap_or(Nav {
        width: 820.0,
        ..Default::default()
    })
}

pub fn set_nav(f: impl FnOnce(&mut Nav)) {
    let mut g = NAV.lock().unwrap();
    let mut n = g.clone().unwrap_or(Nav {
        width: 820.0,
        ..Default::default()
    });
    f(&mut n);
    *g = Some(n);
}

pub(crate) fn shelf_of<'a>(st: &'a Value, key: &str) -> Option<&'a Value> {
    st["edit"]["shelves"]
        .as_array()?
        .iter()
        .find(|x| x["key"].as_str() == Some(key))
}

pub(crate) fn label_of(st: &Value, id: &str) -> String {
    if let Some(key) = id.strip_prefix("shelf:") {
        return shelf_of(st, key)
            .map(|x| txt(&x["label"]))
            .unwrap_or_else(|| key.to_string());
    }
    SECTIONS
        .iter()
        .find(|(k, _)| *k == id)
        .map(|(_, key)| tr(key).to_string())
        .unwrap_or_else(|| id.to_string())
}

pub(crate) fn count(node: &Value) -> usize {
    node["cheats"].as_array().map(|a| a.len()).unwrap_or(0)
        + node["kids"]
            .as_array()
            .map(|k| k.iter().map(count).sum())
            .unwrap_or(0)
}

type Groups = Vec<(String, String, Vec<String>)>;

pub(crate) fn groups(st: &Value) -> Groups {
    let mut remaining: Vec<String> = SECTIONS.iter().map(|(k, _)| k.to_string()).collect();
    for sh in st["edit"]["shelves"]
        .as_array()
        .cloned()
        .unwrap_or_default()
    {
        remaining.push(format!("shelf:{}", txt(&sh["key"])));
    }
    let mut out = Vec::new();
    for g in st["edit"]["shelf_groups"]
        .as_array()
        .cloned()
        .unwrap_or_default()
    {
        let ids: Vec<String> = g["ids"]
            .as_array()
            .cloned()
            .unwrap_or_default()
            .iter()
            .map(txt)
            .filter(|id| {
                let pos = remaining.iter().position(|r| r == id);
                pos.map(|p| remaining.remove(p)).is_some()
            })
            .collect();
        if !ids.is_empty() {
            out.push((txt(&g["id"]), txt(&g["label"]), ids));
        }
    }
    remaining.retain(|r| r != "shelf:debug2");
    let grouped: Vec<String> = out
        .iter()
        .flat_map(|g: &(String, String, Vec<String>)| g.2.clone())
        .collect();
    remaining.retain(|r| {
        !r.strip_prefix("shelf:")
            .is_some_and(|k| grouped.iter().any(|g| g == k))
    });
    if let Some(i) = remaining.iter().position(|r| r == "shelf:plot")
        && let Some(g) = out.iter_mut().find(|g| g.0 == "sys_arc")
    {
        g.2.push(remaining.remove(i));
    }
    if let Some(i) = remaining.iter().position(|r| r == "life")
        && let Some(g) = out.iter_mut().find(|g| g.0 == "sys_life")
    {
        let at =
            g.2.iter()
                .position(|x| x == "habits")
                .map_or(g.2.len(), |p| p + 1);
        g.2.insert(at, remaining.remove(i));
    }
    if !remaining.is_empty() {
        out.push(("other".into(), tr("gm_master_other").into(), remaining));
    }
    out
}

pub(crate) fn section_count(st: &Value, id: &str) -> usize {
    id.strip_prefix("shelf:")
        .and_then(|k| shelf_of(st, k))
        .or_else(|| shelf_of(st, id))
        .map(count)
        .unwrap_or(0)
}

pub fn go_section(st: &Value, id: &str) {
    let g = groups(st)
        .into_iter()
        .find(|g| g.2.iter().any(|x| x == id))
        .map(|g| g.0)
        .unwrap_or_default();
    set_nav(|n| {
        n.group = g;
        n.section = id.to_string();
        n.query.clear();
    });
}

pub(crate) fn effective(st: &Value) -> (Groups, Nav, Vec<String>) {
    let gs = groups(st);
    let mut n = nav();
    if !gs.iter().any(|(id, _, _)| *id == n.group) {
        n.group = gs.first().map(|g| g.0.clone()).unwrap_or_default();
    }
    let ids = gs
        .iter()
        .find(|g| g.0 == n.group)
        .map(|g| g.2.clone())
        .unwrap_or_default();
    if !ids.contains(&n.section) {
        n.section = ids.first().cloned().unwrap_or_default();
    }
    (gs, n, ids)
}

pub(crate) fn est(label: &str) -> f32 {
    label
        .chars()
        .map(|c| {
            if (c as u32) > 0x2000 && !c.is_alphanumeric() {
                17.0
            } else {
                7.4
            }
        })
        .sum::<f32>()
        + 24.0
}

pub(crate) fn pack(out: &mut Vec<SheetRow>, list: Vec<SheetTile>, depth: i32, width: f32) {
    let room = (width - depth as f32 * 18.0).max(240.0);
    let mut cur: Vec<SheetTile> = Vec::new();
    let mut used = 0.0;
    for t in list {
        let w = est(&t.title) + 6.0;
        if w > room {
            if !cur.is_empty() {
                let mut r = tiles("btnrow", std::mem::take(&mut cur));
                r.depth = depth;
                out.push(r);
                used = 0.0;
            }
            let mut r = tiles("btnwide", vec![t]);
            r.depth = depth;
            out.push(r);
            continue;
        }
        if !cur.is_empty() && used + w > room {
            let mut r = tiles("btnrow", std::mem::take(&mut cur));
            r.depth = depth;
            out.push(r);
            used = 0.0;
        }
        used += w;
        cur.push(t);
    }
    if !cur.is_empty() {
        let mut r = tiles("btnrow", cur);
        r.depth = depth;
        out.push(r);
    }
}

pub fn section(st: &Value, id: &str) -> Vec<SheetRow> {
    let hero = &st["hero"];
    let e = &st["edit"];
    let mut out = Vec::new();
    match id {
        "needs" => {
            let needs: HashMap<String, (String, f64)> = hero["needs"]
                .as_array()
                .cloned()
                .unwrap_or_default()
                .iter()
                .map(|n| {
                    let label = n["label"]
                        .as_str()
                        .or_else(|| n["name"].as_str())
                        .unwrap_or_default();
                    (
                        txt(&n["name"]),
                        (label.to_string(), n["value"].as_f64().unwrap_or(0.0)),
                    )
                })
                .collect();
            for n in e["need_names"].as_array().cloned().unwrap_or_default() {
                let name = txt(&n);
                let (label, value) = needs
                    .get(&name)
                    .map(|(key, n)| (key, *n))
                    .unwrap_or((&name, 0.0));
                out.push(slider(label, value, 0.0, 100.0, "need", &name));
            }
            pack(
                &mut out,
                vec![
                    edit_btn(
                        tr("gm_master_feed"),
                        r#"{"op":"need","name":"голод","value":0}"#,
                    ),
                    edit_btn(
                        tr("gm_master_drink"),
                        r#"{"op":"need","name":"жажда","value":0}"#,
                    ),
                    edit_btn(
                        tr("gm_master_toilet"),
                        r#"{"op":"need","name":"туалет","value":0}"#,
                    ),
                    edit_btn(
                        tr("gm_master_wash"),
                        r#"{"op":"need","name":"гигиена","value":100}"#,
                    ),
                    edit_btn(
                        tr("gm_master_energy"),
                        r#"{"op":"need","name":"усталость","value":0}"#,
                    ),
                    edit_btn(
                        tr("gm_master_calm"),
                        r#"{"op":"need","name":"стресс","value":0}"#,
                    ),
                    edit_btn(
                        tr("gm_master_pain"),
                        r#"{"op":"need","name":"боль","value":0}"#,
                    ),
                ],
                0,
                SECTION_W.with(|w| *w.borrow()),
            );
        }
        "vitals" => {
            out.push(slider(
                tr("gm_hero_health"),
                hero["hp"].as_f64().unwrap_or(0.0),
                0.0,
                hero["hp_max"].as_f64().unwrap_or(10.0).max(1.0),
                "hp",
                "",
            ));
            if e["mana_max"].as_f64().unwrap_or(0.0) > 0.0 {
                out.push(slider(
                    tr("gm_master_mana"),
                    e["mana"].as_f64().unwrap_or(0.0),
                    0.0,
                    e["mana_max"].as_f64().unwrap_or(1.0),
                    "mana",
                    "",
                ));
            }
            if st["economy"]["mode"] != "barter" {
                out.push(kv(tr("gm_master_money"), txt(&e["money"])));
                out.push(input(
                    tr("gm_master_amount"),
                    tr("gm_master_set"),
                    "money",
                    "value",
                ));
                btn_rows(
                    &mut out,
                    vec![
                        edit_btn("+1 000", r#"{"op":"money","delta":1000}"#),
                        edit_btn("+10 000", r#"{"op":"money","delta":10000}"#),
                        edit_btn("+100 000", r#"{"op":"money","delta":100000}"#),
                        edit_btn("−1 000", r#"{"op":"money","delta":-1000}"#),
                    ],
                    4,
                );
            }
        }
        "scales" => {
            for (k, v) in hero["scales"].as_object().cloned().unwrap_or_default() {
                out.push(slider(
                    &k,
                    v.as_f64().unwrap_or(0.0),
                    0.0,
                    100.0,
                    "scale",
                    &k,
                ));
            }
            out.push(input(tr("gm_master_new_scale"), "＋", "scale_new", "name"));
        }
        "skills" => {
            for (k, v) in hero["skills"].as_object().cloned().unwrap_or_default() {
                out.push(slider(
                    &k,
                    v.as_f64().unwrap_or(0.0),
                    0.0,
                    100.0,
                    "skill",
                    &k,
                ));
            }
            out.push(input(tr("gm_master_new_skill"), "＋", "skill_new", "name"));
        }
        "time" => {
            out.push(sub(fill("gm_master_now", &[&txt(&st["time"])])));
            btn_rows(
                &mut out,
                vec![
                    edit_btn(
                        tr("gm_master_minutes"),
                        r#"{"op":"time","value":"+30 мин"}"#,
                    ),
                    edit_btn(tr("gm_master_hour"), r#"{"op":"time","value":"+1 ч"}"#),
                    edit_btn(tr("gm_master_hours"), r#"{"op":"time","value":"+8 ч"}"#),
                    edit_btn(tr("gm_master_day"), r#"{"op":"time","value":"+1 день"}"#),
                    edit_btn(tr("gm_master_week"), r#"{"op":"time","value":"+1 неделя"}"#),
                    edit_btn(tr("gm_master_earlier"), r#"{"op":"time","back":60}"#),
                ],
                6,
            );
            out.push(input(
                tr("gm_master_date"),
                tr("gm_master_set"),
                "time",
                "value",
            ));
        }
        "place" => {
            let known: Vec<String> = st["place"]["known"]
                .as_array()
                .map(|a| a.iter().map(txt).collect())
                .unwrap_or_default();
            pack(
                &mut out,
                known
                    .iter()
                    .map(|n| {
                        tile(
                            "",
                            n,
                            "",
                            "edit",
                            json!({ "op": "place", "name": n }).to_string(),
                            false,
                        )
                    })
                    .collect(),
                0,
                nav().width,
            );
            out.push(input(
                tr("gm_master_destination"),
                tr("gm_master_go"),
                "place",
                "name",
            ));
        }
        "people" => return crate::master_forms::people(st),
        other => {
            if let Some(rows) = crate::master_forms::form(st, other) {
                return rows;
            }
            out.push(sub(fill("gm_master_no_section", &[&label_of(st, other)])));
        }
    }
    out
}

#[cfg(test)]
mod barter_tests {
    use slint::Model;
    use super::*;

    #[test]
    fn barter_vitals_keep_health_but_hide_cash_edits() {
        let plain = json!({"hero":{"hp":8,"hp_max":12},"edit":{"money":"0"}});
        let mut barter = plain.clone();
        barter["economy"] = json!({"mode":"barter"});
        let rows = section(&barter, "vitals");
        assert_eq!(rows.len(), 1);
        assert!(section(&plain, "vitals").len() > rows.len());
    }

    #[test]
    fn barter_card_keeps_the_selected_hero_and_offer_tag() {
        let state = json!({"revision":12, "choice_card":{"вопрос":"Exchange","герой":"Iris",
            "tag":"exchange-12","kind":"barter","варианты":[
                {"label":"Stone → Water","available":false},
                {"label":"Leaf → Twig","available":true}
            ]}});
        let rows = crate::game_extra::cards(&state, &json!({}));
        let actions: Vec<_> = rows.iter().flat_map(|r| r.tiles.iter())
            .filter(|t| t.arg.contains("choice_card")).collect();
        assert_eq!(actions.len(), 1);
        let choice = &actions[0];
        let request: Value = serde_json::from_str(&choice.arg).unwrap();
        assert_eq!(request["hero"], "Iris");
        assert_eq!(request["tag"], "exchange-12");
        assert_eq!(request["index"], 1);
    }
}
