use super::*;

pub(crate) fn member_fields(body: &mut Value, text: &str) -> bool {
    let fields: &[&str] = match body["action"].as_str() {
        Some("hero_add") => &[
            "name",
            "role",
            "hp",
            "player",
            "strong",
            "weak",
            "backstory",
        ],
        Some("enemy_add") => &["name", "hp", "defence", "damage"],
        _ => return true,
    };
    for (index, value) in text.split(['|', '｜']).map(str::trim).enumerate() {
        let Some(key) = fields.get(index) else {
            return false;
        };
        if value.is_empty() {
            if index == 0 {
                return false;
            }
        } else {
            body[*key] = json!(value);
        }
    }
    true
}

#[derive(Clone, serde::Serialize, serde::Deserialize)]
struct Draft {
    scope: Value,
    seats: Vec<(String, bool)>,
}

impl Draft {
    fn load(st: &Value, names: &[String], saved: &str) -> Self {
        let scope = json!([st["party"], st["created_at"], st["revision"]]);
        if let Ok(draft) = serde_json::from_str::<Self>(saved)
            && draft.scope == scope
            && draft.seats.len() == names.len()
            && names
                .iter()
                .all(|n| draft.seats.iter().any(|(who, _)| who == n))
        {
            return draft;
        }
        Self {
            scope,
            seats: names.iter().map(|n| (n.clone(), true)).collect(),
        }
    }

    fn button(&self, i: usize, dest: usize, label: &str) -> SheetTile {
        let mut next = self.clone();
        if i == dest {
            next.seats[i].1 = !next.seats[i].1;
        } else {
            next.seats.swap(i, dest);
        }
        chip(label, "crew_order", &json!(next).to_string(), false)
    }
}

fn sheet(st: &Value, name: &str) -> SheetTile {
    tile(
        "",
        fill("gm_crew_focus", &[name]),
        "",
        "hero",
        name,
        st["hero"]["name"] == name,
    )
}

fn battle(st: &Value, out: &mut Vec<SheetRow>) {
    let actor = txt(&st["acting_hero"]);
    out.push(h4(txt(&st["combat_label"])));
    out.push(note(
        arr(&st["initiative"])
            .iter()
            .map(txt)
            .collect::<Vec<_>>()
            .join(" → "),
    ));
    if actor.is_empty() {
        return;
    }
    if st["hero"]["name"] != actor {
        chips(out, vec![sheet(st, &actor)]);
        return;
    }
    let command = |title: &str, action: &str| act(title, json!({"action":action,"hero":actor}));
    let mut buttons = Vec::new();
    for choice in arr(&st["fight"]) {
        buttons.push(command(&txt(&choice["label"]), &txt(&choice["text"])));
    }
    buttons.push(command(tr("gm_crew_pass"), "turn_pass"));
    buttons.push(command(tr("gm_crew_stop"), "combat_stop"));
    chips(out, buttons);
}

pub(super) fn rows(st: &Value) -> Vec<SheetRow> {
    let mut out = Vec::new();
    if st["mode"] != "open"
        || st["awaiting_hero"] == true
        || st["ended"] == true
        || st["ended"].as_str().is_some_and(|v| !v.is_empty())
    {
        return out;
    }
    let mut roster = Vec::new();
    for hero in arr(&st["heroes"]) {
        roster.push((txt(&hero["name"]), hero["hp"].as_i64().unwrap_or(0), true));
    }
    if let Some(enemies) = st["enemies"].as_object() {
        for (name, enemy) in enemies {
            roster.push((name.clone(), enemy["hp"].as_i64().unwrap_or(0), false));
        }
    }
    let fighting = st["combat"] == true;
    if fighting {
        battle(st, &mut out);
    } else {
        out.push(h4(tr("gm_crew_hero")));
        out.push(note(tr("gm_crew_hint")));
        out.push(ask(
            tr("gm_crew_add_hero"),
            "+",
            "actjson",
            json!({"action":"hero_add","name":"$v"}),
        ));
        out.push(h4(tr("gm_crew_enemy")));
        out.push(note(tr("gm_crew_enemy_hint")));
        out.push(ask(
            tr("gm_crew_add_enemy"),
            "+",
            "actjson",
            json!({"action":"enemy_add","name":"$v"}),
        ));
    }
    let names: Vec<_> = roster
        .iter()
        .filter(|(_, hp, _)| *hp > 0)
        .map(|(n, _, _)| n.clone())
        .collect();
    let draft = Draft::load(st, &names, &pick("crew_order", ""));
    let order: Vec<_> = if fighting {
        arr(&st["turn_order"]).iter().map(txt).collect()
    } else {
        draft
            .seats
            .iter()
            .filter(|(_, on)| *on)
            .map(|(n, _)| n.clone())
            .collect()
    };
    if !fighting {
        out.push(h4(tr("gm_crew_order")));
        out.push(note(order.join(" → ")));
        let mut controls = vec![chip(tr("gm_crew_reset"), "crew_order", "", false)];
        if roster
            .iter()
            .any(|(name, _, hero)| *hero && order.contains(name))
        {
            controls.insert(
                0,
                act(
                    tr("gm_crew_start"),
                    json!({"action":"combat_start","order":order}),
                ),
            );
        } else {
            out.push(note(tr("gm_crew_pending")));
        }
        chips(&mut out, controls);
    }
    roster.sort_by_key(|(n, _, _)| {
        draft
            .seats
            .iter()
            .position(|(who, _)| who == n)
            .unwrap_or(usize::MAX)
    });
    for (i, (name, hp, hero)) in roster.iter().enumerate() {
        let role = tr(if *hero {
            "gm_crew_hero"
        } else {
            "gm_crew_enemy"
        });
        out.push(h4(format!("{name} · {role} · {hp} HP")));
        if *hp <= 0 {
            out.push(note(tr("gm_crew_out")));
        } else if fighting {
            out.push(note(tr(if order.contains(name) {
                "gm_crew_in_fight"
            } else {
                "gm_crew_reserve"
            })));
        }
        let mut buttons = Vec::new();
        if !fighting && *hp > 0 {
            if i > 0 {
                buttons.push(draft.button(i, i - 1, "↑"));
            }
            if i + 1 < draft.seats.len() {
                buttons.push(draft.button(i, i + 1, "↓"));
            }
            buttons.push(draft.button(
                i,
                i,
                tr(if draft.seats[i].1 {
                    "gm_crew_skip"
                } else {
                    "gm_crew_return"
                }),
            ));
        }
        if *hero {
            buttons.push(sheet(st, name));
        }
        chips(&mut out, buttons);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn member_input_keeps_defaults_and_unicode() {
        let mut body = json!({"action":"hero_add"});
        assert!(member_fields(&mut body, " リン ｜ ｜ 17 | Jo || | River "));
        assert_eq!(
            body,
            json!({"action":"hero_add","name":"リン","hp":"17","player":"Jo","backstory":"River"})
        );
        let mut enemy = json!({"action":"enemy_add"});
        assert!(member_fields(&mut enemy, "Guard ||12| d4"));
        assert_eq!(
            enemy,
            json!({"action":"enemy_add","name":"Guard","defence":"12","damage":"d4"})
        );
        assert!(!member_fields(&mut enemy, " | 12"));
        assert!(!member_fields(&mut enemy, "Guard|12|10|d6|more"));
    }

    #[test]
    fn order_and_reserve_are_local_to_one_party_revision_and_roster() {
        let st = json!({"party":"A","revision":1});
        let names = ["Jo".to_string(), "Kai".to_string()];
        let saved = |d: &Draft, to| {
            d.button(0, to, "")
                .arg
                .split_once('|')
                .unwrap()
                .1
                .to_string()
        };
        let original = Draft::load(&st, &names, "");
        let swapped = Draft::load(&st, &names, &saved(&original, 1));
        let token = saved(&swapped, 0);
        assert_eq!(
            Draft::load(&st, &names, &token).seats[0],
            ("Kai".into(), false)
        );
        for changed in [
            json!({"party":"B","revision":1}),
            json!({"party":"A","revision":2}),
        ] {
            assert_eq!(Draft::load(&changed, &names, &token).seats, original.seats);
        }
        assert_eq!(
            Draft::load(&st, &names[..1], &token).seats,
            original.seats[..1]
        );
    }
}
