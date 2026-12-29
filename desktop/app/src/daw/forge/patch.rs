
#[path = "impact.rs"]
pub mod impact;
use std::collections::HashMap;
use std::sync::{Arc, OnceLock};

use super::drive::{DriveParams, Shape};
use super::filter::Kind;
use super::mods::{
    Curve, Dest, EnvParams, LFOS, LfoMode, LfoParams, LfoShape, MACROS, MAX_PTS, SLOTS, SYNC_BEATS,
    Slot, Source,
};
#[path = "linked.rs"]
pub mod linked;
use super::osc::{OscParams, Warp};
use super::table::NAMES;

#[derive(Clone, Debug)]
pub struct P {
    pub key: String,
    pub name: String,
    pub group: String,
    pub min: f32,
    pub max: f32,
    pub def: f32,
    pub log: bool,
    pub unit: &'static str,
    pub menu: Vec<String>,
}

pub(super) fn knob(
    out: &mut Vec<P>,
    key: impl Into<String>,
    name: &str,
    group: &str,
    [min, max, def]: [f32; 3],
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
        menu: Vec::new(),
    });
}

pub(super) fn labels(
    out: &mut Vec<P>,
    key: &str,
    name: &str,
    group: &str,
    items: &[&str],
    def: usize,
) {
    menu(
        out,
        key,
        name,
        group,
        items.iter().map(|item| (*item).to_owned()).collect(),
        def,
    );
}

pub(super) fn menu(
    out: &mut Vec<P>,
    key: &str,
    name: &str,
    group: &str,
    items: Vec<String>,
    def: usize,
) {
    let max = items.len().saturating_sub(1) as f32;
    out.push(P {
        key: key.into(),
        name: name.into(),
        group: group.into(),
        min: 0.0,
        max,
        def: def as f32,
        log: false,
        unit: "",
        menu: items,
    });
}

fn names<T>(list: &[(T, &str)]) -> Vec<String> {
    list.iter().map(|(_, n)| n.to_string()).collect()
}

fn osc_params(out: &mut Vec<P>, p: &str, title: &str, on: bool, table: usize) {
    let g = title;
    knob(
        out,
        format!("{p}_on"),
        "On",
        g,
        [0.0, 1.0, if on { 1.0 } else { 0.0 }],
        "",
        false,
    );
    menu(
        out,
        &format!("{p}_table"),
        "Table",
        g,
        NAMES.iter().map(|(_, d)| d.to_string()).collect(),
        table,
    );
    knob(
        out,
        format!("{p}_pos"),
        "WT Pos",
        g,
        [0.0, 1.0, 0.0],
        "",
        false,
    );
    knob(
        out,
        format!("{p}_level"),
        "Level",
        g,
        [0.0, 1.0, 0.75],
        "",
        false,
    );
    knob(
        out,
        format!("{p}_pan"),
        "Pan",
        g,
        [-1.0, 1.0, 0.0],
        "",
        false,
    );
    knob(
        out,
        format!("{p}_oct"),
        "Oct",
        g,
        [-4.0, 4.0, 0.0],
        "",
        false,
    );
    knob(
        out,
        format!("{p}_semi"),
        "Semi",
        g,
        [-48.0, 48.0, 0.0],
        "",
        false,
    );
    knob(
        out,
        format!("{p}_fine"),
        "Fine",
        g,
        [-100.0, 100.0, 0.0],
        "ct",
        false,
    );
    knob(
        out,
        format!("{p}_uni"),
        "Unison",
        g,
        [1.0, 16.0, 1.0],
        "",
        false,
    );
    knob(
        out,
        format!("{p}_det"),
        "Detune",
        g,
        [0.0, 1.0, 0.25],
        "",
        false,
    );
    knob(
        out,
        format!("{p}_blend"),
        "Blend",
        g,
        [0.0, 1.0, 0.6],
        "",
        false,
    );
    knob(
        out,
        format!("{p}_stereo"),
        "Stereo",
        g,
        [0.0, 1.0, 0.8],
        "",
        false,
    );
    knob(
        out,
        format!("{p}_phase"),
        "Phase",
        g,
        [0.0, 1.0, 0.0],
        "",
        false,
    );
    knob(
        out,
        format!("{p}_rand"),
        "Rand Phase",
        g,
        [0.0, 1.0, 1.0],
        "",
        false,
    );
    menu(out, &format!("{p}_warp"), "Warp", g, names(&Warp::ALL), 0);
    knob(
        out,
        format!("{p}_wamt"),
        "Warp Amt",
        g,
        [0.0, 1.0, 0.0],
        "",
        false,
    );
    menu(
        out,
        &format!("{p}_warp2"),
        "Warp 2",
        g,
        names(&Warp::ALL),
        0,
    );
    knob(
        out,
        format!("{p}_wamt2"),
        "Warp 2 Amt",
        g,
        [0.0, 1.0, 0.0],
        "",
        false,
    );
    menu(out, &format!("{p}_route"), "Route", g, route_menu(), 0);
    menu(
        out,
        &format!("{p}_stack"),
        "Unison Stack",
        g,
        super::osc::STACKS
            .iter()
            .map(|(n, _)| n.to_string())
            .collect(),
        0,
    );
    menu(
        out,
        &format!("{p}_detm"),
        "Detune Mode",
        g,
        super::osc::DET_MODES
            .iter()
            .map(|n| n.to_string())
            .collect(),
        0,
    );
}

fn env_params(out: &mut Vec<P>, p: &str, title: &str, a: f32, d: f32, s: f32, r: f32) {
    knob(
        out,
        format!("{p}_a"),
        "Attack",
        title,
        [0.0005, 10.0, a],
        "s",
        true,
    );
    knob(
        out,
        format!("{p}_h"),
        "Hold",
        title,
        [0.0, 5.0, 0.0],
        "s",
        false,
    );
    knob(
        out,
        format!("{p}_d"),
        "Decay",
        title,
        [0.001, 10.0, d],
        "s",
        true,
    );
    knob(
        out,
        format!("{p}_s"),
        "Sustain",
        title,
        [0.0, 1.0, s],
        "",
        false,
    );
    knob(
        out,
        format!("{p}_r"),
        "Release",
        title,
        [0.001, 15.0, r],
        "s",
        true,
    );
    knob(
        out,
        format!("{p}_c"),
        "Curve",
        title,
        [-1.0, 1.0, 0.6],
        "",
        false,
    );
}

fn filter_params(out: &mut Vec<P>, p: &str, title: &str, on: bool) {
    knob(
        out,
        format!("{p}_on"),
        "On",
        title,
        [0.0, 1.0, if on { 1.0 } else { 0.0 }],
        "",
        false,
    );
    menu(
        out,
        &format!("{p}_type"),
        "Type",
        title,
        names(&Kind::ALL),
        1,
    );
    knob(
        out,
        format!("{p}_cut"),
        "Cutoff",
        title,
        [20.0, 20000.0, 4000.0],
        "Hz",
        true,
    );
    knob(
        out,
        format!("{p}_res"),
        "Res",
        title,
        [0.0, 1.0, 0.15],
        "",
        false,
    );
    knob(
        out,
        format!("{p}_drive"),
        "Drive",
        title,
        [0.0, 1.0, 0.0],
        "",
        false,
    );
    knob(
        out,
        format!("{p}_key"),
        "Keytrack",
        title,
        [0.0, 1.0, 0.0],
        "",
        false,
    );
    knob(
        out,
        format!("{p}_env"),
        "Env 2",
        title,
        [-1.0, 1.0, 0.0],
        "",
        false,
    );
    knob(
        out,
        format!("{p}_mix"),
        "Mix",
        title,
        [0.0, 1.0, 1.0],
        "",
        false,
    );
}

pub fn specs() -> Arc<Vec<P>> {
    static S: OnceLock<Arc<Vec<P>>> = OnceLock::new();
    S.get_or_init(|| {
        let mut out = Vec::new();
        osc_params(&mut out, "a", "Osc A", true, 0);
        osc_params(&mut out, "b", "Osc B", false, 0);
        let mut extra = Vec::new();
        osc_params(&mut extra, "c", "Osc C", false, 0);
        out.extend(extra.into_iter().filter(|p| {
            !matches!(
                p.key.as_str(),
                "c_on" | "c_pos" | "c_pan" | "c_level" | "c_semi" | "c_route"
            )
        }));
        for i in 0..4 {
            knob(
                &mut out,
                format!("s2_id{i}"),
                "Resource",
                "~Assets",
                [0.0, 1048575.0, 0.0],
                "",
                false,
            );
        }
        for (key, group) in [("a", "Osc A"), ("b", "Osc B"), ("c", "Osc C")] {
            menu(
                &mut out,
                &format!("{key}_linked"),
                "Source",
                group,
                vec!["Internal".into(), "Imported".into()],
                0,
            );
        }
        let g = "Osc C";
        knob(&mut out, "c_on", "On", g, [0.0, 1.0, 0.0], "", false);
        menu(
            &mut out,
            "c_src",
            "Sample",
            g,
            super::noise::GRAINS
                .iter()
                .map(|(_, n)| n.to_string())
                .collect(),
            0,
        );
        knob(&mut out, "c_cross", "A × C", g, [0.0, 1.0, 0.0], "", false);
        knob(&mut out, "c_level", "Level", g, [0.0, 1.0, 0.7], "", false);
        knob(&mut out, "c_pan", "Pan", g, [-1.0, 1.0, 0.0], "", false);
        knob(&mut out, "c_pos", "WT Pos", g, [0.0, 1.0, 0.3], "", false);
        knob(&mut out, "c_scan", "Scan", g, [-1.0, 1.0, 0.0], "", false);
        knob(
            &mut out,
            "c_density",
            "Density",
            g,
            [0.5, 200.0, 30.0],
            "/s",
            true,
        );
        knob(
            &mut out,
            "c_len",
            "Grain Len",
            g,
            [0.005, 1.0, 0.08],
            "s",
            true,
        );
        knob(&mut out, "c_semi", "Semi", g, [-24.0, 24.0, 0.0], "", false);
        menu(
            &mut out,
            "c_key",
            "Keytrack",
            g,
            vec!["Off".into(), "On".into()],
            1,
        );
        knob(
            &mut out,
            "c_rpos",
            "Rand Pos",
            g,
            [0.0, 1.0, 0.05],
            "",
            false,
        );
        knob(
            &mut out,
            "c_rpitch",
            "Rand Pitch",
            g,
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(
            &mut out,
            "c_rpan",
            "Rand Pan",
            g,
            [0.0, 1.0, 0.3],
            "",
            false,
        );
        menu(
            &mut out,
            "c_dir",
            "Direction",
            g,
            vec!["Forward".into(), "Reverse".into(), "Random".into()],
            0,
        );
        menu(&mut out, "c_route", "Route", g, route_menu(), 0);
        menu(
            &mut out,
            "c_mode",
            "Mode",
            g,
            vec![
                "Grains".into(),
                "Sample Loop".into(),
                "Sample Ping-Pong".into(),
                "Sample One-Shot".into(),
                "Multisample".into(),
                "Spectral".into(),
                "Wavetable".into(),
            ],
            0,
        );
        menu(
            &mut out,
            "c_swarp",
            "Spectral Warp",
            g,
            super::spectral::WARPS
                .iter()
                .map(|n| n.to_string())
                .collect(),
            0,
        );
        knob(
            &mut out,
            "c_samt",
            "Spectral Amt",
            g,
            [0.0, 1.0, 0.5],
            "",
            false,
        );
        menu(
            &mut out,
            "c_multi",
            "SFZ",
            g,
            (1..=super::multi::SLOTS)
                .map(|n| format!("User {n}"))
                .collect(),
            0,
        );
        knob(&mut out, "sub_on", "On", "Sub", [0.0, 1.0, 0.0], "", false);
        knob(
            &mut out,
            "sub_level",
            "Level",
            "Sub",
            [0.0, 1.0, 0.6],
            "",
            false,
        );
        knob(
            &mut out,
            "sub_oct",
            "Oct",
            "Sub",
            [-2.0, 0.0, -1.0],
            "",
            false,
        );
        menu(
            &mut out,
            "sub_shape",
            "Shape",
            "Sub",
            vec!["Sine".into(), "Triangle".into(), "Square".into()],
            0,
        );
        menu(&mut out, "sub_route", "Route", "Sub", route_menu(), 3);
        knob(
            &mut out,
            "noise_on",
            "On",
            "Noise",
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(
            &mut out,
            "noise_level",
            "Level",
            "Noise",
            [0.0, 1.0, 0.3],
            "",
            false,
        );
        knob(
            &mut out,
            "noise_color",
            "Color",
            "Noise",
            [0.0, 1.0, 1.0],
            "",
            false,
        );
        menu(&mut out, "noise_route", "Route", "Noise", route_menu(), 0);
        menu(
            &mut out,
            "noise_type",
            "Type",
            "Noise",
            super::noise::NOISES
                .iter()
                .map(|(_, n)| n.to_string())
                .collect(),
            0,
        );
        menu(
            &mut out,
            "noise_key",
            "Keytrack",
            "Noise",
            vec!["Off".into(), "On".into()],
            0,
        );
        filter_params(&mut out, "f1", "Filter 1", true);
        filter_params(&mut out, "f2", "Filter 2", false);
        menu(
            &mut out,
            "f_serial",
            "Filter Routing",
            "Filter 1",
            vec!["Parallel".into(), "Serial".into()],
            0,
        );
        knob(
            &mut out,
            "vd_on",
            "On",
            "Voice Drive",
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        menu(
            &mut out,
            "vd_shape",
            "Shape",
            "Voice Drive",
            names(&Shape::ALL),
            0,
        );
        knob(
            &mut out,
            "vd_drive",
            "Drive",
            "Voice Drive",
            [0.0, 1.0, 0.3],
            "",
            false,
        );
        knob(
            &mut out,
            "vd_tilt",
            "Tilt",
            "Voice Drive",
            [-1.0, 1.0, 0.0],
            "",
            false,
        );
        knob(
            &mut out,
            "vd_tone",
            "Tone",
            "Voice Drive",
            [0.0, 1.0, 0.85],
            "",
            false,
        );
        knob(
            &mut out,
            "vd_mix",
            "Mix",
            "Voice Drive",
            [0.0, 1.0, 1.0],
            "",
            false,
        );
        env_params(&mut out, "e1", "Env 1 (Amp)", 0.002, 0.4, 0.8, 0.25);
        env_params(&mut out, "e2", "Env 2", 0.002, 0.35, 0.0, 0.3);
        env_params(&mut out, "e3", "Env 3", 0.01, 0.8, 0.0, 0.5);
        env_params(&mut out, "e4", "Env 4", 0.5, 1.0, 1.0, 1.0);
        for i in 1..=LFOS {
            let g = format!("LFO {i}");
            menu(
                &mut out,
                &format!("l{i}_shape"),
                "Shape",
                &g,
                names(&LfoShape::ALL),
                1,
            );
            knob(
                &mut out,
                format!("l{i}_rate"),
                "Rate",
                &g,
                [0.01, 40.0, 2.0],
                "Hz",
                true,
            );
            let mut sync = vec!["Free".to_string()];
            sync.extend(SYNC_BEATS.iter().map(|(_, n)| n.to_string()));
            menu(&mut out, &format!("l{i}_sync"), "Sync", &g, sync, 0);
            menu(
                &mut out,
                &format!("l{i}_mode"),
                "Mode",
                &g,
                names(&LfoMode::ALL),
                1,
            );
            knob(
                &mut out,
                format!("l{i}_phase"),
                "Phase",
                &g,
                [0.0, 1.0, 0.0],
                "",
                false,
            );
            knob(
                &mut out,
                format!("l{i}_smooth"),
                "Smooth",
                &g,
                [0.0, 1.0, 0.0],
                "",
                false,
            );
            knob(
                &mut out,
                format!("l{i}_delay"),
                "Delay",
                &g,
                [0.0, 4.0, 0.0],
                "s",
                false,
            );
            knob(
                &mut out,
                format!("l{i}_rise"),
                "Rise",
                &g,
                [0.0, 4.0, 0.0],
                "s",
                false,
            );
            let hidden = format!("~LFO {i}");
            knob(
                &mut out,
                format!("l{i}_n"),
                "Points",
                &hidden,
                [0.0, MAX_PTS as f32, 3.0],
                "",
                false,
            );
            for k in 1..=MAX_PTS {
                let (x, y) = match k {
                    1 => (0.0, 0.0),
                    2 => (0.5, 1.0),
                    3 => (1.0, 0.0),
                    _ => (1.0, 0.0),
                };
                knob(
                    &mut out,
                    format!("l{i}_x{k}"),
                    "x",
                    &hidden,
                    [0.0, 1.0, x],
                    "",
                    false,
                );
                knob(
                    &mut out,
                    format!("l{i}_y{k}"),
                    "y",
                    &hidden,
                    [0.0, 1.0, y],
                    "",
                    false,
                );
                knob(
                    &mut out,
                    format!("l{i}_c{k}"),
                    "Curve",
                    &hidden,
                    [-1.0, 1.0, 0.0],
                    "",
                    false,
                );
            }
        }
        for i in 1..=SLOTS {
            menu(
                &mut out,
                &format!("m{i}_src"),
                &format!("{i}: Source"),
                "Matrix",
                names(&Source::ALL),
                0,
            );
            menu(
                &mut out,
                &format!("m{i}_via"),
                &format!("{i}: Via"),
                "Matrix",
                names(&Source::ALL),
                0,
            );
            let dests: Vec<String> = Dest::ALL.iter().map(|(_, n, _)| n.to_string()).collect();
            menu(
                &mut out,
                &format!("m{i}_dst"),
                &format!("{i}: Dest"),
                "Matrix",
                dests,
                0,
            );
            knob(
                &mut out,
                format!("m{i}_amt"),
                &format!("{i}: Amount"),
                "Matrix",
                [-1.0, 1.0, 0.0],
                "",
                false,
            );
            menu(
                &mut out,
                &format!("m{i}_bi"),
                &format!("{i}: Polarity"),
                "Matrix",
                vec!["Unipolar".into(), "Bipolar".into()],
                0,
            );
        }
        for i in 1..=MACROS {
            knob(
                &mut out,
                format!("mc{i}"),
                &format!("Macro {i}"),
                "Macros",
                [0.0, 1.0, 0.0],
                "",
                false,
            );
        }
        knob(
            &mut out,
            "poly",
            "Voices",
            "Voice",
            [1.0, 32.0, 16.0],
            "",
            false,
        );
        knob(
            &mut out,
            "wheel",
            "Wheel",
            "Macros",
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(
            &mut out,
            "master_tune",
            "Tune",
            "Voice",
            [-12.0, 12.0, 0.0],
            "st",
            false,
        );
        knob(
            &mut out,
            "mono",
            "Mono",
            "Voice",
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(
            &mut out,
            "legato",
            "Legato",
            "Voice",
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(
            &mut out,
            "glide",
            "Glide",
            "Voice",
            [0.0, 2.0, 0.0],
            "s",
            false,
        );
        knob(
            &mut out,
            "vel",
            "Velocity",
            "Voice",
            [0.0, 1.0, 0.5],
            "",
            false,
        );
        knob(
            &mut out,
            "vol",
            "Volume",
            "Voice",
            [0.0, 1.5, 0.8],
            "",
            false,
        );
        knob(
            &mut out,
            "drift",
            "Drift",
            "Voice",
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        for j in 1..=2 {
            let group = format!("FX{}: Sends", j + 1);
            knob(
                &mut out,
                format!("send{j}_gain"),
                "Return",
                &group,
                [0., 2., 1.],
                "",
                false,
            );
            for (i, label) in ["A", "B", "C", "Noise", "Sub", "Filter 1", "Filter 2"]
                .iter()
                .enumerate()
            {
                knob(
                    &mut out,
                    format!("send{j}_{i}"),
                    label,
                    &group,
                    [0., 1., 0.],
                    "",
                    false,
                );
            }
        }
        for i in 0..16 {
            knob(
                &mut out,
                format!("point{i}_addr"),
                "Point",
                "~LFO",
                [0., 128., 0.],
                "",
                false,
            );
        }
        knob(
            &mut out,
            "impact_core",
            "Core",
            "~Tartar",
            [0.0, 20.0, 0.0],
            "",
            false,
        );
        knob(
            &mut out,
            "impact_blend",
            "Layer",
            "~Tartar",
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(
            &mut out,
            "impact_strike",
            "Strike",
            "~Tartar",
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(
            &mut out,
            "impact_ratio",
            "FM Ratio",
            "~Tartar",
            [0.5, 16.0, 3.0],
            "",
            false,
        );
        knob(
            &mut out,
            "impact_speed",
            "Cycles / beat",
            "~Tartar",
            [0.125, 8.0, 1.0],
            "",
            false,
        );
        knob(
            &mut out,
            "impact_travel",
            "Motion",
            "~Tartar",
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(
            &mut out,
            "impact_ring",
            "Resonance",
            "~Tartar",
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(
            &mut out,
            "impact_body",
            "Body",
            "~Tartar",
            [0., 1., 0.],
            "",
            false,
        );
        knob(
            &mut out,
            "impact_air",
            "Spread",
            "~Tartar",
            [0., 1., 0.],
            "",
            false,
        );
        knob(
            &mut out,
            "impact_detail",
            "Detail",
            "~Tartar",
            [0., 1., 0.],
            "",
            false,
        );
        knob(
            &mut out,
            "impact_chop",
            "Chop",
            "~Tartar",
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        Arc::new(out)
    })
    .clone()
}

pub fn values(given: &[(String, f32)]) -> HashMap<String, f32> {
    let mut v: HashMap<String, f32> = specs().iter().map(|p| (p.key.clone(), p.def)).collect();
    for (k, x) in given {
        v.insert(k.clone(), *x);
    }
    v
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Route {
    F1,
    F2,
    Both,
    Bypass,
    Direct,
    Silent,
    Bus2,
}

pub fn route_menu() -> Vec<String> {
    [
        "1",
        "2",
        "1+2",
        "Bypass",
        "Direct Out",
        "Mod Only",
        "FX Bus 2",
    ]
    .iter()
    .map(|s| s.to_string())
    .collect()
}

impl Route {
    fn from(x: f32) -> Route {
        match x.round() as i32 {
            1 => Route::F2,
            2 => Route::Both,
            3 => Route::Bypass,
            4 => Route::Direct,
            5 => Route::Silent,
            6 => Route::Bus2,
            _ => Route::F1,
        }
    }
}

#[derive(Clone, Copy, Debug)]
pub struct FilterParams {
    pub on: bool,
    pub kind: Kind,
    pub cut: f32,
    pub res: f32,
    pub drive: f32,
    pub key: f32,
    pub env: f32,
    pub mix: f32,
}

#[derive(Clone)]
pub struct Patch {
    pub osc: [OscParams; 3],
    pub bank: Option<Arc<linked::Bank>>,
    pub linked: [bool; 3],
    pub table: [String; 3],
    pub route: [Route; 2],
    pub sub_on: bool,
    pub sub_level: f32,
    pub sub_oct: i32,
    pub sub_shape: u8,
    pub sub_route: Route,
    pub noise_on: bool,
    pub noise_level: f32,
    pub noise_color: f32,
    pub noise_route: Route,
    pub noise_buf: Option<std::sync::Arc<Vec<f32>>>,
    pub noise_key: bool,
    pub gran: super::grain::GrainParams,
    pub gran_buf: Option<std::sync::Arc<Vec<f32>>>,
    pub cross: f32,
    pub gran_route: Route,
    pub spectral: Option<std::sync::Arc<super::spectral::Spectrum>>,
    pub spec_warp: (usize, f32),
    pub multi: Option<std::sync::Arc<super::multi::Multi>>,
    pub filt: [FilterParams; 2],
    pub serial: bool,
    pub vdrive: Option<DriveParams>,
    pub env: [EnvParams; 4],
    pub lfo: [LfoParams; LFOS],
    pub slots: Vec<Slot>,
    pub sends: [[f32; 7]; 2],
    pub send_active: [bool; 2],
    pub send_gain: [f32; 2],
    pub points: Vec<(usize, usize, usize)>,
    pub impact: impact::Params,
    pub wheel: f32,
    pub tune: f32,
    pub macros: [f32; MACROS],
    pub poly: usize,
    pub mono: bool,
    pub legato: bool,
    pub glide: f32,
    pub vel: f32,
    pub vol: f32,
    pub drift: f32,
}

impl Patch {
    pub fn layer(&self, i: usize) -> Option<&linked::Layer> {
        if self.linked[i] {
            self.bank.as_ref()?.layers[i].as_ref()
        } else {
            None
        }
    }

    pub fn from_map(v: &HashMap<String, f32>) -> Patch {
        let g = |k: &str| v.get(k).copied().unwrap_or(0.0);
        let on = |k: &str| g(k) >= 0.5;
        let osc = |p: &str| OscParams {
            on: on(&format!("{p}_on")),
            level: g(&format!("{p}_level")),
            pan: g(&format!("{p}_pan")),
            octave: g(&format!("{p}_oct")).round() as i32,
            semi: g(&format!("{p}_semi")).round() as i32,
            fine: g(&format!("{p}_fine")),
            pos: g(&format!("{p}_pos")),
            unison: g(&format!("{p}_uni")).round().clamp(1.0, 16.0) as usize,
            detune: g(&format!("{p}_det")),
            blend: g(&format!("{p}_blend")),
            stereo: g(&format!("{p}_stereo")),
            phase: g(&format!("{p}_phase")),
            rand: g(&format!("{p}_rand")),
            warp: Warp::from_index(g(&format!("{p}_warp"))),
            warp_amt: g(&format!("{p}_wamt")),
            warp2: Warp::from_index(g(&format!("{p}_warp2"))),
            warp2_amt: g(&format!("{p}_wamt2")),
            stack: g(&format!("{p}_stack")).round().clamp(0.0, 5.0) as u8,
            det_mode: g(&format!("{p}_detm")).round().clamp(0.0, 3.0) as u8,
        };
        let table = |p: &str| {
            let i = g(&format!("{p}_table")).round().max(0.0) as usize;
            NAMES
                .get(i)
                .map(|(n, _)| n.to_string())
                .unwrap_or_else(|| "analog".into())
        };
        let filt = |p: &str| FilterParams {
            on: on(&format!("{p}_on")),
            kind: Kind::from_index(g(&format!("{p}_type"))),
            cut: g(&format!("{p}_cut")),
            res: g(&format!("{p}_res")),
            drive: g(&format!("{p}_drive")),
            key: g(&format!("{p}_key")),
            env: g(&format!("{p}_env")),
            mix: g(&format!("{p}_mix")),
        };
        let env = |p: &str| EnvParams {
            attack: g(&format!("{p}_a")),
            hold: g(&format!("{p}_h")),
            decay: g(&format!("{p}_d")),
            sustain: g(&format!("{p}_s")),
            release: g(&format!("{p}_r")),
            curve: g(&format!("{p}_c")),
        };
        let lfo = |i: usize| {
            let n = (g(&format!("l{i}_n")).round() as usize).clamp(2, MAX_PTS);
            let pts: Vec<(f32, f32, f32)> = (1..=n)
                .map(|k| {
                    (
                        g(&format!("l{i}_x{k}")),
                        g(&format!("l{i}_y{k}")),
                        g(&format!("l{i}_c{k}")),
                    )
                })
                .collect();
            LfoParams {
                shape: LfoShape::from_index(g(&format!("l{i}_shape"))),
                rate: g(&format!("l{i}_rate")),
                sync: g(&format!("l{i}_sync")).round().max(0.0) as usize,
                mode: LfoMode::from_index(g(&format!("l{i}_mode"))),
                phase: g(&format!("l{i}_phase")),
                smooth: g(&format!("l{i}_smooth")),
                delay: g(&format!("l{i}_delay")),
                rise: g(&format!("l{i}_rise")),
                curve: Curve::from_points(&pts),
            }
        };
        let slots: Vec<Slot> = (1..=SLOTS)
            .map(|n| Slot {
                src: Source::from_index(g(&format!("m{n}_src"))),
                via: Source::from_index(g(&format!("m{n}_via"))),
                dest: Dest::from_index(g(&format!("m{n}_dst"))),
                amount: g(&format!("m{n}_amt")),
                bipolar: on(&format!("m{n}_bi")),
            })
            .filter(|s| s.src != Source::None && s.dest != Dest::None && s.amount != 0.0)
            .collect();
        let sends: [[f32; 7]; 2] =
            std::array::from_fn(|j| std::array::from_fn(|i| g(&format!("send{}_{i}", j + 1))));
        let send_active = std::array::from_fn(|j| {
            let first = Dest::Send1From0 as usize + 7 * j;
            sends[j].iter().any(|x| *x > 0.)
                || slots
                    .iter()
                    .any(|s| (first..first + 7).contains(&(s.dest as usize)))
        });
        let points = (0..16)
            .filter_map(|i| {
                let addr = g(&format!("point{i}_addr")).round() as usize;
                (1..=LFOS * MAX_PTS).contains(&addr).then(|| {
                    (
                        (addr - 1) / MAX_PTS,
                        (addr - 1) % MAX_PTS,
                        Dest::Point0 as usize + i,
                    )
                })
            })
            .collect();
        Patch {
            sends,
            send_active,
            points,
            send_gain: [g("send1_gain"), g("send2_gain")],
            osc: [osc("a"), osc("b"), osc("c")],
            linked: [on("a_linked"), on("b_linked"), on("c_linked")],
            bank: None,
            table: [table("a"), table("b"), table("c")],
            route: [Route::from(g("a_route")), Route::from(g("b_route"))],
            sub_on: on("sub_on"),
            sub_level: g("sub_level"),
            sub_oct: g("sub_oct").round() as i32,
            sub_shape: g("sub_shape").round() as u8,
            sub_route: Route::from(g("sub_route")),
            noise_on: on("noise_on"),
            noise_level: g("noise_level"),
            noise_color: g("noise_color"),
            noise_route: Route::from(g("noise_route")),
            noise_buf: {
                let i = g("noise_type").round().max(0.0) as usize;
                (i > 0 && on("noise_on"))
                    .then(|| {
                        super::noise::NOISES
                            .get(i)
                            .map(|(n, _)| super::noise::get(n))
                    })
                    .flatten()
            },
            noise_key: on("noise_key"),
            gran: super::grain::GrainParams {
                on: on("c_on"),
                level: g("c_level"),
                pan: g("c_pan"),
                pos: g("c_pos"),
                scan: g("c_scan"),
                density: g("c_density"),
                len: g("c_len"),
                semi: g("c_semi"),
                keytrack: on("c_key"),
                rand_pos: g("c_rpos"),
                rand_pitch: g("c_rpitch"),
                rand_pan: g("c_rpan"),
                dir: g("c_dir").round().clamp(0.0, 2.0) as u8,
                mode: g("c_mode").round().clamp(0.0, 6.0) as u8,
            },
            gran_buf: (on("c_on") && g("c_mode") < 4.0 && !on("c_linked"))
                .then(|| {
                    let i = g("c_src").round().max(0.0) as usize;
                    super::noise::GRAINS
                        .get(i)
                        .map(|(n, _)| super::noise::get(n))
                })
                .flatten(),
            cross: g("c_cross"),
            gran_route: Route::from(g("c_route")),
            spectral: (on("c_on") && !on("c_linked") && g("c_mode").round() as i32 == 5).then(
                || {
                    let i = g("c_src").round().max(0.0) as usize;
                    super::spectral::get(
                        super::noise::GRAINS
                            .get(i)
                            .map(|(n, _)| *n)
                            .unwrap_or("choir"),
                    )
                },
            ),
            spec_warp: (g("c_swarp").round().max(0.0) as usize, g("c_samt")),
            multi: (on("c_on") && !on("c_linked") && g("c_mode").round() as i32 == 4)
                .then(|| super::multi::get(g("c_multi").round().clamp(0.0, 3.0) as usize + 1))
                .flatten(),
            filt: [filt("f1"), filt("f2")],
            serial: on("f_serial"),
            vdrive: on("vd_on").then(|| DriveParams {
                shape: Shape::from_index(g("vd_shape")),
                drive: g("vd_drive"),
                mix: g("vd_mix"),
                tilt: g("vd_tilt"),
                tone: g("vd_tone"),
                out: 1.0,
            }),
            env: [env("e1"), env("e2"), env("e3"), env("e4")],
            lfo: std::array::from_fn(|i| lfo(i + 1)),
            slots,
            impact: impact::Params {
                model: g("impact_core").round().clamp(0., 20.) as u8,
                blend: g("impact_blend").clamp(0.0, 1.0),
                impact: g("impact_strike").clamp(0.0, 1.0),
                ratio: g("impact_ratio").clamp(0.5, 16.0),
                speed: g("impact_speed").clamp(0.125, 8.0),
                travel: g("impact_travel").clamp(0.0, 1.0),
                ring: g("impact_ring").clamp(0.0, 1.0),
                body: g("impact_body").clamp(0., 1.),
                air: g("impact_air").clamp(0., 1.),
                detail: g("impact_detail").clamp(0., 1.),
                chop: g("impact_chop").clamp(0.0, 1.0),
            },
            wheel: g("wheel"),
            tune: g("master_tune"),
            macros: std::array::from_fn(|i| g(&format!("mc{}", i + 1))),
            poly: g("poly").round().clamp(1.0, 32.0) as usize,
            mono: on("mono"),
            legato: on("legato"),
            glide: g("glide"),
            vel: g("vel"),
            vol: g("vol"),
            drift: g("drift"),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn registry_keys_unique_and_defaults_build() {
        let s = specs();
        let mut keys: Vec<&str> = s.iter().map(|p| p.key.as_str()).collect();
        keys.sort();
        let n = keys.len();
        keys.dedup();
        assert_eq!(n, keys.len(), "дубли ключей");
        assert!(n > 150, "ручек {n}");
        let p = Patch::from_map(&values(&[]));
        assert!(p.osc[0].on && !p.osc[1].on && p.filt[0].on);
        assert_eq!(p.table[0], "analog");
    }
}
