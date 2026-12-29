
use std::cell::RefCell;
use std::collections::VecDeque;
use std::path::Path;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use serde_json::{Value, json};
use slint::{ComponentHandle, Model};

use crate::daemon::Client;
use crate::imagine::{self, load};
use crate::{AppWindow, Civ, CivCard, CivInst, CivRes, CivShot, CivVer, ImThumb, model, s};

#[derive(Default)]
struct St {
    cards: Vec<Value>,
    cursor: String,
    shots: Vec<Value>,
    f_cursor: String,
    page: Value,
    examples: Vec<Value>,
    shot: Value,
    shot_index: usize,
    shot_examples: bool,
    shot_res: Vec<Value>,
    inst: Vec<Value>,
    installing: Vec<i64>,
    shop_loaded: bool,
    feed_loaded: bool,
    epoch: [u64; 6],
    view: usize,
}

thread_local! {
    static ST: RefCell<St> = RefCell::new(St::default());
}

fn with<R>(f: impl FnOnce(&mut St) -> R) -> R {
    ST.with(|c| f(&mut c.borrow_mut()))
}

const SHOP: usize = 0;
const FEED: usize = 1;
const PAGE: usize = 2;
const INST: usize = 3;
const SHOT: usize = 4;
const VIEW: usize = 5;

fn bump(list: usize) -> u64 {
    with(|st| {
        st.epoch[list] += 1;
        st.epoch[list]
    })
}

fn current(list: usize, epoch: u64) -> bool {
    with(|st| st.epoch[list] == epoch)
}

pub fn wire(app: &AppWindow, client: Client) {
    let weak = app.as_weak();
    app.global::<Civ>().on_act(move |what, arg, num| {
        let Some(app) = weak.upgrade() else { return };
        act(&app, &client, what.as_str(), arg.as_str(), num);
    });
}

pub fn tab_opened(app: &AppWindow, client: &Client, tab: i32) {
    match tab {
        2 if !with(|st| st.feed_loaded) => load_feed(app, client, false),
        3 if !with(|st| st.shop_loaded) => load_shop(app, client, false),
        4 => load_inst(app, client),
        _ => {}
    }
}

fn act(app: &AppWindow, client: &Client, what: &str, arg: &str, num: f32) {
    let civ = app.global::<Civ>();
    let idx = num.max(0.0) as usize;
    match what {
        "shop-query" => civ.set_query(s(arg)),
        "shop-kind" | "shop-base" | "shop-period" | "shop-sort" => {
            match what {
                "shop-kind" => civ.set_kind(s(arg)),
                "shop-base" => civ.set_base(s(arg)),
                "shop-period" => civ.set_period(s(arg)),
                _ => civ.set_sort(s(arg)),
            }
            load_shop(app, client, false);
        }
        "shop-load" => load_shop(app, client, false),
        "shop-more" => load_shop(app, client, true),
        "install-card" => {
            if let Some(it) = with(|st| st.cards.get(idx).cloned()) {
                install(
                    app,
                    client,
                    it["version_id"].as_i64().unwrap_or(0),
                    it["name"].as_str().unwrap_or(""),
                );
            }
        }
        "model-open" => {
            if let Some(it) = with(|st| st.cards.get(idx).cloned()) {
                let img = civ
                    .get_cards()
                    .row_data(idx)
                    .filter(|r| r.has_img)
                    .map(|r| r.img);
                open_model(app, client, &it, img);
            }
        }
        "model-close" => {
            bump(PAGE);
            civ.set_page_open(false);
        }
        "model-link" => {
            open_link(with(|st| st.page["link"].as_str().unwrap_or("").to_string()).as_str())
        }
        "install-version" => {
            let v = with(|st| st.page["versions"].get(idx).cloned());
            if let Some(v) = v {
                let name = format!(
                    "{} · {}",
                    with(|st| st.page["name"].as_str().unwrap_or("").to_string()),
                    v["name"].as_str().unwrap_or("")
                );
                install(app, client, v["id"].as_i64().unwrap_or(0), &name);
            }
        }
        "feed-sort" | "feed-period" | "feed-nsfw" | "feed-base" | "feed-prompt" => {
            match what {
                "feed-sort" => civ.set_f_sort(s(arg)),
                "feed-period" => civ.set_f_period(s(arg)),
                "feed-nsfw" => civ.set_f_nsfw(s(arg)),
                "feed-base" => civ.set_f_base(s(arg)),
                _ => civ.set_f_prompt(!civ.get_f_prompt()),
            }
            load_feed(app, client, false);
        }
        "feed-load" => load_feed(app, client, false),
        "feed-more" => load_feed(app, client, true),
        "shot-step" => {
            let (examples, index) = with(|st| (st.shot_examples, st.shot_index));
            let Some(next) = index.checked_add_signed(num as isize) else {
                return;
            };
            act(
                app,
                client,
                "shot",
                if examples { "examples" } else { "feed" },
                next as f32,
            );
        }
        "shot" => {
            let (item, img) = if arg == "examples" {
                (
                    with(|st| st.examples.get(idx).cloned()),
                    civ.get_examples().row_data(idx),
                )
            } else {
                (
                    with(|st| st.shots.get(idx).cloned()),
                    civ.get_shots().row_data(idx),
                )
            };
            if let Some(item) = item {
                let length = with(|st| {
                    st.shot_index = idx;
                    st.shot_examples = arg == "examples";
                    if st.shot_examples {
                        st.examples.len()
                    } else {
                        st.shots.len()
                    }
                });
                civ.set_shot_index(idx as i32 + 1);
                civ.set_shot_count(length as i32);
                open_shot(app, client, item, img.filter(|r| r.has_img).map(|r| r.img));
            }
        }
        "shot-close" => {
            bump(SHOT);
            civ.set_shot_open(false);
        }
        "shot-link" => {
            open_link(with(|st| st.shot["link"].as_str().unwrap_or("").to_string()).as_str())
        }
        "shot-take" => {
            let prompt = with(|st| strip_tags(st.shot["prompt"].as_str().unwrap_or("")));
            if prompt.trim().is_empty() {
                return;
            }
            imagine::take_prompt(app, &prompt);
            close_sheets(app);
            app.set_im_status(s("Промпт перенесён. Негатив и настройки сохранены."));
        }
        "shot-settings" => {
            let it = with(|st| st.shot.clone());
            let num = |k: &str| match &it[k] {
                Value::Number(n) => n.to_string(),
                Value::String(t) => t.clone(),
                _ => String::new(),
            };
            imagine::take(
                app,
                &strip_tags(it["prompt"].as_str().unwrap_or("")),
                it["negative"].as_str().unwrap_or(""),
                &num("seed"),
                &num("steps"),
                size_of(it["size"].as_str().unwrap_or("")),
            );
            close_sheets(app);
            app.set_im_status(s("Промпт и параметры перенесены. Модель осталась прежней."));
        }
        "shot-eliza" => {
            let it = with(|st| st.shot.clone());
            close_sheets(app);
            imagine::rework_for_ours(
                app,
                client,
                it["prompt"].as_str().unwrap_or(""),
                it["negative"].as_str().unwrap_or(""),
            );
        }
        "shot-reference" => shot_reference(app, client),
        "shot-res" => {
            let r = with(|st| st.shot_res.get(idx).cloned());
            if let Some(r) = r.filter(|r| r["model_id"].as_i64().unwrap_or(0) > 0) {
                bump(SHOT);
                civ.set_shot_open(false);
                let it = json!({"name": r["name"], "model_id": r["model_id"], "type": r["kind"], "base": r["base"],
                                "link": format!("https://civitai.com/models/{}", r["model_id"])});
                open_model(app, client, &it, None);
            }
        }
        "inst-by" => {
            civ.set_inst_by(s(arg));
            load_inst(app, client);
        }
        "inst-load" => load_inst(app, client),
        "inst-cancel" => civ.set_confirm(s("")),
        "inst-remove" => {
            if civ.get_confirm().as_str() != arg {
                civ.set_confirm(s(arg));
            } else {
                civ.set_confirm(s(""));
                remove(app, client, arg);
            }
        }
        "inst-update" => {
            let it = with(|st| {
                st.inst
                    .iter()
                    .find(|x| x["path"].as_str() == Some(arg))
                    .cloned()
            });
            if let Some(it) = it {
                let vid = it["update"]["version_id"].as_i64().unwrap_or(0);
                install(app, client, vid, it["title"].as_str().unwrap_or(""));
            }
        }
        "view" => {
            with(|st| st.view = idx);
            civ.set_del_path(s(""));
            civ.set_view_open(true);
            show_view(app);
        }
        "view-step" => {
            let n = slint::Model::row_count(&app.get_im_gallery());
            if n > 0 {
                with(|st| st.view = (st.view as i64 + num as i64).rem_euclid(n as i64) as usize);
                civ.set_del_path(s(""));
                show_view(app);
            }
        }
        "view-close" => {
            bump(VIEW);
            civ.set_del_path(s(""));
            civ.set_view_open(false);
        }
        "view-delete" => {
            let path = view_path(app);
            gallery_delete(app, client, &path);
        }
        "gallery-delete" => gallery_delete(app, client, arg),
        _ => {}
    }
}

fn close_sheets(app: &AppWindow) {
    bump(SHOT);
    bump(PAGE);
    app.global::<Civ>().set_shot_open(false);
    app.global::<Civ>().set_page_open(false);
}

fn open_link(link: &str) {
    if link.starts_with("https://civitai.com/") || link.starts_with("https://civitai.red/") {
        let _ = std::process::Command::new("xdg-open").arg(link).spawn();
    }
}

fn strip_tags(prompt: &str) -> String {
    let mut out = String::new();
    let mut rest = prompt;
    while let Some(at) = rest.find('<') {
        let tail = &rest[at..];
        let tag = tail.starts_with("<lora:")
            || tail.starts_with("<lyco:")
            || tail.starts_with("<hypernet:");
        match (tag, tail.find('>')) {
            (true, Some(end)) => {
                out.push_str(&rest[..at]);
                rest = &tail[end + 1..];
            }
            _ => {
                out.push_str(&rest[..=at]);
                rest = &rest[at + 1..];
            }
        }
    }
    out.push_str(rest);
    out.split(',')
        .map(str::trim)
        .filter(|p| !p.is_empty())
        .collect::<Vec<_>>()
        .join(", ")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn strips_a1111_lora_tags() {
        assert_eq!(
            strip_tags("castle, <lora:RO_MageWiz:1>, <lora:LoRA:1>"),
            "castle"
        );
        assert_eq!(strip_tags("a <b> c"), "a <b> c");
        assert_eq!(size_of("832x1216"), Some((832, 1216)));
        assert_eq!(size_of("5120x6400"), None);
    }
}

fn size_of(text: &str) -> Option<(u32, u32)> {
    let (w, h) = text.split_once(['x', '×'])?;
    let fit = |t: &str| {
        t.trim()
            .parse::<u32>()
            .ok()
            .filter(|n| (256..=2048).contains(n))
            .map(|n| (n + 32) / 64 * 64)
    };
    Some((fit(w)?, fit(h)?))
}

fn count(n: &Value) -> String {
    let n = n.as_i64().unwrap_or(0);
    if n >= 1000 {
        format!("{:.1} тыс.", n as f64 / 1000.0).replace(".0 ", " ")
    } else {
        n.to_string()
    }
}

fn good(note: &str) -> bool {
    note.starts_with("под нашу")
        || note.starts_with("всё в одном")
        || note.starts_with("VAE и энкодер")
}

fn tool_badge(it: &Value) -> String {
    if !it["tool"].as_bool().unwrap_or(false) {
        return if it["nsfw"].as_bool().unwrap_or(false) {
            "18+".into()
        } else {
            String::new()
        };
    }
    let slider = it["tags"]
        .as_array()
        .is_some_and(|t| t.iter().any(|x| x.as_str() == Some("slider")))
        || it["name"]
            .as_str()
            .unwrap_or("")
            .to_lowercase()
            .contains("slider");
    (if slider {
        "слайдер"
    } else {
        "инструмент"
    })
    .into()
}

#[derive(Clone, Copy)]
enum Slot {
    Card(usize),
    Shot(usize),
    Example(usize),
    Inst(usize),
}

struct Job {
    slot: Slot,
    list: usize,
    epoch: u64,
    url: String,
    cover: Option<Value>,
}

fn fetch(app: &AppWindow, client: &Client, jobs: Vec<Job>) {
    if jobs.is_empty() {
        return;
    }
    let queue = Arc::new(Mutex::new(jobs.into_iter().collect::<VecDeque<_>>()));
    for _ in 0..4 {
        let (queue, client, weak) = (queue.clone(), client.clone(), app.as_weak());
        std::thread::spawn(move || {
            loop {
                let Some(job) = queue.lock().ok().and_then(|mut q| q.pop_front()) else {
                    return;
                };
                let mut url = job.url.clone();
                if let Some(body) = job.cover.clone() {
                    let Ok(got) = client.post("/api/imagine", body) else {
                        continue;
                    };
                    url = got["cover"].as_str().unwrap_or("").to_string();
                    let update = got["update"]["name"].as_str().unwrap_or("").to_string();
                    let upd = got["update"].clone();
                    let (slot, list, epoch) = (job.slot, job.list, job.epoch);
                    let _ = weak.upgrade_in_event_loop(move |app| {
                        if !current(list, epoch) || update.is_empty() {
                            return;
                        }
                        if let Slot::Inst(i) = slot {
                            with(|st| {
                                if let Some(x) = st.inst.get_mut(i) {
                                    x["update"] = upd
                                }
                            });
                            let m = app.global::<Civ>().get_inst();
                            if let Some(mut r) = m.row_data(i) {
                                r.update = s(update);
                                m.set_row_data(i, r);
                            }
                        }
                    });
                }
                if url.is_empty() {
                    continue;
                }
                let Ok(got) = client.post("/api/imagine", json!({"action": "thumb", "url": url}))
                else {
                    continue;
                };
                let Some(px) = got["path"].as_str().and_then(|p| load(p, 480, 480)) else {
                    continue;
                };
                let (slot, list, epoch) = (job.slot, job.list, job.epoch);
                let _ = weak.upgrade_in_event_loop(move |app| {
                    if !current(list, epoch) {
                        return;
                    }
                    let img = slint::Image::from_rgba8(px);
                    let civ = app.global::<Civ>();
                    match slot {
                        Slot::Card(i) => {
                            let m = civ.get_cards();
                            if let Some(mut r) = m.row_data(i) {
                                (r.img, r.has_img) = (img, true);
                                m.set_row_data(i, r);
                            }
                        }
                        Slot::Shot(i) | Slot::Example(i) => {
                            let m = if matches!(slot, Slot::Shot(_)) {
                                civ.get_shots()
                            } else {
                                civ.get_examples()
                            };
                            if let Some(mut r) = m.row_data(i) {
                                (r.img, r.has_img) = (img, true);
                                m.set_row_data(i, r);
                            }
                        }
                        Slot::Inst(i) => {
                            let m = civ.get_inst();
                            if let Some(mut r) = m.row_data(i) {
                                (r.img, r.has_img) = (img, true);
                                m.set_row_data(i, r);
                            }
                        }
                    }
                });
            }
        });
    }
}

fn rows_of<T: Clone + 'static>(m: slint::ModelRc<T>) -> Vec<T> {
    (0..m.row_count()).filter_map(|i| m.row_data(i)).collect()
}

fn card_of(it: &Value, installing: &[i64]) -> CivCard {
    let note = it["support"].as_str().unwrap_or("").to_string();
    let mut sub = format!(
        "{} · {} · {}",
        it["type"].as_str().unwrap_or(""),
        it["base"].as_str().unwrap_or(""),
        it["size"].as_str().unwrap_or("")
    );
    if it["downloads"].is_number() {
        sub.push_str(&format!(" · скачали {}", count(&it["downloads"])));
    }
    CivCard {
        img: slint::Image::default(),
        has_img: false,
        name: s(it["name"].as_str().unwrap_or("")),
        sub: s(sub),
        good: good(&note),
        note: s(note),
        badge: s(tool_badge(it)),
        have: it["have"].as_bool().unwrap_or(false),
        busy: installing.contains(&it["version_id"].as_i64().unwrap_or(0)),
    }
}

fn load_shop(app: &AppWindow, client: &Client, more: bool) {
    let civ = app.global::<Civ>();
    let epoch = if more {
        with(|st| st.epoch[SHOP])
    } else {
        bump(SHOP)
    };
    let cursor = if more {
        with(|st| st.cursor.clone())
    } else {
        String::new()
    };
    if !more {
        with(|st| st.cards.clear());
        civ.set_cards(model(Vec::new()));
    }
    with(|st| st.shop_loaded = true);
    civ.set_more(false);
    civ.set_note(s("Загружаю с Civitai…"));
    let body = json!({"action": "browse", "kind": civ.get_kind().as_str(), "base": civ.get_base().as_str(),
                      "period": civ.get_period().as_str(), "sort": civ.get_sort().as_str(),
                      "query": civ.get_query().as_str(), "cursor": cursor});
    let (weak, client) = (app.as_weak(), client.clone());
    std::thread::spawn(move || {
        let got = client.post_slow("/api/imagine", body);
        let _ = weak.upgrade_in_event_loop(move |app| {
            if !current(SHOP, epoch) {
                return;
            }
            let civ = app.global::<Civ>();
            let d = match got {
                Ok(d) if d.get("error").is_none() => d,
                Ok(d) => {
                    with(|st| st.shop_loaded = false);
                    return civ.set_note(s(d["error"].as_str().unwrap_or("не вышло")));
                }
                Err(e) => {
                    with(|st| st.shop_loaded = false);
                    return civ.set_note(s(format!("Демон не ответил: {e}")));
                }
            };
            let items = d["items"].as_array().cloned().unwrap_or_default();
            let start = with(|st| st.cards.len());
            let installing = with(|st| st.installing.clone());
            let mut rows = rows_of(civ.get_cards());
            rows.extend(items.iter().map(|it| card_of(it, &installing)));
            let jobs: Vec<Job> = items
                .iter()
                .enumerate()
                .filter_map(|(i, it)| {
                    let url = it["preview"]
                        .as_str()
                        .filter(|u| !u.is_empty())?
                        .to_string();
                    Some(Job {
                        slot: Slot::Card(start + i),
                        list: SHOP,
                        epoch,
                        url,
                        cover: None,
                    })
                })
                .collect();
            let cursor = d["cursor"].as_str().unwrap_or("").to_string();
            civ.set_more(!cursor.is_empty());
            with(|st| {
                st.cards.extend(items);
                st.cursor = cursor;
            });
            civ.set_note(s(if rows.is_empty() {
                "Ничего не нашлось — смени фильтры или период.".to_string()
            } else {
                format!(
                    "Показано: {}. Нажми карточку — описание, версии и примеры прямо здесь.",
                    rows.len()
                )
            }));
            civ.set_cards(model(rows));
            fetch(&app, &client, jobs);
        });
    });
}

pub fn open_local_model(
    app: &AppWindow,
    client: &Client,
    model_id: i64,
    title: &str,
    base: &str,
    version: &str,
) {
    if model_id <= 0 {
        app.set_im_status(s("У этой LoRA нет карточки CivitAI с примерами."));
        return;
    }
    let it = json!({"name": title, "type": "LoRA", "base": base,
                    "model_id": model_id, "version": version,
                    "link": format!("https://civitai.com/models/{model_id}")});
    open_model(app, client, &it, None);
}

fn open_model(app: &AppWindow, client: &Client, it: &Value, img: Option<slint::Image>) {
    let civ = app.global::<Civ>();
    let epoch = bump(PAGE);
    with(|st| {
        st.page = json!({"name": it["name"], "link": it["link"], "versions": []});
        st.examples.clear();
    });
    civ.set_page_name(s(it["name"].as_str().unwrap_or("")));
    civ.set_page_sub(s(format!(
        "{} · {}",
        it["type"].as_str().unwrap_or(""),
        it["base"].as_str().unwrap_or("")
    )));
    civ.set_page_tags(s(""));
    civ.set_page_about(s(""));
    civ.set_page_note(s("Загружаю страницу с Civitai…"));
    civ.set_page_has_img(img.is_some());
    if let Some(img) = img {
        civ.set_page_img(img);
    }
    civ.set_versions(model(Vec::new()));
    civ.set_examples(model(Vec::new()));
    civ.set_page_open(true);
    let body = json!({"action": "model", "model_id": it["model_id"], "version": it["version"]});
    let (weak, client) = (app.as_weak(), client.clone());
    std::thread::spawn(move || {
        let got = client.post_slow("/api/imagine", body);
        let _ = weak.upgrade_in_event_loop(move |app| {
            if !current(PAGE, epoch) {
                return;
            }
            let civ = app.global::<Civ>();
            let d = match got {
                Ok(d) if d.get("error").is_none() => d,
                Ok(d) => return civ.set_page_note(s(d["error"].as_str().unwrap_or("не вышло"))),
                Err(e) => return civ.set_page_note(s(format!("Демон не ответил: {e}"))),
            };
            civ.set_page_sub(s(format!(
                "{} · автор {} · скачали {} · лайков {}",
                d["type"].as_str().unwrap_or(""),
                d["creator"].as_str().unwrap_or("?"),
                count(&d["downloads"]),
                count(&d["rating"])
            )));
            civ.set_page_tags(s(d["tags"].as_array().map(|t| t.iter().filter_map(|x| x.as_str()).collect::<Vec<_>>().join(" · ")).unwrap_or_default()));
            civ.set_page_about(s(d["about"].as_str().unwrap_or("")));
            civ.set_page_note(s(if let Some(note) = d["examples_note"].as_str().filter(|n| !n.is_empty()) {
                note
            } else if d["tool"].as_bool().unwrap_or(false) {
                "Слайдер/инструмент: в «Рисовать» встанет отдельной ручкой −2…+2, без триггера и в стопку стилей не считается."
            } else {
                ""
            }));
            let examples = d["examples"].as_array().cloned().unwrap_or_default();
            let jobs: Vec<Job> = examples
                .iter()
                .enumerate()
                .filter_map(|(i, x)| Some(Job { slot: Slot::Example(i), list: PAGE, epoch, url: x["thumb"].as_str()?.to_string(), cover: None }))
                .collect();
            civ.set_examples(model(examples.iter().map(shot_of).collect()));
            if !civ.get_page_has_img()
                && let Some(first) = examples.first().and_then(|x| x["thumb"].as_str()) {
                    page_cover(&app, &client, first.to_string(), epoch);
                }
            with(|st| {
                st.page = d;
                st.examples = examples;
            });
            show_versions(&app);
            fetch(&app, &client, jobs);
        });
    });
}

fn page_cover(app: &AppWindow, client: &Client, url: String, epoch: u64) {
    let (weak, client) = (app.as_weak(), client.clone());
    std::thread::spawn(move || {
        let Ok(got) = client.post("/api/imagine", json!({"action": "thumb", "url": url})) else {
            return;
        };
        let Some(px) = got["path"].as_str().and_then(|p| load(p, 400, 400)) else {
            return;
        };
        let _ = weak.upgrade_in_event_loop(move |app| {
            if current(PAGE, epoch) {
                app.global::<Civ>()
                    .set_page_img(slint::Image::from_rgba8(px));
                app.global::<Civ>().set_page_has_img(true);
            }
        });
    });
}

fn show_versions(app: &AppWindow) {
    let (versions, installing) = with(|st| {
        (
            st.page["versions"].as_array().cloned().unwrap_or_default(),
            st.installing.clone(),
        )
    });
    app.global::<Civ>().set_versions(model(
        versions
            .iter()
            .map(|v| {
                let note = v["support"].as_str().unwrap_or("").to_string();
                CivVer {
                    name: s(v["name"].as_str().unwrap_or("")),
                    sub: s(format!(
                        "{} · {} · {} · {}",
                        v["base"].as_str().unwrap_or(""),
                        v["published"].as_str().unwrap_or(""),
                        v["size"].as_str().unwrap_or(""),
                        v["file"].as_str().unwrap_or("")
                    )),
                    good: good(&note),
                    note: s(note),
                    triggers: s(v["triggers"].as_str().unwrap_or("")),
                    have: v["have"].as_bool().unwrap_or(false),
                    busy: installing.contains(&v["id"].as_i64().unwrap_or(0)),
                }
            })
            .collect(),
    ));
}

fn shot_of(x: &Value) -> CivShot {
    let model_name = x["model"]
        .as_str()
        .filter(|m| !m.is_empty())
        .or(x["base"].as_str())
        .unwrap_or("");
    CivShot {
        img: slint::Image::default(),
        has_img: false,
        title: s(if model_name.is_empty() {
            "модель не указана"
        } else {
            model_name
        }),
        sub: s(format!(
            "{} · {}",
            x["author"].as_str().unwrap_or(""),
            x["size"].as_str().unwrap_or("")
        )),
        adult: x["nsfw"].as_bool().unwrap_or(false),
    }
}

fn load_feed(app: &AppWindow, client: &Client, more: bool) {
    let civ = app.global::<Civ>();
    let epoch = if more {
        with(|st| st.epoch[FEED])
    } else {
        bump(FEED)
    };
    let cursor = if more {
        with(|st| st.f_cursor.clone())
    } else {
        String::new()
    };
    if !more {
        with(|st| st.shots.clear());
        civ.set_shots(model(Vec::new()));
    }
    with(|st| st.feed_loaded = true);
    civ.set_f_more(false);
    civ.set_f_note(s("Загружаю ленту Civitai…"));
    let body = json!({"action": "feed", "sort": civ.get_f_sort().as_str(), "period": civ.get_f_period().as_str(),
                      "nsfw": civ.get_f_nsfw().as_str(), "base": civ.get_f_base().as_str(),
                      "with_prompt": civ.get_f_prompt(), "cursor": cursor});
    let (weak, client) = (app.as_weak(), client.clone());
    std::thread::spawn(move || {
        let got = client.post_slow("/api/imagine", body);
        let _ = weak.upgrade_in_event_loop(move |app| {
            if !current(FEED, epoch) {
                return;
            }
            let civ = app.global::<Civ>();
            let d = match got {
                Ok(d) if d.get("error").is_none() => d,
                Ok(d) => {
                    with(|st| st.feed_loaded = false);
                    return civ.set_f_note(s(d["error"].as_str().unwrap_or("не вышло")));
                }
                Err(e) => {
                    with(|st| st.feed_loaded = false);
                    return civ.set_f_note(s(format!("Демон не ответил: {e}")));
                }
            };
            let items = d["items"].as_array().cloned().unwrap_or_default();
            let start = with(|st| st.shots.len());
            let mut rows = rows_of(civ.get_shots());
            rows.extend(items.iter().map(shot_of));
            let jobs: Vec<Job> = items
                .iter()
                .enumerate()
                .filter_map(|(i, x)| {
                    Some(Job {
                        slot: Slot::Shot(start + i),
                        list: FEED,
                        epoch,
                        url: x["thumb"].as_str()?.to_string(),
                        cover: None,
                    })
                })
                .collect();
            let cursor = d["cursor"].as_str().unwrap_or("").to_string();
            civ.set_f_more(!cursor.is_empty());
            with(|st| {
                st.shots.extend(items);
                st.f_cursor = cursor;
            });
            civ.set_f_note(s(if rows.is_empty() {
                "Пусто под эти фильтры — расширь период или сними «только с промптом».".to_string()
            } else {
                format!(
                    "Картинок: {}. Нажми — промпт, числа и что с ней сделать.",
                    rows.len()
                )
            }));
            civ.set_shots(model(rows));
            fetch(&app, &client, jobs);
        });
    });
}

fn open_shot(app: &AppWindow, client: &Client, it: Value, img: Option<slint::Image>) {
    let civ = app.global::<Civ>();
    let epoch = bump(SHOT);
    let num = |k: &str| match &it[k] {
        Value::Null => "—".to_string(),
        Value::String(t) if t.is_empty() => "—".to_string(),
        Value::String(t) => t.clone(),
        v => v.to_string(),
    };
    let prompt = it["prompt"].as_str().unwrap_or("");
    civ.set_shot_prompt(!strip_tags(prompt).trim().is_empty());
    civ.set_shot_title(s(it["model"]
        .as_str()
        .filter(|m| !m.is_empty())
        .or(it["base"].as_str())
        .unwrap_or("Civitai")));
    civ.set_shot_text(s(format!(
        "Промпт:\n{}\n\nНегатив:\n{}\n\nМодель: {} · {}\nШаги {} · CFG {} · {} · seed {} · {}\nАвтор: {}",
        if prompt.is_empty() { "—" } else { prompt },
        it["negative"].as_str().filter(|t| !t.is_empty()).unwrap_or("—"),
        num("model"),
        num("base"),
        num("steps"),
        num("cfg"),
        num("sampler"),
        num("seed"),
        num("size"),
        num("author"),
    )));
    civ.set_shot_note(s(if prompt.is_empty() {
        "Автор не оставил промпта — эту картинку можно взять только образцом."
    } else {
        ""
    }));
    civ.set_shot_has_img(img.is_some());
    if let Some(img) = img {
        civ.set_shot_img(img);
    }
    let full = it["full"].as_str().unwrap_or("").to_string();
    let raw = it["resources"].as_array().cloned().unwrap_or_default();
    civ.set_shot_res(model(
        raw.iter()
            .map(|r| CivRes {
                name: s(r["name"]
                    .as_str()
                    .filter(|n| !n.is_empty())
                    .unwrap_or("узнаю у Civitai…")),
                sub: s(r["kind"].as_str().unwrap_or("")),
                have: false,
                open: false,
            })
            .collect(),
    ));
    with(|st| {
        st.shot = it;
        st.shot_res.clear();
    });
    if !raw.is_empty() {
        let (weak, client) = (app.as_weak(), client.clone());
        std::thread::spawn(move || {
            let got =
                client.post_slow("/api/imagine", json!({"action": "resources", "items": raw}));
            let _ = weak.upgrade_in_event_loop(move |app| {
                if !current(SHOT, epoch) {
                    return;
                }
                let rows = match got {
                    Ok(d) => d["items"].as_array().cloned().unwrap_or_default(),
                    Err(_) => return,
                };
                app.global::<Civ>().set_shot_res(model(
                    rows.iter()
                        .map(|r| {
                            let weight = r["weight"]
                                .as_f64()
                                .map(|w| format!(" · {}", (w * 100.0).round() / 100.0))
                                .unwrap_or_default();
                            let have = r["have"].as_bool().unwrap_or(false);
                            CivRes {
                                name: s(format!(
                                    "{}{}",
                                    r["name"].as_str().unwrap_or("?"),
                                    r["version"]
                                        .as_str()
                                        .filter(|v| !v.is_empty())
                                        .map(|v| format!(" · {v}"))
                                        .unwrap_or_default()
                                )),
                                sub: s(if have {
                                    format!("есть у нас{weight}")
                                } else {
                                    format!("{}{weight}", r["kind"].as_str().unwrap_or(""))
                                }),
                                have,
                                open: r["model_id"].as_i64().unwrap_or(0) > 0,
                            }
                        })
                        .collect(),
                ));
                with(|st| st.shot_res = rows);
            });
        });
    }
    civ.set_shot_open(true);
    let (weak, client) = (app.as_weak(), client.clone());
    std::thread::spawn(move || {
        let Ok(got) = client.post("/api/imagine", json!({"action": "thumb", "url": full})) else {
            return;
        };
        let Some(px) = got["path"].as_str().and_then(|p| load(p, 1400, 1400)) else {
            return;
        };
        let _ = weak.upgrade_in_event_loop(move |app| {
            if current(SHOT, epoch) {
                app.global::<Civ>()
                    .set_shot_img(slint::Image::from_rgba8(px));
                app.global::<Civ>().set_shot_has_img(true);
            }
        });
    });
}

fn shot_reference(app: &AppWindow, client: &Client) {
    let (full, id) = with(|st| {
        (
            st.shot["full"].as_str().unwrap_or("").to_string(),
            st.shot["id"].to_string(),
        )
    });
    app.global::<Civ>()
        .set_shot_note(s("Качаю картинку образцом…"));
    let (weak, client) = (app.as_weak(), client.clone());
    std::thread::spawn(move || {
        let made = client
            .post("/api/imagine", json!({"action": "thumb", "url": full}))
            .map_err(|e| e.to_string())
            .and_then(|got| {
                let src = got["path"]
                    .as_str()
                    .ok_or("картинка не скачалась")?
                    .to_string();
                let img = image::ImageReader::open(&src)
                    .map_err(|e| e.to_string())?
                    .with_guessed_format()
                    .map_err(|e| e.to_string())?
                    .decode()
                    .map_err(|e| e.to_string())?;
                let dest = Path::new(&src).with_file_name(format!("civitai-{id}.png"));
                img.save(&dest).map_err(|e| e.to_string())?;
                Ok(dest.to_string_lossy().to_string())
            });
        let _ = weak.upgrade_in_event_loop(move |app| match made {
            Ok(path) => {
                close_sheets(&app);
                imagine::use_reference(&app, &path);
                app.set_im_status(s("Картинка с Civitai — образцом (манера). Поменяй «удержать», если нужна поза или персонаж."));
            }
            Err(e) => app.global::<Civ>().set_shot_note(s(format!("Образцом не вышло: {e}"))),
        });
    });
}

fn say(app: &AppWindow, text: &str) {
    let civ = app.global::<Civ>();
    civ.set_note(s(text));
    civ.set_inst_note(s(text));
    if civ.get_page_open() {
        civ.set_page_note(s(text));
    }
}

fn refresh_busy(app: &AppWindow) {
    let civ = app.global::<Civ>();
    let (cards, installing) = with(|st| (st.cards.clone(), st.installing.clone()));
    let m = civ.get_cards();
    for (i, it) in cards.iter().enumerate() {
        if let Some(mut r) = m.row_data(i) {
            r.busy = installing.contains(&it["version_id"].as_i64().unwrap_or(0));
            r.have = it["have"].as_bool().unwrap_or(false);
            m.set_row_data(i, r);
        }
    }
    show_versions(app);
    let inst = with(|st| st.inst.clone());
    let m = civ.get_inst();
    for (i, it) in inst.iter().enumerate() {
        if let Some(mut r) = m.row_data(i) {
            r.busy = installing.contains(&it["update"]["version_id"].as_i64().unwrap_or(-1));
            m.set_row_data(i, r);
        }
    }
}

fn install(app: &AppWindow, client: &Client, vid: i64, name: &str) {
    if vid == 0 {
        return say(app, "У этой записи нет версии на Civitai — ставить нечего.");
    }
    with(|st| st.installing.push(vid));
    refresh_busy(app);
    say(app, &format!("Ставлю «{name}»…"));
    let (weak, client) = (app.as_weak(), client.clone());
    std::thread::spawn(move || {
        let got = client.post(
            "/api/imagine",
            json!({"action": "civitai_install", "version_id": vid}),
        );
        let first = match &got {
            Ok(d) => d["text"]
                .as_str()
                .or(d["error"].as_str())
                .unwrap_or("")
                .to_string(),
            Err(e) => e.clone(),
        };
        if !first.starts_with("Качаю") {
            let _ = weak.upgrade_in_event_loop(move |app| done(&app, &client, vid, &first));
            return;
        }
        let _ = weak.upgrade_in_event_loop({
            let first = first.clone();
            move |app| say(&app, &first)
        });
        for _ in 0..1200 {
            std::thread::sleep(Duration::from_secs(3));
            let Ok(d) = client.post("/api/imagine", json!({"action": "civitai_install"})) else {
                continue;
            };
            let line = d["jobs"][vid.to_string()]
                .as_str()
                .unwrap_or("")
                .to_string();
            let over = line.starts_with("готово") || line.starts_with("не вышло");
            let client = client.clone();
            let _ = weak.upgrade_in_event_loop(move |app| {
                if over {
                    done(&app, &client, vid, &line)
                } else {
                    say(&app, &line)
                }
            });
            if over {
                return;
            }
        }
    });
}

fn done(app: &AppWindow, client: &Client, vid: i64, line: &str) {
    say(app, line);
    let ok = line.starts_with("готово") || line.contains("уже есть");
    with(|st| {
        st.installing.retain(|v| *v != vid);
        if ok {
            for it in st
                .cards
                .iter_mut()
                .filter(|it| it["version_id"].as_i64() == Some(vid))
            {
                it["have"] = json!(true);
            }
            if let Some(list) = st.page["versions"].as_array_mut() {
                for v in list.iter_mut().filter(|v| v["id"].as_i64() == Some(vid)) {
                    v["have"] = json!(true);
                }
            }
        }
    });
    refresh_busy(app);
    if ok {
        imagine::catalog_changed(app, client);
        if app.get_im_tab() == 4 {
            load_inst(app, client);
        }
    }
}

fn load_inst(app: &AppWindow, client: &Client) {
    let civ = app.global::<Civ>();
    let epoch = bump(INST);
    civ.set_confirm(s(""));
    civ.set_inst_note(s("Читаю реестр…"));
    let by = civ.get_inst_by().to_string();
    let (weak, client) = (app.as_weak(), client.clone());
    std::thread::spawn(move || {
        let got = client.post("/api/imagine", json!({"action": "installed"}));
        let _ = weak.upgrade_in_event_loop(move |app| {
            if !current(INST, epoch) {
                return;
            }
            let civ = app.global::<Civ>();
            let d = match got {
                Ok(d) if d.get("error").is_none() => d,
                Ok(d) => return civ.set_inst_note(s(d["error"].as_str().unwrap_or("не вышло"))),
                Err(e) => return civ.set_inst_note(s(format!("Демон не ответил: {e}"))),
            };
            let all = d["items"].as_array().cloned().unwrap_or_default();
            let items: Vec<Value> = all
                .into_iter()
                .filter(|x| match by.as_str() {
                    "" => true,
                    "tool" => x["tool"].as_bool().unwrap_or(false),
                    k => x["kind"].as_str() == Some(k) && !(k == "LoRA" && x["tool"].as_bool().unwrap_or(false)),
                })
                .collect();
            let gb: f64 = items.iter().map(|x| x["size_gb"].as_f64().unwrap_or(0.0)).sum();
            civ.set_inst_note(s(format!("{} шт. · {:.1} ГБ на диске · обновления сверяются с Civitai раз в сутки", items.len(), gb)));
            let jobs: Vec<Job> = items
                .iter()
                .enumerate()
                .filter(|(_, x)| x["model_id"].as_i64().unwrap_or(0) > 0)
                .map(|(i, x)| Job {
                    slot: Slot::Inst(i),
                    list: INST,
                    epoch,
                    url: String::new(),
                    cover: Some(json!({"action": "cover", "model_id": x["model_id"], "version": x["version"], "base": x["base"]})),
                })
                .collect();
            civ.set_inst(model(
                items
                    .iter()
                    .map(|x| {
                        let version = x["version"].as_str().filter(|v| !v.is_empty()).map(|v| format!(" · версия {v}")).unwrap_or_default();
                        let civitai = if x["model_id"].as_i64().unwrap_or(0) > 0 { "" } else { " · не с Civitai" };
                        CivInst {
                            img: slint::Image::default(),
                            has_img: false,
                            title: s(x["title"].as_str().unwrap_or("")),
                            sub: s(format!(
                                "{} · {} · {} ГБ{}{}",
                                x["kind"].as_str().unwrap_or(""),
                                x["base"].as_str().unwrap_or("?"),
                                x["size_gb"],
                                version,
                                civitai
                            )),
                            path: s(x["path"].as_str().unwrap_or("")),
                            badge: s(if x["tool"].as_bool().unwrap_or(false) { "слайдер / инструмент" } else if x["nsfw"].as_bool().unwrap_or(false) { "18+" } else { "" }),
                            update: s(""),
                            busy: false,
                        }
                    })
                    .collect(),
            ));
            with(|st| st.inst = items);
            fetch(&app, &client, jobs);
        });
    });
}

fn remove(app: &AppWindow, client: &Client, path: &str) {
    let civ = app.global::<Civ>();
    civ.set_inst_note(s("Убираю в корзину…"));
    let (weak, client, path) = (app.as_weak(), client.clone(), path.to_string());
    std::thread::spawn(move || {
        let got = client.post("/api/imagine", json!({"action": "remove", "path": path}));
        let _ = weak.upgrade_in_event_loop(move |app| {
            let text = match got {
                Ok(d) => d["text"]
                    .as_str()
                    .or(d["error"].as_str())
                    .unwrap_or("?")
                    .to_string(),
                Err(e) => format!("Демон не ответил: {e}"),
            };
            load_inst(&app, &client);
            imagine::catalog_changed(&app, &client);
            app.global::<Civ>().set_inst_note(s(text));
        });
    });
}

fn view_path(app: &AppWindow) -> String {
    let i = with(|st| st.view);
    app.get_im_gallery()
        .row_data(i)
        .map(|r| r.path.to_string())
        .unwrap_or_default()
}

fn show_view(app: &AppWindow) {
    let i = with(|st| st.view);
    let Some(row) = app.get_im_gallery().row_data(i) else {
        return;
    };
    let n = app.get_im_gallery().row_count();
    let civ = app.global::<Civ>();
    civ.set_view_title(s(format!(
        "{} / {} · {} · {} · ←/→ листать, Esc — закрыть",
        i + 1,
        n,
        row.title,
        row.sub
    )));
    civ.set_view_img(row.img.clone());
    let epoch = bump(VIEW);
    let (weak, path) = (app.as_weak(), row.path.to_string());
    std::thread::spawn(move || {
        let Some(px) = load(&path, 2400, 2400) else {
            return;
        };
        let _ = weak.upgrade_in_event_loop(move |app| {
            if current(VIEW, epoch) {
                app.global::<Civ>()
                    .set_view_img(slint::Image::from_rgba8(px));
            }
        });
    });
}

fn gallery_delete(app: &AppWindow, client: &Client, path: &str) {
    let civ = app.global::<Civ>();
    if path.is_empty() {
        return;
    }
    if civ.get_del_path().as_str() != path {
        civ.set_del_path(s(path));
        return;
    }
    civ.set_del_path(s(""));
    let (weak, path) = (app.as_weak(), path.to_string());
    let client = client.clone();
    std::thread::spawn(move || {
        let got = client.post(
            "/api/imagine",
            json!({"action": "gallery_delete", "path": path}),
        );
        let _ = weak.upgrade_in_event_loop(move |app| {
            match got {
                Ok(d) if d["ok"].as_bool() == Some(true) => {}
                Ok(d) => {
                    return app.set_im_gallery_note(s(format!(
                        "Не удалилось: {}",
                        d["error"].as_str().unwrap_or("?")
                    )));
                }
                Err(e) => return app.set_im_gallery_note(s(format!("Демон не ответил: {e}"))),
            }
            let rows: Vec<ImThumb> = rows_of(app.get_im_gallery())
                .into_iter()
                .filter(|r| r.path.as_str() != path)
                .collect();
            let left = rows.len();
            app.set_im_gallery(model(rows));
            if app.get_im_passport_path().as_str() == path {
                app.set_im_passport_path(s(""));
                app.set_im_passport(s(""));
            }
            app.set_im_gallery_note(s("Картинка с паспортом — в корзине."));
            let civ = app.global::<Civ>();
            if civ.get_view_open() {
                if left == 0 {
                    civ.set_view_open(false);
                } else {
                    with(|st| st.view = st.view.min(left - 1));
                    show_view(&app);
                }
            }
        });
    });
}
