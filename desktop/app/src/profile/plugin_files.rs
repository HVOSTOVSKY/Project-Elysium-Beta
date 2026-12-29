//! Locate packaged resources without falling back to scripts in another profile layout.
use std::path::{Component, Path, PathBuf};

pub(crate) fn locate(home: &Path, classic_exe: Option<&Path>, relative: &str) -> Option<PathBuf> {
    let mut path = home.to_owned();
    if let Some(exe) = classic_exe {
        if exe != home.join("app/bin/elysium-desktop") {
            return None;
        }
        path.push("app");
        if !path.symlink_metadata().ok()?.is_dir() {
            return None;
        }
    }
    path.push("plugins");
    for part in Path::new(relative).components() {
        let Component::Normal(name) = part else {
            return None;
        };
        if !path.symlink_metadata().ok()?.is_dir() {
            return None;
        }
        path.push(name);
    }
    path.symlink_metadata().ok()?.is_file().then_some(path)
}

#[cfg(test)]
mod tests {
    use super::*;

    const FILES: [&str; 3] = [
        "mesh3d/plugin.toml",
        "music/serum.py",
        "imagegen/comics/launch.py",
    ];

    fn fixture(case: &str) -> (PathBuf, PathBuf) {
        let root = std::env::temp_dir().join(format!("ely-layout-{}-{case}", std::process::id()));
        std::fs::create_dir(&root).unwrap();
        let desktop = root.join("app/bin/elysium-desktop");
        std::fs::create_dir_all(desktop.parent().unwrap()).unwrap();
        std::fs::write(&desktop, b"").unwrap();
        for base in ["plugins", "app/plugins"] {
            for entry in FILES {
                let path = root.join(base).join(entry);
                std::fs::create_dir_all(path.parent().unwrap()).unwrap();
                std::fs::write(path, b"").unwrap();
            }
        }
        (root, desktop)
    }

    #[test]
    fn layouts_do_not_shadow_one_another() {
        let (home, exe) = fixture("roots");
        for file in FILES {
            let public = home.join("plugins").join(file);
            let local = home.join("app/plugins").join(file);
            assert_eq!(locate(&home, None, file), Some(public));
            assert_eq!(locate(&home, Some(&exe), file), Some(local.clone()));
            std::fs::remove_file(local).unwrap();
            assert_eq!(locate(&home, Some(&exe), file), None);
        }
        std::fs::remove_dir_all(home).unwrap();
    }

    #[test]
    fn reject_foreign_executable_and_escape() {
        let (home, _) = fixture("other");
        assert_eq!(
            locate(
                &home,
                Some(Path::new("/other/bin/elysium-desktop")),
                FILES[0]
            ),
            None
        );
        assert_eq!(locate(&home, None, "../app/bin/elysium-desktop"), None);
        std::fs::remove_dir_all(home).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn reject_script_and_directory_links() {
        let (home, exe) = fixture("redirect");
        let file = home.join("app/plugins/music/serum.py");
        std::fs::remove_file(&file).unwrap();
        std::os::unix::fs::symlink(&exe, file).unwrap();
        assert_eq!(locate(&home, Some(&exe), FILES[1]), None);
        let dir = home.join("plugins/mesh3d");
        std::fs::remove_dir_all(&dir).unwrap();
        std::os::unix::fs::symlink(home.join("app/plugins/mesh3d"), dir).unwrap();
        assert_eq!(locate(&home, None, FILES[0]), None);
        std::fs::remove_dir_all(home).unwrap();
    }
}
