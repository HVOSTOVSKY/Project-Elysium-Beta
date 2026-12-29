
pub mod anim;
mod assets;
pub mod assist;
pub mod brush;
pub mod canvas;
pub mod components;
pub mod doc;
pub mod export;
pub mod geom;
pub mod history;
pub mod raster;
pub mod render;
mod save;
pub mod shapes;
pub mod ui;

fn embedded_fonts() -> &'static [&'static [u8]] {
    &[
        include_bytes!("../../assets/fonts/Comfortaa.ttf"),
        include_bytes!("../../assets/fonts/Cormorant.ttf"),
        include_bytes!("../../assets/fonts/Exo2.ttf"),
        include_bytes!("../../assets/fonts/Onest-Bold.ttf"),
        include_bytes!("../../assets/fonts/Onest-Medium.ttf"),
        include_bytes!("../../assets/fonts/Onest-Regular.ttf"),
        include_bytes!("../../assets/fonts/Onest-SemiBold.ttf"),
        include_bytes!("../../assets/fonts/PT_Serif-Web-Bold.ttf"),
        include_bytes!("../../assets/fonts/PT_Serif-Web-BoldItalic.ttf"),
        include_bytes!("../../assets/fonts/PT_Serif-Web-Italic.ttf"),
        include_bytes!("../../assets/fonts/PT_Serif-Web-Regular.ttf"),
        include_bytes!("../../assets/fonts/PlayfairDisplay-Medium.ttf"),
        include_bytes!("../../assets/fonts/PlayfairDisplay-Regular.ttf"),
        include_bytes!("../../assets/fonts/PlayfairDisplay-SemiBold.ttf"),
        include_bytes!("../../assets/fonts/PressStart2P-Regular.ttf"),
        include_bytes!("../../assets/fonts/RubikMonoOne-Regular.ttf"),
        include_bytes!("../../assets/fonts/RuslanDisplay-Regular.ttf"),
        include_bytes!("../../assets/fonts/RussoOne-Regular.ttf"),
        include_bytes!("../../assets/fonts/TenorSans-Regular.ttf"),
    ]
}

fn font_dirs() -> Vec<std::path::PathBuf> {
    use std::{env, path::PathBuf};
    let mut dirs = Vec::new();
    if let Some(path) = env::var_os("ELY_FONTS") {
        dirs.extend(env::split_paths(&path).filter(|p| p.is_absolute()));
    }
    if let Ok(exe) = env::current_exe() {
        if let Some(dir) = exe.parent() {
            dirs.push(dir.join("fonts"));
        }
    }
    if cfg!(windows) {
        for (root, sub) in [
            ("WINDIR", "Fonts"),
            ("LOCALAPPDATA", "Microsoft/Windows/Fonts"),
        ] {
            if let Some(path) = env::var_os(root) {
                dirs.push(PathBuf::from(path).join(sub));
            }
        }
    } else if cfg!(target_os = "macos") {
        dirs.extend(["/System/Library/Fonts", "/Library/Fonts"].map(PathBuf::from));
        if let Some(home) = env::var_os("HOME") {
            dirs.push(PathBuf::from(home).join("Library/Fonts"));
        }
    } else {
        if let Some(home) = env::var_os("HOME") {
            let home = PathBuf::from(home);
            let local = env::var_os("XDG_DATA_HOME")
                .map(PathBuf::from)
                .filter(|p| p.is_absolute())
                .unwrap_or_else(|| home.join(".local/share"));
            dirs.extend([local.join("fonts"), home.join(".fonts")]);
        }
        let roots =
            env::var_os("XDG_DATA_DIRS").unwrap_or_else(|| "/usr/local/share:/usr/share".into());
        dirs.extend(
            env::split_paths(&roots)
                .filter(|p| p.is_absolute())
                .map(|p| p.join("fonts")),
        );
    }
    dirs
}

#[test]
fn portable_typefaces_cover_preview_and_pdf() {
    let screen = render::fonts();
    let page = export::fonts();
    for family in ["Onest", "PT Serif", "Comfortaa", "Tenor Sans"] {
        assert!(screen.faces().any(|f| f.families.iter().any(|x| x.0 == family)), "{family}");
        assert!(page.faces().any(|f| f.families.iter().any(|x| x.0 == family)), "{family}");
    }
}
