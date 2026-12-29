//! Slint chat client. The parent process owns the model, permissions and profile.
use serde_json::{json, Value};
use slint::ComponentHandle;
use std::io::{self, BufRead, Write};
slint::slint! {
    #[edition = "1.19"]
    import { LineEdit, Button, TextEdit } from "std-widgets.slint";
    export component Chat inherits Window {
        in property <string> name;
        in property <string> send;
        in property <string> hint;
        in property <string> ready;
        in property <string> wait;
        in-out property <string> history;
        in-out property <string> draft <=> input.text;
        in-out property <bool> busy;
        callback request(string);
        title: "Project Elysium · " + name;
        background: #1b1629;
        preferred-width: 700px;
        preferred-height: 610px;
        public function submit() {
            if !root.busy && input.text != "" {
                root.busy = true;
                root.request(input.text);
                input.text = "";
            }
        }
        VerticalLayout {
            padding: 20px;
            spacing: 14px;
            HorizontalLayout {
                Text { text: "✧  " + root.name; color: #f8eaff; font-size: 24px; font-weight: 700; }
                Text { text: root.busy ? root.wait : root.ready; color: #f9b3cd; horizontal-alignment: right; vertical-alignment: center; }
            }
            log := TextEdit { text <=> root.history; read-only: true; wrap: word-wrap; }
            HorizontalLayout {
                spacing: 10px;
                input := LineEdit { placeholder-text: root.hint; accepted => { root.submit(); } }
                Button { text: root.send; enabled: !root.busy && input.text != ""; clicked => { root.submit(); } }
            }
        }
    }
}
fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut input = String::new();
    io::stdin().read_line(&mut input)?;
    let labels: Value = serde_json::from_str(&input)?;
    let ui = Chat::new()?;
    ui.set_name(labels["name"].as_str().ok_or("name")?.into());
    ui.set_send(labels["send"].as_str().ok_or("send")?.into());
    ui.set_hint(labels["message"].as_str().ok_or("message")?.into());
    ui.set_ready(labels["ready"].as_str().ok_or("ready")?.into());
    ui.set_wait(labels["wait"].as_str().ok_or("wait")?.into());
    let weak = ui.as_weak();
    ui.on_request(move |text| {
        let Some(window) = weak.upgrade() else { return };
        let left = window.get_history();
        window.set_history(format!("{left}\n› {text}\n").into());
        println!("{}", json!({"text":text.as_str()}));
        let _ = io::stdout().flush();
    });
    let weak = ui.as_weak();
    std::thread::spawn(move || {
        for line in io::stdin().lock().lines().map_while(Result::ok) {
            let Ok(answer) = serde_json::from_str::<String>(&line) else {
                break;
            };
            if weak
                .upgrade_in_event_loop(move |ui| {
                    ui.set_history(
                        format!("{}\n{} · {}\n", ui.get_history(), ui.get_name(), answer).into(),
                    );
                    ui.set_busy(false);
                })
                .is_err()
            {
                return;
            }
        }
        let _ = slint::quit_event_loop();
    });
    ui.run()?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{cell::RefCell, rc::Rc};
    #[test]
    fn only_one_submission_while_busy() {
        i_slint_backend_testing::init_no_event_loop();
        let ui = Chat::new().unwrap();
        let sent = Rc::new(RefCell::new(Vec::new()));
        let calls = sent.clone();
        ui.on_request(move |message| calls.borrow_mut().push(message.to_string()));
        ui.invoke_submit();
        ui.set_draft("你好 Элиза".into());
        ui.invoke_submit();
        assert!(ui.get_busy() && ui.get_draft().is_empty());
        ui.set_draft("second".into());
        ui.invoke_submit();
        assert_eq!(*sent.borrow(), vec!["你好 Элиза"]);
        ui.set_busy(false);
        ui.invoke_submit();
        assert_eq!(sent.borrow().len(), 2);
    }
}
