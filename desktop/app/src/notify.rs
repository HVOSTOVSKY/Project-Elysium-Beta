
use std::sync::Mutex;

use crate::{AppWindow, NoteItem, model, s};

struct Note {
    at: String,
    title: String,
    body: String,
    page: i32,
}

static NOTES: Mutex<Vec<Note>> = Mutex::new(Vec::new());
static UNREAD: Mutex<usize> = Mutex::new(0);

fn publish(app: &AppWindow) {
    let notes = NOTES.lock().unwrap();
    app.set_notes(model(
        notes
            .iter()
            .rev()
            .map(|n| NoteItem {
                at: s(&n.at),
                title: s(&n.title),
                body: s(&n.body),
                page: n.page,
            })
            .collect(),
    ));
    let u = *UNREAD.lock().unwrap();
    app.set_notes_unread(u as i32);
    #[cfg(target_os = "linux")]
    crate::tray::set_unread(u);
    #[cfg(not(target_os = "linux"))]
    {
        use slint::{ComponentHandle, winit_030::WinitWindowAccessor};
        let title = if u > 0 { format!("({u}) Elysium") } else { "Elysium".into() };
        app.window().with_winit_window(|w| w.set_title(&title));
    }
}

fn seen(app: &AppWindow) -> bool {
    use slint::ComponentHandle;
    use slint::winit_030::WinitWindowAccessor;
    app.window().is_visible()
        && app
            .window()
            .with_winit_window(|w| w.has_focus())
            .unwrap_or(true)
}

pub fn push(app: &AppWindow, title: &str, body: &str, page: i32) {
    let on_page = app.get_page() == page
        || (page == STEAM_PAGE && app.get_page() == 2 && app.get_play_tab() == 3)
        || (page == PROTON_PAGE && app.get_page() == 2 && app.get_play_tab() == 6);
    let looking = seen(app) && (page < 0 || on_page);
    let text: String = body
        .lines()
        .filter(|l| !l.trim_start().starts_with("![") && !l.trim_start().starts_with("[📎"))
        .collect::<Vec<_>>()
        .join(" ");
    let short: String = text.chars().take(220).collect();
    {
        let mut v = NOTES.lock().unwrap();
        v.push(Note {
            at: crate::home::now_hhmm(),
            title: title.to_string(),
            body: short.clone(),
            page,
        });
        let n = v.len();
        if n > 50 {
            v.drain(0..n - 50);
        }
    }
    if !looking {
        *UNREAD.lock().unwrap() += 1;
    }
    publish(app);
    if !seen(app) {
        let _ = std::process::Command::new("notify-send")
            .args(["-a", "Элизиум", "-i", "elysium", "--", title, &short])
            .spawn();
    }
}

pub fn read_all(app: &AppWindow) {
    *UNREAD.lock().unwrap() = 0;
    publish(app);
}

pub fn clear(app: &AppWindow) {
    NOTES.lock().unwrap().clear();
    read_all(app);
}

pub const STEAM_PAGE: i32 = 40;
pub const PROTON_PAGE: i32 = 41;

pub struct SteamNotices {
    path: std::path::PathBuf,
    seen: Vec<String>,
    title: &'static str,
    page: i32,
}

impl SteamNotices {
    pub fn load(path: std::path::PathBuf) -> Self {
        Self::load_as(path, "GameSmith · Steam", STEAM_PAGE)
    }

    pub fn load_as(path: std::path::PathBuf, title: &'static str, page: i32) -> Self {
        let seen = std::fs::read(&path)
            .ok()
            .and_then(|bytes| serde_json::from_slice(&bytes).ok())
            .unwrap_or_default();
        Self {
            path,
            seen,
            title,
            page,
        }
    }

    fn pending<'a>(&mut self, entries: &'a [(i64, String, String)], now: i64) -> Vec<&'a str> {
        let mut fresh = Vec::new();
        for (created, id, title) in entries {
            if *created < now - 3 * 86400 || *created > now + 300 || self.seen.contains(id) {
                continue;
            }
            self.seen.push(id.clone());
            fresh.push(title.as_str());
        }
        if self.seen.len() > 512 {
            self.seen.drain(..self.seen.len() - 512);
        }
        fresh
    }

    pub fn apply(&mut self, app: &AppWindow, entries: &[(i64, String, String)]) {
        let fresh = self.pending(entries, chrono::Utc::now().timestamp());
        if let Some(first) = fresh.first() {
            let text = if fresh.len() == 1 {
                first.to_string()
            } else {
                let short: String = first.chars().take(148).collect();
                format!("{short} · ещё событий: {}", fresh.len() - 1)
            };
            push(app, self.title, &text, self.page);
            if let Ok(bytes) = serde_json::to_vec(&self.seen) {
                let _ = crate::atomic_file::write(&self.path, &bytes);
            }
        }
    }
}

#[cfg(test)]
mod steam_tests {
    use super::*;

    #[test]
    fn fresh_steam_events_are_grouped_and_deduplicated() {
        let mut tracker = SteamNotices::load_as(Default::default(), "t", STEAM_PAGE);
        let events = vec![
            (999_999, "1".into(), "discount".into()),
            (999_999, "2".into(), "code".into()),
            (1, "3".into(), "old notice".into()),
        ];
        assert_eq!(tracker.pending(&events, 1_000_000), ["discount", "code"]);
        assert!(tracker.pending(&events, 1_000_000).is_empty());
    }
}
