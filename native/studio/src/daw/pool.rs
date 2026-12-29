//! Pool — DAW.
use std::sync::atomic::{AtomicU64, AtomicUsize, Ordering};
use std::sync::{Arc, Condvar, Mutex};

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

#[derive(Clone, Copy)]
struct Job(*const (dyn Fn(usize) + Sync));
unsafe impl Send for Job {}

struct Shared {
    state: Mutex<Option<(u32, Job, usize)>>,
    wake: Condvar,
    claim: AtomicU64,
    done: AtomicUsize,
    latest: std::sync::atomic::AtomicU32,
}

pub struct Pool {
    shared: Arc<Shared>,
    threads: Vec<std::thread::JoinHandle<()>>,
    round: u32,
}

impl Pool {
    pub fn new(extra: usize) -> Pool {
        Pool::build(extra, true, true)
    }

    pub fn offline(extra: usize) -> Pool {
        Pool::build(extra, true, false)
    }

    pub fn offline_for_machine() -> Pool {
        let cores = std::thread::available_parallelism()
            .map(|n| n.get())
            .unwrap_or(1);
        Pool::offline(cores.saturating_sub(1).clamp(1, 16) - 1)
    }

    pub fn quiet(extra: usize) -> Pool {
        Pool::build(extra, false, true)
    }

    fn build(extra: usize, spin: bool, audio: bool) -> Pool {
        let noop: &'static (dyn Fn(usize) + Sync) = &|_| {};
        let shared = Arc::new(Shared {
            state: Mutex::new(Some((0, Job(noop), 0))),
            wake: Condvar::new(),
            claim: AtomicU64::new(0),
            done: AtomicUsize::new(0),
            latest: std::sync::atomic::AtomicU32::new(0),
        });
        let threads = (0..extra)
            .filter_map(|i| {
                let sh = shared.clone();
                std::thread::Builder::new()
                    .name(format!("ely-render-{i}"))
                    .spawn(move || worker(&sh, spin, audio))
                    .ok()
            })
            .collect();
        Pool {
            shared,
            threads,
            round: 0,
        }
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
        self.threads.len()
    }

    pub fn run(&mut self, n: usize, f: &(dyn Fn(usize) + Sync)) {
        if n == 0 {
            return;
        }
        if n == 1 || self.threads.is_empty() {
            for i in 0..n {
                f(i);
            }
            return;
        }
        self.round = self.round.wrapping_add(1);
        let round = self.round;
        self.shared.done.store(0, Ordering::SeqCst);
        self.shared
            .claim
            .store(u64::from(round) << 32, Ordering::SeqCst);

        let job = Job(unsafe {
            std::mem::transmute::<
                *const (dyn Fn(usize) + Sync + '_),
                *const (dyn Fn(usize) + Sync + 'static),
            >(f)
        });
        {
            let mut st = self.shared.state.lock().unwrap_or_else(|e| e.into_inner());
            *st = Some((round, job, n));
        }
        self.shared.latest.store(round, Ordering::Release);
        self.shared.wake.notify_all();
        let mut mine = 0;
        while let Some(i) = take(&self.shared, round, n) {
            f(i);
            mine += 1;
        }
        self.shared.done.fetch_add(mine, Ordering::AcqRel);
        let mut spins = 0u32;
        while self.shared.done.load(Ordering::Acquire) < n {
            spins += 1;
            if spins < 2_000 {
                std::hint::spin_loop();
            } else {
                std::thread::yield_now();
            }
        }
    }
}

fn take(sh: &Shared, round: u32, n: usize) -> Option<usize> {
    let mut cur = sh.claim.load(Ordering::Acquire);
    loop {
        if (cur >> 32) as u32 != round || (cur & 0xffff_ffff) as usize >= n {
            return None;
        }
        match sh
            .claim
            .compare_exchange_weak(cur, cur + 1, Ordering::AcqRel, Ordering::Acquire)
        {
            Ok(_) => return Some((cur & 0xffff_ffff) as usize),
            Err(now) => cur = now,
        }
    }
}

fn worker(sh: &Shared, spin: bool, audio: bool) {
    no_denormals();
    if audio {
        mark_audio();
    }
    let mut seen = 0u32;
    loop {
        let mut spins = 0u32;
        while spin && sh.latest.load(Ordering::Acquire) == seen && spins < 20_000 {
            std::hint::spin_loop();
            spins += 1;
        }
        let (round, job, n) = {
            let mut st = sh.state.lock().unwrap_or_else(|e| e.into_inner());
            loop {
                match *st {
                    None => return,
                    Some((g, job, n)) if g != seen => break (g, job, n),
                    _ => st = sh.wake.wait(st).unwrap_or_else(|e| e.into_inner()),
                }
            }
        };
        seen = round;
        let mut mine = 0;
        while let Some(i) = take(sh, round, n) {
            unsafe { (*job.0)(i) };
            mine += 1;
        }
        if mine > 0 {
            sh.done.fetch_add(mine, Ordering::AcqRel);
        }
    }
}

impl Drop for Pool {
    fn drop(&mut self) {
        *self.shared.state.lock().unwrap_or_else(|e| e.into_inner()) = None;
        self.shared.wake.notify_all();
        for t in self.threads.drain(..) {
            let _ = t.join();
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
