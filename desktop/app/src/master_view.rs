use serde_json::{Value, json};

use crate::game_sheet::{row, sub, tile, txt};
use crate::labels::{fill, t as tr};
use crate::master::{SECTION_W, count, effective, label_of, nav, pack, section, shelf_of};
use crate::{MasterCard, MasterNav, SheetRow, SheetTile, model, s};

pub struct View {
    pub nav: Vec<MasterNav>,
    pub crumb: String,
    pub hint: String,
    pub left: Vec<MasterCard>,
    pub right: Vec<MasterCard>,
}

fn card(title: impl AsRef<str>, note: impl AsRef<str>, rows: Vec<SheetRow>) -> MasterCard {
    MasterCard {
        title: s(title),
        note: s(note),
        rows: model(rows),
    }
}

fn height(r: &SheetRow) -> f32 {
    match r.kind.as_str() {
        "btnrow" | "tilerow" => 40.0,
        "entry" => 64.0 + r.text.len() as f32 / 6.0,
        "textarea" => r.max.max(60.0) + 40.0,
        "pre" => 180.0,
        "slider" => 38.0,
        "field" | "input" => 42.0,
        "h2" => 34.0,
        "sub" => 22.0 + r.label.len() as f32 / 30.0,
        "step" => 24.0,
        _ => 32.0,
    }
}

fn card_height(c: &(String, String, Vec<SheetRow>)) -> f32 {
    60.0 + c.2.iter().map(height).sum::<f32>()
}

fn layout(width: f32) -> (bool, f32) {
    let two = width >= 900.0;
    let col = if two { (width - 18.0) / 2.0 } else { width };
    (two, col - 40.0)
}

fn heading(label: impl AsRef<str>, n: usize) -> SheetRow {
    row(
        "h2",
        label,
        if n > 0 { n.to_string() } else { String::new() },
        0.0,
        "",
        "",
    )
}

fn node_rows(out: &mut Vec<SheetRow>, node: &Value, w: f32) {
    if let Some(st) = node["status"].as_str().filter(|x| !x.is_empty()) {
        out.push(sub(st));
    }
    let mut buttons: Vec<SheetTile> = Vec::new();
    for c in node["cheats"].as_array().cloned().unwrap_or_default() {
        let key = txt(&c["key"]);
        if key.is_empty() {
            continue;
        }
        let label = txt(&c["label"]);
        if key.ends_with(':') {
            let hint = c["hint"]
                .as_str()
                .map(str::to_string)
                .unwrap_or_else(|| fill("gm_master_value", &[&label]));
            out.push(row("input", hint, label, 0.0, "cheatval", &key));
        } else {
            let mut t = tile("", &label, "", "cheat", &key, false);
            t.about = s(txt(&c["about"]));
            buttons.push(t);
        }
    }
    pack_grouped(out, buttons, w);
}

fn pack_grouped(out: &mut Vec<SheetRow>, buttons: Vec<SheetTile>, w: f32) {
    let prefix = |t: &SheetTile| {
        t.title
            .split_once(": ")
            .map(|(p, _)| p.to_string())
            .unwrap_or_default()
    };
    let mut runs: Vec<(String, Vec<SheetTile>)> = Vec::new();
    for b in buttons {
        let p = prefix(&b);
        match runs.last_mut() {
            Some((rp, v)) if !p.is_empty() && *rp == p => v.push(b),
            _ => runs.push((p, vec![b])),
        }
    }
    let mut merged: Vec<(String, Vec<SheetTile>)> = Vec::new();
    for (p, v) in runs {
        let p = if v.len() >= 3 { p } else { String::new() };
        match merged.last_mut() {
            Some((mp, mv)) if p.is_empty() && mp.is_empty() => mv.extend(v),
            _ => merged.push((p, v)),
        }
    }
    let grouped = merged.iter().any(|(p, _)| !p.is_empty());
    for (p, mut v) in merged {
        if grouped {
            let label = if p.is_empty() {
                tr("gm_master_actions").to_string()
            } else {
                p.trim_start_matches(|c: char| !c.is_alphanumeric())
                    .to_uppercase()
            };
            out.push(row("step", label, "", 0.0, "", ""));
        }
        if !p.is_empty() {
            for t in &mut v {
                if let Some((_, rest)) = t.title.split_once(": ") {
                    t.title = s(rest);
                }
            }
        }
        pack(out, v, 0, w);
    }
}

fn nested(out: &mut Vec<SheetRow>, node: &Value, w: f32) {
    for kid in node["kids"].as_array().cloned().unwrap_or_default() {
        out.push(heading(txt(&kid["label"]), count(&kid)));
        node_rows(out, &kid, w);
        nested(out, &kid, w);
    }
}

fn shelf_cards(shelf: &Value, w: f32) -> Vec<(String, String, Vec<SheetRow>)> {
    let mut cards = Vec::new();
    let mut top = Vec::new();
    node_rows(&mut top, shelf, w);
    if !top.is_empty() {
        cards.push((tr("gm_master_main").to_string(), String::new(), top));
    }
    for kid in shelf["kids"].as_array().cloned().unwrap_or_default() {
        let mut rows = Vec::new();
        node_rows(&mut rows, &kid, w);
        nested(&mut rows, &kid, w);
        if rows.is_empty() {
            rows.push(sub(tr("gm_master_unavailable")));
        }
        let n = count(&kid);
        cards.push((
            txt(&kid["label"]),
            if n > 0 { n.to_string() } else { String::new() },
            rows,
        ));
    }
    cards
}

fn form_cards(title: &str, rows: Vec<SheetRow>) -> Vec<(String, String, Vec<SheetRow>)> {
    let mut cards: Vec<(String, String, Vec<SheetRow>)> = Vec::new();
    let mut cur = (title.to_string(), String::new(), Vec::new());
    for r in rows {
        if r.kind == "h" {
            if !cur.2.is_empty() {
                cards.push(cur);
            }
            cur = (r.label.to_string(), String::new(), Vec::new());
        } else {
            cur.2.push(r);
        }
    }
    if !cur.2.is_empty() || cards.is_empty() {
        cards.push(cur);
    }
    cards
}

fn search_cards(st: &Value, q: &str, w: f32) -> Vec<(String, String, Vec<SheetRow>)> {
    fn normalize(value: &str) -> String {
        value.to_lowercase().replace('ё', "е")
    }
    let query = normalize(q);
    let words: Vec<_> = query.split_whitespace().collect();
    let mut cards = Vec::new();
    let mut total = 0usize;
    fn walk(node: &Value, trail: Vec<String>, words: &[&str], hits: &mut Vec<(Vec<String>, Vec<Value>)>) {
        let path = normalize(&trail.join(" "));
        let rest: Vec<_> = words.iter().filter(|&&w| !path.contains(w)).copied().collect();
        let here: Vec<Value> = node["cheats"]
            .as_array()
            .cloned()
            .unwrap_or_default()
            .into_iter()
            .filter(|c| {
                let label = normalize(&txt(&c["label"]));
                rest.iter().all(|&w| label.contains(w))
            })
            .collect();
        if !here.is_empty() {
            hits.push((trail.clone(), here));
        }
        for kid in node["kids"].as_array().cloned().unwrap_or_default() {
            let mut t = trail.clone();
            t.push(txt(&kid["label"]));
            walk(&kid, t, &rest, hits);
        }
    }
    let named: Vec<SheetTile> = crate::master::SECTIONS
        .iter()
        .map(|(id, _)| (*id, label_of(st, id)))
        .filter(|(_, label)| {
            let label = normalize(label);
            words.iter().all(|&w| label.contains(w))
        })
        .map(|(id, label)| tile("", label, "", "master_go", id, true))
        .collect();
    if !named.is_empty() {
        let mut rows = Vec::new();
        pack(&mut rows, named, 0, w);
        cards.push((tr("gm_master_sections").to_string(), String::new(), rows));
    }
    let mut hits = Vec::new();
    for sh in st["edit"]["shelves"]
        .as_array()
        .cloned()
        .unwrap_or_default()
    {
        if sh["key"].as_str() == Some("debug2") {
            continue;
        }
        walk(&sh, vec![txt(&sh["label"])], &words, &mut hits);
    }
    for (trail, cheats) in hits {
        if total > 400 {
            cards.push((
                tr("gm_master_more").to_string(),
                String::new(),
                vec![sub(tr("gm_master_narrow"))],
            ));
            break;
        }
        total += cheats.len();
        let mut rows = Vec::new();
        node_rows(&mut rows, &json!({ "cheats": cheats }), w);
        let title = trail.last().cloned().unwrap_or_default();
        let note = if trail.len() > 1 {
            trail[..trail.len() - 1].join(" › ")
        } else {
            String::new()
        };
        cards.push((title, note, rows));
    }
    if cards.is_empty() {
        cards.push((
            tr("gm_master_none").to_string(),
            String::new(),
            vec![sub(tr("gm_master_try"))],
        ));
    }
    cards
}

fn balance(
    cards: Vec<(String, String, Vec<SheetRow>)>,
    two: bool,
) -> (Vec<MasterCard>, Vec<MasterCard>) {
    if !two {
        return (
            cards.into_iter().map(|(t, n, r)| card(t, n, r)).collect(),
            Vec::new(),
        );
    }
    let (mut a, mut b) = (Vec::new(), Vec::new());
    let (mut ha, mut hb) = (0.0f32, 0.0f32);
    for c in cards {
        let h = card_height(&c);
        if ha <= hb {
            ha += h;
            a.push(card(c.0, c.1, c.2));
        } else {
            hb += h;
            b.push(card(c.0, c.1, c.2));
        }
    }
    (a, b)
}

fn crumb(group: &str, section: &str) -> String {
    if group.trim() == section.trim() {
        section.to_string()
    } else {
        format!("{group}  ›  {section}")
    }
}

pub fn view(st: &Value) -> View {
    let (gs, n, _ids) = effective(st);
    let (two, w) = layout(nav().width);
    let mut tree = Vec::new();
    for (gid, glabel, ids) in &gs {
        let open = *gid == n.group && n.query.trim().chars().count() < 2;
        let total: usize = ids
            .iter()
            .map(|i| crate::master::section_count(st, i))
            .sum();
        tree.push(MasterNav {
            kind: s("group"),
            id: s(gid),
            label: s(glabel),
            count: s(if total > 0 {
                total.to_string()
            } else {
                ids.len().to_string()
            }),
            on: *gid == n.group,
            open,
        });
        if open {
            for id in ids {
                let c = crate::master::section_count(st, id);
                tree.push(MasterNav {
                    kind: s("section"),
                    id: s(id),
                    label: s(label_of(st, id)),
                    count: s(if c > 0 { c.to_string() } else { String::new() }),
                    on: *id == n.section,
                    open: false,
                });
            }
        }
    }
    let glabel = gs
        .iter()
        .find(|g| g.0 == n.group)
        .map(|g| g.1.clone())
        .unwrap_or_default();
    if st["hero"].is_null() {
        let (left, right) = balance(
            vec![(
                tr("gm_master_no_hero").into(),
                String::new(),
                vec![sub(tr("gm_hero_empty"))],
            )],
            false,
        );
        return View {
            nav: tree,
            crumb: tr("gm_master_title").into(),
            hint: String::new(),
            left,
            right,
        };
    }
    let q = n.query.trim().to_string();
    let (crumb, hint, cards) = if q.chars().count() >= 2 {
        (
            fill("gm_master_query", &[&q]),
            tr("gm_master_everywhere").to_string(),
            search_cards(st, &q, w),
        )
    } else if let Some(key) = n.section.strip_prefix("shelf:") {
        let cards = match shelf_of(st, key) {
            Some(shelf) => {
                let c = shelf_cards(shelf, w);
                if c.is_empty() {
                    vec![(
                        tr("gm_master_empty").into(),
                        String::new(),
                        vec![sub(tr("gm_master_unavailable"))],
                    )]
                } else {
                    c
                }
            }
            None => vec![(
                tr("gm_master_missing").into(),
                String::new(),
                vec![sub(tr("gm_master_absent"))],
            )],
        };
        let n_all = shelf_of(st, key).map(count).unwrap_or(0);
        (
            crumb(&glabel, &label_of(st, &n.section)),
            fill("gm_master_count", &[&n_all.to_string()]),
            cards,
        )
    } else {
        SECTION_W.with(|x| *x.borrow_mut() = w);
        let rows = section(st, &n.section);
        let mut cards = form_cards(&label_of(st, &n.section), rows);
        if let Some(shelf) = shelf_of(st, &n.section) {
            let zoo = n.section == "zoo";
            cards.extend(shelf_cards(shelf, w).into_iter().filter(|c| {
                !(zoo
                    && (c.0.contains("Добавить")
                        || c.2.iter().all(|r| r.kind == "sub" || r.kind == "note")))
            }));
        }
        (
            crumb(&glabel, &label_of(st, &n.section)),
            tr("gm_master_instant").to_string(),
            cards,
        )
    };
    let (left, right) = balance(cards, two);
    View {
        nav: tree,
        crumb,
        hint,
        left,
        right,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use slint::Model;
    fn crew_actions(st: &Value) -> Vec<Value> {
        let mut commands = Vec::new();
        for r in section(st, "crew") {
            assert!(!r.label.contains("gm_crew_"));
            if r.action == "actjson" {
                commands.push(serde_json::from_str::<Value>(&r.arg).unwrap());
            }
            for button in r.tiles.iter() {
                assert!(!button.title.contains("gm_crew_"));
                if button.action == "actjson" {
                    commands.push(serde_json::from_str::<Value>(&button.arg).unwrap());
                }
            }
        }
        commands
    }

    #[test]
    fn crew_editor_uses_living_members_and_only_the_current_hero() {
        let mut st = json!({
            "mode":"open","party":"dawn","revision":11,"combat":false,
            "hero":{"name":"Iris"},"heroes":[{"name":"Iris","hp":12},{"name":"Jo","hp":8},{"name":"Lee","hp":0}],
            "enemies":{"Gate guard":{"hp":20},"Old guard":{"hp":0}}
        });
        let cmd = crew_actions(&st);
        assert!(cmd.iter().any(|a| a["action"]=="combat_start" && a["order"]==json!(["Iris","Jo","Gate guard"])));
        for op in ["hero_add","enemy_add"] {
            assert!(cmd.iter().any(|a| a["action"]==op));
        }
        st["combat"]=json!(true);
        st["acting_hero"]=json!("Jo");
        st["whose_turn"]=json!("Jo");
        st["turn_order"]=json!(["Iris","Jo","Gate guard"]);
        st["initiative"]=json!(["Jo","Gate guard","Iris"]);
        st["actions"]=json!([]);
        assert!(crew_actions(&st).is_empty());
        assert!(section(&st,"crew").iter().any(|r| r.tiles.iter().any(|t| t.action=="hero" && t.arg=="Jo")));
        st["hero"]["name"]=json!("Jo");
        st["actions"] = json!(["attack","retreat","cast"]);
        st["fight"] = json!([
            {"text":"attack Gate guard","label":"⚔ Gate guard · 20 HP"},
            {"text":"retreat","label":"Retreat"},
            {"text":"cast Frost|Gate guard","label":"✦ Frost → Gate guard · 1 MP"}
        ]);
        let cmd = crew_actions(&st);
        for action in ["attack Gate guard","cast Frost|Gate guard","turn_pass","combat_stop","retreat"] {
            assert!(cmd.iter().any(|a| a["action"]==action && a["hero"]=="Jo"), "{action}");
        }
        assert!(!cmd.iter().any(|a| a["action"]=="attack Old guard"));
        st["whose_turn"]=json!("Gate guard");
        st["actions"] = json!(["counter"]);
        st["fight"] = json!([{"text":"counter","label":"Enemy turn"}]);
        let cmd = crew_actions(&st);
        assert!(cmd.iter().any(|a| a["action"]=="counter"));
        assert!(!cmd.iter().any(|a| a["action"]=="attack Gate guard"));
        st["ended"]=json!("Over");
        assert!(crew_actions(&st).is_empty());
    }

    #[test]
    fn master_editor_translates_fixed_labels_but_preserves_wire_values() {
        let st = json!({"hero":{"name":"Jo Lane","body":{"пол":"женщина","покров":"Fur","Scar":"Arm"},"backstory":"From Port"},
            "edit":{"sexes":["женщина","мужчина"],"identity":{"value":"мужчина","body":"женщина"},
                "npcs":[{"name":"Kai","identity_knows":true,"identity_call":"мужчина"}],
                "beauty":{"slots":[{"key":"губы","label":"губы","options":["роза"],"value":"роза","perm":true}],
                    "looks":[{"label":"дневной","key":"дневной"}],
                    "nails":[{"key":"форма","label":"форма","options":["овал"],"value":"овал"}]}}});
        let mut commands = Vec::new();
        for id in ["body","identity","look","beauty"] {
            let rows = section(&st, id);
            assert!(!rows.is_empty());
            for row in rows {
                let mut labels = vec![row.label.clone(), row.value.clone(), row.text.clone()];
                if row.action == "editjson" {
                    commands.push(serde_json::from_str::<Value>(&row.arg).unwrap());
                }
                for t in row.tiles.iter() {
                    labels.push(t.title.clone());
                    if t.action == "edit" {
                        commands.push(serde_json::from_str::<Value>(&t.arg).unwrap());
                    }
                }
                for label in labels {
                    assert!(!label.contains("gm_master_"), "{id} {label}");
                    if std::env::var("ELY_LOCALE").as_deref() != Ok("ru") {
                        assert!(!label.chars().any(|c| ('А'..='я').contains(&c)), "{id} {label}");
                    }
                }
            }
        }
        for command in [json!({"op":"body","key":"покров","value":"$v"}),
            json!({"op":"body","key":"Scar","value":"$v"}),
            json!({"op":"identity","value":"мужчина"}),
            json!({"op":"makeup","slot":"губы","value":"роза"}),
            json!({"op":"nails","field":"форма","value":"овал"}),
            json!({"op":"text","field":"backstory","value":"$v"})] {
            assert!(commands.contains(&command), "{command}");
        }
    }

    #[test]
    fn master_editor_story_keeps_closed_quests_read_only_and_older_clues_accessible() {
        let clues = (0..10).map(|n| json!({"название":format!("Lead {n}"),"статус":"непроверена"})).collect::<Vec<_>>();
        let st = json!({"hero":{"name":"Jo"}, "edit":{}, "clues":clues, "clue_links":[["Lead 0","Lead 9"]],
            "quests":[{"название":"Port","статус":"активно","описание":"Repair","этапы":[{"текст":"Find","статус":"текущий","поручено":"Kai"}]},
                      {"название":"Port gate","статус":"завершено","этапы":[]}]});
        let rows = section(&st, "story");
        let mut values = Vec::new();
        for row in &rows {
            let mut labels = vec![row.label.clone(),row.value.clone(),row.text.clone()];
            if row.action == "editjson" {
                let mut arg: Value = serde_json::from_str(&row.arg).unwrap();
                crate::sections::fill(&mut arg, "Tide");
                values.push(txt(&arg["value"]));
            }
            for t in row.tiles.iter() {
                labels.push(t.title.clone());
                if t.action == "edit" {
                    values.push(txt(&serde_json::from_str::<Value>(&t.arg).unwrap()["value"]));
                }
            }
            if std::env::var("ELY_LOCALE").as_deref() != Ok("ru") {
                for label in labels {
                    assert!(!label.chars().any(|c| ('А'..='я').contains(&c)), "{label}");
                }
            }
        }
        for val in ["+ Lead 0","! Lead 9","поручить Port | Tide","этап Port | Tide","шаг Port"] {
            assert!(values.iter().any(|x| x == val), "{val}");
        }
        assert!(!values.iter().any(|v| v.contains("Port gate")));
        assert!(rows.iter().any(|r| r.label.contains("Port gate")));
        assert!(rows.iter().any(|r| r.label.contains("Lead 0 ↔ Lead 9")));
    }


    #[test]
    fn master_contact_fields_use_campaign_labels_and_keep_their_keys() {
        let st = json!({"hero":{"name":"Jo"},"edit":{
            "field_labels":{"инвентарь":"Belongings test","заблуждение":"Belief test","доверие":"Trust test","место":"Location test"},
            "npcs":[{"name":"Kai","card":{"инвентарь":"Ticket, Pin","заблуждение":"Fog"},"axes":{"доверие":45},"place":"Port"}]
        }});
        let rows = section(&st, "people");
        for (caption, key, current) in [("Belongings test","инвентарь","Ticket, Pin"),("Belief test","заблуждение","Fog"),("Location test","место","Port"),("Trust test","доверие","")] {
            let r = rows.iter().find(|r| r.label.contains(caption)).expect("translated contact field");
            assert_eq!(r.text, current);
            let op: Value = serde_json::from_str(&r.arg).unwrap();
            assert_eq!(op["name"], "Kai");
            assert_eq!(op["field"], key);
            if key == "доверие" {
                assert_eq!(r.num, 45.);
                assert_eq!(op["value"], "$n");
            }
        }
    }

    #[test]
    fn master_life_can_cancel_an_alarm_and_languages_round_trip() {
        let st = json!({"hero":{"name":"Jo"},"party_life":{"alarm":"07:15"},
            "edit":{"langs":{"near":[{"name":"Kai","langs":["A","B"]}]}}});
        let rows = section(&st, "langs");
        let f = rows.iter().find(|r| r.kind == "field").unwrap();
        assert_eq!(f.text, "A, B");
        assert!(!f.label.contains("✓"));
        let life = section(&st, "life");
        assert!(life.iter().flat_map(|r| r.tiles.iter()).any(|t|
            t.action == "actjson" && serde_json::from_str::<Value>(&t.arg).unwrap() == json!({"action":"alarm","value":"off"})
        ));
    }

    #[test]
    fn master_nested_forms_keep_commands_independent_of_display_language() {
        let st = json!({"hero":{"name":"Jo"},"edit":{
            "npcs":[{"name":"Kai"}],"romance_statuses":["дружба","брак"],
            "body_art":{"marks":[{"part":"уши","value":"Gold"}]},
            "langs":{"near":[{"name":"Kai","langs":["A","B"]}]}
        },"party_life":{"jobs":[{"name":"Cook"}],"triggers":[{"id":3,"text":"Meet"}],
            "dirty":["Coat"],"stash":["Boots"],"alarm":"07:15","debt":20}});
        let mut controls = Vec::new();
        for id in ["life","things","fixes","people","langs","love","body_art"] {
            let rows = section(&st, id);
            assert!(!rows.is_empty());
            for r in &rows {
                let mut visible = vec![r.label.clone(), r.value.clone()];
                for t in r.tiles.iter() {
                    visible.push(t.title.clone());
                    if t.action == "edit" || t.action == "actjson" {
                        controls.push(serde_json::from_str::<Value>(&t.arg).unwrap());
                    }
                }
                for v in visible {
                    assert!(!v.starts_with("gm_"), "{id} {v}");
                    if std::env::var("ELY_LOCALE").as_deref() != Ok("ru") {
                        assert!(!v.chars().any(|c| ('А'..='я').contains(&c)), "{id} {v}");
                    }
                }
            }
        }
        for op in [json!({"action":"fix","code":"heal"}),json!({"action":"job_shift","value":"Cook"}),
                   json!({"op":"romance","name":"Kai","status":"брак"})] {
            assert!(controls.contains(&op), "{op}");
        }
    }

    #[test]
    fn master_routines_keep_confirmations_with_the_selected_actor_and_revision() {
        let mut st = json!({
            "party":"bay", "revision":5, "hero":{"name":"Jo"},
            "edit":{"habit_slots":2,
              "habit_templates":[
                {"key":"breakfast","when":"Morning","what":"Breakfast"},
                {"key":"shower","when":"Evening","what":"Shower"}],
              "habit_learning":{"title":"Practice","help":"Details","reset":"Clear",
                  "confirm":"Yes, clear","rows":["Morning · Tea · 1/3"]}}
        });
        let buttons = |s: &Value| {
            section(s, "habits")
                .iter()
                .flat_map(|row| row.tiles.iter())
                .collect::<Vec<_>>()
        };
        let edits = |s: &Value| {
            buttons(s)
                .iter()
                .filter(|b| b.action == "edit")
                .map(|b| serde_json::from_str::<Value>(&b.arg).unwrap())
                .collect::<Vec<_>>()
        };
        let pick = |s: &Value, label: &str| {
            let btn = buttons(s)
                .into_iter()
                .find(|b| b.title.contains(label) && b.action == "pick")
                .unwrap();
            let (key, value) = btn.arg.split_once('|').unwrap();
            crate::master_forms::set_pick(key, value);
        };
        let all = json!({"op":"habit_template","template":"all"});
        let reset = json!({"op":"habit_reset"});
        assert!(
            section(&st, "habits")
                .iter()
                .any(|r| r.label.contains("Tea · 1/3"))
        );
        assert!(edits(&st).contains(&json!({"op":"habit_template","template":"breakfast"})));
        assert!(!edits(&st).contains(&all));
        assert!(!edits(&st).contains(&reset));
        pick(&st, "Clear");
        assert!(edits(&st).contains(&reset));
        for other in [
            json!({"party":"B"}),
            json!({"revision":6}),
            json!({"hero":{"name":"Sam"}}),
        ] {
            let mut changed = st.clone();
            changed
                .as_object_mut()
                .unwrap()
                .extend(other.as_object().unwrap().clone());
            assert!(!edits(&changed).contains(&reset));
        }
        pick(&st, tr("cancel"));
        assert!(!edits(&st).contains(&reset));
        pick(&st, tr("gm_master_habit_all"));
        assert!(edits(&st).contains(&all));
        st["edit"]["habit_slots"] = json!(1);
        assert!(!edits(&st).contains(&all));
        st["edit"]["habit_slots"] = json!(0);
        st["edit"]["habit_templates"] = json!([]);
        pick(&st, "Clear");
        assert!(edits(&st).contains(&reset));
        st["combat"] = json!(true);
        assert!(edits(&st).is_empty());
        st["combat"] = json!(false);
        st["ended"] = json!(true);
        assert!(edits(&st).is_empty());
    }

    #[test]
    fn master_offers_the_first_feature_and_renders_transformation_options() {
        let st = json!({"edit":{"race":"human","race_info":{
            "entries":[],"all_entries":["крылья"],"sign_labels":{"крылья":"Wings"},
            "fields":[{"name":"голос","label":"Voice","own":true,"value":"Quiet"}],
            "targets":[{"key":"elf","label":"Elf","group":"People"}]
        }}});
        let rows = section(&st, "race");
        assert!(rows.iter().any(|r| r.label == "Voice" && r.text == "Quiet"));
        assert!(
            rows.iter()
                .any(|r| r.tiles.iter().any(|b| b.title.contains("Wings")
                    && serde_json::from_str::<Value>(&b.arg).unwrap()["value"] == "крылья"))
        );
        assert!(
            rows.iter()
                .any(|r| r.tiles.iter().any(|b| b.title.contains("Elf")
                    && serde_json::from_str::<Value>(&b.arg).unwrap()["op"] == "racetf"))
        );
    }

    #[test]
    fn master_search_combines_breadcrumb_and_action_without_sibling_matches() {
        let state = json!({"edit":{"shelves":[
            {"key":"bank","label":"Банк","kids":[
                {"label":"Счёт","cheats":[{"key":"bank.deposit","label":"Внести деньги"}]},
                {"label":"Касса","cheats":[{"key":"bank.checkout","label":"Внести деньги"}]}
            ]},
            {"key":"debug2","label":"Счёт","cheats":[{"key":"debug.read","label":"Внести деньги"}]}
        ]}});
        let hits = search_cards(&state, "  ВНЕСТИ   счет  ", 420.);
        assert_eq!(hits.len(), 1);
        assert_eq!(hits[0].0, "Счёт");
        assert_eq!(hits[0].1, "Банк");
    }

    #[test]
    fn master_sections_search_and_habits_use_visible_language() {
        let st = json!({"hero": {"name":"Kai"}, "edit":{
            "habit_triggers":[{"value":"перед сном","label":"Before sleep"}],
            "habits":[
            {"when":"перед сном","when_label":"Before sleep","what":"Lock door","on":true,"index":0}
        ]}});
        let lang = std::env::var("ELY_LOCALE").unwrap_or_default();
        let (title, needle, new_habit, disable) = match lang.as_str() {
            "ru" => ("Люди", "ЛЮДИ", "Новая привычка", "Выключить"),
            "ja" => ("人物", "人物", "新しい習慣", "無効にする"),
            "zh" => ("人物", "人物", "新习惯", "停用"),
            _ => ("People", "PEOPLE", "New habit", "Disable"),
        };
        assert!(label_of(&st, "people").contains(title));
        let found = search_cards(&st, needle, 650.);
        assert!(found.iter().flat_map(|c| &c.2).any(|r| {
            r.tiles
                .iter()
                .any(|t| t.action == "master_go" && t.arg == "people" && t.title.contains(title))
        }));
        let rows = section(&st, "habits");
        assert!(rows.iter().any(|r| r.label == new_habit));
        assert!(rows.iter().any(|r| r.action == "editjson"
            && r.label.contains("Before sleep")
            && serde_json::from_str::<Value>(&r.arg).unwrap()["when"] == "перед сном"));
        assert!(rows.iter().any(|r| {
            r.tiles
                .iter()
                .any(|t| t.title == "Before sleep" && t.arg == "habit_when|перед сном")
        }));
        assert!(
            rows.iter()
                .any(|r| r.label.contains("Before sleep") && r.label.contains("Lock door"))
        );
        assert!(
            rows.iter()
                .any(|r| r.tiles.iter().any(|t| t.title == disable
                    && serde_json::from_str::<Value>(&t.arg).unwrap()["op"] == "habit"))
        );
    }
}
