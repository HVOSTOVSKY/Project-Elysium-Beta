use super::super::deliver::Scratch;
use std::path::{Path, PathBuf};

pub struct Pending<T> {
    scratch: Scratch,
    target: PathBuf,
    data: T,
}

impl<T> Pending<T> {
    pub fn prepare(
        target: PathBuf,
        data: T,
        write: impl FnOnce(&Path, &T) -> Result<(), String>,
    ) -> Result<Self, String> {
        let scratch = Scratch::beside(&target)?;
        let path = scratch.0.join("asset");
        write(&path, &data)?;
        Ok(Self {
            scratch,
            target,
            data,
        })
    }

    pub fn publish(self) -> Result<T, String> {
        std::fs::rename(self.scratch.0.join("asset"), self.target).map_err(|e| e.to_string())?;
        Ok(self.data)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cancelled_or_failed_import_preserves_current_sound() {
        let job = Scratch::beside(&std::env::temp_dir().join("slot.wav")).unwrap();
        let file = job.0.join("slot.wav");
        std::fs::write(&file, b"first").unwrap();
        let start = |value| {
            Pending::prepare(file.clone(), value, |p, v: &&str| {
                std::fs::write(p, v).map_err(|e| e.to_string())
            })
            .unwrap()
        };
        let cancelled = start("cancelled");
        let ready = start("next");
        assert_eq!(std::fs::read(&file).unwrap(), b"first");
        assert_eq!(ready.publish().unwrap(), "next");
        drop(cancelled);
        let failed = Pending::prepare(file.clone(), (), |p, _| {
            std::fs::write(p, b"incomplete").unwrap();
            Err("failed".into())
        });
        assert!(failed.is_err());
        assert_eq!(std::fs::read(file).unwrap(), b"next");
        assert_eq!(std::fs::read_dir(&job.0).unwrap().count(), 1);
    }
}
