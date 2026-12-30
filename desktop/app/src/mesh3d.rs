//! Workstation controls for local GLB jobs. The daemon owns job state.
use crate::labels::t;
use crate::{AppWindow, MeshStudio, MeshView, daemon::Client, imagine, model, profile, s};
use serde_json::{Value, json};
use slint::{ComponentHandle, Image, Model};
use std::path::PathBuf;

const ANGLES: [&str; 4] = ["front", "left", "back", "right"];

fn progress(message: &str) -> String {
    let (stage, details) = message.split_once(" · ").unwrap_or((message, ""));
    let key = match stage {
        "Preparing text" => "mesh_preparing",
        "Preparing images" => "mesh_images",
        "Encoding text" => "mesh_encoding",
        "Matching views" => "mesh_matching",
        "Building volume" => "mesh_building",
        "Refining shape" => "mesh_refining",
        "Refining surface at 1024" => "mesh_detail",
        "Recovering surface" => "mesh_recovering",
        "Assembling triangles in RAM" => "mesh_assembling",
        "Closing gaps and smoothing" => "mesh_closing",
        "Rendering preview" => "mesh_rendering",
        _ => "mesh_busy",
    };
    if details.is_empty() {
        t(key).to_owned()
    } else {
        format!("{} · {details}", t(key))
    }
}

fn pick(app: &AppWindow, index: i32) {
    let weak = app.as_weak();
    let start = app.global::<MeshStudio>().get_views().iter().find_map(|v| {
        PathBuf::from(v.path.as_str())
            .parent()
            .map(|p| p.to_owned())
    });
    std::thread::spawn(move || {
        let mut dialog =
            rfd::FileDialog::new().add_filter(t("mesh_pick"), &["png", "jpg", "jpeg", "webp"]);
        if let Some(dir) = start {
            dialog = dialog.set_directory(dir);
        }
        let Some(path) = dialog.pick_file() else {
            return;
        };
        let path = path.to_string_lossy().to_string();
        let pixels = std::fs::metadata(&path)
            .ok()
            .filter(|m| m.is_file() && m.len() <= 32 << 20)
            .and_then(|_| image::image_dimensions(&path).ok())
            .filter(|&(w, h)| w.min(h) >= 48 && u64::from(w) * u64::from(h) <= 24_000_000)
            .and_then(|_| imagine::load(&path, 400, 400));
        let _ = weak.upgrade_in_event_loop(move |app| {
            let ui = app.global::<MeshStudio>();
            if ui.get_busy() || ui.get_pending() || ui.get_trellis() {
                return;
            }
            if let Some(buffer) = pixels {
                ui.get_views().set_row_data(
                    index as usize,
                    MeshView {
                        path: s(path),
                        photo: Image::from_rgba8(buffer),
                    },
                );
                ui.set_error(s(""));
            } else {
                ui.set_error(s(t("mesh_invalid")));
            }
        });
    });
}

fn request(app: &AppWindow, client: Client, action: &str) {
    let ui = app.global::<MeshStudio>();
    if ui.get_pending() {
        return;
    }
    ui.set_pending(true);
    let mut body = json!({"action":action});
    if action == "generate" {
        if ui.get_shape_steps() > 0 {
            body["shape_steps"] = json!(ui.get_shape_steps());
        }
        if ui.get_detail_steps() > 0 {
            body["detail_steps"] = json!(ui.get_detail_steps());
        }
        if ui.get_sharp() {
            body["sharp"] = json!(true);
        }
        body["seed"] = json!(ui.get_seed().as_str());
        if ui.get_trellis() {
            body["engine"] = json!("trellis");
            body["prompt"] = json!(ui.get_prompt().as_str().trim());
        } else {
            body["views"] = json!({});
            for (angle, view) in ANGLES.iter().zip(ui.get_views().iter()) {
                if !view.path.is_empty() {
                    body["views"][*angle] = json!(view.path.as_str());
                }
            }
            body["resolution"] = json!(if ui.get_high() { 1024 } else { 512 });
        }
    } else if action == "cancel" {
        body["id"] = json!(ui.get_uid().as_str());
    }
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let response = client.post("/api/mesh3d", body);
        let preview = response
            .as_ref()
            .ok()
            .and_then(|v| v["preview"].as_str())
            .and_then(|p| imagine::load(p, 800, 800));
        let _ = weak.upgrade_in_event_loop(move |app| {
            let ui = app.global::<MeshStudio>();
            ui.set_pending(false);
            match response {
                Ok(value) if value["busy"].is_boolean() => {
                    let text = |key: &str| s(value[key].as_str().unwrap_or_default());
                    ui.set_busy(value["busy"] == true);
                    ui.set_uid(text("id"));
                    let installed = value["installed"] != false;
                    let pixal = installed && value["pixal_available"] == true;
                    let text_ready = installed && value["trellis_available"] == true;
                    ui.set_ready(pixal);
                    ui.set_text_available(text_ready);
                    ui.set_high_available(pixal && value["pixal_high_available"] != false);
                    if !ui.get_busy() {
                        if pixal != text_ready {
                            ui.set_trellis(text_ready);
                        }
                        if !ui.get_high_available() {
                            ui.set_high(false);
                        }
                    }
                    ui.set_stopping(value["status"] == "Stopping…");
                    ui.set_status(match value["phase"].as_str() {
                        Some("done") => s(format!(
                            "{} {} · {} s",
                            value["triangles"],
                            t("mesh_done"),
                            value["seconds"]
                        )),
                        Some("cancelled") => s(t("mesh_cancelled")),
                        Some("running") if ui.get_stopping() => s(t("mesh_stopping")),
                        Some("running") => {
                            s(progress(value["status"].as_str().unwrap_or_default()))
                        }
                        _ => s(""),
                    });
                    ui.set_error(if !installed {
                        s(t("mesh_uninstalled"))
                    } else {
                        text("error")
                    });
                    ui.set_preview(preview.map(Image::from_rgba8).unwrap_or_default());
                    let trellis = value["engine"] == "trellis";
                    if ui.get_busy() {
                        ui.set_trellis(trellis);
                    }
                    if let Some(seed) = value["seed"].as_u64() {
                        ui.set_last_seed(s(seed.to_string()));
                    }
                    ui.set_details(match value["seed"].as_u64() {
                        Some(seed) if trellis => {
                            s(format!("   ·   TRELLIS   ·   {} {seed}", t("mesh_seed")))
                        }
                        Some(seed) => {
                            let size = value["resolution"].as_u64().unwrap_or(512);
                            s(format!(
                                "   ·   Pixal3D {size}   ·   {} {seed}",
                                t("mesh_seed")
                            ))
                        }
                        None => s(""),
                    });
                }
                Ok(value) => ui.set_error(s(value
                    .get("error")
                    .and_then(Value::as_str)
                    .unwrap_or(t("mesh_offline")))),
                Err(e) => ui.set_error(s(e)),
            }
        });
    });
}

pub fn wire(app: &AppWindow, client: Client) {
    let ui = app.global::<MeshStudio>();
    ui.set_installed(profile::plugin_file("mesh3d/plugin.toml").is_some());
    ui.set_views(model(vec![MeshView::default(); 4]));
    let weak = app.as_weak();
    ui.on_pick(move |i| {
        if let Some(app) = weak.upgrade() {
            pick(&app, i);
        }
    });
    let weak = app.as_weak();
    ui.on_remove(move |i| {
        if let Some(app) = weak.upgrade() {
            app.global::<MeshStudio>()
                .get_views()
                .set_row_data(i as usize, MeshView::default());
        }
    });
    let weak = app.as_weak();
    ui.on_request(move |action| {
        if let Some(app) = weak.upgrade() {
            request(&app, client.clone(), action.as_str());
        }
    });
    let weak = app.as_weak();
    ui.on_folder(move || {
        if let Some(app) = weak.upgrade() {
            profile::open_folder(&app, profile::root().join("mesh3d/exports"));
        }
    });
}
