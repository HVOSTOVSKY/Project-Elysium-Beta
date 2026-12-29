
use crate::daemon::Client;
use crate::{AppWindow, GameBtn, GameOpt, Games};
use serde_json::{Value, json};
use slint::{ComponentHandle, ModelRc, SharedString, VecModel};
use std::cell::RefCell;
use std::collections::HashMap;

thread_local! {
    static VALUES: RefCell<HashMap<String, Vec<Value>>> = RefCell::new(HashMap::new());
}

fn s(x: impl AsRef<str>) -> SharedString {
    SharedString::from(x.as_ref())
}

fn items(list: &[&str]) -> ModelRc<SharedString> {
    ModelRc::new(VecModel::from(list.iter().map(s).collect::<Vec<_>>()))
}

fn opt(
    key: &str,
    label: &str,
    note: &str,
    names: &[&str],
    current: usize,
    enabled: bool,
) -> GameOpt {
    GameOpt {
        key: s(key),
        label: s(label),
        note: s(note),
        items: items(names),
        current: current as i32,
        enabled,
    }
}

fn btn(op: &str, text: &str, about: &str) -> GameBtn {
    GameBtn {
        op: s(op),
        text: s(text),
        about: s(about),
        main: false,
        icon: s(""),
    }
}

fn show(app: &AppWindow, d: &Value) {
    let g = app.global::<Games>();
    let mut rows = Vec::new();
    let mut values: HashMap<String, Vec<Value>> = HashMap::new();
    let ch = &d["cheats"];
    rows.push(opt(
        "cheats",
        ch["label"].as_str().unwrap_or("Меню F10"),
        ch["note"].as_str().unwrap_or(""),
        &["выкл", "вкл"],
        (ch["on"].as_bool() == Some(true)) as usize,
        ch["enabled"].as_bool() == Some(true),
    ));
    values.insert("cheats".into(), vec![json!(false), json!(true)]);
    rows.push(opt(
        "keep_eliza",
        "Элиза рядом — не выгружать модель",
        "для лёгких игр: подсказки прямо в игре, но видеопамять остаётся занятой",
        &["выкл", "вкл"],
        (d["keep_eliza"].as_bool() == Some(true)) as usize,
        true,
    ));
    values.insert("keep_eliza".into(), vec![json!(false), json!(true)]);
    for o in d["overrides"].as_array().into_iter().flatten() {
        let key = format!("ov:{}", o["key"].as_str().unwrap_or(""));
        let cur = match o["value"].as_bool() {
            None => 0,
            Some(true) => 1,
            Some(false) => 2,
        };
        rows.push(opt(
            &key,
            o["label"].as_str().unwrap_or(""),
            "",
            &["авто", "вкл", "выкл"],
            cur,
            true,
        ));
        values.insert(key, vec![Value::Null, json!(true), json!(false)]);
    }
    for c in d["choices"].as_array().into_iter().flatten() {
        let key = c["key"].as_str().unwrap_or("").to_string();
        let options: Vec<&Value> = c["options"].as_array().into_iter().flatten().collect();
        let names: Vec<&str> = options
            .iter()
            .map(|o| o["label"].as_str().unwrap_or("?"))
            .collect();
        let cur = options
            .iter()
            .position(|o| o["value"] == c["current"])
            .unwrap_or(0);
        rows.push(opt(
            &key,
            c["label"].as_str().unwrap_or(""),
            "",
            &names,
            cur,
            true,
        ));
        values.insert(key, options.iter().map(|o| o["value"].clone()).collect());
    }
    let gfx: Vec<&Value> = d["graphics"].as_array().into_iter().flatten().collect();
    if !gfx.is_empty() {
        rows.push(opt(
            "",
            "Графика",
            "авто — решает GameSmith по игре, карте и сборке Proton; вкл/выкл — твоё слово",
            &[],
            0,
            true,
        ));
    }
    for c in gfx {
        let key = c["key"].as_str().unwrap_or("").to_string();
        let options: Vec<&Value> = c["options"].as_array().into_iter().flatten().collect();
        let names: Vec<&str> = options
            .iter()
            .map(|o| o["label"].as_str().unwrap_or("?"))
            .collect();
        let cur = options
            .iter()
            .position(|o| o["value"] == c["current"])
            .unwrap_or(0);
        rows.push(opt(
            &key,
            c["label"].as_str().unwrap_or(""),
            c["note"].as_str().unwrap_or(""),
            &names,
            cur,
            c["enabled"].as_bool() == Some(true),
        ));
        values.insert(key, options.iter().map(|o| o["value"].clone()).collect());
    }
    VALUES.with(|v| *v.borrow_mut() = values);

    let mut notes = Vec::new();
    let mut btns = Vec::new();
    if d["running"].as_array().is_some_and(|p| !p.is_empty()) {
        btns.push(btn(
            "stop",
            "Закрыть игру",
            "Завершить игру и все её процессы",
        ));
    }
    if let Some(l) = d["loader"].as_object() {
        notes.push(format!(
            "{} {}",
            l["note"].as_str().unwrap_or(""),
            l["hotkeys"].as_str().unwrap_or("")
        ));
        if matches!(l["phase"].as_str(), Some("missing" | "broken" | "degraded")) {
            let size = l["download"].as_str().unwrap_or("");
            btns.push(btn(
                "loader_install",
                &format!("Поставить загрузчик · {size}"),
                "Скачает загрузчик модов и положит в папку игры; «Убрать» вернёт как было",
            ));
        }
        if l["installed"].as_bool() == Some(true) {
            btns.push(btn(
                "loader_remove",
                "Убрать загрузчик",
                "Удалит только файлы, которые ставил GameSmith",
            ));
        }
    }
    if let Some(i) = d["index"].as_object() {
        notes.push(i["note"].as_str().unwrap_or("").to_string());
        if i["protected"].as_bool() != Some(true) {
            let again = i["ready"].as_bool() == Some(true);
            btns.push(btn(
                "index",
                if again {
                    "Разобрать заново"
                } else {
                    "Разобрать игру"
                },
                "Изучить события и переменные, чтобы меню F10 показывало их по-человечески",
            ));
        }
    }
    if d["patched"].as_bool() == Some(true) {
        btns.push(btn(
            "revert_patch",
            "Убрать чит-меню из папки",
            "Вернуть файлы игры как были",
        ));
    }
    if d["steam_changed"].as_bool() == Some(true) {
        btns.push(btn(
            "restore_steam",
            "Вернуть параметры Steam",
            "Стереть то, что лаунчер вписал в свойства игры",
        ));
    }
    btns.push(btn(
        "log",
        "Лог запуска",
        "Открыть последний лог: почему игра не поднялась",
    ));
    btns.push(btn(
        "forget",
        "Убрать из библиотеки",
        "Файлы игры не трогаются",
    ));
    g.set_s_cfg_note(s(notes
        .iter()
        .map(|n| n.trim())
        .filter(|n| !n.is_empty())
        .collect::<Vec<_>>()
        .join("\n")));
    g.set_s_opts(ModelRc::new(VecModel::from(rows)));
    g.set_s_btns(ModelRc::new(VecModel::from(btns)));
}

pub fn run(app: &AppWindow, client: &Client, op: &str, arg: &str) {
    let g = app.global::<Games>();
    if g.get_s_busy() {
        return;
    }
    let key = g.get_s_key().to_string();
    let body = match op {
        "" => None,
        "opt" => {
            let (k, i) = arg.split_once('|').unwrap_or((arg, "0"));
            let i: usize = i.parse().unwrap_or(0);
            let Some(value) = VALUES.with(|v| v.borrow().get(k).and_then(|l| l.get(i).cloned()))
            else {
                return;
            };
            Some(json!({"action": "gamesmith_game", "op": "set", "root": key,
                        "arg": json!({"key": k, "value": value}).to_string()}))
        }
        _ => Some(json!({"action": "gamesmith_game", "op": "do", "root": key, "arg": arg})),
    };
    g.set_s_busy(true);
    g.set_s_status(s(match arg {
        "loader_install" => "качаю и ставлю загрузчик…",
        "index" => "разбираю игру…",
        "stop" => "закрываю игру…",
        _ if body.is_none() => "загружаю…",
        _ => "записываю…",
    }));
    let weak = app.as_weak();
    let c = client.clone();
    let (op, arg) = (op.to_string(), arg.to_string());
    std::thread::spawn(move || {
        let got = match body {
            None => c.get(&format!(
                "/api/gamesmith?view=settings&q={}",
                crate::daemon::enc(&key)
            )),
            Some(b) => c.post_slow("/api/control", b),
        };
        let _ = weak.upgrade_in_event_loop(move |app| {
            let g = app.global::<Games>();
            g.set_s_busy(false);
            if g.get_s_key().as_str() != key {
                return;
            }
            match got {
                Ok(d) if d.get("error").is_none() => {
                    g.set_s_status(s(""));
                    let message = d["message"].as_str().unwrap_or("");
                    if op == "gdo" && arg == "log" {
                        let _ = std::process::Command::new("xdg-open").arg(message).spawn();
                    } else if !message.is_empty() {
                        crate::toast(&app, message, false);
                    }
                    if d["forgotten"].as_bool() == Some(true) {
                        g.invoke_act(s("close"), s(""));
                        g.invoke_act(s("refresh"), s(""));
                        return;
                    }
                    show(&app, &d);
                    if !op.is_empty() {
                        g.invoke_act(s("reload-detail"), s(""));
                    }
                }
                Ok(d) => g.set_s_status(s(format!(
                    "Не вышло: {}",
                    d["error"].as_str().unwrap_or("?")
                ))),
                Err(e) => g.set_s_status(s(format!("Демон не ответил: {e}"))),
            }
        });
    });
}
