use std::cell::RefCell;
use std::path::PathBuf;
use std::rc::Rc;
use std::time::{Duration, Instant};

use base64::Engine;
use slint::platform::{Key, PointerEventButton, WindowEvent};
use slint::{ComponentHandle, LogicalPosition, LogicalSize, Model};

use crate::{AppWindow, attach, s};

#[derive(Default)]
pub struct ScriptResult {
    errors: Vec<String>,
    remaining: usize,
}

pub type Failures = Rc<RefCell<ScriptResult>>;

fn decoded(text: &str) -> Result<String, String> {
    let bytes = base64::engine::general_purpose::STANDARD
        .decode(text)
        .map_err(|e| format!("base64 в --chat-do: {e}"))?;
    String::from_utf8(bytes).map_err(|e| format!("UTF-8 в --chat-do: {e}"))
}

fn key(name: &str) -> slint::SharedString {
    match name {
        "Control" => Key::Control.into(),
        "Shift" => Key::Shift.into(),
        "Left" => Key::LeftArrow.into(),
        "Right" => Key::RightArrow.into(),
        "Home" => Key::Home.into(),
        "End" => Key::End.into(),
        "Return" => Key::Return.into(),
        other => other.into(),
    }
}

fn selection(text: &str, anchor: i32, cursor: i32) -> &str {
    let (start, end) = (
        anchor.min(cursor).clamp(0, text.len() as i32) as usize,
        anchor.max(cursor).clamp(0, text.len() as i32) as usize,
    );
    text.get(start..end).unwrap_or("")
}

fn selected(app: &AppWindow) -> String {
    selection(
        &app.get_chat_draft(),
        app.get_chat_anchor(),
        app.get_chat_cursor(),
    )
    .to_string()
}

fn pointer(app: &AppWindow, action: &str, x: f32, y: f32) {
    let position = LogicalPosition::new(x, y);
    let event = match action {
        "down" => WindowEvent::PointerPressed {
            position,
            button: PointerEventButton::Left,
        },
        "up" => WindowEvent::PointerReleased {
            position,
            button: PointerEventButton::Left,
        },
        _ => WindowEvent::PointerMoved { position },
    };
    app.window().dispatch_event(event);
}

fn clipboard(path: &str) -> Result<(), String> {
    let bytes = std::fs::read(path).map_err(|e| format!("буфер: {path}: {e}"))?;
    let mime = match PathBuf::from(path)
        .extension()
        .map(|e| e.to_string_lossy().to_lowercase())
        .as_deref()
    {
        Some("jpg" | "jpeg") => "image/jpeg",
        Some("webp") => "image/webp",
        _ => "image/png",
    };
    crate::clipboard::rich::store(vec![(mime.to_string(), bytes)])
        .map_err(|e| format!("буфер изображения: {e}"))
}

fn step(app: &AppWindow, cmd: &str) -> Result<(), String> {
    let f: Vec<&str> = cmd.split(':').collect();
    let arg = |i: usize| f.get(i).copied().unwrap_or("");
    let n = |i: usize| arg(i).parse::<f32>().unwrap_or(0.0);
    match arg(0) {
        "page" => {
            let page = arg(1).parse().unwrap_or(0);
            if app.get_page() == page {
                app.invoke_page_opened(page);
            } else {
                app.set_page(page);
            }
        }
        "size" => app
            .window()
            .set_size(LogicalSize::new(n(1).max(1080.0), n(2).max(680.0))),
        "scroll" => app.window().dispatch_event(WindowEvent::PointerScrolled {
            position: LogicalPosition::new(n(1), n(2)),
            delta_x: 0.0,
            delta_y: n(3),
        }),
        "game-pick" => app.invoke_game_pick(s(decoded(arg(1))?)),
        "game-hero" => app.invoke_game_act(s("hero"), s(decoded(arg(1))?)),
        "game-is" => {
            if app.get_game_loading() || app.get_game_selected().as_str() != decoded(arg(1))? {
                return Err("Campaign has not been loaded".into());
            }
            if app.get_game_draft().as_str() != decoded(arg(2))? {
                return Err("Unexpected campaign draft".into());
            }
        }
        "set" => app.invoke_set_draft(s(decoded(arg(1))?)),
        "focus" => app.invoke_focus_chat(),
        "toggle" => app.invoke_chat_toggle_unified(),
        "reset" => app.invoke_chat_reset(),
        "linked" => {
            if app.get_chat_unified() != (arg(1) == "yes") {
                return Err("Unexpected Telegram mode".into());
            }
        }
        "key" => {
            let text = key(arg(1));
            app.window()
                .dispatch_event(WindowEvent::KeyPressed { text });
            if arg(2) != "down" {
                let text = key(arg(1));
                app.window()
                    .dispatch_event(WindowEvent::KeyReleased { text });
            }
        }
        "up" if matches!(arg(1), "Control" | "Shift") => {
            app.window()
                .dispatch_event(WindowEvent::KeyReleased { text: key(arg(1)) });
        }
        "p" => pointer(app, arg(1), n(2), n(3)),
        "files" => attach::add_files(app, arg(1).split(',').map(PathBuf::from).collect()),
        "clipboard" => clipboard(arg(1))?,
        "remove" => app.invoke_unattach(arg(1).parse().unwrap_or(-1)),
        "eq" => {
            let want = decoded(arg(1))?;
            let got = app.get_chat_draft().to_string();
            if got != want {
                return Err(format!("черновик: ожидали {want:?}, получили {got:?}"));
            }
        }
        "sel" => {
            let want = decoded(arg(1))?;
            let got = selected(app);
            if got != want {
                return Err(format!("выделение: ожидали {want:?}, получили {got:?}"));
            }
        }
        "files-count" => {
            let want = arg(1).parse::<usize>().unwrap_or(usize::MAX);
            let got = app.get_attachments().row_count();
            if got != want {
                return Err(format!("вложения: ожидали {want}, получили {got}"));
            }
        }
        "focused" => {
            if !app.get_chat_focused() {
                return Err("поле ввода потеряло клавиатурный фокус".into());
            }
        }
        "file-gone" => {
            if PathBuf::from(arg(1)).exists() {
                return Err(format!("временный файл остался: {}", arg(1)));
            }
        }
        "file-exists" => {
            if !PathBuf::from(arg(1)).is_file() {
                return Err(format!("файл не сохранился: {}", arg(1)));
            }
        }
        "folder-count" => {
            let got = match std::fs::read_dir(arg(1)) {
                Ok(rows) => rows
                    .filter_map(|r| r.ok())
                    .filter(|r| r.path().is_file())
                    .count(),
                Err(e) if e.kind() == std::io::ErrorKind::NotFound => 0,
                Err(e) => return Err(format!("каталог {}: {e}", arg(1))),
            };
            let want = arg(2).parse::<usize>().unwrap_or(usize::MAX);
            if got != want {
                return Err(format!(
                    "файлы в {}: ожидали {want}, получили {got}",
                    arg(1)
                ));
            }
        }
        "bubble" => {
            let want = decoded(arg(1))?;
            let count = arg(2).parse::<usize>().unwrap_or(usize::MAX);
            let messages = app.get_messages();
            let got = (0..messages.row_count())
                .filter_map(|i| messages.row_data(i))
                .filter(|m| m.mine && m.raw.contains(want.as_str()))
                .count();
            if got != count {
                return Err(format!(
                    "пузыри с {want:?}: ожидали {count}, получили {got}"
                ));
            }
        }
        _ => return Err(format!("неизвестная команда --chat-do: {cmd}")),
    }
    Ok(())
}

fn advance(
    weak: slint::Weak<AppWindow>,
    commands: Rc<Vec<String>>,
    failures: Failures,
    start: Instant,
    index: usize,
) {
    let Some(app) = weak.upgrade() else { return };
    let command = &commands[index];
    if command.starts_with("game-is:") && app.get_game_loading() {
        slint::Timer::single_shot(Duration::from_millis(30), move || {
            advance(weak, commands, failures, start, index);
        });
        return;
    }
    if index == 0 {
        app.window()
            .dispatch_event(WindowEvent::WindowActiveChanged(true));
    }
    if let Err(error) = step(&app, command) {
        eprintln!("chat-do[{index}]: {error}");
        failures.borrow_mut().errors.push(error);
    }
    failures.borrow_mut().remaining -= 1;
    let next = index + 1;
    if next < commands.len() {
        let target = Duration::from_millis(2500 + 400 * next as u64);
        let delay = target
            .saturating_sub(start.elapsed())
            .max(Duration::from_millis(40));
        slint::Timer::single_shot(delay, move || {
            advance(weak, commands, failures, start, next);
        });
    }
}

pub fn run(app: &AppWindow, script: &str) -> Failures {
    let failures = Failures::default();
    if !script.split(';').any(|cmd| cmd.starts_with("page:")) {
        app.set_page(1);
    }
    let commands = Rc::new(script.split(';').map(str::to_string).collect::<Vec<_>>());
    failures.borrow_mut().remaining = commands.len();
    let weak = app.as_weak();
    let result = failures.clone();
    let start = Instant::now();
    slint::Timer::single_shot(Duration::from_millis(2500), move || {
        advance(weak, commands, result, start, 0);
    });
    failures
}

pub fn finish(app: &AppWindow, failures: &Failures, path: Option<String>) -> Result<(), String> {
    let attachments = app.get_attachments();
    let files: Vec<String> = (0..attachments.row_count())
        .filter_map(|i| attachments.row_data(i))
        .map(|a| a.name.to_string())
        .collect();
    let result = failures.borrow();
    let mut failures = result.errors.clone();
    if result.remaining > 0 {
        failures.push(format!(
            "Snapshot deadline reached with {} commands left",
            result.remaining
        ));
    }
    let report = serde_json::json!({
        "ok": failures.is_empty(), "draft": app.get_chat_draft().to_string(),
        "focused": app.get_chat_focused(), "page": app.get_page(),
        "selection": selected(app), "anchor": app.get_chat_anchor(),
        "cursor": app.get_chat_cursor(), "attachments": files, "errors": failures,
    });
    println!("CHAT_CHECK {report}");
    if let Some(path) = path {
        std::fs::write(&path, serde_json::to_string_pretty(&report).unwrap())
            .map_err(|e| format!("отчёт {path}: {e}"))?;
    }
    if failures.is_empty() {
        Ok(())
    } else {
        Err(failures.join("; "))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn selection_uses_utf8_offsets_without_losing_text() {
        let text = "Я — girl\nвторая строка";
        let end = text.find("girl").unwrap() + 4;
        assert_eq!(selection(text, 0, end as i32), "Я — girl");
        assert_eq!(selection(text, -2, 10000), text);
    }

    #[test]
    fn script_text_is_utf8_base64() {
        assert_eq!(decoded("0K8g4oCUIGdpcmw=").unwrap(), "Я — girl");
        assert!(decoded("не base64").is_err());
    }
}
