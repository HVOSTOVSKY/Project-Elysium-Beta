use crate::code_editor_logic::{self as logic, Drafts};
use crate::daemon::Client;
use crate::{
    AppWindow, CodeEdit, CodeIssue, CodeLine, CodePosition, CodeToken, CodeTools, model, s,
};
use slint::{Color, ComponentHandle};
use std::sync::{
    Mutex,
    atomic::{AtomicU64, Ordering},
};

static DRAFTS: Mutex<Option<Drafts>> = Mutex::new(None);
static CHECK: AtomicU64 = AtomicU64::new(0);

pub fn draft(path: &str, text: &str, hash: &str) -> (String, String) {
    DRAFTS
        .lock()
        .unwrap()
        .get_or_insert_with(Drafts::default)
        .open(path, text, hash)
}
pub fn saved(path: &str, text: &str, hash: &str) {
    DRAFTS
        .lock()
        .unwrap()
        .get_or_insert_with(Drafts::default)
        .saved(path, text, hash);
}

pub fn wire(app: &AppWindow, client: Client) {
    app.global::<CodeTools>()
        .on_outline(|text| logic::code_outline(&text).into());
    app.global::<CodeTools>()
        .on_columns(|text| logic::columns(&text) as i32);
    app.global::<CodeTools>()
        .on_highlight(|path, text, first, count| {
            model(
                logic::lines(&path, &text, first.max(0) as usize, count.max(0) as usize)
                    .into_iter()
                    .map(|line| CodeLine {
                        number: line.number as i32,
                        indent: line.indent as i32,
                        tokens: model(
                            line.tokens
                                .into_iter()
                                .map(|token| CodeToken {
                                    prefix: s(token.prefix),
                                    text: s(token.text),
                                    tone: match token.kind {
                                        "keyword" => Color::from_rgb_u8(201, 167, 255),
                                        "string" => Color::from_rgb_u8(255, 179, 138),
                                        "comment" => Color::from_rgb_u8(140, 128, 161),
                                        "number" => Color::from_rgb_u8(111, 227, 208),
                                        "function" => Color::from_rgb_u8(231, 209, 153),
                                        _ => Color::from_rgb_u8(232, 224, 245),
                                    },
                                })
                                .collect(),
                        ),
                    })
                    .collect(),
            )
        });
    app.global::<CodeTools>().on_position(|text, cursor| {
        let (line, column) = logic::position(&text, cursor.max(0) as usize);
        CodePosition {
            line: line as i32,
            column: column as i32,
        }
    });
    app.global::<CodeTools>()
        .on_command(|text, anchor, cursor, command| {
            let e = logic::command(
                &text,
                anchor.max(0) as usize,
                cursor.max(0) as usize,
                &command,
            );
            let select_end = if anchor != cursor && command != "newline" {
                (e.start + e.text.len()) as i32
            } else {
                -1
            };
            CodeEdit {
                start: e.start as i32,
                end: e.end as i32,
                text: s(e.text),
                select_end,
            }
        });
    let weak = app.as_weak();
    app.global::<CodeTools>().on_type_text(move |text| {
        if let Some(app) = weak.upgrade() {
            app.global::<CodeTools>().set_injecting(true);
            let key = if text.is_empty() {
                slint::platform::Key::Backspace.into()
            } else {
                text
            };
            app.window()
                .dispatch_event(slint::platform::WindowEvent::KeyPressed { text: key.clone() });
            app.window()
                .dispatch_event(slint::platform::WindowEvent::KeyReleased { text: key });
            app.global::<CodeTools>().set_injecting(false);
        }
    });
    app.global::<CodeTools>().on_edited(|path, text| {
        DRAFTS
            .lock()
            .unwrap()
            .get_or_insert_with(Drafts::default)
            .edit(&path, &text);
    });
    let weak = app.as_weak();
    let (send, jobs) = crate::latest::channel();
    app.global::<CodeTools>().on_check(move |path, text| {
        let seq = CHECK.fetch_add(1, Ordering::Relaxed) + 1;
        send((seq, path, text));
    });
    std::thread::spawn(move || {
        for (seq, path, text) in jobs {
            let result = client.post(
                "/api/ide/syntax",
                serde_json::json!({"path": path.as_str(), "text": text.as_str()}),
            );
            let _ = weak.upgrade_in_event_loop(move |app| {
                if seq != CHECK.load(Ordering::Relaxed) {
                    return;
                }
                let (status, issues) = match result {
                    Ok(v) => (
                        v["status"].as_str().unwrap_or("unavailable").to_string(),
                        v["diagnostics"]
                            .as_array()
                            .map(|rows| {
                                rows.iter()
                                    .map(|p| CodeIssue {
                                        line: p["line"].as_i64().unwrap_or(1) as i32,
                                        column: p["column"].as_i64().unwrap_or(1) as i32,
                                        message: s(p["message"]
                                            .as_str()
                                            .unwrap_or("Ошибка синтаксиса")),
                                    })
                                    .collect()
                            })
                            .unwrap_or_default(),
                    ),
                    Err(_) => ("unavailable".into(), vec![]),
                };
                let tools = app.global::<CodeTools>();
                tools.set_checked_path(path);
                tools.set_checked_text(text);
                tools.set_status(s(status));
                tools.set_issues(model(issues));
            });
        }
    });
}
