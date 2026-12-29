use std::io::Write;
use std::path::Path;

pub(crate) struct Scratch(pub(crate) std::path::PathBuf);

impl Scratch {
    pub(crate) fn beside(path: &Path) -> Result<Self, String> {
        Self::create(path).map_err(|e| e.to_string())
    }

    fn create(path: &Path) -> std::io::Result<Self> {
        use std::sync::atomic::{AtomicU64, Ordering};
        static SERIAL: AtomicU64 = AtomicU64::new(0);
        let parent = path.parent().unwrap_or_else(|| Path::new("."));
        std::fs::create_dir_all(parent)?;
        loop {
            let id = SERIAL.fetch_add(1, Ordering::Relaxed);
            let dir = parent.join(format!(".euterpe-render-{}-{id}", std::process::id()));
            match std::fs::create_dir(&dir) {
                Ok(()) => return Ok(Self(dir)),
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(e) => return Err(e),
            }
        }
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

pub(crate) fn write(path: &Path, bytes: &[u8]) -> std::io::Result<()> {
    let scratch = Scratch::create(path)?;
    let target = scratch.0.join("data");
    let mut file = std::fs::File::create_new(&target)?;
    file.write_all(bytes)?;
    file.sync_all()?;
    drop(file);
    std::fs::rename(target, path)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parallel_writes_publish_only_complete_files() {
        let parent = Scratch::beside(&std::env::temp_dir().join("audio.json")).unwrap();
        let path = parent.0.join("new").join("патч.json");
        let gate = std::sync::Barrier::new(8);
        std::thread::scope(|scope| {
            for i in 1..=8 {
                let gate = &gate;
                let path = &path;
                scope.spawn(move || {
                    let data = vec![i; 65536];
                    gate.wait();
                    write(path, &data).unwrap();
                    let snapshot = std::fs::read(path).unwrap();
                    assert_eq!(snapshot.len(), data.len());
                    assert!(snapshot.iter().all(|&v| v == snapshot[0]));
                });
            }
        });
        assert_eq!(
            std::fs::read_dir(path.parent().unwrap()).unwrap().count(),
            1
        );
    }

    #[test]
    fn failed_rename_cleans_up_and_preserves_destination() {
        let parent = Scratch::beside(&std::env::temp_dir().join("old.json")).unwrap();
        let path = parent.0.join("old.json");
        std::fs::create_dir(&path).unwrap();
        assert!(write(&path, b"cannot replace directory").is_err());
        assert!(path.is_dir());
        assert_eq!(std::fs::read_dir(&parent.0).unwrap().count(), 1);
    }
}
