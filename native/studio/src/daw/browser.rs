//! VST3 discovery for the offline renderer.
use super::model;
use std::collections::BTreeSet;
use std::path::{Path, PathBuf};

fn visible_name(path: &Path) -> String {
    path.file_name()
        .unwrap_or(path.as_os_str())
        .to_string_lossy()
        .into_owned()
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
            if entry.file_type().is_ok_and(|kind| kind.is_dir()) {
                if let Some(p) = find(&path, name, depth + 1) {
                    return Some(p);
                }
            }
        }
        None
    }
    vst_roots().iter().find_map(|r| find(r, name, 0))
}

fn vst_roots() -> Vec<PathBuf> {
    let mut roots = vec![model::music_root().join("vst")];
    if cfg!(windows) {
        for (key, folder) in [
            ("CommonProgramFiles", "VST3"),
            ("LOCALAPPDATA", "Programs/Common/VST3"),
        ] {
            if let Some(base) = std::env::var_os(key) {
                roots.push(PathBuf::from(base).join(folder));
            }
        }
    } else if cfg!(target_os = "macos") {
        let sub = "Library/Audio/Plug-Ins/VST3";
        roots.push(Path::new("/").join(sub));
        if let Some(home) = std::env::var_os("HOME") {
            roots.push(PathBuf::from(home).join(sub));
        }
    } else {
        if let Some(home) = std::env::var_os("HOME") {
            roots.push(PathBuf::from(home).join(".vst3"));
        }
        roots.extend(["/usr/lib/vst3", "/usr/local/lib/vst3"].map(PathBuf::from));
    }
    if let Ok(data) = std::fs::read(vst_file()) {
        if let Ok(extra) = serde_json::from_slice::<Vec<PathBuf>>(&data) {
            roots.extend(extra);
        }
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
            if let Some(stem) = path.file_stem().and_then(|s| s.to_str()) {
                if !stem.is_empty() {
                    out.insert(stem.to_string());
                }
            }
            continue;
        }
        if entry.file_type().is_ok_and(|kind| kind.is_dir()) {
            collect_vst(&path, depth + 1, out);
        }
    }
}
