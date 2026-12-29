//! Mod — DAW.
mod browser;
pub mod clipper;
pub mod deliver;
pub mod edison;
pub mod engine;
pub mod eq;
#[path = "../../../../desktop/app/src/daw/forge/mod.rs"]
pub mod forge;
pub mod freeze;
pub mod fx;
pub mod fx_rack;
pub mod harmony;
pub mod interp;
pub mod io;
pub(crate) mod mastering;
pub mod midi_in;
pub mod mix_snap;
pub mod model;
pub mod newtone;
pub mod pads;
pub mod palette;
#[path = "../../../../desktop/app/src/daw/pcm.rs"]
mod pcm;
#[path = "../../../../desktop/app/src/daw/pool.rs"]
pub(crate) mod pool;
pub mod project;
pub mod rack_tools;
pub mod roll_tools;
pub mod sampler;
#[path = "../../../../desktop/app/src/daw/starter.rs"]
pub mod starter;
pub mod stretch;
pub mod synth;
pub mod transient;
pub mod vst3;

pub mod carrier;
pub mod comp;
pub mod drum_kit;
pub mod ducker;
pub mod export_report;
#[cfg(test)]
mod fx_bench;
pub mod fx_presets;
pub mod fx_pro;
pub mod impulse;
pub mod library;
pub mod limiter;
pub mod reference;
pub mod shelf;
mod timeline;
#[path = "../../../../desktop/app/src/daw/voice/mod.rs"]
pub mod voice;

pub fn render_stdin(output: &std::path::Path) -> Result<(), String> {
    use std::io::Read as _;

    let input = std::io::stdin().lock().take(16 * 1024 * 1024);
    let data: serde_json::Value = serde_json::from_reader(input).map_err(|e| e.to_string())?;
    let song = model::build(&data, &model::Mode::Song, &[], &[]);
    let unsupported = song.chans.iter().zip(&song.notes).any(|(chan, notes)| {
        !chan.mute && !notes.is_empty() && matches!(chan.generator, model::Gen::Silent)
    });
    if unsupported {
        return Err("В проекте есть активный VST3 или отсутствующий инструмент".into());
    }
    engine::export_wav(std::sync::Arc::new(song), output, |_| {})
}
