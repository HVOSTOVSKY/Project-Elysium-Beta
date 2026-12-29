// The desktop binds outgoing actions to the conversation currently on screen.

use crate::{AppWindow, attach, chat_jobs, daemon::Client, home, labels::t, model, s, toast};
use serde_json::{Value, json};
use slint::ComponentHandle;
use std::{cell::RefCell, collections::HashMap, path::PathBuf, time::Duration};

#[derive(Clone, Debug, Default, PartialEq, Eq)]
struct Cursor {
    revision: String,
    lane: String,
    mark: u64,
}

impl Cursor {
    fn read(data: &Value) -> Option<Self> {
        let revision = data["revision"].as_str()?.to_owned();
        let lane = data["lane"].as_str()?.to_owned();
        if revision.is_empty() || lane.is_empty() {
            return None;
        }
        Some(Self {
            revision,
            lane,
            mark: data["mark"].as_u64()?,
        })
    }

    fn observe_reply(&mut self, before: Option<u64>, after: Option<u64>) {
        if let Some(next) = after
            && before == Some(self.mark)
            && next > self.mark
        {
            self.mark = next;
        }
    }

    fn path(&self) -> String {
        format!(
            "/api/chat/snapshot?revision={}&mark={}",
            crate::daemon::enc(&self.revision),
            self.mark
        )
    }
}

#[derive(Default)]
struct View {
    cursor: Cursor,
    pending: bool,
    changing: bool,
    drafts: HashMap<String, (String, Vec<PathBuf>)>,
}

thread_local! {
    static VIEW: RefCell<View> = RefCell::default();
}

pub fn revision() -> Option<String> {
    VIEW.with_borrow(|v| {
        (!v.changing && !v.cursor.revision.is_empty()).then(|| v.cursor.revision.clone())
    })
}

pub fn observe_reply(before: Option<u64>, after: Option<u64>) {
    VIEW.with_borrow_mut(|v| v.cursor.observe_reply(before, after));
}

fn show(app: &AppWindow, data: &Value, cursor: Cursor) {
    let previous = VIEW.with_borrow(|v| v.cursor.lane.clone());
    if !previous.is_empty() && previous != cursor.lane {
        let draft = (app.get_chat_draft().to_string(), attach::park(app));
        let (text, files) = VIEW.with_borrow_mut(|v| {
            v.drafts.insert(previous, draft);
            v.drafts.remove(&cursor.lane).unwrap_or_default()
        });
        app.invoke_set_draft(s(text));
        attach::restore(app, files);
    }
    app.set_messages(model(home::history(data)));
    app.set_chat_unified(data["unified"].as_bool().unwrap_or(false));
    VIEW.with_borrow_mut(|v| v.cursor = cursor);
}

#[derive(Clone, Copy)]
enum Action {
    Poll,
    Toggle(bool),
    Reset,
}

fn refresh(app: &AppWindow, client: &Client, action: Action) {
    let changing = !matches!(action, Action::Poll);
    let idle = !chat_jobs::busy() && app.get_voice_state() == 0;
    let cursor = VIEW.with_borrow_mut(|v| {
        if !idle || v.pending || (changing && v.cursor.revision.is_empty()) {
            return None;
        }
        v.pending = true;
        v.changing = changing;
        Some(v.cursor.clone())
    });
    let Some(cursor) = cursor else {
        if changing {
            toast(app, t("chat_wait"), false);
        }
        return;
    };
    let ticket = chat_jobs::revision();
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let change = match action {
            Action::Poll => Ok(Value::Null),
            Action::Toggle(on) => client.post(
                "/api/chat/unified",
                json!({"on": on, "revision": cursor.revision}),
            ),
            Action::Reset => client.post("/api/chat/reset", json!({"revision": cursor.revision})),
        };
        let snapshot = client.get(&cursor.path());
        let _ = weak.upgrade_in_event_loop(move |app| {
            VIEW.with_borrow_mut(|v| {
                v.pending = false;
                v.changing = false;
            });
            if ticket != chat_jobs::revision() || chat_jobs::busy() || app.get_voice_state() != 0 {
                return;
            }
            if let Ok(data) = snapshot
                && let Some(next) = Cursor::read(&data)
                && data["unified"].is_boolean()
                && (data["messages"].is_array() || next == cursor)
            {
                if data["messages"].is_array() {
                    show(&app, &data, next);
                }
                if change.is_err() {
                    toast(&app, t("chat_changed"), true);
                } else if matches!(action, Action::Reset) {
                    toast(&app, t("chat_fresh"), false);
                } else if let Action::Toggle(wanted) = action
                    && app.get_chat_unified() != wanted
                {
                    toast(&app, t("chat_unavailable"), true);
                }
            } else if changing || cursor.revision.is_empty() {
                toast(&app, t("chat_unavailable"), true);
            }
        });
    });
}

pub fn wire(app: &AppWindow, client: Client) {
    let weak = app.as_weak();
    let toggle = client.clone();
    app.on_chat_toggle_unified(move || {
        if let Some(app) = weak.upgrade() {
            refresh(&app, &toggle, Action::Toggle(!app.get_chat_unified()));
        }
    });
    let weak = app.as_weak();
    let reset = client.clone();
    app.on_chat_reset(move || {
        if let Some(app) = weak.upgrade() {
            refresh(&app, &reset, Action::Reset);
        }
    });
    refresh(app, &client, Action::Poll);
    let weak = app.as_weak();
    let timer = slint::Timer::default();
    timer.start(
        slint::TimerMode::Repeated,
        Duration::from_secs(3),
        move || {
            if let Some(app) = weak.upgrade() {
                refresh(&app, &client, Action::Poll);
            }
        },
    );
    std::mem::forget(timer);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_contiguous_replies_can_skip_reload() {
        let mut cursor = Cursor {
            mark: 7,
            ..Cursor::default()
        };
        cursor.observe_reply(Some(8), Some(10));
        assert_eq!(cursor.mark, 7);
        cursor.observe_reply(Some(7), Some(9));
        assert_eq!(cursor.mark, 9);
        cursor.observe_reply(Some(7), Some(8));
        cursor.observe_reply(None, None);
        assert_eq!(cursor.mark, 9);
    }

    #[test]
    fn missing_or_empty_binding_is_not_sendable() {
        assert!(Cursor::read(&json!({"revision":"rev","mark":1})).is_none());
        assert!(Cursor::read(&json!({"revision":"","lane":"l","mark":1})).is_none());
        let cursor = Cursor::read(&json!({"revision":"rev","lane":"l","mark":0})).unwrap();
        assert_eq!(cursor.path(), "/api/chat/snapshot?revision=rev&mark=0");
    }
}
