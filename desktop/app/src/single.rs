use std::io::{self, Read, Write};
#[cfg(unix)]
use std::os::unix::fs::PermissionsExt;
#[cfg(unix)]
use std::os::unix::net::{UnixListener, UnixStream};
#[cfg(unix)]
use std::path::PathBuf;
use std::time::Duration;

const MAX_DRAFT: usize = 16_384;

#[cfg(unix)]
fn path() -> PathBuf {
    let dir = std::env::var("XDG_RUNTIME_DIR")
        .map(PathBuf::from)
        .unwrap_or_else(|_| std::env::temp_dir());
    use std::hash::{Hash, Hasher};
    let mut hash = std::collections::hash_map::DefaultHasher::new();
    crate::profile::root().hash(&mut hash);
    dir.join(format!("elysium-public-{:016x}.sock", hash.finish()))
}

#[cfg(unix)]
pub fn handoff(draft: Option<&str>) -> io::Result<bool> {
    let mut peer = match UnixStream::connect(path()) {
        Ok(peer) => peer,
        Err(e)
            if matches!(
                e.kind(),
                io::ErrorKind::NotFound | io::ErrorKind::ConnectionRefused
            ) =>
        {
            return Ok(false);
        }
        Err(e) => return Err(e),
    };
    peer.set_read_timeout(Some(Duration::from_secs(3)))?;
    if let Some(text) = draft {
        peer.write_all(b"draft\n")?;
        peer.write_all(text.as_bytes())?;
        peer.shutdown(std::net::Shutdown::Write)?;
        let mut ack = [0; 2];
        peer.read_exact(&mut ack)?;
        if &ack != b"ok" {
            return Err(io::Error::other("Элизиум не принял черновик"));
        }
    } else {
        peer.write_all(b"show")?;
    }
    Ok(true)
}

pub fn read_draft(reader: impl Read) -> io::Result<String> {
    let mut text = String::new();
    reader
        .take((MAX_DRAFT + 1) as u64)
        .read_to_string(&mut text)?;
    if text.trim().is_empty() || text.len() > MAX_DRAFT {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "Пустой или слишком длинный черновик",
        ));
    }
    Ok(text)
}

fn request(mut reader: impl Read) -> io::Result<Option<String>> {
    let mut verb = [0; 4];
    reader.read_exact(&mut verb)?;
    if &verb == b"show" {
        return Ok(None);
    }
    let mut end = [0; 2];
    if &verb == b"draf" {
        reader.read_exact(&mut end)?;
        if &end == b"t\n" {
            return read_draft(reader).map(Some);
        }
    }
    Err(io::Error::new(
        io::ErrorKind::InvalidData,
        "Неизвестная команда окна",
    ))
}

#[cfg(unix)]
pub fn listen(weak: slint::Weak<crate::AppWindow>) {
    let p = path();
    let _ = std::fs::remove_file(&p);
    let Ok(l) = UnixListener::bind(&p) else {
        return;
    };
    if std::fs::set_permissions(&p, std::fs::Permissions::from_mode(0o600)).is_err() {
        return;
    }
    std::thread::Builder::new()
        .name("ely-single".into())
        .spawn(move || {
            for s in l.incoming().flatten() {
                let mut s = s;
                let _ = s.set_read_timeout(Some(Duration::from_secs(2)));
                let _ = s.set_write_timeout(Some(Duration::from_secs(2)));
                if let Ok(draft) = request(&mut s) {
                    let acknowledge = draft.is_some();
                    let queued = enqueue(&weak, draft);
                    if acknowledge && queued {
                        let _ = s.write_all(b"ok");
                    }
                }
            }
        })
        .ok();
}

fn enqueue(weak: &slint::Weak<crate::AppWindow>, draft: Option<String>) -> bool {
    weak.upgrade_in_event_loop(move |app| {
        use slint::ComponentHandle;
        let _ = app.show();
        app.window().set_minimized(false);
        if let Some(text) = draft {
            app.set_page(1);
            app.invoke_append_draft(crate::s(text));
        }
    })
    .is_ok()
}

#[cfg(any(windows, test))]
mod local;
#[cfg(windows)]
pub use local::{handoff, listen};

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn accepts_only_bounded_utf8_drafts_and_the_existing_show_command() {
        assert_eq!(request(&b"show"[..]).unwrap(), None);
        assert_eq!(
            request("draft\nМесто в игре\nи вопрос".as_bytes()).unwrap(),
            Some("Место в игре\nи вопрос".into())
        );
        assert!(request(&b"draft\n\xff"[..]).is_err());
        assert!(request(&b"draft\n  "[..]).is_err());
        assert!(read_draft(vec![b'x'; MAX_DRAFT + 1].as_slice()).is_err());
    }
}
