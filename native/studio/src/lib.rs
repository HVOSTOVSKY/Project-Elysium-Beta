//! Audio and document engines for offline rendering.
#[cfg(feature = "audio")]
pub mod daw;
#[cfg(feature = "design")]
pub mod design;

#[cfg(feature = "audio")]
pub fn profile() -> std::path::PathBuf {
    use std::env::var_os;
    use std::path::PathBuf;
    if let Some(path) = var_os("ELY_HOME").filter(|p| !p.is_empty()) {
        return PathBuf::from(path);
    }
    let home = || {
        PathBuf::from(
            var_os("HOME")
                .or_else(|| var_os("USERPROFILE"))
                .expect("Set ELY_HOME"),
        )
    };
    let base = if cfg!(windows) {
        var_os("LOCALAPPDATA")
            .map(PathBuf::from)
            .filter(|p| p.is_absolute())
            .unwrap_or_else(|| home().join("AppData/Local"))
    } else if cfg!(target_os = "macos") {
        home().join("Library/Application Support")
    } else {
        var_os("XDG_DATA_HOME")
            .map(PathBuf::from)
            .filter(|p| p.is_absolute())
            .unwrap_or_else(|| home().join(".local/share"))
    };
    base.join("Elysium")
}
