use super::*;
use std::sync::{
    OnceLock,
    atomic::{AtomicU64, Ordering},
    mpsc,
};

static REVISION: AtomicU64 = AtomicU64::new(0);
static WRITER: OnceLock<mpsc::Sender<Job>> = OnceLock::new();

pub(super) fn revision() -> u64 {
    REVISION.load(Ordering::SeqCst)
}

struct Job {
    client: Client,
    body: Value,
    weak: slint::Weak<AppWindow>,
    revision: u64,
}

fn selection(st: &State) -> Value {
    let base = base_of(st);
    let family = |b: &str| b.split_whitespace().next().unwrap_or("").to_lowercase();
    let loras: Vec<Value> = st
        .on
        .iter()
        .filter_map(|name| {
            st.loras.iter().find(|l| {
                &l.name == name
                    && (base.is_empty() || l.base.is_empty() || family(&base) == family(&l.base))
            })
        })
        .map(|l| json!({"name": l.name, "weight": weight_of(st, l)}))
        .collect();
    json!({"model": st.model, "loras": loras})
}

pub(super) fn lora_spec(st: &State) -> String {
    if st.engine == "comfy" {
        return String::new();
    }
    selection(st)["loras"]
        .as_array()
        .into_iter()
        .flatten()
        .map(|r| {
            format!(
                "{}:{:.2}",
                r["name"].as_str().unwrap_or(""),
                r["weight"].as_f64().unwrap_or(0.0)
            )
        })
        .collect::<Vec<_>>()
        .join(",")
}

pub(super) fn restore(st: &mut State, data: &Value) {
    st.bundles = data.clone();
    let active = &data["active"];
    if let Some(name) = active["model"]
        .as_str()
        .filter(|n| st.models.iter().any(|m| m.name == *n))
    {
        st.model = name.to_string();
        st.on.clear();
        st.weights.clear();
        for row in active["loras"].as_array().into_iter().flatten() {
            if let Some(name) = row["name"].as_str()
                && let Some(l) = st.loras.iter().find(|l| l.name == name)
            {
                st.on.push(name.to_string());
                st.weights.insert(
                    name.to_string(),
                    clamp_weight(l.tool, row["weight"].as_f64().unwrap_or(0.75) as f32),
                );
            }
        }
    }
    st.bundle_name = data["active_name"].as_str().unwrap_or("").to_string();
}

pub(super) fn show(app: &AppWindow, st: &State) {
    let active_name = st.bundles["active_name"].as_str().unwrap_or("");
    app.set_im_bundle_title(s(if active_name.is_empty() {
        "Текущий выбор"
    } else {
        active_name
    }));
    app.set_im_bundle_name(s(&st.bundle_name));
    app.set_im_bundles(model(
        st.bundles["saved"]
            .as_array()
            .into_iter()
            .flatten()
            .filter_map(|b| {
                let name = b["name"].as_str()?;
                let count = b["selection"]["loras"].as_array().map_or(0, Vec::len);
                Some(crate::ImBundle {
                    name: s(name),
                    sub: s(format!("{count} LoRA")),
                    on: name == active_name,
                })
            })
            .collect(),
    ));
    let active = &st.bundles["active"];
    let missing_model = active["model"]
        .as_str()
        .is_some_and(|name| !st.models.iter().any(|m| m.name == name));
    let missing_lora = active["loras"].as_array().into_iter().flatten().any(|row| {
        row["name"]
            .as_str()
            .is_some_and(|name| !st.loras.iter().any(|l| l.name == name))
    });
    if missing_model || missing_lora {
        app.set_im_bundle_note(s("В сохранённом выборе есть отсутствующие файлы. Выбери доступную модель и LoRA и сохрани заново."));
    }
}

pub(super) fn remember(app: &AppWindow, client: &Client, st: &Rc<RefCell<State>>) {
    if st.borrow().engine == "comfy" || st.borrow().model.is_empty() {
        return;
    }
    let revision = REVISION.fetch_add(1, Ordering::SeqCst) + 1;
    let mut body = selection(&st.borrow());
    body["action"] = json!("bundle");
    body["op"] = json!("set");
    let job = Job {
        client: client.clone(),
        body,
        weak: app.as_weak(),
        revision,
    };
    app.set_im_bundle_note(s("Сохраняю выбор…"));
    slint::Timer::single_shot(Duration::from_millis(250), move || {
        if REVISION.load(Ordering::SeqCst) == revision {
            enqueue(job);
        }
    });
}

pub(super) fn submit(
    app: &AppWindow,
    client: &Client,
    st: &Rc<RefCell<State>>,
    op: &str,
    name: &str,
) {
    let revision = REVISION.fetch_add(1, Ordering::SeqCst) + 1;
    let b = st.borrow();
    let mut body = selection(&b);
    body["action"] = json!("bundle");
    body["op"] = json!(op);
    body["name"] = json!(if op == "save" { &b.bundle_name } else { name });
    app.set_im_bundle_note(s("Сохраняю выбор…"));
    enqueue(Job {
        client: client.clone(),
        body,
        weak: app.as_weak(),
        revision,
    });
}

fn enqueue(job: Job) {
    let writer = WRITER.get_or_init(|| {
        let (tx, rx) = mpsc::channel::<Job>();
        std::thread::spawn(move || {
            for job in rx {
                if job.body["op"] == "set" && job.revision != REVISION.load(Ordering::SeqCst) {
                    continue;
                }
                let activate = job.body["op"] == "activate";
                let save = job.body["op"] == "save";
                let got = job.client.post("/api/imagine", job.body).and_then(|d| {
                    if let Some(e) = d["error"].as_str() {
                        Err(e.to_string())
                    } else {
                        Ok(d)
                    }
                });
                let _ = job.weak.upgrade_in_event_loop(move |app| {
                    if REVISION.load(Ordering::SeqCst) != job.revision {
                        return;
                    }
                    match got {
                        Ok(d) => {
                            let Some(st) = STATE.with(|c| c.borrow().clone()) else {
                                return;
                            };
                            let mut b = st.borrow_mut();
                            if activate {
                                restore(&mut b, &d);
                                b.engine = "imagine".into();
                                app.set_im_engine(s("imagine"));
                                show_form(&app, &b);
                            } else {
                                b.bundles = d;
                                if save {
                                    b.bundle_name =
                                        b.bundles["active_name"].as_str().unwrap_or("").to_string();
                                }
                                show(&app, &b);
                            }
                            app.set_im_bundle_note(s(
                                "Выбор сохранён · применяется и в личном чате",
                            ));
                        }
                        Err(e) => app.set_im_bundle_note(s(format!("Выбор не сохранён: {e}"))),
                    }
                });
            }
        });
        tx
    });
    if let Err(e) = writer.send(job) {
        let _ = e.0.weak.upgrade_in_event_loop(|app| {
            app.set_im_bundle_note(s("Не удалось запустить сохранение. Перезапусти окно."))
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn exact_files_and_weights_survive_same_titles() {
        let mut st = State {
            models: vec![Entry {
                name: "m.st".into(),
                base: "MOSS Image".into(),
                ..Default::default()
            }],
            loras: ["a.st", "b.st"]
                .into_iter()
                .map(|n| Entry {
                    name: n.into(),
                    title: "Один заголовок".into(),
                    base: "MOSS Image".into(),
                    ..Default::default()
                })
                .collect(),
            ..Default::default()
        };
        let active = json!({"model":"m.st", "loras":[{"name":"b.st", "weight":0.65}]});
        restore(
            &mut st,
            &json!({"active":active, "active_name":"Портрет", "saved":[]}),
        );
        assert_eq!(selection(&st)["model"], "m.st");
        assert_eq!(selection(&st)["loras"][0]["name"], "b.st");
        assert!((selection(&st)["loras"][0]["weight"].as_f64().unwrap() - 0.65).abs() < 0.001);
        restore(&mut st, &json!({"active":{"model":"m.st","loras":[]}}));
        assert!(st.on.is_empty());
    }
}
