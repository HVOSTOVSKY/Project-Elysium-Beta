// A quiet home page needs one still frame. Other pages never need a warm-up frame.
#[derive(Default)]
pub(crate) struct Visibility {
    covered: std::cell::Cell<bool>,
}

impl Visibility {
    pub fn covered(&self, value: bool) {
        self.covered.set(value);
    }

    pub fn exposed(&self, visible: bool, minimized: bool) -> bool {
        visible && !minimized && !self.covered.get()
    }

    pub fn needs_frame(&self, home: bool, splash: bool, quiet: bool, has_frame: bool) -> bool {
        home && !splash && (!quiet || !has_frame)
    }
}

#[cfg(test)]
mod tests {
    use super::Visibility;

    #[test]
    fn hidden_root_and_inactive_pages_never_warm_up() {
        let window = Visibility::default();
        assert!(!window.exposed(false, false));
        assert!(!window.exposed(true, true));
        assert!(!window.needs_frame(false, false, false, false));
        assert!(!window.needs_frame(true, true, false, false));
    }

    #[test]
    fn restore_resumes_motion_but_quiet_reuses_the_still() {
        let window = Visibility::default();
        window.covered(true);
        assert!(!window.exposed(true, false));
        window.covered(false);
        assert!(window.exposed(true, false));
        assert!(window.needs_frame(true, false, true, false));
        assert!(!window.needs_frame(true, false, true, true));
        assert!(window.needs_frame(true, false, false, true));
    }
}
