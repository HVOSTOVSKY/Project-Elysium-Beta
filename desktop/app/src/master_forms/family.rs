use super::*;

pub(super) fn names(out: &mut Vec<SheetRow>, card: &Value) {
    let Some(choices) = card["choices"].as_object() else {
        return;
    };
    let line = txt(&card["line"]);
    if choices.is_empty() && line.is_empty() {
        return;
    }
    out.push(h4(txt(&card["title"])));
    for part in line.lines() {
        out.push(note(part));
    }
    for key in ["docs", "take", "double", "spouse", "keep", "restore"] {
        if let Some(label) = choices.get(key).and_then(Value::as_str) {
            chips(out, vec![edit(label, json!({"op":"surname","value":key}))]);
        }
    }
}

pub(super) fn household(out: &mut Vec<SheetRow>, home: &Value) {
    if home.is_null() {
        return;
    }
    out.push(h4(txt(&home["title"])));
    chips(
        out,
        [("+10", "warm"), ("−10", "cold")]
            .iter()
            .map(|(label, value)| edit(*label, json!({"op":"home_warmth","value":value})))
            .collect(),
    );
    out.push(field(
        txt(&home["new"]),
        "",
        "",
        json!({"op":"tradition","kind":"add","value":"$v"}),
    ));
    for item in arr(&home["items"]) {
        out.push(entry(
            txt(&item),
            "",
            "",
            vec![edit(
                txt(&home["remove"]),
                json!({"op":"tradition","kind":"remove","value":item}),
            )],
        ));
    }
}

pub(super) fn relative(out: &mut Vec<SheetRow>, family: &Value, who: &str) {
    let Some(roles) = family["roles"].as_object() else {
        return;
    };
    let current = &family["rows"][who];
    let role = txt(&current["role"]);
    let aware = current["mutual"].as_bool().unwrap_or(true);
    out.push(h4(format!("{} · {who}", txt(&family["title"]))));
    out.push(step(txt(&family["role"])));
    let set = |role: &str, basis: &str, mutual: bool| json!({"op":"kinship","name":who,"value":role,"kind":basis,"mutual":mutual});
    let basis = txt(&current["basis"]);
    chips(
        out,
        roles
            .iter()
            .map(|(key, label)| {
                let on = key == &role;
                edit_on(
                    txt(label),
                    set(key, if on { &basis } else { "" }, aware),
                    on,
                )
            })
            .collect(),
    );
    if current.is_null() {
        return;
    }
    if let Some(bases) = family["bases"].as_object() {
        out.push(step(txt(&family["basis"])));
        let blood = arr(&family["blood_roles"]).iter().any(|k| k == &role);
        chips(
            out,
            bases
                .iter()
                .filter(|(k, _)| blood || k.as_str() != "blood")
                .map(|(k, v)| edit_on(txt(v), set(&role, k, aware), k == &basis))
                .collect(),
        );
    }
    let mut actions = vec![edit_on(
        txt(&family["unknown"]),
        set(&role, &basis, !aware),
        !aware,
    )];
    for key in ["warmth", "tension"] {
        actions.push(edit(
            format!("{} {} · +10", txt(&family[key]), txt(&current[key])),
            json!({"op":"family_adjust","name":who,"value":key}),
        ));
    }
    actions.push(edit(
        format!("{} · {who}", txt(&family["remove"])),
        set("remove", "", aware),
    ));
    chips(out, actions);
}

#[cfg(test)]
mod tests {
    use super::*;
    use slint::Model;
    #[test]
    fn appearance_uses_the_campaign_name_order() {
        let st = json!({"hero":{"name":"Wang Lin"},"edit":{
            "given_name":"Lin","family_name":"Wang"
        }});
        let fields = form(&st, "look").unwrap();
        assert_eq!(fields[0].text.as_str(), "Lin");
        assert_eq!(fields[1].text.as_str(), "Wang");
        let old = form(&json!({"hero":{"name":"Lin Wang"}}), "look").unwrap();
        assert_eq!(old[0].text.as_str(), "Lin");
        assert_eq!(old[1].text.as_str(), "Wang");
    }

    #[test]
    fn only_offer_available_name_choices() {
        let st = json!({"hero":{"name":"Kai Bell"},"edit":{"surname":{
            "title":"Documents","line":"Passport · Kai","choices":{"docs":"Update","keep":"Keep"}
        }}});
        let rows = form(&st, "look").unwrap();
        let choices: Vec<Value> = rows
            .iter()
            .flat_map(|r| r.tiles.iter())
            .filter_map(|t| serde_json::from_str::<Value>(&t.arg).ok())
            .filter(|v| v["op"] == "surname")
            .map(|v| v["value"].clone())
            .collect();
        assert_eq!(choices, vec![json!("docs"), json!("keep")]);
    }

    #[test]
    fn edit_roles_uses_the_selected_contact_and_preserves_awareness() {
        let st = json!({"edit":{
            "npcs":[{"name":"Ada"}],
            "kinship":{"roles":{"mother":"Mom","wife":"Wife"},"bases":{"blood":"Blood","legal":"Legal"},
                "blood_roles":["mother"],"rows":{"Ada":{"role":"wife","basis":"legal","mutual":false}}},
            "household":{"items":["Evening tea"],"remove":"Remove","new":"Tradition","title":"Warmth"}
        }});
        let rows = form(&st, "love").unwrap();
        let ops: Vec<Value> = rows
            .iter()
            .flat_map(|r| r.tiles.iter())
            .filter_map(|t| serde_json::from_str(&t.arg).ok())
            .collect();
        assert!(ops.iter().any(|v| v["value"] == "wife"
            && v["name"] == "Ada"
            && v["mutual"] == true
            && v["kind"] == "legal"));
        assert!(ops.iter().any(|v| v["value"] == "mother"
            && v["name"] == "Ada"
            && v["mutual"] == false
            && v["kind"] == ""));
        assert!(!ops.iter().any(|v| v["kind"] == "blood"));
        assert!(
            ops.iter()
                .any(|v| v["op"] == "tradition" && v["value"] == "Evening tea")
        );
        assert!(
            ops.iter()
                .any(|v| v["op"] == "home_warmth" && v["value"] == "cold")
        );
    }
}
