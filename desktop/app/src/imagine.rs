
use std::cell::RefCell;
use std::collections::HashMap;
use std::path::Path;
use std::rc::Rc;
use std::time::Duration;

use serde_json::{Value, json};
use slint::{ComponentHandle, Model, Rgba8Pixel, SharedPixelBuffer};

use crate::daemon::Client;
use crate::{AppWindow, ImLora, ImModel, ImTech, ImThumb, imagine_civitai, model, s};

#[path = "imagine_assist.rs"]
mod assist_job;
#[path = "imagine_bundles.rs"]
mod bundles;
#[path = "imagine_comics.rs"]
mod comics;

pub(crate) type Pixels = SharedPixelBuffer<Rgba8Pixel>;

#[derive(Default, Clone)]
struct Entry {
    name: String,
    title: String,
    base: String,
    sub: String,
    preview: Option<(u32, u32)>,
    auto_size: Option<(u32, u32)>,
    example_size: Option<(u32, u32)>,
    tool: bool,
    model_id: i64,
    version: String,
}

#[derive(Default)]
struct State {
    prompt: String,
    negative: String,
    ask: String,
    models: Vec<Entry>,
    loras: Vec<Entry>,
    model: String,
    on: Vec<String>,
    weights: HashMap<String, f32>,
    width: String,
    height: String,
    seed: String,
    steps: String,
    ddrk_profile: String,
    cfg: String,
    reference: String,
    photos: Vec<String>,
    hold: String,
    last: String,
    loaded: bool,
    catalog_request: u64,
    engine: String,
    size: String,
    gallery_by: String,
    gallery_shown: usize,
    passport: Option<(String, Value)>,
    photo_pending: bool,
    bundles: Value,
    bundle_name: String,
}

static PASSPORT_EPOCH: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
static PHOTO_EPOCH: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
static GALLERY_EPOCH: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

fn gallery_current(epoch: u64) -> bool {
    GALLERY_EPOCH.load(std::sync::atomic::Ordering::SeqCst) == epoch
}

pub fn wire(app: &AppWindow, client: Client) {
    let st = Rc::new(RefCell::new(State {
        engine: "imagine".into(),
        ..Default::default()
    }));
    imagine_civitai::wire(app, client.clone());
    comics::wire(app, client.clone());
    app.set_im_engine(s("imagine"));
    app.set_im_status(s(
        "Опиши изображение и выбери модель. Для генерации может понадобиться освободить видеопамять.",
    ));
    keep(&st);
    let weak = app.as_weak();
    app.on_im_act(move |what, arg, num| {
        let Some(app) = weak.upgrade() else { return };
        act(&app, &client, &st, what.as_str(), arg.as_str(), num);
    });
}

pub fn opened(app: &AppWindow, client: &Client) {
    let Some(st) = STATE.with(|c| c.borrow().clone()) else {
        return;
    };
    if !st.borrow().loaded {
        st.borrow_mut().loaded = true;
        load_catalog(app, client);
    }
}

fn act(app: &AppWindow, client: &Client, st: &Rc<RefCell<State>>, what: &str, arg: &str, num: f32) {
    match what {
        "comics" => {
            app.set_im_tab(6);
            comics::opened(app);
        }
        "comic-editor" => {
            let key = arg.to_owned();
            let home = crate::profile::root();
            let Some(script) = crate::profile::plugin_file("imagegen/comics/launch.py") else {
                return app.set_im_status(s(crate::labels::t("comics_missing")));
            };
            let Some(python) = std::env::var_os("ELY_WORKSTATION_PYTHON").filter(|p| Path::new(p).is_absolute()) else {
                return app.set_im_status(s(crate::labels::t("comics_missing")));
            };
            let weak = app.as_weak();
            std::thread::spawn(move || {
                let status = std::process::Command::new(python)
                    .args(["-I", "-B"])
                    .arg(script)
                    .env("ELY_COMIC_BOOK", key)
                    .current_dir(home)
                    .status();
                if !matches!(status, Ok(code) if code.success()) {
                    let _ = weak.upgrade_in_event_loop(|ui| {
                        ui.set_im_status(s(crate::labels::t("comics_missing")));
                    });
                }
            });
        }
        "reload-catalog" => catalog_changed(app, client),
        "bundle-name" => st.borrow_mut().bundle_name = arg.to_string(),
        "bundle-save" => bundles::submit(app, client, st, "save", ""),
        "bundle-use" => bundles::submit(app, client, st, "activate", arg),
        "tab" => {
            app.set_im_tab(num as i32);
            match num as i32 {
                1 => {
                    st.borrow_mut().gallery_shown = 0;
                    load_gallery(app, client, st);
                }
                2..=4 => imagine_civitai::tab_opened(app, client, num as i32),
                5 => load_techs(app, client),
                6 => comics::opened(app),
                _ => {}
            }
        }
        "prompt" => st.borrow_mut().prompt = arg.to_string(),
        "negative" => st.borrow_mut().negative = arg.to_string(),
        "ask" => {
            st.borrow_mut().ask = arg.to_string();
            app.set_im_ask(s(arg));
        }
        "width" => {
            st.borrow_mut().width = digits(arg);
            show_form(app, &st.borrow());
        }
        "height" => {
            st.borrow_mut().height = digits(arg);
            show_form(app, &st.borrow());
        }
        "steps" => st.borrow_mut().steps = digits(arg),
        "ddrk-profile" => {
            st.borrow_mut().ddrk_profile = arg.into();
            show_form(app, &st.borrow());
        }
        "cfg" => st.borrow_mut().cfg = arg.trim().replace(',', "."),
        "seed" => {
            st.borrow_mut().seed = digits(arg);
            app.set_im_seed(s(st.borrow().seed.clone()));
        }
        "reference" => set_reference(app, st, arg),
        "photo-add" | "photo-remove" | "photo-first" | "photo-up" => {
            if st.borrow().photo_pending {
                return app.set_im_status(s("Дождись загрузки фотографий."));
            }
            if what == "photo-add" {
                return pick_photos(app, st, true);
            }
            let mut photos = st.borrow().photos.clone();
            if (num as usize) < photos.len() {
                let item = photos.remove(num as usize);
                if what == "photo-first" {
                    photos.insert(0, item);
                } else if what == "photo-up" {
                    photos.insert((num as usize).saturating_sub(1), item);
                }
            }
            set_photos(app, st, photos, true);
        }
        "reference-file" => pick_photos(app, st, false),
        "engine" => {
            if st.borrow().engine != arg && st.borrow().size == "example" {
                st.borrow_mut().size.clear();
            }
            st.borrow_mut().engine = arg.to_string();
            app.set_im_engine(s(arg));
            show_form(app, &st.borrow());
        }
        "size" => {
            st.borrow_mut().size = arg.to_string();
            show_form(app, &st.borrow());
        }
        "again" => {
            st.borrow_mut().seed.clear();
            app.set_im_seed(s(""));
            draw(app, client, st);
        }
        "open-folder" => {
            let path = if arg.is_empty() {
                st.borrow().last.clone()
            } else {
                arg.to_string()
            };
            if let Some(dir) = Path::new(&path).parent().filter(|d| d.is_dir()) {
                let _ = std::process::Command::new("xdg-open").arg(dir).spawn();
            }
        }
        "gallery-by" => {
            {
                let mut b = st.borrow_mut();
                b.gallery_by = arg.to_string();
                b.gallery_shown = 0;
            }
            app.set_im_gallery_by(s(arg));
            load_gallery(app, client, st);
        }
        "gallery-more" => load_gallery(app, client, st),
        "reference-last" => {
            let last = st.borrow().last.clone();
            if last.is_empty() {
                app.set_im_status(s(
                    "Последней картинки ещё нет — нарисуй или выбери в галерее.",
                ));
            } else {
                set_reference(app, st, &last);
            }
        }
        "as-reference" => {
            set_reference(app, st, arg);
            app.set_im_tab(0);
        }
        "hold" => {
            st.borrow_mut().hold = arg.to_string();
            if arg == "edit" && st.borrow().size == "example" {
                st.borrow_mut().size.clear();
            }
            app.set_im_hold(s(arg));
            show_form(app, &st.borrow());
        }
        "model" => {
            if st.borrow().model != arg && st.borrow().size == "example" {
                st.borrow_mut().size.clear();
            }
            st.borrow_mut().model = arg.to_string();
            show_form(app, &st.borrow());
        }
        "lora" => {
            {
                let mut b = st.borrow_mut();
                if let Some(i) = b.on.iter().position(|x| x == arg) {
                    b.on.remove(i);
                } else {
                    b.on.push(arg.to_string());
                }
            }
            show_form(app, &st.borrow());
        }
        "lora-examples" => {
            let entry = st.borrow().loras.iter().find(|l| l.name == arg).cloned();
            if let Some(l) = entry {
                imagine_civitai::open_local_model(
                    app, client, l.model_id, &l.title, &l.base, &l.version,
                );
            }
        }
        "weight" => set_weight(app, st, arg, num),
        "weight-typed" => {
            let (title, text) = arg.rsplit_once('\n').unwrap_or((arg, ""));
            if let Ok(v) = text
                .trim()
                .replace(',', ".")
                .trim_start_matches('+')
                .parse::<f32>()
            {
                set_weight(app, st, title, v);
            }
        }
        "draw" => draw(app, client, st),
        "assist" => assist(app, client, st, arg),
        "passport" => passport(app, st, arg),
        "repeat" => repeat(app, st, arg),
        _ => {}
    }
    if matches!(
        what,
        "model" | "lora" | "weight" | "weight-typed" | "repeat"
    ) {
        bundles::remember(app, client, st);
    }
}

fn set_weight(app: &AppWindow, st: &Rc<RefCell<State>>, title: &str, num: f32) {
    let tool = st.borrow().loras.iter().any(|l| l.name == title && l.tool);
    let w = clamp_weight(tool, num);
    st.borrow_mut().weights.insert(title.to_string(), w);
    let rows = if tool {
        app.get_im_tools()
    } else {
        app.get_im_loras()
    };
    for i in 0..rows.row_count() {
        if let Some(mut r) = rows.row_data(i).filter(|r| r.key.as_str() == title) {
            r.weight = w;
            rows.set_row_data(i, r);
        }
    }
}

fn clamp_weight(tool: bool, num: f32) -> f32 {
    if tool {
        (num.clamp(-2.0, 2.0) * 10.0).round() / 10.0
    } else {
        (num.clamp(0.0, 1.5) * 20.0).round() / 20.0
    }
}

fn digits(t: &str) -> String {
    t.chars().filter(|c| c.is_ascii_digit()).take(10).collect()
}

fn set_reference(app: &AppWindow, st: &Rc<RefCell<State>>, path: &str) {
    let mut photos = Vec::new();
    let edit = st.borrow().hold == "edit";
    if !path.is_empty() {
        if edit {
            photos = st.borrow().photos.clone();
        }
        if !photos.iter().any(|p| p == path) {
            photos.push(path.into());
        }
    }
    set_photos(app, st, photos, edit);
}

fn pick_photos(app: &AppWindow, st: &Rc<RefCell<State>>, multiple: bool) {
    use std::sync::atomic::Ordering;
    if st.borrow().photo_pending {
        return;
    }
    let epoch = PHOTO_EPOCH.fetch_add(1, Ordering::Relaxed).wrapping_add(1);
    st.borrow_mut().photo_pending = true;
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let dialog =
            rfd::FileDialog::new().add_filter("Фотографии", &["png", "jpg", "jpeg", "webp"]);
        let result = if multiple {
            dialog
                .set_title("Фотографии для редактирования")
                .pick_files()
        } else {
            dialog
                .set_title("Образец для рисования")
                .pick_file()
                .map(|file| vec![file])
        };
        let _ = weak.upgrade_in_event_loop(move |app| {
            if PHOTO_EPOCH.load(Ordering::Relaxed) != epoch {
                return;
            }
            let Some(st) = STATE.with_borrow(Clone::clone) else {
                return;
            };
            st.borrow_mut().photo_pending = false;
            let Some(paths) = result else { return };
            let edit = multiple || st.borrow().hold == "edit";
            let mut photos = if edit {
                st.borrow().photos.clone()
            } else {
                Vec::new()
            };
            for file in paths {
                let name = file.to_string_lossy().into_owned();
                if !photos.contains(&name) {
                    photos.push(name);
                }
            }
            set_photos(&app, &st, photos, edit);
        });
    });
}

fn set_photos(app: &AppWindow, st: &Rc<RefCell<State>>, photos: Vec<String>, edit: bool) {
    use std::sync::atomic::Ordering;
    if photos.len() > 10 {
        app.set_im_status(s("Максимум 10 фото. Сохранён прежний набор."));
        return;
    }
    let epoch = PHOTO_EPOCH.fetch_add(1, Ordering::Relaxed).wrapping_add(1);
    if photos.is_empty() {
        st.borrow_mut().photo_pending = false;
        return apply_photos(app, st, photos, Vec::new(), edit);
    }
    st.borrow_mut().photo_pending = true;
    app.set_im_status(s("Загружаю фотографии…"));
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let mut previews = Vec::with_capacity(photos.len());
        for path in &photos {
            if PHOTO_EPOCH.load(Ordering::Relaxed) != epoch {
                return;
            }
            let Some(px) = load(path, 160, 160) else {
                break;
            };
            previews.push(px);
        }
        let _ = weak.upgrade_in_event_loop(move |app| {
            if PHOTO_EPOCH.load(Ordering::Relaxed) != epoch {
                return;
            }
            let Some(st) = STATE.with_borrow(Clone::clone) else {
                return;
            };
            st.borrow_mut().photo_pending = false;
            if previews.len() != photos.len() {
                return app.set_im_status(s(format!(
                    "Не удалось открыть фото №{}. Сохранён прежний набор.",
                    previews.len() + 1
                )));
            }
            apply_photos(&app, &st, photos, previews, edit);
        });
    });
}

fn apply_photos(
    app: &AppWindow,
    st: &Rc<RefCell<State>>,
    photos: Vec<String>,
    previews: Vec<Pixels>,
    edit: bool,
) {
    let path = photos.first().cloned().unwrap_or_default();
    let rows: Vec<_> = photos
        .iter()
        .zip(previews)
        .enumerate()
        .map(|(i, (file, px))| {
            let name = Path::new(file)
                .file_name()
                .unwrap_or_default()
                .to_string_lossy();
            ImThumb {
                img: slint::Image::from_rgba8(px),
                title: s(format!("{}. {name}", i + 1)),
                sub: s(""),
                path: s(file),
            }
        })
        .collect();
    app.set_im_ref_img(rows.first().map(|row| row.img.clone()).unwrap_or_default());
    app.set_im_status(s(if rows.is_empty() {
        "Образец убран"
    } else {
        "Фотографии загружены"
    }));
    app.set_im_photos(model(rows));
    st.borrow_mut().photos = photos;
    if edit {
        let hold = if path.is_empty() { "" } else { "edit" };
        if st.borrow().hold != hold {
            st.borrow_mut().size.clear();
        }
        st.borrow_mut().hold = hold.into();
        app.set_im_hold(s(hold));
    }
    st.borrow_mut().reference = path.to_string();
    show_form(app, &st.borrow());
    let path = path.as_str();
    app.set_im_reference(s(path));
    if path.is_empty() {
        return;
    }
    if st.borrow().hold.is_empty() {
        st.borrow_mut().hold = "style".into();
        app.set_im_hold(s("style"));
    }
    if st.borrow().engine == "comfy" {
        app.set_im_status(s("Образец понимает только Imagine — переключила движок."));
        st.borrow_mut().engine = "imagine".into();
        app.set_im_engine(s("imagine"));
        show_form(app, &st.borrow());
    }
}

fn checked_catalog(data: Value) -> Result<Value, String> {
    if let Some(error) = data["error"].as_str() {
        return Err(error.to_owned());
    }
    if data["ok"] == false
        || ["models", "loras"].iter().any(|name| {
            data[*name].as_array().is_none_or(|rows| {
                rows.iter()
                    .any(|row| row["name"].as_str().is_none_or(|v| v.trim().is_empty()))
            })
        })
    {
        return Err("Не удалось прочитать каталог моделей".into());
    }
    Ok(data)
}

fn load_catalog(app: &AppWindow, client: &Client) {
    let Some(st) = STATE.with(|c| c.borrow().clone()) else {
        return;
    };
    let request = {
        let mut state = st.borrow_mut();
        state.catalog_request = state.catalog_request.wrapping_add(1);
        state.catalog_request
    };
    app.set_im_loading(true);
    app.set_im_catalog_error(s(""));
    let weak = app.as_weak();
    let client = client.clone();
    let revision = bundles::revision();
    std::thread::spawn(move || {
        let got = client
            .post("/api/imagine", json!({"action": "catalog"}))
            .and_then(checked_catalog);
        let _ = weak.upgrade_in_event_loop(move |app| {
            let Some(st) = STATE.with(|c| c.borrow().clone()) else { return };
            if request != st.borrow().catalog_request { return; }
            app.set_im_loading(false);
            match got {
                Ok(d) => {
                    let rows = |key: &str| -> Vec<Entry> {
                        d[key].as_array().map(|l| l.iter().map(|x| {
                            let base = x["base"].as_str().unwrap_or("").to_string();
                            let mut sub = base.clone();
                            if x["nsfw"].as_bool().unwrap_or(false) { sub.push_str(" · 18+"); }
                            let preview = dimensions(&x["sizes"][0]);
                            let auto_size = dimensions(&x["auto_size"]);
                            let example_size = dimensions(&x["example_size"]);
                            let tool = x["tool"].as_bool().unwrap_or(false);
                            Entry { name: x["name"].as_str().unwrap_or("").to_string(), title: x["title"].as_str().unwrap_or("").to_string(), base, sub, preview, auto_size, example_size, tool,
                                    model_id: x["model_id"].as_i64().unwrap_or(0),
                                    version: x["version"].as_str().unwrap_or("").to_string() }
                        }).collect()).unwrap_or_default()
                    };
                    let mut b = st.borrow_mut();
                    b.models = rows("models");
                    b.loras = rows("loras");
                    let menu = d["menu"].as_str().unwrap_or("").to_string();
                    if b.model.is_empty() {
                        b.model = b.models.iter().find(|m| m.name == menu || m.title == menu).or(b.models.first()).map(|m| m.name.clone()).unwrap_or_default();
                    }
                    if bundles::revision() == revision { bundles::restore(&mut b, &d["bundles"]); }
                    drop(b);
                    let comfy = &d["comfy"];
                    app.set_im_comfy_note(s(if !comfy["present"].as_bool().unwrap_or(false) {
                        "Плагин ComfyUI не загружен — рисовать можно только на Imagine.".to_string()
                    } else {
                        format!(
                            "ComfyUI: процесс из comfy-workflow.json, модель — из того же реестра. Без LoRA и образца. Сейчас {}.",
                            if comfy["alive"].as_bool().unwrap_or(false) { "запущен" } else { "не запущен — поднимется сам при рисовании" }
                        )
                    }));
                    show_form(&app, &st.borrow());
                }
                Err(e) => {
                    st.borrow_mut().loaded = false;
                    app.set_im_catalog_error(s(e));
                }
            }
        });
    });
}

thread_local! {
    static STATE: RefCell<Option<Rc<RefCell<State>>>> = const { RefCell::new(None) };
}

fn keep(st: &Rc<RefCell<State>>) {
    STATE.with(|c| *c.borrow_mut() = Some(st.clone()));
}

fn base_of(st: &State) -> String {
    st.models
        .iter()
        .find(|m| m.name == st.model)
        .map(|m| m.base.clone())
        .unwrap_or_default()
}

fn dimensions(value: &Value) -> Option<(u32, u32)> {
    let side = |v: &Value| v.as_u64().filter(|n| (1..=4096).contains(n)).map(|n| n as u32);
    Some((side(&value[0])?, side(&value[1])?))
}

fn show_form(app: &AppWindow, st: &State) {
    app.set_im_ddrk_profile(s(&st.ddrk_profile));
    app.set_im_cfg(s(&st.cfg));
    app.set_im_models(model(
        st.models
            .iter()
            .map(|m| ImModel {
                key: s(&m.name),
                title: s(&m.title),
                sub: s(&m.sub),
                on: m.name == st.model,
            })
            .collect(),
    ));
    let chosen = st.models.iter().find(|m| m.name == st.model);
    app.set_im_model_title(s(chosen.map(|m| m.title.clone()).unwrap_or_default()));
    app.set_im_model_sub(s(chosen.map(|m| m.sub.clone()).unwrap_or_default()));
    app.set_im_size_mode(s(&st.size));
    let auto = chosen.and_then(|m| {
        if st.engine == "comfy" { m.preview } else { m.auto_size }
    });
    let example = chosen.and_then(|m| m.example_size);
    app.set_im_example_label(s(example
        .map(|(w, h)| format!("Как в примере · {w}×{h}"))
        .unwrap_or_default()));
    app.set_im_size_label(s(match (st.size.as_str(), size_of(st)) {
        ("", _) if st.hold == "edit" => "≈1 Мп · по первому фото".into(),
        ("edit2k", _) => "≈4 Мп · по первому фото".into(),
        ("", _) => auto
            .map(|(w, h)| format!("Авто · {w}×{h}"))
            .unwrap_or_else(|| "Авто".into()),
        ("example", None) => "выбери размер".into(),
        ("custom", None) => "впиши ширину и высоту".into(),
        (_, Some((w, h))) => format!("{w}×{h}"),
        _ => String::new(),
    }));
    let base = base_of(st);
    let family = |b: &str| b.split_whitespace().next().unwrap_or("").to_lowercase();
    let rows = |tools: bool| -> Vec<ImLora> {
        st.loras
            .iter()
            .filter(|l| {
                l.tool == tools
                    && (base.is_empty() || l.base.is_empty() || family(&l.base) == family(&base))
            })
            .map(|l| ImLora {
                key: s(&l.name),
                title: s(&l.title),
                sub: s(&l.sub),
                on: st.on.contains(&l.name),
                weight: weight_of(st, l),
                has_examples: l.model_id > 0,
            })
            .collect()
    };
    app.set_im_loras(model(rows(false)));
    app.set_im_tools(model(rows(true)));
    bundles::show(app, st);
}

fn weight_of(st: &State, l: &Entry) -> f32 {
    *st.weights
        .get(&l.name)
        .unwrap_or(if l.tool { &1.0 } else { &0.75 })
}

fn size_of(st: &State) -> Option<(u32, u32)> {
    let chosen = st.models.iter().find(|m| m.name == st.model);
    let preview = chosen.and_then(|m| m.preview);
    match st.size.as_str() {
        "" => {
            if st.engine == "comfy" {
                preview
            } else {
                None
            }
        }
        "example" => chosen.and_then(|m| m.example_size),
        "quick" => Some((768, 768)),
        "edit2k" => Some((2048, 2048)),
        "custom" => Some((st.width.parse().ok()?, st.height.parse().ok()?)),
        ratio => {
            let (a, b) = ratio.split_once(':')?;
            let (a, b): (f64, f64) = (a.parse().ok()?, b.parse().ok()?);
            let area = preview
                .map(|(w, h)| (w * h) as f64)
                .unwrap_or(1024.0 * 1024.0);
            let round = |x: f64| ((x / 64.0).round() * 64.0).max(256.0) as u32;
            let w = round((area * a / b).sqrt());
            Some((w, round((area * b / a).sqrt())))
        }
    }
}

fn push_texts(app: &AppWindow, st: &State) {
    app.set_im_prompt(s(&st.prompt));
    app.set_im_negative(s(&st.negative));
    app.set_im_text_stamp(app.get_im_text_stamp() + 1);
}

fn draw(app: &AppWindow, client: &Client, st: &Rc<RefCell<State>>) {
    if app.get_im_busy() {
        return;
    }
    if st.borrow().photo_pending {
        return app.set_im_status(s("Дождись загрузки фотографий."));
    }
    keep(st);
    let body = {
        let b = st.borrow();
        if app.get_im_loading() || !b.loaded {
            return app.set_im_status(s("Дождись обновления каталога моделей."));
        }
        if !b.models.iter().any(|model| model.name == b.model) {
            return app.set_im_status(s("Выбранная модель недоступна. Выбери другую в списке."));
        }
        if b.prompt.trim().is_empty() {
            app.set_im_status(s(
                "Пустой промпт — напиши, что рисовать, или попроси Элизу.",
            ));
            return;
        }
        let loras = bundles::lora_spec(&b);
        let comfy = b.engine == "comfy";
        if b.size == "example" && (comfy || b.hold == "edit" || size_of(&b).is_none()) {
            return app.set_im_status(s("Выбери доступный размер для этой модели."));
        }
        let (w, h) = size_of(&b)
            .map(|(w, h)| (w.to_string(), h.to_string()))
            .unwrap_or_default();
        let mut body = json!({"action": "draw", "prompt": b.prompt, "negative": b.negative, "model": b.model,
                              "width": w, "height": h, "seed": b.seed, "steps": b.steps,
                              "backend": if comfy { "comfy" } else { "imagine" }});
        if !comfy {
            body["loras"] = json!(loras);
            if !b.ddrk_profile.is_empty() {
                if b.hold == "edit" {
                    return app.set_im_status(s("Для правки выбери обычный режим Imagine."));
                }
                if b.ddrk_profile == "detail" && (!b.reference.is_empty() || !loras.is_empty()) {
                    return app
                        .set_im_status(s("Best Arc требует чистую модель без LoRA и образца."));
                }
                body["ddrk_profile"] = json!(b.ddrk_profile);
                if !b.cfg.is_empty() {
                    let Ok(cfg) = b.cfg.parse::<f64>() else {
                        return app.set_im_status(s("Укажи число от 0 до 30 в поле CFG."));
                    };
                    if !(0.0..=30.0).contains(&cfg) {
                        return app.set_im_status(s("CFG должен быть от 0 до 30."));
                    }
                    body["cfg"] = json!(cfg);
                }
            }
        }
        if !b.reference.is_empty() && !comfy {
            body["reference"] = json!(b.reference);
            match b.hold.as_str() {
                "edit" => {
                    body["edit"] = json!(true);
                    body["references"] = json!(b.photos);
                    if !matches!(b.size.as_str(), "custom" | "quick" | "edit2k") {
                        body["width"] = json!(1024);
                        body["height"] = json!(1024);
                    }
                }
                "" => {}
                h => body["hold"] = json!(h),
            }
        }
        body
    };
    bundles::remember(app, client, st);
    app.set_im_busy(true);
    app.set_im_status(s(if st.borrow().engine == "comfy" {
        "Рисую в ComfyUI… первый раз он ещё поднимается; Элиза на это время молчит"
    } else {
        "Рисую… 2K и наборы фото могут занять десятки минут. Элиза на это время молчит"
    }));
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let started = client.post("/api/imagine", body);
        let job = match started {
            Ok(d) if d["job"].is_string() => d["job"].as_str().unwrap_or("").to_string(),
            Ok(d) => {
                return finish(
                    &weak,
                    Err(d["error"].as_str().unwrap_or("не вышло").to_string()),
                );
            }
            Err(e) => return finish(&weak, Err(e)),
        };
        let mut retries = 0;
        loop {
            std::thread::sleep(Duration::from_secs(3));
            match client.post("/api/imagine", json!({"action": "job", "job": job})) {
                Ok(d) if d["state"] == "идёт" => {
                    retries = 0;
                    let pos = d["position"].as_u64().unwrap_or(0);
                    let elapsed = d["seconds"].as_u64().unwrap_or(0);
                    let secs = d["work_seconds"].as_u64().unwrap_or(elapsed);
                    let status = if pos > 0 {
                        format!("В очереди · место {pos} · ожидание {elapsed} с")
                    } else {
                        format!("Рисую… {} мин {} с", secs / 60, secs % 60)
                    };
                    let _ = weak.upgrade_in_event_loop(move |app| app.set_im_status(s(status)));
                }
                Ok(d) => {
                    let text = d["text"].as_str().unwrap_or("").to_string();
                    let path = d["path"].as_str().unwrap_or("").to_string();
                    return finish(
                        &weak,
                        if path.is_empty() {
                            Err(text)
                        } else {
                            Ok((path, text))
                        },
                    );
                }
                Err(_) if retries < 4 => {
                    retries += 1;
                    let _ = weak.upgrade_in_event_loop(move |app| {
                        app.set_im_status(s(format!("Восстанавливаю связь · {retries}/4")))
                    });
                }
                Err(e) => return finish(&weak, Err(e)),
            }
        }
    });
}

fn finish(weak: &slint::Weak<AppWindow>, got: Result<(String, String), String>) {
    let picture = got.as_ref().ok().and_then(|(p, _)| load(p, 1400, 1400));
    let _ = weak.upgrade_in_event_loop(move |app| {
        app.set_im_busy(false);
        match got {
            Ok((path, text)) => {
                if let Some(px) = picture {
                    app.set_im_result(slint::Image::from_rgba8(px));
                    app.set_im_has_result(true);
                }
                let info: Vec<&str> = text
                    .lines()
                    .filter(|l| {
                        !l.starts_with("Картинка")
                            && !l.starts_with("файл:")
                            && !l.starts_with("MEDIA:")
                            && !l.starts_with("готово, картинок")
                    })
                    .collect();
                app.set_im_result_info(s(info.join(" · ")));
                app.set_im_status(s("Готово."));
                if let Some(st) = STATE.with(|c| c.borrow().clone()) {
                    st.borrow_mut().last = path;
                }
            }
            Err(why) => app.set_im_status(s(why.chars().take(600).collect::<String>())),
        }
    });
}

pub(crate) fn load(path: &str, w: u32, h: u32) -> Option<Pixels> {
    let img = image::ImageReader::open(Path::new(path))
        .ok()?
        .with_guessed_format()
        .ok()?
        .decode()
        .ok()?;
    let img = if img.width() > w || img.height() > h {
        img.thumbnail(w, h)
    } else {
        img
    }
    .into_rgba8();
    let (iw, ih) = img.dimensions();
    Some(SharedPixelBuffer::clone_from_slice(img.as_raw(), iw, ih))
}

pub(crate) fn take_prompt(app: &AppWindow, prompt: &str) {
    let Some(st) = STATE.with(|c| c.borrow().clone()) else {
        return;
    };
    st.borrow_mut().prompt = prompt.to_owned();
    push_texts(app, &st.borrow());
    keep(&st);
    app.set_im_tab(0);
}

pub(crate) fn take(
    app: &AppWindow,
    prompt: &str,
    negative: &str,
    seed: &str,
    steps: &str,
    size: Option<(u32, u32)>,
) {
    let Some(st) = STATE.with(|c| c.borrow().clone()) else {
        return;
    };
    {
        let mut b = st.borrow_mut();
        b.prompt = prompt.to_string();
        b.negative = negative.to_string();
        b.seed = digits(seed);
        b.steps = digits(steps);
        if let Some((w, h)) = size {
            b.size = "custom".into();
            b.width = w.to_string();
            b.height = h.to_string();
        }
    }
    let b = st.borrow();
    push_texts(app, &b);
    app.set_im_seed(s(&b.seed));
    app.set_im_steps(s(&b.steps));
    app.set_im_width(s(&b.width));
    app.set_im_height(s(&b.height));
    show_form(app, &b);
    app.set_im_tab(0);
}

pub(crate) fn use_reference(app: &AppWindow, path: &str) {
    if let Some(st) = STATE.with(|c| c.borrow().clone()) {
        set_reference(app, &st, path);
        app.set_im_tab(0);
    }
}

pub(crate) fn rework_for_ours(app: &AppWindow, client: &Client, prompt: &str, negative: &str) {
    let Some(st) = STATE.with(|c| c.borrow().clone()) else {
        return;
    };
    {
        let mut b = st.borrow_mut();
        b.prompt = prompt.to_string();
        b.negative = negative.to_string();
        b.ask = "это промпт с Civitai под чужую модель: перепиши под выбранную, сохрани сюжет, кадр и манеру".into();
    }
    push_texts(app, &st.borrow());
    app.set_im_ask(s(&st.borrow().ask));
    app.set_im_tab(0);
    assist(app, client, &st, "rework");
}

pub(crate) fn catalog_changed(app: &AppWindow, client: &Client) {
    if let Some(st) = STATE.with(|c| c.borrow().clone()) {
        st.borrow_mut().loaded = true;
        load_catalog(app, client);
    }
}

fn draft_of(state: &State) -> Value {
    json!([
        state.prompt,
        state.negative,
        state.ask,
        state.model,
        state.engine,
        bundles::lora_spec(state)
    ])
}

fn assist(app: &AppWindow, client: &Client, st: &Rc<RefCell<State>>, how: &str) {
    keep(st);
    if app.get_im_ai_busy() {
        return app.set_im_status(s("Элиза ещё готовит предыдущий ответ."));
    }
    let b = st.borrow();
    let draft = draft_of(&b);
    let ask = b.ask.trim().to_string();
    let rework = how == "rework";
    if ask.is_empty() && !rework {
        app.set_im_status(s("Напиши Элизе пожелание в поле под «AI» — что рисовать."));
        return;
    }
    let body = json!({"ask": ask, "model": b.model,
                      "loras": bundles::lora_spec(&b),
                      "prompt": if rework { b.prompt.clone() } else { String::new() }});
    drop(b);
    app.set_im_ai_busy(true);
    app.set_im_status(s("Элиза готовит промпт в фоне. Можно продолжать работу."));
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let got = assist_job::run(
            body,
            |data| client.post("/api/imagine", data),
            std::thread::sleep,
        );
        let _ = weak.upgrade_in_event_loop(move |app| {
            app.set_im_ai_busy(false);
            match got {
                Ok(d) if d["prompt"].is_string() => {
                    if let Some(st) = STATE.with(|c| c.borrow().clone()) {
                        let mut b = st.borrow_mut();
                        if draft != draft_of(&b) {
                            return app
                                .set_im_status(s("Параметры изменились, оставила твой черновик."));
                        }
                        b.prompt = d["prompt"].as_str().unwrap_or("").to_string();
                        b.negative = d["negative"].as_str().unwrap_or("").to_string();
                        push_texts(&app, &b);
                    }
                    app.set_im_status(s("Элиза переписала промпт — глянь и рисуй."));
                }
                Ok(d) => app.set_im_status(s(d["error"].as_str().unwrap_or("не вышло"))),
                Err(e) => app.set_im_status(s(format!("Элиза не ответила: {e}"))),
            }
        });
    });
}

const GALLERY_PAGE: usize = 48;

// Keep at most one page of decoded thumbnails and invalidate replaced files.
fn gallery_thumbnail(path: &str) -> Option<Pixels> {
    use std::collections::VecDeque;
    use std::sync::Mutex;
    use std::time::SystemTime;

    struct Thumb {
        file: (String, SystemTime, u64),
        width: u32,
        height: u32,
        bytes: Vec<u8>,
    }
    static CACHE: Mutex<VecDeque<Thumb>> = Mutex::new(VecDeque::new());
    let meta = std::fs::metadata(path).ok()?;
    let Ok(stamp) = meta.modified() else {
        return load(path, 320, 300);
    };
    let file = (path.to_owned(), stamp, meta.len());
    if let Ok(cache) = CACHE.lock()
        && let Some(hit) = cache.iter().find(|t| t.file == file)
    {
        return Some(Pixels::clone_from_slice(&hit.bytes, hit.width, hit.height));
    }
    let pixels = load(path, 320, 300)?;
    if let Ok(mut cache) = CACHE.lock() {
        cache.retain(|item| item.file.0 != path);
        if cache.len() >= GALLERY_PAGE {
            cache.pop_front();
        }
        cache.push_back(Thumb {
            file,
            width: pixels.width(),
            height: pixels.height(),
            bytes: pixels.as_bytes().to_vec(),
        });
    }
    Some(pixels)
}

fn load_gallery(app: &AppWindow, client: &Client, st: &Rc<RefCell<State>>) {
    keep(st);
    let (by, offset) = {
        let b = st.borrow();
        (b.gallery_by.clone(), b.gallery_shown)
    };
    let epoch = if offset == 0 {
        GALLERY_EPOCH.fetch_add(1, std::sync::atomic::Ordering::SeqCst) + 1
    } else {
        GALLERY_EPOCH.load(std::sync::atomic::Ordering::SeqCst)
    };
    if offset == 0 {
        app.set_im_gallery(model(Vec::new()));
    }
    app.set_im_gallery_note(s("Загружаю…"));
    app.set_im_gallery_more(false);
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let got = client.post(
            "/api/imagine",
            json!({"action": "gallery", "limit": GALLERY_PAGE, "offset": offset, "by": by}),
        );
        let d = match got {
            Ok(d) if d.get("error").is_none() => d,
            Ok(d) => {
                let why = d["error"].as_str().unwrap_or("?").to_string();
                let _ = weak.upgrade_in_event_loop(move |app| {
                    if gallery_current(epoch) {
                        app.set_im_gallery_note(s(format!("Галерея не открылась: {why}")));
                    }
                });
                return;
            }
            Err(e) => {
                let _ = weak.upgrade_in_event_loop(move |app| {
                    if gallery_current(epoch) {
                        app.set_im_gallery_note(s(format!("Демон не ответил: {e}")));
                    }
                });
                return;
            }
        };
        let total = d["total"].as_u64().unwrap_or(0) as usize;
        let list = d["images"].as_array().cloned().unwrap_or_default();
        if list.is_empty() {
            let _ = weak.upgrade_in_event_loop(move |app| {
                if gallery_current(epoch) {
                    app.set_im_gallery_note(s("Пусто: здесь пока ничего не нарисовано."));
                }
            });
            return;
        }
        let mut failed = 0usize;
        for (n, chunk) in list.chunks(12).enumerate() {
            if !gallery_current(epoch) {
                break;
            }
            let rows: Vec<(Pixels, String, String, String)> = chunk
                .iter()
                .filter_map(|x| {
                    let path = x["path"].as_str()?.to_string();
                    let Some(px) = gallery_thumbnail(&path) else {
                        failed += 1;
                        return None;
                    };
                    let title = x["model"].as_str().unwrap_or("").to_string();
                    let seed = x["seed"]
                        .as_i64()
                        .map(|n| format!(" · seed {n}"))
                        .unwrap_or_default();
                    let sub = format!("{}{}", x["by"].as_str().unwrap_or(""), seed);
                    Some((px, title, sub, path))
                })
                .collect();
            let last = (n + 1) * 12 >= list.len();
            let shown_now = offset + ((n + 1) * 12).min(list.len());
            let bad = failed;
            let _ = weak.upgrade_in_event_loop(move |app| {
                if !gallery_current(epoch) {
                    return;
                }
                let have = app.get_im_gallery();
                let mut items: Vec<ImThumb> = (0..slint::Model::row_count(&have)).filter_map(|i| slint::Model::row_data(&have, i)).collect();
                items.extend(rows.into_iter().map(|(px, t, sub, p)| ImThumb { img: slint::Image::from_rgba8(px), title: s(t), sub: s(sub), path: s(p) }));
                app.set_im_gallery(model(items));
                let broken = if bad > 0 { format!(" · {bad} не открылись") } else { String::new() };
                app.set_im_gallery_note(s(format!("{shown_now} из {total}{broken} · нажми — паспорт: чем и с какими числами нарисовано")));
                if last {
                    app.set_im_gallery_more(shown_now < total);
                    if let Some(st) = STATE.with(|c| c.borrow().clone()) {
                        st.borrow_mut().gallery_shown = shown_now;
                    }
                }
            });
        }
    });
}

fn passport_of(path: &str) -> Value {
    std::fs::read_to_string(Path::new(path).with_extension("json"))
        .ok()
        .and_then(|t| serde_json::from_str(&t).ok())
        .unwrap_or(Value::Null)
}

fn passport(app: &AppWindow, st: &Rc<RefCell<State>>, path: &str) {
    use std::sync::atomic::Ordering;
    let epoch = PASSPORT_EPOCH
        .fetch_add(1, Ordering::Relaxed)
        .wrapping_add(1);
    let path = path.to_owned();
    st.borrow_mut().passport = None;
    app.set_im_passport_path(s(&path));
    app.set_im_passport(s("Читаю параметры…"));
    app.set_im_passport_img(Default::default());
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let data = passport_of(&path);
        if PASSPORT_EPOCH.load(Ordering::Relaxed) != epoch {
            return;
        }
        let text = passport_text(&path, &data);
        let img = load(&path, 700, 700);
        let _ = weak.upgrade_in_event_loop(move |app| {
            if PASSPORT_EPOCH.load(Ordering::Relaxed) != epoch || app.get_im_passport_path() != path
            {
                return;
            }
            if let Some(st) = STATE.with_borrow(Clone::clone) {
                st.borrow_mut().passport = Some((path, data));
            }
            app.set_im_passport(s(text));
            if let Some(px) = img {
                app.set_im_passport_img(slint::Image::from_rgba8(px));
            }
        });
    });
}

fn passport_text(path: &str, p: &Value) -> String {
    let r = &p["request"];
    let used = &p["applied"];
    let actual = |key: &str| used.get(key).unwrap_or(&r[key]);
    let method = if used["sampler_engine"] == "ddrk" {
        let name = match used["ddrk_profile"].as_str() {
            Some("detail") => "Best Arc",
            Some(profile) => profile,
            None => used["quality"].as_str().unwrap_or(""),
        };
        format!(
            "DDRK {name} · {} · {}",
            used["integrator"].as_str().unwrap_or(""),
            used["scheduler"].as_str().unwrap_or("")
        )
    } else {
        let mut name = actual("sampler").as_str().unwrap_or("").to_owned();
        if let Some(why) = used["fallback"].as_str() {
            name.push_str(&format!(" · откат с DDRK ({why})"));
        }
        name
    };
    let loras: Vec<String> = r["loras"]
        .as_array()
        .map(|l| {
            l.iter()
                .map(|x| format!("{} {}", x[0].as_str().unwrap_or("?"), x[1]))
                .collect()
        })
        .unwrap_or_default();
    if p.is_null() || p.as_object().is_some_and(|o| o.is_empty()) {
        format!(
            "{}\n\nПаспорта нет: {}",
            Path::new(path)
                .file_name()
                .map(|x| x.to_string_lossy().to_string())
                .unwrap_or_default(),
            if path.contains("ComfyUI") {
                "ComfyUI паспортов не пишет — промпт лежит внутри PNG."
            } else {
                "картинка нарисована до 30.09 или не через Imagine."
            }
        )
    } else {
        format!(
            "{}\n\n{}\nМодель: {}\nLoRA: {}\n{}×{} · шаги {} · CFG {} · {} · seed {}\n{} с\n\nПромпт:\n{}\n\nНегатив:\n{}",
            p["at"].as_str().unwrap_or(""),
            p["recipe"].as_str().unwrap_or(""),
            Path::new(r["model_path"].as_str().unwrap_or(""))
                .file_stem()
                .map(|x| x.to_string_lossy().to_string())
                .unwrap_or_default(),
            if loras.is_empty() {
                "нет".into()
            } else {
                loras.join(", ")
            },
            actual("width"),
            actual("height"),
            actual("steps"),
            actual("cfg"),
            method,
            r["seed"],
            p["seconds"].as_f64().unwrap_or(0.0).round(),
            r["prompt"].as_str().unwrap_or(""),
            r["negative"].as_str().unwrap_or("—"),
        )
    }
}

fn request_for_repeat<'a>(st: &'a State, path: &str) -> Option<&'a Value> {
    let (loaded, data) = st.passport.as_ref()?;
    let request = &data["request"];
    (loaded == path && !request["prompt"].as_str()?.trim().is_empty()).then_some(request)
}

fn repeat(app: &AppWindow, st: &Rc<RefCell<State>>, path: &str) {
    let Some(request) = request_for_repeat(&st.borrow(), path).cloned() else {
        app.set_im_status(s(
            "Нет сохранённых параметров для повтора. Черновик оставлен без изменений.",
        ));
        return;
    };
    let r = &request;
    let source = r["reference"].as_str().unwrap_or("");
    let edit = r["edit"].as_bool().unwrap_or(false);
    let mut photos: Vec<_> = r["references"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|item| item.as_str().map(str::to_owned))
        .collect();
    if photos.is_empty() && !source.is_empty() {
        photos.push(source.to_owned());
    }
    if !r["mask"].as_str().unwrap_or("").is_empty()
        || r["style_refs"]
            .as_array()
            .is_some_and(|refs| !refs.is_empty())
        || photos.iter().any(|p| !Path::new(p).is_file())
        || (edit && photos.is_empty())
    {
        return app.set_im_status(s(
            "Для повтора нужны исходные образцы или маска. Черновик сохранён.",
        ));
    }
    {
        let mut b = st.borrow_mut();
        let filename = Path::new(r["model_path"].as_str().unwrap_or("")).file_name();
        let selected = b
            .models
            .iter()
            .find(|m| filename.is_some() && Path::new(&m.name).file_name() == filename)
            .map(|m| m.name.clone());
        let Some(selected) = selected else {
            return app.set_im_status(s("Модель из паспорта недоступна. Черновик сохранён."));
        };
        b.model = selected;
        b.prompt = r["prompt"].as_str().unwrap_or("").to_string();
        b.negative = r["negative"].as_str().unwrap_or("").to_string();
        let num = |k: &str| {
            r[k].as_i64()
                .filter(|n| *n > 0)
                .map(|n| n.to_string())
                .unwrap_or_default()
        };
        b.width = num("width");
        b.height = num("height");
        b.steps = num("steps");
        b.engine = "imagine".into();
        b.ddrk_profile = r["ddrk_profile"].as_str().unwrap_or("").to_owned();
        b.cfg = r["cfg"]
            .as_f64()
            .filter(|v| *v > 0.0 && !b.ddrk_profile.is_empty())
            .map(|v| v.to_string())
            .unwrap_or_default();
        b.hold = r["hold"].as_str().unwrap_or("").to_owned();
        b.photos.clear();
        b.reference.clear();
        b.photo_pending = false;
        PHOTO_EPOCH.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
        b.seed = r["seed"]
            .as_u64()
            .map(|n| n.to_string())
            .unwrap_or_default();
        if !b.width.is_empty() && !b.height.is_empty() {
            b.size = "custom".into();
        }
        b.on.clear();
        if let Some(list) = r["loras"].as_array() {
            for x in list {
                let name = x[0].as_str().unwrap_or("").to_string();
                let stem_l = Path::new(&name)
                    .file_stem()
                    .map(|x| x.to_string_lossy().to_string())
                    .unwrap_or(name.clone());
                if let Some(l) = b
                    .loras
                    .iter()
                    .find(|l| {
                        l.name == name
                            || Path::new(&name)
                                .file_name()
                                .map(|p| p.to_string_lossy() == l.name)
                                .unwrap_or(false)
                            || l.title == name
                            || l.title == stem_l
                    })
                    .map(|l| l.name.clone())
                {
                    let w = x[1].as_f64().unwrap_or(0.75) as f32;
                    b.weights.insert(l.clone(), w);
                    b.on.push(l);
                }
            }
        }
    }
    let b = st.borrow();
    app.set_im_engine(s("imagine"));
    app.set_im_hold(s(&b.hold));
    app.set_im_reference(s(""));
    app.set_im_ref_img(slint::Image::default());
    app.set_im_photos(model(Vec::new()));
    push_texts(app, &b);
    app.set_im_width(s(&b.width));
    app.set_im_height(s(&b.height));
    app.set_im_steps(s(&b.steps));
    app.set_im_seed(s(&b.seed));
    show_form(app, &b);
    app.set_im_tab(0);
    let missing_lora = r["loras"]
        .as_array()
        .is_some_and(|items| items.len() != b.on.len());
    drop(b);
    if !photos.is_empty() {
        set_photos(app, st, photos, edit);
    }
    app.set_im_status(s(if missing_lora {
        "Часть LoRA из паспорта недоступна. Проверь набор перед запуском."
    } else {
        "Перенесла из паспорта. Сотри seed, чтобы вышел другой вариант."
    }));
}

fn load_techs(app: &AppWindow, client: &Client) {
    let weak = app.as_weak();
    let client = client.clone();
    std::thread::spawn(move || {
        let d = match client.post("/api/imagine", json!({"action": "techniques"})) {
            Ok(d) => d,
            Err(e) => {
                let _ = weak.upgrade_in_event_loop(move |app| {
                    app.set_im_tech_note(s(format!("Демон не ответил: {e}")))
                });
                return;
            }
        };
        let list = d["techniques"].as_array().cloned().unwrap_or_default();
        let _ = weak.upgrade_in_event_loop(move |app| {
            let used: i64 = list.iter().map(|t| t["used"].as_i64().unwrap_or(0)).sum();
            app.set_im_tech_note(s(if list.is_empty() {
                "Приёмов пока нет: учёба картинкам идёт в общем круге учёбы (через раз с лабораторией), первый урок — в ближайший простой, когда ты не пишешь и не играешь.".to_string()
            } else {
                format!("Приёмов: {} · в промптах применены {} раз. Проваленные пробой (ниже 2,5 из 5) в промпты не идут.", list.len(), used)
            }));
            app.set_im_techs(model(
                list.iter()
                    .map(|t| {
                        let tries = t["tries"].as_array().cloned().unwrap_or_default();
                        let last = tries.last().map(|x| format!(" · проба {}/5: {}", x["score"], x["note"].as_str().unwrap_or(""))).unwrap_or_default();
                        ImTech {
                            title: s(format!("{} — {}", t["technique"].as_str().unwrap_or(""), t["model"].as_str().unwrap_or(""))),
                            note: s(t["how"].as_str().unwrap_or("")),
                            sub: s(format!("применён {} раз{}", t["used"].as_i64().unwrap_or(0), last)),
                        }
                    })
                    .collect(),
            ));
        });
    });
}

#[cfg(test)]
mod tests {
    use super::{GALLERY_EPOCH, clamp_weight, gallery_current};

    #[test]
    fn gallery_thumbnail_refreshes_on_change() {
        let dir = std::env::temp_dir().join(format!("imagine-thumb-{}", std::process::id()));
        let _ = std::fs::create_dir_all(&dir);
        let path = dir.join("img.png");
        for size in [64u32, 128] {
            image::RgbaImage::new(size, size).save(&path).unwrap();
            for _ in 0..2 {
                let px = super::gallery_thumbnail(path.to_str().unwrap()).unwrap();
                assert_eq!(px.width(), size);
            }
        }
        std::fs::remove_file(&path).unwrap();
        assert!(super::gallery_thumbnail(path.to_str().unwrap()).is_none());
        std::fs::remove_dir(&dir).unwrap();
    }

    #[test]
    fn rust_imagine_applied_passport() {
        let card = serde_json::json!({
            "request": {"width":512,"height":512,"steps":0,"cfg":0,"sampler":"euler","ddrk_profile":"detail"},
            "applied": {"width":768,"height":1024,"steps":16,"cfg":3.0,"sampler_engine":"ddrk",
                        "integrator":"hc3","scheduler":"ddrk_beta12_arc","ddrk_profile":"detail"}
        });
        let text = super::passport_text("picture.png", &card);
        assert!(
            text.contains("768×1024") && text.contains("шаги 16"),
            "{text}"
        );
        assert!(text.contains("hc3") && text.contains("ddrk_beta12_arc") && text.contains("Arc"));
        assert!(!text.contains("euler"));
    }

    #[test]
    fn catalog_rejects_partial_payloads_but_accepts_empty_libraries() {
        use serde_json::json;
        assert!(super::checked_catalog(json!({"models":[],"loras":[]})).is_ok());
        assert!(super::checked_catalog(json!({"models":[]})).is_err());
        assert!(super::checked_catalog(json!({"models":[{}],"loras":[]})).is_err());
        assert!(super::checked_catalog(json!({"models":[],"loras":[{"name":"  "}]})).is_err());
        assert_eq!(
            super::checked_catalog(json!({"error":"занято"})).unwrap_err(),
            "занято"
        );
    }

    #[test]
    fn missing_or_stale_passport_cannot_clear_a_draft() {
        let mut st = super::State {
            prompt: "черновик".into(),
            ..Default::default()
        };
        assert!(super::request_for_repeat(&st, "a").is_none());
        for data in [
            serde_json::Value::Null,
            serde_json::json!({"request":{"prompt":"  "}}),
        ] {
            st.passport = Some(("a".into(), data));
            assert!(super::request_for_repeat(&st, "a").is_none());
        }
        st.passport = Some((
            "a".into(),
            serde_json::json!({"request":{"prompt":"новый"}}),
        ));
        assert!(super::request_for_repeat(&st, "b").is_none());
        assert_eq!(
            super::request_for_repeat(&st, "a").unwrap()["prompt"],
            "новый"
        );
        let draft = super::draft_of(&st);
        st.negative = "правка".into();
        assert_ne!(draft, super::draft_of(&st));
    }

    #[test]
    fn stale_gallery_load_is_dropped() {
        let old = GALLERY_EPOCH.fetch_add(1, std::sync::atomic::Ordering::SeqCst) + 1;
        assert!(gallery_current(old));
        let new = GALLERY_EPOCH.fetch_add(1, std::sync::atomic::Ordering::SeqCst) + 1;
        assert!(!gallery_current(old));
        assert!(gallery_current(new));
    }

    #[test]
    fn weights_snap_and_clamp() {
        assert_eq!(clamp_weight(true, 0.04), 0.0);
        assert_eq!(clamp_weight(true, -2.7), -2.0);
        assert_eq!(clamp_weight(false, 1.62), 1.5);
        assert_eq!(clamp_weight(false, 0.77), 0.75);
    }
}
