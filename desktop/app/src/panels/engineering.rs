use super::*;

fn selection(root: &str, files: &[String]) -> Vec<String> {
    files
        .iter()
        .filter_map(|f| std::path::Path::new(f).strip_prefix(root).ok())
        .filter(|p| !p.as_os_str().is_empty())
        .map(|p| p.to_string_lossy().into_owned())
        .collect()
}

pub(super) fn commit(app: &AppWindow, client: &Client, root: &str, message: &str) {
    let data = DATA.lock().unwrap().clone();
    let revision = data["git"]
        .as_array()
        .and_then(|a| a.iter().find(|g| g["root"].as_str() == Some(root)))
        .map(|g| txt(&g["revision"]))
        .unwrap_or_default();
    post(
        app,
        client,
        "/api/ide/commit",
        json!({"root": root, "message": message,
        "files": selection(root, &st().ide_selected), "revision": revision}),
    );
}

pub(super) fn run(app: &AppWindow, client: &Client, path: &str, operation: &str) {
    if !st().ide_job.is_empty() {
        return;
    }
    set(|x| {
        x.ide_job = "starting".into();
        x.ide_cancel_requested = false;
        x.ide_out = "Проверка запускается…".into();
    });
    redraw(app);
    let weak = app.as_weak();
    let client = client.clone();
    let (path, operation) = (path.to_string(), operation.to_string());
    std::thread::spawn(move || {
        let result = (|| -> Result<Value, String> {
            let start = client.post(
                "/api/ide/run",
                json!({"path": path, "operation": operation}),
            )?;
            let id = start["id"].as_str().ok_or_else(|| txt(&start))?.to_string();
            loop {
                if st().ide_cancel_requested {
                    let _ = client.post("/api/ide/cancel", json!({"id": id}));
                }
                let job = client.get(&format!("/api/ide/job?id={}", enc(&id)))?;
                if job["state"] == "done" {
                    return Ok(job["result"].clone());
                }
                if job["state"] != "running" {
                    return Err("Проверка больше недоступна".into());
                }
                std::thread::sleep(std::time::Duration::from_millis(200));
            }
        })();
        let _ = weak.upgrade_in_event_loop(move |app| {
            set(|x| {
                x.ide_job.clear();
                if x.ide_file != path {
                    return;
                }
                match result {
                    Ok(v) => {
                        x.ide_diagnostics = v["diagnostics"].clone();
                        x.ide_out = format!(
                            "{} · версия {}\n{}",
                            txt(&v["status"]),
                            txt(&v["revision"]),
                            txt(&v["output"])
                        );
                    }
                    Err(e) => x.ide_out = format!("Проверка не завершена: {e}"),
                }
            });
            redraw(&app);
        });
    });
}

pub(super) fn ask(app: &AppWindow, client: &Client, path: &str) {
    let (start, end) = range(&st().ide_selection);
    let weak = app.as_weak();
    let client = client.clone();
    let path = path.to_string();
    std::thread::spawn(move || {
        let got = client.post(
            "/api/ide/context",
            json!({"path": path, "start_line": start, "end_line": end}),
        );
        let _ = weak.upgrade_in_event_loop(move |app| match got {
            Ok(v) if v["prompt"].is_string() => ask_eliza(&app, txt(&v["prompt"])),
            Ok(v) => crate::toast(&app, &txt(&v["error"]), true),
            Err(e) => crate::toast(&app, &e, true),
        });
    });
}

fn range(text: &str) -> (u64, Option<u64>) {
    let (a, b) = text.split_once(':').unwrap_or((text, text));
    (a.trim().parse().unwrap_or(1), b.trim().parse().ok())
}

pub(super) fn symbols(app: &AppWindow, client: &Client, root: &str, query: &str) {
    let weak = app.as_weak();
    let client = client.clone();
    let (root, query) = (root.to_string(), query.to_string());
    std::thread::spawn(move || {
        let got = client.post("/api/ide/symbols", json!({"root": root, "query": query}));
        let _ = weak.upgrade_in_event_loop(move |app| {
            set(|x| match got {
                Ok(v) => {
                    x.ide_diagnostics = v["items"].clone();
                    x.ide_out = serde_json::to_string_pretty(&v).unwrap_or_default();
                }
                Err(e) => x.ide_out = e,
            });
            redraw(&app);
        });
    });
}

pub(super) fn detail(rows: &mut Vec<SheetRow>, file: &Value) {
    let x = st();
    rows.push(sub(format!(
        "Рабочая копия: {} · версия {}",
        txt(&file["root"]),
        txt(&file["revision"])
    )));
    rows.push(input(
        "Строки для разбора, например 12:30",
        "Выбрать строки",
        "ide_selection",
        "",
    ));
    rows.push(input(
        "Имя символа Python: определения и использования",
        "Найти",
        "ide_symbol",
        &txt(&file["root"]),
    ));
    if !x.ide_selection.is_empty() {
        let (start, end) = range(&x.ide_selection);
        rows.push(sub(format!(
            "Выбраны строки {}:{}",
            start,
            end.unwrap_or(start)
        )));
        let excerpt = txt(&file["text"])
            .lines()
            .enumerate()
            .filter(|(n, _)| (*n as u64 + 1) >= start && (*n as u64 + 1) <= end.unwrap_or(start))
            .take(400)
            .map(|(n, l)| format!("{}: {}", n + 1, l))
            .collect::<Vec<_>>()
            .join("\n");
        rows.push(pre(excerpt));
    }
    if !x.ide_job.is_empty() {
        rows.push(btnrow(vec![btn("Остановить проверку", "ide_cancel", "")]));
    }
    for diagnostic in x
        .ide_diagnostics
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .take(100)
    {
        rows.push(row(
            "line",
            format!("{}:{}", txt(&diagnostic["path"]), diagnostic["line"]),
            txt(&diagnostic["message"]),
            0.0,
            "ide_diag",
            format!("{}|{}", txt(&diagnostic["path"]), diagnostic["line"]),
        ));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn selection_does_not_match_sibling_prefix() {
        assert_eq!(
            selection(
                "/project",
                &["/project/a.py".into(), "/project-other/b.py".into()]
            ),
            vec!["a.py"]
        );
        assert_eq!(range("12:30"), (12, Some(30)));
    }
}
