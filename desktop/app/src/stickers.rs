use slint::{ComponentHandle, Image, Model, Rgba8Pixel, SharedPixelBuffer};

use crate::daemon::Client;
use crate::{AppWindow, Sticker, home, model, s};

fn load_image(client: &Client, url: &str) -> Option<(Vec<u8>, u32, u32)> {
    let bytes = client.bytes(url).ok()?;
    let rgba = image::load_from_memory(&bytes).ok()?.to_rgba8();
    let (w, h) = rgba.dimensions();
    Some((rgba.into_raw(), w, h))
}

fn open(app: &AppWindow, client: &Client) {
    app.set_stickers_loaded(false);
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let Ok(catalog) = client.get("/api/stickers") else {
            let _ = weak.upgrade_in_event_loop(|app| {
                app.set_stickers_loaded(true);
                crate::toast(&app, "Стикеры не загрузились", true);
            });
            return;
        };
        let mut rows = Vec::new();
        for item in catalog["items"].as_array().cloned().unwrap_or_default() {
            let id = item["id"].as_str().unwrap_or("").to_string();
            let emotion = item["emotion"].as_str().unwrap_or("").to_string();
            let url = item["url"].as_str().unwrap_or("").to_string();
            if let Some(img) = load_image(&client, &url) {
                rows.push((id, emotion, img));
            }
        }
        let _ = weak.upgrade_in_event_loop(move |app| {
            let rows = rows
                .into_iter()
                .map(|(id, emotion, (raw, w, h))| Sticker {
                    id: s(id),
                    emotion: s(emotion),
                    img: Image::from_rgba8(SharedPixelBuffer::<Rgba8Pixel>::clone_from_slice(
                        &raw, w, h,
                    )),
                })
                .collect::<Vec<_>>();
            app.set_stickers(model(rows));
            app.set_stickers_loaded(true);
        });
    });
}

fn send(app: &AppWindow, client: &Client, id: String) {
    let Some(revision) = crate::conversation::revision() else {
        crate::toast(app, crate::labels::t("chat_wait"), false);
        return;
    };
    crate::chat_jobs::begin(app);
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let result = client.post("/api/stickers/send", serde_json::json!({"id": id, "revision": revision}));
        match result {
            Ok(value) => {
                let Some(job) = value["job"].as_str().filter(|id| !id.trim().is_empty()) else {
                    let _ = weak.upgrade_in_event_loop(move |app| {
                        crate::chat_jobs::acknowledge(&app, None);
                        crate::toast(&app, "Нет подтверждения отправки стикера", true);
                    });
                    return;
                };
                home::follow_job(&client, job, weak);
            }
            Err(error) => {
                let _ = weak.upgrade_in_event_loop(move |app| {
                    crate::chat_jobs::acknowledge(&app, None);
                    crate::toast(&app, &error, true);
                });
            }
        }
    });
}

fn export(app: &AppWindow) {
    let Some(path) = rfd::FileDialog::new()
        .set_title("Экспорт разговора")
        .set_file_name("eliza-chat.md")
        .save_file()
    else {
        return;
    };
    let messages = app.get_messages();
    let mut text = String::from("# Разговор с Элизой\n\n");
    for index in 0..messages.row_count() {
        let Some(message) = messages.row_data(index) else {
            continue;
        };
        text.push_str(if message.mine {
            "## Ты\n\n"
        } else {
            "## Элиза\n\n"
        });
        text.push_str(message.raw.trim());
        text.push_str("\n\n");
    }
    match std::fs::write(&path, text) {
        Ok(()) => crate::toast(
            app,
            &format!("Разговор сохранён: {}", path.display()),
            false,
        ),
        Err(error) => crate::toast(app, &format!("Не сохранилось: {error}"), true),
    }
}

pub fn wire(app: &AppWindow, client: Client) {
    let api = client.clone();
    let weak = app.as_weak();
    app.on_stickers_open(move || {
        if let Some(app) = weak.upgrade() {
            open(&app, &api);
        }
    });
    let api = client;
    let weak = app.as_weak();
    app.on_sticker_send(move |id| {
        if let Some(app) = weak.upgrade() {
            send(&app, &api, id.to_string());
        }
    });
    let weak = app.as_weak();
    app.on_export_chat(move || {
        if let Some(app) = weak.upgrade() {
            export(&app);
        }
    });
}
