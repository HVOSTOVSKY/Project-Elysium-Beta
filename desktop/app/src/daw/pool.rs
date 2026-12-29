
use rayon::prelude::*;

pub fn no_denormals() {
    #[cfg(target_arch = "x86_64")]
    unsafe {
        let mut csr: u32 = 0;
        std::arch::asm!("stmxcsr [{}]", in(reg) &mut csr, options(nostack));
        csr |= 0x8040;
        std::arch::asm!("ldmxcsr [{}]", in(reg) &csr, options(nostack));
    }
}

thread_local! {
    static AUDIO: std::cell::Cell<bool> = const { std::cell::Cell::new(false) };
}

pub fn mark_audio() {
    AUDIO.with(|a| a.set(true));
}

pub fn is_audio() -> bool {
    AUDIO.with(|a| a.get())
}

thread_local! {
    static RENDER: std::cell::Cell<bool> = const { std::cell::Cell::new(false) };
}

pub fn voices(n: usize, f: impl Fn(usize) + Sync + Send) {
    if n > 1 && RENDER.with(|r| r.get()) {
        (0..n).into_par_iter().for_each(f);
    } else {
        (0..n).for_each(f);
    }
}

pub struct Pool {
    workers: Option<rayon::ThreadPool>,
}

impl Pool {
    pub fn new(extra: usize) -> Pool {
        Self::build(extra, true)
    }

    pub fn offline(extra: usize) -> Pool {
        Self::build(extra, false)
    }

    fn build(extra: usize, audio: bool) -> Self {
        if extra == 0 {
            return Self { workers: None };
        }
        let workers = rayon::ThreadPoolBuilder::new()
            .num_threads(extra + 1)
            .thread_name(|i| format!("ely-render-{i}"))
            .start_handler(move |_| {
                no_denormals();
                if audio {
                    mark_audio();
                }
                RENDER.with(|r| r.set(true));
            })
            .build()
            .map_err(|e| eprintln!("Эвтерпа: рендер в одном потоке, {e}"))
            .ok();
        Self { workers }
    }

    pub fn offline_for_machine() -> Pool {
        let cores = std::thread::available_parallelism()
            .map(|n| n.get())
            .unwrap_or(1);
        Pool::offline(cores.saturating_sub(1).clamp(1, 16) - 1)
    }

    pub fn with(threads: u32) -> Pool {
        if threads == 0 {
            return Pool::for_machine();
        }
        Pool::new(threads.clamp(1, 16) as usize - 1)
    }

    pub fn for_machine() -> Pool {
        let cores = std::thread::available_parallelism()
            .map(|n| n.get())
            .unwrap_or(1);
        let want = std::env::var("ELY_RENDER_THREADS")
            .ok()
            .and_then(|v| v.parse::<usize>().ok())
            .unwrap_or(cores.saturating_sub(1));
        Pool::new(want.clamp(1, 16) - 1)
    }

    pub fn threads(&self) -> usize {
        self.workers
            .as_ref()
            .map_or(0, |w| w.current_num_threads() - 1)
    }

    pub fn run(&mut self, n: usize, f: &(dyn Fn(usize) + Sync)) {
        if n == 0 {
            return;
        }
        if let Some(workers) = &self.workers {
            workers.install(|| (0..n).into_par_iter().with_max_len(1).for_each(f));
        } else {
            (0..n).for_each(f);
        }
    }
}

pub struct Disjoint<T>(*mut T, usize);
unsafe impl<T: Send> Sync for Disjoint<T> {}

impl<T> Disjoint<T> {
    pub fn new(items: &mut [T]) -> Self {
        Disjoint(items.as_mut_ptr(), items.len())
    }
    #[allow(clippy::mut_from_ref)]
    pub unsafe fn get(&self, i: usize) -> &mut T {
        assert!(i < self.1);
        unsafe { &mut *self.0.add(i) }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::Mutex;
    use std::sync::atomic::{AtomicUsize, Ordering};

    #[test]
    fn simultaneous_chords_share_the_engine_threads() {
        let mut pool = Pool::new(3);
        let hits = [const { AtomicUsize::new(0) }; 48];
        let seen = Mutex::new(std::collections::HashSet::new());
        pool.run(3, &|channel| {
            voices(16, |voice| {
                assert!(is_audio());
                hits[channel * 16 + voice].fetch_add(1, Ordering::Relaxed);
                seen.lock().unwrap().insert(std::thread::current().id());
                std::thread::sleep(std::time::Duration::from_millis(1));
            });
        });
        assert!(hits.iter().all(|h| h.load(Ordering::Relaxed) == 1));
        assert!((2..=4).contains(&seen.lock().unwrap().len()));
    }

    #[test]
    fn offline_workers_are_not_audio_threads() {
        let mut pool = Pool::offline(3);
        let seen = AtomicUsize::new(0);
        for _ in 0..50 {
            pool.run(16, &|_| {
                std::thread::sleep(std::time::Duration::from_micros(300));
                if is_audio() {
                    seen.fetch_add(1, Ordering::Relaxed);
                }
            });
        }
        assert_eq!(seen.load(Ordering::Relaxed), 0);
        let mut live = Pool::new(3);
        live.run(64, &|_| {
            std::thread::sleep(std::time::Duration::from_millis(2));
            if is_audio() {
                seen.fetch_add(1, Ordering::Relaxed);
            }
        });
        assert!(seen.load(Ordering::Relaxed) > 0, "живой пул — звуковой");
    }

    #[test]
    fn every_task_runs_once_across_many_rounds() {
        let mut pool = Pool::new(3);
        let mut hits = vec![0u32; 37];
        for _ in 0..2_000 {
            let d = Disjoint::new(&mut hits);
            pool.run(37, &|i| unsafe { *d.get(i) += 1 });
        }
        assert!(hits.iter().all(|&h| h == 2_000), "{hits:?}");
    }

    #[test]
    fn heavy_tasks_spread_over_threads() {
        let mut pool = Pool::new(3);
        let seen = Mutex::new(std::collections::HashSet::new());
        pool.run(8, &|_| {
            seen.lock().unwrap().insert(std::thread::current().id());
            std::thread::sleep(std::time::Duration::from_millis(20));
        });
        assert!(seen.lock().unwrap().len() >= 2, "всё сделал один поток");
    }
}
