
use crate::daemon::Client;
use crate::{AppWindow, Games, Mods};
use serde_json::{Value, json};
use slint::{ComponentHandle, ModelRc, SharedString, VecModel};
use std::cell::RefCell;

thread_local! {
    static PATH: RefCell<String> = const { RefCell::new(String::new()) };
}

fn s(x: impl AsRef<str>) -> SharedString {
    SharedString::from(x.as_ref())
}

fn strings(v: &Value) -> Vec<String> {
    v.as_array()
        .into_iter()
        .flatten()
        .filter_map(|x| x.as_str().map(str::to_string))
        .collect()
}

fn list(items: Vec<String>) -> ModelRc<SharedString> {
    ModelRc::new(VecModel::from(
        items
            .into_iter()
            .map(SharedString::from)
            .collect::<Vec<_>>(),
    ))
}

pub fn show(app: &AppWindow, d: &Value) {
    let m = app.global::<Mods>();
    m.set_profiles(list(strings(&d["profiles"]["list"])));
    m.set_active(s(d["profiles"]["active"].as_str().unwrap_or("")));
    m.set_plugins(d["plugin_order"].as_bool() == Some(true));
    m.set_locked(d["locked"].as_bool() == Some(true));
}

pub fn reset(app: &AppWindow) {
    let m = app.global::<Mods>();
    m.set_has_plan(false);
    m.set_order_open(false);
    m.set_status(s(""));
    m.set_draft(s(""));
    PATH.with(|p| p.borrow_mut().clear());
}

fn plan_lines(plan: &Value) -> Vec<String> {
    let dests = strings(&plan["dests"]);
    let count = plan["count"].as_u64().unwrap_or(dests.len() as u64) as usize;
    let mut lines: Vec<String> = dests.iter().take(8).map(|d| format!("→ {d}")).collect();
    if count > lines.len() {
        lines.push(format!("…и ещё {} файл(ов)", count - lines.len()));
    }
    lines
}

fn show_plan(app: &AppWindow, plan: &Value) {
    let m = app.global::<Mods>();
    m.set_plan_label(s(plan["label"].as_str().unwrap_or("")));
    m.set_plan_name(s(plan["name"].as_str().unwrap_or("")));
    m.set_plan_target(s(plan["target"].as_str().unwrap_or("")));
    m.set_plan_lines(list(plan_lines(plan)));
    let strip = plan["strip"].as_str().unwrap_or("");
    let mut notes = strings(&plan["notes"]);
    if !strip.is_empty() {
        notes.insert(
            0,
            format!(
                "Обёртку «{}» срезаю — внутри лежит раскладка игры.",
                strip.trim_end_matches('/')
            ),
        );
    }
    m.set_plan_notes(s(notes.join("\n")));
    m.set_plan_warn(s(strings(&plan["warnings"]).join("\n")));
    m.set_plan_ok(plan["ok"].as_bool() == Some(true));
    m.set_has_plan(true);
}

fn call(
    app: &AppWindow,
    client: &Client,
    op: &str,
    arg: String,
    busy: &str,
    done: impl FnOnce(&AppWindow, Value) + Send + 'static,
) {
    let m = app.global::<Mods>();
    if m.get_busy() {
        return;
    }
    m.set_busy(true);
    m.set_status(s(busy));
    let key = app.global::<Games>().get_s_key().to_string();
    let body = json!({"action": "gamesmith_game", "op": op, "root": key, "arg": arg});
    let weak = app.as_weak();
    let c = client.clone();
    std::thread::spawn(move || {
        let got = c.post_slow("/api/control", body);
        let _ = weak.upgrade_in_event_loop(move |app| {
            let m = app.global::<Mods>();
            m.set_busy(false);
            m.set_status(s(""));
            if app.global::<Games>().get_s_key().as_str() != key {
                return; // A different game is already open.
            }
            match got {
                Ok(d) if d.get("error").is_none() => done(&app, d),
                Ok(d) => m.set_status(s(format!(
                    "Не вышло: {}",
                    d["error"].as_str().unwrap_or("?")
                ))),
                Err(e) => m.set_status(s(format!("Демон не ответил: {e}"))),
            }
        });
    });
}

fn inspect(app: &AppWindow, client: &Client, path: String, target: Option<String>) {
    PATH.with(|p| *p.borrow_mut() = path.clone());
    let arg = match target {
        Some(t) => json!({"path": path, "target": t}).to_string(),
        None => path,
    };
    call(
        app,
        client,
        "mod_inspect",
        arg,
        "разбираю мод…",
        |app, d| show_plan(app, &d["plan"]),
    );
}

fn pick(app: &AppWindow, client: &Client, folder: bool) {
    let weak = app.as_weak();
    let c = client.clone();
    let start = app.global::<Games>().get_s_key().to_string();
    std::thread::spawn(move || {
        let home = std::env::var("HOME").unwrap_or_default();
        let downloads = format!("{home}/Загрузки");
        let dir = if std::path::Path::new(&downloads).is_dir() {
            downloads
        } else {
            format!("{home}/Downloads")
        };
        let dialog = rfd::FileDialog::new().set_directory(&dir);
        let picked = if folder {
            dialog.set_title("Папка мода").pick_folder()
        } else {
            dialog
                .set_title("Мод: архив или файл")
                .add_filter(
                    "Моды",
                    &[
                        "zip", "7z", "rar", "tar", "gz", "xz", "zst", "dll", "pak", "esp", "esm",
                        "esl", "js", "rpy", "rpa",
                    ],
                )
                .add_filter("Все файлы", &["*"])
                .pick_file()
        };
        let Some(path) = picked else { return };
        let path = path.to_string_lossy().to_string();
        let _ = weak.upgrade_in_event_loop(move |app| {
            if app.global::<Games>().get_s_key().as_str() == start {
                inspect(&app, &c, path, None);
            }
        });
    });
}

pub fn act(app: &AppWindow, client: &Client, action: &str, arg: &str) {
    let m = app.global::<Mods>();
    match action {
        "add-file" => pick(app, client, false),
        "add-dir" => pick(app, client, true),
        "inspect-path" => inspect(app, client, arg.to_string(), None),
        "target" => {
            let path = PATH.with(|p| p.borrow().clone());
            if !path.is_empty() {
                inspect(app, client, path, Some(arg.trim().to_string()));
            }
        }
        "cancel" => reset(app),
        "install" => {
            let path = PATH.with(|p| p.borrow().clone());
            if path.is_empty() {
                return;
            }
            let want = json!({"path": path, "name": m.get_plan_name().trim(),
                              "target": m.get_plan_target().trim(), "enable": arg == "on"});
            call(
                app,
                client,
                "mod_install",
                want.to_string(),
                "ставлю мод…",
                |app, d| {
                    reset(app);
                    crate::toast(
                        app,
                        d["message"].as_str().unwrap_or("Мод поставлен."),
                        false,
                    );
                    crate::games::show_detail(app, &d);
                },
            );
        }
        "profile-save" | "profile-apply" => {
            let name = arg.trim().to_string();
            if name.is_empty() {
                return;
            }
            let op = action.replace('-', "_");
            call(
                app,
                client,
                &op,
                name,
                "записываю профиль…",
                |app, d| {
                    app.global::<Mods>().set_draft(s(""));
                    crate::toast(app, d["message"].as_str().unwrap_or(""), false);
                    crate::games::show_detail(app, &d);
                },
            );
        }
        "plugin-plan" | "plugin-apply" => {
            let op = action.replace('-', "_");
            call(
                app,
                client,
                &op,
                String::new(),
                "смотрю порядок плагинов…",
                |app, d| {
                    let m = app.global::<Mods>();
                    let p = &d["plugins"];
                    let mut note = strings(&p["errors"]);
                    if p["config_ready"].as_bool() != Some(true) {
                        note.push(
                            "plugins.txt не найден: запусти игру один раз, чтобы он появился."
                                .into(),
                        );
                    }
                    m.set_order(list(strings(&p["order"])));
                    m.set_order_note(s(note.join("\n")));
                    m.set_order_open(true);
                    if let Some(msg) = d["message"].as_str().filter(|x| !x.is_empty()) {
                        crate::toast(app, msg, false);
                    }
                },
            );
        }
        "order-close" => m.set_order_open(false),
        _ => {}
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn plan_lines_cap_and_count_the_rest() {
        let plan =
            json!({"dests": ["a", "b", "c", "d", "e", "f", "g", "h", "i", "j"], "count": 30});
        let lines = plan_lines(&plan);
        assert_eq!(lines.len(), 9);
        assert_eq!(lines[0], "→ a");
        assert_eq!(lines[8], "…и ещё 22 файл(ов)");
        assert_eq!(
            plan_lines(&json!({"dests": ["x"], "count": 1})),
            vec!["→ x".to_string()]
        );
    }
}
