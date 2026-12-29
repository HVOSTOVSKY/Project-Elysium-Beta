// Native clipboard for the editor and chat outside Wayland.
pub mod dnd {
    pub fn parse_uris(text: &str) -> Vec<std::path::PathBuf> {
        text.lines()
            .filter_map(|line| url::Url::parse(line).ok()?.to_file_path().ok())
            .collect()
    }
}

pub mod rich {
    use arboard::{Clipboard, ImageData};
    use image::{ImageEncoder, codecs::png::PngEncoder};
    use std::sync::Mutex;

    const IRIS: &str = "application/x-elysium-iris";
    struct Selection {
        width: usize,
        pixels: Vec<u8>,
        nodes: Vec<u8>,
    }
    static SELECTION: Mutex<Option<Selection>> = Mutex::new(None);

    pub fn store(items: Vec<(String, Vec<u8>)>) -> Result<(), String> {
        let mut clipboard = Clipboard::new().map_err(|e| e.to_string())?;
        let source = items
            .iter()
            .find(|(mime, _)| mime.starts_with("image/"))
            .ok_or("No image")?;
        let image = image::load_from_memory(&source.1)
            .map_err(|e| e.to_string())?
            .into_rgba8();
        let (width, height) = (image.width() as usize, image.height() as usize);
        let pixels = image.into_raw();
        let mut local = SELECTION.lock().unwrap();
        clipboard
            .set_image(ImageData {
                width,
                height,
                bytes: pixels.as_slice().into(),
            })
            .map_err(|e| e.to_string())?;
        *local = items
            .into_iter()
            .find(|(mime, _)| mime == IRIS)
            .map(|(_, nodes)| Selection {
                width,
                pixels,
                nodes,
            });
        Ok(())
    }

    pub fn load(prefs: &[&str]) -> Result<(String, Vec<u8>), String> {
        let mut clipboard = Clipboard::new().map_err(|e| e.to_string())?;
        if prefs.contains(&"image/png")
            && let Ok(image) = clipboard.get_image()
        {
            if prefs.contains(&IRIS)
                && let Some(local) = SELECTION.lock().unwrap().as_ref()
                && local.width == image.width
                && local.pixels.as_slice() == image.bytes.as_ref()
            {
                return Ok((IRIS.into(), local.nodes.clone()));
            }
            let mut data = Vec::new();
            PngEncoder::new(&mut data)
                .write_image(
                    &image.bytes,
                    image.width as u32,
                    image.height as u32,
                    image::ExtendedColorType::Rgba8,
                )
                .map_err(|e| e.to_string())?;
            return Ok(("image/png".into(), data));
        }
        if prefs.contains(&"text/uri-list")
            && let Ok(paths) = clipboard.get().file_list()
        {
            let list = paths
                .iter()
                .filter_map(|path| url::Url::from_file_path(path).ok())
                .map(String::from)
                .collect::<Vec<_>>()
                .join("\r\n");
            if !list.is_empty() {
                return Ok(("text/uri-list".into(), list.into_bytes()));
            }
        }
        if prefs.contains(&"text/plain")
            && let Ok(text) = clipboard.get_text()
        {
            return Ok(("text/plain".into(), text.into_bytes()));
        }
        Err("Clipboard format unavailable".into())
    }
}
