use crate::{AppWindow, StudioAsset, StudioFiles, daemon::Client, model, s, toast};
use serde_json::{Value, json};
use slint::{ComponentHandle, Model};

const SOURCES: [&str; 6] = ["", "imagine", "music", "video", "design", "gamesmith"];
const LIMIT: i32 = 24;

fn field<'a>(data: &'a Value, key: &str) -> Result<&'a str, String> {
    data[key]
        .as_str()
        .filter(|v| !v.trim().is_empty())
        .ok_or_else(|| format!("В ответе студии нет поля {key}"))
}

fn size(bytes: u64) -> String {
    if bytes >= 1 << 30 {
        format!("{:.1} ГБ", bytes as f64 / 1073741824.)
    } else if bytes >= 1 << 20 {
        format!("{:.1} МБ", bytes as f64 / 1048576.)
    } else {
        format!("{} КБ", bytes.div_ceil(1024))
    }
}

fn asset(row: &Value) -> Result<StudioAsset, String> {
    let kind = field(row, "kind")?;
    let origin = match field(row, "source")? {
        "imagine" => "Imagine",
        "music" => "Музыка",
        "design" => "Ирида",
        "video" => "Видео",
        "gamesmith" => "GameSmith",
        _ => return Err("Источник отсутствует в каталоге студий".into()),
    };
    let label = match kind {
        "image" => "Изображение",
        "audio" => "Аудио",
        "video" => "Ролик",
        _ => return Err("Неизвестный тип файла".into()),
    };
    let date = row["modified"]
        .as_i64()
        .and_then(chrono::DateTime::from_timestamp_millis)
        .map(|t| {
            t.with_timezone(&chrono::Local)
                .format(" · %d.%m.%Y %H:%M")
                .to_string()
        })
        .unwrap_or_default();
    let targets = row["targets"]
        .as_array()
        .ok_or("Не указаны студии назначения")?;
    let has = |name: &str| targets.iter().any(|item| item == name);
    let title = if row["source"] == "design" {
        field(row, "title")?
    } else {
        field(row, "name")?
    };
    Ok(StudioAsset {
        uid: s(field(row, "id")?),
        title: s(title),
        kind: s(kind),
        detail: s(format!("{origin} · {label}{date}")),
        file_size: s(size(row["bytes"].as_u64().unwrap_or_default())),
        design: has("design"),
        music: has("music"),
        video: has("video"),
        imagine: has("imagine"),
    })
}

fn catalog(data: &Value) -> Result<(Vec<StudioAsset>, i32), String> {
    if let Some(msg) = data["error"].as_str() {
        return Err(msg.to_string());
    }
    let assets = data["assets"]
        .as_array()
        .ok_or("Обнови Элизиум или включи плагин студий")?;
    let total = data["total"]
        .as_u64()
        .and_then(|n| i32::try_from(n).ok())
        .ok_or("Не указано число файлов")?;
    let rows = assets
        .iter()
        .take(LIMIT as usize)
        .map(asset)
        .collect::<Result<_, _>>()?;
    Ok((rows, total))
}

fn allowed(row: &StudioAsset, target: &str) -> bool {
    match target {
        "design" => row.design,
        "video" => row.video,
        "music" => row.music,
        "imagine" => row.imagine,
        _ => false,
    }
}

fn receipt(data: &Value, target: &str) -> Result<(i32, String), String> {
    if data["ok"] != true || data["target"] != target {
        return Err(data["error"]
            .as_str()
            .unwrap_or("Студия не подтвердила передачу")
            .to_string());
    }
    match target {
        "video" => Ok((11, field(data, "project")?.into())),
        "design" => Ok((7, field(data, "document")?.into())),
        "music" => Ok((3, field(data, "sample")?.into())),
        "imagine" => Ok((8, field(data, "reference")?.into())),
        _ => Err("Неизвестная студия".into()),
    }
}

pub fn opened(app: &AppWindow) {
    let ui = app.global::<StudioFiles>();
    ui.invoke_load(ui.get_source(), 0);
}

pub fn wire(app: &AppWindow, client: Client) {
    let reader = client.clone();
    let weak = app.as_weak();
    app.global::<StudioFiles>().on_load(move |index, offset| {
        let Some(app) = weak.upgrade() else { return };
        let ui = app.global::<StudioFiles>();
        if ui.get_loading() || ui.get_sending() {
            return;
        }
        let Some(source) = SOURCES.get(index as usize) else {
            return;
        };
        let offset = offset.max(0);
        ui.set_loading(true);
        ui.set_source(index);
        ui.set_offset(offset);
        ui.set_error(s(""));
        ui.set_rows(model(Vec::new()));
        ui.set_total(0);
        let client = reader.clone();
        let weak = app.as_weak();
        std::thread::spawn(move || {
            let result = client.get(&format!(
                "/api/studios/assets?source={source}&limit={LIMIT}&offset={offset}"
            ));
            let _ = weak.upgrade_in_event_loop(move |app| {
                let ui = app.global::<StudioFiles>();
                ui.set_loading(false);
                match result.and_then(|v| catalog(&v)) {
                    Ok((rows, total)) => {
                        if rows.is_empty() && offset > 0 {
                            ui.invoke_load(index, 0);
                            return;
                        }
                        ui.set_total(total);
                        ui.set_rows(model(rows));
                    }
                    Err(e) => ui.set_error(s(e)),
                }
            });
        });
    });
    let weak = app.as_weak();
    app.global::<StudioFiles>().on_send(move |uid, target| {
        let Some(app) = weak.upgrade() else { return };
        let ui = app.global::<StudioFiles>();
        if ui.get_sending() || ui.get_loading() {
            return;
        }
        if !ui
            .get_rows()
            .iter()
            .any(|row| row.uid == uid && allowed(&row, &target))
        {
            ui.set_error(s("Обнови список и выбери файл заново"));
            return;
        }
        ui.set_sending(true);
        ui.set_error(s(""));
        let body = json!({"id":uid.as_str(),"target":target.as_str()});
        let target = target.to_string();
        let client = client.clone();
        let weak = app.as_weak();
        std::thread::spawn(move || {
            let result = client
                .post_slow("/api/studios/transfer", body)
                .and_then(|v| receipt(&v, &target));
            let _ = weak.upgrade_in_event_loop(move |app| {
                let ui = app.global::<StudioFiles>();
                ui.set_sending(false);
                let visible = app.get_page() == 4 && app.get_studio_tab() == 5;
                match result {
                    Err(e) => {
                        ui.set_error(s(&e));
                        if !visible {
                            toast(&app, &e, true);
                        }
                    }
                    Ok((page, value)) => {
                        let note = match page {
                            7 => "Макет создан в Ириде",
                            8 => "Образец сохранён для Imagine",
                            11 => "Клип добавлен в монтаж",
                            _ => "Аудио добавлено в сэмплы Эвтерпы · Студии",
                        };
                        if visible {
                            app.set_page(page);
                            if page == 8 {
                                crate::imagine::use_reference(&app, &value);
                            }
                            if page == 7 {
                                if app.get_dz_open() {
                                    crate::design::ui::load_list(&app);
                                } else {
                                    crate::design::ui::act(&app, "open", &value, 0.);
                                }
                            }
                        }
                        toast(&app, note, false);
                    }
                }
            });
        });
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rows_use_server_permissions_and_versions() {
        let data = json!({"total":1,"assets":[{"id":"music-123","name":"тема.wav","source":"music",
            "kind":"audio","bytes":1048576,"targets":["video"]}]});
        let (rows, count) = catalog(&data).unwrap();
        assert_eq!(count, 1);
        assert_eq!(rows[0].uid, "music-123");
        assert_eq!(rows[0].file_size, "1.0 МБ");
        assert!(allowed(&rows[0], "video"));
        assert!(!allowed(&rows[0], "design"));
        assert!(!allowed(&rows[0], "unknown"));
        assert!(catalog(&json!({"ok":true})).is_err());
    }

    #[test]
    fn only_confirmed_transfers_can_open_the_target() {
        for (target, key, page) in [
            ("music", "sample", 3),
            ("design", "document", 7),
            ("video", "project", 11),
            ("imagine", "reference", 8),
        ] {
            let mut v = json!({"ok":true,"target":target});
            assert!(receipt(&v, target).is_err());
            v[key] = json!("asset");
            assert_eq!(receipt(&v, target).unwrap(), (page, "asset".into()));
            v["ok"] = json!(false);
            assert!(receipt(&v, target).is_err());
        }
    }
}
