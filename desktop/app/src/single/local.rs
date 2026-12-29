// Per-profile single-instance handoff for Windows.
use super::{Duration, Read, Write, io, request};
use std::fs::File;
use std::net::{Ipv4Addr, TcpListener, TcpStream};
use std::path::Path;

struct Owner {
    _lock: File,
    server: TcpListener,
    keys: [u8; 32],
}

fn configure(peer: &TcpStream) -> io::Result<()> {
    peer.set_read_timeout(Some(Duration::from_secs(3)))?;
    peer.set_write_timeout(Some(Duration::from_secs(3)))
}

fn verify(peer: &mut TcpStream, expected: &[u8]) -> io::Result<()> {
    let mut got = [0; 16];
    peer.read_exact(&mut got)?;
    if got != expected {
        return Err(io::ErrorKind::PermissionDenied.into());
    }
    Ok(())
}

fn acquire(profile: &Path, draft: Option<&str>) -> io::Result<Option<Owner>> {
    std::fs::create_dir_all(profile)?;
    let lock = File::options()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .open(profile.join("window.lock"))?;
    let endpoint = profile.join("window.endpoint");
    match lock.try_lock() {
        Ok(()) => {
            let server = TcpListener::bind((Ipv4Addr::LOCALHOST, 0))?;
            let mut keys = [0; 32];
            getrandom::fill(&mut keys).map_err(|_| io::Error::other("window nonce"))?;
            let mut data = Vec::from(server.local_addr()?.port().to_be_bytes());
            data.extend_from_slice(&keys);
            std::fs::write(endpoint, data)?;
            Ok(Some(Owner {
                _lock: lock,
                server,
                keys,
            }))
        }
        Err(std::fs::TryLockError::Error(e)) => Err(e),
        Err(std::fs::TryLockError::WouldBlock) => {
            for _ in 0..30 {
                if let Ok(info) = std::fs::read(&endpoint)
                    && info.len() == 34
                    && let Ok(mut peer) = TcpStream::connect_timeout(
                        &(Ipv4Addr::LOCALHOST, u16::from_be_bytes([info[0], info[1]])).into(),
                        Duration::from_millis(150),
                    )
                {
                    configure(&peer)?;
                    peer.write_all(&info[2..18])?;
                    verify(&mut peer, &info[18..])?;
                    if let Some(text) = draft {
                        peer.write_all(b"draft\n")?;
                        peer.write_all(text.as_bytes())?;
                    } else {
                        peer.write_all(b"show")?;
                    }
                    peer.shutdown(std::net::Shutdown::Write)?;
                    let mut ack = [0; 2];
                    peer.read_exact(&mut ack)?;
                    if &ack == b"ok" {
                        return Ok(None);
                    }
                    return Err(io::ErrorKind::InvalidData.into());
                }
                std::thread::sleep(Duration::from_millis(50));
            }
            Err(io::ErrorKind::TimedOut.into())
        }
    }
}

impl Owner {
    fn receive(&self, enqueue: impl FnOnce(Option<String>) -> bool) -> io::Result<()> {
        let (mut peer, _) = self.server.accept()?;
        configure(&peer)?;
        verify(&mut peer, &self.keys[..16])?;
        peer.write_all(&self.keys[16..])?;
        if enqueue(request(&mut peer)?) {
            peer.write_all(b"ok")?;
        }
        Ok(())
    }
}

#[cfg(windows)]
static OWNER: std::sync::Mutex<Option<Owner>> = std::sync::Mutex::new(None);

#[cfg(windows)]
pub fn handoff(draft: Option<&str>) -> io::Result<bool> {
    let Some(owner) = acquire(&crate::profile::root(), draft)? else {
        return Ok(true);
    };
    *OWNER.lock().unwrap() = Some(owner);
    Ok(false)
}

#[cfg(windows)]
pub fn listen(weak: slint::Weak<crate::AppWindow>) {
    if let Some(owner) = OWNER.lock().unwrap().take() {
        std::thread::spawn(move || {
            loop {
                if owner.receive(|draft| super::enqueue(&weak, draft)).is_err() {
                    std::thread::sleep(Duration::from_millis(50));
                }
            }
        });
    }
}

#[test]
fn handoff_requires_profile_keys_and_acknowledgement() {
    let dir = std::env::temp_dir().join(format!("ely-window-{}", std::process::id()));
    let owner = acquire(&dir, None).unwrap().unwrap();
    let mut stranger = TcpStream::connect(owner.server.local_addr().unwrap()).unwrap();
    stranger.write_all(&[0; 16]).unwrap();
    assert_eq!(
        owner.receive(|_| panic!()).unwrap_err().kind(),
        io::ErrorKind::PermissionDenied
    );
    let thread = std::thread::spawn(move || {
        owner
            .receive(|draft| draft.as_deref() == Some("東京"))
            .unwrap();
        owner.receive(|_| false).unwrap();
    });
    assert!(acquire(&dir, Some("東京")).unwrap().is_none());
    assert!(acquire(&dir, None).is_err());
    thread.join().unwrap();
    assert!(acquire(&dir, None).unwrap().is_some());
    std::fs::remove_file(dir.join("window.lock")).unwrap();
    std::fs::remove_file(dir.join("window.endpoint")).unwrap();
    std::fs::remove_dir(dir).unwrap();
}
