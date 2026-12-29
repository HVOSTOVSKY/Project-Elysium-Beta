
use std::sync::{Arc, Mutex};

pub(super) struct Latest<T>(Arc<Mutex<Option<T>>>);

impl<T> Latest<T> {
    pub(super) fn new() -> Self {
        Self(Arc::new(Mutex::new(None)))
    }

    pub(super) fn push(&self, value: T) -> Option<Self> {
        let old = self
            .0
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .replace(value);
        old.is_none().then(|| Self(Arc::clone(&self.0)))
    }

    pub(super) fn take(self) -> Option<T> {
        self.0.lock().unwrap_or_else(|e| e.into_inner()).take()
    }
}

pub(super) fn channel<T>() -> (impl Fn(T), impl Iterator<Item = T>) {
    let pending = Latest::new();
    let (tx, rx) = std::sync::mpsc::channel();
    let send = move |value| {
        if let Some(ticket) = pending.push(value) {
            let _ = tx.send(ticket);
        }
    };
    (send, rx.into_iter().filter_map(Latest::take))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stalled_window_queues_only_one_update_and_gets_the_latest_frame() {
        let frames = Latest::new();
        let first = frames.push(0).unwrap();
        for i in 1..180 {
            assert!(frames.push(i).is_none());
        }
        assert_eq!(first.take(), Some(179));
        let next = frames.push(180).unwrap();
        assert_eq!(next.take(), Some(180));
    }

    #[test]
    fn queued_drafts_are_replaced_before_a_slow_worker_reads() {
        let (send, mut jobs) = channel();
        for i in 0..200 {
            send((i, "a".repeat(500_000)));
        }
        assert_eq!(jobs.next().unwrap().0, 199);
        send((200, String::from("last")));
        drop(send);
        assert_eq!(jobs.next(), Some((200, String::from("last"))));
        assert_eq!(jobs.next(), None);
    }

    #[test]
    fn independent_sessions_never_deliver_each_others_frames() {
        let old = Latest::new().push(100).unwrap();
        let reopened = Latest::new().push(1).unwrap();
        assert_eq!(reopened.take(), Some(1));
        assert_eq!(old.take(), Some(100));
    }
}
