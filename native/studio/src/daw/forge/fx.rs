//! Fx — DAW.
use std::collections::HashMap;
use std::f32::consts::{PI, TAU};
use std::sync::{Arc, OnceLock};

use super::drive::{Drive, DriveParams, Shape};
use super::filter::{Filter, Kind};
use super::mods::{Dest, FX_DESTS, FX_FIRST};
use super::os::Quad;
use super::patch::P;

#[derive(Clone)]
struct Line {
    buf: Vec<f32>,
    at: usize,
}

impl Line {
    fn new(len: usize) -> Self {
        Self {
            buf: vec![0.0; len.max(4)],
            at: 0,
        }
    }
    #[inline]
    fn push(&mut self, x: f32) {
        self.at = (self.at + 1) % self.buf.len();
        self.buf[self.at] = x;
    }
    #[inline]
    fn read(&self, d: f32) -> f32 {
        let n = self.buf.len();
        let d = d.clamp(1.0, (n - 2) as f32);
        let i = d as usize;
        let t = d - i as f32;
        let a = self.buf[(self.at + n - i) % n];
        let b = self.buf[(self.at + n - i - 1) % n];
        a + (b - a) * t
    }
}

#[derive(Clone, Copy, Default)]
struct Biquad {
    b0: f32,
    b1: f32,
    b2: f32,
    a1: f32,
    a2: f32,
    z1: f32,
    z2: f32,
}

impl Biquad {
    fn set(&mut self, kind: u8, f: f32, q: f32, db: f32, sr: f32) {
        let w = TAU * f.clamp(10.0, sr * 0.45) / sr;
        let (s, c) = w.sin_cos();
        let alpha = s / (2.0 * q.max(0.1));
        let a = 10f32.powf(db / 40.0);
        let (b0, b1, b2, a0, a1, a2) = match kind {
            0 => {
                let k = 2.0 * a.sqrt() * alpha;
                (
                    a * ((a + 1.0) - (a - 1.0) * c + k),
                    2.0 * a * ((a - 1.0) - (a + 1.0) * c),
                    a * ((a + 1.0) - (a - 1.0) * c - k),
                    (a + 1.0) + (a - 1.0) * c + k,
                    -2.0 * ((a - 1.0) + (a + 1.0) * c),
                    (a + 1.0) + (a - 1.0) * c - k,
                )
            }

            2 => {
                let k = 2.0 * a.sqrt() * alpha;
                (
                    a * ((a + 1.0) + (a - 1.0) * c + k),
                    -2.0 * a * ((a - 1.0) + (a + 1.0) * c),
                    a * ((a + 1.0) + (a - 1.0) * c - k),
                    (a + 1.0) - (a - 1.0) * c + k,
                    2.0 * ((a - 1.0) - (a + 1.0) * c),
                    (a + 1.0) - (a - 1.0) * c - k,
                )
            }

            3 => (
                (1.0 - c) / 2.0,
                1.0 - c,
                (1.0 - c) / 2.0,
                1.0 + alpha,
                -2.0 * c,
                1.0 - alpha,
            ),
            4 => (
                (1.0 + c) / 2.0,
                -(1.0 + c),
                (1.0 + c) / 2.0,
                1.0 + alpha,
                -2.0 * c,
                1.0 - alpha,
            ),

            _ => (
                1.0 + alpha * a,
                -2.0 * c,
                1.0 - alpha * a,
                1.0 + alpha / a,
                -2.0 * c,
                1.0 - alpha / a,
            ),
        };
        self.b0 = b0 / a0;
        self.b1 = b1 / a0;
        self.b2 = b2 / a0;
        self.a1 = a1 / a0;
        self.a2 = a2 / a0;
    }
    #[inline]
    fn tick(&mut self, x: f32) -> f32 {
        let y = self.b0 * x + self.z1;
        self.z1 = self.b1 * x - self.a1 * y + self.z2;
        self.z2 = self.b2 * x - self.a2 * y;
        y
    }
}

#[inline]
fn soft_clip(x: f32, ceil: f32) -> f32 {
    let u = x / ceil.max(1e-3);
    let a = u.abs();
    ceil * u / (1.0 + a * a * a * a).powf(0.25)
}

#[derive(Clone, Copy, Default)]
struct Crossover {
    lp: [Biquad; 2],
    hp: [Biquad; 2],
}

impl Crossover {
    fn set(&mut self, f: f32, sr: f32) {
        for b in &mut self.lp {
            b.set(3, f, std::f32::consts::FRAC_1_SQRT_2, 0.0, sr);
        }
        for b in &mut self.hp {
            b.set(4, f, std::f32::consts::FRAC_1_SQRT_2, 0.0, sr);
        }
    }
    #[inline]
    fn split(&mut self, x: f32) -> (f32, f32) {
        let a = self.lp[0].tick(x);
        let lo = self.lp[1].tick(a);
        let b = self.hp[0].tick(x);
        let hi = self.hp[1].tick(b);
        (lo, hi)
    }
}

const FDN: [f32; 8] = [
    1427.0, 1637.0, 1813.0, 1979.0, 2131.0, 2311.0, 2477.0, 2687.0,
];

#[derive(Clone)]
struct Reverb {
    lines: Vec<Line>,
    damp: [f32; 8],
    pre: Line,
    diff: [Line; 4],
    phase: f32,
}

impl Reverb {
    fn new(sr: f32) -> Self {
        let k = sr / 48000.0;
        Self {
            lines: FDN
                .iter()
                .map(|&d| Line::new((d * k * 2.2) as usize + 64))
                .collect(),
            damp: [0.0; 8],
            pre: Line::new((sr * 0.25) as usize),
            diff: [
                Line::new(1024),
                Line::new(1024),
                Line::new(1024),
                Line::new(1024),
            ],
            phase: 0.0,
        }
    }

    fn tick(
        &mut self,
        l: f32,
        r: f32,
        size: f32,
        decay: f32,
        damp: f32,
        pre: f32,
        width: f32,
        sr: f32,
    ) -> (f32, f32) {
        self.pre.push(0.5 * (l + r));
        let mut x = self.pre.read((pre * sr).max(1.0));

        for (i, d) in self.diff.iter_mut().enumerate() {
            let len = [142.0, 107.0, 379.0, 277.0][i] * sr / 48000.0;
            let delayed = d.read(len);
            let g = 0.62;
            let v = x + g * delayed;
            d.push(v);
            x = delayed - g * v;
        }
        let scale = 0.5 + 1.7 * size;
        self.phase = (self.phase + 0.7 / sr).fract();
        let mut outs = [0.0f32; 8];
        for (i, line) in self.lines.iter().enumerate() {
            let wob = 1.0 + 0.003 * (TAU * (self.phase + i as f32 * 0.125)).sin();
            outs[i] = line.read(FDN[i] * sr / 48000.0 * scale * wob);
        }

        let rt = 0.2 + decay * 19.8;
        let mut fb = [0.0f32; 8];
        let sum: f32 = outs.iter().sum::<f32>() * (2.0 / 8.0);
        for i in 0..8 {
            let d = FDN[i] * sr / 48000.0 * scale / sr;
            let g = 10f32.powf(-3.0 * d / rt);

            let a = 0.05 + 0.9 * damp;
            self.damp[i] += (outs[i] - self.damp[i]) * (1.0 - a);
            fb[i] = (self.damp[i] - sum) * g;
        }
        for (i, line) in self.lines.iter_mut().enumerate() {
            let inject = if i % 2 == 0 { x } else { -x };
            line.push(fb[i] + inject * 0.35);
        }
        let wl = outs[0] + outs[2] + outs[4] + outs[6];
        let wr = outs[1] + outs[3] + outs[5] + outs[7];
        let mid = 0.5 * (wl + wr);
        let side = 0.5 * (wl - wr) * width;
        (0.6 * (mid + side), 0.6 * (mid - side))
    }
}

#[derive(Clone)]
struct ModDelay {
    l: Line,
    r: Line,
    phase: f32,
    fbl: f32,
    fbr: f32,
}

impl ModDelay {
    fn new(sr: f32) -> Self {
        Self {
            l: Line::new((sr * 0.06) as usize),
            r: Line::new((sr * 0.06) as usize),
            phase: 0.0,
            fbl: 0.0,
            fbr: 0.0,
        }
    }
    fn tick(
        &mut self,
        l: f32,
        r: f32,
        rate: f32,
        base: f32,
        depth: f32,
        fb: f32,
        voices: usize,
        sr: f32,
    ) -> (f32, f32) {
        self.l.push(l + self.fbl * fb);
        self.r.push(r + self.fbr * fb);
        self.phase = (self.phase + rate / sr).fract();
        let (mut ol, mut or) = (0.0, 0.0);
        let n = voices.max(1);
        for v in 0..n {
            let ph = self.phase + v as f32 / n as f32;
            let ml = base + depth * (0.5 + 0.5 * (TAU * ph).sin());
            let mr = base + depth * (0.5 + 0.5 * (TAU * (ph + 0.25)).sin());
            ol += self.l.read(ml * sr / 1000.0);
            or += self.r.read(mr * sr / 1000.0);
        }
        let k = 1.0 / (n as f32).sqrt();
        self.fbl = ol * k;
        self.fbr = or * k;
        (ol * k, or * k)
    }
}

#[derive(Clone, Copy, Default)]
struct Phaser {
    st: [[f32; 8]; 2],
    phase: f32,
    fb: [f32; 2],
}

impl Phaser {
    fn tick(
        &mut self,
        x: [f32; 2],
        rate: f32,
        depth: f32,
        fb: f32,
        centre: f32,
        sr: f32,
    ) -> [f32; 2] {
        self.phase = (self.phase + rate / sr).fract();
        let mut out = [0.0; 2];
        for ch in 0..2 {
            let lfo = 0.5 + 0.5 * (TAU * (self.phase + ch as f32 * 0.25)).sin();
            let f = (centre * 2f32.powf((lfo - 0.5) * 4.0 * depth)).clamp(40.0, sr * 0.4);
            let t = (PI * f / sr).tan();
            let a = (t - 1.0) / (t + 1.0);
            let mut y = x[ch] + self.fb[ch] * fb;
            for s in self.st[ch].iter_mut().take(6) {
                let v = a * y + *s;
                *s = y - a * v;
                y = v;
            }
            self.fb[ch] = y;
            out[ch] = 0.5 * (x[ch] + y);
        }
        out
    }
}

#[derive(Clone, Copy, Default)]
struct Follower {
    env: f32,
}

impl Follower {
    #[inline]
    fn db(&mut self, x: f32, att: f32, rel: f32, sr: f32) -> f32 {
        let a = x.abs();
        let k = if a > self.env {
            1.0 - (-1.0 / (att * sr)).exp()
        } else {
            1.0 - (-1.0 / (rel * sr)).exp()
        };
        self.env += (a - self.env) * k;
        20.0 * self.env.max(1e-6).log10()
    }
}

#[inline]
fn comp_gain(db: f32, down_th: f32, down_ratio: f32, up_th: f32, up_ratio: f32) -> f32 {
    let mut g = 0.0;
    if db > down_th {
        g -= (db - down_th) * (1.0 - 1.0 / down_ratio);
    }
    if db < up_th && db > -70.0 {
        g += (up_th - db) * (1.0 - 1.0 / up_ratio);
    }
    g.clamp(-48.0, 24.0)
}

struct GmMeta {
    dest: usize,
    min: f32,
    max: f32,
    log: bool,
}

fn gm_meta() -> &'static std::collections::HashMap<String, GmMeta> {
    static M: OnceLock<std::collections::HashMap<String, GmMeta>> = OnceLock::new();
    M.get_or_init(|| {
        specs()
            .iter()
            .filter_map(|p| {
                let d = Dest::of_key(&p.key)?;
                Some((
                    p.key.clone(),
                    GmMeta {
                        dest: d as usize - FX_FIRST,
                        min: p.min,
                        max: p.max,
                        log: p.log,
                    },
                ))
            })
            .collect()
    })
}

fn knob(
    out: &mut Vec<P>,
    key: &str,
    name: &str,
    group: &str,
    min: f32,
    max: f32,
    def: f32,
    unit: &'static str,
    log: bool,
) {
    out.push(P {
        key: key.into(),
        name: name.into(),
        group: group.into(),
        min,
        max,
        def,
        log,
        unit,
        menu: vec![],
    });
}

pub fn specs() -> Arc<Vec<P>> {
    static S: OnceLock<Arc<Vec<P>>> = OnceLock::new();
    S.get_or_init(|| {
        let mut o = Vec::new();
        let g = "FX: Hyper";
        knob(&mut o, "fx_hyp_on", "On", g, 0.0, 1.0, 0.0, "", false);
        knob(&mut o, "fx_hyp_rate", "Rate", g, 0.05, 5.0, 0.6, "Hz", true);
        knob(
            &mut o,
            "fx_hyp_detune",
            "Detune",
            g,
            0.0,
            1.0,
            0.4,
            "",
            false,
        );
        knob(
            &mut o,
            "fx_hyp_voices",
            "Voices",
            g,
            2.0,
            7.0,
            4.0,
            "",
            false,
        );
        knob(&mut o, "fx_hyp_mix", "Mix", g, 0.0, 1.0, 0.5, "", false);
        let g = "FX: Distortion";
        knob(&mut o, "fx_dist_on", "On", g, 0.0, 1.0, 0.0, "", false);
        o.push(P {
            key: "fx_dist_shape".into(),
            name: "Shape".into(),
            group: g.into(),
            min: 0.0,
            max: (Shape::ALL.len() - 1) as f32,
            def: 0.0,
            log: false,
            unit: "",
            menu: Shape::ALL.iter().map(|(_, n)| n.to_string()).collect(),
        });
        knob(
            &mut o,
            "fx_dist_drive",
            "Drive",
            g,
            0.0,
            1.0,
            0.4,
            "",
            false,
        );
        knob(&mut o, "fx_dist_tilt", "Tilt", g, -1.0, 1.0, 0.0, "", false);
        knob(&mut o, "fx_dist_tone", "Tone", g, 0.0, 1.0, 0.85, "", false);
        knob(&mut o, "fx_dist_mix", "Mix", g, 0.0, 1.0, 1.0, "", false);

        knob(
            &mut o,
            "fx_dist_hp",
            "Split Freq",
            g,
            20.0,
            1000.0,
            20.0,
            "Hz",
            true,
        );

        o.push(P {
            key: "fx_dist_flt".into(),
            name: "Filter".into(),
            group: g.into(),
            min: 0.0,
            max: 3.0,
            def: 0.0,
            log: false,
            unit: "",
            menu: vec!["Off".into(), "LP".into(), "HP".into(), "BP".into()],
        });
        knob(
            &mut o,
            "fx_dist_ff",
            "Filter Freq",
            g,
            40.0,
            18000.0,
            1000.0,
            "Hz",
            true,
        );
        o.push(P {
            key: "fx_dist_fpos".into(),
            name: "Pre/Post".into(),
            group: g.into(),
            min: 0.0,
            max: 1.0,
            def: 0.0,
            log: false,
            unit: "",
            menu: vec!["Pre".into(), "Post".into()],
        });

        let g = "FX: Freq Shifter";
        knob(&mut o, "fx_fs_on", "On", g, 0.0, 1.0, 0.0, "", false);
        knob(
            &mut o,
            "fx_fs_shift",
            "Shift",
            g,
            -1000.0,
            1000.0,
            60.0,
            "Hz",
            false,
        );
        knob(&mut o, "fx_fs_fb", "Feedback", g, 0.0, 0.95, 0.3, "", false);
        knob(&mut o, "fx_fs_mix", "Mix", g, 0.0, 1.0, 0.5, "", false);

        knob(
            &mut o,
            "fx_fs_spread",
            "Spread",
            g,
            0.0,
            200.0,
            0.0,
            "Hz",
            false,
        );
        let g = "FX: Dimension";
        knob(&mut o, "fx_dim_on", "On", g, 0.0, 1.0, 0.0, "", false);
        knob(&mut o, "fx_dim_size", "Size", g, 0.0, 1.0, 0.5, "", false);
        knob(&mut o, "fx_dim_mix", "Mix", g, 0.0, 1.0, 0.5, "", false);

        o.push(P {
            key: "fx_dim_mode".into(),
            name: "Mode".into(),
            group: g.into(),
            min: 0.0,
            max: 3.0,
            def: 1.0,
            log: false,
            unit: "",
            menu: vec!["1".into(), "2".into(), "3".into(), "4".into()],
        });
        knob(&mut o, "fx_dim_width", "Width", g, 0.0, 1.0, 1.0, "", false);
        knob(
            &mut o,
            "fx_dim_lc",
            "Low Cut",
            g,
            20.0,
            800.0,
            150.0,
            "Hz",
            true,
        );
        let g = "FX: Flanger";
        knob(&mut o, "fx_fl_on", "On", g, 0.0, 1.0, 0.0, "", false);
        knob(&mut o, "fx_fl_rate", "Rate", g, 0.02, 5.0, 0.25, "Hz", true);
        knob(&mut o, "fx_fl_depth", "Depth", g, 0.0, 1.0, 0.6, "", false);
        knob(
            &mut o, "fx_fl_fb", "Feedback", g, -0.95, 0.95, 0.5, "", false,
        );
        knob(&mut o, "fx_fl_mix", "Mix", g, 0.0, 1.0, 0.5, "", false);
        let g = "FX: Phaser";
        knob(&mut o, "fx_ph_on", "On", g, 0.0, 1.0, 0.0, "", false);
        knob(&mut o, "fx_ph_rate", "Rate", g, 0.02, 8.0, 0.4, "Hz", true);
        knob(&mut o, "fx_ph_depth", "Depth", g, 0.0, 1.0, 0.7, "", false);
        knob(&mut o, "fx_ph_fb", "Feedback", g, 0.0, 0.95, 0.5, "", false);
        knob(
            &mut o,
            "fx_ph_freq",
            "Freq",
            g,
            100.0,
            8000.0,
            900.0,
            "Hz",
            true,
        );
        knob(&mut o, "fx_ph_mix", "Mix", g, 0.0, 1.0, 0.5, "", false);
        let g = "FX: Chorus";
        knob(&mut o, "fx_ch_on", "On", g, 0.0, 1.0, 0.0, "", false);
        knob(&mut o, "fx_ch_rate", "Rate", g, 0.05, 6.0, 0.8, "Hz", true);
        knob(&mut o, "fx_ch_depth", "Depth", g, 0.0, 1.0, 0.5, "", false);
        knob(&mut o, "fx_ch_mix", "Mix", g, 0.0, 1.0, 0.4, "", false);
        let g = "FX: Delay";
        knob(&mut o, "fx_dl_on", "On", g, 0.0, 1.0, 0.0, "", false);
        knob(
            &mut o,
            "fx_dl_time",
            "Time",
            g,
            0.0625,
            2.0,
            0.375,
            "",
            false,
        );
        knob(
            &mut o, "fx_dl_fb", "Feedback", g, 0.0, 0.95, 0.35, "", false,
        );
        knob(
            &mut o,
            "fx_dl_ping",
            "Ping-Pong",
            g,
            0.0,
            1.0,
            1.0,
            "",
            false,
        );
        knob(
            &mut o, "fx_dl_hp", "Low Cut", g, 20.0, 2000.0, 200.0, "Hz", true,
        );
        knob(
            &mut o, "fx_dl_lp", "High Cut", g, 1000.0, 20000.0, 7000.0, "Hz", true,
        );
        knob(&mut o, "fx_dl_mix", "Mix", g, 0.0, 1.0, 0.25, "", false);

        knob(&mut o, "fx_dl_dry", "Dry", g, 0.0, 1.0, 1.0, "", false);
        let g = "FX: Compressor";
        knob(&mut o, "fx_cmp_on", "On", g, 0.0, 1.0, 0.0, "", false);
        knob(
            &mut o,
            "fx_cmp_th",
            "Threshold",
            g,
            -60.0,
            0.0,
            -18.0,
            "dB",
            false,
        );
        knob(
            &mut o,
            "fx_cmp_ratio",
            "Ratio",
            g,
            1.0,
            20.0,
            4.0,
            "",
            false,
        );
        knob(
            &mut o,
            "fx_cmp_att",
            "Attack",
            g,
            0.0001,
            0.2,
            0.005,
            "s",
            true,
        );
        knob(
            &mut o,
            "fx_cmp_rel",
            "Release",
            g,
            0.01,
            1.5,
            0.12,
            "s",
            true,
        );
        knob(
            &mut o,
            "fx_cmp_gain",
            "Makeup",
            g,
            0.0,
            24.0,
            4.0,
            "dB",
            false,
        );
        let g = "FX: OTT";
        knob(&mut o, "fx_ott_on", "On", g, 0.0, 1.0, 0.0, "", false);
        knob(&mut o, "fx_ott_depth", "Depth", g, 0.0, 1.0, 0.6, "", false);
        knob(&mut o, "fx_ott_time", "Time", g, 0.1, 3.0, 1.0, "", true);
        knob(&mut o, "fx_ott_up", "Up", g, 0.0, 1.0, 1.0, "", false);
        knob(&mut o, "fx_ott_down", "Down", g, 0.0, 1.0, 1.0, "", false);
        knob(
            &mut o,
            "fx_ott_low",
            "Low",
            g,
            -12.0,
            12.0,
            0.0,
            "dB",
            false,
        );
        knob(
            &mut o,
            "fx_ott_mid",
            "Mid",
            g,
            -12.0,
            12.0,
            0.0,
            "dB",
            false,
        );
        knob(
            &mut o,
            "fx_ott_high",
            "High",
            g,
            -12.0,
            12.0,
            0.0,
            "dB",
            false,
        );
        knob(
            &mut o,
            "fx_ott_out",
            "Output",
            g,
            -24.0,
            12.0,
            0.0,
            "dB",
            false,
        );
        let g = "FX: EQ";
        knob(&mut o, "fx_eq_on", "On", g, 0.0, 1.0, 0.0, "", false);
        knob(
            &mut o, "fx_eq_lf", "Low Freq", g, 30.0, 500.0, 100.0, "Hz", true,
        );
        knob(
            &mut o, "fx_eq_lg", "Low Gain", g, -18.0, 18.0, 0.0, "dB", false,
        );
        knob(
            &mut o, "fx_eq_mf", "Mid Freq", g, 200.0, 8000.0, 1200.0, "Hz", true,
        );
        knob(
            &mut o, "fx_eq_mg", "Mid Gain", g, -18.0, 18.0, 0.0, "dB", false,
        );
        knob(&mut o, "fx_eq_mq", "Mid Q", g, 0.2, 8.0, 1.0, "", true);
        knob(
            &mut o,
            "fx_eq_hf",
            "High Freq",
            g,
            2000.0,
            18000.0,
            8000.0,
            "Hz",
            true,
        );
        knob(
            &mut o,
            "fx_eq_hg",
            "High Gain",
            g,
            -18.0,
            18.0,
            0.0,
            "dB",
            false,
        );
        let g = "FX: Filter";
        knob(&mut o, "fx_flt_on", "On", g, 0.0, 1.0, 0.0, "", false);
        o.push(P {
            key: "fx_flt_type".into(),
            name: "Type".into(),
            group: g.into(),
            min: 0.0,
            max: (Kind::ALL.len() - 1) as f32,
            def: 1.0,
            log: false,
            unit: "",
            menu: Kind::ALL.iter().map(|(_, n)| n.to_string()).collect(),
        });
        knob(
            &mut o,
            "fx_flt_cut",
            "Cutoff",
            g,
            20.0,
            20000.0,
            8000.0,
            "Hz",
            true,
        );
        knob(&mut o, "fx_flt_res", "Res", g, 0.0, 1.0, 0.1, "", false);
        knob(&mut o, "fx_flt_mix", "Mix", g, 0.0, 1.0, 1.0, "", false);
        let g = "FX: Reverb";
        knob(&mut o, "fx_rv_on", "On", g, 0.0, 1.0, 0.0, "", false);
        o.push(P {
            key: "fx_rv_type".into(),
            name: "Type".into(),
            group: g.into(),
            min: 0.0,
            max: 4.0,
            def: 0.0,
            log: false,
            unit: "",
            menu: vec![
                "Hall".into(),
                "Room".into(),
                "Vintage".into(),
                "Abyss".into(),
                "Space".into(),
            ],
        });
        knob(&mut o, "fx_rv_size", "Size", g, 0.0, 1.0, 0.5, "", false);
        knob(&mut o, "fx_rv_decay", "Decay", g, 0.0, 1.0, 0.15, "", false);
        knob(&mut o, "fx_rv_damp", "Damp", g, 0.0, 1.0, 0.4, "", false);
        knob(
            &mut o,
            "fx_rv_pre",
            "Pre-Delay",
            g,
            0.0,
            0.2,
            0.01,
            "s",
            false,
        );
        knob(&mut o, "fx_rv_width", "Width", g, 0.0, 1.0, 1.0, "", false);
        knob(&mut o, "fx_rv_mix", "Mix", g, 0.0, 1.0, 0.2, "", false);
        knob(&mut o, "fx_rv_dry", "Dry", g, 0.0, 1.0, 1.0, "", false);
        let g = "FX: Convolve";
        knob(&mut o, "fx_cv_on", "On", g, 0.0, 1.0, 0.0, "", false);
        o.push(P {
            key: "fx_cv_ir".into(),
            name: "IR".into(),
            group: g.into(),
            min: 0.0,
            max: (super::conv::IRS.len() - 1) as f32,
            def: 0.0,
            log: false,
            unit: "",
            menu: super::conv::IRS.iter().map(|n| n.to_string()).collect(),
        });
        knob(&mut o, "fx_cv_size", "Size", g, 0.0, 1.0, 0.5, "", false);
        knob(&mut o, "fx_cv_tone", "Tone", g, 0.0, 1.0, 0.7, "", false);
        knob(&mut o, "fx_cv_mix", "Mix", g, 0.0, 1.0, 0.3, "", false);
        let g = "FX: Utility";
        knob(&mut o, "fx_ut_on", "On", g, 0.0, 1.0, 0.0, "", false);
        knob(&mut o, "fx_ut_width", "Width", g, 0.0, 2.0, 1.0, "", false);
        knob(
            &mut o,
            "fx_ut_mono",
            "Bass Mono",
            g,
            20.0,
            500.0,
            20.0,
            "Hz",
            true,
        );
        knob(
            &mut o, "fx_ut_hp", "Low Cut", g, 20.0, 2000.0, 20.0, "Hz", true,
        );
        knob(
            &mut o, "fx_ut_lp", "High Cut", g, 1000.0, 20000.0, 20000.0, "Hz", true,
        );
        knob(&mut o, "fx_ut_bal", "Balance", g, -1.0, 1.0, 0.0, "", false);
        let g = "FX: Low Cut";
        knob(&mut o, "fx_lc_on", "On", g, 0.0, 1.0, 0.0, "", false);
        knob(
            &mut o,
            "fx_lc_freq",
            "Freq",
            g,
            20.0,
            500.0,
            100.0,
            "Hz",
            true,
        );
        let g = "FX: Clipper";
        knob(&mut o, "fx_clip_on", "On", g, 0.0, 1.0, 0.0, "", false);

        knob(
            &mut o, "fx_bus", "Bus Gain", g, -24.0, 12.0, 0.0, "dB", false,
        );
        knob(
            &mut o,
            "fx_clip_drive",
            "Drive",
            g,
            0.0,
            12.0,
            0.0,
            "dB",
            false,
        );
        knob(
            &mut o,
            "fx_clip_ceil",
            "Ceiling",
            g,
            -12.0,
            0.0,
            -0.3,
            "dB",
            false,
        );
        knob(
            &mut o,
            "fx_out",
            "Output",
            "FX: Output",
            -24.0,
            24.0,
            0.0,
            "dB",
            false,
        );
        Arc::new(o)
    })
    .clone()
}

#[derive(Clone, Default)]
struct FreqShift {
    a: [[f32; 4]; 4],
    b: [[f32; 4]; 4],
    a_d: f32,
    phase: f32,
    fb: f32,
}

impl FreqShift {
    const CA: [f32; 4] = [0.6923878, 0.9360654322959, 0.9882295226860, 0.9987488452737];
    const CB: [f32; 4] = [
        0.4021921162426,
        0.8561710882420,
        0.9722909545651,
        0.9952884791278,
    ];

    fn chain(st: &mut [[f32; 4]; 4], c: &[f32; 4], x: f32) -> f32 {
        let mut v = x;
        for (s, k) in st.iter_mut().zip(c) {
            let a2 = k * k;
            let y = a2 * (v + s[3]) - s[1];
            s[1] = s[0];
            s[0] = v;
            s[3] = s[2];
            s[2] = y;
            v = y;
        }
        v
    }

    #[inline]
    fn tick(&mut self, x: f32, shift: f32, fb: f32, sr: f32) -> f32 {
        let inp = x + fb * self.fb;
        let re = Self::chain(&mut self.a, &Self::CA, inp);
        let re_d = self.a_d;
        self.a_d = re;
        let im = Self::chain(&mut self.b, &Self::CB, inp);
        self.phase = (self.phase + shift / sr).rem_euclid(1.0);
        let (sn, cs) = (TAU * self.phase).sin_cos();

        let y = re_d * cs + im * sn;
        self.fb = y.clamp(-2.0, 2.0);
        y
    }
}

pub fn specs_bus2() -> Arc<Vec<P>> {
    static S: OnceLock<Arc<Vec<P>>> = OnceLock::new();
    S.get_or_init(|| {
        Arc::new(
            specs()
                .iter()
                .filter(|p| {
                    !p.group.contains("Clipper")
                        && p.key != "fx_out"
                        && !p.group.contains("Low Cut")
                })
                .map(|p| P {
                    key: p.key.replacen("fx_", "fx2_", 1),
                    group: p.group.replacen("FX:", "FX2:", 1),
                    ..p.clone()
                })
                .collect(),
        )
    })
    .clone()
}

pub struct Chain {
    sr: f32,
    v: HashMap<String, f32>,
    hyper: ModDelay,
    dist: [Drive; 2],
    flanger: ModDelay,
    phaser: Phaser,
    chorus: ModDelay,
    delay: [Line; 2],
    dl_hp: [f32; 2],
    dl_lp: [f32; 2],
    cmp: Follower,
    ott_x: [[Crossover; 2]; 2],
    ott_f: [Follower; 3],
    eq: [[Biquad; 3]; 2],
    eq_sig: [f32; 7],
    flt: [Filter; 2],
    reverb: Reverb,
    modv: [f32; FX_DESTS],
    dist_x: [Crossover; 2],
    dist_xf: f32,
    lc_x: [Crossover; 2],
    lc_f: f32,
    clip_os: [Quad; 2],
    fshift: [FreqShift; 2],
    dist_f: [Filter; 2],
    dim: ModDelay,
    dim_ph: f32,
    dim_hp: f32,
    conv: Option<[super::conv::Conv; 2]>,
    conv_sig: [f32; 3],
    ut_mono: Crossover,
    ut_mono_f: f32,
    ut_f: [[f32; 2]; 2],
    direct: Vec<f32>,
    prefix: &'static str,
}

impl Chain {
    pub fn new(sr: u32) -> Self {
        let sr = sr as f32;
        let mut c = Self {
            sr,
            v: specs().iter().map(|p| (p.key.clone(), p.def)).collect(),
            hyper: ModDelay::new(sr),
            dist: Default::default(),
            flanger: ModDelay::new(sr),
            phaser: Phaser::default(),
            chorus: ModDelay::new(sr),
            delay: [
                Line::new((sr * 4.0) as usize),
                Line::new((sr * 4.0) as usize),
            ],
            dl_hp: [0.0; 2],
            dl_lp: [0.0; 2],
            cmp: Follower::default(),
            ott_x: Default::default(),
            ott_f: Default::default(),
            eq: Default::default(),
            eq_sig: [f32::NAN; 7],
            flt: Default::default(),
            reverb: Reverb::new(sr),
            modv: [0.0; FX_DESTS],
            dist_x: Default::default(),
            dist_xf: 0.0,
            lc_x: Default::default(),
            lc_f: 0.0,
            clip_os: Default::default(),
            fshift: Default::default(),
            dist_f: Default::default(),
            dim: ModDelay::new(sr),
            dim_ph: 0.0,
            dim_hp: 0.0,
            conv: None,
            conv_sig: [-1.0; 3],
            ut_mono: Crossover::default(),
            ut_mono_f: 0.0,
            ut_f: [[0.0; 2]; 2],
            direct: Vec::new(),
            prefix: "fx_",
        };
        for ch in 0..2 {
            c.ott_x[ch][0].set(88.0, sr);
            c.ott_x[ch][1].set(2500.0, sr);
        }
        c
    }

    pub fn set(&mut self, values: &[(String, f32)]) {
        for (k, x) in values {
            if self.prefix == "fx_" {
                if k.starts_with("fx_") {
                    self.v.insert(k.clone(), *x);
                }
            } else if let Some(rest) = k.strip_prefix(self.prefix) {
                self.v.insert(format!("fx_{rest}"), *x);
            }
        }
    }

    pub fn bus2(sr: u32) -> Self {
        let mut c = Self::new(sr);
        c.prefix = "fx2_";
        c
    }

    pub fn set_mod(&mut self, m: &[f32; FX_DESTS]) {
        self.modv = *m;
    }

    #[inline]
    fn g(&self, k: &str) -> f32 {
        self.v.get(k).copied().unwrap_or(0.0)
    }

    fn gm(&self, k: &str) -> f32 {
        let base = self.g(k);

        let Some(m) = gm_meta().get(k) else {
            return base;
        };
        let off = self.modv[m.dest];
        if off == 0.0 {
            return base;
        }
        if m.log {
            (base * ((m.max / m.min).log2() * off).exp2()).clamp(m.min, m.max)
        } else {
            (base + off * (m.max - m.min)).clamp(m.min, m.max)
        }
    }

    fn on(&self, k: &str) -> bool {
        self.g(k) >= 0.5
    }

    pub fn process(&mut self, left: &mut [f32], right: &mut [f32], bpm: f32) {
        self.process_direct(left, right, &[], bpm);
    }

    pub fn process_direct(
        &mut self,
        left: &mut [f32],
        right: &mut [f32],
        direct: &[f32],
        bpm: f32,
    ) {
        self.direct.clear();
        self.direct.extend_from_slice(direct);
        self.chain(left, right, bpm);
        self.direct.clear();
        let gain = 10f32.powf(self.g("fx_out") / 20.0);
        if (gain - 1.0).abs() > 1e-4 {
            for x in left.iter_mut().chain(right.iter_mut()) {
                *x *= gain;
            }
        }
    }

    fn chain(&mut self, left: &mut [f32], right: &mut [f32], bpm: f32) {
        let sr = self.sr;
        let any = [
            "fx_hyp_on",
            "fx_dist_on",
            "fx_fl_on",
            "fx_ph_on",
            "fx_ch_on",
            "fx_dl_on",
            "fx_cmp_on",
            "fx_ott_on",
            "fx_eq_on",
            "fx_flt_on",
            "fx_rv_on",
            "fx_lc_on",
            "fx_clip_on",
            "fx_fs_on",
            "fx_dim_on",
            "fx_cv_on",
            "fx_ut_on",
        ]
        .iter()
        .any(|k| self.on(k));
        if !any {
            for (i, d) in self.direct.iter().enumerate().take(left.len()) {
                left[i] += d;
                right[i] += d;
            }
            return;
        }

        let hyp = self.on("fx_hyp_on").then(|| {
            (
                self.g("fx_hyp_rate"),
                self.g("fx_hyp_detune"),
                self.g("fx_hyp_voices").round() as usize,
                self.gm("fx_hyp_mix"),
            )
        });
        let dist = self.on("fx_dist_on").then(|| DriveParams {
            shape: Shape::from_index(self.g("fx_dist_shape")),
            drive: self.gm("fx_dist_drive"),
            mix: self.gm("fx_dist_mix"),
            tilt: self.g("fx_dist_tilt"),
            tone: self.g("fx_dist_tone"),
            out: 1.0,
        });
        let fs = self.on("fx_fs_on").then(|| {
            (
                self.gm("fx_fs_shift"),
                self.g("fx_fs_fb"),
                self.gm("fx_fs_mix"),
                self.g("fx_fs_spread"),
            )
        });
        let fl = self.on("fx_fl_on").then(|| {
            (
                self.g("fx_fl_rate"),
                self.g("fx_fl_depth"),
                self.g("fx_fl_fb"),
                self.gm("fx_fl_mix"),
            )
        });
        let ph = self.on("fx_ph_on").then(|| {
            (
                self.g("fx_ph_rate"),
                self.g("fx_ph_depth"),
                self.g("fx_ph_fb"),
                self.gm("fx_ph_freq"),
                self.gm("fx_ph_mix"),
            )
        });
        let ch = self.on("fx_ch_on").then(|| {
            (
                self.g("fx_ch_rate"),
                self.g("fx_ch_depth"),
                self.gm("fx_ch_mix"),
            )
        });
        let dl = self.on("fx_dl_on").then(|| {
            (
                self.g("fx_dl_time") * 4.0 * 60.0 / bpm.max(20.0),
                self.g("fx_dl_fb"),
                self.g("fx_dl_ping"),
                self.g("fx_dl_hp"),
                self.g("fx_dl_lp"),
                self.gm("fx_dl_mix"),
                self.g("fx_dl_dry"),
            )
        });
        let cmp = self.on("fx_cmp_on").then(|| {
            (
                self.g("fx_cmp_th"),
                self.g("fx_cmp_ratio"),
                self.g("fx_cmp_att"),
                self.g("fx_cmp_rel"),
                self.g("fx_cmp_gain"),
            )
        });
        let ott = self.on("fx_ott_on").then(|| {
            (
                self.gm("fx_ott_depth"),
                self.g("fx_ott_time"),
                self.g("fx_ott_up"),
                self.g("fx_ott_down"),
                [
                    self.g("fx_ott_low"),
                    self.g("fx_ott_mid"),
                    self.g("fx_ott_high"),
                ],
                self.g("fx_ott_out"),
            )
        });
        if self.on("fx_eq_on") {
            let sig = [
                self.g("fx_eq_lf"),
                self.g("fx_eq_lg"),
                self.gm("fx_eq_mf"),
                self.gm("fx_eq_mg"),
                self.g("fx_eq_mq"),
                self.g("fx_eq_hf"),
                self.g("fx_eq_hg"),
            ];
            if sig != self.eq_sig {
                for b in &mut self.eq {
                    b[0].set(0, sig[0], 0.7, sig[1], sr);
                    b[1].set(1, sig[2], sig[4], sig[3], sr);
                    b[2].set(2, sig[5], 0.7, sig[6], sr);
                }
                self.eq_sig = sig;
            }
        }
        let eq_on = self.on("fx_eq_on");
        let flt = self.on("fx_flt_on").then(|| {
            (
                Kind::from_index(self.g("fx_flt_type")),
                self.gm("fx_flt_cut"),
                self.gm("fx_flt_res"),
                self.g("fx_flt_mix"),
            )
        });
        let dist_hp = self.g("fx_dist_hp");
        let dist_split = dist.is_some() && dist_hp > 25.0;
        if dist_split && (dist_hp - self.dist_xf).abs() > 0.5 {
            for x in &mut self.dist_x {
                x.set(dist_hp, sr);
            }
            self.dist_xf = dist_hp;
        }
        let lc = self.on("fx_lc_on");
        let lc_f = self.g("fx_lc_freq");
        if lc && (lc_f - self.lc_f).abs() > 0.5 {
            for x in &mut self.lc_x {
                x.set(lc_f, sr);
            }
            self.lc_f = lc_f;
        }
        let clip = self.on("fx_clip_on").then(|| {
            (
                10f32.powf(self.g("fx_clip_drive") / 20.0),
                10f32.powf(self.g("fx_clip_ceil") / 20.0),
            )
        });
        let bus = if clip.is_some() {
            10f32.powf(self.g("fx_bus") / 20.0)
        } else {
            1.0
        };
        let dist_flt = (dist.is_some() && self.g("fx_dist_flt") >= 0.5).then(|| {
            let kind = match self.g("fx_dist_flt").round() as i32 {
                1 => Kind::Lp12,
                2 => Kind::Hp12,
                _ => Kind::Bp,
            };
            (kind, self.g("fx_dist_ff"), self.g("fx_dist_fpos") >= 0.5)
        });
        let dim = self.on("fx_dim_on").then(|| {
            (
                self.g("fx_dim_size"),
                self.g("fx_dim_mix"),
                self.g("fx_dim_mode").round().clamp(0.0, 3.0) as usize,
                self.g("fx_dim_width"),
                self.g("fx_dim_lc"),
            )
        });

        let cv = if self.on("fx_cv_on") {
            let sig = [
                self.g("fx_cv_ir").round(),
                (self.g("fx_cv_size") * 25.0).round() / 25.0,
                (self.g("fx_cv_tone") * 25.0).round() / 25.0,
            ];
            if sig != self.conv_sig || self.conv.is_none() {
                let ir = super::conv::impulse(sig[0] as usize, sig[1], sig[2], sr);
                self.conv = Some([super::conv::Conv::new(&ir), super::conv::Conv::new(&ir)]);
                self.conv_sig = sig;
            }
            Some(self.g("fx_cv_mix"))
        } else {
            None
        };
        let ut = self.on("fx_ut_on").then(|| {
            (
                self.g("fx_ut_width"),
                self.g("fx_ut_mono"),
                self.g("fx_ut_hp"),
                self.g("fx_ut_lp"),
                self.g("fx_ut_bal"),
            )
        });
        if let Some((_, mono, ..)) = ut {
            if mono > 21.0 && (mono - self.ut_mono_f).abs() > 0.5 {
                self.ut_mono.set(mono, sr);
                self.ut_mono_f = mono;
            }
        }
        let rv_type = self.g("fx_rv_type").round() as i32;
        let rv = self.on("fx_rv_on").then(|| {
            (
                self.g("fx_rv_size"),
                self.g("fx_rv_decay"),
                self.g("fx_rv_damp"),
                self.g("fx_rv_pre"),
                self.g("fx_rv_width"),
                self.gm("fx_rv_mix"),
                self.g("fx_rv_dry"),
            )
        });
        for i in 0..left.len() {
            let (mut l, mut r) = (left[i], right[i]);
            if let Some((rate, det, voices, mix)) = hyp {
                let (wl, wr) = self
                    .hyper
                    .tick(l, r, rate, 6.0, 1.0 + 14.0 * det, 0.0, voices, sr);
                l += (wl - l) * mix;
                r += (wr - r) * mix;
            }
            if let Some((kind, ff, false)) = dist_flt {
                l = self.dist_f[0].tick(kind, l, ff, 0.3, 0.0, sr);
                r = self.dist_f[1].tick(kind, r, ff, 0.3, 0.0, sr);
            }
            if let Some(dp) = &dist {
                if dist_split {
                    let (ll, lh) = self.dist_x[0].split(l);
                    let (rl, rh) = self.dist_x[1].split(r);
                    l = ll + self.dist[0].tick(dp, lh, sr);
                    r = rl + self.dist[1].tick(dp, rh, sr);
                } else {
                    l = self.dist[0].tick(dp, l, sr);
                    r = self.dist[1].tick(dp, r, sr);
                }
            }
            if let Some((kind, ff, true)) = dist_flt {
                l = self.dist_f[0].tick(kind, l, ff, 0.3, 0.0, sr);
                r = self.dist_f[1].tick(kind, r, ff, 0.3, 0.0, sr);
            }
            if let Some((size, mix, mode, width, lc)) = dim {
                const MODES: [(f32, f32); 4] = [(0.25, 0.3), (0.25, 0.6), (0.25, 1.1), (0.5, 0.8)];
                let (rate, depth) = MODES[mode];
                self.dim_ph = (self.dim_ph + rate / sr).fract();
                self.dim.l.push((l + r) * 0.5);
                let tri = |p: f32| 1.0 - 4.0 * (p - 0.5).abs();
                let base = 3.0 + 9.0 * size;
                let d1 = (base + depth * tri(self.dim_ph)) * sr / 1000.0;
                let d2 = (base + depth * tri((self.dim_ph + 0.5).fract())) * sr / 1000.0;
                let w = self.dim.l.read(d1) - self.dim.l.read(d2);
                self.dim_hp += (w - self.dim_hp) * (1.0 - (-TAU * lc / sr).exp());
                let side = (w - self.dim_hp) * mix * width * 1.5;
                l += side;
                r -= side;
            }
            if let Some((shift, fb, mix, spread)) = fs {
                let wl = self.fshift[0].tick(l, shift + spread, fb, sr);
                let wr = self.fshift[1].tick(r, shift - spread, fb, sr);
                l += (wl - l) * mix;
                r += (wr - r) * mix;
            }
            if let Some((rate, depth, fb, mix)) = fl {
                let (wl, wr) = self.flanger.tick(l, r, rate, 0.5, 6.0 * depth, fb, 1, sr);
                l += (wl - l) * mix;
                r += (wr - r) * mix;
            }
            if let Some((rate, depth, fb, f, mix)) = ph {
                let w = self.phaser.tick([l, r], rate, depth, fb, f, sr);
                l += (w[0] - l) * mix;
                r += (w[1] - r) * mix;
            }
            if let Some((rate, depth, mix)) = ch {
                let (wl, wr) = self.chorus.tick(l, r, rate, 8.0, 10.0 * depth, 0.0, 2, sr);
                l += (wl - l) * mix;
                r += (wr - r) * mix;
            }
            if let Some((secs, fb, ping, hp, lp, mix, dry)) = dl {
                let d = (secs * sr).max(1.0);
                let (yl, yr) = (self.delay[0].read(d), self.delay[1].read(d));

                let mut tone = |x: f32, ch: usize| {
                    let a = 1.0 - (-TAU * lp / sr).exp();
                    self.dl_lp[ch] += (x - self.dl_lp[ch]) * a;
                    let b = 1.0 - (-TAU * hp / sr).exp();
                    self.dl_hp[ch] += (self.dl_lp[ch] - self.dl_hp[ch]) * b;
                    self.dl_lp[ch] - self.dl_hp[ch]
                };
                let (tl, tr) = (tone(yl, 0), tone(yr, 1));

                let (inl, inr) = (l * (1.0 - ping * 0.5) + 0.5 * ping * r, r * (1.0 - ping));
                self.delay[0].push(inl + fb * (tr * ping + tl * (1.0 - ping)));
                self.delay[1].push(inr + fb * (tl * ping + tr * (1.0 - ping)));

                l = l * dry + tl * mix;
                r = r * dry + tr * mix;
            }
            if let Some((th, ratio, att, rel, gain)) = cmp {
                let db = self.cmp.db(0.5 * (l.abs() + r.abs()), att, rel, sr);
                let g = 10f32.powf((comp_gain(db, th, ratio, -200.0, 1.0) + gain) / 20.0);
                l *= g;
                r *= g;
            }
            if let Some((depth, time, up, down, band_db, out_db)) = ott {
                let mut bands = [[0.0f32; 2]; 3];
                for (ch, x) in [l, r].into_iter().enumerate() {
                    let (lo, rest) = self.ott_x[ch][0].split(x);
                    let (mid, hi) = self.ott_x[ch][1].split(rest);
                    bands[0][ch] = lo;
                    bands[1][ch] = mid;
                    bands[2][ch] = hi;
                }
                let (mut ol, mut or) = (0.0, 0.0);

                const DOWN: [f32; 3] = [-30.0, -36.0, -36.0];
                const UPT: [f32; 3] = [-40.0, -42.0, -43.0];
                for b in 0..3 {
                    let lvl = self.ott_f[b].db(
                        0.5 * (bands[b][0].abs() + bands[b][1].abs()),
                        0.003 * time,
                        0.12 * time,
                        sr,
                    );
                    let gdb = comp_gain(lvl, DOWN[b], 1.0 + 65.0 * down, UPT[b], 1.0 + 3.0 * up)
                        * depth
                        + band_db[b];
                    let g = 10f32.powf(gdb / 20.0);
                    ol += bands[b][0] * g;
                    or += bands[b][1] * g;
                }
                let og = 10f32.powf(out_db / 20.0);
                l = (l * (1.0 - depth) + ol * depth) * og;
                r = (r * (1.0 - depth) + or * depth) * og;
            }
            if eq_on {
                for b in 0..3 {
                    l = self.eq[0][b].tick(l);
                    r = self.eq[1][b].tick(r);
                }
            }
            if let Some((kind, cut, res, mix)) = flt {
                let fl = self.flt[0].tick(kind, l, cut, res, 0.0, sr);
                let fr = self.flt[1].tick(kind, r, cut, res, 0.0, sr);
                l += (fl - l) * mix;
                r += (fr - r) * mix;
            }
            if let (Some(mix), Some(c)) = (cv, self.conv.as_mut()) {
                let (wl, wr) = (c[0].tick(l), c[1].tick(r));
                l += (wl - l) * mix;
                r += (wr - r) * mix;
            }
            if let Some((size, decay, damp, pre, width, mix, dry)) = rv {
                let (size, decay, damp, pre) = match rv_type {
                    1 => (size * 0.35, decay * 0.4, damp, pre * 0.5),
                    2 => (size * 0.8, decay * 0.8, (damp + 0.35).min(1.0), pre),
                    3 => (
                        (size + 0.35).min(1.0),
                        (decay * 1.8 + 0.3).min(1.0),
                        damp * 0.7,
                        pre,
                    ),
                    4 => (size, (decay * 1.3).min(1.0), damp * 0.4, pre + 0.08),
                    _ => (size, decay, damp, pre),
                };
                let (wl, wr) = self.reverb.tick(l, r, size, decay, damp, pre, width, sr);
                l = l * dry + wl * mix;
                r = r * dry + wr * mix;
            }
            if let Some((width, mono, hp, lp, bal)) = ut {
                let (mut m, mut sd) = (0.5 * (l + r), 0.5 * (l - r));
                if mono > 21.0 {
                    sd = self.ut_mono.split(sd).1;
                }
                sd *= width;
                m *= 1.0;
                l = m + sd;
                r = m - sd;
                for (ch, x) in [&mut l, &mut r].into_iter().enumerate() {
                    if hp > 21.0 {
                        let a = 1.0 - (-TAU * hp / sr).exp();
                        self.ut_f[ch][0] += (*x - self.ut_f[ch][0]) * a;
                        *x -= self.ut_f[ch][0];
                    }
                    if lp < 19900.0 {
                        let a = 1.0 - (-TAU * lp / sr).exp();
                        self.ut_f[ch][1] += (*x - self.ut_f[ch][1]) * a;
                        *x = self.ut_f[ch][1];
                    }
                }
                l *= (1.0 - bal).min(1.0);
                r *= (1.0 + bal).min(1.0);
            }
            if lc {
                l = self.lc_x[0].split(l).1;
                r = self.lc_x[1].split(r).1;
            }
            if let Some(d) = self.direct.get(i) {
                l += d;
                r += d;
            }
            l *= bus;
            r *= bus;
            if let Some((drive, ceil)) = clip {
                l = self.clip_os[0].process(l, |x| soft_clip(x * drive, ceil));
                r = self.clip_os[1].process(r, |x| soft_clip(x * drive, ceil));
            }
            left[i] = l;
            right[i] = r;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn run(on: &[(&str, f32)]) -> f32 {
        let mut c = Chain::new(48000);
        c.set(
            &on.iter()
                .map(|(k, v)| (k.to_string(), *v))
                .collect::<Vec<_>>(),
        );
        let n = 48000;
        let (mut l, mut r): (Vec<f32>, Vec<f32>) = (0..n)
            .map(|i| {
                let x = 0.5
                    * (TAU * 110.0 * i as f32 / 48000.0).sin()
                    * if i < 24000 { 1.0 } else { 0.0 };
                (x, x)
            })
            .unzip();
        for k in 0..n / 512 {
            c.process(
                &mut l[k * 512..(k + 1) * 512],
                &mut r[k * 512..(k + 1) * 512],
                140.0,
            );
        }
        assert!(l.iter().chain(r.iter()).all(|x| x.is_finite()));
        l.iter().chain(r.iter()).fold(0.0f32, |m, x| m.max(x.abs()))
    }

    #[test]
    fn every_effect_stays_bounded() {
        for key in [
            "fx_hyp_on",
            "fx_dist_on",
            "fx_fl_on",
            "fx_ph_on",
            "fx_ch_on",
            "fx_dl_on",
            "fx_cmp_on",
            "fx_ott_on",
            "fx_eq_on",
            "fx_flt_on",
            "fx_rv_on",
            "fx_lc_on",
            "fx_clip_on",
            "fx_fs_on",
            "fx_dim_on",
            "fx_cv_on",
            "fx_ut_on",
        ] {
            let peak = run(&[(key, 1.0)]);
            assert!(peak > 0.05 && peak < 4.0, "{key}: пик {peak}");
        }
    }

    #[test]
    fn reverb_tail_rings_after_input_stops() {
        let mut c = Chain::new(48000);
        c.set(&[
            ("fx_rv_on".into(), 1.0),
            ("fx_rv_decay".into(), 0.4),
            ("fx_rv_mix".into(), 1.0),
        ]);
        let mut l = vec![0.0f32; 48000];
        let mut r = vec![0.0f32; 48000];
        l[0] = 1.0;
        r[0] = 1.0;
        for k in 0..48000 / 512 {
            c.process(
                &mut l[k * 512..(k + 1) * 512],
                &mut r[k * 512..(k + 1) * 512],
                120.0,
            );
        }
        let tail: f32 = l[24000..].iter().map(|x| x * x).sum();
        assert!(tail > 1e-6, "хвоста нет");
    }

    #[test]
    fn ott_lifts_quiet_and_tames_loud() {
        let measure = |amp: f32| {
            let mut c = Chain::new(48000);
            c.set(&[("fx_ott_on".into(), 1.0), ("fx_ott_depth".into(), 1.0)]);
            let mut l: Vec<f32> = (0..24000)
                .map(|i| amp * (TAU * 1000.0 * i as f32 / 48000.0).sin())
                .collect();
            let mut r = l.clone();
            for k in 0..24000 / 512 {
                c.process(
                    &mut l[k * 512..(k + 1) * 512],
                    &mut r[k * 512..(k + 1) * 512],
                    120.0,
                );
            }
            (l[12000..].iter().map(|x| x * x).sum::<f32>() / 12000.0).sqrt() / (amp / 2f32.sqrt())
        };
        assert!(measure(0.003) > 2.0, "тихое не поднялось");
        assert!(measure(0.9) < 0.5, "громкое не прижалось");
    }

    #[test]
    fn clipper_holds_ceiling_and_low_cut_removes_lows() {
        let peak = {
            let mut c = Chain::new(48000);
            c.set(&[
                ("fx_clip_on".into(), 1.0),
                ("fx_clip_drive".into(), 12.0),
                ("fx_clip_ceil".into(), -1.0),
            ]);
            let mut l: Vec<f32> = (0..24000)
                .map(|i| 0.9 * (TAU * 100.0 * i as f32 / 48000.0).sin())
                .collect();
            let mut r = l.clone();
            c.process(&mut l, &mut r, 120.0);
            l[2000..].iter().fold(0.0f32, |m, x| m.max(x.abs()))
        };
        assert!(peak < 0.93 && peak > 0.8, "пик {peak}");

        let mut c = Chain::new(48000);
        c.set(&[("fx_lc_on".into(), 1.0), ("fx_lc_freq".into(), 200.0)]);
        let mut l: Vec<f32> = (0..48000)
            .map(|i| 0.5 * (TAU * 50.0 * i as f32 / 48000.0).sin())
            .collect();
        let mut r = l.clone();
        c.process(&mut l, &mut r, 120.0);
        let rms = (l[24000..].iter().map(|x| x * x).sum::<f32>() / 24000.0).sqrt();
        assert!(rms < 0.01, "низ остался: {rms}");
    }

    #[test]
    fn forge_reverb_and_delay_can_be_fully_wet() {
        for (on, keys) in [
            (
                "fx_rv_on",
                vec![("fx_rv_mix", 1.0), ("fx_rv_dry", 0.0), ("fx_rv_pre", 0.05)],
            ),
            (
                "fx_dl_on",
                vec![
                    ("fx_dl_mix", 1.0),
                    ("fx_dl_dry", 0.0),
                    ("fx_dl_time", 0.25),
                    ("fx_dl_fb", 0.0),
                ],
            ),
        ] {
            let mut c = Chain::new(48000);
            let mut kv: Vec<(String, f32)> = vec![(on.into(), 1.0)];
            kv.extend(keys.iter().map(|(k, v)| (k.to_string(), *v)));
            c.set(&kv);
            let mut l = vec![0.0f32; 48000];
            l[10] = 1.0;
            let mut r = l.clone();
            c.process(&mut l, &mut r, 120.0);
            assert!(l[10].abs() < 1e-3, "{on}: сухой щелчок прошёл ({})", l[10]);
            assert!(
                l[200..].iter().fold(0.0f32, |m, v| m.max(v.abs())) > 1e-3,
                "{on}: хвоста нет"
            );
        }
    }

    #[test]
    fn forge_delay_filters_the_first_echo() {
        let echo_hf = |lp: f32| {
            let mut c = Chain::new(48000);
            c.set(&[
                ("fx_dl_on".into(), 1.0),
                ("fx_dl_mix".into(), 1.0),
                ("fx_dl_dry".into(), 0.0),
                ("fx_dl_time".into(), 0.25),
                ("fx_dl_fb".into(), 0.0),
                ("fx_dl_hp".into(), 20.0),
                ("fx_dl_lp".into(), lp),
            ]);
            let mut l: Vec<f32> = (0..48000)
                .map(|i| {
                    if i < 2400 {
                        0.5 * (TAU * 9000.0 * i as f32 / 48000.0).sin()
                    } else {
                        0.0
                    }
                })
                .collect();
            let mut r = l.clone();
            c.process(&mut l, &mut r, 120.0);

            (l[24_000..26_400].iter().map(|v| v * v).sum::<f32>() / 2400.0).sqrt()
        };
        assert!(
            echo_hf(1500.0) < echo_hf(20000.0) * 0.4,
            "первое эхо без среза: {} / {}",
            echo_hf(1500.0),
            echo_hf(20000.0)
        );
    }

    #[test]
    fn dimension_widens_but_stays_mono_compatible() {
        let mut c = Chain::new(48000);
        c.set(&[
            ("fx_dim_on".into(), 1.0),
            ("fx_dim_size".into(), 0.5),
            ("fx_dim_mix".into(), 1.0),
            ("fx_dim_mode".into(), 2.0),
            ("fx_dim_lc".into(), 20.0),
        ]);
        let src: Vec<f32> = (0..48000)
            .map(|i| 0.4 * (TAU * 660.0 * i as f32 / 48000.0).sin())
            .collect();
        let (mut l, mut r) = (src.clone(), src.clone());
        c.process(&mut l, &mut r, 120.0);
        let side: f32 = l[24000..]
            .iter()
            .zip(&r[24000..])
            .map(|(a, b)| (a - b) * (a - b))
            .sum::<f32>();
        let mono_err = l[24000..]
            .iter()
            .zip(&r[24000..])
            .zip(&src[24000..])
            .map(|((a, b), x)| ((a + b) * 0.5 - x).abs())
            .fold(0.0f32, f32::max);
        assert!(side > 1.0, "ширины нет: {side}");
        assert!(mono_err < 1e-3, "в моно звук другой: {mono_err}");
    }

    #[test]
    fn freq_shifter_moves_a_tone() {
        let mut c = Chain::new(48000);
        c.set(&[
            ("fx_fs_on".into(), 1.0),
            ("fx_fs_shift".into(), 200.0),
            ("fx_fs_fb".into(), 0.0),
            ("fx_fs_mix".into(), 1.0),
        ]);
        let n = 48000;
        let mut l: Vec<f32> = (0..n)
            .map(|i| 0.5 * (TAU * 1000.0 * i as f32 / 48000.0).sin())
            .collect();
        let mut r = l.clone();
        c.process(&mut l, &mut r, 120.0);
        let mag = |f: f32| {
            let (mut re, mut im) = (0.0f32, 0.0f32);
            for (i, x) in l[24000..].iter().enumerate() {
                let ph = TAU * f * i as f32 / 48000.0;
                re += x * ph.cos();
                im += x * ph.sin();
            }
            (re * re + im * im).sqrt()
        };
        assert!(
            mag(1200.0) > 10.0 * mag(1000.0),
            "1,2 кГц {} / 1 кГц {}",
            mag(1200.0),
            mag(1000.0)
        );

        assert!(
            mag(1200.0) > 10.0 * mag(800.0),
            "вверх 1,2 кГц {} / вниз 800 Гц {}",
            mag(1200.0),
            mag(800.0)
        );
    }
}
