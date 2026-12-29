
use std::sync::Mutex;

use ksni::blocking::{Handle, TrayMethods};
use ksni::menu::{MenuItem, StandardItem};

use crate::AppWindow;

pub struct ElyTray {
    weak: slint::Weak<AppWindow>,
    unread: usize,
}

static HANDLE: Mutex<Option<Handle<ElyTray>>> = Mutex::new(None);

fn icon() -> Vec<ksni::Icon> {
    let Ok(img) = image::load_from_memory(include_bytes!("../assets/icon-256.png")) else {
        return Vec::new();
    };
    [64u32, 32]
        .iter()
        .map(|&n| {
            let rgba = img
                .resize_exact(n, n, image::imageops::FilterType::Triangle)
                .to_rgba8();
            let mut data = Vec::with_capacity((n * n * 4) as usize);
            for p in rgba.pixels() {
                data.extend_from_slice(&[p[3], p[0], p[1], p[2]]);
            }
            ksni::Icon {
                width: n as i32,
                height: n as i32,
                data,
            }
        })
        .collect()
}

fn show(weak: &slint::Weak<AppWindow>, page: Option<i32>) {
    let _ = weak.upgrade_in_event_loop(move |app| {
        use slint::ComponentHandle;
        let _ = app.show();
        app.window().set_minimized(false);
        if let Some(p) = page {
            app.set_page(p);
        }
        crate::notify::read_all(&app);
    });
}

impl ksni::Tray for ElyTray {
    fn id(&self) -> String {
        "elysium-desktop".into()
    }
    fn title(&self) -> String {
        "Элизиум".into()
    }
    fn icon_pixmap(&self) -> Vec<ksni::Icon> {
        icon()
    }
    fn status(&self) -> ksni::Status {
        if self.unread > 0 {
            ksni::Status::NeedsAttention
        } else {
            ksni::Status::Active
        }
    }
    fn attention_icon_pixmap(&self) -> Vec<ksni::Icon> {
        icon()
    }
    fn tool_tip(&self) -> ksni::ToolTip {
        ksni::ToolTip {
            title: "Элизиум".into(),
            description: if self.unread > 0 {
                format!("непрочитанного: {}", self.unread)
            } else {
                "щелчок — открыть".into()
            },
            ..Default::default()
        }
    }
    fn activate(&mut self, _x: i32, _y: i32) {
        show(&self.weak, None);
    }
    fn menu(&self) -> Vec<MenuItem<Self>> {
        let item = |label: &str, page: Option<i32>| -> MenuItem<Self> {
            StandardItem {
                label: label.into(),
                activate: Box::new(move |t: &mut Self| show(&t.weak, page)),
                ..Default::default()
            }
            .into()
        };
        vec![
            item("Открыть Элизиум", None),
            item("Разговор", Some(1)),
            item("Игра", Some(2)),
            item("Музыка", Some(3)),
            MenuItem::Separator,
            StandardItem {
                label: "Выйти".into(),
                icon_name: "application-exit".into(),
                activate: Box::new(|t: &mut Self| {
                    let _ = t
                        .weak
                        .upgrade_in_event_loop(|app| crate::design::ui::quit(&app));
                }),
                ..Default::default()
            }
            .into(),
        ]
    }
}

pub fn start(app: &AppWindow) -> bool {
    use slint::ComponentHandle;
    match (ElyTray {
        weak: app.as_weak(),
        unread: 0,
    })
    .spawn()
    {
        Ok(h) => {
            *HANDLE.lock().unwrap() = Some(h);
            true
        }
        Err(e) => {
            eprintln!("трей: {e}");
            false
        }
    }
}

pub fn available() -> bool {
    HANDLE.lock().unwrap().is_some()
}

pub fn set_unread(n: usize) {
    if let Some(h) = HANDLE.lock().unwrap().as_ref() {
        h.update(|t| t.unread = n);
    }
}
