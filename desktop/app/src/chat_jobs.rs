
use std::cell::RefCell;
use std::collections::{HashSet, VecDeque};

#[derive(Default)]
struct Jobs {
    revision: i32,
    sending: usize,
    active: HashSet<String>,
    recent: VecDeque<String>,
}

impl Jobs {
    fn begin(&mut self) -> i32 {
        self.sending += 1;
        self.revision = self.revision.wrapping_add(1).max(1);
        self.revision
    }

    fn acknowledge(&mut self, id: Option<&str>) -> bool {
        self.sending = self.sending.saturating_sub(1);
        id.is_some_and(|key| {
            !key.is_empty()
                && !self.recent.iter().any(|x| x == key)
                && self.active.insert(key.to_owned())
        })
    }

    fn finish(&mut self, key: &str, completed: bool) {
        if self.active.remove(key) && completed {
            self.recent.push_back(key.to_owned());
            if self.recent.len() > 64 {
                self.recent.pop_front();
            }
        }
    }

    fn busy(&self) -> bool {
        self.sending != 0 || !self.active.is_empty()
    }
}

thread_local! {
    static JOBS: RefCell<Jobs> = RefCell::default();
}

pub fn revision() -> i32 {
    JOBS.with_borrow(|jobs| jobs.revision)
}

pub fn busy() -> bool {
    JOBS.with_borrow(Jobs::busy)
}

pub fn begin(app: &crate::AppWindow) -> i32 {
    let ticket = JOBS.with_borrow_mut(Jobs::begin);
    app.set_thinking(true);
    ticket
}

pub fn acknowledge(app: &crate::AppWindow, id: Option<&str>) -> bool {
    let observe = JOBS.with_borrow_mut(|jobs| jobs.acknowledge(id));
    update(app);
    observe
}

pub fn finish(app: &crate::AppWindow, id: &str, completed: bool) {
    JOBS.with_borrow_mut(|jobs| jobs.finish(id, completed));
    update(app);
}

fn update(app: &crate::AppWindow) {
    let busy = JOBS.with_borrow(Jobs::busy);
    app.set_thinking(busy);
    if !busy {
        app.set_step(crate::s(""));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn new_turn_during_previous_completion_is_observed() {
        let mut jobs = Jobs::default();
        let a = jobs.begin();
        assert!(jobs.acknowledge(Some("A")));
        let b = jobs.begin();
        assert_ne!(a, b);
        jobs.finish("A", true);
        assert!(jobs.busy());
        assert!(jobs.acknowledge(Some("B")));
        jobs.finish("B", true);
        assert!(!jobs.busy());
    }

    #[test]
    fn concurrent_note_and_late_ack_never_repeat_a_reply() {
        let mut jobs = Jobs::default();
        jobs.begin();
        jobs.begin();
        jobs.begin();
        assert!(jobs.acknowledge(Some("A")));
        assert!(!jobs.acknowledge(Some("A")));
        jobs.finish("A", true);
        assert!(!jobs.acknowledge(Some("A")));
        assert!(!jobs.busy());
    }

    #[test]
    fn rejected_send_and_interrupted_observer_do_not_block_retry() {
        let mut jobs = Jobs::default();
        jobs.begin();
        assert!(jobs.acknowledge(Some("A")));
        jobs.begin();
        assert!(!jobs.acknowledge(None));
        assert!(jobs.busy());
        jobs.finish("A", false);
        assert!(!jobs.busy());
        jobs.begin();
        assert!(jobs.acknowledge(Some("A")));
    }
}
