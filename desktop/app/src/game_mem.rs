
use crate::daemon::Client;
use crate::{AppWindow, Games, Mem, MemRow, MemShort};
use serde_json::{Value, json};
use slint::{ComponentHandle, Model, ModelRc, SharedString, VecModel};
use std::cell::RefCell;

const TYPES: [&str; 6] = ["", "i32", "i64", "f32", "f64", "smi32"];

thread_local! {
    static TICK: RefCell<Option<slint::Timer>> = const { RefCell::new(None) };
    static PROCS: RefCell<(Vec<i64>, i64)> = const { RefCell::new((Vec::new(), 0)) };
}

fn s(x: impl AsRef<str>) -> SharedString {
    SharedString::from(x.as_ref())
}

pub fn shown(v: &Value) -> String {
    match v.as_f64() {
        None => "—".to_string(),
        Some(f) if f.fract() == 0.0 && f.abs() < 1e15 => format!("{}", f as i64),
        Some(f) if f.abs() >= 1e15 || (f != 0.0 && f.abs() < 1e-4) => format!("{f:.3e}"),
        Some(f) => {
            let t = format!("{f:.4}");
            t.trim_end_matches('0').trim_end_matches('.').to_string()
        }
    }
}

pub fn show(app: &AppWindow, d: &Value) {
    let m = app.global::<Mem>();
    let offline = d["offline"].as_bool() == Some(true);
    m.set_offline(offline);
    m.set_locked(d["locked"].as_bool() == Some(true));
    let mut status = d["status"].as_str().unwrap_or("").to_string();
    if m.get_locked() && !offline {
        status = format!("Сетевая игра или античит: только поиск и чтение. {status}");
    }
    m.set_status(s(status));
    let job = &d["job"];
    if job.is_object() {
        let (done, total) = (
            job["done"].as_f64().unwrap_or(0.0),
            job["total"].as_f64().unwrap_or(0.0),
        );
        m.set_job(s(if total > 0.0 {
            format!(
                "{}… {:.0} из {:.0} МБ",
                job["title"].as_str().unwrap_or(""),
                done / 1048576.0,
                total / 1048576.0
            )
        } else {
            format!("{}…", job["title"].as_str().unwrap_or(""))
        }));
        m.set_job_frac(if total > 0.0 {
            (done / total) as f32
        } else {
            0.0
        });
    } else {
        m.set_job(s(""));
    }
    m.set_count(d["count"].as_i64().unwrap_or(0) as i32);
    m.set_type_label(s(d["type_label"].as_str().unwrap_or("")));
    let procs: Vec<&Value> = d["procs"]
        .as_array()
        .map(|a| a.iter().collect())
        .unwrap_or_default();
    let pid = d["pid"].as_i64().unwrap_or(0);
    let cur = procs
        .iter()
        .find(|p| p["pid"].as_i64() == Some(pid))
        .or(procs.first());
    m.set_proc(s(cur
        .map(|p| {
            format!(
                "{} · {} МБ",
                p["name"].as_str().unwrap_or(""),
                p["mb"].as_i64().unwrap_or(0)
            )
        })
        .unwrap_or_default()));
    m.set_many_procs(procs.len() > 1);
    PROCS.with(|p| {
        *p.borrow_mut() = (
            procs.iter().filter_map(|p| p["pid"].as_i64()).collect(),
            pid,
        )
    });
    let rows: Vec<MemRow> = d["results"]
        .as_array()
        .into_iter()
        .flatten()
        .map(|r| MemRow {
            addr: s(r["addr"].as_str().unwrap_or("")),
            value: s(shown(&r["value"])),
            frozen: r["frozen"].as_bool() == Some(true),
        })
        .collect();
    let old = m.get_rows();
    if old.row_count() == rows.len()
        && rows
            .iter()
            .enumerate()
            .all(|(i, r)| old.row_data(i).map(|o| o.addr == r.addr) == Some(true))
    {
        for (i, r) in rows.into_iter().enumerate() {
            if old.row_data(i).as_ref() != Some(&r) {
                old.set_row_data(i, r);
            }
        }
    } else {
        m.set_rows(ModelRc::new(VecModel::from(rows)));
    }
    let shorts: Vec<MemShort> = d["shortcuts"]
        .as_array()
        .into_iter()
        .flatten()
        .map(|k| MemShort {
            id: s(k["id"].as_str().unwrap_or("")),
            label: s(k["label"].as_str().unwrap_or("")),
            value: s(shown(&k["value"])),
        })
        .collect();
    m.set_shorts(ModelRc::new(VecModel::from(shorts)));
}

pub fn reset(app: &AppWindow) {
    let m = app.global::<Mem>();
    m.set_rows(ModelRc::default());
    m.set_shorts(ModelRc::default());
    m.set_count(0);
    m.set_job(s(""));
    m.set_status(s(""));
    m.set_put(s(""));
    m.set_label(s(""));
}

fn call(app: &AppWindow, client: &Client, op: &str, arg: Value, quiet: bool) {
    let m = app.global::<Mem>();
    if m.get_busy() {
        return;
    }
    m.set_busy(true);
    if !quiet {
        m.set_status(s("…"));
    }
    let key = app.global::<Games>().get_s_key().to_string();
    let body = json!({"action": "gamesmith_game", "op": format!("mem_{op}"), "root": key, "arg": arg.to_string()});
    let weak = app.as_weak();
    let c = client.clone();
    std::thread::spawn(move || {
        let got = c.post_slow("/api/control", body);
        let _ = weak.upgrade_in_event_loop(move |app| {
            let m = app.global::<Mem>();
            m.set_busy(false);
            if app.global::<Games>().get_s_key().as_str() != key {
                return;
            }
            match got {
                Ok(d) if d.get("error").is_none() => show(&app, &d),
                Ok(d) => m.set_status(s(format!(
                    "Не вышло: {}",
                    d["error"].as_str().unwrap_or("?")
                ))),
                Err(e) => m.set_status(s(format!("Демон не ответил: {e}"))),
            }
        });
    });
}

pub fn open(app: &AppWindow, client: &Client) {
    call(app, client, "state", json!({}), false);
    let weak = app.as_weak();
    let c = client.clone();
    let timer = slint::Timer::default();
    timer.start(
        slint::TimerMode::Repeated,
        std::time::Duration::from_millis(1500),
        move || {
            let Some(app) = weak.upgrade() else { return };
            let g = app.global::<Games>();
            if !g.get_open() || g.get_s_tab().as_str() != "mem" {
                TICK.with(|t| t.borrow_mut().take());
                return;
            }
            if !app.global::<Mem>().get_offline() {
                call(&app, &c, "state", json!({}), true);
            }
        },
    );
    TICK.with(|t| *t.borrow_mut() = Some(timer));
}

pub fn act(app: &AppWindow, client: &Client, action: &str, arg: &str) {
    let m = app.global::<Mem>();
    let put = m.get_put().trim().to_string();
    let kind = TYPES[m.get_kind().clamp(0, 5) as usize];
    let (op, body) = match action {
        "find" | "new" => {
            if arg.trim().is_empty() {
                m.set_status(s("Впиши число, которое видишь в игре."));
                return;
            }
            (action, json!({"value": arg.trim(), "type": kind}))
        }
        "compare" => ("compare", json!({"mode": arg})),
        "write" | "write_all" if put.is_empty() => {
            m.set_status(s("Впиши новое значение в поле над списком."));
            return;
        }
        "write" => ("write", json!({"addr": arg, "value": put})),
        "write_all" => ("write_all", json!({"value": put})),
        "freeze" => {
            let now = (0..m.get_rows().row_count())
                .filter_map(|i| m.get_rows().row_data(i))
                .find(|r| r.addr.as_str() == arg)
                .map(|r| r.value.to_string())
                .unwrap_or_default();
            (
                "freeze",
                json!({"addr": arg, "value": if put.is_empty() { now } else { put }}),
            )
        }
        "unfreeze" => ("unfreeze", json!({"addr": arg})),
        "remember" => ("remember", json!({"label": arg.trim()})),
        "shortcut" => {
            let (id, value) = arg.split_once('\n').unwrap_or((arg, ""));
            ("shortcut", json!({"id": id, "value": value.trim()}))
        }
        "pick" => {
            let next = PROCS.with(|p| {
                let (list, cur) = &*p.borrow();
                let i = list
                    .iter()
                    .position(|x| x == cur)
                    .map(|i| (i + 1) % list.len().max(1))
                    .unwrap_or(0);
                list.get(i).copied().unwrap_or(0)
            });
            ("pick", json!({"pid": next}))
        }
        "state" | "reset" | "cancel" => (action, json!({})),
        _ => return,
    };
    if op == "cancel" {
        m.set_busy(false);
    }
    call(app, client, op, body, false);
}

#[cfg(test)]
mod tests {
    use super::shown;
    use serde_json::json;

    #[test]
    fn numbers_look_like_in_game() {
        assert_eq!(shown(&json!(120)), "120");
        assert_eq!(shown(&json!(120.0)), "120");
        assert_eq!(shown(&json!(99.8)), "99.8");
        assert_eq!(shown(&json!(null)), "—");
        assert_eq!(shown(&json!(2.634_649_016_568_163e22)), "2.635e22");
        assert_eq!(shown(&json!(0.0)), "0");
    }
}
