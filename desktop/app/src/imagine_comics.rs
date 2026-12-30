use super::*;
use crate::{ComicBubble, ComicDesk, labels::t};
use base64::{Engine, engine::general_purpose::STANDARD};
use slint::Timer;

#[derive(Default)]
struct Session {
    shelf: Value,
    book: Value,
    selected: String,
    epoch: u64,
    follow: Option<usize>,
}
thread_local! {
    static SESSION: RefCell<Session> = RefCell::new(Session::default());
}

fn text<'a>(v: &'a Value, name: &str) -> &'a str {
    v[name].as_str().unwrap_or_default()
}
fn rows(v: &Value) -> &[Value] {
    v.as_array().map(Vec::as_slice).unwrap_or_default()
}
fn description(m: &Value) -> String {
    format!(
        "{}  ·  {}  ·  {}",
        text(m, "title"),
        text(m, "base"),
        text(m, "name")
    )
}

fn show_model(ui: &AppWindow) {
    let c = ui.global::<ComicDesk>();
    SESSION.with_borrow(|st| {
        let selected = rows(&st.shelf["models"])
            .iter()
            .find(|m| m["name"] == st.selected);
        c.set_can_draw(selected.is_some());
        c.set_model_name(s(match selected {
            Some(m) => description(m),
            None if st.selected.is_empty() => String::new(),
            None => format!("{} · {}", t("comic_missing"), st.selected),
        }));
        c.set_model_info(s(match selected {
            Some(m) if m["scene"] == true => t("comic_scene"),
            Some(_) => t("comic_text"),
            None => t("comic_choose"),
        }));
    });
}

fn select(ui: &AppWindow, client: &Client, index: usize) {
    let c = ui.global::<ComicDesk>();
    let (row, rev) =
        SESSION.with_borrow(|st| (st.book["frames"][index].clone(), st.book["rev"].clone()));
    c.set_page_label(s(format!("{}  {}", t("comic_page"), row["page"])));
    c.set_slot(index as i32);
    c.set_chapter(s(format!("{} {}", t("comic_chapter"), row["chapter"].as_u64().unwrap_or(1))));
    c.set_shot(s(text(&row, "shot")));
    c.set_line(s(text(&row, "line")));
    c.set_stamp(c.get_stamp().wrapping_add(1));
    c.set_picture(slint::Image::default());
    c.set_drawn(false);
    c.set_bubbles(model(Vec::new()));
    let sheet = c.get_sheet();
    if row["ready"] != true && (!sheet || row.is_null()) {
        return;
    }
    let key = c.get_key().to_string();
    let weak = ui.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let got = client.post(
            "/api/imagine",
            json!({"action":"comic_space","op":(if sheet {"sheet"} else {"preview"}),"key":key,"slot":index}),
        );
        let page = got.unwrap_or_default();
        let picture = Some(&page)
            .and_then(|v| STANDARD.decode(text(&v, "jpeg")).ok())
            .and_then(|bytes| {
                image::load_from_memory_with_format(&bytes, image::ImageFormat::Jpeg).ok()
            })
            .map(|im| {
                let img = im.to_rgba8();
                Pixels::clone_from_slice(img.as_raw(), img.width(), img.height())
            });
        let _ = weak.upgrade_in_event_loop(move |app| {
            let c = app.global::<ComicDesk>();
            if c.get_sheet() != sheet
                || c.get_key().as_str() != key
                || c.get_slot() != index as i32
                || SESSION.with_borrow(|st| st.book["rev"] != rev)
            {
                return;
            }
            if let Some(px) = picture {
                if sheet {
                    c.set_ratio(px.width() as f32 / px.height() as f32);
                    c.set_bubbles(model(
                        rows(&page["bubbles"])
                            .iter()
                            .map(|v| ComicBubble {
                                left: v["x"].as_f64().unwrap_or_default() as f32,
                                top: v["y"].as_f64().unwrap_or_default() as f32,
                                span: v["w"].as_f64().unwrap_or_default() as f32,
                                label: s(text(v, "line")),
                            })
                            .collect(),
                    ));
                }
                c.set_picture(slint::Image::from_rgba8(px));
                c.set_drawn(true);
            } else {
                c.set_note(s(t("comic_retry")));
            }
        });
    });
}

fn receive(ui: &AppWindow, client: &Client, op: &str, v: Value, epoch: u64) {
    let c = ui.global::<ComicDesk>();
    if op == "shelf" {
        c.set_note(s(""));
        c.set_library(model(
            rows(&v["books"])
                .iter()
                .map(|b| s(text(b, "title")))
                .collect(),
        ));
        c.set_models(model(
            rows(&v["models"])
                .iter()
                .map(|m| s(description(m)))
                .collect(),
        ));
        c.set_styles(model(
            rows(&v["styles"])
                .iter()
                .map(|m| s(m.as_str().unwrap_or("")))
                .collect(),
        ));
        SESSION.with_borrow_mut(|st| st.shelf = v);
        show_model(ui);
        return;
    }
    if matches!(op, "chapter" | "create") {
        c.set_adding(false);
        c.set_idea(s(""));
    }
    let key = text(&v, "key");
    let changed =
        key != c.get_key().as_str() || SESSION.with_borrow(|st| st.book["rev"] != v["rev"]);
    let idx = if c.get_key().as_str() != key {
        0
    } else {
        c.get_slot() as usize
    };
    let frames = rows(&v["frames"]);
    c.set_key(s(key));
    c.set_title(s(text(&v, "title")));
    c.set_busy(v["busy"] == true);
    c.set_ready(v["count"] == v["planned"]);
    c.set_complete(v["count"] == v["done"]);
    let drawing = c.get_ready();
    let n = if drawing { &v["done"] } else { &v["planned"] };
    c.set_progress(s(format!(
        "{}   {} / {}",
        t(if drawing && c.get_busy() {
            "comic_rendering"
        } else if !drawing {
            "comic_planning"
        } else {
            "comic_done"
        }),
        n,
        v["count"]
    )));
    c.set_note(s(if op == "save" {
        t("comic_saved")
    } else {
        text(&v, "note")
    }));
    if changed || matches!(op, "save" | "discard") {
        c.set_frames(model(
            frames
                .iter()
                .enumerate()
                .map(|(i, row)| {
                    s(format!(
                        "{} · {:02}   {}   {}",
                        row["chapter"].as_u64().unwrap_or(1), i + 1,
                        if row["ready"] == true { "✓" } else { "·" },
                        text(row, "shot")
                    ))
                })
                .collect(),
        ));
        c.set_chapters(model(rows(&v["chapters"]).iter().map(|ch| {
            s(format!("{}   ·   {}", ch["number"], text(ch, "title")))
        }).collect()));
        let idx = SESSION.with_borrow_mut(|st| {
            if op == "chapter" {
                st.follow = Some(rows(&st.book["frames"]).len());
            }
            if let Some(start) = st.follow && start < frames.len() {
                st.follow = None;
                return start;
            }
            idx.min(frames.len().saturating_sub(1))
        });
        SESSION.with_borrow_mut(|st| {
            st.selected = text(&v, "model").into();
            st.book = v;
        });
        c.set_dirty(false);
        show_model(ui);
        select(ui, client, idx);
    }
    if c.get_busy() {
        schedule_poll(ui, epoch, Duration::from_millis(1500));
    }
}

fn schedule_poll(ui: &AppWindow, epoch: u64, delay: Duration) {
    let weak = ui.as_weak();
    Timer::single_shot(delay, move || {
        if let Some(app) = weak.upgrade()
            && app.get_im_tab() == 6
            && SESSION.with_borrow(|st| st.epoch == epoch)
            && app.global::<ComicDesk>().get_busy()
        {
            app.global::<ComicDesk>().invoke_act(s("poll"), 0);
        }
    });
}

pub(super) fn opened(app: &AppWindow) {
    let c = app.global::<ComicDesk>();
    if !c.get_dirty() {
        c.invoke_act(s("refresh"), 0);
    }
}

pub(super) fn wire(app: &AppWindow, client: Client) {
    let weak = app.as_weak();
    app.global::<ComicDesk>().on_act(move |name,idx| {
        let Some(ui)=weak.upgrade() else{return};
        let c=ui.global::<ComicDesk>();
        let i=idx.max(0) as usize;
        if c.get_loading(){return}
        if c.get_dirty() && !matches!(name.as_str(), "model" | "save" | "discard") {
            c.set_note(s(t("comic_unsaved")));return
        }
        let mut body=json!({"action":"comic_space","key":c.get_key().as_str(),"rev":SESSION.with_borrow(|st|st.book["rev"].clone())});
        let op=match name.as_str(){
            "home"=>{c.set_adding(false);SESSION.with_borrow_mut(|st|st.follow=None);c.set_key(s(""));c.set_busy(false);c.set_note(s("")); c.set_idea(s("")); SESSION.with_borrow_mut(|st|st.book=Value::Null);"shelf"},
            "editor"=>{ui.invoke_im_act(s("comic-editor"),c.get_key(),0.);return},
            "refresh" if c.get_key().is_empty() => "shelf",
            "refresh" | "poll" => "open",
            "discard" => "discard",
            "open"=>{body["key"]=SESSION.with_borrow(|st|st.shelf["books"][i]["key"].clone());"open"},
            "style"=>{SESSION.with_borrow(|st|c.set_style(s(st.shelf["styles"][i].as_str().unwrap_or_default())));return},
            "model"=>{
                SESSION.with_borrow_mut(|st|st.selected=text(&st.shelf["models"][i],"name").into());
                show_model(&ui);
                if !c.get_key().is_empty(){c.set_dirty(true);c.set_note(s(t("comic_unsaved")));}
                return
            },
            "sheet"=>{c.set_sheet(!c.get_sheet());select(&ui,&client,c.get_slot() as usize);return},
            "frame"=>{select(&ui,&client,i);return},
            "jump"=>{
                let slot=SESSION.with_borrow(|st|st.book["chapters"][i]["slot"].as_u64());
                if let Some(slot)=slot { select(&ui,&client,slot as usize); }
                return
            },
            "create"|"chapter"=>{
                body["idea"]=json!(c.get_idea().as_str());body["style"]=json!(c.get_style().as_str());
                body["per"]=json!(c.get_per());body["count"]=json!(c.get_count());body["script"]=json!(c.get_script());if name=="chapter"{"chapter"}else{"create"}
            },
            "save"=>{
                body["slot"]=json!(c.get_slot());body["shot"]=json!(c.get_shot().as_str());body["line"]=json!(c.get_line().as_str());"save"
            },
            "one"=>{body["slot"]=json!(c.get_slot());"render"},
            "render"=>"render","stop"=>"stop","continue"=>"continue",_=>return
        };
        if matches!(op,"create"|"save"|"render"){body["model"]=SESSION.with_borrow(|st|json!(st.selected));}
        body["op"] = json!(if op == "discard" { "open" } else { op });
        c.set_loading(true);
        let epoch=SESSION.with_borrow_mut(|st|{st.epoch+=1;st.epoch});
        let client=client.clone();
        let weak=ui.as_weak();
        std::thread::spawn(move || {
            let got=client.post("/api/imagine",body);
            let _=weak.upgrade_in_event_loop(move |app| {
                let c=app.global::<ComicDesk>();
                c.set_loading(false);
                match got {
                    Ok(v) if v.get("error").is_none() => {
                        receive(&app, &client, op, v, epoch);
                        return;
                    }
                    Ok(v) => c.set_note(s(text(&v, "error"))),
                    Err(err) => c.set_note(s(err)),
                }
                // Only read the active book again. Never repeat a write or queue another render.
                if c.get_busy() {
                    schedule_poll(&app, epoch, Duration::from_secs(5));
                }
            });
        });
    });
}
