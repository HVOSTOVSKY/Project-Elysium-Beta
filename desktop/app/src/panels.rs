
mod catalog;
mod work;
mod engineering;

use std::collections::BTreeSet;
use std::sync::Mutex;
use std::sync::atomic::{AtomicU64, Ordering};

use chrono::{Local, TimeZone};
use serde_json::{Value, json};
use slint::ComponentHandle;

use crate::daemon::{Client, enc};
use crate::game_sheet::{kv, row, sub, tile, tiles, txt};
use crate::{AppWindow, Card, CardRow, SheetRow, SheetTile, model, s};

#[derive(Default, Clone)]
struct State {
    page: i32,
    tab: i32,
    scope: String,
    filter: String,
    search: String, // Memory search result
    issues: bool,
    editing: i64, // Fact ID being edited
    open: String, // Open trace or record
    ide_dir: String,
    ide_file: String,
    ide_out: String,
    ide_job: String,
    ide_cancel_requested: bool,
    ide_selected: Vec<String>,
    ide_selection: String,
    ide_diagnostics: Value,
    ide_edit: bool,            // False for highlighted preview
    cfg_draft: Option<String>, // Unsaved changes to ely.toml
    cfg_text: bool,            // Text mode
}

static STATE: Mutex<Option<State>> = Mutex::new(None);
static REQUEST: AtomicU64 = AtomicU64::new(0);
static DATA: Mutex<Value> = Mutex::new(Value::Null);
static IDE_ROOTS: Mutex<Vec<String>> = Mutex::new(Vec::new());

fn st() -> State {
    STATE.lock().unwrap().clone().unwrap_or_default()
}

fn set(f: impl FnOnce(&mut State)) {
    f(STATE.lock().unwrap().get_or_insert_with(State::default));
}

pub fn when(at: f64) -> String {
    if at <= 0.0 {
        return String::new();
    }
    Local
        .timestamp_opt(at as i64, 0)
        .single()
        .map(|t| t.format("%d.%m %H:%M").to_string())
        .unwrap_or_default()
}

fn hhmmss(at: f64) -> String {
    Local
        .timestamp_opt(at as i64, 0)
        .single()
        .map(|t| t.format("%H:%M:%S").to_string())
        .unwrap_or_default()
}

fn entry(
    title: impl AsRef<str>,
    text: impl AsRef<str>,
    meta: impl AsRef<str>,
    pinned: bool,
    buttons: Vec<SheetTile>,
) -> SheetRow {
    let mut r = row("entry", title, meta, if pinned { 1.0 } else { 0.0 }, "", "");
    r.text = s(text);
    r.tiles = model(buttons);
    r
}

fn clickable(mut r: SheetRow, action: &str, arg: impl AsRef<str>) -> SheetRow {
    r.action = s(action);
    r.arg = s(arg);
    r
}

fn input(hint: &str, button: &str, action: &str, arg: &str) -> SheetRow {
    row("input", hint, button, 0.0, action, arg)
}

fn btn(label: &str, action: &str, arg: impl AsRef<str>) -> SheetTile {
    tile("", label, "", action, arg, false)
}

fn main_btn(label: &str, action: &str, arg: impl AsRef<str>) -> SheetTile {
    tile("", label, "", action, arg, true)
}

fn danger(label: &str, action: &str, arg: impl AsRef<str>) -> SheetTile {
    tile("danger", label, "", action, arg, false)
}

fn log(
    time: impl AsRef<str>,
    kind: impl AsRef<str>,
    text: impl AsRef<str>,
    level: f32,
    secs: f64,
) -> SheetRow {
    let mut r = row("log", time, kind, level, "", "");
    r.text = s(text);
    r.min = secs as f32;
    r
}

fn stats(list: Vec<(String, String, String, bool)>) -> SheetRow {
    let mut r = row("stats", "", "", 0.0, "", "");
    r.tiles = model(
        list.into_iter()
            .map(|(cap, val, note, hot)| tile(&cap, val, note, "", "", hot))
            .collect(),
    );
    r
}

fn textarea(
    hint: impl AsRef<str>,
    text: impl AsRef<str>,
    button: &str,
    action: &str,
    arg: impl AsRef<str>,
    height: f32,
) -> SheetRow {
    let mut r = row("textarea", hint, button, 0.0, action, arg);
    r.text = s(text);
    r.max = height;
    r
}

fn pre(text: impl AsRef<str>) -> SheetRow {
    let mut r = row("pre", "", "", 0.0, "", "");
    let t = text.as_ref();
    let cut: String = if t.chars().count() > 30_000 {
        format!(
            "{}\n…(обрезано)",
            t.chars().take(30_000).collect::<String>()
        )
    } else {
        t.to_string()
    };
    r.text = s(cut);
    r
}

fn bar(label: impl AsRef<str>, v: f64, note: impl AsRef<str>) -> SheetRow {
    row("bar", label, note, v.clamp(0.0, 1.0) as f32, "", "")
}

fn btnrow(list: Vec<SheetTile>) -> SheetRow {
    tiles("btnrow", list)
}

fn card(title: &str, note: impl AsRef<str>, rows: Vec<SheetRow>) -> Card {
    Card {
        title: s(title),
        note: s(note),
        rows: model(rows),
        stretch: 1.0,
    }
}

fn wide(mut c: Card, stretch: f32) -> Card {
    c.stretch = stretch;
    c
}

fn line(cards: Vec<Card>) -> CardRow {
    CardRow {
        cards: model(cards),
    }
}

fn scope_chips(scopes: &Value, current: &str) -> SheetRow {
    scope_rows(scopes, current, 1100.0)
        .into_iter()
        .next()
        .unwrap_or_else(|| btnrow(vec![]))
}

fn scope_rows(scopes: &Value, current: &str, width: f32) -> Vec<SheetRow> {
    let mut out = Vec::new();
    crate::master::pack(&mut out, scope_tiles(scopes, current), 0, width);
    out
}

fn scope_tiles(scopes: &Value, current: &str) -> Vec<SheetTile> {
    scopes
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|x| {
            let sc = txt(&x["scope"]);
            let label = x["label"]
                .as_str()
                .filter(|l| !l.is_empty())
                .map(str::to_string)
                .unwrap_or_else(|| sc.clone());
            tile(
                "",
                label.chars().take(42).collect::<String>(),
                "",
                "scope",
                &sc,
                sc == current,
            )
        })
        .collect()
}

fn pick_scope(scopes: &Value) -> String {
    let cur = st().scope;
    let list = scopes.as_array().cloned().unwrap_or_default();
    if list.iter().any(|x| txt(&x["scope"]) == cur) {
        return cur;
    }
    let first = list
        .iter()
        .map(|x| txt(&x["scope"]))
        .find(|s| s != "default")
        .or_else(|| list.first().map(|x| txt(&x["scope"])))
        .unwrap_or_else(|| "default".into());
    set(|x| x.scope = first.clone());
    first
}

fn fetch(client: &Client, state: &State) -> Value {
    let get = |p: &str| client.get(p).unwrap_or_else(|e| json!({ "error": e }));
    match (state.page, state.tab) {
        (6, 7) => json!({ "catalog": get("/api/plugins") }),
        (5, 0) | (5, 3) => json!({ "memory": get("/api/memory") }),
        (5, 1) => json!({ "garden": get("/api/garden") }), // The field is rendered by garden.rs.
        (5, 2) => json!({ "will": get("/api/will") }),
        (5, 4) => json!({ "habits": get("/api/habits") }),
        (5, 5) => json!({ "traits": get("/api/traits") }),
        (5, 6) => json!({ "goals": get("/api/goals") }),
        (5, 7) => json!({ "tasks": get("/api/tasks") }),
        (5, 8) => json!({ "work": get("/api/work") }),
        (6, 0) => {
            json!({ "pulse": get("/api/pulse"), "feed": get("/api/feed?after=0"), "status": get("/api/status"), "queue": get("/api/queue"), "today": get("/api/today") })
        }
        (6, 2) => json!({ "doctor": get("/api/doctor"), "health": get("/api/health") }),
        (6, 3) => {
            let mut v = json!({ "traces": get("/api/traces") });
            if !state.open.is_empty() {
                v["turn"] = get(&format!("/api/traces?turn={}", enc(&state.open)));
            }
            v
        }
        (6, 4) => json!({ "skills": get("/api/skills") }),
        (6, 5) => {
            let mut v = json!({ "journal": get("/api/journal") });
            if !state.open.is_empty() {
                v["session"] = get(&format!("/api/journal?session={}", enc(&state.open)));
            }
            if !state.filter.is_empty() {
                v["found"] = get(&format!("/api/journal/search?q={}", enc(&state.filter)));
            }
            v
        }
        (6, 6) => {
            json!({ "flags": get("/api/flags"), "settings": get("/api/settings"), "avatar": get("/api/avatar/settings") })
        }
        (4, 1) => {
            let project = get("/api/project");
            let git: Vec<Value> = project["repos"]
                .as_array()
                .cloned()
                .unwrap_or_default()
                .iter()
                .map(|r| {
                    let mut g = get(&format!("/api/ide/git?root={}", enc(&txt(&r["path"]))));
                    g["root"] = r["path"].clone();
                    g["name"] = r["name"].clone();
                    g
                })
                .collect();
            let mut v = json!({ "project": project, "git": git, "tree": get(&format!("/api/ide/tree?path={}", enc(&state.ide_dir))) });
            if !state.ide_file.is_empty() {
                v["file"] = get(&format!("/api/ide/file?path={}", enc(&state.ide_file)));
                let root = txt(&v["file"]["root"]);
                if !root.is_empty()
                    && !v["git"]
                        .as_array()
                        .map(|a| a.iter().any(|g| txt(&g["root"]) == root))
                        .unwrap_or(false)
                {
                    let mut g = get(&format!("/api/ide/git?root={}", enc(&root)));
                    g["root"] = json!(root);
                    g["name"] = json!(root.rsplit('/').next().unwrap_or(&root));
                    if let Some(rows) = v["git"].as_array_mut() {
                        rows.push(g);
                    }
                }
            }
            v
        }
        (4, 2) => json!({ "design": get("/api/design") }),
        (4, 3) => {
            let mut v = json!({ "lab": get("/api/lab"), "selfdev": get("/api/selfdev") });
            if let Some(id) = state.open.strip_prefix("sd_diff:") {
                v["sd_diff"] = client
                    .post("/api/selfdev", json!({ "action": "diff", "id": id }))
                    .unwrap_or_else(|e| json!({ "diff": e }));
            }
            v
        }
        _ => Value::Null,
    }
}

pub fn open(app: &AppWindow, client: &Client, page: i32, tab: i32) {
    let same = {
        let x = st();
        x.page == page && x.tab == tab
    };
    if !same {
        GARDEN_PICTURE.fetch_add(1, Ordering::Relaxed);
        GARDEN_SOURCE.stop();
        app.set_garden_playing(false);
        set(|x| {
            x.page = page;
            x.tab = tab;
            x.issues = false;
            x.open.clear();
            x.filter.clear();
            x.editing = 0;
            x.search.clear();
        });
        app.set_panel_rows(model(Vec::new()));
    }
    reload(app, client);
}

pub fn reload(app: &AppWindow, client: &Client) {
    let x = st();
    let request = REQUEST.fetch_add(1, Ordering::Relaxed) + 1;
    app.set_panel_loading(true);
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let data = fetch(&client, &x);
        let _ = weak.upgrade_in_event_loop(move |app| {
            let now = st();
            if request != REQUEST.load(Ordering::Relaxed) || now.page != x.page || now.tab != x.tab
            {
                return;
            }
            *DATA.lock().unwrap() = data.clone();
            if x.page == 5 && x.tab == 1 {
                let moments = data["garden"]["moments"]
                    .as_array()
                    .map(Vec::as_slice)
                    .unwrap_or_default();
                app.set_garden_count(moments.len() as i32);
                app.set_garden_height(crate::garden::field_height(moments.len()));
                app.set_garden_flowers(model(crate::garden::flowers(moments)));
                if let Some(n) = std::env::args()
                    .skip_while(|a| a != "--garden-open")
                    .nth(1)
                    .and_then(|v| v.parse().ok())
                {
                    garden_pick(&app, n);
                }
            }
            app.set_panel_rows(model(build(x.page, x.tab, &data)));
            app.set_panel_loading(false);
        });
    });
}

fn redraw(app: &AppWindow) {
    let x = st();
    let data = DATA.lock().unwrap().clone();
    app.set_panel_rows(model(build(x.page, x.tab, &data)));
}

fn failed(d: &Value) -> Option<String> {
    d.get("error").and_then(|e| e.as_str()).map(str::to_string)
}

fn build(page: i32, tab: i32, d: &Value) -> Vec<CardRow> {
    if let Some(obj) = d.as_object() {
        for (name, v) in obj {
            if let Some(e) = failed(v) {
                return vec![line(vec![card(
                    "Не загрузилось",
                    "",
                    vec![
                        sub(format!("{name}: {e}")),
                        btnrow(vec![
                            btn("Повторить", "refresh", ""),
                            btn("Сбросить фильтры", "reset", ""),
                        ]),
                    ],
                )])];
            }
        }
    }
    match (page, tab) {
        (5, 0) => memory_home(&d["memory"]),
        (5, 1) => garden(&d["garden"]),
        (5, 2) => diary(&d["will"]),
        (5, 3) => facts(&d["memory"]),
        (5, 4) => habits(&d["habits"]),
        (5, 5) => traits(&d["traits"]),
        (5, 6) => goals(&d["goals"]),
        (5, 7) => tasks(&d["tasks"]),
        (5, 8) => work::cards(&d["work"]),
        (6, 0) => feed(d),
        (6, 2) => diagnostics(d),
        (6, 3) => traces(d),
        (6, 4) => skills(&d["skills"]),
        (6, 5) => journal(d),
        (6, 6) => settings(d),
        (4, 1) => ide(d),
        (6, 7) => catalog::plugins(&d["catalog"]),
        (4, 2) => design(&d["design"]),
        (4, 3) => {
            let mut out = selfdev(&d["selfdev"], &d["sd_diff"]);
            out.extend(lab(&d["lab"]));
            out
        }
        _ => Vec::new(),
    }
}

fn memory_home(m: &Value) -> Vec<CardRow> {
    let scope = pick_scope(&m["scopes"]);
    let x = st();
    let mut wait = Vec::new();
    for w in m["waiting"].as_array().cloned().unwrap_or_default() {
        let id = w["id"].as_i64().unwrap_or(0);
        wait.push(entry(
            format!("{} · {}", txt(&w["entity"]), txt(&w["slot"])),
            format!(
                "{}\n«{}»",
                txt(&w["value"]),
                txt(&w["quote"]).chars().take(160).collect::<String>()
            ),
            "",
            false,
            vec![
                main_btn("Верно", "mem", format!("claim_keep|{id}")),
                danger("Неверно", "mem", format!("claim_drop|{id}")),
            ],
        ));
    }
    for c in m["candidates"].as_array().cloned().unwrap_or_default() {
        let id = c["id"].as_i64().unwrap_or(0);
        let text = c["text"]
            .as_str()
            .or(c["value"].as_str())
            .unwrap_or("")
            .to_string();
        wait.push(entry(
            text,
            txt(&c["source"]),
            "старый кандидат",
            false,
            vec![
                main_btn("Принять", "mem", format!("candidate_approve|{id}")),
                danger("Отклонить", "mem", format!("candidate_reject|{id}")),
            ],
        ));
    }
    if wait.is_empty() {
        wait.push(sub("Очередь пуста — ничего не ждёт решения."));
    }
    let mut search = scope_rows(&m["scopes"], &scope, 470.0);
    search.extend([input(
        "Найти в памяти — тем же путём, что recall",
        "Найти",
        "mem_search",
        "",
    )]);
    if !x.search.is_empty() {
        search.push(pre(&x.search));
    }
    let persona = m["personas"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .into_iter()
        .find(|p| txt(&p["scope"]) == scope)
        .unwrap_or(Value::Null);
    let pnote = if persona["manual"].as_i64() == Some(1) {
        "своя — автоматика её не трогает".to_string()
    } else {
        format!(
            "собрана из памяти · источников: {}",
            persona["source_count"].as_i64().unwrap_or(0)
        )
    };
    let eps: Vec<SheetRow> = m["episodes"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .into_iter()
        .filter(|e| txt(&e["scope"]) == scope)
        .take(12)
        .map(|e| {
            entry(
                txt(&e["title"]),
                txt(&e["summary"]),
                format!(
                    "{} · {}",
                    when(e["created"].as_f64().unwrap_or(0.0)),
                    txt(&e["mood"])
                ),
                false,
                vec![],
            )
        })
        .collect();
    vec![
        line(vec![
            wide(card("Ждут подтверждения", txt(&m["digest"]), wait), 3.0),
            wide(card("Поиск", "", search), 2.0),
        ]),
        line(vec![card(
            "Персона",
            pnote,
            vec![textarea(
                "Собрана из памяти; сохранишь свою — автоматика перестанет её трогать.",
                txt(&persona["text"]),
                "Сохранить персону",
                "persona",
                &scope,
                260.0,
            )],
        )]),
        line(vec![card(
            "Недавние разговоры",
            format!("{}", eps.len()),
            if eps.is_empty() {
                vec![sub("Разговоров в этой области нет.")]
            } else {
                eps
            },
        )]),
    ]
}

fn facts(m: &Value) -> Vec<CardRow> {
    let scope = pick_scope(&m["scopes"]);
    let x = st();
    let q = x.filter.to_lowercase();
    let mut list: Vec<Value> = m["facts"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .into_iter()
        .filter(|f| txt(&f["scope"]) == scope)
        .collect();
    list.sort_by_key(|f| {
        (
            -(f["pinned"].as_i64().unwrap_or(0)),
            -(f["updated"].as_f64().unwrap_or(0.0) as i64),
        )
    });
    let total = list.len();
    let mut rows = scope_rows(&m["scopes"], &scope, 1100.0);
    rows.extend(vec![
        input("Отфильтровать факты…", "Фильтр", "filter", ""),
        input(
            "Новый факт об этом собеседнике…",
            "＋ Добавить",
            "fact_add",
            &scope,
        ),
    ]);
    let mut shown = 0;
    for f in list.iter().filter(|f| {
        q.is_empty()
            || txt(&f["text"]).to_lowercase().contains(&q)
            || txt(&f["tags"]).to_lowercase().contains(&q)
    }) {
        shown += 1;
        let id = f["id"].as_i64().unwrap_or(0);
        let pinned = f["pinned"].as_i64().unwrap_or(0) == 1;
        if x.editing == id {
            rows.push(textarea(
                format!("Правка факта #{id}"),
                txt(&f["text"]),
                "Сохранить",
                "fact_update",
                id.to_string(),
                120.0,
            ));
            rows.push(btnrow(vec![btn("Отмена", "fact_edit", "0")]));
            continue;
        }
        let meta = format!(
            "{} · обращений {}",
            when(f["updated"].as_f64().unwrap_or(0.0)),
            f["hits"].as_i64().unwrap_or(0)
        );
        rows.push(entry(
            txt(&f["text"]),
            txt(&f["tags"]),
            meta,
            pinned,
            vec![
                btn(
                    if pinned {
                        "Открепить"
                    } else {
                        "📌 Закрепить"
                    },
                    "mem",
                    format!("{}|{id}", if pinned { "fact_unpin" } else { "fact_pin" }),
                ),
                btn("✎ Править", "fact_edit", id.to_string()),
                danger("Удалить", "mem", format!("fact_delete|{id}")),
            ],
        ));
    }
    if shown == 0 {
        rows.push(sub(if total == 0 {
            "Фактов в этой области нет."
        } else {
            "Под фильтр ничего не подошло."
        }));
    }
    vec![line(vec![card(
        "Факты",
        format!("{shown} из {total}"),
        rows,
    )])]
}

fn garden(g: &Value) -> Vec<CardRow> {
    let moments = g["moments"].as_array().cloned().unwrap_or_default();
    let rows: Vec<SheetRow> = moments
        .iter()
        .rev()
        .take(80)
        .map(|m| {
            entry(
                txt(&m["title"]),
                format!(
                    "{}{}",
                    txt(&m["summary"]),
                    if txt(&m["why"]).is_empty() {
                        String::new()
                    } else {
                        format!("\nпочему запомнилось: {}", txt(&m["why"]))
                    }
                ),
                format!(
                    "{} · {}",
                    when(m["at"].as_f64().unwrap_or(0.0)),
                    txt(&m["mood"])
                ),
                false,
                vec![],
            )
        })
        .collect();
    vec![line(vec![card(
        "Сад моментов",
        format!(
            "{} моментов",
            g["count"].as_i64().unwrap_or(moments.len() as i64)
        ),
        if rows.is_empty() {
            vec![sub("Сад пока пуст.")]
        } else {
            rows
        },
    )])]
}

fn diary(w: &Value) -> Vec<CardRow> {
    let mut drives: Vec<SheetRow> = w["drives"]
        .as_object()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|(k, v)| {
            bar(
                k,
                v.as_f64().unwrap_or(0.0) / 100.0,
                v.as_f64().unwrap_or(0.0).round().to_string(),
            )
        })
        .collect();
    if w["hush"].as_bool() == Some(true) {
        drives.push(sub("Сейчас молчит до утра — ты просил тишины."));
    }
    let wants: Vec<SheetRow> = w["intentions"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|i| kv(format!("#{}", txt(&i["id"])), txt(&i["text"])))
        .collect();
    let decided: Vec<SheetRow> = w["log"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .take(40)
        .map(|e| {
            entry(
                txt(&e["what"]),
                txt(&e["why"]),
                when(e["at"].as_f64().unwrap_or(0.0)),
                false,
                vec![],
            )
        })
        .collect();
    let mut out = vec![
        line(vec![
            card("Побуждения", "", drives),
            card(
                "Намерения",
                "",
                if wants.is_empty() {
                    vec![sub(
                        "Своих планов пока нет — появятся после первой записи в дневнике.",
                    )]
                } else {
                    wants
                },
            ),
        ]),
        line(vec![card(
            "Решила сама",
            "",
            if decided.is_empty() {
                vec![sub("Пока ничего.")]
            } else {
                decided
            },
        )]),
    ];
    for e in w["diary"].as_array().cloned().unwrap_or_default() {
        let mut rows = vec![row("line", txt(&e["text"]), "", 0.0, "", "")];
        let wants: Vec<String> = e["wants"]
            .as_array()
            .map(|a| a.iter().map(txt).collect())
            .unwrap_or_default();
        if !wants.is_empty() {
            rows.push(sub(format!("Завтра хотела: {}", wants.join("; "))));
        }
        out.push(line(vec![card(&txt(&e["day"]), txt(&e["mood"]), rows)]));
    }
    out
}

fn habits(h: &Value) -> Vec<CardRow> {
    let scope = pick_scope(&h["scopes"]);
    let days = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"];
    let mut rows = vec![
        scope_chips(&h["scopes"], &scope),
        btnrow(vec![btn(
            "↻ Пересчитать гипотезы",
            "habit_recompute",
            &scope,
        )]),
    ];
    let list: Vec<Value> = h["habits"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .into_iter()
        .filter(|x| txt(&x["scope"]) == scope)
        .collect();
    for x in &list {
        let id = x["id"].as_i64().unwrap_or(0);
        let status = txt(&x["status"]);
        let wd = x["weekday"].as_i64().unwrap_or(-1);
        let day = if (0..7).contains(&wd) {
            days[wd as usize].to_string()
        } else {
            "любой день".into()
        };
        let hour = x["mean_hour"].as_f64().unwrap_or(0.0);
        let meta = format!(
            "{} · ~{:02}:{:02} · ×{} · уверенность {:.0}%",
            day,
            hour as i64,
            ((hour.fract()) * 60.0) as i64,
            x["count"].as_i64().unwrap_or(0),
            x["confidence"].as_f64().unwrap_or(0.0) * 100.0
        );
        let buttons = match status.as_str() {
            "confirmed" => vec![
                btn("Вернуть в гипотезы", "habit", format!("reopen|{id}")),
                danger("Отклонить", "habit", format!("reject|{id}")),
            ],
            "rejected" => vec![btn("Вернуть", "habit", format!("reopen|{id}"))],
            _ => vec![
                main_btn("Подтвердить", "habit", format!("confirm|{id}")),
                danger("Неверно", "habit", format!("reject|{id}")),
            ],
        };
        let label = match status.as_str() {
            "confirmed" => "подтверждена",
            "rejected" => "отклонена",
            _ => "гипотеза",
        };
        rows.push(entry(
            txt(&x["topic"]),
            format!(
                "{}{}",
                meta,
                if txt(&x["prepared"]).is_empty() {
                    String::new()
                } else {
                    format!("\nподготовлено: {}", txt(&x["prepared"]))
                }
            ),
            label,
            status == "confirmed",
            buttons,
        ));
    }
    if list.is_empty() {
        rows.push(sub("Привычек в этой области пока нет."));
    }
    vec![line(vec![card(
        "Привычки",
        format!("{}", list.len()),
        rows,
    )])]
}

fn traits(t: &Value) -> Vec<CardRow> {
    let scope = pick_scope(&t["scopes"]);
    let mut rows = vec![
        scope_chips(&t["scopes"], &scope),
        input(
            "Новая черта: «любит, когда коротко», «не терпит спойлеров»…",
            "＋ Добавить",
            "trait_add",
            &scope,
        ),
    ];
    let list: Vec<Value> = t["traits"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .into_iter()
        .filter(|x| txt(&x["scope"]) == scope)
        .collect();
    for x in &list {
        let id = x["id"].as_i64().unwrap_or(0);
        let retired = txt(&x["status"]) == "retired";
        let b = if retired {
            vec![btn("Вернуть", "trait", format!("restore|{id}"))]
        } else {
            vec![danger("Снять", "trait", format!("retire|{id}"))]
        };
        rows.push(entry(
            txt(&x["text"]),
            format!("{} · {}", txt(&x["kind"]), txt(&x["origin"])),
            if retired {
                "снята".to_string()
            } else {
                when(x["updated"].as_f64().unwrap_or(0.0))
            },
            !retired,
            b,
        ));
    }
    if list.is_empty() {
        rows.push(sub("Черт в этой области пока нет."));
    }
    vec![line(vec![card("Черты", format!("{}", list.len()), rows)])]
}

fn goals(g: &Value) -> Vec<CardRow> {
    let mut rows = Vec::new();
    for x in g["goals"].as_array().cloned().unwrap_or_default() {
        let id = x["id"].as_i64().unwrap_or(0);
        let status = txt(&x["status"]);
        let mut b = Vec::new();
        if status == "active" {
            b.push(main_btn("Готово", "goal", format!("finish|{id}")));
            b.push(btn("Бросить", "goal", format!("abandon|{id}")));
        } else {
            b.push(btn("Вернуть", "goal", format!("reopen|{id}")));
        }
        b.push(danger("Удалить", "goal", format!("delete|{id}")));
        let steps: Vec<String> = x["steps"]
            .as_array()
            .map(|a| {
                a.iter()
                    .map(|st| {
                        format!(
                            "{} {}",
                            if st["done"].as_bool() == Some(true) {
                                "✓"
                            } else {
                                "·"
                            },
                            txt(&st["text"])
                        )
                    })
                    .collect()
            })
            .unwrap_or_default();
        rows.push(entry(
            txt(&x["title"]),
            [txt(&x["why"]), steps.join("\n")]
                .iter()
                .filter(|t| !t.is_empty())
                .cloned()
                .collect::<Vec<_>>()
                .join("\n"),
            status.clone(),
            status == "active",
            b,
        ));
    }
    if rows.is_empty() {
        rows.push(sub(
            "Целей нет. Элиза ставит их сама (goal_set), когда берётся за долгое дело.",
        ));
    }
    vec![line(vec![card("Цели", "", rows)])]
}

fn tasks(t: &Value) -> Vec<CardRow> {
    let mut tk = Vec::new();
    for x in t["tasks"].as_array().cloned().unwrap_or_default() {
        tk.push(entry(
            format!("{} · {}", txt(&x["kind"]), txt(&x["schedule"])),
            txt(&x["text"]),
            format!(
                "{} · {}",
                txt(&x["last_status"]),
                when(x["last_run"].as_f64().unwrap_or(0.0))
            ),
            false,
            vec![danger(
                "Убрать",
                "task",
                format!("task_remove|{}", txt(&x["id"])),
            )],
        ));
    }
    let mut rm = Vec::new();
    for x in t["reminders"].as_array().cloned().unwrap_or_default() {
        rm.push(entry(
            txt(&x["text"]),
            txt(&x["scope"]),
            when(x["due"].as_f64().unwrap_or(0.0)),
            false,
            vec![danger(
                "Отменить",
                "task",
                format!("reminder_cancel|{}", txt(&x["id"])),
            )],
        ));
    }
    vec![line(vec![
        card(
            "Задачи по расписанию",
            format!("{}", tk.len()),
            if tk.is_empty() {
                vec![sub("Расписание пусто.")]
            } else {
                tk
            },
        ),
        card(
            "Напоминания",
            format!("{}", rm.len()),
            if rm.is_empty() {
                vec![sub("Напоминаний нет.")]
            } else {
                rm
            },
        ),
    ])]
}

fn feed(d: &Value) -> Vec<CardRow> {
    let p = &d["pulse"];
    let status = &d["status"];
    let rt = &status["runtime"];
    let code = &p["code"];
    let cache = p["cache"].as_f64().unwrap_or(0.0);
    let tiles = stats(vec![
        (
            "Ходов за сутки".into(),
            p["turns"].as_i64().unwrap_or(0).to_string(),
            format!("медиана {}", secs(p["median"].as_f64().unwrap_or(0.0))),
            false,
        ),
        (
            "Разбор из кэша".into(),
            format!("{:.0}%", cache * if cache <= 1.0 { 100.0 } else { 1.0 }),
            format!(
                "полных перечитываний: {}",
                p["rereads"].as_i64().unwrap_or(0)
            ),
            true,
        ),
        (
            "Генерация".into(),
            format!("{:.1}", p["tps"].as_f64().unwrap_or(0.0)).replace('.', ","),
            format!("ток/с · {}", txt(&rt["profile"])),
            false,
        ),
        (
            "Ворота кода".into(),
            format!(
                "{} / {}",
                code["returns"].as_i64().unwrap_or(0),
                code["red_out"].as_i64().unwrap_or(0)
            ),
            "возвратов / ушло с красным".into(),
            false,
        ),
    ]);

    #[derive(Default)]
    struct T {
        at: f64,
        ask: String,
        tools: Vec<(String, bool)>,
        secs: f64,
        calls: i64,
        stopped: String,
        session: String,
        files: BTreeSet<String>,
        reads: BTreeSet<String>,
        commands: Vec<(String, bool)>,
    }
    let mut turns: Vec<T> = Vec::new();
    let mut notices: Vec<SheetRow> = Vec::new();
    for e in d["feed"]["events"].as_array().cloned().unwrap_or_default() {
        let at = e["at"].as_f64().unwrap_or(0.0);
        match e["kind"].as_str().unwrap_or("") {
            "turn.start" => turns.push(T {
                at,
                ask: txt(&e["about"]),
                session: txt(&e["session"]),
                ..T::default()
            }),
            "tool.start" | "tool_start" => {
                if turns.is_empty() {
                    turns.push(T {
                        at,
                        session: txt(&e["session"]),
                        ..T::default()
                    });
                }
                let t = turns.last_mut().unwrap();
                let name = txt(&e["tool"]);
                let args = &e["args"];
                let path = ["path", "file", "filename", "target"]
                    .into_iter()
                    .find_map(|key| args[key].as_str())
                    .unwrap_or("")
                    .to_string();
                match name.as_str() {
                    "write_file" | "patch" => {
                        t.files.insert(path);
                    }
                    "read_file" => {
                        t.reads.insert(path);
                    }
                    "shell" | "execute_code" | "background" => {
                        let command = args["command"]
                            .as_str()
                            .or(args["cmd"].as_str())
                            .unwrap_or("")
                            .to_string();
                        if !command.is_empty() {
                            t.commands.push((command, true));
                        }
                    }
                    _ => {}
                }
            }
            "tool.done" => {
                if turns.is_empty() {
                    turns.push(T {
                        at,
                        session: txt(&e["session"]),
                        ..T::default()
                    });
                }
                let ok = e["ok"].as_bool() != Some(false);
                turns.last_mut().unwrap().tools.push((txt(&e["tool"]), ok));
                if let Some(command) = turns.last_mut().unwrap().commands.last_mut() {
                    command.1 = ok;
                }
            }
            "turn.end" => {
                if let Some(t) = turns.last_mut() {
                    t.secs = e["seconds"].as_f64().unwrap_or(0.0);
                    t.calls = e["calls"].as_i64().unwrap_or(0);
                    t.stopped = txt(&e["stopped"]);
                }
            }
            "notice" => {
                let level = match e["level"].as_str().unwrap_or("") {
                    "error" | "alarm" => 2.0,
                    "warn" | "warning" => 1.0,
                    _ => 0.0,
                };
                notices.push(log(hhmmss(at), "", txt(&e["text"]), level, 0.0));
            }
            _ => {}
        }
    }
    let mut turn_rows: Vec<SheetRow> = turns
        .iter()
        .rev()
        .take(12)
        .map(|t| {
            let ask = turn_ask(&t.ask);
            let meta = format!(
                "{} · {} · {}",
                hhmmss(t.at),
                if t.secs > 0.0 {
                    secs(t.secs)
                } else {
                    "идёт…".into()
                },
                t.session
            );
            let mut r = row(
                "turn",
                ask,
                meta,
                if t.tools.iter().any(|x| !x.1) || !t.stopped.is_empty() {
                    1.0
                } else {
                    0.0
                },
                "",
                "",
            );
            r.tiles = model(
                tool_chips(&t.tools)
                    .into_iter()
                    .map(|(name, ok)| tile("", name, "", "", "", ok))
                    .collect(),
            );
            if !t.stopped.is_empty() {
                r.text = s(format!("остановлен: {}", t.stopped));
            } else {
                let summary = work_summary(&t.files, &t.reads, &t.commands);
                if !summary.is_empty() {
                    r.text = s(summary);
                }
            }
            r
        })
        .collect();
    if turn_rows.is_empty() {
        turn_rows.push(sub("Тихо — ходов в ленте пока нет."));
    }
    notices.reverse();
    notices.truncate(8);

    let v = &status["version"];
    let mut sys = vec![
        row(
            "kvr",
            "Модель",
            format!(
                "{} · контекст {}",
                txt(&rt["profile"]),
                status["model"]["ctx"].as_i64().unwrap_or(0)
            ),
            0.0,
            "",
            "",
        ),
        row(
            "kvr",
            "Очередь",
            format!(
                "{} · веб {} · TG {}",
                rt["queue"].as_i64().unwrap_or(0),
                rt["web_jobs"].as_i64().unwrap_or(0),
                rt["tg_sessions"].as_i64().unwrap_or(0)
            ),
            0.0,
            "",
            "",
        ),
        row("kvr", "Память", txt(&p["digest"]), 0.0, "", ""),
        row(
            "kvr",
            "Сегодня",
            format!(
                "ходов {} · разговоров {} · картинок {}",
                d["today"]["turns"].as_i64().unwrap_or(0),
                d["today"]["sessions"].as_i64().unwrap_or(0),
                d["today"]["drawn"].as_i64().unwrap_or(0)
            ),
            0.0,
            "",
            "",
        ),
    ];
    for (name, value) in [
        ("видеопамять", crate::usage::Memory::video(rt)),
        ("ОЗУ", crate::usage::Memory::ram(p)),
    ] {
        if let Some(mem) = value {
            sys.push(bar(name, mem.fraction(), mem.label()));
        } else {
            sys.push(row("kvr", name, "нет данных", 0.0, "", ""));
        }
    }
    if let Some((fraction, label)) = crate::usage::disk(rt) {
        sys.push(bar("диск", fraction, label));
    }
    sys.push(row("kvr", "Версия", txt(&v["line"]), 0.0, "", ""));

    let recent: Vec<Value> = p["recent"].as_array().cloned().unwrap_or_default();
    let worst = recent
        .iter()
        .map(|r| r["elapsed"].as_f64().unwrap_or(0.0))
        .fold(1.0, f64::max);
    let mut time_rows = Vec::new();
    if recent.is_empty() {
        time_rows.push(sub("Ходов пока не было."));
    } else {
        let el: Vec<f64> = recent
            .iter()
            .map(|r| r["elapsed"].as_f64().unwrap_or(0.0))
            .collect();
        let pp: f64 = recent.iter().map(|r| r["pp"].as_f64().unwrap_or(0.0)).sum();
        let tg: f64 = recent.iter().map(|r| r["tg"].as_f64().unwrap_or(0.0)).sum();
        let mut sorted = el.clone();
        sorted.sort_by(|a, b| a.total_cmp(b));
        let median = sorted[sorted.len() / 2];
        let avg = el.iter().sum::<f64>() / el.len() as f64;
        let longest = recent
            .iter()
            .max_by(|a, b| {
                a["elapsed"]
                    .as_f64()
                    .unwrap_or(0.0)
                    .total_cmp(&b["elapsed"].as_f64().unwrap_or(0.0))
            })
            .cloned()
            .unwrap_or(Value::Null);
        let share = if pp + tg > 0.0 {
            pp / (pp + tg) * 100.0
        } else {
            0.0
        };
        time_rows.push(stats(vec![
            (
                "в среднем".into(),
                secs(avg),
                format!("медиана {}", secs(median)),
                false,
            ),
            (
                "самый долгий".into(),
                secs(worst),
                when(longest["at"].as_f64().unwrap_or(0.0)),
                false,
            ),
            (
                "на разбор указания".into(),
                format!("{share:.0}%"),
                "остальное — генерация".into(),
                share > 50.0,
            ),
        ]));
        let mut chart = row("chart", "", "", 0.0, "", "");
        chart.tiles = model(
            recent
                .iter()
                .map(|r| {
                    let ppf = r["pp"].as_f64().unwrap_or(0.0) / worst;
                    let tgf = r["tg"].as_f64().unwrap_or(0.0) / worst;
                    let tgf = if ppf + tgf < 0.01 {
                        r["elapsed"].as_f64().unwrap_or(0.0) / worst
                    } else {
                        tgf
                    };
                    let at = Local
                        .timestamp_opt(r["at"].as_f64().unwrap_or(0.0) as i64, 0)
                        .single()
                        .map(|t| t.format("%H:%M").to_string())
                        .unwrap_or_default();
                    tile(
                        &at,
                        secs(r["elapsed"].as_f64().unwrap_or(0.0)),
                        "",
                        &format!("{ppf:.3}"),
                        format!("{tgf:.3}"),
                        false,
                    )
                })
                .collect(),
        );
        time_rows.push(chart);
        if share > 50.0 {
            time_rows.push(sub("Больше половины времени — разбор указания: длинный промпт без кэша. Проверь «Разбор из кэша» и долю перечитываний."));
        }
    }
    let code_rows: Vec<SheetRow> = code["recent"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .take(8)
        .map(|c| row("kvr", txt(&c["path"]), txt(&c["state"]), 0.0, "", ""))
        .collect();
    vec![
        line(vec![card("", "", vec![tiles])]),
        line(vec![
            wide(card("Ходы", "запрос · инструменты · время", turn_rows), 3.0),
            wide(card("Машина и модель", "", sys), 2.0),
        ]),
        line(vec![
            wide(
                card(
                    "Куда уходит время",
                    format!("последние {} ходов", recent.len()),
                    time_rows,
                ),
                3.0,
            ),
            wide(
                card(
                    "Уведомления и код",
                    if code["strict"].as_bool() == Some(true) {
                        "ворота строгие"
                    } else {
                        ""
                    },
                    {
                        let mut r = if notices.is_empty() {
                            vec![sub("Уведомлений нет.")]
                        } else {
                            notices
                        };
                        r.push(row("h2", "Код под присмотром", "", 0.0, "", ""));
                        if code_rows.is_empty() {
                            r.push(sub("Элиза пока не трогала код."));
                        } else {
                            r.extend(code_rows);
                        }
                        r
                    },
                ),
                2.0,
            ),
        ]),
    ]
}

fn secs(x: f64) -> String {
    if x >= 60.0 {
        format!("{} мин {} с", (x / 60.0) as i64, (x % 60.0) as i64)
    } else {
        format!("{:.1} с", x).replace('.', ",")
    }
}

fn diagnostics(d: &Value) -> Vec<CardRow> {
    let checks: Vec<SheetRow> = d["doctor"]["checks"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|c| {
            log(
                if c["ok"].as_bool() == Some(true) {
                    "ok"
                } else {
                    "сбой"
                },
                txt(&c["name"]),
                txt(&c["detail"]),
                if c["ok"].as_bool() == Some(true) {
                    0.0
                } else {
                    2.0
                },
                0.0,
            )
        })
        .collect();
    let mut plugins: Vec<Value> = d["health"]["plugins"]
        .as_array()
        .cloned()
        .unwrap_or_default();
    plugins.sort_by_key(|p| {
        (
            p["ok"].as_bool() == Some(true),
            -(p["failures"].as_i64().unwrap_or(0)),
        )
    });
    let bad = plugins
        .iter()
        .filter(|p| p["ok"].as_bool() != Some(true))
        .count();
    let prow: Vec<SheetRow> = plugins
        .iter()
        .map(|p| {
            let ok = p["ok"].as_bool() == Some(true);
            let detail = [
                txt(&p["error"]),
                if p["failures"].as_i64().unwrap_or(0) > 0 {
                    format!("сбоев: {}", p["failures"])
                } else {
                    String::new()
                },
            ]
            .into_iter()
            .filter(|t| !t.is_empty())
            .collect::<Vec<_>>()
            .join(" · ");
            log(
                txt(&p["version"]),
                txt(&p["name"]),
                format!(
                    "{} · инструментов {} · хуков {}{}",
                    txt(&p["health"]),
                    p["tools"].as_i64().unwrap_or(0),
                    p["hooks"].as_i64().unwrap_or(0),
                    if detail.is_empty() {
                        String::new()
                    } else {
                        format!(" · {detail}")
                    }
                ),
                if ok { 0.0 } else { 2.0 },
                0.0,
            )
        })
        .collect();
    vec![line(vec![
        wide(
            card(
                "Проверки",
                format!("проблем: {}", d["doctor"]["problems"].as_i64().unwrap_or(0)),
                checks,
            ),
            2.0,
        ),
        wide(
            card(
                "Плагины",
                format!("{} из {} в порядке", plugins.len() - bad, plugins.len()),
                prow,
            ),
            3.0,
        ),
    ])]
}

fn traces(d: &Value) -> Vec<CardRow> {
    let x = st();
    let list: Vec<SheetRow> = d["traces"]["turns"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|t| {
            let id = txt(&t["id"]);
            let level = if t["blocked"].as_i64().unwrap_or(0) > 0 || !txt(&t["stopped"]).is_empty()
            {
                1.0
            } else {
                0.0
            };
            clickable(
                log(
                    when(t["at"].as_f64().unwrap_or(0.0)),
                    format!(
                        "{} · {}",
                        txt(&t["session"]),
                        t["called"].as_i64().unwrap_or(0)
                    ),
                    txt(&t["input"]).chars().take(160).collect::<String>(),
                    level,
                    t["elapsed"].as_f64().unwrap_or(0.0),
                ),
                "open",
                &id,
            )
        })
        .collect();
    let mut out = vec![];
    if !x.open.is_empty() {
        let t = &d["turn"]["turn"];
        let mut rows = vec![btnrow(vec![btn("← К списку", "open", "")])];
        rows.push(kv(
            "Сессия",
            format!("{} · {}", txt(&t["session"]), txt(&t["scope"])),
        ));
        rows.push(pre(
            serde_json::to_string_pretty(&t["payload"]).unwrap_or_default()
        ));
        out.push(line(vec![card(
            &format!("Ход #{}", x.open),
            when(t["at"].as_f64().unwrap_or(0.0)),
            rows,
        )]));
    }
    out.push(line(vec![card(
        "Трасса ходов",
        "сессия · вызовов инструментов; жёлтые — с блоком или остановкой",
        list,
    )]));
    out
}

fn skills(d: &Value) -> Vec<CardRow> {
    let x = st();
    let mut list: Vec<Value> = d["skills"].as_array().cloned().unwrap_or_default();
    list.sort_by_key(|k| txt(&k["name"]));
    let q = x.filter.to_lowercase();
    let mut rows = vec![input("Найти навык…", "Фильтр", "filter", "")];
    for k in list.iter().filter(|k| {
        q.is_empty()
            || txt(&k["name"]).to_lowercase().contains(&q)
            || txt(&k["description"]).to_lowercase().contains(&q)
    }) {
        let name = txt(&k["name"]);
        let stage = txt(&k["stage"]);
        let used = k["usage"]["uses"]
            .as_i64()
            .or(k["usage"]["count"].as_i64())
            .unwrap_or(0);
        let mut b = vec![btn(
            if x.open == name {
                "Свернуть"
            } else {
                "Открыть"
            },
            "open",
            if x.open == name {
                String::new()
            } else {
                name.clone()
            },
        )];
        if stage != "stable" {
            b.push(btn("Повысить", "skill", format!("promote|{name}")));
        }
        if stage != "draft" {
            b.push(btn("Понизить", "skill", format!("demote|{name}")));
        }
        b.push(danger("Убрать", "skill", format!("drop|{name}")));
        let issues: Vec<String> = k["issues"]
            .as_array()
            .map(|a| a.iter().map(txt).collect())
            .unwrap_or_default();
        rows.push(entry(
            &name,
            format!(
                "{}{}",
                txt(&k["description"]),
                if issues.is_empty() {
                    String::new()
                } else {
                    format!("\n⚠ {}", issues.join("; "))
                }
            ),
            format!(
                "{stage} · {} ток · помог {} · вызовов {used}",
                k["tokens"].as_i64().unwrap_or(0),
                k["helped"].as_i64().unwrap_or(0)
            ),
            stage == "stable",
            b,
        ));
        if x.open == name {
            rows.push(textarea(
                format!("SKILL.md · {}", txt(&k["path"])),
                txt(&k["body"]),
                "Сохранить навык",
                "skill_save",
                &name,
                360.0,
            ));
        }
    }
    vec![line(vec![card("Навыки", format!("{}", list.len()), rows)])]
}

fn journal(d: &Value) -> Vec<CardRow> {
    let x = st();
    let mut out = Vec::new();
    if !x.open.is_empty() {
        let mut text = String::new();
        for e in d["session"]["events"]
            .as_array()
            .cloned()
            .unwrap_or_default()
            .iter()
            .rev()
            .take(120)
            .rev()
        {
            let m = &e["message"];
            let role = txt(&m["role"]);
            let name = txt(&m["name"]);
            let body = m["content"]
                .as_str()
                .map(str::to_string)
                .unwrap_or_else(|| serde_json::to_string(&m["tool_calls"]).unwrap_or_default());
            text.push_str(&format!(
                "── {} {}{}\n{}\n\n",
                hhmmss(e["t"].as_f64().unwrap_or(0.0)),
                role,
                if name.is_empty() {
                    String::new()
                } else {
                    format!(" · {name}")
                },
                body.chars().take(2400).collect::<String>()
            ));
        }
        out.push(line(vec![card(
            &format!("Сессия {}", x.open),
            "последние 120 событий",
            vec![btnrow(vec![btn("← К списку", "open", "")]), pre(text)],
        )]));
    }
    let mut rows = vec![input("Искать в журнале…", "Найти", "filter", "")];
    if !x.filter.is_empty() {
        let found = &d["found"];
        let hits = found["hits"]
            .as_array()
            .or(found["results"].as_array())
            .cloned()
            .unwrap_or_default();
        if hits.is_empty() {
            rows.push(pre(serde_json::to_string_pretty(found).unwrap_or_default()));
        }
        for h in hits {
            rows.push(clickable(
                entry(
                    txt(&h["title"]),
                    txt(&h["text"]).chars().take(300).collect::<String>(),
                    txt(&h["session"]),
                    false,
                    vec![],
                ),
                "open",
                txt(&h["session"]),
            ));
        }
    }
    let un: Vec<String> = d["journal"]["unfinished"]
        .as_array()
        .map(|a| a.iter().map(txt).collect())
        .unwrap_or_default();
    if !un.is_empty() {
        rows.push(sub(format!("Не закончено: {}", un.join(" · "))));
    }
    for sss in d["journal"]["sessions"]
        .as_array()
        .cloned()
        .unwrap_or_default()
    {
        let id = txt(&sss["id"]);
        rows.push(clickable(
            log(
                when(sss["updated"].as_f64().unwrap_or(0.0)),
                txt(&sss["source"]),
                format!("{} · {}", txt(&sss["title"]), id),
                0.0,
                0.0,
            ),
            "open",
            &id,
        ));
    }
    out.push(line(vec![card("Журнал разговоров", "", rows)]));
    out
}

fn settings(d: &Value) -> Vec<CardRow> {
    let mut flags = Vec::new();
    for f in d["flags"]["systems"]
        .as_array()
        .cloned()
        .unwrap_or_default()
    {
        let on = f["on"].as_bool() == Some(true);
        let key = txt(&f["key"]);
        let mut r = row(
            "toggle",
            format!("{} — {}", txt(&f["label"]), txt(&f["about"])),
            if on { "вкл" } else { "выкл" },
            if on { 1.0 } else { 0.0 },
            "flag",
            format!("{key}|{}", if on { 0 } else { 1 }),
        );
        r.value = s(if f["override"].as_bool() == Some(true) {
            "свой выбор"
        } else {
            ""
        });
        flags.push(r);
    }
    if flags.is_empty() {
        flags.push(sub("Переключателей нет."));
    }
    vec![
        line(vec![
            card("Системы", "включаются и выключаются сразу", flags),
            card(
                "Аватар и голос",
                if d["avatar"]["desktop_alive"].as_bool() == Some(true) {
                    "окно на рабочем столе открыто"
                } else {
                    ""
                },
                avatar_rows(&d["avatar"]),
            ),
        ]),
        line(vec![card(
            "ely.toml",
            txt(&d["settings"]["path"]),
            cfg_rows(&txt(&d["settings"]["toml"])),
        )]),
    ]
}

fn cfg_rows(saved: &str) -> Vec<SheetRow> {
    use crate::cfgform::{Val, choices, parse, title};
    let x = st();
    let text = x.cfg_draft.clone().unwrap_or_else(|| saved.to_string());
    let dirty = x.cfg_draft.as_deref().map(|d| d != saved).unwrap_or(false);
    let mut out = vec![btnrow(vec![
        tile("", "Формой", "", "cfg_mode", "form", !x.cfg_text),
        tile("", "Текстом", "", "cfg_mode", "text", x.cfg_text),
    ])];
    if x.cfg_text {
        out.push(textarea("Настройки целиком. Сохранение проверяет TOML и перезапускает нужное — правь осознанно.", &text, "Сохранить настройки", "settings_save", "", 460.0));
        return out;
    }
    if dirty {
        out.push(row(
            "alert",
            "есть несохранённые изменения",
            "",
            0.0,
            "",
            "",
        ));
        out.push(btnrow(vec![
            tile("", "Сохранить настройки", "", "cfg_save", "", true),
            btn("Отменить правки", "cfg_drop", ""),
        ]));
    }
    let all = parse(&text);
    let mut sections: Vec<String> = Vec::new();
    for f in &all {
        if f.section.starts_with("profiles.")
            || f.section.starts_with("model.presets.")
            || f.section.starts_with("telegram.")
        {
            continue;
        }
        if !sections.contains(&f.section) {
            sections.push(f.section.clone());
        }
    }
    for (n, sec) in sections.iter().enumerate() {
        let (id, open) = if n < 3 {
            let id = format!("cfgc:{sec}");
            let closed = crate::game_sheet::is_open(&id);
            (id, !closed)
        } else {
            let id = format!("cfg:{sec}");
            let open = crate::game_sheet::is_open(&id);
            (id, open)
        };
        out.push(row(
            "group",
            format!("{}  [{}]", title(sec), sec),
            "",
            if open { 1.0 } else { 0.0 },
            "toggle",
            &id,
        ));
        if !open {
            continue;
        }
        for f in all.iter().filter(|f| &f.section == sec) {
            let label = if f.note.is_empty() {
                f.key.clone()
            } else {
                format!("{} — {}", f.key, f.note)
            };
            match &f.val {
                Val::Bool(b) => out.push(row(
                    "toggle",
                    label,
                    if *b { "вкл" } else { "выкл" },
                    if *b { 1.0 } else { 0.0 },
                    "cfg_set",
                    format!("{}|{}", f.line, !b),
                )),
                Val::Str(v) => {
                    if let Some(opts) = choices(f, &all) {
                        out.push(sub(&label));
                        crate::master::pack(
                            &mut out,
                            opts.iter()
                                .map(|o| {
                                    tile("", o, "", "cfg_set", format!("{}|{}", f.line, o), o == v)
                                })
                                .collect(),
                            0,
                            1000.0,
                        );
                    } else {
                        let mut r =
                            row("field", &f.key, &f.note, 0.0, "cfg_set", f.line.to_string());
                        r.text = s(v);
                        out.push(r);
                    }
                }
                Val::Num(v) => {
                    let mut r = row("field", &f.key, &f.note, 0.0, "cfg_set", f.line.to_string());
                    r.text = s(v);
                    out.push(r);
                }
            }
        }
    }
    out.push(sub(
        "Профили моделей, пресеты и списки правятся во вкладке «Текстом».",
    ));
    out
}

fn cfg_edit(app: &AppWindow, line: usize, value: &str) {
    let saved = txt(&DATA.lock().unwrap()["settings"]["toml"]);
    set(|x| {
        let base = x.cfg_draft.clone().unwrap_or(saved);
        x.cfg_draft = Some(crate::cfgform::set(&base, line, value));
    });
    redraw(app);
}

fn avatar_rows(a: &Value) -> Vec<SheetRow> {
    let set = |k: &str, v: Value| json!({ k: v }).to_string();
    let mut out = Vec::new();
    let flag = |label: &str, key: &str, out: &mut Vec<SheetRow>| {
        let on = a[key].as_bool() == Some(true);
        out.push(row(
            "toggle",
            label,
            if on { "вкл" } else { "выкл" },
            if on { 1.0 } else { 0.0 },
            "avatar",
            set(key, json!(!on)),
        ));
    };
    flag("Окно Элизы на рабочем столе", "desktop", &mut out);
    let choice = |title: &str, key: &str, opts: &[(&str, &str)], out: &mut Vec<SheetRow>| {
        out.push(sub(title));
        let cur = txt(&a[key]);
        out.push(btnrow(
            opts.iter()
                .map(|(v, l)| tile("", *l, "", "avatar", set(key, json!(v)), cur == *v))
                .collect(),
        ));
    };
    choice(
        "Как на рабочем столе",
        "desktop_mode",
        &[
            ("body", "телом по низу экрана"),
            ("window", "портрет в окошке"),
        ],
        &mut out,
    );
    choice(
        "Облик",
        "avatar_kind",
        &[("3d", "3D-модель"), ("2d", "портрет")],
        &mut out,
    );
    choice(
        "Размер",
        "size",
        &[("s", "маленькая"), ("m", "средняя"), ("l", "большая")],
        &mut out,
    );
    choice(
        "Качество",
        "quality",
        &[("high", "свечение"), ("low", "бережёт видеопамять")],
        &mut out,
    );
    choice(
        "Микрофон в панели",
        "voice_mode",
        &[
            ("off", "выкл"),
            ("button", "по кнопке"),
            ("always", "слушать всегда"),
        ],
        &mut out,
    );
    flag("Отзываться только на «Элиза, …»", "wake", &mut out);
    choice(
        "Озвучивать ответы (панель и окно)",
        "speak",
        &[
            ("never", "никогда"),
            ("voice", "на голос — голосом"),
            ("always", "всегда"),
        ],
        &mut out,
    );
    let sens = a["sensitivity"].as_i64().unwrap_or(3);
    out.push(sub("Чувствительность к речи"));
    out.push(btnrow(
        (1..=5)
            .map(|n| {
                tile(
                    "",
                    n.to_string(),
                    "",
                    "avatar",
                    set("sensitivity", json!(n)),
                    n == sens,
                )
            })
            .collect(),
    ));
    out.push(sub("Голос"));
    let cur = txt(&a["voice"]);
    let mut voices: Vec<SheetTile> = vec![tile(
        "",
        "свой (по умолчанию)",
        "",
        "avatar",
        set("voice", json!("")),
        cur.is_empty(),
    )];
    voices.extend(
        a["voices"]
            .as_array()
            .cloned()
            .unwrap_or_default()
            .iter()
            .map(|v| {
                tile(
                    "",
                    txt(&v["title"]),
                    "",
                    "avatar",
                    set("voice", v["key"].clone()),
                    txt(&v["key"]) == cur,
                )
            }),
    );
    crate::master::pack(&mut out, voices, 0, 560.0);
    if a["tts"].as_bool() != Some(true) {
        out.push(sub("⚠ синтез речи не поднят (плагин tts)."));
    }
    out
}

fn ide(d: &Value) -> Vec<CardRow> {
    let x = st();
    let mut tree = vec![];
    if x.ide_dir.is_empty() {
        let roots: Vec<String> = d["tree"]["entries"]
            .as_array()
            .cloned()
            .unwrap_or_default()
            .iter()
            .filter(|e| e["root"].as_bool() == Some(true))
            .map(|e| txt(&e["path"]))
            .collect();
        if !roots.is_empty() {
            *IDE_ROOTS.lock().unwrap() = roots;
        }
    }
    if !x.ide_dir.is_empty() {
        let roots = IDE_ROOTS.lock().unwrap().clone();
        let parent = std::path::Path::new(&x.ide_dir)
            .parent()
            .map(|p| p.display().to_string())
            .unwrap_or_default();
        let up = if roots.contains(&x.ide_dir)
            || !roots.iter().any(|r| parent.starts_with(r.as_str()))
        {
            String::new()
        } else {
            parent
        };
        tree.push(btnrow(vec![
            btn("↑ Выше", "ide_dir", up),
            btn("⌂ Корни", "ide_dir", ""),
        ]));
        tree.push(sub(&x.ide_dir));
    }
    for e in d["tree"]["entries"].as_array().cloned().unwrap_or_default() {
        let dir = e["dir"].as_bool() == Some(true);
        let path = txt(&e["path"]);
        let r = row(
            "file",
            if dir { "📁" } else { "📄" },
            txt(&e["name"]),
            if path == x.ide_file { 1.0 } else { 0.0 },
            if dir { "ide_dir" } else { "ide_file" },
            &path,
        );
        tree.push(r);
    }
    let mut repos = Vec::new();
    for r in d["project"]["repos"]
        .as_array()
        .cloned()
        .unwrap_or_default()
    {
        let files: Vec<String> = r["files"]
            .as_array()
            .map(|a| a.iter().map(txt).collect())
            .unwrap_or_default();
        repos.push(entry(
            txt(&r["name"]),
            format!(
                "{}\nизменено: {}",
                txt(&r["head"]),
                if files.is_empty() {
                    "ничего".into()
                } else {
                    files.join(", ")
                }
            ),
            txt(&r["path"]),
            false,
            vec![btn("Открыть", "ide_dir", txt(&r["path"]))],
        ));
    }
    let mut edit = Vec::new();
    if x.ide_file.is_empty() {
        edit.push(sub("Открой файл слева. Сохранение проверяет, не менял ли файл кто-то ещё (Элиза тоже пишет код)."));
    } else {
        let f = &d["file"];
        edit.push(btnrow(vec![
            tile(
                "",
                if x.ide_edit {
                    "👁 Просмотр"
                } else {
                    "✎ Правка"
                },
                "",
                "ide_mode",
                "",
                x.ide_edit,
            ),
            btn("Проверить", "ide_check", &x.ide_file),
            btn("Изменения", "ide_diff", &x.ide_file),
            btn("Тест", "ide_test", &x.ide_file),
            btn("Спросить Элизу", "ide_ask", &x.ide_file),
            btn("Закрыть", "ide_file", ""),
        ]));
        if let Some(e) = f["error"].as_str() {
            edit.push(sub(e));
        } else if x.ide_edit {
            let (text, hash) =
                crate::code_editor::draft(&x.ide_file, &txt(&f["text"]), &txt(&f["hash"]));
            let mut editor = row(
                "codeedit",
                &x.ide_file,
                "",
                0.0,
                "ide_save",
                format!("{}|{}", x.ide_file, hash),
            );
            editor.text = s(text);
            edit.push(editor);
        } else {
            let mut r = row("code", "", "", 0.0, "", "");
            r.rich = crate::highlight::code(&x.ide_file, &txt(&f["text"]), 900);
            edit.push(sub(format!(
                "{} · {} строк · просмотр",
                x.ide_file,
                txt(&f["text"]).lines().count()
            )));
            edit.push(r);
        }
        engineering::detail(&mut edit, f);
        if !x.ide_out.is_empty() {
            edit.push(pre(&x.ide_out));
        }
    }
    let mut git_cards = Vec::new();
    for g in d["git"].as_array().cloned().unwrap_or_default() {
        if g["git"].as_bool() != Some(true) {
            continue;
        }
        let root = txt(&g["root"]);
        let mut rows = vec![kv("ветка", txt(&g["branch"]))];
        for st in g["status"]
            .as_array()
            .cloned()
            .unwrap_or_default()
            .iter()
            .take(40)
        {
            let path = txt(&st["path"]);
            let full = format!("{}/{}", root.trim_end_matches('/'), path);
            rows.push(btnrow(vec![tile(
                "",
                if x.ide_selected.contains(&full) {
                    "Выбран для коммита"
                } else {
                    "Выбрать для коммита"
                },
                "",
                "ide_pick",
                &full,
                x.ide_selected.contains(&full),
            )]));
            rows.push(row(
                "file",
                txt(&st["code"]).trim(),
                &path,
                if full == x.ide_file { 1.0 } else { 0.0 },
                "ide_file",
                &full,
            ));
        }
        if g["status"].as_array().map(|a| a.is_empty()).unwrap_or(true) {
            rows.push(sub("Чисто — изменений нет."));
        }
        rows.push(sub("Последние коммиты"));
        for l in g["log"].as_array().cloned().unwrap_or_default() {
            rows.push(row("line", txt(&l), "", 0.0, "", ""));
        }
        rows.push(input(
            "Сообщение коммита — только выбранные файлы",
            "Коммит",
            "ide_commit",
            &root,
        ));
        git_cards.push(card(&format!("Git · {}", txt(&g["name"])), "", rows));
    }
    let mut out = vec![line(vec![
        wide(
            card(
                "Проект",
                "",
                if tree.is_empty() {
                    vec![sub("Пусто.")]
                } else {
                    tree
                },
            ),
            1.0,
        ),
        wide(
            card(
                if x.ide_file.is_empty() {
                    "Редактор"
                } else {
                    "Файл"
                },
                "",
                edit,
            ),
            3.0,
        ),
    ])];
    if !git_cards.is_empty() {
        out.push(line(git_cards));
    }
    out.push(line(vec![card(
        "Репозитории",
        "",
        if repos.is_empty() {
            vec![sub("Репозиториев нет.")]
        } else {
            repos
        },
    )]));
    out
}

fn design(d: &Value) -> Vec<CardRow> {
    let mut rows = vec![input(
        "Что сделать: «лендинг кофейни у моря», «экран настроек в стиле Сумерек»…",
        "Попросить Элизу",
        "design_ask",
        "",
    )];
    for p in d["projects"].as_array().cloned().unwrap_or_default() {
        let slug = txt(&p["slug"]);
        rows.push(entry(
            txt(&p["title"]),
            txt(&p["purpose"]),
            format!(
                "версий {} · {}",
                p["versions"].as_i64().unwrap_or(0),
                when(p["at"].as_f64().unwrap_or(0.0))
            ),
            false,
            vec![
                btn("Открыть в браузере", "design_open", &slug),
                btn("Обсудить с Элизой", "design_discuss", &slug),
            ],
        ));
    }
    if rows.len() == 1 {
        rows.push(sub(
            "Проектов пока нет — попроси макет, и он появится здесь.",
        ));
    }
    vec![line(vec![card(
        "Веб-макеты",
        "HTML-страницы и презентации Элизы (документы «Ириды» — в разделе «Дизайн»)",
        rows,
    )])]
}

fn selfdev(d: &Value, diff: &Value) -> Vec<CardRow> {
    if d.is_null() || d.get("error").is_some() {
        return Vec::new();
    }
    let mut rows = Vec::new();
    match d["pending"].as_object() {
        Some(p) => {
            let id = p.get("id").map(txt).unwrap_or_default();
            let said = p.get("said").map(txt).unwrap_or_default();
            let pick = |key: &str| {
                said.lines()
                    .find_map(|l| l.strip_prefix(key))
                    .unwrap_or("")
                    .trim()
                    .to_string()
            };
            rows.push(row(
                "line",
                format!("⏳ {}", p.get("title").map(txt).unwrap_or_default()),
                "",
                0.0,
                "",
                "",
            ));
            if !pick("Итог:").is_empty() {
                rows.push(sub(pick("Итог:")));
            }
            rows.push(sub(format!(
                "Почему: {}",
                if pick("Почему:").is_empty() {
                    p.get("why").map(txt).unwrap_or_default()
                } else {
                    pick("Почему:")
                }
            )));
            rows.push(sub(format!(
                "Тесты: {}",
                p.get("tests").map(txt).unwrap_or_default()
            )));
            rows.push(pre(p.get("stat").map(txt).unwrap_or_default()));
            rows.push(btnrow(vec![
                main_btn("Принять и выкатить", "selfdev", format!("accept|{id}")),
                danger("Отклонить", "selfdev", format!("reject|{id}")),
                btn("Дифф", "sd_diff", &id),
            ]));
            if let Some(text) = diff["diff"].as_str() {
                rows.push(pre(text.chars().take(20000).collect::<String>()));
            }
        }
        None => {
            rows.push(sub("Сейчас ничего не ждёт решения. В свободное время Элиза улучшает себя и ведущую в своей ветке и присылает сюда предложение."));
            rows.push(input(
                "Подсказать направление (можно пусто): «улучши погоду в партии»…",
                "Придумай улучшение сейчас",
                "selfdev_start",
                "",
            ));
        }
    }
    for r in d["proposals"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .filter(|r| txt(&r["state"]) != "ждёт")
        .take(8)
    {
        let mark = match txt(&r["state"]).as_str() {
            "принято" => "✓",
            "отклонено" => "✖",
            "в работе" => "…",
            _ => "·",
        };
        let why = txt(&r["reason"]);
        rows.push(row(
            "line",
            format!("{mark} {}", txt(&r["title"])),
            why,
            0.0,
            "",
            "",
        ));
    }
    vec![line(vec![card(
        "Улучшения Элизы",
        "её ветка · в живой код — только с твоего «Принять»",
        rows,
    )])]
}

fn lab(d: &Value) -> Vec<CardRow> {
    let busy = d["busy"].as_bool() == Some(true);
    let mut out = vec![line(vec![card(
        "Лаборатория",
        if busy {
            "опыт идёт…"
        } else {
            "песочница: без сети, настоящие файлы не меняются"
        },
        vec![input(
            "Идея для опыта: «проверь, ускорит ли кэш разбор указаний»…",
            if busy {
                "Опыт идёт…"
            } else {
                "Поставить опыт"
            },
            "lab_start",
            "",
        )],
    )])];
    for e in d["experiments"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .take(30)
    {
        let mut rows = Vec::new();
        if !txt(&e["idea"]).is_empty() {
            rows.push(sub(format!("Идея: {}", txt(&e["idea"]))));
        }
        rows.push(row(
            "line",
            if txt(&e["result"]).is_empty() {
                "Итога пока нет.".to_string()
            } else {
                txt(&e["result"])
            },
            "",
            0.0,
            "",
            "",
        ));
        for (i, r) in e["runs"]
            .as_array()
            .cloned()
            .unwrap_or_default()
            .iter()
            .enumerate()
        {
            let id = format!("lab:{}:{i}", txt(&e["id"]));
            let open = crate::game_sheet::is_open(&id);
            rows.push(row(
                "group",
                format!(
                    "{} запуск {}",
                    if r["rc"].as_i64() == Some(0) {
                        "✓"
                    } else {
                        "✗"
                    },
                    i + 1
                ),
                format!("{} · {} с", txt(&r["lang"]), txt(&r["spent"])),
                if open { 1.0 } else { 0.0 },
                "toggle",
                &id,
            ));
            if open {
                rows.push(pre(format!(
                    "{}\n── вывод ──\n{}",
                    txt(&r["code"]),
                    txt(&r["out"])
                )));
            }
        }
        rows.push(btnrow(vec![btn(
            "Обсудить с Элизой",
            "lab_discuss",
            txt(&e["id"]),
        )]));
        out.push(line(vec![card(
            &txt(&e["title"]),
            format!(
                "{} · {}",
                txt(&e["by"]),
                when(e["at"].as_f64().unwrap_or(0.0))
            ),
            rows,
        )]));
    }
    out
}

fn post(app: &AppWindow, client: &Client, path: &'static str, body: Value) {
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let saving = if path == "/api/ide/save" {
            Some((txt(&body["path"]), txt(&body["text"])))
        } else {
            None
        };
        let answer = client.post(path, body);
        let _ = weak.upgrade_in_event_loop(move |app| {
            match answer {
                Ok(v) => {
                    if v["saved"].as_bool() == Some(true)
                        && let Some((path, text)) = saving
                    {
                        crate::code_editor::saved(&path, &text, &txt(&v["hash"]));
                    }
                    if let Some(e) = v["error"].as_str() {
                        crate::toast(&app, e, true);
                    } else if v["ok"].as_bool() == Some(false) {
                        crate::toast(
                            &app,
                            v["output"].as_str().unwrap_or("Действие не выполнено"),
                            true,
                        );
                    } else if let Some(r) = v["result"].as_str() {
                        crate::toast(&app, r, false);
                    }
                }
                Err(e) => crate::toast(&app, &e, true),
            }
            reload(&app, &client);
        });
    });
}

fn ask_eliza(app: &AppWindow, text: String) {
    app.set_page(1);
    app.invoke_send(s(text));
}

fn split(arg: &str) -> (String, String) {
    let (a, b) = arg.split_once('|').unwrap_or((arg, ""));
    (a.to_string(), b.to_string())
}

pub fn act(app: &AppWindow, client: &Client, action: &str, arg: &str) {
    let (a, b) = split(arg);
    match action {
        "refresh" => reload(app, client),
        "catalog_detail" => {
            set(|x| x.open = arg.into());
            redraw(app);
        }
        "issues" => {
            set(|x| x.issues = !x.issues);
            redraw(app);
        }
        "filter_clear" => act_value(app, client, "filter", "", ""),
        "draft" => {
            app.set_page(1);
            app.invoke_append_draft(s(arg));
        }
        "cfg_mode" => {
            set(|x| x.cfg_text = arg == "text");
            redraw(app);
        }
        "cfg_toggle" => {
            let (id, on) = split(arg);
            crate::game_sheet::OPEN
                .lock()
                .unwrap()
                .get_or_insert_with(Default::default)
                .insert(id, on == "1");
            redraw(app);
        }
        "cfg_set" => {
            let (line, v) = split(arg);
            cfg_edit(app, line.parse().unwrap_or(usize::MAX), &v);
        }
        "cfg_drop" => {
            set(|x| x.cfg_draft = None);
            redraw(app);
        }
        "cfg_save" => {
            if let Some(text) = st().cfg_draft.clone() {
                set(|x| x.cfg_draft = None);
                post(app, client, "/api/settings", json!({ "toml": text }));
            }
        }
        "reset" => {
            set(|x| {
                x.ide_dir.clear();
                x.ide_file.clear();
                x.open.clear();
                x.filter.clear();
            });
            reload(app, client);
        }
        "scope" => {
            set(|x| {
                x.scope = arg.to_string();
                x.search.clear();
                x.editing = 0;
            });
            redraw(app);
        }
        "open" => {
            set(|x| x.open = arg.to_string());
            reload(app, client);
        }
        "fact_edit" => {
            set(|x| x.editing = arg.parse().unwrap_or(0));
            redraw(app);
        }
        "mem" => post(
            app,
            client,
            "/api/memory",
            json!({ "action": a, "id": b.parse::<i64>().unwrap_or(0) }),
        ),
        "habit" => post(
            app,
            client,
            "/api/habits",
            json!({ "action": a, "id": b.parse::<i64>().unwrap_or(0) }),
        ),
        "habit_recompute" => post(
            app,
            client,
            "/api/habits",
            json!({ "action": "recompute", "scope": arg }),
        ),
        "trait" => post(
            app,
            client,
            "/api/traits",
            json!({ "action": a, "id": b.parse::<i64>().unwrap_or(0) }),
        ),
        "work-confirm" => {
            set(|x| x.open = arg.to_owned());
            redraw(app);
        }
        "work" => {
            let (id, status) = split(&b);
            set(|x| x.open.clear());
            post(app, client, "/api/work", json!({
                "action": a, "id": id.parse::<i64>().unwrap_or_default(), "status": status,
            }));
        }
        "goal" => post(
            app,
            client,
            "/api/goal",
            json!({ "action": a, "id": b.parse::<i64>().unwrap_or(0) }),
        ),
        "selfdev" => post(app, client, "/api/selfdev", json!({ "action": a, "id": b })),
        "sd_diff" => {
            set(|x| x.open = format!("sd_diff:{arg}"));
            reload(app, client);
        }
        "task" => post(app, client, "/api/tasks", json!({ "action": a, "id": b })),
        "skill" => post(
            app,
            client,
            "/api/skills",
            json!({ "action": a, "name": b }),
        ),
        "flag" => post(
            app,
            client,
            "/api/flags/set",
            json!({ "key": a, "value": b == "1" }),
        ),
        "avatar" => {
            let v: Value = serde_json::from_str(arg).unwrap_or(Value::Null);
            post(app, client, "/api/avatar/settings", v);
        }
        "ide_mode" => {
            set(|x| x.ide_edit = !x.ide_edit);
            redraw(app);
        }
        "ide_dir" => {
            set(|x| x.ide_dir = arg.to_string());
            reload(app, client);
        }
        "ide_file" => {
            set(|x| {
                x.ide_file = arg.to_string();
                x.ide_out.clear();
                x.ide_selection.clear();
                x.ide_diagnostics = Value::Null;
            });
            reload(app, client);
        }
        "ide_check" => engineering::run(app, client, arg, "check"),
        "ide_test" => engineering::run(app, client, arg, "test"),
        "ide_cancel" => {
            set(|x| x.ide_cancel_requested = true);
            redraw(app);
        }
        "ide_pick" => {
            set(|x| {
                if x.ide_selected.contains(&arg.to_string()) {
                    x.ide_selected.retain(|p| p != arg);
                } else {
                    x.ide_selected.push(arg.to_string());
                }
            });
            redraw(app);
        }
        "ide_diag" => {
            set(|x| {
                x.ide_file = a.clone();
                x.ide_selection = format!("{b}:{b}");
            });
            reload(app, client);
        }
        "ide_diff" => {
            let weak = app.as_weak();
            let client = client.clone();
            let path = arg.to_string();
            let what = action.to_string();
            std::thread::spawn(move || {
                let got = match what.as_str() {
                    "ide_check" => client.post("/api/ide/check", json!({ "path": path })),
                    "ide_test" => client.post("/api/ide/test", json!({ "path": path })),
                    _ => client.get(&format!("/api/ide/diff?path={}", enc(&path))),
                };
                let out = match got {
                    Ok(v) => v["out"]
                        .as_str()
                        .or(v["diff"].as_str())
                        .or(v["result"].as_str())
                        .map(str::to_string)
                        .unwrap_or_else(|| serde_json::to_string_pretty(&v).unwrap_or_default()),
                    Err(e) => format!("ошибка: {e}"),
                };
                let _ = weak.upgrade_in_event_loop(move |app| {
                    set(|x| {
                        x.ide_out = if out.trim().is_empty() {
                            "(пусто — замечаний нет)".into()
                        } else {
                            out
                        }
                    });
                    redraw(&app);
                });
            });
        }
        "ide_ask" => engineering::ask(app, client, arg),
        "design_open" => {
            let _ = std::process::Command::new("xdg-open")
                .arg(format!(
                    "{}/design/{}/index.html",
                    crate::daemon::base(),
                    enc(arg)
                ))
                .spawn();
        }
        "design_discuss" => ask_eliza(
            app,
            format!("Посмотри макет «{arg}» (design_look) и скажи, что бы ты улучшила."),
        ),
        "lab_discuss" => {
            let d = DATA.lock().unwrap().clone();
            let e = d["lab"]["experiments"]
                .as_array()
                .cloned()
                .unwrap_or_default()
                .into_iter()
                .find(|e| txt(&e["id"]) == arg)
                .unwrap_or(Value::Null);
            ask_eliza(
                app,
                format!(
                    "Смотрю твой опыт в лаборатории: «{}». Итог: {} Что из этого стоит взять в проект?",
                    txt(&e["title"]),
                    txt(&e["result"])
                ),
            );
        }
        "toggle" => {
            crate::game_sheet::toggle(arg);
            redraw(app);
        }
        _ => {}
    }
}

pub fn act_value(app: &AppWindow, client: &Client, action: &str, arg: &str, value: &str) {
    let value = value.to_string();
    match action {
        "filter" => {
            set(|x| x.filter = value.trim().to_string());
            let x = st();
            if (x.page, x.tab) == (6, 5) {
                reload(app, client)
            } else {
                redraw(app)
            }
        }
        "mem_search" => {
            let weak = app.as_weak();
            let client = client.clone();
            let scope = st().scope;
            std::thread::spawn(move || {
                let got = client.get(&format!(
                    "/api/memory/search?q={}&scope={}",
                    enc(&value),
                    enc(&scope)
                ));
                let text = match got {
                    Ok(v) => v["text"]
                        .as_str()
                        .filter(|t| !t.is_empty())
                        .unwrap_or("Ничего не нашлось.")
                        .to_string(),
                    Err(e) => format!("ошибка: {e}"),
                };
                let _ = weak.upgrade_in_event_loop(move |app| {
                    set(|x| x.search = text);
                    redraw(&app);
                });
            });
        }
        "persona" => post(
            app,
            client,
            "/api/memory",
            json!({ "action": "persona_save", "scope": arg, "text": value }),
        ),
        "fact_add" => post(
            app,
            client,
            "/api/memory",
            json!({ "action": "fact_add", "scope": arg, "text": value }),
        ),
        "fact_update" => {
            set(|x| x.editing = 0);
            post(
                app,
                client,
                "/api/memory",
                json!({ "action": "fact_update", "id": arg.parse::<i64>().unwrap_or(0), "text": value }),
            );
        }
        "trait_add" => post(
            app,
            client,
            "/api/traits",
            json!({ "action": "add", "scope": arg, "text": value, "kind": "preference", "origin": "хозяин в десктопе" }),
        ),
        "skill_save" => post(
            app,
            client,
            "/api/skills",
            json!({ "action": "update", "name": arg, "body": value }),
        ),
        "settings_save" => {
            set(|x| x.cfg_draft = None);
            post(app, client, "/api/settings", json!({ "toml": value }));
        }
        "cfg_set" => cfg_edit(app, arg.parse().unwrap_or(usize::MAX), &value),
        "ide_save" => {
            let (path, hash) = split(arg);
            post(
                app,
                client,
                "/api/ide/save",
                json!({ "path": path, "text": value, "hash": hash }),
            );
        }
        "lab_start" => post(app, client, "/api/lab", json!({ "idea": value })),
        "selfdev_start" => post(
            app,
            client,
            "/api/selfdev",
            json!({ "action": "start", "idea": value }),
        ),
        "ide_commit" => engineering::commit(app, client, arg, &value),
        "ide_selection" => {
            set(|x| x.ide_selection = value);
            redraw(app);
        }
        "ide_symbol" => engineering::symbols(app, client, arg, &value),
        "design_ask" => ask_eliza(
            app,
            format!(
                "Сделай в дизайн-студии: {value}. Начни с design_new, сверстай, посмотри design_look и доведи."
            ),
        ),
        _ => {}
    }
}

static GARDEN_SOURCE: crate::player::Source = crate::player::Source::new();
static GARDEN_PICTURE: AtomicU64 = AtomicU64::new(0);

fn garden_moment(i: i32) -> Value {
    DATA.lock().unwrap()["garden"]["moments"]
        .get(i as usize)
        .cloned()
        .unwrap_or(Value::Null)
}

pub fn garden_pick(app: &AppWindow, i: i32) {
    let mo = garden_moment(i);
    if mo.is_null() {
        return;
    }
    set(|x| x.open = i.to_string());
    GARDEN_SOURCE.stop();
    let picture = GARDEN_PICTURE.fetch_add(1, Ordering::Relaxed) + 1;
    app.set_garden_playing(false);
    app.set_garden_open(crate::garden::moment_text(&mo));
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let buf = crate::garden::art(&mo, 360, 360);
        let _ = weak.upgrade_in_event_loop(move |app| {
            if GARDEN_PICTURE.load(Ordering::Relaxed) != picture || garden_moment(i) != mo {
                return;
            }
            let mut m = crate::garden::moment_text(&mo);
            m.art = slint::Image::from_rgba8(buf);
            app.set_garden_open(m);
        });
    });
}

pub fn garden_play(app: &AppWindow) {
    if GARDEN_SOURCE.current().live() {
        GARDEN_SOURCE.stop();
        app.set_garden_playing(false);
        return;
    }
    let i: i32 = st().open.parse().unwrap_or(-1);
    let mo = garden_moment(i);
    if mo.is_null() {
        return;
    }
    let ticket = GARDEN_SOURCE.reserve();
    app.set_garden_playing(true);
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let rate = crate::player::output_rate().unwrap_or(44_100);
        let result = ticket.play(crate::garden::sound(&mo, rate), rate, 1);
        let _ = weak.upgrade_in_event_loop(move |app| {
            if GARDEN_SOURCE.release(ticket) {
                app.set_garden_playing(false);
                if let Err(error) = result {
                    crate::toast(&app, &error, true);
                }
            }
        });
    });
}

pub fn garden_recall(app: &AppWindow) {
    let i: i32 = st().open.parse().unwrap_or(-1);
    let mo = garden_moment(i);
    if mo.is_null() {
        return;
    }
    ask_eliza(
        app,
        format!(
            "Помнишь наш разговор «{}»? {} Давай вспомним его вместе.",
            txt(&mo["title"]),
            txt(&mo["why"])
        ),
    );
}

pub fn preset_ide_file(path: &str, edit: bool) {
    set(|x| {
        x.ide_file = path.to_string();
        x.ide_edit = edit;
    });
}

fn command_is_check(command: &str) -> bool {
    let command = command.to_lowercase();
    [
        "test",
        "check",
        "ruff",
        "pytest",
        "cargo build",
        "node --check",
        "mypy",
    ]
    .into_iter()
    .any(|word| command.contains(word))
}

fn work_summary(
    files: &BTreeSet<String>,
    reads: &BTreeSet<String>,
    commands: &[(String, bool)],
) -> String {
    let mut lines = Vec::new();
    let names: Vec<String> = files
        .iter()
        .filter(|path| !path.is_empty())
        .take(4)
        .cloned()
        .collect();
    if !names.is_empty() {
        lines.push(format!(
            "{}: {}",
            if files.len() == 1 {
                "Файл"
            } else {
                "Файлы"
            },
            names.join(", ")
        ));
    }
    if !reads.is_empty() {
        lines.push(format!("Прочитано файлов: {}", reads.len()));
    }
    if !commands.is_empty() {
        let checks = commands
            .iter()
            .filter(|(command, _)| command_is_check(command))
            .count();
        let examples = commands
            .iter()
            .take(2)
            .map(|(command, ok)| {
                format!(
                    "{}{}",
                    if *ok { "" } else { "✗ " },
                    command.chars().take(72).collect::<String>()
                )
            })
            .collect::<Vec<_>>()
            .join(" · ");
        lines.push(format!(
            "{} · {} проверок: {}",
            commands.len(),
            checks,
            examples
        ));
    }
    lines.join("\n")
}

fn turn_ask(ask: &str) -> String {
    let mut rest = ask.trim_start();
    while rest.starts_with('[') {
        match rest.find(']') {
            Some(end) => rest = rest[end + 1..].trim_start(),
            None => break,
        }
    }
    let rest = if rest.is_empty() { ask.trim() } else { rest };
    if rest.is_empty() {
        "ход".to_string()
    } else {
        rest.chars().take(160).collect()
    }
}

fn tool_chips(tools: &[(String, bool)]) -> Vec<(String, bool)> {
    let mut groups: Vec<(String, bool, usize)> = Vec::new();
    for (name, ok) in tools {
        match groups.iter_mut().find(|g| &g.0 == name && g.1 == *ok) {
            Some(g) => g.2 += 1,
            None => groups.push((name.clone(), *ok, 1)),
        }
    }
    let more = groups.len().saturating_sub(5);
    let mut out: Vec<(String, bool)> = groups
        .into_iter()
        .take(5)
        .map(|(name, ok, n)| {
            let mark = if ok { "" } else { "✗ " };
            (
                if n > 1 {
                    format!("{mark}{name} ×{n}")
                } else {
                    format!("{mark}{name}")
                },
                ok,
            )
        })
        .collect();
    if more > 0 {
        out.push((format!("+{more}"), true));
    }
    out
}

pub fn open_code(app: &AppWindow, client: &Client, path: &str, offset: i32) {
    set(|x| {
        x.ide_file = path.to_string();
        x.ide_edit = true;
        x.ide_out.clear();
    });
    let assist = app.global::<crate::CodeAssist>();
    assist.set_destination(crate::s(path));
    assist.set_offset(offset);
    assist.set_arriving(true);
    reload(app, client);
}

#[cfg(test)]
mod turn_tests {
    use super::{command_is_check, tool_chips, turn_ask, work_summary};
    use std::collections::BTreeSet;

    #[test]
    fn skill_hint_is_not_the_ask() {
        let ask = "[похоже, сюда просятся навыки: design-direction (по слову «интерфейс»). Загрузи те, что про эту задачу, прежде чем делать]\nРазбери код игры";
        assert_eq!(turn_ask(ask), "Разбери код игры");
        assert_eq!(turn_ask("[a] [b] привет"), "привет");
        assert_eq!(turn_ask("просто вопрос"), "просто вопрос");
        assert_eq!(turn_ask("[только приписка]"), "[только приписка]");
    }

    #[test]
    fn many_calls_fold_into_few_chips() {
        let mut tools: Vec<(String, bool)> =
            vec![("skill_load".into(), true), ("tool_search".into(), true)];
        tools.extend((0..12).map(|_| ("gamesmith_unity_code".to_string(), true)));
        tools.push(("gamesmith_unity_cheat".into(), false));
        tools.extend((0..16).map(|_| ("gamesmith_unity_cheat".to_string(), true)));
        tools.extend(["a", "b", "c"].iter().map(|x| (x.to_string(), true)));
        let chips = tool_chips(&tools);
        assert_eq!(chips[2].0, "gamesmith_unity_code ×12");
        assert_eq!(chips[3], ("✗ gamesmith_unity_cheat".to_string(), false));
        assert_eq!(chips[4].0, "gamesmith_unity_cheat ×16");
        assert_eq!(chips.last().unwrap().0, "+3");
        assert_eq!(chips.len(), 6);
    }

    #[test]
    fn work_report_contains_files_commands_and_checks() {
        let files = BTreeSet::from([
            "desktop/app/src/main.rs".into(),
            "plugins/tts/plugin.py".into(),
        ]);
        let reads = BTreeSet::from(["plugins/tts/zonos.py".into()]);
        let commands = vec![
            ("cargo test --release".into(), true),
            ("ruff check plugins/tts".into(), true),
        ];
        let summary = work_summary(&files, &reads, &commands);
        assert!(summary.contains("main.rs"));
        assert!(summary.contains("Прочитано файлов: 1"));
        assert!(summary.contains("2 проверок"));
        assert!(command_is_check("cargo build --release"));
        assert!(!command_is_check("git status"));
    }
}
