//! File drops for Elysium.
//!
//! KWin sends drag events to the first wl_data_device owned by the client.
//! Slint creates that device for the clipboard. Accept text/uri-list here,
//! read the pipe on a worker thread and queue the files until the window
//! collects them with `take_drops()`.

use std::io::Read;
use std::path::PathBuf;
use std::sync::Mutex;

use sctk::data_device_manager::data_device::DataDeviceData;
use sctk::reexports::client::Proxy;
use sctk::reexports::client::protocol::wl_data_device::WlDataDevice;
use sctk::reexports::client::protocol::wl_data_device_manager::DndAction;

const URIS: &str = "text/uri-list";

/// Dropped paths and location in logical surface pixels.
pub type Drop = (Vec<PathBuf>, f64, f64);

static DROPS: Mutex<Vec<Drop>> = Mutex::new(Vec::new());

/// Return all queued drops when the window polls.
pub fn take_drops() -> Vec<Drop> {
    std::mem::take(&mut *DROPS.lock().unwrap_or_else(|e| e.into_inner()))
}

fn has_files(offer: &sctk::data_device_manager::data_offer::DragOffer) -> bool {
    offer.with_mime_types(|m| m.iter().any(|x| x == URIS))
}

pub(crate) fn enter(device: &WlDataDevice) {
    let Some(offer) = device.data::<DataDeviceData>().and_then(DataDeviceData::drag_offer) else { return };
    let files = has_files(&offer);
    offer.accept_mime_type(offer.serial, files.then(|| URIS.to_string()));
    if files {
        offer.set_actions(DndAction::Copy, DndAction::Copy);
    }
}

pub(crate) fn dropped(device: &WlDataDevice) {
    let Some(offer) = device.data::<DataDeviceData>().and_then(DataDeviceData::drag_offer) else { return };
    if !has_files(&offer) {
        return;
    }
    let (x, y) = (offer.x, offer.y);
    if let Ok(mut pipe) = offer.receive(URIS.to_string()) {
        // The source writes on request. Keep the blocking read off the event thread.
        std::thread::spawn(move || {
            let mut text = String::new();
            let _ = pipe.read_to_string(&mut text);
            let files = parse_uris(&text);
            if !files.is_empty() {
                DROPS.lock().unwrap_or_else(|e| e.into_inner()).push((files, x, y));
            }
        });
    }
    // SCTK destroys the offer on the next enter event. Just signal completion here.
    if offer.inner().version() >= 3 {
        offer.finish();
    }
}

/// Decode percent escapes in a list of file URIs and return the local paths.
pub fn parse_uris(text: &str) -> Vec<PathBuf> {
    text.lines().map(str::trim).filter(|l| !l.is_empty() && !l.starts_with('#'))
        .filter_map(|l| l.strip_prefix("file://")).map(|p| {
            let p = if p.starts_with('/') { p } else { p.find('/').map(|i| &p[i..]).unwrap_or(p) };
            let raw = p.as_bytes();
            let mut bytes = Vec::with_capacity(raw.len());
            let mut i = 0;
            while i < raw.len() {
                if raw[i] == b'%' && i + 2 < raw.len() {
                    if let Ok(b) = u8::from_str_radix(&p[i + 1..i + 3], 16) {
                        bytes.push(b);
                        i += 3;
                        continue;
                    }
                }
                bytes.push(raw[i]);
                i += 1;
            }
            PathBuf::from(String::from_utf8_lossy(&bytes).to_string())
        }).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn uri_list_decodes_paths() {
        let got = parse_uris("# c\r\nfile:///example/u/%D0%9C%D1%83%D0%B7%D1%8B%D0%BA%D0%B0/a%20b.wav\r\nfile://host/tmp/x.mp3\r\n");
        assert_eq!(got, vec![PathBuf::from("/example/u/Музыка/a b.wav"), PathBuf::from("/tmp/x.mp3")]);
    }
}
