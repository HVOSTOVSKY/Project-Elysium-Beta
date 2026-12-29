
use std::cell::Cell;

use crate::{AppWindow, DAudio};

use super::engine::{Cmd, Status, send};
use super::io;

thread_local! {
    static OPEN: Cell<bool> = const { Cell::new(false) };
}

fn model(st: &Status) -> DAudio {
    let route = io::load_route();
    let setup = io::load_setup();
    let mut audio = DAudio {
        open: OPEN.with(Cell::get),
        out: route.output.into(),
        inp: route.input.into(),
        buffer: setup.buffer as i32,
        lead: setup.lead as i32,
        threads: setup.threads as i32,
        cores: std::thread::available_parallelism()
            .map(|n| n.get() as i32)
            .unwrap_or(1),
        ..DAudio::default()
    };
    meters(&mut audio, st);
    audio
}

fn meters(audio: &mut DAudio, st: &Status) {
    audio.period = st.period as i32;
    audio.rate = st.rate as i32;
    audio.latency = if st.latency_ms > 0.0 {
        format!("{:.1} мс", st.latency_ms)
    } else {
        "—".into()
    }
    .into();
    audio.load = st.load;
    audio.xruns = st.xruns.min(i32::MAX as u64) as i32;
}

pub fn open(app: &AppWindow) {
    OPEN.with(|o| o.set(true));
    app.set_daw_audio(model(&super::engine::status()));
}

pub fn refresh(app: &AppWindow) {
    if OPEN.with(Cell::get) {
        app.set_daw_audio(model(&super::engine::status()));
    }
}

pub fn tick(app: &AppWindow, st: &Status) {
    if OPEN.with(Cell::get) {
        let mut audio = app.get_daw_audio();
        meters(&mut audio, st);
        app.set_daw_audio(audio);
    }
}

pub fn act(app: &AppWindow, what: &str, a: i32) -> bool {
    let mut setup = io::load_setup();
    match what {
        "aud-close" => {
            OPEN.with(|o| o.set(false));
            app.set_daw_audio(DAudio::default());
            return true;
        }
        "aud-buffer" => {
            setup.buffer =
                (a.max(0) as u32).clamp(io::BUFFERS[0], io::BUFFERS[io::BUFFERS.len() - 1])
        }
        "aud-lead" => setup.lead = (a.max(1) as u32).min(8),
        "aud-threads" => setup.threads = (a.max(0) as u32).min(64),
        "aud-xruns" => {
            send(Cmd::XrunsReset);
            return true;
        }
        _ => return false,
    }
    if let Err(error) = io::save_setup(&setup) {
        crate::toast(app, &format!("Настройки звука не сохранены. {error}"), true);
        return true;
    }
    send(Cmd::Setup(setup));
    app.set_daw_audio(model(&super::engine::status()));
    true
}
