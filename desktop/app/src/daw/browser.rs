
use std::cell::RefCell;
use std::collections::{BTreeSet, hash_map::DefaultHasher};
use std::hash::{Hash, Hasher};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

use serde_json::Value;
use slint::ComponentHandle;

use super::{
    engine::{Cmd, send},
    model, project, shelf, voice as faust,
};
use crate::{AppWindow, BrowserEntry, DBox, model as rows, s};

const AUDIO: &[&str] = &["wav", "flac", "ogg", "aiff", "aif", "mp3", "m4a", "opus"];
const CATEGORIES: [&str; 6] = [
    "Синтезаторы и ударные",
    "Мастеринг и динамика",
    "Пространство",
    "Тембр",
    "VST3",
    "Вокал",
];

#[derive(Clone)]
pub enum Item {
    Folder(PathBuf),
    Audio(PathBuf),
    Midi(PathBuf),
    Group(usize),
    Synth(String),
    Effect(String),
    Vst(String),
}

impl Item {
    fn raw(&self) -> String {
        match self {
            Self::Folder(p) | Self::Audio(p) | Self::Midi(p) => p.to_string_lossy().into_owned(),
            Self::Group(i) => i.to_string(),
            Self::Synth(id) => format!("ely:{id}"),
            Self::Effect(id) => id.clone(),
            Self::Vst(name) => format!("vst:{name}"),
        }
    }
}

#[derive(Default)]
struct Browser {
    tab: i32,
    folder: Option<PathBuf>,
    group: Option<usize>,
    query: String,
    added: Vec<PathBuf>,
    items: Vec<Item>,
    selected: Option<usize>,
    preview: u64,
    scan: u64,
    loaded: bool,
    vst: Vec<String>,
    vst_ready: bool,
}

thread_local! { static BROWSER: RefCell<Browser> = RefCell::new(Browser::default()); }
static IMPORT: AtomicU64 = AtomicU64::new(0);

fn state<T>(f: impl FnOnce(&mut Browser) -> T) -> T {
    BROWSER.with(|b| f(&mut b.borrow_mut()))
}

fn settings() -> PathBuf {
    model::music_root().join("browser-folders.json")
}

fn visible_name(path: &Path) -> String {
    path.file_name()
        .unwrap_or(path.as_os_str())
        .to_string_lossy()
        .into_owned()
}

fn top_name(path: &Path) -> String {
    let root = model::samples_root();
    let Ok(rel) = path.strip_prefix(&root) else {
        return String::new();
    };
    rel.components()
        .next()
        .and_then(|part| part.as_os_str().to_str())
        .unwrap_or("")
        .to_string()
}

fn factory_path(path: &Path) -> bool {
    shelf::factory_name(&top_name(path))
}

fn file_item(path: PathBuf) -> Option<Item> {
    let ext = path.extension()?.to_str()?.to_ascii_lowercase();
    if AUDIO.contains(&ext.as_str()) {
        Some(Item::Audio(path))
    } else if matches!(ext.as_str(), "mid" | "midi") {
        Some(Item::Midi(path))
    } else {
        None
    }
}

fn list(dir: &Path, query: &str, depth: usize, hide: bool, out: &mut Vec<Item>) {
    if depth >= 18 || out.len() >= 2000 {
        return;
    }
    let Ok(contents) = dir.read_dir() else { return };
    let mut entries: Vec<_> = contents.flatten().collect();
    entries.sort_by_key(|entry| entry.file_name().to_string_lossy().to_lowercase());
    for entry in entries {
        if out.len() >= 2000 {
            break;
        }
        let Ok(kind) = entry.file_type() else {
            continue;
        };
        let path = entry.path();
        let name = visible_name(&path);
        if name.starts_with('.')
            || kind.is_symlink()
            || (hide && factory_path(&path))
            || shelf::service_name(&top_name(&path))
        {
            continue;
        }
        if kind.is_dir() {
            if query.is_empty() {
                out.push(Item::Folder(path));
            } else {
                list(&path, query, depth + 1, hide, out);
            }
        } else if kind.is_file()
            && (query.is_empty() || name.to_lowercase().contains(query))
            && let Some(item) = file_item(path)
        {
            out.push(item);
        }
    }
}

fn plugins(vst: &[String], group: Option<usize>, query: &str) -> Vec<Item> {
    if group.is_none() && query.is_empty() {
        return (0..CATEGORIES.len()).map(Item::Group).collect();
    }
    let mut found = Vec::new();
    if group.is_none_or(|i| i == 0) {
        found.extend(
            faust::NATIVE
                .iter()
                .filter(|(id, name)| {
                    format!("{id} {name} {}", device_detail(id))
                        .to_lowercase()
                        .contains(query)
                })
                .map(|(id, _)| Item::Synth((*id).into())),
        );
    }
    if group.is_none_or(|i| i == 4) {
        found.extend(
            vst.iter()
                .filter(|name| name.to_lowercase().contains(query))
                .map(|name| Item::Vst(name.clone())),
        );
    }
    found.extend(
        model::FX
            .iter()
            .filter(|(kind, id, name)| {
                group.is_none_or(|i| {
                    CATEGORIES
                        .get(i)
                        .is_some_and(|g| *g == model::fx_group(*kind))
                }) && format!("{id} {name} {}", model::fx_group(*kind))
                    .to_lowercase()
                    .contains(query)
            })
            .map(|(_, id, _)| Item::Effect((*id).into())),
    );
    found
}

fn vst_file() -> PathBuf {
    model::music_root().join("vst-folders.json")
}

pub fn vst_path(name: &str) -> Option<PathBuf> {
    fn find(dir: &Path, name: &str, depth: usize) -> Option<PathBuf> {
        if depth > 5 {
            return None;
        }
        for entry in dir.read_dir().ok()?.flatten() {
            let path = entry.path();
            let file = visible_name(&path);
            if file.starts_with('.') {
                continue;
            }
            if file.to_ascii_lowercase().ends_with(".vst3") {
                if path.file_stem().and_then(|s| s.to_str()) == Some(name) {
                    return Some(path);
                }
                continue;
            }
            if entry.file_type().is_ok_and(|kind| kind.is_dir())
                && let Some(p) = find(&path, name, depth + 1)
            {
                return Some(p);
            }
        }
        None
    }
    vst_roots().iter().find_map(|r| find(r, name, 0))
}

fn vst_roots() -> Vec<PathBuf> {
    let mut roots = vec![model::music_root().join("vst")];
    if cfg!(windows) {
        for key in ["CommonProgramFiles","LOCALAPPDATA"] {
            if let Some(path) = std::env::var_os(key) {
                let dir=PathBuf::from(path);
                let common = if key=="LOCALAPPDATA" {dir.join("Programs/Common")} else {dir};
                roots.push(common.join("VST3"));
            }
        }
    } else if cfg!(target_os="macos") {
        if let Some(home)=std::env::home_dir() {
            roots.push(home.join("Library/Audio/Plug-Ins/VST3"));
        }
        roots.push(PathBuf::from("/Library/Audio/Plug-Ins/VST3"));
    } else {
        if let Some(home)=std::env::home_dir() {roots.push(home.join(".vst3"));}
        roots.extend([PathBuf::from("/usr/lib/vst3"),PathBuf::from("/usr/local/lib/vst3")]);
    }
    if let Ok(data) = std::fs::read(vst_file())
        && let Ok(extra) = serde_json::from_slice::<Vec<PathBuf>>(&data)
    {
        roots.extend(extra);
    }
    roots
}

pub fn vst_names() -> Vec<String> {
    let roots = vst_roots();
    let mut found = BTreeSet::new();
    for root in roots {
        collect_vst(&root, 0, &mut found);
    }
    found.into_iter().collect()
}

fn collect_vst(dir: &Path, depth: usize, out: &mut BTreeSet<String>) {
    if depth > 5 || out.len() >= 400 {
        return;
    }
    let Ok(entries) = dir.read_dir() else {
        return;
    };
    for entry in entries.flatten() {
        let path = entry.path();
        let name = visible_name(&path);
        if name.starts_with('.') {
            continue;
        }
        if name.to_ascii_lowercase().ends_with(".vst3") {
            if let Some(stem) = path.file_stem().and_then(|s| s.to_str())
                && !stem.is_empty()
            {
                out.insert(stem.to_string());
            }
            continue;
        }
        if entry.file_type().is_ok_and(|kind| kind.is_dir()) {
            collect_vst(&path, depth + 1, out);
        }
    }
}

fn device_detail(id: &str) -> &'static str {
    match id {
        "pixel" => "Чиптюн · арпеджио в сетке · портаменто",
        "razlom" => "Табличный бас · вабл · насос · 808",
        "kislota" => "Кислотный бас · слайд и акцент",
        "ansambl" => "Струны · хор и нижняя октава",
        "sirin" => "Таблицы · лестница · LFO в сетке",
        "sylph" => "Аналог · две части · лестница",
        "nyx" => "FM · две пары · гармоники",
        "udar" => "Ударные GM · бочка, хэты, тарелки",
        "orfey" => "Оркестр · записанные инструменты (VSCO 2 CE)",
        _ => "Инструмент",
    }
}

fn project_files(piece: &Value, needle: &str) -> Vec<Item> {
    let root = model::samples_root();
    let tracks = piece["tracks"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|t| t["sample"].as_str());
    let clips = piece["clips"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|c| c["path"].as_str());
    tracks
        .chain(clips)
        .filter(|p| !p.is_empty() && p.to_lowercase().contains(needle))
        .map(|p| root.join(p))
        .collect::<BTreeSet<_>>()
        .into_iter()
        .filter_map(file_item)
        .collect()
}

fn entry(item: &Item, i: usize, selected: bool, hints: bool) -> BrowserEntry {
    let (kind, label, detail) = match item {
        Item::Folder(p) => (0, visible_name(p), String::new()),
        Item::Audio(p) => {
            let detail = shelf::cached(p)
                .map(|card| shelf::label(&card))
                .unwrap_or_else(|| {
                    if hints {
                        p.parent().map(visible_name).unwrap_or_default()
                    } else {
                        p.extension()
                            .unwrap_or_default()
                            .to_string_lossy()
                            .to_uppercase()
                    }
                });
            (1, visible_name(p), detail)
        }
        Item::Midi(p) => {
            let detail = if hints {
                p.parent().map(visible_name).unwrap_or_default()
            } else {
                p.extension()
                    .unwrap_or_default()
                    .to_string_lossy()
                    .to_uppercase()
            };
            (2, visible_name(p), detail)
        }
        Item::Group(g) => (0, CATEGORIES[*g].to_owned(), String::new()),
        Item::Synth(id) => (3, faust::title(id).into(), device_detail(id).into()),
        Item::Vst(name) => (5, name.clone(), "VST3".into()),
        Item::Effect(id) => {
            let kind = model::fx_kind(id).expect("эффект из реестра");
            (
                4,
                model::fx_name(kind).1.into(),
                model::fx_group(kind).into(),
            )
        }
    };
    BrowserEntry {
        index: i as i32,
        kind,
        label: s(label),
        detail: s(detail),
        path: s(item.raw()),
        selected,
    }
}

fn publish(app: &AppWindow) {
    state(|b| {
        app.set_daw_browser_rows(rows(
            b.items
                .iter()
                .enumerate()
                .map(|(i, item)| {
                    entry(
                        item,
                        i,
                        b.selected == Some(i),
                        !b.query.is_empty() || b.tab == 2,
                    )
                })
                .collect(),
        ));
        let current = b.selected.and_then(|i| b.items.get(i));
        app.set_daw_browser_kind(
            current
                .map(|item| entry(item, 0, true, false).kind)
                .unwrap_or(-1),
        );
        app.set_daw_browser_name(
            current
                .map(|item| entry(item, 0, true, false).label)
                .unwrap_or_default(),
        );
    });
}

pub fn refresh(app: &AppWindow, piece: &Value) {
    let (folders, query, scan, suggest, song) = state(|b| {
        if !b.loaded {
            b.added = std::fs::read(settings())
                .ok()
                .and_then(|data| serde_json::from_slice(&data).ok())
                .unwrap_or_default();
            for root in super::library::roots() {
                if !b.added.contains(&root) {
                    b.added.push(root);
                }
            }
            b.loaded = true;
        }
        if !b.vst_ready {
            b.vst = vst_names();
            b.vst_ready = true;
        }
        let query = b.query.trim().to_lowercase();
        b.items.clear();
        let suggest = b.tab == 4;
        let folders = match b.tab {
            0 => vec![b.folder.clone().unwrap_or_else(model::samples_root)],
            1 if let Some(folder) = &b.folder => vec![folder.clone()],
            1 if query.is_empty() => {
                b.items = b.added.iter().cloned().map(Item::Folder).collect();
                Vec::new()
            }
            1 => b.added.clone(),
            2 => {
                b.items = project_files(piece, &query);
                Vec::new()
            }
            4 => Vec::new(),
            _ => {
                b.items = plugins(&b.vst, b.group, &query);
                Vec::new()
            }
        };
        b.selected = None;
        b.preview = b.preview.wrapping_add(1);
        b.scan = b.scan.wrapping_add(1);
        let titles = [
            "Библиотека",
            "Мои папки",
            "Файлы проекта",
            "Каталог плагинов",
            "Под темп и тональность",
        ];
        let title = b
            .folder
            .as_ref()
            .map(|p| visible_name(p))
            .or_else(|| b.group.map(|i| CATEGORIES[i].to_owned()))
            .unwrap_or_else(|| {
                titles
                    .get(b.tab as usize)
                    .copied()
                    .unwrap_or("Браузер")
                    .into()
            });
        app.set_daw_browser_up(b.folder.is_some() || b.group.is_some());
        app.set_daw_browser_location(s(title));
        (folders, query, b.scan, suggest, piece.clone())
    });
    app.set_daw_browser_wave(rows(Vec::<DBox>::new()));
    app.set_daw_browser_busy(!folders.is_empty() || suggest);
    publish(app);
    let weak = app.as_weak();
    if suggest {
        std::thread::spawn(move || {
            let found = shelf::suggest(&song);
            let items = found.into_iter().filter_map(file_item).collect::<Vec<_>>();
            let _ = weak.upgrade_in_event_loop(move |app| {
                if app.get_music_piece().open
                    && state(|b| {
                        if b.scan != scan || b.tab != 4 {
                            return false;
                        }
                        b.items = items;
                        true
                    })
                {
                    app.set_daw_browser_busy(false);
                    publish(&app);
                }
            });
        });
        return;
    }
    if folders.is_empty() {
        return;
    }
    std::thread::spawn(move || {
        let hide = shelf::real_packs(&model::samples_root());
        let mut items = Vec::new();
        for folder in &folders {
            list(folder, &query, 0, hide, &mut items);
        }
        items.sort_by_key(|item| {
            if matches!(item, Item::Folder(_)) {
                0
            } else {
                1
            }
        });
        let _ = weak.upgrade_in_event_loop(move |app| {
            if app.get_music_piece().open
                && state(|b| {
                    if b.scan != scan {
                        return false;
                    }
                    b.items = items;
                    true
                })
            {
                app.set_daw_browser_busy(false);
                publish(&app);
            }
        });
    });
}

pub fn action(app: &AppWindow, piece: &Value, what: &str, i: i32, text: &str) {
    match what {
        "browser-tab" => {
            state(|b| {
                b.tab = i.clamp(0, 4);
                b.folder = None;
                b.group = None;
                b.query.clear();
            });
            app.set_daw_browser_tab(i.clamp(0, 4));
            app.set_daw_browser_query(s(""));
            refresh(app, piece);
        }
        "browser-up" => {
            state(|b| {
                b.group = None;
                if let Some(dir) = b.folder.take() {
                    let root = model::samples_root();
                    if !b.added.contains(&dir) {
                        b.folder = dir
                            .parent()
                            .filter(|p| b.tab != 0 || *p != root)
                            .map(Path::to_path_buf);
                    }
                }
                b.query.clear();
            });
            app.set_daw_browser_query(s(""));
            refresh(app, piece);
        }
        "browser-search" => {
            state(|b| b.query = text.into());
            app.set_daw_browser_query(s(text));
            refresh(app, piece);
        }
        "browser-refresh" => {
            state(|b| b.vst_ready = false);
            refresh(app, piece);
        }
        "browser-add-folder" => {
            let plugins = state(|b| b.tab == 3);
            if plugins {
                let weak = app.as_weak();
                std::thread::spawn(move || {
                    let Some(path) = rfd::FileDialog::new()
                        .set_title("Папка с VST3")
                        .pick_folder()
                    else {
                        return;
                    };
                    let _ = weak.upgrade_in_event_loop(move |app| {
                        let saved = (|| {
                            let file = vst_file();
                            std::fs::create_dir_all(file.parent().unwrap())?;
                            let mut folders: Vec<PathBuf> = std::fs::read(&file)
                                .ok()
                                .and_then(|data| serde_json::from_slice(&data).ok())
                                .unwrap_or_default();
                            if !folders.contains(&path) {
                                folders.push(path);
                            }
                            let temp = file.with_extension("new");
                            std::fs::write(&temp, serde_json::to_vec_pretty(&folders)?)?;
                            std::fs::rename(temp, file)
                        })();
                        if let Err(error) = saved {
                            crate::toast(&app, &format!("Папка VST3 не записалась. {error}"), true);
                        }
                        app.invoke_daw_act(s("browser-refresh"), 0, 0, 0.0, s(""));
                    });
                });
                return;
            }
            let weak = app.as_weak();
            std::thread::spawn(move || {
                let Some(path) = rfd::FileDialog::new()
                    .set_title("Папка сэмплов и MIDI")
                    .pick_folder()
                else {
                    return;
                };
                let saved = crate::daw::library::add_root(&path);
                let _ = weak.upgrade_in_event_loop(move |app| {
                    state(|b| {
                        if !b.added.contains(&path) {
                            b.added.push(path);
                        }
                    });
                    if let Err(error) = saved {
                        crate::toast(
                            &app,
                            &format!("Папка открыта. Поисковый индекс не обновился. {error}"),
                            true,
                        );
                    }
                    app.invoke_daw_act(s("browser-tab"), 1, 0, 0.0, s(""));
                });
            });
        }
        "browser-select" => {
            let item = get(Some(i));
            match item {
                Some(Item::Folder(path)) => state(|b| {
                    b.folder = Some(path);
                    b.query.clear();
                }),
                Some(Item::Group(group)) => state(|b| {
                    b.group = Some(group);
                    b.query.clear();
                }),
                Some(_) => {
                    state(|b| {
                        b.selected = Some(i as usize);
                        b.preview = b.preview.wrapping_add(1);
                    });
                    app.set_daw_browser_wave(rows(Vec::<DBox>::new()));
                    publish(app);
                    return;
                }
                None => return,
            }
            app.set_daw_browser_query(s(""));
            refresh(app, piece);
        }
        "browser-listen" => {
            let Some(Item::Audio(path)) = get(None) else {
                return;
            };
            let ticket = state(|b| {
                b.preview = b.preview.wrapping_add(1);
                b.preview
            });
            let weak = app.as_weak();
            std::thread::spawn(move || {
                let result = audio_file(&path, false).and_then(|file| {
                    model::sample(&file)
                        .map(|audio| (file, audio))
                        .ok_or("Не удалось прочитать звук".into())
                });
                let _ = weak.upgrade_in_event_loop(move |app| {
                    if !app.get_music_piece().open || state(|b| b.preview != ticket) {
                        return;
                    }
                    match result {
                        Ok((file, audio)) => {
                            let waveform = project::preview_wave(
                                &file,
                                0.0,
                                audio.l.len() as f64 / audio.sr as f64,
                            );
                            app.set_daw_browser_wave(rows(
                                waveform
                                    .into_iter()
                                    .map(|(x, w, y, h)| DBox { x, w, y, h })
                                    .collect(),
                            ));
                            send(Cmd::Preview(Some(audio)));
                        }
                        Err(error) => crate::toast(&app, &error, true),
                    }
                });
            });
        }
        "browser-stop" => {
            state(|b| b.preview = b.preview.wrapping_add(1));
            send(Cmd::Preview(None));
        }
        _ => {}
    }
}

pub fn get(index: Option<i32>) -> Option<Item> {
    state(|b| {
        b.items
            .get(index.map(|n| n as usize).or(b.selected)?)
            .cloned()
    })
}

pub fn audio_file(path: &Path, import: bool) -> Result<String, String> {
    let path = path.canonicalize().map_err(|e| e.to_string())?;
    let metadata = path.metadata().map_err(|e| e.to_string())?;
    if !metadata.is_file()
        || metadata.len() > 512 * 1024 * 1024
        || !matches!(file_item(path.clone()), Some(Item::Audio(_)))
    {
        return Err("Нужен аудиофайл размером до 512 МБ".into());
    }
    let library = model::samples_root();
    if import {
        std::fs::create_dir_all(&library).map_err(|e| e.to_string())?;
    }
    let root = library.canonicalize().unwrap_or_else(|_| library.clone());
    let usable = |p: &Path| {
        hound::WavReader::open(p).is_ok_and(|w| {
            w.len() > 0
                && w.spec().channels > 0
                && w.spec().sample_rate > 0
                && (w.duration() as f64 / w.spec().sample_rate as f64) <= 600.0
        })
    };
    let wav = path
        .extension()
        .is_some_and(|ext| ext.eq_ignore_ascii_case("wav"))
        && usable(&path);
    if wav {
        if let Ok(relative) = path.strip_prefix(&root) {
            let _ = shelf::index_file(&path);
            return Ok(relative.to_string_lossy().into_owned());
        }
        if !import {
            return Ok(path.to_string_lossy().into_owned());
        }
    }
    let mut hash = DefaultHasher::new();
    path.hash(&mut hash);
    metadata.len().hash(&mut hash);
    metadata.modified().ok().hash(&mut hash);
    let stem = path.file_stem().and_then(|s| s.to_str()).unwrap_or("Сэмпл");
    let stem: String = stem
        .chars()
        .map(|c| {
            if c.is_alphanumeric() || matches!(c, ' ' | '-' | '_') {
                c
            } else {
                '_'
            }
        })
        .take(52)
        .collect();
    let folder = if import {
        library.join("Импорт")
    } else {
        model::music_root().join("cache/browser")
    };
    std::fs::create_dir_all(&folder).map_err(|e| e.to_string())?;
    if import && !folder.canonicalize().is_ok_and(|p| p.starts_with(&root)) {
        return Err("Папка «Импорт» должна находиться внутри библиотеки".into());
    }
    let filename = format!("{stem}-{:012x}.wav", hash.finish() & 0xffff_ffff_ffff);
    let target = folder.join(&filename);
    if !usable(&target) {
        let temp = folder.join(format!(
            ".import-{}-{}.wav",
            std::process::id(),
            IMPORT.fetch_add(1, Ordering::Relaxed)
        ));
        let result = (|| {
            if wav {
                std::fs::copy(&path, &temp).map_err(|e| e.to_string())?;
            } else {
                let done = std::process::Command::new("ffmpeg")
                    .args([
                        "-v",
                        "error",
                        "-nostdin",
                        "-y",
                        "-protocol_whitelist",
                        "file,pipe",
                        "-i",
                    ])
                    .arg(&path)
                    .args([
                        "-t",
                        "601",
                        "-vn",
                        "-ac",
                        "2",
                        "-ar",
                        "48000",
                        "-c:a",
                        "pcm_s16le",
                    ])
                    .arg(&temp)
                    .output()
                    .map_err(|e| format!("Не удалось запустить ffmpeg. {e}"))?;
                if !done.status.success() {
                    return Err("ffmpeg не прочитал аудиофайл".into());
                }
            }
            if !usable(&temp) {
                return Err("Файл пустой, повреждённый или длиннее 10 минут".into());
            }
            std::fs::rename(&temp, &target).map_err(|e| e.to_string())
        })();
        if temp.exists()
            && let Err(error) = std::fs::remove_file(&temp)
        {
            eprintln!("Временный файл импорта: {error}");
        }
        result?;
    }
    if import {
        let _ = shelf::index_file(&target);
    }
    Ok(if import {
        format!("Импорт/{filename}")
    } else {
        target.to_string_lossy().into_owned()
    })
}
