use std::{
    collections::HashMap,
    path::{Path, PathBuf},
    sync::{Arc, LazyLock, Mutex, Weak},
    time::SystemTime,
};

#[derive(PartialEq)]
struct Stamp {
    changed: SystemTime,
    bytes: u64,
    #[cfg(unix)]
    identity: (u64, u64, i64, i64),
}

impl Stamp {
    fn read(path: &Path) -> Option<Self> {
        #[cfg(unix)]
        use std::os::unix::fs::MetadataExt;
        let m = path.metadata().ok()?;
        if !m.is_file() {
            return None;
        }
        Some(Self {
            changed: m.modified().ok()?,
            bytes: m.len(),
            #[cfg(unix)]
            identity: (m.dev(), m.ino(), m.ctime(), m.ctime_nsec()),
        })
    }
}

struct Entry<T> {
    stamp: Stamp,
    data: Mutex<Weak<T>>,
}

type Index<T> = HashMap<PathBuf, Arc<Entry<T>>>;
pub(super) struct Files<T>(LazyLock<Mutex<Index<T>>>);

impl<T> Files<T> {
    pub(super) const fn new() -> Self {
        Self(LazyLock::new(|| Mutex::new(HashMap::new())))
    }

    pub(super) fn get(&self, path: &Path, load: impl FnOnce(&Path) -> Option<T>) -> Option<Arc<T>> {
        let stamp = Stamp::read(path)?;
        let entry = {
            let mut index = self.0.lock().ok()?;
            if let Some(hit) = index.get(path).filter(|e| e.stamp == stamp) {
                Arc::clone(hit)
            } else {
                if index.len() >= 64 {
                    index.retain(|_, e| {
                        Arc::strong_count(e) > 1
                            || e.data.try_lock().is_ok_and(|d| d.strong_count() != 0)
                    });
                }
                let next = Arc::new(Entry {
                    stamp,
                    data: Mutex::new(Weak::new()),
                });
                index.insert(path.to_owned(), Arc::clone(&next));
                next
            }
        };
        let mut data = entry.data.lock().ok()?;
        if let Some(hit) = data.upgrade() {
            return Some(hit);
        }
        let decoded = Arc::new(load(path)?);
        if Stamp::read(path)? != entry.stamp {
            return None;
        }
        *data = Arc::downgrade(&decoded);
        Some(decoded)
    }
}

/// Small derived values outlive the decoded audio, but never its file revision.
pub(super) struct Previews<K, V> {
    entries: HashMap<(PathBuf, K), (Stamp, V)>,
    order: std::collections::VecDeque<(PathBuf, K)>,
}

impl<K: Copy + Eq + std::hash::Hash, V: Clone> Previews<K, V> {
    pub(super) fn new() -> Self {
        Self {
            entries: HashMap::new(),
            order: std::collections::VecDeque::new(),
        }
    }

    pub(super) fn get(
        &mut self,
        path: PathBuf,
        range: K,
        load: impl FnOnce() -> Option<V>,
    ) -> Option<V> {
        let stamp = Stamp::read(&path)?;
        let key = (path, range);
        if let Some((saved, value)) = self.entries.get(&key)
            && *saved == stamp
        {
            return Some(value.clone());
        }
        let value = load()?;
        if Stamp::read(&key.0)? != stamp {
            return None;
        }
        if !self.entries.contains_key(&key) {
            if self.order.len() >= 1024
                && let Some(expired) = self.order.pop_front()
            {
                self.entries.remove(&expired);
            }
            self.order.push_back(key.clone());
        }
        self.entries.insert(key, (stamp, value.clone()));
        Some(value)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicUsize, Ordering};

    #[test]
    fn concurrent_requests_decode_once_and_unrelated_paths_progress() {
        let files = Files::new();
        let calls = AtomicUsize::new(0);
        let path = std::env::current_exe().unwrap();
        let other = std::env::temp_dir().join(format!("ely-cache-{}-parallel", std::process::id()));
        std::fs::write(&other, [1]).unwrap();
        let handles = std::thread::scope(|scope| {
            let jobs: Vec<_> = (0..8)
                .map(|_| {
                    scope.spawn(|| {
                        files
                            .get(&path, |_| {
                                calls.fetch_add(1, Ordering::Relaxed);
                                assert_eq!(*files.get(&other, |_| Some(5)).unwrap(), 5);
                                Some(9)
                            })
                            .unwrap()
                    })
                })
                .collect();
            jobs.into_iter()
                .map(|job| job.join().unwrap())
                .collect::<Vec<_>>()
        });
        std::fs::remove_file(other).unwrap();
        assert_eq!(calls.load(Ordering::Relaxed), 1);
        assert!(handles.iter().all(|v| Arc::ptr_eq(v, &handles[0])));
    }

    #[test]
    fn file_changed_during_decode_is_not_published() {
        let files = Files::new();
        let path = std::env::temp_dir().join(format!("ely-cache-{}-change", std::process::id()));
        std::fs::write(&path, [1]).unwrap();
        let stale = files.get(&path, |p| {
            std::fs::write(p, [2, 3]).unwrap();
            Some(1)
        });
        assert!(stale.is_none());
        assert_eq!(*files.get(&path, |_| Some(2)).unwrap(), 2);
        std::fs::remove_file(path).unwrap();
    }
}
