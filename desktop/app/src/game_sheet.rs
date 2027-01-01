
use std::collections::HashMap;
use std::sync::Mutex;

use serde_json::Value;
use slint::ModelRc;

use crate::labels::t as tr;
use crate::{SheetRow, SheetTab, SheetTile, model, s};

pub static OPEN: Mutex<Option<HashMap<String, bool>>> = Mutex::new(None);
static SLOT: Mutex<String> = Mutex::new(String::new());
pub static LAST: Mutex<Value> = Mutex::new(Value::Null);

pub fn toggle(id: &str) {
    let mut g = OPEN.lock().unwrap();
    let map = g.get_or_insert_with(HashMap::new);
    let now = map.get(id).copied().unwrap_or_else(|| default_open(id));
    map.insert(id.to_string(), !now);
}

pub fn pick_slot(slot: &str) {
    let mut cur = SLOT.lock().unwrap();
    *cur = if *cur == slot {
        String::new()
    } else {
        slot.to_string()
    };
}

fn default_open(id: &str) -> bool {
    matches!(
        id,
        "needs"
            | "closet.worn"
            | "world.where"
            | "world.people"
            | "edit.needs"
            | "log.quests"
            | "canon.confirmed"
    )
}

pub(crate) fn is_open(id: &str) -> bool {
    OPEN.lock()
        .unwrap()
        .as_ref()
        .and_then(|m| m.get(id).copied())
        .unwrap_or_else(|| default_open(id))
}

fn empty_tiles() -> ModelRc<SheetTile> {
    model(Vec::new())
}

pub(crate) fn row(
    kind: &str,
    label: impl AsRef<str>,
    value: impl AsRef<str>,
    num: f32,
    action: &str,
    arg: impl AsRef<str>,
) -> SheetRow {
    SheetRow {
        kind: s(kind),
        label: s(label),
        value: s(value),
        num,
        action: s(action),
        arg: s(arg),
        min: 0.0,
        max: 100.0,
        tiles: empty_tiles(),
        depth: 0,
        text: s(""),
        rich: Default::default(),
    }
}
pub(crate) fn h(label: impl AsRef<str>) -> SheetRow {
    row("h", label, "", 0.0, "", "")
}
pub(crate) fn sub(label: impl AsRef<str>) -> SheetRow {
    row("sub", label, "", 0.0, "", "")
}
pub(crate) fn line(label: impl AsRef<str>) -> SheetRow {
    row("line", label, "", 0.0, "", "")
}
pub(crate) fn kv(k: impl AsRef<str>, v: impl AsRef<str>) -> SheetRow {
    row("kv", k, v, 0.0, "", "")
}
pub(crate) fn item(
    label: impl AsRef<str>,
    btn: &str,
    action: &str,
    arg: impl AsRef<str>,
) -> SheetRow {
    row("item", label, btn, 0.0, action, arg)
}
pub(crate) fn fact(title: impl AsRef<str>, body: impl AsRef<str>) -> SheetRow {
    row("fact", title, body, 0.0, "", "")
}
pub(crate) fn slider(
    label: impl AsRef<str>,
    value: f64,
    min: f64,
    max: f64,
    op: &str,
    name: impl AsRef<str>,
) -> SheetRow {
    let mut r = row(
        "slider",
        label,
        "",
        value as f32,
        "editnum",
        format!("{op}|{}", name.as_ref()),
    );
    r.min = min as f32;
    r.max = max as f32;
    r
}
pub(crate) fn input(placeholder: impl AsRef<str>, button: &str, op: &str, key: &str) -> SheetRow {
    row(
        "input",
        placeholder,
        button,
        0.0,
        "edittext",
        format!("{op}|{key}"),
    )
}
pub(crate) fn tile(
    icon: &str,
    title: impl AsRef<str>,
    count: impl AsRef<str>,
    action: &str,
    arg: impl AsRef<str>,
    on: bool,
) -> SheetTile {
    SheetTile {
        icon: s(icon),
        title: s(title),
        count: s(count),
        action: s(action),
        arg: s(arg),
        on,
        about: s(""),
    }
}
pub(crate) fn tiles(kind: &str, list: Vec<SheetTile>) -> SheetRow {
    let mut r = row(kind, "", "", 0.0, "", "");
    r.tiles = model(list);
    r
}
pub(crate) fn btn_rows(out: &mut Vec<SheetRow>, list: Vec<SheetTile>, per: usize) {
    for chunk in list.chunks(per) {
        out.push(tiles("btnrow", chunk.to_vec()));
    }
}
pub(crate) fn edit_btn(title: &str, json: &str) -> SheetTile {
    tile("", title, "", "edit", json, false)
}

pub(crate) fn group(
    out: &mut Vec<SheetRow>,
    id: &str,
    title: impl AsRef<str>,
    count: impl AsRef<str>,
    rows: Vec<SheetRow>,
) {
    if rows.is_empty() {
        return;
    }
    let open = is_open(id);
    out.push(row(
        "group",
        title,
        count,
        if open { 1.0 } else { 0.0 },
        "toggle",
        id,
    ));
    if open {
        out.extend(rows);
    }
}

pub fn txt(v: &Value) -> String {
    match v {
        Value::String(x) => x.clone(),
        Value::Null => String::new(),
        other => other.to_string(),
    }
}

fn fact_of(block: &str) -> SheetRow {
    let mut lines = block.lines().map(str::trim).filter(|l| !l.is_empty());
    let first = lines.next().unwrap_or("").to_string();
    let rest: Vec<String> = lines
        .map(|l| l.trim_start_matches(['·', '-', '•']).trim().to_string())
        .collect();
    let (title, inline) = match first.find(':') {
        Some(i) if i < 90 && !rest.is_empty() => {
            (first[..i].to_string(), first[i + 1..].trim().to_string())
        }
        Some(i) if i < 48 => (first[..i].to_string(), first[i + 1..].trim().to_string()),
        _ => (first.clone(), String::new()),
    };
    let mut items: Vec<String> = Vec::new();
    if !inline.is_empty() {
        items.extend(
            inline
                .split("; ")
                .map(|x| x.trim().to_string())
                .filter(|x| !x.is_empty()),
        );
    }
    items.extend(rest);
    let body = if items.len() > 1 {
        items
            .iter()
            .map(|x| format!("• {x}"))
            .collect::<Vec<_>>()
            .join("\n")
    } else {
        items.join("")
    };
    fact(title, body)
}

fn bucket(block: &str) -> &'static str {
    let head = block.lines().next().unwrap_or("").trim();
    let low = head.to_lowercase();
    let starts = |set: &[&str]| set.iter().any(|e| head.starts_with(e));
    if starts(&["🌙", "🪞", "🩺", "🩹", "💊", "📏", "👁", "🩸", "🤰"])
        || low.starts_with("оси")
        || low.contains("привыкание")
    {
        "Тело"
    } else if starts(&["💇", "💄", "🪒", "🖋", "🧬"]) {
        "Вид"
    } else if starts(&["🌡", "🔥", "⚡", "📉", "⚠"]) || low.contains("стамина") {
        "Состояние"
    } else if starts(&["👨", "🔗", "⚖", "🏷", "🧭", "🤝"]) {
        "Люди"
    } else if starts(&["🎒", "👗", "🛏", "🔐"])
        || low.starts_with("шкаф")
        || low.starts_with("гардероб")
    {
        "Вещи"
    } else {
        "Прочее"
    }
}

fn bar_rows(o: &Value) -> Vec<SheetRow> {
    let mut out = Vec::new();
    if let Some(map) = o.as_object() {
        for (k, v) in map {
            match v.as_f64() {
                Some(n) if n < 0.0 => {
                    out.push(row("mid", k, format!("{n}"), (n / 100.0) as f32, "", ""))
                }
                Some(n) => out.push(row("bar", k, format!("{n}"), (n / 100.0) as f32, "", "")),
                None => out.push(kv(k, txt(v))),
            }
        }
    }
    out
}

fn hero_diary(out: &mut Vec<SheetRow>, st: &Value) {
    let book = &st["diary"];
    let labels = &book["labels"];
    let label = |key: &str| labels[key].as_str().unwrap_or_default();
    let writable = st["ended"] != true && st["combat"] != true;
    let mut rows = Vec::new();
    let entries = book["entries"].as_array().map(Vec::as_slice).unwrap_or_default();
    if book["enabled"] == true {
        rows.push(sub(label("compare")));
        match book["comparison"].as_array() {
            Some(changes) if !changes.is_empty() => rows.extend(changes.iter().map(|c| line(txt(c)))),
            _ => rows.push(line(label("empty"))),
        }
        if writable {
            rows.push(input(label("write"), &tr("save"), "diary_write", "value"));
        }
        rows.extend(entries.iter().map(|e| line(txt(e))));
        if writable {
            let id = format!("diary.clear.{}.{}.{}", txt(&st["party"]), txt(&st["hero"]["name"]), txt(&st["revision"]));
            let mut confirm = Vec::new();
            btn_rows(&mut confirm, vec![edit_btn(label("confirm"), r#"{"op":"diary_clear","confirm":true}"#)], 1);
            group(&mut rows, &id, label("clear"), "", confirm);
        }
    } else if writable && !label("start").is_empty() {
        btn_rows(&mut rows, vec![edit_btn(label("start"), r#"{"op":"diary_start"}"#)], 1);
    }
    group(out, "diary", label("title"), entries.len().to_string(), rows);
}

fn assistant_rows(out: &mut Vec<SheetRow>, st: &Value) {
    let book = &st["assistant"];
    let (Some(stamp), Some(hero)) = (book["stamp"].as_str(), st["hero"]["name"].as_str()) else {
        return;
    };
    let guide = &book["guide"];
    if let (Some(title), Some(lines)) = (guide["title"].as_str(), guide["lines"].as_array()) {
        let rows = lines.iter().filter_map(Value::as_str).map(line).collect();
        group(out, "hero.guide", title, hero, rows);
    }
    let title = txt(&book["btn_ask"]);
    let pending = &book["pending"];
    if let (Some(token), Some(summary)) = (pending["token"].as_str(), pending["summary"].as_str()) {
        out.push(sub(format!("{title} · {hero}")));
        out.push(line(summary));
        let actions = [("table_accept", "table_apply"), ("table_cancel", "table_discard")];
        let buttons = actions.into_iter().map(|(action, key)| {
            let body = serde_json::json!({"action":action,"hero":hero,"stamp":stamp,"token":token});
            tile("", txt(&book[key]), "", "actjson", body.to_string(), false)
        }).collect();
        btn_rows(out, buttons, 2);
    }
    let mut rows = Vec::new();
    for (action, label, hint) in [("table_ask", "btn_ask", "ask_scene"),
                                  ("table_propose", "btn_table", "table_scene")] {
        if action == "table_propose" && pending.is_object() {
            continue;
        }
        let body = serde_json::json!({"action":action,"hero":hero,"stamp":stamp,"text":"$v"});
        rows.push(line(txt(&book[hint])));
        rows.push(row("input", hero, txt(&book[label]), 0.0, "actjson", body.to_string()));
    }
    group(out, "hero.assistant", title, hero, rows);
}

fn tab_hero(st: &Value) -> Vec<SheetRow> {
    let hero = &st["hero"];
    let mut out = Vec::new();
    if hero.is_null() {
        out.push(sub(tr("gm_hero_empty")));
        return out;
    }
    let hp = hero["hp"].as_f64().unwrap_or(0.0);
    let hpm = hero["hp_max"].as_f64().unwrap_or(1.0).max(1.0);
    let hpk = if hp / hpm < 0.35 {
        "bar-alarm"
    } else if hp / hpm < 0.65 {
        "bar-warn"
    } else {
        "bar"
    };
    out.push(row(
        hpk,
        tr("gm_hero_health"),
        format!("{hp}/{hpm}"),
        (hp / hpm) as f32,
        "",
        "",
    ));
    for a in hero["alerts"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .take(3)
    {
        out.push(row(
            "alert",
            txt(a).split(" — ").next().unwrap_or(""),
            "",
            0.0,
            "",
            "",
        ));
    }
    assistant_rows(&mut out, st);
    let needs: Vec<SheetRow> = hero["needs"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|n| {
            let v = n["value"].as_f64().unwrap_or(0.0);
            let name = txt(&n["name"]);
            let bad = if name == "гигиена" {
                100.0 - v
            } else {
                v
            };
            let kind = if bad >= 80.0 {
                "bar-alarm"
            } else if bad >= 55.0 {
                "bar-warn"
            } else {
                "bar"
            };
            row(kind, n["label"].as_str().unwrap_or(&name), format!("{v}"), (v / 100.0) as f32, "", "")
        })
        .collect();
    group(&mut out, "needs", tr("gm_hero_needs"), "", needs);
    let mut wal: Vec<SheetRow> = Vec::new();
    let wal_line = txt(&hero["wallet"]["line"]);
    if !wal_line.is_empty() {
        wal.push(line(wal_line));
    }
    let wacts: Vec<SheetTile> = hero["wallet"]["actions"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|c| tile("", txt(&c["label"]), "", "cheat", txt(&c["key"]), false))
        .collect();
    if !wacts.is_empty() {
        let mut wrows = Vec::new();
        crate::master::pack(&mut wrows, wacts, 0, 420.0);
        wal.extend(wrows);
    }
    if !wal.is_empty() {
        group(&mut out, "wallet", tr("gm_hero_wallet"), "", wal);
    }
    let blocks: Vec<String> = hero["state"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(txt)
        .collect();
    let mut state_rows = Vec::new();
    for (theme, title) in [
        ("Тело", "gm_hero_body"), ("Вид", "gm_hero_appearance"),
        ("Состояние", "gm_hero_state"), ("Люди", "gm_sheet_people"),
        ("Вещи", "gm_sheet_items"), ("Прочее", "gm_hero_other"),
    ]
    {
        let rows: Vec<SheetRow> = blocks
            .iter()
            .filter(|b| bucket(b) == theme)
            .map(|b| {
                let mut r = fact_of(b);
                r.depth = 1;
                r
            })
            .collect();
        if rows.is_empty() {
            continue;
        }
        let id = format!("state.{theme}");
        let open = is_open(&id);
        let mut head = row(
            "group",
            tr(title),
            rows.len().to_string(),
            if open { 1.0 } else { 0.0 },
            "toggle",
            &id,
        );
        head.depth = 1;
        state_rows.push(head);
        if open {
            state_rows.extend(rows);
        }
    }
    let n = blocks.len();
    group(&mut out, "state", tr("gm_hero_state"), n.to_string(), state_rows);
    let mut look = Vec::new();
    if !txt(&hero["look"]).is_empty() {
        look.push(line(txt(&hero["look"])));
    }
    if !txt(&hero["makeup"]).is_empty() {
        look.push(line(format!("💄 {}", txt(&hero["makeup"]))));
    }
    for (k, v) in hero["body"].as_object().cloned().unwrap_or_default() {
        look.push(kv(k, txt(&v)));
    }
    group(&mut out, "look", tr("gm_hero_look"), "", look);
    let sc = bar_rows(&hero["scales"]);
    let n = sc.len();
    group(&mut out, "scales", tr("gm_hero_scales"), n.to_string(), sc);
    let sk = bar_rows(&hero["skills"]);
    let n = sk.len();
    group(&mut out, "skills", tr("gm_hero_skills"), n.to_string(), sk);
    let progress: Vec<SheetRow> = st["progress"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|r| {
            fact(
                txt(&r["имя"]),
                format!(
                    "{}{}",
                    txt(&r["ступень"]),
                    if txt(&r["заметка"]).is_empty() {
                        String::new()
                    } else {
                        format!(" · {}", txt(&r["заметка"]))
                    }
                ),
            )
        })
        .collect();
    let n = progress.len();
    group(&mut out, "progress", tr("gm_hero_progress"), n.to_string(), progress);
    hero_diary(&mut out, st);
    let src = if st["edit"]["habits"]
        .as_array()
        .map(|a| !a.is_empty())
        .unwrap_or(false)
    {
        &st["edit"]["habits"]
    } else {
        &hero["habits"]
    };
    let habits: Vec<SheetRow> = src
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .enumerate()
        .map(|(i, x)| {
            let on = x["on"].as_bool() == Some(true);
            let idx = x["index"].as_i64().unwrap_or(i as i64);
            row(
                "toggle",
                format!("{}: {}", x["when_label"].as_str().or_else(|| x["when"].as_str()).unwrap_or_default(), txt(&x["what"])),
                if on { tr("gm_hero_on") } else { tr("gm_hero_off") },
                if on { 1.0 } else { 0.0 },
                "edit",
                serde_json::json!({ "op": "habit", "index": idx }).to_string(),
            )
        })
        .collect();
    let n = habits.len();
    group(&mut out, "habits", tr("gm_hero_habits"), n.to_string(), habits);
    if st["album"].is_object() {
        let album = &st["album"];
        let mut buttons = vec![
            tile("", txt(&album["portrait_label"]), "", "portrait", "", false),
            tile("", txt(&album["scene_label"]), "", "scene_frame", "", false),
        ];
        buttons.push(tile("", txt(&album["refresh"]), "", "reload", "", false));
        btn_rows(&mut out, buttons, 2);
        let status = txt(&album["status"]);
        if !status.is_empty() {
            out.push(sub(status));
        }
        let mut rows = Vec::new();
        for frame in album["frames"].as_array().into_iter().flatten() {
            rows.push(item(
                format!("#{} · {}", txt(&frame["turn"]), txt(&frame["label"])),
                &txt(&album["open"]),
                "open_frame",
                txt(&frame["id"]),
            ));
        }
        group(&mut out, "frames", tr("gm_sheet_frames"), rows.len().to_string(), rows);
    }
    out
}

const SLOTS: [(&str, &str); 19] = [
    ("верх", "👚"),
    ("низ", "👖"),
    ("платье", "👗"),
    ("костюм", "🎭"),
    ("верхняя", "🧥"),
    ("обувь", "👠"),
    ("бельё верх", "👙"),
    ("бельё низ", "🩲"),
    ("комплект", "🎀"),
    ("чулки", "🧦"),
    ("ночное", "🌙"),
    ("купальник", "🩱"),
    ("боди", "🩰"),
    ("аксессуар", "👜"),
    ("украшение", "💍"),
    ("покров", "🧕"),
    ("оковы", "⛓"),
    ("игрушка", "🧸"),
    ("прочее", "▫️"),
];

fn name_of(it: &Value) -> String {
    if txt(&it["label"]).is_empty() {
        txt(&it["name"])
    } else {
        txt(&it["label"])
    }
}

fn tab_closet(st: &Value) -> Vec<SheetRow> {
    use serde_json::json;
    let w = &st["hero"]["wardrobe"];
    if w.is_null() {
        return vec![sub(tr("gm_sheet_pick"))];
    }
    let offered = |op: &str| match w.get("operations") {
        None => true, // Legacy server.
        Some(ops) => ops.as_array().is_some_and(|items| items.iter().any(|key| key == op)),
    };
    let labels = &w["labels"];
    let label = |key: &str| labels[key].as_str().unwrap_or_default();
    let categories = &labels["categories"];
    let category = |key: &str| categories[key].as_str().unwrap_or(key).to_owned();
    let near = w["near"] == true;
    let alive = st["ended"] != true && st["hero"]["hp"].as_i64().unwrap_or(0) > 0;
    let edit = alive && st["combat"] != true;
    let equip = edit || (alive && st["whose_turn"] == st["hero"]["name"]);
    let mut out = Vec::new();
    if let Some(summary) = w["weather"]["summary"].as_str() {
        out.push(sub(summary));
        if edit {
            for item in w["weather"]["actions"].as_array().into_iter().flatten() {
                out.push(sub(txt(&item["changes"])));
                let data = json!({"action":"wardrobe","op":item["op"]});
                btn_rows(&mut out, vec![tile(
                    "", txt(&item["label"]), "", "actjson", data.to_string(), false,
                )], 1);
            }
        }
    }
    let plan = w["plan"].as_i64().unwrap_or(0);
    if plan > 0 {
        btn_rows(
            &mut out,
            vec![
                tile(
                    "",
                    format!("{} ({plan})", label("change")),
                    "",
                    "play:change",
                    "",
                    true,
                ),
                tile("", label("reset"), "", "change_reset", "", false),
            ],
            2,
        );
    }
    let worn = w["worn"].as_array().map(Vec::as_slice).unwrap_or_default();
    let garment = |rows: &mut Vec<SheetRow>, it: &Value, source: &str| {
        let name = txt(&it["name"]);
        let stored = source == "stash";
        let on = matches!(source, "worn" | "jewelry");
        let fixed = it["locked"] == true
            || worn
                .iter()
                .any(|x| x["slot"] == it["slot"] && x["locked"] == true);
        let action = if on { "unwear" } else { "wear" };
        let caption = if !equip || fixed || (stored && !near) {
            ""
        } else if it["planned"] == true {
            label("planned")
        } else if on {
            label("remove")
        } else {
            label("equip")
        };
        let mut r = item(
            format!("{} {}", txt(&it["icon"]), name_of(it)).trim(),
            caption,
            if caption.is_empty() { "" } else { action },
            &name,
        );
        let mut notes = Vec::new();
        if fixed {
            notes.push(label("locked").to_string());
        }
        if let Some(warning) = it["warning"].as_str().filter(|s| !s.is_empty()) {
            notes.push(warning.to_string());
        }
        if it["dirty"] == true && notes.is_empty() {
            notes.push(label("dirty").to_string());
        }
        if let Some(fit) = it["fit"].as_str().filter(|x| !x.is_empty()) {
            notes.push(format!("📏 {fit}"));
        }
        r.text = s(notes.join(" · "));
        rows.push(r);
        if edit && near {
            let mut buttons = Vec::new();
            if it["dirty"] == true {
                buttons.push(tile(
                    "",
                    label("wash"),
                    "",
                    "actjson",
                    json!({"action":"launder","value":name}).to_string(),
                    false,
                ));
            }
            let op = if stored { "pack" } else { "store" };
            if !on && plan == 0 && offered(op) {
                buttons.push(tile(
                    "",
                    label(op),
                    "",
                    "actjson",
                    json!({"action":"wardrobe","op":op,"value":name}).to_string(),
                    false,
                ));
            }
            if !buttons.is_empty() {
                btn_rows(rows, buttons, 2);
            }
        }
    };
    for source in ["worn", "jewelry"] {
        let mut rows = vec![];
        let items = w[source].as_array().map(Vec::as_slice).unwrap_or_default();
        for it in items {
            garment(&mut rows, it, source);
        }
        if source == "worn" && rows.is_empty() {
            rows.push(sub(tr("gm_master_empty")));
        }
        group(
            &mut out,
            &format!("closet.{source}"),
            label(source),
            items.len().to_string(),
            rows,
        );
    }
    let stash = w["stash"].as_array().map(Vec::as_slice).unwrap_or_default();
    let carried = w["carried"]
        .as_array()
        .map(Vec::as_slice)
        .unwrap_or_default();
    out.push(h(format!("{} · {}", label("storage"), stash.len())));
    if !near {
        out.push(sub(label("away")));
    }
    let kind = |it: &Value| {
        let slot = txt(&it["slot"]);
        if SLOTS.iter().any(|(key, _)| *key == slot) {
            slot
        } else {
            "прочее".to_string()
        }
    };
    let slot = SLOT.lock().unwrap().clone();
    let mut counts = HashMap::new();
    for it in stash.iter().chain(carried) {
        *counts.entry(kind(it)).or_insert(0usize) += 1;
    }
    let ts: Vec<_> = SLOTS
        .iter()
        .filter_map(|&(key, icon)| {
            counts.get(key).map(|count| {
                tile(
                    icon,
                    category(key),
                    count.to_string(),
                    "slot",
                    key,
                    slot == key,
                )
            })
        })
        .collect();
    for chunk in ts.chunks(3) {
        let mut cells = chunk.to_vec();
        cells.resize_with(3, || tile("", "", "", "", "", false));
        out.push(tiles("tilerow", cells));
    }
    if counts.contains_key(&slot) {
        out.push(h(category(&slot)));
        for it in stash.iter().filter(|it| kind(it) == slot) {
            garment(&mut out, it, "stash");
        }
        let mut with_me = carried.iter().filter(|it| kind(it) == slot).peekable();
        if with_me.peek().is_some() {
            out.push(sub(label("carried")));
        }
        for it in with_me {
            garment(&mut out, it, "carried");
        }
    } else if !counts.is_empty() {
        out.push(sub(label("choose")));
    }
    let can = |op: &str| edit && plan == 0 && offered(op);
    let outfits = w["looks"]["items"]
        .as_array()
        .map(Vec::as_slice)
        .unwrap_or_default();
    let mut looks = vec![];
    for outfit in outfits {
        let name = txt(&outfit["name"]);
        let current = w["looks"]["current"] == name;
        let can_wear = can("wear") && !current && outfit["available"] == true;
        let mut r = item(
            if current {
                format!("✓ {name}")
            } else {
                name.clone()
            },
            if can_wear { label("wear") } else { "" },
            if can_wear { "actjson" } else { "" },
            if can_wear { json!({"action":"wardrobe","op":"wear","value":name}).to_string() } else { String::new() },
        );
        r.text = s(outfit["items"]
            .as_array()
            .into_iter()
            .flatten()
            .map(txt)
            .collect::<Vec<_>>()
            .join(", "));
        looks.push(r);
        if can("delete") {
            looks.push(tiles(
                "btnrow",
                vec![tile(
                    "",
                    label("delete"),
                    "",
                    "actjson",
                    json!({"action":"wardrobe","op":"delete","value":name}).to_string(),
                    false,
                )],
            ));
        }
    }
    if outfits.is_empty() {
        looks.push(sub(label("empty")));
    }
    if can("save") && w["can_save"] == true {
        looks.push(input(label("prompt"), label("save"), "save_look", "name"));
    }
    if can("seed") && w["can_seed"] == true {
        looks.push(tiles(
            "btnrow",
            vec![tile(
                "",
                label("seed"),
                "",
                "actjson",
                json!({"action":"wardrobe","op":"seed"}).to_string(),
                false,
            )],
        ));
    }
    group(
        &mut out,
        "closet.looks",
        label("title"),
        outfits.len().to_string(),
        looks,
    );
    out
}

fn housing(out: &mut Vec<SheetRow>, st: &Value) {
    let book = &st["residence"];
    let Some(title) = book["title"].as_str() else { return };
    let mut rows = vec![line(txt(&book["summary"]))];
    for (i, section) in book["groups"].as_array().into_iter().flatten().enumerate() {
        let mut offers = Vec::new();
        for op in section["items"].as_array().into_iter().flatten() {
            let label = txt(&op["title"]);
            let detail = txt(&op["detail"]);
            if op["enabled"] == true {
                let body = serde_json::json!({
                    "action":"home_move", "hero":txt(&st["hero"]["name"]),
                    "section":section["key"], "choice":op["key"], "_play":true
                });
                offers.push(item(label, &txt(&op["label"]), "actjson", body.to_string()));
                if !detail.is_empty() {
                    offers.push(sub(detail));
                }
            } else {
                offers.push(fact(label, detail));
            }
        }
        group(&mut rows, &format!("inv.house.{i}"), txt(&section["title"]), "", offers);
    }
    group(out, "inv.housing", title, "", rows);
}

fn leisure(out: &mut Vec<SheetRow>, st: &Value) {
    let book = &st["leisure"];
    let Some(games) = book["games"].as_array().filter(|a| !a.is_empty()) else { return };
    let labels = &book["labels"];
    let mut rows = Vec::new();
    if let Some(last) = book["last"].as_str().filter(|s| !s.is_empty()) {
        rows.push(line(last));
    }
    rows.push(sub(txt(&labels["rules"])));
    let available = book["available"].as_u64().unwrap_or(0);
    let unit = txt(&book["unit"]);
    let balance = format!("{} · {available} {unit}", txt(&labels["available"]));
    rows.push(line(balance.trim_end()));
    if available > 0 {
        for op in games.iter().filter_map(Value::as_str) {
            let body = serde_json::json!({
                "action": "leisure", "operation": op, "amount": "$v", "tag": book["tag"],
                "hero": txt(&st["hero"]["name"]), "_play": true
            });
            let hint = format!("{} · 1–{available} {unit}", txt(&labels["stake"]));
            rows.push(row("input", hint.trim_end(), txt(&labels[op]), 0.0, "actjson", body.to_string()));
        }
    }
    group(out, "inv.leisure", txt(&labels["title"]), "", rows);
}

fn banking(out: &mut Vec<SheetRow>, st: &Value) {
    let book = &st["banking"];
    let Some(title) = book["title"].as_str() else { return };
    let mut rows = vec![line(txt(&book["summary"]))];
    let terms = txt(&book["terms"]);
    if !terms.is_empty() {
        rows.push(sub(terms));
    }
    for op in book["operations"].as_array().into_iter().flatten() {
        let body = serde_json::json!({
            "action": "bank_move", "operation": op["key"], "amount": "$v",
            "hero": txt(&st["hero"]["name"]), "_play": true
        });
        rows.push(row("input", txt(&op["hint"]), txt(&op["label"]), 0.0, "actjson", body.to_string()));
    }
    if let Some(events) = book["statement"].as_array().filter(|a| !a.is_empty()) {
        rows.push(sub(txt(&book["history"])));
        rows.extend(events.iter().map(|event| line(txt(event))));
    }
    group(out, "inv.banking", title, "", rows);
}

fn workshop(out: &mut Vec<SheetRow>, st: &Value) {
    let book = &st["workshop"];
    let Some(title) = book["title"].as_str() else { return };
    let hero = txt(&st["hero"]["name"]);
    let mut rows = Vec::new();
    let recipes = book["recipes"].as_array().map(Vec::as_slice).unwrap_or_default();
    for recipe in recipes {
        let name = txt(&recipe["name"]);
        rows.push(fact(&name, txt(&recipe["summary"])));
        if recipe["ready"] == true {
            let body = serde_json::json!({
                "action": "workshop_make", "item": name, "hero": hero, "_play": true
            });
            rows.push(item(name, &txt(&book["make"]), "actjson", body.to_string()));
        }
    }
    rows.push(sub(txt(&book["example"])));
    let save = serde_json::json!({
        "action": "workshop_add", "recipe": "$v", "hero": hero, "_play": true
    });
    let mut editor = row("textarea", txt(&book["hint"]), txt(&book["add"]), 0.0, "actjson", save.to_string());
    editor.max = 104.0;
    rows.push(editor);
    group(out, "inv.workshop", title, recipes.len().to_string(), rows);
}

fn handoff_rows(out: &mut Vec<SheetRow>, st: &Value) {
    let book = &st["handoff"];
    let (Some(title), Some(recipients), Some(bag), Some(hero)) = (
        book["title"].as_str(), book["recipients"].as_array(),
        st["bag"].as_object(), st["hero"]["name"].as_str(),
    ) else { return };
    let mut rows = Vec::new();
    let confirm = txt(&book["confirm"]);
    for target in recipients {
        let (Some(name), Some(token)) = (target["name"].as_str(), target["token"].as_str())
            else { continue };
        let id = format!("inv.handoff.{token}");
        let mut items = Vec::new();
        for (key, qty) in bag {
            if qty.as_u64().unwrap_or(0) == 0 { continue; }
            let label = st["workshop"]["materials"].as_array()
                .and_then(|rows| rows.iter().find(|r| r["name"].as_str() == Some(key)))
                .and_then(|r| r["label"].as_str()).unwrap_or(key);
            let body = serde_json::json!({
                "action":"handoff_move", "hero":hero, "item":key, "target":token, "_play":true
            });
            items.push(item(format!("{label} → {name}"), &confirm, "actjson", body.to_string()));
        }
        group(&mut rows, &id, name, items.len().to_string(), items);
    }
    group(out, "inv.handoff", title, recipients.len().to_string(), rows);
}

fn tab_inventory(st: &Value) -> Vec<SheetRow> {
    let hero = &st["hero"];
    let mut out = Vec::new();
    banking(&mut out, st);
    leisure(&mut out, st);
    housing(&mut out, st);
    workshop(&mut out, st);
    handoff_rows(&mut out, st);
    let can_use = st["ended"].as_str().unwrap_or_default().is_empty()
        && !st["ended"].as_bool().unwrap_or(false)
        && (!st["combat"].as_bool().unwrap_or(false) || st["whose_turn"] == hero["name"]);
    let items = hero["items"].as_array().cloned().unwrap_or_default();
    if items.is_empty() {
        out.push(sub(tr("gm_master_empty")));
    }
    for k in [
        "расходник",
        "еда",
        "документ",
        "ключ",
        "инструмент",
        "оружие",
        "игрушка",
        "предмет",
        "мусор",
    ] {
        let group_items: Vec<SheetRow> = items
            .iter()
            .filter(|it| {
                let kind = txt(&it["kind"]);
                (if kind.is_empty() {
                    "предмет".to_string()
                } else {
                    kind
                }) == k
            })
            .flat_map(|it| {
                let key = txt(&it["name"]);
                let label = st["workshop"]["materials"].as_array()
                    .and_then(|rows| rows.iter().find(|row| row["name"] == key))
                    .and_then(|row| row["label"].as_str())
                    .unwrap_or(&key);
                let count = it["count"].as_u64().unwrap_or(1);
                let effect = txt(&it["effect"]);
                let mut title = format!("{label} × {count}");
                if !effect.is_empty() {
                    title.push_str(" · ");
                    title.push_str(&effect);
                }
                let usable = it["usable"].as_bool()
                    .unwrap_or_else(|| matches!(key.as_str(), "ration" | "bandage"));
                let first = if can_use && usable && count > 0 {
                    item(&title, tr("gm_master_apply"), "use", &key)
                } else {
                    line(&title)
                };
                let sell = txt(&it["sell_label"]);
                let sale = (can_use && count > 0 && !sell.is_empty()
                    && !st["combat"].as_bool().unwrap_or(false))
                    .then(|| item(label, &sell, "sell_item", &key));
                std::iter::once(first).chain(sale)
            })
            .collect();
        let n = group_items.len();
        let category = items.iter().find(|it| it["kind"] == k)
            .and_then(|it| it["category"].as_str())
            .map(str::to_owned)
            .unwrap_or_else(|| tr("gm_sheet_items").to_owned());
        group(
            &mut out,
            &format!("inv.{k}"),
            category,
            n.to_string(),
            group_items,
        );
    }
    let storage = hero["storage"].as_array().cloned().unwrap_or_default();
    let mut by: std::collections::BTreeMap<String, Vec<SheetRow>> = Default::default();
    for it in storage {
        by.entry(txt(&it["place"])).or_default().push(line(format!(
            "{} · {}",
            txt(&it["name"]),
            txt(&it["kind"])
        )));
    }
    for (place, rows) in by {
        let n = rows.len();
        group(
            &mut out,
            &format!("inv.place.{place}"),
            format!("📦 {place}"),
            n.to_string(),
            rows,
        );
    }
    out
}

fn tab_world(st: &Value) -> Vec<SheetRow> {
    let p = &st["place"];
    let mut out = Vec::new();
    let mut here = vec![line(if txt(&p["name"]).is_empty() {
        tr("gm_sheet_unknown").into()
    } else {
        txt(&p["name"])
    })];
    if !txt(&p["about"]).is_empty() {
        here.push(sub(txt(&p["about"])));
    }
    let can_go = p["leave_ok"].as_bool() != Some(false);
    if !can_go && !txt(&p["leave_why"]).is_empty() {
        here.push(sub(format!("🔒 {}", txt(&p["leave_why"]))));
    }
    let ways: Vec<String> = p["ways"]
        .as_array()
        .map(|a| {
            a.iter()
                .map(txt)
                .filter(|w| !w.is_empty() && *w != txt(&p["name"]))
                .collect()
        })
        .unwrap_or_default();
    if can_go && !ways.is_empty() {
        btn_rows(
            &mut here,
            ways.iter()
                .take(9)
                .map(|w| tile("", format!("→ {w}"), "", "play:move", w, false))
                .collect(),
            3,
        );
    }
    let available = |verb: &str| {
        st["actions"].as_array().map_or(p["errands_ok"] == true, |a| a.iter().any(|v| v == verb))
    };
    let mut errands = Vec::new();
    if available("shop") && !st["nearby_stores"].is_array() {
        errands.push(tile("🛍", tr("gm_sheet_shop"), "", "play:shop", "", false));
    }
    if available("try") {
        errands.push(tile("🔎", tr("gm_sheet_explore"), "", "play:explore", "", false));
    }
    if available("jobhunt") {
        errands.push(tile("💼", tr("gm_sheet_jobs"), "", "play:jobhunt", "", false));
    }
    if available("education") {
        errands.push(tile("📚", tr("gm_sheet_education"), "", "play:education", "", false));
    }
    if !errands.is_empty() {
        btn_rows(&mut here, errands, 2);
    } else if !txt(&p["errands_why"]).is_empty() {
        here.push(sub(format!("🔒 {}", txt(&p["errands_why"]))));
    }
    group(&mut out, "world.where", tr("gm_sheet_here"), "", here);
    if can_go && let Some(trips) = p["trips"].as_object() {
        let mut roads = Vec::new();
        for (dest, options) in trips {
            let buttons: Vec<_> = ["walk", "local", "fast"]
                .iter()
                .filter_map(|mode| {
                    let offer = &options[*mode];
                    let title = offer["label"].as_str()?;
                    Some(tile("", title, "", "play:move", format!("{dest}|{mode}"), false))
                })
                .collect();
            if !buttons.is_empty() {
                roads.push(line(dest));
                if let Some(path) = p["routes"][dest].as_array().filter(|v| v.len() > 1) {
                    roads.push(sub(path.iter().map(txt).collect::<Vec<_>>().join(" → ")));
                }
                btn_rows(&mut roads, buttons, 1);
            }
        }
        group(&mut out, "world.roads", txt(&p["roads_label"]), "", roads);
    }
    if available("shop") && let Some(stores) = st["nearby_stores"].as_array() {
        let mut rows = Vec::new();
        for store in stores {
            let Some(name) = store["shop"].as_str() else { continue };
            let label = format!("{} · {}", name, txt(&store["hours"]));
            if store["open"] == true {
                let body = serde_json::json!({"action":format!("shop {name}"), "_play":true});
                rows.push(item(label, tr("gm_sheet_shop"), "actjson", body.to_string()));
            } else {
                rows.push(sub(format!("{label} · {}", tr("gm_sheet_closed"))));
            }
        }
        group(&mut out, "world.shops", tr("gm_sheet_shops"), "", rows);
    }
    if let Some(cl) = st.get("clinic").or_else(|| p.get("clinic")) {
        let mut rows = Vec::new();
        if !txt(&cl["status"]).is_empty() {
            rows.push(sub(txt(&cl["status"])));
            if let Some(remaining) = cl["remaining"].as_str() {
                rows.push(sub(remaining));
            }
            if let Some(label) = cl["wait"]["label"].as_str() {
                let body = crate::game_clinic::request(st, &cl["wait"], true);
                rows.push(tiles("btnrow", vec![tile("", label, "", "clinic_apply", body.to_string(), false)]));
            }
        }
        for section in ["actions", "hosp"] {
            for a in cl[section].as_array().into_iter().flatten() {
                let (action, body) = if a["quote"].is_string() {
                    let action = if a["debt"].as_i64().unwrap_or(0) > 0 {
                        "clinic_review"
                    } else {
                        "clinic_apply"
                    };
                    (action, crate::game_clinic::request(st, a, false))
                } else {
                    ("actjson", serde_json::json!({"action":"clinic","what":a["key"],"hero":txt(&st["hero"]["name"]),"_play":true}))
                };
                let button = tile("", txt(&a["label"]), "", action, body.to_string(), false);
                btn_rows(&mut rows, vec![button], 1);
            }
        }
        let title = cl["title"].as_str().unwrap_or_else(|| tr("gm_sheet_clinic"));
        group(&mut out, "world.clinic", format!("🏥 {title}"), "", rows);
    }
    let ev: Vec<SheetRow> = st["events"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|e| line(format!("📅 {}", txt(e))))
        .collect();
    let n = ev.len();
    group(&mut out, "world.events", tr("gm_sheet_calendar"), n.to_string(), ev);
    let mut npcs = st["people"]["npcs"].as_array().cloned().unwrap_or_default();
    npcs.sort_by_key(|n| n["near"].as_bool() != Some(true));
    let mut people: Vec<SheetRow> = Vec::new();
    for n in &npcs {
        let (att, limit) = match n["attitude_points"].as_f64() {
            Some(points) => (points, 100.0),
            None => (n["attitude"].as_f64().unwrap_or(0.0), 10.0),
        };
        let name = format!(
            "{}{}",
            if n["near"].as_bool() == Some(true) {
                "● "
            } else {
                ""
            },
            if txt(&n["full"]).is_empty() {
                txt(&n["name"])
            } else {
                txt(&n["full"])
            }
        );
        let id = format!("npc.{}", txt(&n["name"]));
        let open = is_open(&id);
        let mut head = row(
            "group",
            &name,
            format!("{}{att}", if att > 0.0 { "+" } else { "" }),
            if open { 1.0 } else { 0.0 },
            "toggle",
            &id,
        );
        head.depth = 0;
        people.push(head);
        if !open {
            let who = [txt(&n["bond"]), txt(&n["who"])]
                .iter()
                .filter(|x| !x.is_empty())
                .cloned()
                .collect::<Vec<_>>()
                .join(" · ");
            if !who.is_empty() {
                let mut r = sub(who);
                r.depth = 1;
                people.push(r);
            }
            continue;
        }
        let card: Vec<String> = n["card"]
            .as_array()
            .map(|a| a.iter().map(txt).collect())
            .unwrap_or_default();
        let mut body = Vec::new();
        for (i, l) in card.iter().enumerate() {
            if i == 0 {
                continue; // The card already includes the title.
            }
            let mut r = if l.starts_with('❤') || l.starts_with('🤍') || l.starts_with('💔') {
                row(
                    "mid",
                    tr("gm_sheet_attitude"),
                    format!("{att:+}"),
                    (att / limit).clamp(-1.0, 1.0) as f32,
                    "",
                    "",
                )
            } else if let Some((label, n)) = text_bar(l) {
                row(
                    if n < 0.0 { "mid" } else { "bar" },
                    label,
                    format!("{}", n.round()),
                    (n / 100.0) as f32,
                    "",
                    "",
                )
            } else {
                line(l)
            };
            r.depth = 1;
            body.push(r);
        }
        if body.is_empty() {
            let mut r = sub(tr("gm_sheet_no_card"));
            r.depth = 1;
            body.push(r);
        }
        let mut edit = tiles(
            "btnrow",
            vec![tile(
                "",
                tr("gm_sheet_edit_person"),
                "",
                "master_npc",
                txt(&n["name"]),
                false,
            )],
        );
        edit.depth = 1;
        body.push(edit);
        people.extend(body);
    }
    group(
        &mut out,
        "world.people",
        tr("gm_sheet_people"),
        npcs.len().to_string(),
        people,
    );
    let clocks: Vec<SheetRow> = st["clocks"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|c| {
            let f = c["filled"].as_f64().unwrap_or(0.0);
            let sz = c["size"].as_f64().unwrap_or(1.0).max(1.0);
            row(
                "bar-warn",
                txt(&c["name"]),
                format!("{f}/{sz}"),
                (f / sz) as f32,
                "",
                "",
            )
        })
        .collect();
    let n = clocks.len();
    group(&mut out, "world.clocks", tr("gm_sheet_clocks"), n.to_string(), clocks);
    let arc = &st["arc"];
    let mut plot = Vec::new();
    if !txt(&arc["fork"]).is_empty() {
        plot.push(line(format!("🔀 {}", txt(&arc["fork"]))));
    }
    for x in arc["steps"].as_array().cloned().unwrap_or_default() {
        plot.push(line(format!(
            "{} {}",
            if x["done"].as_bool() == Some(true) {
                "✓"
            } else {
                "•"
            },
            txt(&x["what"])
        )));
    }
    group(&mut out, "world.arc", tr("gm_sheet_arc"), "", plot);
    out
}

fn tab_edit(st: &Value) -> Vec<SheetRow> {
    let mut out = Vec::new();
    if st["hero"].is_null() {
        out.push(sub(tr("gm_hero_empty")));
        return out;
    }
    out.push(row(
        "cta",
        tr("gm_master_open"),
        tr("gm_master_hint"),
        0.0,
        "master",
        "",
    ));
    crate::master::pack(
        &mut out,
        vec![
            tile("", tr("gm_master_restore"), "", "preset", "restore", true),
            tile("", tr("gm_master_meet_needs"), "", "preset", "needs", false),
            tile("", tr("gm_master_reset_needs"), "", "preset", "reset_needs", false),
        ],
        0,
        360.0,
    );
    crate::master::SECTION_W.with(|w| *w.borrow_mut() = 360.0);
    out.extend(crate::master::section(st, "needs"));
    crate::master::SECTION_W.with(|w| *w.borrow_mut() = crate::master::nav().width);
    out
}

fn text_bar(l: &str) -> Option<(String, f64)> {
    let blocks = ['▰', '▱', '■', '□', '▮', '▯'];
    if !l.chars().any(|c| blocks.contains(&c)) {
        return None;
    }
    let rest: String = l
        .chars()
        .skip_while(|c| !blocks.contains(c))
        .skip_while(|c| blocks.contains(c) || c.is_whitespace())
        .collect();
    let num: String = rest
        .chars()
        .take_while(|c| c.is_ascii_digit() || *c == '-' || *c == '+')
        .collect();
    let n: f64 = num.parse().ok()?;
    let label = rest[num.len()..]
        .trim()
        .trim_start_matches(['%', '/'])
        .trim();
    let label = if label.is_empty() {
        l.chars()
            .take_while(|c| !blocks.contains(c))
            .collect::<String>()
            .trim()
            .to_string()
    } else {
        label.to_string()
    };
    Some((label, n))
}


pub static PHONE_TO: std::sync::Mutex<String> = std::sync::Mutex::new(String::new());

fn tab_messages(st: &Value) -> Vec<SheetRow> {
    let ph = &st["phone"];
    let mut out = Vec::new();
    if ph.is_null() {
        out.push(sub("Связи у героя нет."));
        return out;
    }
    out.push(row(
        "h",
        format!("{} {}", txt(&ph["icon"]), txt(&ph["screen"])),
        "",
        0.0,
        "",
        "",
    ));
    if ph["recv_ok"].as_bool() != Some(true) {
        out.push(sub(format!(
            "Входящие недоступны: {}",
            txt(&ph["recv_why"])
        )));
    }
    let inbox = ph["inbox"].as_array().cloned().unwrap_or_default();
    if inbox.is_empty() && ph["recv_ok"].as_bool() == Some(true) {
        out.push(sub(
            "Пусто. Знакомые пишут сами, пока ты за столом, — по своему плану.",
        ));
    }
    for m in inbox.iter().rev() {
        let at = m["в"].as_i64().unwrap_or(0);
        let when = if at > 0 {
            format!("д{} {:02}:{:02}", at / 1440 + 1, (at % 1440) / 60, at % 60)
        } else {
            String::new()
        };
        let icon = match txt(&m["вид"]).as_str() {
            "звонок" => "📞",
            "гонец" => "🏃",
            "вызов" => "📡",
            _ => {
                if m["кому"].is_string() {
                    "↗"
                } else {
                    "📩"
                }
            }
        };
        let who = if m["кому"].is_string() {
            format!("ты → {}", txt(&m["кому"]))
        } else {
            txt(&m["от"])
        };
        out.push(fact(
            format!("{icon} {who}"),
            format!("{}\n{when}", txt(&m["текст"])),
        ));
    }
    let contacts: Vec<String> = ph["contacts"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(txt)
        .collect();
    if ph["send_ok"].as_bool() != Some(true) {
        out.push(sub(format!("Написать нельзя: {}", txt(&ph["send_why"]))));
        return out;
    }
    if contacts.is_empty() {
        out.push(sub("Писать пока некому — знакомые появятся по ходу игры."));
        return out;
    }
    let mut to = PHONE_TO.lock().unwrap().clone();
    if !contacts.contains(&to) {
        to = contacts[0].clone();
        *PHONE_TO.lock().unwrap() = to.clone();
    }
    out.push(row("h2", "Написать", "", 0.0, "", ""));
    let ts: Vec<SheetTile> = contacts
        .iter()
        .map(|c| tile("", format!("✍ {c}"), "", "phone_to", c, *c == to))
        .collect();
    btn_rows(&mut out, ts, 3);
    let tmpl =
        serde_json::json!({ "action": "phone_send", "name": to, "text": "$v", "_play": true });
    out.push(row(
        "input",
        format!("Сообщение для {to}…"),
        "Отправить",
        0.0,
        "actjson",
        tmpl.to_string(),
    ));
    out
}

fn tab_canon(st: &Value) -> Vec<SheetRow> {
    let facts = st["lore"].as_array().cloned().unwrap_or_default();
    let mut out = Vec::new();
    let kinds = [
        ("pinned", tr("gm_notice_pinned")),
        ("confirmed", tr("gm_master_verified")),
        ("preliminary", tr("gm_notice_preliminary")),
        ("disputed", tr("gm_notice_disputed")),
        ("cancelled", tr("gm_notice_cancelled")),
    ];
    for (kind, title) in kinds {
        let mut rows = Vec::new();
        for x in facts.iter().filter(|x| {
            let pinned = x["pinned"].as_bool() == Some(true);
            let status = if txt(&x["status"]).is_empty() {
                "confirmed".into()
            } else {
                txt(&x["status"])
            };
            if kind == "pinned" {
                pinned
            } else {
                !pinned && status == kind
            }
        }) {
            let id = x["id"].as_i64().unwrap_or(0).to_string();
            rows.push(fact(format!("#{id}"), txt(&x["text"])));
            let mut b = Vec::new();
            match kind {
                "preliminary" => {
                    b.push(tile("", tr("gm_master_verify"), "", "canon_confirm", &id, true));
                    b.push(tile("", tr("gm_notice_dispute"), "", "canon_dispute", &id, false));
                    b.push(tile("", "🔒", "", "canon_pin", &id, false));
                }
                "confirmed" => b.push(tile("", tr("gm_notice_pin"), "", "canon_pin", &id, false)),
                "disputed" | "cancelled" => b.push(tile(
                    "",
                    tr("gm_notice_review"),
                    "",
                    "canon_reopen",
                    &id,
                    false,
                )),
                _ => {}
            }
            b.push(tile("", tr("gm_master_remove"), "", "canon_remove", &id, false));
            out_rows_push(&mut rows, b);
        }
        let n = rows.iter().filter(|r| r.kind == "fact").count();
        group(
            &mut out,
            &format!("canon.{kind}"),
            title,
            n.to_string(),
            rows,
        );
    }
    if facts.is_empty() {
        out.push(sub(tr("gm_notice_empty")));
    }
    out
}

fn out_rows_push(rows: &mut Vec<SheetRow>, b: Vec<SheetTile>) {
    btn_rows(rows, b, 4);
}

fn tab_log(st: &Value) -> Vec<SheetRow> {
    let mut out = Vec::new();
    let status = |record: &Value| {
        let key = txt(&record["статус"]);
        st["journal_status"][key.as_str()].as_str().unwrap_or(&key).to_owned()
    };
    if let Some(story) = st["story_line"].as_str() {
        out.push(sub(story));
    }
    let quests: Vec<SheetRow> = st["quests"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|q| {
            let steps = q["этапы"]
                .as_array()
                .cloned()
                .unwrap_or_default()
                .iter()
                .filter(|x| matches!(txt(&x["статус"]).as_str(), "текущий" | "ожидает"))
                .take(4)
                .map(|x| {
                    format!(
                        "{} {}",
                        if txt(&x["статус"]) == "текущий" {
                            "▶"
                        } else {
                            "▫"
                        },
                        txt(&x["текст"])
                    )
                })
                .collect::<Vec<_>>()
                .join("\n");
            fact(
                format!("{} · {}", txt(&q["название"]), status(q)),
                [txt(&q["описание"]), steps]
                    .iter()
                    .filter(|x| !x.is_empty())
                    .cloned()
                    .collect::<Vec<_>>()
                    .join("\n"),
            )
        })
        .collect();
    let n = quests.len();
    group(
        &mut out,
        "log.quests",
        tr("gm_sheet_quests"),
        n.to_string(),
        if quests.is_empty() {
            vec![sub(tr("gm_sheet_no_quests"))]
        } else {
            quests
        },
    );
    let clues: Vec<SheetRow> = st["clues"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .rev()
        .take(12)
        .map(|c| {
            fact(
                format!("{} · {}", txt(&c["название"]), status(c)),
                format!("{}\n{}", txt(&c["описание"]), crate::game_extra::clue_source(c)),
            )
        })
        .collect();
    let n = clues.len();
    group(
        &mut out,
        "log.clues",
        tr("gm_sheet_clues"),
        n.to_string(),
        clues,
    );
    let factions: Vec<SheetRow> = st["factions"]
        .as_object()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|(name, f)| {
            fact(
                name,
                format!(
                    "{} {}/100 · {} {}\n{}",
                    tr("gm_sheet_influence"),
                    txt(&f["влияние"]),
                    tr("gm_sheet_attitude"),
                    txt(&f["отношение"]),
                    txt(&f["цель"])
                ),
            )
        })
        .collect();
    let n = factions.len();
    group(&mut out, "log.factions", tr("gm_sheet_factions"), n.to_string(), factions);
    let chron: Vec<SheetRow> = st["chronicle"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .rev()
        .take(10)
        .map(|x| line(txt(x)))
        .collect();
    let n = chron.len();
    group(
        &mut out,
        "log.chronicle",
        tr("gm_sheet_recent"),
        n.to_string(),
        chron,
    );
    let lines = crate::game_journal::lines(st);
    let n = lines.len();
    let mut log = Vec::new();
    let mut nav = Vec::new();
    for (newer, direction, label) in [
        (false, "older", "gm_log_older"),
        (true, "newer", "gm_log_newer"),
    ] {
        if crate::game_journal::Request::new(st, newer).is_some() {
            nav.push(tile("", tr(label), "", "journal_page", direction, false));
        }
    }
    btn_rows(&mut log, nav, 2);
    log.extend(lines.iter().map(line));
    group(&mut out, "log.log", tr("gm_sheet_log"), n.to_string(), log);
    out
}

fn tab_systems(st: &Value) -> Vec<SheetRow> {
    let mut out = Vec::new();
    let season = &st["season_control"];
    if let Some(options) = season["options"].as_array() {
        out.push(sub(format!("{} · {}", txt(&season["title"]), txt(&season["current"]))));
        let buttons = options.iter().map(|item| {
            let data = serde_json::json!({"action":"season_set","value":item["key"]});
            tile("", txt(&item["label"]), "", "actjson", data.to_string(), false)
        }).collect();
        btn_rows(&mut out, buttons, 2);
    }
    for (i, g) in st["systems"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .enumerate()
    {
        let items = g["items"].as_array().cloned().unwrap_or_default();
        let free: Vec<&Value> = items
            .iter()
            .filter(|it| it["locked"].as_bool() != Some(true))
            .collect();
        let on = free
            .iter()
            .filter(|it| it["on"].as_bool() == Some(true))
            .count();
        let rows: Vec<SheetRow> = items
            .iter()
            .map(|it| {
                if it["locked"].as_bool() == Some(true) {
                    sub(format!("⛔ {} — выключено глобально", txt(&it["label"])))
                } else {
                    row(
                        "toggle",
                        txt(&it["label"]),
                        "",
                        if it["on"].as_bool() == Some(true) {
                            1.0
                        } else {
                            0.0
                        },
                        "system_toggle",
                        txt(&it["name"]),
                    )
                }
            })
            .collect();
        group(
            &mut out,
            &format!("sys.{i}"),
            txt(&g["title"]),
            format!("{on}/{}", free.len()),
            rows,
        );
    }
    out.push(sub(
        "Выключенная система не пишет карточек, не тикает по времени и не слушает записи.",
    ));
    out
}

pub static DEBUG_OUT: Mutex<String> = Mutex::new(String::new());

fn tab_debug(st: &Value) -> Vec<SheetRow> {
    let mut out = vec![line(format!(
        "{}{}{}",
        txt(&st["title"]),
        if txt(&st["hero"]["name"]).is_empty() {
            String::new()
        } else {
            format!(" · {}", txt(&st["hero"]["name"]))
        },
        if txt(&st["era"]).is_empty() {
            String::new()
        } else {
            format!(" · {}", txt(&st["era"]))
        }
    ))];
    let info = &st["diagnostics"];
    if let Some(t) = info["turns"].as_i64() {
        out.push(sub(format!(
            "Ходов в трассе: {t} · вызовов инструментов: {}",
            info["calls"].as_i64().unwrap_or(0)
        )));
    }
    let list = |v: &Value| {
        v.as_array()
            .cloned()
            .unwrap_or_default()
            .iter()
            .map(|x| line(format!("· {}", txt(x))))
            .collect::<Vec<_>>()
    };
    let gaps = list(&info["gaps"]);
    let n = gaps.len();
    group(
        &mut out,
        "debug.gaps",
        "Пробелы в записях",
        n.to_string(),
        if gaps.is_empty() {
            vec![sub("Пробелов нет (или диагностика не запрошена).")]
        } else {
            gaps
        },
    );
    let pend = list(&info["pending"]);
    let n = pend.len();
    group(
        &mut out,
        "debug.pending",
        "Заметки ведущей",
        n.to_string(),
        if pend.is_empty() {
            vec![sub("Заметок нет.")]
        } else {
            pend
        },
    );
    let man = &info["manifest"];
    if man.is_object() && !man.as_object().unwrap().is_empty() {
        let mut mrows: Vec<SheetRow> = Vec::new();
        let missing: Vec<String> = man["shelves_missing"]
            .as_array()
            .cloned()
            .unwrap_or_default()
            .iter()
            .map(txt)
            .collect();
        if missing.is_empty() {
            mrows.push(line("· полки: у всех модулей с кнопками полка есть"));
        } else {
            for m in &missing {
                mrows.push(line(format!("· модуль без полки: {m}")));
            }
        }
        let dupes: Vec<String> = man["words_dupes"]
            .as_array()
            .cloned()
            .unwrap_or_default()
            .iter()
            .map(txt)
            .collect();
        if dupes.is_empty() {
            mrows.push(line("· слова записей: столкновений нет"));
        } else {
            for d in &dupes {
                mrows.push(line(format!("· слова: {d}")));
            }
        }
        let cap = man["card_cap"].as_i64().unwrap_or(0);
        if cap > 0 {
            mrows.push(line(format!("· потолок карточки знакомого: {cap} знаков")));
        }
        let n = mrows.len();
        group(&mut out, "debug.manifest", "Манифест", n.to_string(), mrows);
    }
    let clocks: Vec<SheetRow> = st["clocks"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|c| {
            line(format!(
                "{} · {}/{}{}",
                txt(&c["name"]),
                c["filled"].as_i64().unwrap_or(0),
                c["size"].as_i64().unwrap_or(0),
                if c["done"].as_bool() == Some(true) {
                    " · наступила"
                } else {
                    ""
                }
            ))
        })
        .collect();
    let n = clocks.len();
    group(
        &mut out,
        "debug.clocks",
        "Угрозы",
        n.to_string(),
        if clocks.is_empty() {
            vec![sub("Угроз нет.")]
        } else {
            clocks
        },
    );
    let dbg: Vec<SheetTile> = st["hero"]["debug"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|c| {
            tile(
                "",
                txt(&c["label"]),
                "",
                "actjson",
                serde_json::json!({ "action": "diagnostic", "key": txt(&c["key"]), "_dump": true })
                    .to_string(),
                false,
            )
        })
        .collect();
    let n = dbg.len();
    let mut rows = Vec::new();
    crate::master::pack(&mut rows, dbg, 0, 420.0);
    group(
        &mut out,
        "debug.dumps",
        "Состояние систем",
        n.to_string(),
        rows,
    );
    let dump = DEBUG_OUT.lock().unwrap().clone();
    if !dump.is_empty() {
        let mut r = row("pre", "", "", 0.0, "", "");
        r.text = s(dump);
        out.push(r);
    }
    out
}

pub fn build_tabs(st: &Value) -> Vec<SheetTab> {
    let hero = &st["hero"];
    vec![
        SheetTab {
            title: s(if hero["male"].as_bool() == Some(true) {
                tr("gm_sheet_hero")
            } else {
                tr("gm_sheet_heroine")
            }),
            rows: model(tab_hero(st)),
        },
        SheetTab {
            title: s(tr("gm_sheet_wardrobe")),
            rows: model(tab_closet(st)),
        },
        SheetTab {
            title: s(tr("gm_sheet_items")),
            rows: model(tab_inventory(st)),
        },
        SheetTab {
            title: s(tr("gm_sheet_world")),
            rows: model(tab_world(st)),
        },
        SheetTab {
            title: s(tr("gm_sheet_phone")),
            rows: model(tab_messages(st)),
        },
        SheetTab {
            title: s(tr("gm_sheet_edit")),
            rows: model(tab_edit(st)),
        },
        SheetTab {
            title: s(tr("gm_sheet_canon")),
            rows: model(tab_canon(st)),
        },
        SheetTab {
            title: s(tr("journal")),
            rows: model(tab_log(st)),
        },
        SheetTab {
            title: s(tr("gm_sheet_rules")),
            rows: model(tab_systems(st)),
        },
        SheetTab {
            title: s(tr("gm_sheet_debug")),
            rows: model(tab_debug(st)),
        },
    ]
}

#[cfg(test)]
mod bar_tests {
    #[test]
    fn telegram_bars_become_values() {
        assert_eq!(
            super::text_bar("💋 ▰▰▱▱▱▱▱▱▱▱ 16 желание"),
            Some(("желание".into(), 16.0))
        );
        assert_eq!(super::text_bar("просто строка"), None);
    }
}

#[cfg(test)]
mod campaign_panels {
    #[test]
    fn journal_shows_only_reachable_directions() {
        let key = "log.log";
        let closed = !is_open(key);
        if closed { toggle(key); }
        let mut st = json!({"journal_revision": 42, "journal_before": 27, "log": ["First"]});
        let directions = |st: &Value| {
            let mut args = Vec::new();
            for row in tab_log(st) {
                if row.kind == "btnrow" {
                    for i in 0..row.tiles.row_count() {
                        args.push(row.tiles.row_data(i).unwrap().arg.to_string());
                    }
                }
            }
            args
        };
        assert_eq!(directions(&st), ["older"]);
        st["journal_trail"] = json!([27]);
        st["journal_before"] = json!(12);
        assert_eq!(directions(&st), ["older", "newer"]);
        st["journal_before"] = json!(0);
        assert_eq!(directions(&st), ["newer"]);
        if closed { toggle(key); }
    }

    #[test]
    fn offline_scene_guide_follows_the_hero() {
        let mut st = json!({"hero":{"name":"Kai"}, "assistant":{
            "stamp":"41.5","btn_ask":"Ask","btn_table":"Propose","ask_scene":"Question",
            "table_scene":"Action", "guide":{"title":"Scene guidance","lines":["Help Kai","Recover the beacon"]}
        }});
        let key = "hero.guide";
        if is_open(key) { toggle(key); }
        let rows = tab_hero(&st);
        assert!(rows.iter().any(|r| r.label == "Scene guidance"));
        assert!(!rows.iter().any(|r| r.label == "Help Kai"));
        toggle(key);
        let rows = tab_hero(&st);
        assert!(rows.iter().any(|r| r.label == "Help Kai"));
        assert!(rows.iter().any(|r| r.label == "Recover the beacon"));
        st["assistant"].as_object_mut().unwrap().remove("guide");
        let rows = tab_hero(&st);
        assert!(!rows.iter().any(|r| r.label == "Scene guidance" || r.label == "Help Kai"));
        toggle(key);
    }

    #[test]
    fn assistant_binds_the_hero_snapshot_and_review_token() {
        let mut st = json!({"hero":{"name":"Kai"}, "revision":7, "assistant":{
            "stamp":"41.5","btn_ask":"Ask","btn_table":"Propose","ask_scene":"Question",
            "table_scene":"Action", "table_apply":"Confirm","table_discard":"Cancel",
            "pending":{"token":"review1","summary":"For Iris\nCompass"}
        }});
        let rows = tab_hero(&st);
        assert!(rows.iter().any(|r| r.label.contains("Compass")));
        let buttons = rows.iter().find(|r| r.kind=="btnrow" && r.tiles.row_data(0).is_some_and(|t| t.arg.contains("review1"))).unwrap();
        for (i,action) in ["table_accept","table_cancel"].iter().enumerate() {
            let command: Value = serde_json::from_str(&buttons.tiles.row_data(i).unwrap().arg).unwrap();
            assert_eq!(command, json!({"action":action, "token":"review1", "hero":"Kai", "stamp":"41.5"}));
        }
        st["assistant"].as_object_mut().unwrap().remove("pending");
        if !is_open("hero.assistant") { toggle("hero.assistant"); }
        let rows = tab_hero(&st);
        for action in ["table_ask","table_propose"] {
            let input=rows.iter().find(|r|r.kind=="input" && r.arg.contains(action)).unwrap();
            let command: Value = serde_json::from_str(&input.arg).unwrap();
            assert_eq!(command, json!({"action":action,"hero":"Kai","text":"$v","stamp":"41.5"}));
        }
        toggle("hero.assistant");
    }

    #[test]
    fn appraised_item_sale() {
        if !is_open("inv.предмет") { toggle("inv.предмет"); }
        let mut st = json!({"hero":{"name":"Mira","items":[
            {"name":"Blue ring","count":1,"sell_label":"Sell · 9 USD"}
        ]}});
        let rows = tab_inventory(&st);
        assert!(rows.iter().any(|r| r.label.contains("Blue ring") && r.action == "sell_item" && r.arg == "Blue ring"));
        st["combat"] = json!(true);
        st["whose_turn"] = json!("Mira");
        assert!(!tab_inventory(&st).iter().any(|r| r.action == "sell_item"));
    }

    #[test]
    fn inventory_uses_server_rules_for_consumption() {
        for id in ["inv.еда", "inv.ключ", "inv.расходник"] {
            if !is_open(id) { toggle(id); }
        }
        let mut st = json!({"hero":{"name":"Mira","items":[
            {"name":"Apple", "kind":"еда", "category":"Food", "count":2, "usable":true, "effect":"Hunger −40"},
            {"name":"Pass", "kind":"ключ", "category":"Keys", "count":1, "usable":false},
            {"name":"Salt", "kind":"расходник", "count":2, "usable":false}
        ]},"things":{"Salt":{"about":"Craft material"}}});
        let rows = tab_inventory(&st);
        assert!(rows.iter().any(|r| r.label == "Food" && r.arg == "inv.еда"));
        assert!(rows.iter().any(|r| r.label.contains("Hunger −40") && r.arg == "Apple" && r.action == "use"));
        assert_eq!(rows.iter().filter(|r| r.action == "use").count(), 1);
        st["combat"] = json!(true);
        st["whose_turn"] = json!("Kai");
        assert!(!tab_inventory(&st).iter().any(|r| r.action == "use"));
        st["ended"] = json!(true);
        st["combat"] = json!(false);
        assert!(!tab_inventory(&st).iter().any(|r| r.action == "use"));
    }

    use super::*;
    use serde_json::json;
    use slint::Model;

    #[test]
    fn housing_uses_the_current_hero_and_disables_unaffordable_offers() {
        for id in ["inv.housing", "inv.house.0"] {
            if !is_open(id) { toggle(id); }
        }
        let st = json!({"hero":{"name":"Iris"},"residence":{
            "title":"Home","summary":"Savings 200",
            "groups":[{"key":"d0","title":"Harbour","items":[
                {"key":"c1","title":"Studio","detail":"Kitchen","label":"Rent","enabled":true},
                {"key":"c2","title":"Suite","detail":"Terrace","label":"Rent","enabled":false}
            ]}]
        }});
        let rows = tab_inventory(&st);
        assert!(rows.iter().any(|r| r.label == "Suite"));
        let commands: Vec<_> = rows.iter().filter(|r| r.action == "actjson").collect();
        assert_eq!(commands.len(), 1);
        let payload: Value = serde_json::from_str(&commands[0].arg).unwrap();
        assert_eq!(payload,json!({"action":"home_move","hero":"Iris","section":"d0",
            "choice":"c1","_play":true}));
        assert!(!tab_inventory(&json!({})).iter().any(|r| r.arg=="inv.housing"));
        toggle("inv.house.0");
        toggle("inv.housing");
    }

    #[test]
    fn npc_transfer_rows_bind_hero_item_and_current_recipient() {
        let mut st = json!({"hero":{"name":"Kai"},"bag":{"Ticket":1,"Map":0},
            "handoff":{"title":"Give","confirm":"Confirm",
                "recipients":[{"name":"Alice","token":"target-key"}]}});
        for id in ["inv.handoff", "inv.handoff.target-key"] {
            if !is_open(id) { toggle(id); }
        }
        let rows = tab_inventory(&st);
        let commands: Vec<_> = rows.iter().filter(|r| r.action == "actjson").collect();
        assert_eq!(commands.len(), 1);
        let request: Value = serde_json::from_str(&commands[0].arg).unwrap();
        assert_eq!(request, json!({"action":"handoff_move","hero":"Kai",
            "item":"Ticket","target":"target-key","_play":true}));
        assert!(commands[0].label.contains("Ticket"));
        assert!(commands[0].label.contains("Alice"));
        st["handoff"] = json!({});
        assert!(!tab_inventory(&st).iter().any(|r| r.arg == "inv.handoff"));
        toggle("inv.handoff.target-key");
        toggle("inv.handoff");
    }

    #[test]
    fn leisure_rows_bind_hero_and_offer_and_hide_unavailable_stakes() {
        let id = "inv.leisure";
        if !is_open(id) { toggle(id); }
        let mut st = json!({"hero":{"name":"Kai"}, "leisure":{
            "labels":{"title":"Leisure","rules":"In-game funds only","available":"Available",
                      "stake":"Stake","cards":"Cards","lottery":"Lottery"},
            "games":["cards","lottery"],"tag":"turn-key","unit":"JPY","available":12,"last":"Kai won"
        }});
        let rows = tab_inventory(&st);
        assert!(rows.iter().any(|r| r.label == "Kai won"));
        let inputs: Vec<_> = rows.iter().filter(|r| r.kind == "input").collect();
        assert_eq!(inputs.len(), 2);
        assert_eq!(inputs[0].value, "Cards");
        let command: Value = serde_json::from_str(&inputs[0].arg).unwrap();
        assert_eq!(command, json!({"action":"leisure","operation":"cards","amount":"$v",
            "hero":"Kai","tag":"turn-key","_play":true}));
        st["leisure"]["available"] = json!(0);
        assert!(!tab_inventory(&st).iter().any(|r| r.kind == "input"));
        assert!(!tab_inventory(&json!({})).iter().any(|r| r.arg == id));
        toggle(id);
    }

    #[test]
    fn banking_actions_bind_the_selected_hero_and_only_show_offered_operations() {
        let id = "inv.banking";
        if !is_open(id) { toggle(id); }
        let state = json!({"hero":{"name":"Kai"}, "banking":{
            "title":"Wallet", "summary":"Account 19", "terms":"Interest",
            "statement":["Deposit · 19"],
            "operations":[{"key":"withdraw", "label":"Withdraw", "hint":"1–19"}]
        }});
        let rows = tab_inventory(&state);
        assert!(rows.iter().any(|r| r.label == "Account 19"));
        assert!(rows.iter().any(|r| r.label == "Deposit · 19"));
        let inputs: Vec<_> = rows.iter().filter(|r| r.kind == "input").collect();
        assert_eq!(inputs.len(), 1);
        assert_eq!(inputs[0].value, "Withdraw");
        let command: Value = serde_json::from_str(&inputs[0].arg).unwrap();
        assert_eq!(command, json!({"action":"bank_move","operation":"withdraw",
            "amount":"$v","hero":"Kai","_play":true}));
        assert!(!tab_inventory(&json!({})).iter().any(|r| r.arg == id));
        toggle(id);
    }

    #[test]
    fn crafted_materials_are_counted_without_a_fake_use_button() {
        let id = "inv.расходник";
        if !is_open(id) { toggle(id); }
        let rows = tab_inventory(&json!({"hero":{"items":[
            {"name":"Map", "kind":"расходник", "count":2},
            {"name":"ration", "kind":"расходник", "count":3}
        ]}, "workshop":{"materials":[{"name":"ration","label":"Food"}]}}));
        assert!(rows.iter().any(|r| r.label == "Map × 2" && r.action.is_empty()));
        assert!(rows.iter().any(|r| r.label == "Food × 3" && r.action == "use" && r.arg == "ration"));
        toggle(id);
    }

    #[test]
    fn workshop_targets_selected_hero_and_skips_unavailable_recipes() {
        let mut state = json!({"hero":{"name":"Iris"}, "workshop":{
            "title":"Workshop", "make":"Make", "hint":"Recipe", "add":"Save",
            "recipes":[{"name":"Kit", "summary":"Ration 2/2", "ready":true},
                       {"name":"Map", "summary":"Paper 0/1", "ready":false}]}});
        let id = "inv.workshop";
        if !is_open(id) { toggle(id); }
        let rows = tab_inventory(&state);
        let actions: Vec<_> = rows.iter().filter(|r| r.action == "actjson")
            .filter_map(|r| serde_json::from_str::<Value>(&r.arg).ok()).collect();
        assert!(rows.iter().any(|r| r.kind == "fact" && r.label == "Map" && r.value == "Paper 0/1"));
        assert!(actions.iter().any(|v| v["action"] == "workshop_make" &&
            v["hero"] == "Iris" && v["item"] == "Kit" && v["_play"] == true));
        assert!(!actions.iter().any(|v| v["item"] == "Map"));
        assert!(actions.iter().any(|v| v["action"] == "workshop_add" && v["recipe"] == "$v"));
        state["workshop"] = Value::Null;
        assert!(!tab_inventory(&state).iter().any(|r| r.arg == id));
        toggle(id);
    }

    #[test]
    fn diary_selected_sheet_controls() {
        let mut st = json!({"hero":{"name":"Jo","hp":4,"hp_max":5},
            "diary":{"enabled":false, "labels":{"title":"Diary","start":"Begin","write":"Write",
                "clear":"Reset","confirm":"Really?","compare":"Changes","saved":"Saved"}}});
        let open = is_open("diary");
        if !open { toggle("diary"); }
        let start = tab_hero(&st);
        st["diary"]["enabled"] = json!(true);
        st["diary"]["entries"] = json!(["Day 1 · Quay 8"]);
        st["diary"]["comparison"] = json!(["Focus: 14 → 47"]);
        let active = tab_hero(&st);
        st["ended"] = json!(true);
        let ended = tab_hero(&st);
        if !open { toggle("diary"); }
        assert!(start.iter().flat_map(|r| r.tiles.iter()).any(|t|
            t.title == "Begin" && t.action == "edit" && t.arg.contains("diary_start")));
        assert!(active.iter().any(|r| r.action == "edittext" && r.arg == "diary_write|value"));
        assert!(active.iter().any(|r| r.label == "Focus: 14 → 47"));
        assert!(ended.iter().any(|r| r.label == "Day 1 · Quay 8"));
        assert!(!ended.iter().any(|r| r.arg.starts_with("diary_write")));
    }

    #[test]
    fn seasonal_actions_use_stable_codes_and_localized_titles() {
        let mut st = json!({
            "season_control":{"title":"Seasons","current":"Summer","options":[
                {"key":"winter","label":"Winter"},{"key":"calendar","label":"Reset"}
            ]},
            "hero":{"hp":7,"wardrobe":{"weather":{"summary":"Heat warning","actions":[
                {"op":"weather_wear","label":"Dress for summer"}
            ]}}}
        });
        let find = |rows: Vec<SheetRow>, title: &str| {
            rows.iter().flat_map(|r| r.tiles.iter()).find(|t| t.title == title)
                .map(|t| {
                    assert_eq!(t.action, "actjson");
                    serde_json::from_str::<Value>(t.arg.as_str()).unwrap()
                })
        };
        assert_eq!(find(tab_systems(&st), "Reset"), Some(json!({"action":"season_set","value":"calendar"})));
        assert_eq!(find(tab_closet(&st), "Dress for summer"), Some(json!({"action":"wardrobe","op":"weather_wear"})));
        st["combat"] = json!(true);
        assert!(find(tab_closet(&st), "Dress for summer").is_none());
    }

    #[test]
    fn closet_only_offers_available_operations_to_the_current_hero() {
        let mut state = json!({"hero":{"hp":7,"wardrobe":{
            "near":true,"labels":{"save":"Save now","delete":"Forget","wear":"Wear it"},
            "can_save":true,"looks":{"items":[{"name":"Blue","available":true}]},
            "operations":["wear"]
        }}});
        let expand = !is_open("closet.looks");
        if expand { toggle("closet.looks"); }
        let rows = tab_closet(&state);
        state["hero"]["wardrobe"]["operations"] = json!([]);
        let restricted = tab_closet(&state);
        state["hero"]["wardrobe"].as_object_mut().unwrap().remove("operations");
        let legacy = tab_closet(&state);
        if expand { toggle("closet.looks"); }
        assert!(rows.iter().any(|r| r.value == "Wear it"));
        assert!(!rows.iter().any(|r| r.arg == "save_look|name"));
        assert!(!rows.iter().flat_map(|r| r.tiles.iter()).any(|t| t.title == "Forget"));
        assert!(!restricted.iter().any(|r| r.value == "Wear it"));
        assert!(legacy.iter().any(|r| r.action == "edittext" && r.arg == "save_look|name"));
    }

    #[test]
    fn closet_uses_party_labels_and_binds_laundry_to_item_name() {
        let mut state = json!({"hero":{"hp":7,"wardrobe":{
            "near":true,"labels":{"remove":"Take off","worn":"Worn here","wash":"Wash now","storage":"Stored"},
            "worn":[{"name":"Old coat","slot":"top","warning":"Creased","dirty":true},
                    {"name":"Seal","slot":"neck","locked":true}]
        }}});
        let rows = tab_closet(&state);
        assert!(rows.iter().any(|r| r.label == "Worn here"));
        assert!(
            rows.iter()
                .any(|r| r.text == "Creased" && r.value == "Take off")
        );
        assert!(!rows.iter().any(|r| r.arg == "Seal" && r.action == "unwear"));
        let wash = rows
            .iter()
            .flat_map(|r| r.tiles.iter())
            .find(|r| r.title == "Wash now")
            .unwrap();
        assert_eq!(wash.action, "actjson");
        assert_eq!(
            serde_json::from_str::<Value>(wash.arg.as_str()).unwrap(),
            json!({"action":"launder","value":"Old coat"})
        );
        state["hero"]["wardrobe"]["near"] = json!(false);
        assert!(
            !tab_closet(&state)
                .iter()
                .flat_map(|r| r.tiles.iter())
                .any(|r| r.title == "Wash now")
        );
    }

    #[test]
    fn localized_hygiene_keeps_inverse_alarm() {
        let state = json!({"hero":{"name":"Jo","hp":4,"hp_max":5,
            "needs":[{"name":"гигиена","label":"Hygiene","value":12},
                {"name":"жажда","label":"Thirst","value":12}]}});
        let open = is_open("needs");
        if !open { toggle("needs"); }
        let rows = tab_hero(&state);
        if !open { toggle("needs"); }
        assert!(rows.iter().any(|r| r.label == "Hygiene" && r.kind == "bar-alarm"));
        assert!(rows.iter().any(|r| r.label == "Thirst" && r.kind == "bar"));
        assert_eq!(rows[0].label, tr("gm_hero_health"));
    }

    #[test]
    fn theme_answers_target_the_current_offer() {
        let history = json!({"theme_offer":{"key":"storm","label":"Old"}});
        let mut st = json!({"revision":8, "party":"bay"});
        assert!(crate::game_extra::cards(&st, &history).is_empty());
        st["theme_offer"] = json!({"key":"trade","label":"Trade","question":"Enable trade?",
            "yes":"Enable","no":"Skip","about":"Shop","title":"Narrator"});
        let rows = crate::game_extra::cards(&st, &history);
        assert_eq!(rows[0].label, "Enable trade?");
        for (i, tile) in rows[0].tiles.iter().enumerate() {
            let cmd: Value = serde_json::from_str(&tile.arg).unwrap();
            assert_eq!(cmd["value"], "trade");
            assert_eq!(cmd["yes"], 1 - i);
        }
        assert_eq!(rows[0].tiles.row_count(), 2);
    }

    #[test]
    fn album_requires_a_backend_and_opens_by_frame_id() {
        let mut state = json!({"hero":{"name":"Kai"}});
        assert!(!tab_hero(&state).iter().any(|r| r.tiles.iter().any(|t| t.action == "portrait")));
        state["album"] = json!({"open":"View","portrait_label":"Portrait",
            "scene_label":"Scene","refresh":"Reload","frames":[
                {"id":"frame1","label":"Kai","turn":3}
            ]});
        if !is_open("frames") { toggle("frames"); }
        let rows = tab_hero(&state);
        assert!(rows.iter().any(|r| r.action == "open_frame" && r.arg == "frame1"));
        assert!(rows.iter().any(|r| r.tiles.iter().any(|t| t.action == "scene_frame")));
        toggle("frames");
    }

    #[test]
    fn clinic_uses_the_selected_hero_and_never_offers_an_empty_panel() {
        let mut state = json!({"place":{"name":"Port"}, "clinic":{
            "actions":[{"key":"hospital","label":"Treat"}],
            "hosp":[{"key":"admit 2","label":"Two days"}]}});
        let id = "world.clinic";
        let rows = tab_world(&state);
        assert!(rows.iter().any(|r| r.arg == id && !r.label.contains("()")));
        if !is_open(id) { toggle(id); }
        let commands: Vec<_> = tab_world(&state).iter()
            .flat_map(|r| r.tiles.iter())
            .filter_map(|t| serde_json::from_str::<Value>(&t.arg).ok())
            .filter(|v| v["action"] == "clinic")
            .map(|v| txt(&v["what"])).collect();
        assert_eq!(commands, ["hospital", "admit 2"]);
        state["clinic"] = json!({"actions":[], "hosp":[]});
        assert!(!tab_world(&state).iter().any(|r| r.arg == id));
        state["clinic"] = json!({"status":"Recovery","remaining":"00:01",
            "wait":{"minutes":1,"label":"Discharge","quote":"one"}});
        let rows = tab_world(&state);
        assert!(rows.iter().any(|r| r.label.contains("Recovery")));
        assert!(rows.iter().any(|r| r.label.contains("00:01")));
        assert!(rows.iter().flat_map(|r|r.tiles.iter()).any(|t|t.action=="clinic_apply" && t.title=="Discharge"));
        state["clinic"] = json!({"hosp":[{"key":"admit 1","debt":20,"quote":"price","label":"Admit"}]});
        assert!(tab_world(&state).iter().flat_map(|r|r.tiles.iter()).any(|t|t.action=="clinic_review" && t.title=="Admit"));
        toggle(id);
    }

    #[test]
    fn active_wallet_wins_over_history_and_stale_goods_disappear() {
        let history = json!({"shop_card":{"shop":"Old", "money":"900", "open":true,
            "goods":[{"item":"Key","price":"9"}]}});
        let mut state = json!({"revision":4,"hero":{"name":"Jo"},
            "shop_card":{"shop":"Pier","money":"42","open":true,
            "goods":[{"item":"Tea","price":"3"}]}});
        if !is_open("shop") { toggle("shop"); }
        let rows = crate::game_extra::cards(&state, &history);
        assert!(rows.iter().any(|r| r.label.contains("Pier") && r.value.contains("42")));
        let buy = rows.iter().flat_map(|r| r.tiles.iter())
            .find(|t| t.action == "actjson").unwrap();
        let cmd: Value = serde_json::from_str(&buy.arg).unwrap();
        assert_eq!(cmd["item"], "Tea");
        assert_eq!(cmd["shop"], "Pier");
        assert_eq!(cmd["action"], "shop_buy");
        assert_eq!(cmd["hero"], "Jo");
        assert!(cmd.get("price").is_none());
        state["shop_card"]["money"] = json!("2");
        let rows = crate::game_extra::cards(&state, &history);
        let tea = rows.iter().find(|r| r.label == "Tea").unwrap();
        assert_eq!(tea.tiles.row_count(), 0);
        assert_eq!(tea.text, tr("gm_sheet_insufficient"));
        state.as_object_mut().unwrap().remove("shop_card");
        assert!(!crate::game_extra::cards(&state, &history).iter().any(|r| r.arg == "shop"));
        toggle("shop");
    }

    #[test]
    fn world_shows_only_current_errands_and_preserves_the_shop_name() {
        let st = json!({
            "actions":["shop", "try"],
            "place":{"name":"Port","errands_ok":false},
            "nearby_stores":[{"shop":"North Pier", "open":true, "hours":"8-17"},
                           {"shop":"Old Town", "open":false, "hours":"9-10"}]
        });
        let group = "world.shops";
        if !is_open(group) { toggle(group); }
        let rows = tab_world(&st);
        assert!(rows.iter().any(|r| r.label.contains("Old Town") && r.action.is_empty()));
        let item = rows.iter().find(|r| r.action == "actjson").unwrap();
        let cmd: Value = serde_json::from_str(&item.arg).unwrap();
        assert_eq!(cmd["action"], "shop North Pier");
        let actions: Vec<_> = rows.iter().flat_map(|r| r.tiles.iter()).map(|t| t.action.to_string()).collect();
        assert_eq!(actions, ["play:explore"]);
        toggle(group);
    }

    #[test]
    fn journal_translates_status_without_changing_player_text() {
        let state = json!({
            "quests":[{"название":"Signal", "статус":"активно",
            "этапы":[{"статус":"текущий","текст":"Visit"}]}],
            "journal_status":{"активно":"Active"}
        });
        let rows = tab_log(&state);
        assert!(rows.iter().any(|r| r.label == "Signal · Active" && r.value.contains("Visit")));
        assert!(rows.iter().any(|r| r.label == crate::labels::t("gm_sheet_quests")));
        assert_ne!(crate::labels::t("gm_sheet_quests"), "gm_sheet_quests");
    }
}
