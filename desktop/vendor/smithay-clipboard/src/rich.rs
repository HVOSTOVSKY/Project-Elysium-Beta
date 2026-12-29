//! Elysium clipboard support for images, files and application data.
//!
//! Slint uses its own `Clipboard` for text. These functions share the same
//! worker to list formats, read an image or file list, and publish multiple
//! representations such as a PNG for other applications alongside the native
//! node format.

use std::io::{Error, Result};
use std::sync::{Mutex, OnceLock, mpsc};
use std::time::Duration;

use sctk::reexports::calloop::channel::Sender;

use crate::worker::Command;

static WORKER: OnceLock<Mutex<Sender<Command>>> = OnceLock::new();

pub(crate) fn attach(tx: Sender<Command>) {
    let _ = WORKER.set(Mutex::new(tx));
}

fn send(cmd: Command) -> Result<()> {
    let w = WORKER.get().ok_or_else(|| Error::other("буфер обмена не подключён"))?;
    w.lock().unwrap_or_else(|e| e.into_inner()).send(cmd).map_err(|_| Error::other("буфер обмена не отвечает"))
}

/// List offered types. An empty result can also mean the window lacks focus.
pub fn offered() -> Vec<String> {
    let (tx, rx) = mpsc::channel();
    if send(Command::Offered(tx)).is_err() {
        return Vec::new();
    }
    rx.recv_timeout(Duration::from_millis(500)).unwrap_or_default()
}

/// Read the first available type in preference order.
pub fn load(prefs: &[&str]) -> Result<(String, Vec<u8>)> {
    let (tx, rx) = mpsc::channel();
    send(Command::LoadMime(prefs.iter().map(|s| s.to_string()).collect(), tx))?;
    rx.recv_timeout(Duration::from_secs(5)).map_err(|_| Error::other("буфер обмена не ответил"))?
}

/// Publish (MIME type, bytes) pairs to the clipboard.
pub fn store(items: Vec<(String, Vec<u8>)>) -> Result<()> {
    send(Command::StoreMimes(items))
}
