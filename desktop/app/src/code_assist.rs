use crate::{AppWindow, CodeAssist, CodeSuggestion, daemon::Client, model, s};
use slint::ComponentHandle;
use std::sync::{
    Arc,
    atomic::{AtomicU64, Ordering},
};

pub fn wire(app: &AppWindow, client: Client) {
    let (send, jobs) = crate::latest::channel::<(u64, String, String, i32, String)>();
    let generation = Arc::new(AtomicU64::new(0));
    let seq = generation.clone();
    app.global::<CodeAssist>()
        .on_request(move |path, text, cursor, kind| {
            let n = seq.fetch_add(1, Ordering::Relaxed) + 1;
            send((
                n,
                path.to_string(),
                text.to_string(),
                cursor,
                kind.to_string(),
            ));
        });
    let weak = app.as_weak();
    std::thread::spawn(move || {
        for (n, path, text, cursor, kind) in jobs {
            let answer = client.post(
                "/api/ide/intelligence",
                serde_json::json!({
                "path": path, "text": text, "cursor": cursor, "kind": kind}),
            );
            let seq = generation.clone();
            let _ = weak.upgrade_in_event_loop(move |app| {
                if n != seq.load(Ordering::Relaxed) {
                    return;
                }
                let assist = app.global::<CodeAssist>();
                if assist.get_live_path().as_str() != path
                    || assist.get_live_source().as_str() != text
                    || assist.get_live_cursor() != cursor
                {
                    return;
                }
                let value = answer
                    .unwrap_or_else(|e| serde_json::json!({"status":"unavailable", "detail":e}));
                assist.set_path(s(&path));
                assist.set_source(s(&text));
                assist.set_cursor(cursor);
                assist.set_selected(0);
                assist.set_items(model(
                    value["items"]
                        .as_array()
                        .map(|rows| {
                            rows.iter()
                                .take(50)
                                .map(|r| CodeSuggestion {
                                    label: s(r["label"].as_str().unwrap_or("")),
                                    detail: s(r["detail"].as_str().unwrap_or("")),
                                    documentation: s(r["documentation"].as_str().unwrap_or("")),
                                    start: r["start"].as_i64().unwrap_or(0) as i32,
                                    end: r["end"].as_i64().unwrap_or(0) as i32,
                                    text: s(r["text"].as_str().unwrap_or("")),
                                })
                                .collect()
                        })
                        .unwrap_or_default(),
                ));
                assist.set_hint(s(value["hint"].as_str().unwrap_or("")));
                let status = value["status"].as_str().unwrap_or("unavailable");
                assist.set_status(s(if status == "ready" {
                    "LSP: готов"
                } else {
                    value["detail"]
                        .as_str()
                        .unwrap_or("Языковой сервер недоступен")
                }));
                if kind == "definition" {
                    if let Some(target) = value["targets"].as_array().and_then(|v| v.first()) {
                        assist.invoke_navigate(
                            s(target["path"].as_str().unwrap_or("")),
                            target["offset"].as_i64().unwrap_or(0) as i32,
                        );
                    } else if status == "ready" {
                        assist.set_status(s("Определение в доступных проектах не найдено"));
                    }
                }
            });
        }
    });
}
