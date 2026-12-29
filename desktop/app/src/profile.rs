
use crate::AppWindow;
use slint::ComponentHandle;
use std::path::PathBuf;

mod plugin_files;

pub fn plugin_file(relative: &str) -> Option<PathBuf> {
    let classic = std::env::var("ELY_LEGACY_PROFILE").as_deref() == Ok("1");
    let exe = if classic { Some(std::env::current_exe().ok()?) } else { None };
    plugin_files::locate(&root(), exe.as_deref(), relative)
}

fn resolve(profile: Option<PathBuf>, home: Option<PathBuf>) -> PathBuf {
    profile.unwrap_or_else(|| {
        let home = home.unwrap_or_default();
        let (key, fallback) = if cfg!(windows) {("LOCALAPPDATA", "AppData/Local")}
            else if cfg!(target_os="macos") {return home.join("Library/Application Support/Elysium");}
            else {("XDG_DATA_HOME", ".local/share")};
        std::env::var_os(key).map(PathBuf::from).filter(|p|p.is_absolute())
            .unwrap_or_else(||home.join(fallback)).join("Elysium")
    })
}

pub fn root() -> PathBuf {
    resolve(
        std::env::var_os("ELY_HOME").map(PathBuf::from),
        std::env::home_dir(),
    )
}

pub fn open_folder(app: &AppWindow, path: PathBuf) {
    let weak = app.as_weak();
    std::thread::spawn(move || {
        let result = std::fs::create_dir_all(&path).and_then(|()| {
            let dir = path.canonicalize()?;
            let opener = if cfg!(target_os = "windows") {
                "explorer.exe"
            } else if cfg!(target_os = "macos") {
                "open"
            } else {
                "xdg-open"
            };
            let status = std::process::Command::new(opener).arg(dir).status()?;
            if !status.success() && !cfg!(target_os = "windows") {
                return Err(std::io::Error::other(format!("{opener} ({status})")));
            }
            Ok(())
        });
        if let Err(e) = result {
            let note = format!("Не удалось открыть папку {}. {e}", path.display());
            let _ = weak.upgrade_in_event_loop(move |app| crate::toast(&app, &note, true));
        }
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn separate_profile_precedes_user_home() {
        let selected = PathBuf::from("Музыка и голос");
        let home = PathBuf::from("local");
        assert_eq!(
            resolve(Some(selected.clone()), Some(home.clone())),
            selected
        );
        assert!(resolve(None, Some(home)).ends_with("Elysium"));
    }
}
