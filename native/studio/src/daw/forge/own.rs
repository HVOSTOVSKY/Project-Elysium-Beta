//! Own — DAW.
use std::collections::HashMap;
use std::sync::Arc;

use super::patch::P;
use super::{analog, chip, drums, fm, lira, oxis, rompler};

pub trait Own: Send {
    fn set(&mut self, given: &HashMap<String, f32>);
    fn note_on(&mut self, key: u8, vel: u8);
    fn note_off(&mut self, _key: u8) {}
    fn all_off(&mut self) {}
    fn kill(&mut self);
    fn set_bpm(&mut self, _bpm: f32) {}
    fn render(&mut self, left: &mut [f32], right: &mut [f32]);
}

impl Own for drums::Kit {
    fn set(&mut self, given: &HashMap<String, f32>) {
        drums::Kit::set(self, given);
    }
    fn note_on(&mut self, key: u8, vel: u8) {
        drums::Kit::note_on(self, key, vel);
    }
    fn kill(&mut self) {
        drums::Kit::kill(self);
    }
    fn render(&mut self, left: &mut [f32], right: &mut [f32]) {
        drums::Kit::render(self, left, right);
    }
}

impl Own for chip::Chip {
    fn set(&mut self, given: &HashMap<String, f32>) {
        chip::Chip::set(self, given);
    }
    fn note_on(&mut self, key: u8, vel: u8) {
        chip::Chip::note_on(self, key, vel);
    }
    fn note_off(&mut self, key: u8) {
        chip::Chip::note_off(self, key);
    }
    fn all_off(&mut self) {
        chip::Chip::all_off(self);
    }
    fn kill(&mut self) {
        chip::Chip::kill(self);
    }
    fn set_bpm(&mut self, bpm: f32) {
        self.bpm = bpm;
    }
    fn render(&mut self, left: &mut [f32], right: &mut [f32]) {
        chip::Chip::render(self, left, right);
    }
}

impl Own for oxis::Oxis {
    fn set(&mut self, given: &HashMap<String, f32>) {
        oxis::Oxis::set(self, given);
    }
    fn note_on(&mut self, key: u8, vel: u8) {
        oxis::Oxis::note_on(self, key, vel);
    }
    fn note_off(&mut self, key: u8) {
        oxis::Oxis::note_off(self, key);
    }
    fn all_off(&mut self) {
        oxis::Oxis::all_off(self);
    }
    fn kill(&mut self) {
        oxis::Oxis::kill(self);
    }
    fn render(&mut self, left: &mut [f32], right: &mut [f32]) {
        oxis::Oxis::render(self, left, right);
    }
}

impl Own for fm::Fm {
    fn set(&mut self, given: &HashMap<String, f32>) {
        fm::Fm::set(self, given);
    }
    fn note_on(&mut self, key: u8, vel: u8) {
        fm::Fm::note_on(self, key, vel);
    }
    fn note_off(&mut self, key: u8) {
        fm::Fm::note_off(self, key);
    }
    fn all_off(&mut self) {
        fm::Fm::all_off(self);
    }
    fn kill(&mut self) {
        fm::Fm::kill(self);
    }
    fn render(&mut self, left: &mut [f32], right: &mut [f32]) {
        fm::Fm::render(self, left, right);
    }
}

impl Own for analog::Analog {
    fn set(&mut self, given: &HashMap<String, f32>) {
        analog::Analog::set(self, given);
    }
    fn note_on(&mut self, key: u8, vel: u8) {
        analog::Analog::note_on(self, key, vel);
    }
    fn note_off(&mut self, key: u8) {
        analog::Analog::note_off(self, key);
    }
    fn all_off(&mut self) {
        analog::Analog::all_off(self);
    }
    fn kill(&mut self) {
        analog::Analog::kill(self);
    }
    fn render(&mut self, left: &mut [f32], right: &mut [f32]) {
        analog::Analog::render(self, left, right);
    }
}

impl Own for lira::Lira {
    fn set(&mut self, given: &HashMap<String, f32>) {
        lira::Lira::set(self, given);
    }
    fn note_on(&mut self, key: u8, vel: u8) {
        lira::Lira::note_on(self, key, vel);
    }
    fn note_off(&mut self, key: u8) {
        lira::Lira::note_off(self, key);
    }
    fn all_off(&mut self) {
        lira::Lira::all_off(self);
    }
    fn kill(&mut self) {
        lira::Lira::kill(self);
    }
    fn render(&mut self, left: &mut [f32], right: &mut [f32]) {
        lira::Lira::render(self, left, right);
    }
}

impl Own for rompler::Orfey {
    fn set(&mut self, given: &HashMap<String, f32>) {
        rompler::Orfey::set(self, given);
    }
    fn note_on(&mut self, key: u8, vel: u8) {
        rompler::Orfey::note_on(self, key, vel);
    }
    fn note_off(&mut self, key: u8) {
        rompler::Orfey::note_off(self, key);
    }
    fn all_off(&mut self) {
        rompler::Orfey::all_off(self);
    }
    fn kill(&mut self) {
        rompler::Orfey::kill(self);
    }
    fn render(&mut self, left: &mut [f32], right: &mut [f32]) {
        rompler::Orfey::render(self, left, right);
    }
}

pub fn specs(id: &str) -> Option<Arc<Vec<P>>> {
    match id {
        "udar" => Some(drums::specs()),
        "pixel" => Some(chip::specs()),
        "kislota" => Some(oxis::specs()),
        "nyx" => Some(fm::specs()),
        "sylph" => Some(analog::specs()),
        "ansambl" => Some(lira::specs()),
        "orfey" => Some(rompler::specs()),
        _ => None,
    }
}

pub fn is_own(id: &str) -> bool {
    matches!(
        id,
        "udar" | "pixel" | "kislota" | "nyx" | "sylph" | "ansambl" | "orfey"
    )
}

pub fn make(id: &str, sr: u32) -> Option<Box<dyn Own>> {
    match id {
        "udar" => Some(Box::new(drums::Kit::new(sr))),
        "pixel" => Some(Box::new(chip::Chip::new(sr))),
        "kislota" => Some(Box::new(oxis::Oxis::new(sr))),
        "nyx" => Some(Box::new(fm::Fm::new(sr))),
        "sylph" => Some(Box::new(analog::Analog::new(sr))),
        "ansambl" => Some(Box::new(lira::Lira::new(sr))),
        "orfey" => Some(Box::new(rompler::Orfey::new(sr))),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    #[test]
    fn is_own_matches_make() {
        for id in [
            "udar", "pixel", "kislota", "nyx", "sylph", "ansambl", "orfey", "sirin", "razlom",
            "custom",
        ] {
            assert_eq!(super::is_own(id), super::make(id, 48_000).is_some(), "{id}");
        }
    }
}
