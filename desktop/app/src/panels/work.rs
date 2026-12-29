//! Private chat assignments. Eliza's own goals have a separate tab.
use super::*;
use crate::labels::{fill, t};

pub(super) fn cards(data: &Value) -> Vec<CardRow> {
    let confirm = st().open;
    let mut active = vec![btnrow(vec![btn(t("refresh"), "refresh", "")])];
    let mut history = Vec::new();
    for item in data["work"].as_array().into_iter().flatten() {
        let Some(id) = item["id"].as_i64() else {
            continue;
        };
        let status = item["status"].as_str().unwrap_or_default();
        let label = match status {
            "active" => t("work_active"),
            "paused" => t("work_paused"),
            "blocked" => t("work_blocked"),
            "done" => t("work_done"),
            "abandoned" => t("work_abandoned"),
            _ => continue,
        };
        let done = item["done"].as_u64().unwrap_or_default();
        let total = item["total"].as_u64().unwrap_or_default();
        let finished = matches!(status, "done" | "abandoned");
        let complete = total > 0 && done == total;
        let key = format!("{id}|{status}");
        let choice = if finished {
            "delete"
        } else if complete {
            "finish"
        } else {
            "cancel"
        };
        let request = format!("{choice}|{key}");
        let next = txt(&item["next"]);
        let mut text = fill("work_steps", &[&done.to_string(), &total.to_string()]);
        if !finished && !next.is_empty() {
            text.push('\n');
            text.push_str(&fill("work_next", &[&next]));
        }
        let mut actions = Vec::new();
        if confirm == request {
            let question = match choice {
                "delete" => t("work_delete_prompt"),
                "finish" => t("work_finish_prompt"),
                _ => t("work_cancel_prompt"),
            };
            text.push_str(&format!("\n{question}"));
            actions.push(btn(t("work_back"), "work-confirm", ""));
            actions.push(danger(t("work_confirm"), "work", request));
        } else if finished {
            actions.push(danger(t("work_delete"), "work-confirm", request));
        } else {
            if status == "active" {
                actions.push(btn(t("work_pause"), "work", format!("pause|{key}")));
            } else {
                actions.push(main_btn(t("resume"), "work", format!("resume|{key}")));
            }
            actions.push(btn(
                if complete {
                    t("work_finish")
                } else {
                    t("work_cancel")
                },
                "work-confirm",
                request,
            ));
        }
        let rows = if finished { &mut history } else { &mut active };
        rows.push(entry(
            txt(&item["title"]),
            text,
            label,
            status == "active",
            actions,
        ));
    }
    if active.len() == 1 {
        active.push(sub(t("work_empty")));
    }
    let mut rows = vec![line(vec![card(t("work_title"), "", active)])];
    if !history.is_empty() {
        rows.push(line(vec![card(t("work_history"), "", history)]));
    }
    rows
}
