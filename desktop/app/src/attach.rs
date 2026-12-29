
use std::cell::RefCell;
use std::collections::{HashMap, HashSet, VecDeque};
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use slint::{ComponentHandle, Image, Rgba8Pixel, SharedPixelBuffer};

use crate::daemon::Client;
use crate::{AppWindow, Attach, home, model, s, voice};

const MAX_FILES: usize = 10;
const MAX_BYTES: u64 = 25 * 1024 * 1024; // Match the daemon's ATTACH_MAX.
const WAVE: usize = 44;
const IMAGE_EXT: [&str; 6] = ["png", "jpg", "jpeg", "webp", "gif", "bmp"];

type Preview = (Vec<u8>, u32, u32);

thread_local! {
    static PENDING: RefCell<Vec<PathBuf>> = const { RefCell::new(Vec::new()) };
    static PREVIEW: RefCell<HashMap<PathBuf, Image>> = RefCell::new(HashMap::new());
    static OWNED: RefCell<HashSet<PathBuf>> = RefCell::new(HashSet::new());
    static LEVELS: RefCell<VecDeque<f32>> = const { RefCell::new(VecDeque::new()) };
    static TICK: RefCell<Option<slint::Timer>> = const { RefCell::new(None) };
}

fn take_pending() -> Vec<PathBuf> {
    PENDING.with(|p| {
        let mut p = p.borrow_mut();
        let count = p.len().min(MAX_FILES);
        p.drain(..count).collect()
    })
}

fn restore_pending(files: Vec<PathBuf>) {
    PENDING.with(|p| {
        let mut p = p.borrow_mut();
        for file in files {
            if !p.contains(&file) {
                p.push(file);
            }
        }
    });
}

pub fn park(app: &AppWindow) -> Vec<PathBuf> {
    let files = PENDING.take();
    refresh(app);
    files
}

pub fn take(app: &AppWindow) -> Vec<PathBuf> {
    let files = take_pending();
    refresh(app);
    files
}

pub fn restore(app: &AppWindow, files: Vec<PathBuf>) {
    restore_pending(files);
    refresh(app);
}

pub fn sent(files: &[PathBuf]) {
    for file in files {
        if !OWNED.with(|owned| owned.borrow_mut().remove(file)) {
            continue;
        }
        PREVIEW.with(|preview| preview.borrow_mut().remove(file));
        if let Err(error) = std::fs::remove_file(file)
            && error.kind() != std::io::ErrorKind::NotFound
        {
            eprintln!(
                "временное вложение не удалено ({}): {error}",
                file.display()
            );
        }
    }
}

fn clipboard_dir() -> PathBuf {
    crate::profile::root().join("scratch").join("clipboard")
}

fn save_clipboard(dir: &Path, mime: &str, bytes: &[u8]) -> std::io::Result<PathBuf> {
    if bytes.len() as u64 > MAX_BYTES {
        return Err(std::io::Error::other("картинка больше 25 МБ"));
    }
    image::load_from_memory(bytes).map_err(std::io::Error::other)?;
    std::fs::create_dir_all(dir)?;
    let ext = match mime {
        "image/jpeg" => "jpg",
        "image/webp" => "webp",
        _ => "png",
    };
    let stamp = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_nanos();
    let path = dir.join(format!("{stamp}-{}.{ext}", std::process::id()));
    std::fs::write(&path, bytes)?;
    Ok(path)
}

pub fn caption(files: &[PathBuf]) -> String {
    files
        .iter()
        .map(|f| {
            format!(
                "📎 {}",
                f.file_name()
                    .map(|n| n.to_string_lossy())
                    .unwrap_or_default()
            )
        })
        .collect::<Vec<_>>()
        .join("\n")
}

fn size_text(bytes: u64) -> String {
    match bytes {
        b if b >= 1 << 20 => format!("{:.1} МБ", b as f64 / (1u64 << 20) as f64),
        b if b >= 1 << 10 => format!("{} КБ", b >> 10),
        b => format!("{b} Б"),
    }
}

fn is_image(path: &Path) -> bool {
    path.extension()
        .map(|e| IMAGE_EXT.contains(&e.to_string_lossy().to_lowercase().as_str()))
        .unwrap_or(false)
}

fn refresh(app: &AppWindow) {
    let rows = PENDING.with(|p| {
        p.borrow()
            .iter()
            .map(|f| {
                let img = PREVIEW.with(|m| m.borrow().get(f).cloned());
                let ext = f
                    .extension()
                    .map(|e| e.to_string_lossy().to_uppercase())
                    .unwrap_or_default();
                let size = std::fs::metadata(f).map(|m| m.len()).unwrap_or(0);
                Attach {
                    name: s(f
                        .file_name()
                        .map(|n| n.to_string_lossy())
                        .unwrap_or_default()),
                    meta: s(if ext.is_empty() {
                        size_text(size)
                    } else {
                        format!("{ext} · {}", size_text(size))
                    }),
                    has_img: img.is_some(),
                    img: img.unwrap_or_default(),
                }
            })
            .collect::<Vec<_>>()
    });
    app.set_attachments(model(rows));
    let weak = app.as_weak();
    slint::Timer::single_shot(Duration::from_millis(16), move || {
        if let Some(app) = weak.upgrade()
            && app.get_page() == 1
        {
            app.invoke_focus_chat();
        }
    });
}

fn preview(path: &PathBuf) -> Option<Preview> {
    if !is_image(path) {
        return None;
    }
    let img = image::open(path).ok()?;
    let small = img
        .resize_to_fill(132, 132, image::imageops::FilterType::Triangle)
        .to_rgba8();
    let (w, h) = small.dimensions();
    Some((small.into_raw(), w, h))
}

fn add(app: &AppWindow, picked: Vec<(PathBuf, Option<Preview>)>) {
    let mut refused = Vec::new();
    PENDING.with(|p| {
        let mut p = p.borrow_mut();
        for (path, prev) in picked {
            let name = path
                .file_name()
                .map(|n| n.to_string_lossy().to_string())
                .unwrap_or_default();
            let size = match std::fs::metadata(&path) {
                Ok(meta) => meta.len(),
                Err(_) => {
                    refused.push(format!("{name} — файл не читается"));
                    continue;
                }
            };
            if size > MAX_BYTES {
                refused.push(format!("{name} — больше 25 МБ"));
                continue;
            }
            if p.len() >= MAX_FILES {
                refused.push(format!("{name} — не больше {MAX_FILES} файлов за раз"));
                continue;
            }
            if p.contains(&path) {
                continue;
            }
            if let Some((raw, w, h)) = prev {
                let img = Image::from_rgba8(SharedPixelBuffer::<Rgba8Pixel>::clone_from_slice(
                    &raw, w, h,
                ));
                PREVIEW.with(|m| m.borrow_mut().insert(path.clone(), img));
            }
            p.push(path);
        }
    });
    refresh(app);
    if !refused.is_empty() {
        home::push_reply(
            app,
            format!("⚠ Не прикрепила:\n\n- {}", refused.join("\n- ")),
        );
    }
}

pub fn add_files(app: &AppWindow, files: Vec<PathBuf>) {
    let binding = crate::conversation::revision();
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let picked: Vec<(PathBuf, Option<Preview>)> = files
            .into_iter()
            .map(|file| {
                let prev = preview(&file);
                (file, prev)
            })
            .collect();
        let _ = weak.upgrade_in_event_loop(move |app| {
            if binding.is_some() && binding == crate::conversation::revision() {
                add(&app, picked);
            } else {
                crate::toast(&app, crate::labels::t("chat_changed"), true);
            }
        });
    });
}

fn paste(app: &AppWindow) {
    let binding = crate::conversation::revision();
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let got = crate::clipboard::rich::load(&[
            "image/png",
            "image/jpeg",
            "image/webp",
            "text/uri-list",
            "text/plain",
        ]);
        let _ = weak.upgrade_in_event_loop(move |app| match got {
            _ if binding.is_none() || binding != crate::conversation::revision() => {
                crate::toast(&app, crate::labels::t("chat_changed"), true);
            }
            Ok((mime, bytes)) if mime.starts_with("image/") => {
                match save_clipboard(&clipboard_dir(), &mime, &bytes) {
                    Ok(path) => {
                        OWNED.with(|owned| owned.borrow_mut().insert(path.clone()));
                        let prev = preview(&path);
                        add(&app, vec![(path, prev)]);
                    }
                    Err(error) => {
                        home::push_reply(&app, format!("⚠ Картинку не прикрепила: {error}"))
                    }
                }
            }
            Ok((mime, bytes)) if mime == "text/uri-list" => {
                let files = crate::clipboard::dnd::parse_uris(&String::from_utf8_lossy(&bytes));
                if files.is_empty() {
                    app.invoke_paste_text();
                } else {
                    add_files(&app, files);
                }
            }
            _ => app.invoke_paste_text(),
        });
    });
}

fn wave_tick(app: &AppWindow) {
    if voice::failed() {
        stop_tick();
        voice::cancel();
        app.set_voice_state(0);
        home::push_reply(app, "⚠ Микрофон отвалился посреди записи.".into());
        return;
    }
    let lvl = voice::level();
    let rows = LEVELS.with(|l| {
        let mut l = l.borrow_mut();
        l.push_back(lvl.sqrt());
        while l.len() > WAVE {
            l.pop_front();
        }
        l.iter().copied().collect::<Vec<f32>>()
    });
    app.set_voice_wave(model(rows));
    let secs = voice::seconds();
    app.set_voice_time(s(format!("{}:{:02}", secs as u32 / 60, secs as u32 % 60)));
    if secs >= voice::LIMIT_SECS {
        app.invoke_voice_send();
    }
}

fn stop_tick() {
    TICK.with(|t| {
        if let Some(t) = t.borrow_mut().take() {
            t.stop();
        }
    });
}

pub fn wire(app: &AppWindow, client: Client) {
    {
        let weak = app.as_weak();
        app.on_attach(move || {
            let binding = crate::conversation::revision();
            let weak = weak.clone();
            std::thread::spawn(move || {
                let Some(files) = rfd::FileDialog::new()
                    .set_title("Прикрепить к сообщению")
                    .add_filter("Всё", &["*"])
                    .add_filter("Картинки", &IMAGE_EXT)
                    .add_filter("Документы", &["pdf", "docx", "pptx", "xlsx", "txt", "md"])
                    .pick_files()
                else {
                    return;
                };
                let picked: Vec<(PathBuf, Option<Preview>)> = files
                    .into_iter()
                    .map(|f| {
                        let p = preview(&f);
                        (f, p)
                    })
                    .collect();
                let _ = weak.upgrade_in_event_loop(move |app| {
                    if binding.is_some() && binding == crate::conversation::revision() {
                        add(&app, picked);
                    } else {
                        crate::toast(&app, crate::labels::t("chat_changed"), true);
                    }
                });
            });
        });
    }
    {
        let weak = app.as_weak();
        app.on_paste(move || {
            if let Some(app) = weak.upgrade() {
                paste(&app);
            }
        });
    }
    {
        let weak = app.as_weak();
        app.on_unattach(move |i| {
            let Some(app) = weak.upgrade() else { return };
            PENDING.with(|p| {
                let mut p = p.borrow_mut();
                if (i as usize) < p.len() {
                    let gone = p.remove(i as usize);
                    PREVIEW.with(|m| m.borrow_mut().remove(&gone));
                    if OWNED.with(|owned| owned.borrow_mut().remove(&gone)) {
                        let _ = std::fs::remove_file(gone);
                    }
                }
            });
            refresh(&app);
        });
    }

    {
        let weak = app.as_weak();
        app.on_voice_start(move || {
            let Some(app) = weak.upgrade() else { return };
            if let Err(e) = voice::start() {
                home::push_reply(&app, format!("⚠ {e}"));
                return;
            }
            LEVELS.with(|l| l.borrow_mut().clear());
            app.set_voice_time(s("0:00"));
            app.set_voice_state(1);
            let w = weak.clone();
            let timer = slint::Timer::default();
            timer.start(
                slint::TimerMode::Repeated,
                Duration::from_millis(60),
                move || {
                    if let Some(app) = w.upgrade() {
                        wave_tick(&app);
                    }
                },
            );
            TICK.with(|t| *t.borrow_mut() = Some(timer));
        });
    }
    {
        let weak = app.as_weak();
        app.on_voice_cancel(move || {
            stop_tick();
            voice::cancel();
            if let Some(app) = weak.upgrade() {
                app.set_voice_state(0);
            }
        });
    }
    {
        let weak = app.as_weak();
        app.on_voice_send(move || {
            let Some(app) = weak.upgrade() else { return };
            if app.get_voice_state() != 1 {
                return;
            }
            stop_tick();
            app.set_voice_state(2);
            let weak = weak.clone();
            let client = client.clone();
            std::thread::spawn(move || {
                let heard = voice::finish().and_then(|wav| match wav {
                    Some(wav) => client.listen(&wav),
                    None => Ok(String::new()),
                });
                let _ = weak.upgrade_in_event_loop(move |app| {
                    app.set_voice_state(0);
                    match heard {
                        Ok(text) if !text.is_empty() => app.invoke_send(s(format!("🎙 {text}"))),
                        Ok(_) => home::push_reply(
                            &app,
                            "⚠ Не расслышала — запись пустая или слишком короткая.".into(),
                        ),
                        Err(e) => {
                            home::push_reply(&app, format!("⚠ Голосовое не расшифровалось: {e}"))
                        }
                    }
                });
            });
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn folder(name: &str) -> PathBuf {
        let dir =
            std::env::temp_dir().join(format!("elysium-attach-{name}-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn png() -> Vec<u8> {
        let mut out = std::io::Cursor::new(Vec::new());
        image::DynamicImage::ImageRgba8(image::RgbaImage::new(1, 1))
            .write_to(&mut out, image::ImageFormat::Png)
            .unwrap();
        out.into_inner()
    }

    #[test]
    fn clipboard_file_survives_retry_and_only_sent_copy_is_removed() {
        let dir = folder("retry");
        let user = dir.join("user.png");
        std::fs::write(&user, png()).unwrap();
        let pasted = save_clipboard(&dir, "image/png", &png()).unwrap();
        OWNED.with(|owned| owned.borrow_mut().insert(pasted.clone()));
        restore_pending(vec![pasted.clone()]);
        assert!(take_pending().contains(&pasted));
        assert!(pasted.exists(), "файл нужен повторной попытке после ошибки");
        restore_pending(vec![pasted.clone()]);
        assert!(pasted.exists());
        sent(&[user.clone(), pasted.clone()]);
        assert!(user.exists(), "файл пользователя удалять нельзя");
        assert!(!pasted.exists(), "свой временный файл удаляем после приёма");
        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn pending_batches_never_drop_files() {
        let dir = folder("batches");
        let paths: Vec<PathBuf> = (0..MAX_FILES + 2)
            .map(|n| dir.join(format!("{n}.png")))
            .collect();
        restore_pending(paths);
        assert_eq!(take_pending().len(), MAX_FILES);
        assert_eq!(PENDING.with(|p| p.borrow().len()), 2);
        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn clipboard_rejects_broken_image() {
        let dir = folder("broken");
        assert!(save_clipboard(&dir, "image/png", b"not an image").is_err());
        let _ = std::fs::remove_dir_all(dir);
    }
}
