use super::*;

fn remove(out: &mut Vec<SheetRow>, st: &Value, label: &str, mut op: Value) {
    let id = json!([st["party"], st["hero"]["name"], st["revision"], op]).to_string();
    if pick("contact_confirm", "") == id {
        out.push(note(label));
        op["confirm"] = json!(true);
        chips(
            out,
            vec![
                chip(tr("cancel"), "contact_confirm", "", false),
                edit(txt(&st["edit"]["contacts"]["confirm"]), op),
            ],
        );
    } else {
        chips(out, vec![chip(label, "contact_confirm", &id, false)]);
    }
}

pub(super) fn render(out: &mut Vec<SheetRow>, st: &Value, names: &[String], left: &str) {
    let c = &st["edit"]["contacts"];
    let Some(roles) = c["roles"].as_object() else {
        return;
    };
    out.push(h4(format!("{} · {}", txt(&c["title"]), txt(&c["owner"]))));
    let writable = st["ended"] != true && st["combat"] != true && st["awaiting_hero"] != true;
    let rows = arr(&c["edges"]);
    if rows.is_empty() {
        out.push(note(txt(&c["empty"])));
    }
    if let Some(rivals) = c["rivals"].as_array().filter(|r| !r.is_empty()) {
        out.push(step(txt(&c["rivals"])));
        for r in rivals {
            out.push(note(txt(r)));
        }
    }
    out.push(step(format!("{} · {left}", txt(&c["source"]))));
    let mut count = 0;
    for item in rows.iter().filter(|r| r["left"] == left) {
        count += 1;
        out.push(note(txt(&item["text"])));
        if writable {
            remove(
                out,
                st,
                &txt(&c["remove"]),
                json!({"op":"contacts","value":"remove","left":left,"right":item["right"]}),
            );
        }
    }
    if !writable {
        return;
    }
    if count > 1 {
        remove(
            out,
            st,
            &format!("{} · {left} ({count})", txt(&c["drop"])),
            json!({"op":"contacts","value":"drop","left":left}),
        );
    }
    let right = pick("contact_target", "");
    out.push(step(txt(&c["target"])));
    chips(
        out,
        names
            .iter()
            .filter(|n| *n != left)
            .map(|name| chip(name, "contact_target", name, name == &right))
            .collect(),
    );
    if right != left && names.contains(&right) {
        out.push(note(format!("{left} → {right}")));
        let tone = pick("contact_tone", "default");
        chips(
            out,
            arr(&c["tone"])
                .iter()
                .zip(["default", "-2", "0", "2"])
                .map(|(label, key)| chip(txt(label), "contact_tone", key, key == tone))
                .collect(),
        );
        out.push(step(txt(&c["add"])));
        chips(out,roles.iter().map(|(role,label)|{
            let mut op = json!({"op":"contacts","value":"add","role":role,"left":left,"right":right});
            if let Ok(n)=tone.parse::<i32>() {op["warmth"]=json!(n);}
            edit(txt(label),op)
        }).collect());
    }
    if !rows.is_empty() {
        remove(
            out,
            st,
            &format!(
                "{} · {} ({})",
                txt(&c["clear"]),
                txt(&c["owner"]),
                rows.len()
            ),
            json!({"op":"contacts","value":"clear"}),
        );
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use slint::Model;

    #[test]
    fn ties_require_confirmation_for_the_same_actor_and_revision() {
        let mut st = json!({"party":"bay","hero":{"name":"Kai"},"revision":9,"edit":{"contacts":{
            "owner":"Kai","title":"Network","roles":{"friend":"Friend"},"tone":["Auto","Cold","Even","Warm"],
            "edges":[{"left":"Jo","right":"Bo","text":"Jo → Bo"}],"remove":"Unlink","confirm":"Yes","clear":"All"
        }}});
        let ops = |st: &Value| {
            let mut out = Vec::new();
            render(&mut out, st, &["Jo".into(), "Bo".into()], "Jo");
            out.into_iter()
                .flat_map(|r| r.tiles.iter().collect::<Vec<_>>())
                .collect::<Vec<_>>()
        };
        set_pick("contact_target", "Bo");
        set_pick("contact_tone", "-2");
        let rows = ops(&st);
        let add = rows.iter().find(|t| t.title == "Friend").unwrap();
        let data: Value = serde_json::from_str(&add.arg).unwrap();
        assert_eq!(
            data,
            json!({"op":"contacts","value":"add","left":"Jo","right":"Bo","role":"friend","warmth":-2})
        );
        let choice = rows.iter().find(|t| t.title == "Unlink").unwrap();
        assert_eq!(choice.action, "pick");
        set_pick("contact_confirm", choice.arg.split_once('|').unwrap().1);
        assert!(
            ops(&st)
                .iter()
                .any(|t| t.title == "Yes" && t.action == "edit" && t.arg.contains("confirm"))
        );
        st["revision"] = json!(10);
        assert!(!ops(&st).iter().any(|t| t.title == "Yes"));
        st["revision"] = json!(9);
        st["hero"]["name"] = json!("Iris");
        assert!(!ops(&st).iter().any(|t| t.title == "Yes"));
        set_pick("contact_confirm", "");
        set_pick("contact_target", "");
        set_pick("contact_tone", "default");
    }
}
