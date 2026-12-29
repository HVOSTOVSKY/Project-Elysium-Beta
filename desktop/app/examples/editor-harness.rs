#![allow(dead_code)]
use slint::{ComponentHandle, ModelRc, SharedString, VecModel};
#[path = "../src/code_editor.rs"]
mod code_editor;
#[path = "../src/code_editor_logic.rs"]
mod code_editor_logic;
#[path = "../src/daemon.rs"]
mod daemon;
#[path = "../src/latest.rs"]
mod latest;
include!(concat!(env!("OUT_DIR"), "/editor-harness.rs"));
fn s(text: impl AsRef<str>) -> SharedString {
    text.as_ref().into()
}
fn model<T: Clone + 'static>(rows: Vec<T>) -> ModelRc<T> {
    ModelRc::new(VecModel::from(rows))
}
fn key(app: &AppWindow, text: SharedString) {
    app.window()
        .dispatch_event(slint::platform::WindowEvent::KeyPressed { text: text.clone() });
    app.window()
        .dispatch_event(slint::platform::WindowEvent::KeyReleased { text });
}
fn undo(app: &AppWindow) {
    app.window()
        .dispatch_event(slint::platform::WindowEvent::KeyPressed {
            text: slint::platform::Key::Control.into(),
        });
    key(app, "z".into());
    app.window()
        .dispatch_event(slint::platform::WindowEvent::KeyReleased {
            text: slint::platform::Key::Control.into(),
        });
}
fn main() -> Result<(), slint::PlatformError> {
    let app = AppWindow::new()?;
    code_editor::wire(&app, daemon::Client::new("http://127.0.0.1:1"));
    app.set_source("def привет():".into());
    app.show()?;
    let weak = app.as_weak();
    slint::Timer::single_shot(std::time::Duration::from_millis(250), move || {
        let app = weak.unwrap();
        app.invoke_focus_editor();
        app.invoke_select_range(0, 0);
        app.window()
            .dispatch_event(slint::platform::WindowEvent::KeyPressed {
                text: slint::platform::Key::Shift.into(),
            });
        key(&app, slint::platform::Key::Tab.into());
        app.window()
            .dispatch_event(slint::platform::WindowEvent::KeyReleased {
                text: slint::platform::Key::Shift.into(),
            });
        assert_eq!(
            app.get_text(),
            "def привет():",
            "Shift+Tab без отступа сохраняет текст"
        );
        let n = app.get_text().len() as i32;
        app.invoke_select_range(n, n);
        key(&app, slint::platform::Key::Return.into());
        assert_eq!(app.get_text(), "def привет():\n    ", "Enter + отступ");
        key(&app, "return 1".into());
        assert_eq!(app.get_text(), "def привет():\n    return 1");
        let n = app.get_text().len() as i32;
        app.invoke_select_range(n, n);
        key(&app, slint::platform::Key::Tab.into());
        assert_eq!(app.get_text(), "def привет():\n    return 1    ", "Tab");
        undo(&app);
        assert!(!app.get_text().ends_with("1    "), "native undo после Tab");
        app.set_source("pri".into());
        let weak = app.as_weak();
        slint::Timer::single_shot(std::time::Duration::from_millis(100), move || {
            let app = weak.unwrap();
            app.invoke_focus_editor();
            app.invoke_select_range(3, 3);
            let assist = app.global::<CodeAssist>();
            assist.set_path("sample.py".into());
            assist.set_source("pri".into());
            assist.set_cursor(3);
            assist.set_selected(0);
            assist.set_items(model(vec![CodeSuggestion {
                label: "print".into(),
                detail: "Python function".into(),
                documentation: "Print values to a stream".into(),
                start: 0,
                end: 3,
                text: "print".into(),
            }]));
            let shot = app.window().take_snapshot().expect("completion snapshot");
            image::save_buffer(
                "/tmp/eliza-assist-harness.png",
                shot.as_bytes(),
                shot.width(),
                shot.height(),
                image::ColorType::Rgba8,
            )
            .unwrap();
            key(&app, slint::platform::Key::Tab.into());
            assert_eq!(
                app.get_text(),
                "print",
                "Tab принимает актуальную подсказку"
            );
            undo(&app);
            assert_eq!(app.get_text(), "", "Slint отдельно отменяет вставку замены");
            undo(&app);
            assert_eq!(
                app.get_text(),
                "pri",
                "native undo восстанавливает заменённый текст"
            );
            assist.set_items(model(vec![]));
            let requested = std::rc::Rc::new(std::cell::RefCell::new(String::new()));
            let got = requested.clone();
            assist.on_request(move |_, _, _, kind| {
                *got.borrow_mut() = kind.to_string();
            });
            app.window()
                .dispatch_event(slint::platform::WindowEvent::KeyPressed {
                    text: slint::platform::Key::Control.into(),
                });
            key(&app, " ".into());
            app.window()
                .dispatch_event(slint::platform::WindowEvent::KeyReleased {
                    text: slint::platform::Key::Control.into(),
                });
            assert_eq!(*requested.borrow(), "complete");
            key(&app, slint::platform::Key::F12.into());
            assert_eq!(*requested.borrow(), "definition");
            key(&app, slint::platform::Key::F1.into());
            assert_eq!(*requested.borrow(), "hover");
            app.set_source("# Проверка цветов и геометрии\ndef привет(name):\n    value = 42\n    return f\"Привет, {name}\"\n\n# Ошибка в несохранённом тексте:\nif True:\nreturn value\n".into());
            let weak = app.as_weak();
            slint::Timer::single_shot(std::time::Duration::from_millis(250), move || {
                let app = weak.unwrap();
                assert_eq!(app.get_text(), app.get_source(), "смена файла после ввода");
                app.invoke_select_range(0, app.get_text().len() as i32);
                key(&app, slint::platform::Key::Tab.into());
                assert!(
                    app.get_text().starts_with("    # Проверка"),
                    "групповой отступ"
                );
                app.window()
                    .dispatch_event(slint::platform::WindowEvent::KeyPressed {
                        text: slint::platform::Key::Shift.into(),
                    });
                key(&app, slint::platform::Key::Tab.into());
                app.window()
                    .dispatch_event(slint::platform::WindowEvent::KeyReleased {
                        text: slint::platform::Key::Shift.into(),
                    });
                assert_eq!(
                    app.get_text(),
                    app.get_source(),
                    "Shift+Tab сохраняет выделение всех строк"
                );
                let tools = app.global::<CodeTools>();
                tools.set_checked_path("sample.py".into());
                tools.set_checked_text(app.get_text());
                tools.set_status("invalid".into());
                tools.set_issues(model(vec![CodeIssue {
                    line: 8,
                    column: 1,
                    message: "expected an indented block after 'if' statement on line 7".into(),
                }]));
                app.invoke_select_range(0, 0);
                let shot = app.window().take_snapshot().expect("snapshot");
                image::save_buffer(
                    "/tmp/eliza-editor-harness.png",
                    shot.as_bytes(),
                    shot.width(),
                    shot.height(),
                    image::ColorType::Rgba8,
                )
                .unwrap();
                let long = format!(
                    "{}value = \"{}\"",
                    "# строка\n".repeat(300),
                    "x".repeat(240)
                );
                app.set_source(long.into());
                let weak = app.as_weak();
                slint::Timer::single_shot(std::time::Duration::from_millis(100), move || {
                    let app = weak.unwrap();
                    let n = app.get_text().len() as i32;
                    app.invoke_select_range(n, n);
                    key(&app, " # хвост".into());
                    assert_eq!(app.get_text(), format!("{} # хвост", app.get_source()));
                    assert!(
                        app.get_cursor_visible(),
                        "каретка видна после прокрутки по двум осям"
                    );
                    let shot = app.window().take_snapshot().expect("scrolled snapshot");
                    image::save_buffer(
                        "/tmp/eliza-editor-scroll.png",
                        shot.as_bytes(),
                        shot.width(),
                        shot.height(),
                        image::ColorType::Rgba8,
                    )
                    .unwrap();
                    println!(
                        "Native editor: completion, Ctrl+Space, F1, F12, Enter, Tab, Shift+Tab, UTF-8, undo, file switch, scroll passed"
                    );
                    slint::quit_event_loop().unwrap();
                });
            });
        });
    });
    slint::run_event_loop()
}
