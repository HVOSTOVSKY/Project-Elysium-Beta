
mod ace_music;
mod atomic_file;
mod attach;
#[cfg(target_os = "linux")]
use smithay_clipboard as clipboard;
#[cfg(not(target_os = "linux"))]
mod clipboard;
mod avatar;
mod cfgform;
mod chat_do;
mod chat_jobs;
mod conversation;
mod code_assist;
mod code_editor;
mod code_editor_logic;
mod daemon;
mod daw;
mod design;
mod game_extra;
mod game_feed;
mod game_journal;
mod game_mem;
mod game_mods;
mod game_clinic;
mod game_sheet;
mod game_switch;
mod games;
mod games_cfg;
mod garden;
mod highlight;
mod home;
mod imagine;
mod mesh3d;
mod imagine_civitai;
mod labels;
mod latest;
mod master;
mod master_forms;
mod master_view;
mod md;
mod music;
mod music_pending;
mod notify;
mod panels;
mod pen;
mod player;
mod profile;
mod sections;
mod single;
mod speech;
mod stickers;
mod studio_exchange;
#[cfg(target_os = "linux")]
mod tray;
mod usage;
mod video;
mod voice;
mod voice_studio;
#[cfg(target_os = "linux")]
mod wl_dnd;

use std::cell::RefCell;
use std::rc::Rc;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use slint::{ComponentHandle, Model, ModelRc, SharedString, VecModel};

slint::include_modules!();

fn s(text: impl AsRef<str>) -> SharedString {
    SharedString::from(text.as_ref())
}

fn model<T: Clone + 'static>(rows: Vec<T>) -> ModelRc<T> {
    ModelRc::from(Rc::new(VecModel::from(rows)))
}

const SECTIONS: [(&str, &str, i32); 6] = [
    ("home", "M4 11l8-7 8 7v9h-5v-6H9v6H4z", 0),
    ("chat", "M4 5h16v11H9l-5 4z", 1),
    (
        "game",
        "M12 3l8 4.5v9L12 21l-8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9",
        2,
    ),
    ("studio", "M4 18l6-12 4 8 2-4 4 8z", 4),
    ("memory", "M5 4h11l3 3v13H5zM9 9h6M9 13h6M9 17h4", 5),
    (
        "system",
        "M15 12a3 3 0 1 1-6 0a3 3 0 1 1 6 0M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1",
        6,
    ),
];

const PALS: [(&str, &str, u32, u32); 5] = [
    ("dusk", "dusk", 0x7c4dff, 0xe0709a),
    ("garnet", "garnet", 0xb3264e, 0xff7a59),
    ("lagoon", "lagoon", 0x0fa3a3, 0xff9e7a),
    ("frost", "frost", 0x4a78ff, 0xb79cff),
    ("pearl", "pearl", 0xc9b2ff, 0xffc1d3),
];

const ACCENTS: [&str; 5] = ["#c9a7ff", "#ff9d86", "#6fe3d0", "#a9c4ff", "#7a4fd0"];

thread_local! {
    static TOAST: RefCell<Option<slint::Timer>> = const { RefCell::new(None) };
}

pub fn toast(app: &AppWindow, text: &str, bad: bool) {
    let text = text.trim();
    if text.is_empty() {
        return;
    }
    app.set_toast(s(text));
    app.set_toast_bad(bad);
    let secs = (3.0 + text.chars().count() as f32 / 25.0).min(12.0);
    let weak = app.as_weak();
    let timer = slint::Timer::default();
    timer.start(
        slint::TimerMode::SingleShot,
        Duration::from_secs_f32(secs),
        move || {
            if let Some(app) = weak.upgrade() {
                app.set_toast(s(""));
            }
        },
    );
    TOAST.with(|t| *t.borrow_mut() = Some(timer));
}

pub fn rgb(c: u32) -> slint::Color {
    slint::Color::from_rgb_u8((c >> 16) as u8, (c >> 8) as u8, c as u8)
}

fn stars() -> Vec<Star> {
    let mut seed: u64 = 0x005e_ede1_2026;
    let mut next = move || {
        seed = seed
            .wrapping_mul(6364136223846793005)
            .wrapping_add(1442695040888963407);
        ((seed >> 33) as f64 / (1u64 << 31) as f64) as f32
    };
    (0..170)
        .map(|_| {
            let depth = next();
            Star {
                x: next(),
                y: next(),
                size: 1.0 + depth * depth * 2.4,
                phase: next() * 360.0,
                speed: 40.0 + next() * 120.0,
            }
        })
        .collect()
}

fn commands() -> Vec<Command> {
    let mut out: Vec<Command> = SECTIONS
        .iter()
        .enumerate()
        .map(|(i, (title, _, page))| Command {
            title: s(format!("{} · {}", labels::t("go"), labels::t(title))),
            hint: s(format!("Alt+{}", i + 1)),
            action: s(format!("go:{page}")),
        })
        .collect();
    for (title, hint, page) in [
        ("video", "studio_video", 11),
        ("images", "studio_images", 8),
        ("music", "studio_music", 3),
        ("compose", "studio_ace", 10),
        ("design", "studio_design", 7),
    ] {
        out.push(Command {
            title: s(format!("{} · {}", labels::t("go"), labels::t(title))),
            hint: s(labels::t(hint)),
            action: s(format!("go:{page}")),
        });
    }
    out.push(Command {
        title: s(labels::t("abort")),
        hint: s(labels::t("abort_hint")),
        action: s("abort"),
    });
    out.push(Command {
        title: s(labels::t("calm")),
        hint: s(labels::t("calm_detail")),
        action: s("calm"),
    });
    for &(title, hint, page, tab) in &[
        (
            "catalog",
            "catalog_hint",
            6,
            7,
        ),
        ("profiles", "profiles_hint", 6, 1),
        ("diagnostics", "health_hint", 6, 2),
        ("history", "history_hint", 6, 5),
        ("eliza_skills", "skills_hint", 6, 4),
        ("memory_garden", "memories", 5, 1),
        ("memory_facts", "people_notes", 5, 3),
        ("eliza_goals", "steps", 5, 6),
        ("work_title", "work_hint", 5, 8),
        ("lab", "results", 4, 3),
    ] {
        out.push(Command {
            title: s(labels::t(title)),
            hint: s(labels::t(hint)),
            action: s(format!("panel:{page}:{tab}")),
        });
    }
    out.push(Command {
        title: s(labels::t("open_smith")),
        hint: s(labels::t("window")),
        action: s("gamesmith"),
    });
    for (title, hint, tab) in [
        ("games_library", "library_hint", 2),
        ("gm", "campaigns_hint", 1),
        ("Steam", "steam_hint", 3),
        ("recommend", "pick_hint", 4),
    ] {
        out.push(Command {
            title: s(format!("{} · {}", labels::t("go"), labels::t(title))),
            hint: s(labels::t(hint)),
            action: s(format!("play:{tab}")),
        });
    }
    for (i, (_, name, _, _)) in PALS.iter().enumerate() {
        out.push(Command {
            title: s(format!("{} · {}", labels::t("palette"), labels::t(name))),
            hint: s(labels::t("theme")),
            action: s(format!("pal:{i}")),
        });
    }
    out
}

fn filter(all: &[Command], query: &str) -> Vec<Command> {
    let q = query.trim().to_lowercase();
    if q.is_empty() {
        return all.to_vec();
    }
    let words: Vec<&str> = q.split_whitespace().collect();
    all.iter()
        .filter(|c| {
            let hay = format!("{} {}", c.title, c.hint).to_lowercase();
            words.iter().all(|w| hay.contains(w))
        })
        .cloned()
        .collect()
}

fn release_grab(a: &AppWindow) {
    use slint::platform::{PointerEventButton, WindowEvent};
    let pos = slint::LogicalPosition::new(-10.0, -10.0);
    a.window().dispatch_event(WindowEvent::PointerReleased {
        position: pos,
        button: PointerEventButton::Left,
    });
    a.window().dispatch_event(WindowEvent::PointerExited);
    let w = a.as_weak();
    slint::Timer::single_shot(Duration::from_millis(250), move || {
        if let Some(a) = w.upgrade() {
            a.window().dispatch_event(WindowEvent::PointerReleased {
                position: pos,
                button: PointerEventButton::Left,
            });
            a.window().dispatch_event(WindowEvent::PointerExited);
        }
    });
}

fn wire_media(app: &AppWindow, client: daemon::Client) {
    let weak = app.as_weak();
    let c = client.clone();
    let t = slint::Timer::default();
    t.start(
        slint::TimerMode::Repeated,
        Duration::from_millis(300),
        move || {
            let want: Vec<String> = std::mem::take(&mut *md::WANT.lock().unwrap());
            for url in want {
                let weak = weak.clone();
                let c = c.clone();
                std::thread::spawn(move || {
                    let got = c
                        .bytes(&url)
                        .ok()
                        .and_then(|b| image::load_from_memory(&b).ok())
                        .map(|img| {
                            let img = if img.width() > 920 {
                                img.thumbnail(920, 920 * img.height() / img.width().max(1))
                            } else {
                                img
                            };
                            let rgba = img.to_rgba8();
                            let (w, h) = (rgba.width(), rgba.height());
                            (
                                slint::SharedPixelBuffer::<slint::Rgba8Pixel>::clone_from_slice(
                                    rgba.as_raw(),
                                    w,
                                    h,
                                ),
                                h as f32 / w.max(1) as f32,
                            )
                        });
                    let _ = weak.upgrade_in_event_loop(move |app| {
                        let (img, aspect) = match got {
                            Some((buf, a)) => (slint::Image::from_rgba8(buf), a),
                            None => (slint::Image::default(), 0.3),
                        };
                        md::put_image(&url, img, aspect);
                        refresh_markdown(&app);
                    });
                });
            }
        },
    );
    std::mem::forget(t);
    let c = client.clone();
    app.global::<MdLinks>().on_open(move |url| {
        let c = c.clone();
        let url = url.to_string();
        std::thread::spawn(move || {
            if let Ok(bytes) = c.bytes(&url) {
                let name = url.rsplit('/').next().unwrap_or("файл").to_string();
                let dir = std::env::temp_dir().join("elysium-desktop");
                let _ = std::fs::create_dir_all(&dir);
                let path = dir.join(&name);
                if std::fs::write(&path, bytes).is_ok() {
                    let _ = std::process::Command::new("xdg-open").arg(&path).spawn();
                }
            }
        });
    });
    let c = client;
    let weak = app.as_weak();
    app.global::<MdLinks>().on_save(move |url, name| {
        let c = c.clone();
        let (url, name) = (url.to_string(), name.to_string());
        let weak = weak.clone();
        std::thread::spawn(move || {
            let Some(path) = rfd::FileDialog::new()
                .set_title("Сохранить файл")
                .set_file_name(&name)
                .save_file()
            else {
                return;
            };
            let res = c
                .bytes(&url)
                .and_then(|b| std::fs::write(&path, b).map_err(|e| e.to_string()));
            let shown = path.display().to_string();
            let _ = weak.upgrade_in_event_loop(move |app| match res {
                Ok(()) => toast(&app, &format!("Сохранено: {shown}"), false),
                Err(e) => toast(&app, &format!("Не сохранилось: {e}"), true),
            });
        });
    });
}

fn refresh_markdown(app: &AppWindow) {
    let msgs = app.get_messages();
    let rows: Vec<ChatMsg> = (0..msgs.row_count())
        .filter_map(|i| msgs.row_data(i))
        .map(|m| ChatMsg {
            blocks: model(home::body(&m.raw, m.mine)),
            ..m
        })
        .collect();
    app.set_messages(model(rows));
    let turns = app.get_turns();
    let rows: Vec<Turn> = (0..turns.row_count())
        .filter_map(|i| turns.row_data(i))
        .map(|t| Turn {
            blocks: if t.gm {
                model(md::blocks(&md::speech(&t.raw)))
            } else {
                t.blocks.clone()
            },
            ..t
        })
        .collect();
    app.set_turns(model(rows));
}

static CURSOR: Mutex<Option<(f32, f32)>> = Mutex::new(None);

fn track_cursor(app: &AppWindow, visibility: Rc<avatar::visibility::Visibility>) {
    #[cfg(target_os = "linux")]
    wayland_drops(app);
    use slint::winit_030::winit::event::WindowEvent;
    use slint::winit_030::{EventResult, WinitWindowAccessor};
    let weak = app.as_weak();
    let queued = std::rc::Rc::new(std::cell::Cell::new(0u64));
    let ctrl = std::rc::Rc::new(std::cell::Cell::new(false));
    app.window().on_winit_window_event(move |w, ev| {
        match ev {
            WindowEvent::Occluded(covered) => visibility.covered(*covered),
            WindowEvent::Focused(true) => visibility.covered(false),
            WindowEvent::ModifiersChanged(m) => ctrl.set(m.state().control_key()),
            WindowEvent::KeyboardInput { event, .. } if ctrl.get() => {
                use slint::winit_030::winit::event::ElementState;
                use slint::winit_030::winit::keyboard::{Key, KeyCode, PhysicalKey};
                let latin = match event.physical_key {
                    PhysicalKey::Code(KeyCode::KeyC) => "c",
                    PhysicalKey::Code(KeyCode::KeyV) => "v",
                    PhysicalKey::Code(KeyCode::KeyX) => "x",
                    PhysicalKey::Code(KeyCode::KeyA) => "a",
                    PhysicalKey::Code(KeyCode::KeyZ) => "z",
                    PhysicalKey::Code(KeyCode::KeyY) => "y",
                    _ => "",
                };
                let foreign = matches!(&event.logical_key, Key::Character(t) if !t.is_ascii());
                if !latin.is_empty() && foreign {
                    let pressed = event.state == ElementState::Pressed;
                    let weak = weak.clone();
                    let _ = slint::invoke_from_event_loop(move || {
                        let Some(app) = weak.upgrade() else { return };
                        let text: slint::SharedString = latin.into();
                        app.window().dispatch_event(if pressed {
                            slint::platform::WindowEvent::KeyPressed { text }
                        } else {
                            slint::platform::WindowEvent::KeyReleased { text }
                        });
                    });
                    return EventResult::PreventDefault;
                }
            }
            #[cfg(not(target_os = "linux"))]
            WindowEvent::Touch(t) => {
                use slint::winit_030::winit::event::TouchPhase;
                let active = matches!(t.phase, TouchPhase::Started | TouchPhase::Moved);
                pen::update_touch(t.force.filter(|_| active).map(|f| f.normalized()));
            }
            WindowEvent::CursorMoved { position, .. } => {
                let k = w.scale_factor();
                *CURSOR.lock().unwrap() = Some((position.x as f32 / k, position.y as f32 / k));
            }
            WindowEvent::CursorLeft { .. } => *CURSOR.lock().unwrap() = None,
            WindowEvent::DroppedFile(path) => {
                let (x, y) = CURSOR.lock().unwrap().unwrap_or((0.0, 0.0));
                external_drop(&weak, &queued, path.to_string_lossy().to_string(), x, y);
            }
            _ => {}
        }
        EventResult::Propagate
    });
}

fn external_drop(
    weak: &slint::Weak<AppWindow>,
    queued: &std::rc::Rc<std::cell::Cell<u64>>,
    path: String,
    x: f32,
    y: f32,
) {
    let n = queued.get();
    queued.set(n + 1);
    let weak = weak.clone();
    let queued = queued.clone();
    slint::Timer::single_shot(std::time::Duration::from_millis(60 * n), move || {
        queued.set(queued.get().saturating_sub(1));
        let Some(app) = weak.upgrade() else { return };
        if app.get_page() == 1 {
            attach::add_files(&app, vec![std::path::PathBuf::from(path)]);
            return;
        }
        if app.get_page() == 7 {
            design::ui::drop_files(&app, &path, x, y + 34.0 * n as f32);
            return;
        }
        if !app.get_music_piece().open {
            crate::toast(&app, "Файлы бросают в открытый проект студии.", false);
            return;
        }
        app.set_daw_ext_drop_path(s(path.clone()));
        app.set_daw_ext_drop_x(x);
        app.set_daw_ext_drop_y(y + 34.0 * n as f32);
        app.set_daw_ext_drop_n(app.get_daw_ext_drop_n() + 1);
    });
}

#[cfg(target_os = "linux")]
fn wayland_drops(app: &AppWindow) {
    use raw_window_handle::{HasDisplayHandle, HasWindowHandle, RawDisplayHandle, RawWindowHandle};
    use slint::winit_030::WinitWindowAccessor;
    let weak = app.as_weak();
    slint::Timer::single_shot(std::time::Duration::from_millis(800), move || {
        let Some(app) = weak.upgrade() else { return };
        let handles = app
            .window()
            .with_winit_window(|win| {
                let d = win.display_handle().ok()?.as_raw();
                let w = win.window_handle().ok()?.as_raw();
                match (d, w) {
                    (RawDisplayHandle::Wayland(d), RawWindowHandle::Wayland(w)) => {
                        Some((d.display.as_ptr(), w.surface.as_ptr()))
                    }
                    _ => None,
                }
            })
            .flatten();
        let Some((display, surface)) = handles else {
            return;
        };
        let dnd = unsafe { wl_dnd::Dnd::attach(display, surface) }
            .map(|d| std::rc::Rc::new(std::cell::RefCell::new(d)));
        let queued = std::rc::Rc::new(std::cell::Cell::new(0u64));
        let timer = slint::Timer::default();
        let weak = weak.clone();
        let mut seen: Vec<(String, std::time::Instant)> = Vec::new();
        timer.start(
            slint::TimerMode::Repeated,
            std::time::Duration::from_millis(30),
            move || {
                let mut drops: Vec<(Vec<std::path::PathBuf>, f64, f64)> =
                    smithay_clipboard::dnd::take_drops();
                if let Some(d) = &dnd {
                    drops.extend(d.borrow_mut().poll());
                }
                seen.retain(|(_, t)| t.elapsed() < std::time::Duration::from_secs(1));
                for (files, x, y) in drops {
                    for f in files {
                        let path = f.to_string_lossy().to_string();
                        if seen.iter().any(|(p, _)| *p == path) {
                            continue;
                        }
                        seen.push((path.clone(), std::time::Instant::now()));
                        external_drop(&weak, &queued, path, x as f32, y as f32);
                    }
                }
            },
        );
        DND_TIMER.with(|t| *t.borrow_mut() = Some(timer));
    });
}

thread_local! {
    static DND_TIMER: std::cell::RefCell<Option<slint::Timer>> = const { std::cell::RefCell::new(None) };
}

fn window_frame(app: &AppWindow, visibility: Rc<avatar::visibility::Visibility>) {
    use slint::winit_030::WinitWindowAccessor;
    use slint::winit_030::winit::window::ResizeDirection;
    let w = app.as_weak();
    app.on_win_drag(move || {
        if let Some(a) = w.upgrade() {
            a.window().with_winit_window(|win| {
                let _ = win.drag_window();
            });
            release_grab(&a);
        }
    });
    let w = app.as_weak();
    app.on_win_min(move || {
        if let Some(a) = w.upgrade() {
            a.window().with_winit_window(|win| {
                visibility.covered(true);
                win.set_minimized(true);
            });
        }
    });
    let w = app.as_weak();
    app.on_win_max(move || {
        if let Some(a) = w.upgrade() {
            a.window()
                .with_winit_window(|win| win.set_maximized(!win.is_maximized()));
        }
    });
    let w = app.as_weak();
    app.on_studio_screen(move |on| {
        if let Some(a) = w.upgrade() {
            a.window().with_winit_window(|win| {
                win.set_fullscreen(on.then_some(
                    slint::winit_030::winit::window::Fullscreen::Borderless(None),
                ));
                win.set_title(if on {
                    "Эвтерпа"
                } else {
                    "Элизиум"
                });
            });
        }
    });
    let w = app.as_weak();
    app.on_win_close(move || {
        let Some(a) = w.upgrade() else { return };
        #[cfg(target_os = "linux")]
        if tray::available() {
            let _ = a.hide();
            static ONCE: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
            if !ONCE.swap(true, std::sync::atomic::Ordering::Relaxed) {
                let _ = std::process::Command::new("notify-send")
                    .args([
                        "-a",
                        "Элизиум",
                        "-i",
                        "elysium",
                        "Элизиум в трее",
                        "Окно спрятано — щёлкни по значку, чтобы вернуть. Выйти — из его меню.",
                    ])
                    .spawn();
            }
        } else {
            design::ui::quit(&a);
        }
        #[cfg(not(target_os = "linux"))]
        design::ui::quit(&a);
    });
    let w = app.as_weak();
    app.on_win_resize(move |d| {
        let dir = match d.as_str() {
            "w" => ResizeDirection::West,
            "e" => ResizeDirection::East,
            "n" => ResizeDirection::North,
            "s" => ResizeDirection::South,
            "nw" => ResizeDirection::NorthWest,
            "ne" => ResizeDirection::NorthEast,
            "sw" => ResizeDirection::SouthWest,
            _ => ResizeDirection::SouthEast,
        };
        if let Some(a) = w.upgrade() {
            a.window().with_winit_window(|win| {
                let _ = win.drag_resize_window(dir);
            });
            release_grab(&a);
        }
    });
}

fn settings_path() -> std::path::PathBuf {
    crate::profile::root().join("desktop-settings.json")
}

fn load_settings() -> serde_json::Value {
    std::fs::read_to_string(settings_path())
        .ok()
        .and_then(|t| serde_json::from_str(&t).ok())
        .unwrap_or_default()
}

fn save_settings(pal: i32, calm: bool, blur: bool, voice: bool) {
    let path = settings_path();
    let _ = std::fs::create_dir_all(path.parent().unwrap());
    let _ = std::fs::write(
        path,
        serde_json::json!({ "pal": pal, "calm": calm, "blur": blur, "voice": voice }).to_string(),
    );
}

fn arg(name: &str) -> Option<String> {
    std::env::args().skip_while(|a| a != name).nth(1)
}

fn main() -> Result<(), slint::PlatformError> {
    if let Some(i) = std::env::args().position(|a| a == "--dz-render") {
        let a: Vec<String> = std::env::args().collect();
        let (Some(src), Some(out)) = (a.get(i + 1), a.get(i + 2)) else {
            eprintln!("--dz-render <doc.json> <out.png> [масштаб]");
            std::process::exit(2);
        };
        let scale = a
            .get(i + 3)
            .and_then(|v| v.parse::<f32>().ok())
            .unwrap_or(1.0)
            .clamp(0.05, 4.0);
        if let Err(error) =
            design::render::png_file(std::path::Path::new(src), std::path::Path::new(out), scale)
        {
            eprintln!("{error}");
            std::process::exit(1);
        }
        return Ok(());
    }
    if std::env::args_os().skip(1).eq([std::ffi::OsString::from("--refresh-samples")]) {
        match daw::starter::build(false) {
            Ok(added) => println!("{added}"),
            Err(error) => {
                eprintln!("{error}");
                std::process::exit(1);
            }
        }
        return Ok(());
    }
    if std::env::args().any(|arg| arg == "--forge-catalog") {
        println!("{}", daw::voice::forge_catalog());
        return Ok(());
    }
    if let Some(output) = arg("--render-daw") {
        if let Err(error) = daw::render_stdin(std::path::Path::new(&output)) {
            eprintln!("{error}");
            std::process::exit(1);
        }
        return Ok(());
    }
    if let Some(i) = std::env::args().position(|a| a == "--avatar-worker") {
        let a: Vec<String> = std::env::args().collect();
        let w = a.get(i + 1).and_then(|v| v.parse().ok()).unwrap_or(300);
        let h = a.get(i + 2).and_then(|v| v.parse().ok()).unwrap_or(360);
        avatar::worker_main(w, h);
        return Ok(());
    }
    let draft = if std::env::args().any(|a| a == "--chat-draft-stdin") {
        match single::read_draft(std::io::stdin().lock()) {
            Ok(text) => Some(text),
            Err(error) => {
                eprintln!("{error}");
                std::process::exit(2);
            }
        }
    } else {
        None
    };
    if arg("--snapshot").is_none() {
        match single::handoff(draft.as_deref()) {
            Ok(true) => return Ok(()),
            Ok(false) => {}
            Err(error) => {
                eprintln!("Не удалось открыть Элизиум: {error}");
                std::process::exit(1);
            }
        }
    }
    let (default_renderer, fallback) = if cfg!(feature = "skia") {
        ("skia-opengl", "skia-software")
    } else {
        ("femtovg", "software")
    };
    let renderer = std::env::var("ELY_RENDERER").unwrap_or_else(|_| default_renderer.into());
    if let Err(error) = slint::BackendSelector::new()
        .backend_name("winit".into())
        .renderer_name(renderer.clone())
        .select()
    {
        eprintln!("Renderer {renderer} failed ({error}), trying {fallback}");
        slint::BackendSelector::new()
            .backend_name("winit".into())
            .renderer_name(fallback.into())
            .select()?;
    }
    let _ = slint::set_xdg_app_id("elysium-public-desktop");
    let app = AppWindow::new()?;
    labels::wire(&app);
    if arg("--snapshot").is_some()
        && let Some(size) = arg("--snapshot-size")
        && let Some((w, h)) = size
            .split_once('x')
            .and_then(|(w, h)| Some((w.parse::<f32>().ok()?, h.parse::<f32>().ok()?)))
    {
        app.window()
            .set_size(slint::LogicalSize::new(w.max(1080.0), h.max(680.0)));
    }
    let Some(client) = daemon::connect(arg("--snapshot").is_some(), arg("--daemon-url").as_deref())
    else {
        eprintln!(
            "--daemon-url принимает только http://127.0.0.1 с номером порта в режиме --snapshot"
        );
        std::process::exit(2);
    };
    let settings = load_settings();
    let pal = arg("--pal")
        .and_then(|p| p.parse().ok())
        .unwrap_or(settings["pal"].as_i64().unwrap_or(0) as i32);
    app.global::<Theme>().set_pal(pal);
    md::set_accent(ACCENTS[pal.clamp(0, 4) as usize]);
    {
        let weak = app.as_weak();
        app.on_palette_changed(move || {
            let Some(app) = weak.upgrade() else { return };
            md::set_accent(ACCENTS[app.global::<Theme>().get_pal().clamp(0, 4) as usize]);
            let msgs = app.get_messages();
            let rows: Vec<ChatMsg> = (0..msgs.row_count())
                .filter_map(|i| msgs.row_data(i))
                .map(|m| ChatMsg {
                    blocks: model(home::body(&m.raw, m.mine)),
                    ..m
                })
                .collect();
            app.set_messages(model(rows));
        });
    }
    app.set_gallery_blur(settings["blur"].as_bool().unwrap_or(true));
    app.set_voice_auto(settings["voice"].as_bool().unwrap_or(false));
    app.set_calm(
        std::env::args().any(|a| a == "--calm") || settings["calm"].as_bool().unwrap_or(false),
    );
    app.set_page(arg("--page").and_then(|p| p.parse().ok()).unwrap_or(0));
    if let Some(text) = draft {
        app.set_page(1);
        app.invoke_append_draft(s(text));
    }
    app.set_mem_tab(arg("--mem").and_then(|p| p.parse().ok()).unwrap_or(0));
    app.set_sys_tab(arg("--sys").and_then(|p| p.parse().ok()).unwrap_or(0));
    app.set_studio_tab(arg("--studio").and_then(|p| p.parse().ok()).unwrap_or(0));
    app.set_play_tab(
        arg("--play")
            .and_then(|p| p.parse().ok())
            .unwrap_or(if app.get_page() == 2 { 1 } else { 0 }),
    );
    app.set_game_tab(arg("--tab").and_then(|p| p.parse().ok()).unwrap_or(0));
    if let Some(sub) = arg("--sub") {
        let weak = app.as_weak();
        slint::Timer::single_shot(Duration::from_millis(400), move || {
            if let Some(app) = weak.upgrade() {
                app.global::<Games>().invoke_act(s("v-sub"), s(&sub));
            }
        });
    }
    if std::env::args().any(|a| a == "--petals") {
        let weak = app.as_weak();
        slint::Timer::single_shot(Duration::from_millis(500), move || {
            if let Some(app) = weak.upgrade() {
                app.set_petals(app.get_petals() + 1);
            }
        });
    }
    if let Some(name) = arg("--act") {
        let weak = app.as_weak();
        let at = arg("--act-at").and_then(|v| v.parse().ok()).unwrap_or(6000);
        slint::Timer::single_shot(Duration::from_millis(at), move || {
            if let Some(app) = weak.upgrade() {
                app.invoke_game_act(s(&name), s(""));
            }
        });
    }
    if let Some(list) = arg("--vs") {
        for (n, step) in list.split(';').map(str::to_string).enumerate() {
            let weak = app.as_weak();
            slint::Timer::single_shot(Duration::from_millis(2500 + 1200 * n as u64), move || {
                if let Some(app) = weak.upgrade() {
                    let (what, a) = step.split_once(':').unwrap_or((step.as_str(), ""));
                    app.invoke_vs_act(s(what), s(a));
                }
            });
        }
    }
    if let Some(list) = arg("--games") {
        for (n, one) in list.split(';').map(str::to_string).enumerate() {
            let weak = app.as_weak();
            slint::Timer::single_shot(Duration::from_millis(4000 + 2500 * n as u64), move || {
                let Some(app) = weak.upgrade() else { return };
                let (what, arg) = one.split_once(':').unwrap_or((one.as_str(), ""));
                app.global::<Games>().invoke_act(s(what), s(arg));
            });
        }
    }
    if let Some(list) = arg("--im") {
        let mut delay = 1500u64;
        for one in list.split(';').map(str::to_string) {
            let (what, rest) = one.split_once(':').unwrap_or((one.as_str(), ""));
            let (arg, num) = rest.rsplit_once(':').unwrap_or((rest, "0"));
            let (what, arg, num) = (
                what.to_string(),
                arg.to_string(),
                num.parse::<f32>().unwrap_or(0.0),
            );
            if what == "wait" {
                delay += num as u64;
                continue;
            }
            let weak = app.as_weak();
            slint::Timer::single_shot(Duration::from_millis(delay), move || {
                let Some(app) = weak.upgrade() else { return };
                match what.strip_prefix("civ.") {
                    Some(civ) => app.global::<Civ>().invoke_act(s(civ), s(&arg), num),
                    None => app.invoke_im_act(s(&what), s(&arg), num),
                }
            });
        }
    }
    if std::env::args().any(|a| a == "--master") {
        app.set_master_open(true);
        master::set_nav(|n| {
            n.group = arg("--master-group").unwrap_or_default();
            n.section = arg("--master-section").unwrap_or_default();
            n.query = arg("--master-q").unwrap_or_default();
        });
    }
    app.set_splash(arg("--snapshot").is_none() || std::env::args().any(|a| a == "--splash"));

    app.set_stars(model(stars()));
    app.set_sections(model(
        SECTIONS
            .iter()
            .map(|(t, i, p)| Section {
                title: s(labels::t(t)),
                icon: s(i),
                key: s(t),
                page: *p,
            })
            .collect(),
    ));
    {
        let w = app.as_weak();
        app.on_dz_act(move |what, arg, v| {
            if let Some(a) = w.upgrade() {
                design::ui::act(&a, &what, &arg, v);
            }
        });
        let w = app.as_weak();
        app.on_dz_pointer(move |k, x, y, vx, vy, m, b| {
            if let Some(a) = w.upgrade() {
                design::ui::pointer(&a, &k, (x, y), (vx, vy), m, b);
            }
        });
        let w = app.as_weak();
        app.on_dz_prop(move |k, v| {
            if let Some(a) = w.upgrade() {
                design::ui::set_prop(&a, &k, &v);
            }
        });
    }
    app.set_pals(model(
        PALS.iter()
            .map(|(k, n, a, b)| Pal {
                key: s(k),
                name: s(labels::t(n)),
                a: rgb(*a),
                b: rgb(*b),
            })
            .collect(),
    ));
    let all_commands = Rc::new(commands());
    app.set_commands(model(all_commands.to_vec()));

    let shared = Arc::new(Mutex::new(home::Snapshot::default()));
    home::spawn_poller(client.clone(), shared.clone());
    let visibility = Rc::new(avatar::visibility::Visibility::default());

    {
        let weak = app.as_weak();
        let born = std::time::Instant::now();
        let shared_avatar = shared.clone();
        let view = visibility.clone();
        let t = slint::Timer::default();
        let live = avatar::model_path().exists();
        if live {
            avatar::command::poll();
        }
        let shown: Rc<RefCell<usize>> = Rc::new(RefCell::new(0));
        let tick_log = std::env::var("ELY_TICK_LOG").is_ok();
        let gaps: Rc<RefCell<(std::time::Instant, std::time::Instant, u32, u128)>> = Rc::new(
            RefCell::new((std::time::Instant::now(), std::time::Instant::now(), 0, 0)),
        );
        t.start(
            slint::TimerMode::Repeated,
            Duration::from_millis(33),
            move || {
                if tick_log {
                    let mut g = gaps.borrow_mut();
                    let now = std::time::Instant::now();
                    g.3 = g.3.max(now.duration_since(g.1).as_millis());
                    g.1 = now;
                    g.2 += 1;
                    if now.duration_since(g.0).as_secs() >= 5 {
                        eprintln!("тики: {} за 5 с, самая длинная пауза {} мс", g.2, g.3);
                        *g = (now, now, 0, 0);
                    }
                }
                let Some(app) = weak.upgrade() else { return };
                let exposed = view.exposed(app.window().is_visible(), app.window().is_minimized());
                if exposed && !app.get_calm() {
                    app.global::<Theme>()
                        .set_clock(born.elapsed().as_secs_f32());
                }
                if !live {
                    return;
                }
                let active = exposed && view.needs_frame(
                    app.get_page() == 0, app.get_splash(), app.get_calm(), app.get_avatar_live(),
                );
                avatar::set_active(active);
                if !active {
                    return;
                }
                avatar::start(300, 360);
                let snap = shared_avatar
                    .lock()
                    .unwrap_or_else(|e| e.into_inner())
                    .clone();
                avatar::set_input(avatar::Input {
                    body: Default::default(),
                    speaking: speech::speaking() && player::playing(),
                    thinking: app.get_thinking(),
                    playing: snap.party.as_ref().is_some_and(|party| party.at_table),
                    busy: snap.busy || snap.web_jobs > 0,
                    emotion: app.get_eliza_emotion().to_string(),
                    mouth: speech::mouth(),
                    look: CURSOR
                        .lock()
                        .unwrap()
                        .map(|(x, y)| {
                            let (hx, hy) = (app.get_halo_x(), app.get_halo_y());
                            (
                                ((x - hx) / 520.0).clamp(-1.0, 1.0),
                                ((y - hy) / 380.0).clamp(-1.0, 1.0),
                            )
                        })
                        .unwrap_or((0.0, 0.0)),
                });
                let frame = avatar::FRAME.lock().unwrap().clone();
                if let Some(f) = frame {
                    let key = Arc::as_ptr(&f) as usize;
                    if *shown.borrow() != key {
                        *shown.borrow_mut() = key;
                        let buf = slint::SharedPixelBuffer::<slint::Rgba8Pixel>::clone_from_slice(
                            &f.px, f.w, f.h,
                        );
                        app.set_avatar_frame(slint::Image::from_rgba8_premultiplied(buf));
                        app.set_avatar_live(true);
                    }
                }
            },
        );
        std::mem::forget(t);
    }

    let typing = Rc::new(RefCell::new(home::Typing::default()));
    {
        let weak = app.as_weak();
        let shared = shared.clone();
        let typing = typing.clone();
        let applied = Rc::new(RefCell::new(0u64));
        let steam = RefCell::new(notify::SteamNotices::load(
            settings_path().with_file_name("steam-notices.json"),
        ));
        let proton = RefCell::new(notify::SteamNotices::load_as(
            settings_path().with_file_name("proton-notices.json"),
            "GameSmith · Proton",
            notify::PROTON_PAGE,
        ));
        let timer = slint::Timer::default();
        timer.start(
            slint::TimerMode::Repeated,
            Duration::from_millis(40),
            move || {
                let Some(app) = weak.upgrade() else { return };
                let snap = shared.lock().unwrap_or_else(|e| e.into_inner()).clone();
                if snap.version != *applied.borrow() {
                    *applied.borrow_mut() = snap.version;
                    home::apply(&app, &snap, &mut typing.borrow_mut());
                    steam.borrow_mut().apply(&app, &snap.steam_alerts);
                    proton.borrow_mut().apply(&app, &snap.proton_alerts);
                }
                home::tick_busy(&app);
                daw::edit::forge_live_tick(&app);
                let mut ty = typing.borrow_mut();
                if ty.tick() {
                    let mut info = app.get_home();
                    info.says = s(ty.visible());
                    app.set_home(info);
                }
            },
        );
        std::mem::forget(timer);
    }

    conversation::wire(&app, client.clone());
    let send = {
        let weak = app.as_weak();
        let client = client.clone();
        Rc::new(move |text: String| {
            let Some(app) = weak.upgrade() else { return };
            let Some(revision) = conversation::revision() else {
                if !text.is_empty() {
                    app.invoke_append_draft(s(text));
                }
                toast(&app, labels::t("chat_wait"), false);
                return;
            };
            let files = attach::take(&app);
            let shown = [text.trim(), attach::caption(&files).as_str()]
                .iter()
                .filter(|t| !t.is_empty())
                .copied()
                .collect::<Vec<_>>()
                .join("\n\n");
            let msgs = app.get_messages();
            let mut rows: Vec<ChatMsg> = (0..msgs.row_count())
                .filter_map(|i| msgs.row_data(i))
                .collect();
            let optimistic = chat_jobs::begin(&app);
            rows.push(ChatMsg {
                ticket: optimistic,
                mine: true,
                blocks: model(md::plain(&shown)),
                time: s(home::now_hhmm()),
                raw: s(&shown),
            });
            app.set_messages(model(rows));
            let weak = weak.clone();
            let client = client.clone();
            std::thread::spawn(move || {
                let job = match client.send(&text, &files, &revision) {
                    Ok(j) => j,
                    Err(e) => {
                        let _ = weak.upgrade_in_event_loop(move |app| {
                            home::push_reply(&app, format!("⚠ {e}"));
                            let msgs = app.get_messages();
                            let mut rows: Vec<ChatMsg> = (0..msgs.row_count())
                                .filter_map(|i| msgs.row_data(i))
                                .collect();
                            if home::discard_unsent(&mut rows, optimistic, &shown) {
                                app.set_messages(model(rows));
                            }
                            if !text.trim().is_empty() {
                                app.invoke_append_draft(s(&text));
                            }
                            attach::restore(&app, files);
                            chat_jobs::acknowledge(&app, None);
                        });
                        return;
                    }
                };
                let _ = weak.upgrade_in_event_loop(move |_app| attach::sent(&files));
                home::follow_job(&client, &job, weak);
            });
        })
    };
    {
        let send = send.clone();
        app.on_send(move |t| send(t.to_string()));
    }
    attach::wire(&app, client.clone());
    stickers::wire(&app, client.clone());
    speech::wire(&app, client.clone());
    {
        let (w, c) = (app.as_weak(), client.clone());
        app.on_music_open(move |id| {
            if let Some(a) = w.upgrade() {
                music::open(&a, &c, &id);
            }
        });
        let w = app.as_weak();
        app.on_music_back(move || {
            if let Some(a) = w.upgrade() {
                music::close(&a);
            }
        });
        let (w, c) = (app.as_weak(), client.clone());
        app.on_music_play(move || {
            if let Some(a) = w.upgrade() {
                music::play(&a, &c);
            }
        });
        let w = app.as_weak();
        app.on_music_stop(move || {
            if let Some(a) = w.upgrade() {
                music::stop(&a);
            }
        });
        let (w2, c2) = (app.as_weak(), client.clone());
        app.on_music_transport(move |what, v| {
            if let Some(a) = w2.upgrade() {
                music::transport(&a, &c2, &what, &v);
            }
        });
        let w = app.as_weak();
        app.on_daw_act(move |what, a, b, x, t| {
            if let Some(app) = w.upgrade() {
                daw::edit::act(&app, &what, a, b, x, &t);
            }
        });
        let w = app.as_weak();
        app.on_daw_pointer(move |area, kind, btn, x, y, m, ppb| {
            if let Some(app) = w.upgrade() {
                daw::edit::pointer(&app, &area, &kind, btn, x, y, m, ppb);
            }
        });
        app.on_daw_lane_pos(daw::edit::lane_pos);
        app.on_daw_snap_win(|id, x, y, w, h, ww, wh, o| {
            use slint::Model as _;
            let list: Vec<DWin> = o.iter().collect();
            daw::edit::snap_win(&id, (x, y), (w, h), (ww, wh), &list)
        });
        let w = app.as_weak();
        app.on_daw_knob(move |id, v, f| {
            if let Some(app) = w.upgrade() {
                daw::edit::knob(&app, &id, v, f);
            }
        });
        let (w, c) = (app.as_weak(), client.clone());
        app.on_music_create(move |t, preset, parts| {
            if let Some(app) = w.upgrade() {
                music::new_project(&app, &c, &t, &preset, parts);
            }
        });
        let (w, c) = (app.as_weak(), client.clone());
        app.on_music_delete(move |id| {
            if let Some(app) = w.upgrade() {
                music::delete_project(&app, &c, &id);
            }
        });
        let (w, c) = (app.as_weak(), client.clone());
        app.on_music_rename(move |id, t| {
            if let Some(app) = w.upgrade() {
                music::rename_project(&app, &c, &id, &t);
            }
        });
    }
    app.set_daw_keys(model(
        daw::keys::rows()
            .into_iter()
            .map(|(g, k, w)| DKey {
                group: s(g),
                keys: s(k),
                what: s(w),
            })
            .collect::<Vec<_>>(),
    ));
    if !music_pending::all(&music_pending::dir()).is_empty() {
        music::retry_pending(app.as_weak(), client.clone());
    }
    if let Some(f) = arg("--ide-file") {
        panels::preset_ide_file(&f, arg("--ide-edit").is_some());
    }
    if let Some(script) = arg("--dz-do") {
        for (k, cmd) in script.split(';').map(str::to_string).enumerate() {
            let weak = app.as_weak();
            slint::Timer::single_shot(Duration::from_millis(2500 + 400 * k as u64), move || {
                let Some(a) = weak.upgrade() else { return };
                let f: Vec<&str> = cmd.split(':').collect();
                let n = |i: usize| f.get(i).and_then(|x| x.parse::<f32>().ok()).unwrap_or(0.0);
                match f.first().copied() {
                    Some("a") => {
                        design::ui::act(&a, f.get(1).unwrap_or(&""), f.get(2).unwrap_or(&""), n(3))
                    }
                    Some("p") => design::ui::pointer(
                        &a,
                        f.get(1).unwrap_or(&""),
                        (n(2), n(3)),
                        (0.0, 0.0),
                        n(4) as i32,
                        0,
                    ),
                    Some("k") => {
                        design::ui::set_prop(&a, f.get(1).unwrap_or(&""), &f[2..].join(":"))
                    }
                    _ => {}
                }
            });
        }
    }
    if let Some(id) = arg("--music") {
        music::open(&app, &client, &id);
        if let Some(script) = arg("--daw-do") {
            for (k, cmd) in script.split(';').map(str::to_string).enumerate() {
                let weak = app.as_weak();
                slint::Timer::single_shot(
                    Duration::from_millis(3000 + 250 * k as u64),
                    move || {
                        let Some(a) = weak.upgrade() else { return };
                        let f: Vec<&str> = cmd.split(':').collect();
                        let n =
                            |i: usize| f.get(i).and_then(|x| x.parse::<f32>().ok()).unwrap_or(0.0);
                        match f.first().copied() {
                            Some("p") => daw::edit::pointer(
                                &a,
                                f.get(1).unwrap_or(&""),
                                f.get(2).unwrap_or(&""),
                                n(3) as i32,
                                n(4),
                                n(5),
                                n(6) as i32,
                                n(7),
                            ),
                            Some("a") => daw::edit::act(
                                &a,
                                f.get(1).unwrap_or(&""),
                                n(2) as i32,
                                n(3) as i32,
                                n(4),
                                f.get(5).unwrap_or(&""),
                            ),
                            Some("k") => daw::edit::knob(
                                &a,
                                &f[1..f.len().saturating_sub(2)].join(":"),
                                n(f.len() - 2),
                                f.last() == Some(&"1"),
                            ),
                            Some("t") if f.get(1) == Some(&"play") => a.invoke_music_play(),
                            Some("r") => daw::edit::palette_run(&a, &f[1..].join(":")),
                            _ => {}
                        }
                    },
                );
            }
        }
        if let Some(ws) = arg("--daw-win") {
            for (k, w) in ws.split(',').map(str::to_string).enumerate() {
                let weak = app.as_weak();
                slint::Timer::single_shot(
                    Duration::from_millis(3500 + 300 * k as u64),
                    move || {
                        if let Some(a) = weak.upgrade() {
                            a.invoke_daw_show_window(s(w));
                        }
                    },
                );
            }
        }
    }
    {
        let weak = app.as_weak();
        app.on_garden_pick(move |i| {
            if let Some(app) = weak.upgrade() {
                panels::garden_pick(&app, i);
            }
        });
        let weak = app.as_weak();
        app.on_garden_play(move || {
            if let Some(app) = weak.upgrade() {
                panels::garden_play(&app);
            }
        });
        let weak = app.as_weak();
        app.on_garden_recall(move || {
            if let Some(app) = weak.upgrade() {
                panels::garden_recall(&app);
            }
        });
    }
    {
        let send = send.clone();
        let weak = app.as_weak();
        app.on_ask(move |t| {
            if t.to_lowercase().contains("асфодел") {
                if let Some(app) = weak.upgrade() {
                    app.set_petals(app.get_petals() + 1);
                    let mut info = app.get_home();
                    info.says = s("Нашёл мой цветок. Теперь сад твой.");
                    app.set_home(info);
                }
                return;
            }
            if let Some(app) = weak.upgrade() {
                app.set_page(1);
            }
            send(t.to_string());
        });
    }
    {
        let client = client.clone();
        app.on_stop(move || {
            let c = client.clone();
            std::thread::spawn(move || {
                let _ = c.control("stop");
            });
        });
    }
    {
        let client = client.clone();
        app.on_abort(move || {
            let c = client.clone();
            std::thread::spawn(move || {
                let _ = c.control("forcestop");
            });
        });
    }
    {
        let weak = app.as_weak();
        let client_go = client.clone();
        let shared_go = shared.clone();
        app.on_go(move |where_| {
            let Some(app) = weak.upgrade() else { return };
            if where_ == "gamesmith" {
                let weak = app.as_weak();
                let client = client_go.clone();
                std::thread::spawn(move || {
                    let result = client.control("gamesmith_open");
                    let _ = weak.upgrade_in_event_loop(move |app| {
                        if let Err(error) = result {
                            toast(&app, &error, true);
                        }
                    });
                });
                return;
            }
            match where_.as_str() {
                "work" => {
                    app.set_mem_tab(8);
                    app.set_page(5);
                    return;
                }
                "avatar-wave" => {
                    avatar::perform("f_wave");
                    return;
                }
                "avatar-nod" => {
                    avatar::perform("nod");
                    return;
                }
                "avatar-read" => {
                    app.invoke_ask(s("Что у меня сейчас на экране?"));
                    return;
                }
                "avatar-calm" => {
                    app.set_calm(!app.get_calm());
                    return;
                }
                "seven" => {
                    toast(&app, "Семь нажатий. Сад открыт.", false);
                    return;
                }
                "asphodel" => {
                    toast(&app, "Нашёл мой цветок.", false);
                    return;
                }
                "frames" => {
                    let key = shared_go
                        .lock()
                        .unwrap()
                        .party
                        .as_ref()
                        .map(|p| p.key.clone())
                        .unwrap_or_default();
                    let c = client_go.clone();
                    let weak = app.as_weak();
                    std::thread::spawn(move || {
                        let got = c.post(
                            "/api/game/act",
                            serde_json::json!({ "party": key, "action": "keyart_draw" }),
                        );
                        let _ = weak.upgrade_in_event_loop(move |app| match got {
                            Ok(v) => toast(
                                &app,
                                v["result"]
                                    .as_str()
                                    .unwrap_or("Кадры поставлены в очередь."),
                                false,
                            ),
                            Err(e) => toast(&app, &e, true),
                        });
                    });
                    return;
                }
                "gallery" => {
                    app.set_page(8);
                    app.invoke_im_act(s("tab"), s(""), 1.0);
                    return;
                }
                _ => {}
            }
            {
                app.set_page(match where_.as_str() {
                    "chat" => 1,
                    "game" => {
                        app.set_play_tab(1);
                        2
                    }
                    "music" => 3,
                    "studio" => 4,
                    "design" => 7,
                    _ => 0,
                });
            }
        });
    }
    {
        let weak = app.as_weak();
        let client = client.clone();
        app.on_open_thumb(move |i| {
            if let Some(app) = weak.upgrade()
                && let Some(row) = app.get_thumbs().row_data(i as usize)
            {
                home::open_image(client.clone(), row.name.to_string());
            }
        });
    }
    {
        let weak = app.as_weak();
        let all = all_commands.clone();
        app.on_query(move |q| {
            if let Some(app) = weak.upgrade() {
                let mut list = Vec::new();
                if app.get_page() == 3 && app.get_music_piece().open {
                    list.extend(daw::palette::find(&q, 40).into_iter().map(|e| Command {
                        title: s(e.title),
                        hint: s(e.hint),
                        action: s(e.action),
                    }));
                }
                list.extend(filter(&all, &q));
                app.set_commands(model(list));
                app.set_command_current(0);
            }
        });
    }
    {
        let weak = app.as_weak();
        let client = client.clone();
        app.on_run(move |c| {
            let Some(app) = weak.upgrade() else { return };
            let action = c.action.to_string();
            if action.starts_with("daw:") {
                daw::edit::palette_run(&app, &action);
            } else if let Some(i) = action.strip_prefix("go:") {
                let page = i.parse().unwrap_or(0);
                if page == 4 {
                    app.set_studio_tab(0);
                }
                app.set_page(page);
            } else if let Some((page, tab)) = action
                .strip_prefix("panel:")
                .and_then(|p| p.split_once(':'))
            {
                if let (Ok(page), Ok(tab)) = (page.parse::<i32>(), tab.parse::<i32>()) {
                    match page {
                        4 => app.set_studio_tab(tab),
                        5 => app.set_mem_tab(tab),
                        6 => app.set_sys_tab(tab),
                        _ => return,
                    }
                    if app.get_page() == page {
                        app.invoke_panel_open(page, tab);
                    } else {
                        app.set_page(page);
                    }
                }
            } else if let Some(t) = action.strip_prefix("play:") {
                let tab = t.parse().unwrap_or(0);
                app.set_play_tab(tab);
                if app.get_page() == 2 {
                    app.invoke_page_opened(2);
                } else {
                    app.set_page(2);
                }
            } else if let Some(i) = action.strip_prefix("pal:") {
                app.global::<Theme>().set_pal(i.parse().unwrap_or(0));
            } else if action == "calm" {
                app.set_calm(!app.get_calm());
            } else if action == "gamesmith" {
                app.invoke_go(s("gamesmith"));
            } else if action == "abort" {
                let c = client.clone();
                std::thread::spawn(move || {
                    let _ = c.control("forcestop");
                });
            }
        });
    }

    sections::wire(&app, client.clone());
    imagine::wire(&app, client.clone());
    mesh3d::wire(&app, client.clone());
    voice_studio::wire(&app, client.clone());
    video::wire(&app, client.clone());
    ace_music::wire(&app, client.clone());
    games::wire(&app, client.clone());
    window_frame(&app, visibility.clone());
    track_cursor(&app, visibility);
    wire_media(&app, client.clone());
    {
        let w = app.as_weak();
        let c = client.clone();
        app.on_note_open(move |page| {
            if let Some(a) = w.upgrade() {
                if page == notify::STEAM_PAGE {
                    game_feed::open_steam(&a, &c, "alerts");
                } else if page == notify::PROTON_PAGE {
                    game_feed::open_proton(&a, &c);
                } else if page >= 0 {
                    if page == 2 {
                        a.set_play_tab(1);
                    }
                    a.set_page(page);
                }
                notify::read_all(&a);
            }
        });
        let w = app.as_weak();
        app.on_notes_read(move || {
            if let Some(a) = w.upgrade() {
                notify::read_all(&a);
            }
        });
        let w = app.as_weak();
        app.on_notes_clear(move || {
            if let Some(a) = w.upgrade() {
                notify::clear(&a);
            }
        });
    }

    let chat_check = match arg("--chat-do") {
        Some(script) if arg("--snapshot").is_some() => Some(chat_do::run(&app, &script)),
        Some(_) => {
            eprintln!("--chat-do работает только вместе с --snapshot");
            std::process::exit(2);
        }
        None => None,
    };
    let result = if let Some(path) = arg("--snapshot") {
        let weak = app.as_weak();
        let at = arg("--at").and_then(|v| v.parse().ok()).unwrap_or(2600u64);
        slint::Timer::single_shot(Duration::from_millis(at), move || {
            if let Some(app) = weak.upgrade() {
                match app.window().take_snapshot() {
                    Ok(buf) => {
                        let img = image::RgbaImage::from_raw(
                            buf.width(),
                            buf.height(),
                            buf.as_bytes().to_vec(),
                        );
                        if let Some(img) = img
                            && let Err(e) = img.save(&path)
                        {
                            eprintln!("снимок не записан: {e}");
                        }
                    }
                    Err(e) => eprintln!("снимок не снят: {e}"),
                }
            }
            let _ = slint::quit_event_loop();
        });
        app.run()
    } else {
        #[cfg(target_os = "linux")]
        tray::start(&app);
        single::listen(app.as_weak());
        app.show().and_then(|_| slint::run_event_loop_until_quit())
    };
    if let Some(failures) = chat_check
        && let Err(error) = chat_do::finish(&app, &failures, arg("--chat-report"))
    {
        eprintln!("проверка разговора: {error}");
        std::process::exit(1);
    }
    if arg("--snapshot").is_none() {
        save_settings(
            app.global::<Theme>().get_pal(),
            app.get_calm(),
            app.get_gallery_blur(),
            app.get_voice_auto(),
        );
    }
    result
}
