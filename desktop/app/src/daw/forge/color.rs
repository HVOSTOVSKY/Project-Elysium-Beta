use super::{Chain, P, knob};
use std::f32::consts::TAU;

pub(super) fn controls(o: &mut Vec<P>) {
    let g = "FX: Color";
    knob(o, "fx_color_low", "Low", g, [0., 24., 0.], "dB", false);
    knob(o, "fx_color_mid", "Mid", g, [0., 30., 9.], "dB", false);
    knob(o, "fx_color_high", "High", g, [0., 24., 0.], "dB", false);
    knob(
        o,
        "fx_color_lo",
        "Low Freq",
        g,
        [55., 480., 140.],
        "Hz",
        true,
    );
    knob(
        o,
        "fx_color_hi",
        "High Freq",
        g,
        [900., 9600., 3200.],
        "Hz",
        true,
    );
    knob(
        o,
        "fx_color_attack",
        "Attack",
        g,
        [-12., 9., 0.],
        "dB",
        false,
    );
    knob(o, "fx_color_body", "Body", g, [-12., 6., 0.], "dB", false);
    knob(o, "fx_color_mix", "Mix", g, [0., 1., 0.], "", false);
}

pub(super) struct Settings {
    split: [f32; 2],
    drive: [f32; 3],
    attack: f32,
    body: f32,
    env: [f32; 3],
    mix: f32,
}

impl Settings {
    pub(super) fn read(chain: &Chain) -> Option<Self> {
        let mix = chain.g("fx_color_mix");
        if mix <= 0. {
            return None;
        }
        let db = |key| 10f32.powf(chain.g(key) / 20.);
        let drive = ["fx_color_low", "fx_color_mid", "fx_color_high"].map(|k| db(k).powi(2) - 1.);
        let attack = db("fx_color_attack");
        let body = db("fx_color_body");
        if drive == [0.; 3] && attack == 1. && body == 1. {
            return None;
        }
        Some(Self {
            split: ["fx_color_lo", "fx_color_hi"]
                .map(|k| 1. - (-TAU * chain.g(k) / chain.sr).exp()),
            drive,
            attack,
            body,
            mix,
            env: [0.001, 0.018, 0.055].map(|seconds| 1. - (-1. / (seconds * chain.sr)).exp()),
        })
    }
}

#[derive(Default)]
pub(super) struct Color {
    low: [[f32; 2]; 2],
    last: [[f32; 3]; 2],
    fast: f32,
    slow: f32,
}

impl Color {
    pub(super) fn tick(&mut self, p: &Settings, l: f32, r: f32) -> (f32, f32) {
        let peak = l.abs().max(r.abs());
        let rate = if peak > self.fast { p.env[0] } else { p.env[1] };
        self.fast += (peak - self.fast) * rate;
        self.slow += (peak - self.slow) * p.env[2];
        let transient = ((self.fast - self.slow * 1.2) / (self.fast + 0.0001)).clamp(0., 1.);
        let gain = p.body + (p.attack - p.body) * transient;
        let mut pair = [l, r];
        for (c, x) in pair.iter_mut().enumerate() {
            let lp = &mut self.low[c];
            for i in 0..2 {
                lp[i] += (*x - lp[i]) * p.split[i];
            }
            let bands = [lp[0], lp[1] - lp[0], *x - lp[1]];
            let mut wet = *x;
            for (b, v) in bands.into_iter().enumerate() {
                let prev = std::mem::replace(&mut self.last[c][b], v);
                let k = p.drive[b];
                if k <= 0. {
                    continue;
                }
                let a = (1. + k * v * v).sqrt();
                let z = (1. + k * prev * prev).sqrt();
                wet += (v + prev) * (1. / (a + z) - 0.5);
            }
            *x += (wet * gain - *x) * p.mix;
        }
        (pair[0], pair[1])
    }
}
