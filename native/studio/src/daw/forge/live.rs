//! Live — DAW.
use std::collections::HashMap;
use std::sync::{Mutex, OnceLock};

use super::mods::LFOS;

#[derive(Clone, Copy, Debug, Default)]
pub struct Snap {
    pub lfo: [(f32, f32); LFOS],
    pub pos: [f32; 2],
    pub warp: [f32; 2],
    pub on: bool,
}

fn slots() -> &'static Mutex<HashMap<usize, Snap>> {
    static S: OnceLock<Mutex<HashMap<usize, Snap>>> = OnceLock::new();
    S.get_or_init(|| Mutex::new(HashMap::new()))
}

pub fn put(channel: usize, snap: Snap) {
    if let Ok(mut m) = slots().try_lock() {
        if let Some(s) = m.get_mut(&channel) {
            *s = snap;
        } else {
            m.insert(channel, snap);
        }
    }
}

pub fn get(channel: usize) -> Option<Snap> {
    slots().lock().ok().and_then(|m| m.get(&channel).copied())
}

pub fn clear() {
    if let Ok(mut m) = slots().lock() {
        m.clear();
    }
}
