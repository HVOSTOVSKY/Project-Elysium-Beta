
use std::collections::HashMap;
use std::sync::{Arc, OnceLock};

use super::drive::Shape;
use super::filter::Kind;
use super::mods::{Dest, LfoShape, MAX_PTS, SYNC_BEATS, Source};
use super::osc::Warp;
use super::patch::{P, knob, menu};
use super::table::NAMES;

type Kv = Vec<(String, f32)>;

const BUS_DB: f32 = -10.5;

const TABLES: [(&str, &str); 20] = [
    ("growl", "Growl"),
    ("metal", "Metal"),
    ("tear", "Tear"),
    ("screech", "Screech"),
    ("yoi", "Yoi"),
    ("formant", "Vowels"),
    ("digital", "Digital"),
    ("sawsq", "Saw-Square"),
    ("fold", "Fold"),
    ("harmonic", "Harmonics"),
    ("sync", "Sync"),
    ("analog", "Analog"),
    ("user1", "User 1"),
    ("user2", "User 2"),
    ("user3", "User 3"),
    ("user4", "User 4"),
    ("user5", "User 5"),
    ("user6", "User 6"),
    ("user7", "User 7"),
    ("user8", "User 8"),
];
const FM_SRC: [&str; 3] = ["Sub", "Osc B", "Noise"];
const RATIOS: [(&str, f32); 7] = [
    ("×0,5", -12.0),
    ("×1", 0.0),
    ("×1,5", 7.0),
    ("×2", 12.0),
    ("×3", 19.0),
    ("×4", 24.0),
    ("×5", 28.0),
];
const CHAR: [(&str, Warp); 16] = [
    ("Off", Warp::Off),
    ("Bend +", Warp::BendPlus),
    ("Bend −", Warp::BendMinus),
    ("Mirror", Warp::Mirror),
    ("Asym", Warp::Asym),
    ("Quantize", Warp::Quantize),
    ("Sync", Warp::Sync),
    ("PWM", Warp::Pwm),
    ("PD Self", Warp::SelfPd),
    ("PD Sub", Warp::PdSub),
    ("AM Sub", Warp::AmSub),
    ("Dist Tube", Warp::DistTube),
    ("Dist Fold", Warp::DistFold),
    ("Odd Only", Warp::EvenOdd),
    ("Add Octave", Warp::AddHarm),
    ("Flip", Warp::Flip),
];
const MOUTH: [(&str, Option<Kind>); 13] = [
    ("Off", None),
    ("Formant", Some(Kind::Formant)),
    ("Comb +", Some(Kind::CombPlus)),
    ("Comb −", Some(Kind::CombMinus)),
    ("Ladder LP", Some(Kind::Ladder)),
    ("BP", Some(Kind::Bp)),
    ("Diffuser", Some(Kind::Diffuser)),
    ("Acid", Some(Kind::Acid)),
    ("Dirty", Some(Kind::Dirty)),
    ("Scream", Some(Kind::Scream)),
    ("Phaser", Some(Kind::PhaseF)),
    ("Ring", Some(Kind::Ring)),
    ("Ladder 18", Some(Kind::Ladder18)),
];
const RATES: [&str; 11] = [
    "2 bars", "1 bar", "1/2", "1/4", "1/4D", "1/8", "1/8T", "1/8D", "1/16", "1/16T", "1/32",
];
const PMODE: [&str; 3] = ["Free", "Trig", "Env"];
const VOICE: [&str; 3] = ["Mono Legato", "Mono", "Poly"];
const SUB_OCT: [(&str, f32); 3] = [("−1 Oct", -1.0), ("−2 Oct", -2.0), ("0 Oct", 0.0)];

fn labels<T>(l: &[(&str, T)]) -> Vec<String> {
    l.iter().map(|(n, _)| n.to_string()).collect()
}

fn strs(l: &[&str]) -> Vec<String> {
    l.iter().map(|n| n.to_string()).collect()
}

pub fn specs() -> Arc<Vec<P>> {
    static S: OnceLock<Arc<Vec<P>>> = OnceLock::new();
    S.get_or_init(|| {
        let mut o = Vec::new();
        let g = "Рык";
        menu(
            &mut o,
            "tt_table",
            "Table",
            g,
            TABLES.iter().map(|(_, l)| l.to_string()).collect(),
            0,
        );
        knob(&mut o, "tt_pos", "WT Pos", g, [0.0, 1.0, 0.0], "", false);
        knob(&mut o, "tt_oct", "Oct", g, [-2.0, 1.0, 0.0], "", false);
        knob(&mut o, "tt_fm", "FM", g, [0.0, 1.0, 0.3], "", false);
        menu(&mut o, "tt_fm_src", "FM Source", g, strs(&FM_SRC), 0);
        menu(
            &mut o,
            "tt_fm_table",
            "Table B",
            g,
            TABLES.iter().map(|(_, l)| l.to_string()).collect(),
            11,
        );
        menu(&mut o, "tt_fm_ratio", "Ratio B", g, labels(&RATIOS), 1);
        menu(&mut o, "tt_char", "Warp", g, labels(&CHAR), 0);
        knob(
            &mut o,
            "tt_char_amt",
            "Warp Amt",
            g,
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(&mut o, "tt_uni", "Unison", g, [1.0, 7.0, 2.0], "", false);
        knob(&mut o, "tt_width", "Width", g, [0.0, 1.0, 0.35], "", false);
        let g = "Пасть";
        menu(&mut o, "tt_mouth_type", "Type", g, labels(&MOUTH), 0);
        knob(&mut o, "tt_mouth", "Open", g, [0.0, 1.0, 0.5], "", false);
        knob(&mut o, "tt_mouth_res", "Res", g, [0.0, 1.0, 0.4], "", false);
        knob(&mut o, "tt_throat", "Throat", g, [0.0, 1.0, 0.0], "", false);
        knob(&mut o, "tt_sweep", "Wobble", g, [0.0, 1.0, 0.0], "", false);
        knob(&mut o, "tt_answer", "Answer", g, [0.0, 1.0, 0.0], "", false);
        knob(&mut o, "tt_jaw", "Jaw", g, [0.0, 1.0, 0.0], "", false);
        knob(&mut o, "tt_snap", "FM Snap", g, [0.0, 1.0, 0.0], "", false);
        let g = "Пульс";
        menu(
            &mut o,
            "tt_p_shape",
            "Shape",
            g,
            LfoShape::ALL.iter().map(|(_, n)| n.to_string()).collect(),
            7,
        );
        menu(&mut o, "tt_p_rate", "Rate", g, strs(&RATES), 5);
        menu(&mut o, "tt_p_mode", "Mode", g, strs(&PMODE), 1);
        knob(
            &mut o,
            "tt_p_pos",
            "→ WT Pos",
            g,
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(&mut o, "tt_p_fm", "→ FM", g, [0.0, 1.0, 0.0], "", false);
        knob(
            &mut o,
            "tt_p_mouth",
            "→ Mouth",
            g,
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(
            &mut o,
            "tt_p_pitch",
            "→ Pitch",
            g,
            [0.0, 12.0, 0.0],
            "st",
            false,
        );
        knob(
            &mut o,
            "tt_p_rage",
            "→ Drive",
            g,
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(
            &mut o,
            "tt_p_vol",
            "→ Volume",
            g,
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(
            &mut o,
            "tt_p_shift",
            "→ Shift",
            g,
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(
            &mut o,
            "tt_p_phase",
            "→ Phaser",
            g,
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(&mut o, "tt_p_peak", "→ Peak", g, [0.0, 1.0, 0.0], "", false);
        let hidden = "~Пульс";
        knob(
            &mut o,
            "tt_p_n",
            "Points",
            hidden,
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
                &mut o,
                format!("tt_p_x{k}"),
                "x",
                hidden,
                [0.0, 1.0, x],
                "",
                false,
            );
            knob(
                &mut o,
                format!("tt_p_y{k}"),
                "y",
                hidden,
                [0.0, 1.0, y],
                "",
                false,
            );
            knob(
                &mut o,
                format!("tt_p_c{k}"),
                "Curve",
                hidden,
                [-1.0, 1.0, 0.0],
                "",
                false,
            );
        }
        let g = "Ярость";
        knob(&mut o, "tt_rage", "Drive", g, [0.0, 1.0, 0.35], "", false);
        knob(
            &mut o,
            "tt_rage_mix",
            "Drive Mix",
            g,
            [0., 1., 1.],
            "",
            false,
        );
        menu(
            &mut o,
            "tt_rage_type",
            "Shape",
            g,
            Shape::ALL.iter().map(|(_, n)| n.to_string()).collect(),
            2,
        );
        knob(&mut o, "tt_bite", "Noise", g, [0.0, 1.0, 0.0], "", false);
        knob(&mut o, "tt_ott", "OTT", g, [0.0, 1.0, 0.5], "", false);
        knob(&mut o, "tt_shift", "Shift", g, [0.0, 1.0, 0.0], "", false);
        knob(&mut o, "tt_phase", "Phaser", g, [0.0, 1.0, 0.3], "", false);
        knob(&mut o, "tt_peak", "Peak", g, [0.0, 1.0, 0.0], "", false);
        knob(&mut o, "tt_metal", "Metal", g, [0.0, 1.0, 0.0], "", false);
        knob(&mut o, "tt_tame", "Tame 3k", g, [0.0, 1.0, 0.0], "", false);
        knob(&mut o, "tt_heat", "Heat", g, [0.0, 1.0, 0.4], "", false);
        let g = "Удар";
        menu(&mut o, "tt_voice", "Voice", g, strs(&VOICE), 0);
        knob(&mut o, "tt_glide", "Glide", g, [0.0, 0.5, 0.03], "s", false);
        knob(
            &mut o,
            "tt_dive",
            "Dive",
            g,
            [-24.0, 24.0, 0.0],
            "st",
            false,
        );
        knob(
            &mut o,
            "tt_dive_time",
            "Dive Time",
            g,
            [0.01, 1.0, 0.08],
            "s",
            true,
        );
        knob(
            &mut o,
            "tt_release",
            "Release",
            g,
            [0.01, 2.0, 0.08],
            "s",
            true,
        );
        knob(&mut o, "tt_pump", "Pump", g, [0.0, 1.0, 0.0], "", false);
        let g = "Sub";
        knob(&mut o, "tt_sub", "Sub", g, [0.0, 1.0, 0.7], "", false);
        menu(&mut o, "tt_sub_oct", "Oct", g, labels(&SUB_OCT), 0);
        knob(
            &mut o,
            "tt_xover",
            "Crossover",
            g,
            [60.0, 250.0, 100.0],
            "Hz",
            true,
        );
        let g = "Выход";
        knob(&mut o, "tt_wide", "Width", g, [0.0, 1.0, 0.35], "", false);
        knob(&mut o, "tt_space", "Space", g, [0.0, 1.0, 0.0], "", false);
        knob(
            &mut o,
            "tt_clip",
            "Clipper",
            g,
            [0.0, 12.0, 3.0],
            "dB",
            false,
        );
        knob(&mut o, "tt_vol", "Volume", g, [0.0, 1.5, 0.8], "", false);
        o.extend(
            super::fx::specs()
                .iter()
                .filter(|p| p.key.starts_with("fx_color_"))
                .cloned(),
        );
        knob(
            &mut o,
            "fx_out",
            "Preset Level",
            "~Выход",
            [-24.0, 24.0, 0.0],
            "dB",
            false,
        );
        let g = "Тембр";
        menu(
            &mut o,
            "tt_core",
            "Core",
            g,
            strs(&[
                "Off",
                "Tearout",
                "Riddim",
                "Neuro",
                "Deathstep",
                "Vowel",
                "Laser",
                "Reese",
                "Shred",
                "Cannon",
                "Hollow",
                "Reese Drift",
                "Talk",
                "Rubber",
                "Stack",
                "Notch",
                "Zap",
                "Fold",
                "Pluck",
                "Choir",
                "Round",
            ]),
            0,
        );
        knob(&mut o, "tt_blend", "Layer", g, [0.0, 1.0, 0.75], "", false);
        knob(&mut o, "tt_impact", "Strike", g, [0.0, 1.0, 0.6], "", false);
        knob(
            &mut o,
            "tt_ratio",
            "FM Ratio",
            g,
            [0.5, 16.0, 3.0],
            "",
            false,
        );
        knob(
            &mut o,
            "tt_speed",
            "Cycles / beat",
            g,
            [0.125, 8.0, 1.0],
            "",
            false,
        );
        knob(
            &mut o,
            "tt_travel",
            "Motion",
            g,
            [0.0, 1.0, 0.65],
            "",
            false,
        );
        knob(
            &mut o,
            "tt_ring",
            "Resonance",
            g,
            [0.0, 1.0, 0.45],
            "",
            false,
        );
        knob(&mut o, "tt_body", "Body", g, [0., 1., 0.], "", false);
        knob(&mut o, "tt_air", "Spread", g, [0., 1., 0.], "", false);
        knob(&mut o, "tt_detail", "Detail", g, [0., 1., 0.], "", false);
        knob(&mut o, "tt_chop", "Chop", g, [0.0, 1.0, 0.18], "", false);
        Arc::new(o)
    })
    .clone()
}

fn idx<T: PartialEq + Copy>(all: &[(T, &str)], x: T) -> f32 {
    all.iter().position(|(v, _)| *v == x).unwrap_or(0) as f32
}

pub fn derive(v: &HashMap<String, f32>) -> Kv {
    let spec = specs();
    let g = |k: &str| {
        v.get(k).copied().unwrap_or_else(|| {
            spec.iter()
                .find(|p| p.key == k)
                .map(|p| p.def)
                .unwrap_or(0.0)
        })
    };
    let pick = |k: &str, n: usize| (g(k).round().max(0.0) as usize).min(n - 1);
    let table = |k: &str| {
        let name = TABLES[pick(k, TABLES.len())].0;
        NAMES.iter().position(|(n, _)| *n == name).unwrap_or(0) as f32
    };
    let mut kv: Kv = Vec::new();
    let mut s = |k: &str, x: f32| kv.push((k.to_string(), x));

    if g("tt_core") > 0.5 {
        s("impact_core", g("tt_core"));
        s("impact_blend", g("tt_blend"));
        s("impact_strike", g("tt_impact"));
        s("impact_ratio", g("tt_ratio"));
        s("impact_speed", g("tt_speed"));
        s("impact_travel", g("tt_travel"));
        s("impact_ring", g("tt_ring"));
        s("impact_body", g("tt_body"));
        s("impact_air", g("tt_air"));
        s("impact_detail", g("tt_detail"));
        s("impact_chop", g("tt_chop"));
    }
    let voice = pick("tt_voice", VOICE.len());
    s("mono", if voice < 2 { 1.0 } else { 0.0 });
    s("legato", if voice == 0 { 1.0 } else { 0.0 });
    s("poly", 8.0);
    s("glide", if voice < 2 { g("tt_glide") } else { 0.0 });
    s("vel", 0.2);
    s("e1_a", 0.001);
    s("e1_h", 0.0);
    s("e1_d", 0.3);
    s("e1_s", 1.0);
    s("e1_r", g("tt_release"));
    s("e1_c", 0.6);

    s("a_on", 1.0);
    s("a_table", table("tt_table"));
    s("a_pos", g("tt_pos"));
    s("a_oct", g("tt_oct").round());
    s("a_level", 0.8);
    let uni = g("tt_uni").round().clamp(1.0, 7.0);
    s("a_uni", uni);
    s("a_det", 0.04 + 0.26 * g("tt_width"));
    s("a_blend", 0.55);
    s("a_stereo", g("tt_width"));
    s("a_rand", 0.0);
    s("a_phase", 0.0);
    s("a_route", 0.0);
    let fm_src = pick("tt_fm_src", FM_SRC.len());
    let from_b = fm_src == 1;
    s(
        "a_warp",
        idx(
            &Warp::ALL,
            match fm_src {
                1 => Warp::Fm,
                2 => Warp::FmNoise,
                _ => Warp::FmSub,
            },
        ),
    );
    s("a_wamt", g("tt_fm"));
    let (_, ch) = CHAR[pick("tt_char", CHAR.len())];
    s("a_warp2", idx(&Warp::ALL, ch));
    s("a_wamt2", g("tt_char_amt"));
    s("b_on", if from_b { 1.0 } else { 0.0 });
    s("b_table", table("tt_fm_table"));
    s("b_pos", 0.0);
    s("b_level", 1.0);
    s("b_uni", 1.0);
    s("b_oct", g("tt_oct").round());
    s("b_semi", RATIOS[pick("tt_fm_ratio", RATIOS.len())].1);
    s("b_route", 5.0); // Modulator only

    let sub = g("tt_sub");
    s("sub_on", if sub > 0.005 { 1.0 } else { 0.0 });
    s("sub_level", 0.9 * sub);
    s("sub_oct", SUB_OCT[pick("tt_sub_oct", SUB_OCT.len())].1);
    s("sub_shape", 0.0);
    s("sub_route", 4.0);
    let bite = g("tt_bite");
    s("noise_on", if bite > 0.005 { 1.0 } else { 0.0 });
    s("noise_level", 0.22 * bite);
    s("noise_color", 0.75);
    s("noise_route", 0.0);
    let heat = g("tt_heat");
    s("vd_on", if heat > 0.005 { 1.0 } else { 0.0 });
    s("vd_shape", idx(&Shape::ALL, Shape::Tube));
    s("vd_drive", 0.15 + 0.6 * heat);
    s("vd_tilt", 0.3);
    s("vd_tone", 1.0);
    s("vd_mix", 1.0);

    let (_, kind) = MOUTH[pick("tt_mouth_type", MOUTH.len())];
    let m = g("tt_mouth");
    match kind {
        Some(k) => {
            s("f1_on", 1.0);
            s("f1_type", idx(&Kind::ALL, k));
            let (lo, hi) = match k {
                Kind::Formant => (20.0f32, 20000.0f32),
                Kind::CombPlus | Kind::CombMinus => (60.0, 1500.0),
                Kind::Ladder | Kind::Acid | Kind::Dirty | Kind::Ladder18 => (120.0, 12000.0),
                Kind::Ring => (30.0, 2000.0),
                _ => (300.0, 5000.0),
            };
            s("f1_cut", lo * (hi / lo).powf(m));
            s("f1_res", g("tt_mouth_res"));
            s(
                "f1_key",
                if matches!(k, Kind::CombPlus | Kind::CombMinus) {
                    1.0
                } else {
                    0.0
                },
            );
            s(
                "f1_mix",
                if matches!(k, Kind::Formant | Kind::Bp) {
                    0.75
                } else {
                    1.0
                },
            );
            s("f1_env", 0.0);
        }
        None => s("f1_on", 0.0),
    }
    let jaw = g("tt_jaw");
    if jaw > 0.0 {
        s("c_on", 1.0);
        s("c_mode", 6.0);
        s(
            "c_table",
            NAMES.iter().position(|t| t.0 == "throat").unwrap_or(0) as f32,
        );
        s("c_pos", 0.82);
        s("c_level", 0.48 * jaw);
        s("c_cross", 0.12);
        s("c_oct", (g("tt_oct") + 1.0).min(2.0));
        s("c_rand", 0.0);
        s("c_route", 0.0);
    }
    let throat = g("tt_throat");
    let sweep = g("tt_sweep");
    if throat > 0.0 || sweep > 0.0 {
        s("f2_on", 1.0);
        s("f_serial", 1.0);
        s("f2_type", idx(&Kind::ALL, Kind::Lp24));
        s(
            "f2_cut",
            17500.0 * 2.0f32.powf(-6.6 * throat.max(0.8 * sweep)),
        );
        s("f2_key", 0.18);
        s("f2_mix", 1.0);
        s("f2_res", 0.12 + 0.36 * throat);
        s("f2_env", 0.0);
    } else {
        s("f2_on", 0.0);
    }

    s("l1_shape", g("tt_p_shape").round());
    let rate = RATES[pick("tt_p_rate", RATES.len())];
    s(
        "l1_sync",
        SYNC_BEATS
            .iter()
            .position(|(_, n)| *n == rate)
            .map(|i| i as f32 + 1.0)
            .unwrap_or(6.0),
    );
    let answer = g("tt_answer");
    if answer > 0.0 {
        let beats = SYNC_BEATS
            .iter()
            .find(|(_, n)| *n == rate)
            .map_or(1.0, |p| p.0);
        s("l3_shape", idx(&LfoShape::ALL, LfoShape::Tri));
        s("l3_mode", 1.0);
        let i = SYNC_BEATS
            .iter()
            .position(|(b, _)| (*b - beats * 2.0).abs() < 0.001)
            .or_else(|| {
                SYNC_BEATS
                    .iter()
                    .position(|(b, _)| (*b - beats * 4.0).abs() < 0.001)
            })
            .unwrap_or(3);
        s("l3_sync", (i + 1) as f32);
    }
    s(
        "l1_mode",
        match pick("tt_p_mode", 3) {
            0 => 0.0,
            1 => 1.0,
            _ => 2.0,
        },
    );
    s("l1_smooth", 0.02);
    let n = (g("tt_p_n").round() as usize).clamp(2, MAX_PTS);
    s("l1_n", n as f32);
    for k in 1..=n {
        s(&format!("l1_x{k}"), g(&format!("tt_p_x{k}")));
        s(&format!("l1_y{k}"), g(&format!("tt_p_y{k}")));
        s(&format!("l1_c{k}"), g(&format!("tt_p_c{k}")));
    }
    let mut slot = 0u8;
    let mut route = |kv: &mut Kv, src: Source, dst: Dest, amt: f32| {
        if amt.abs() < 1e-4 {
            return;
        }
        slot += 1;
        kv.push((format!("m{slot}_src"), src as usize as f32));
        kv.push((format!("m{slot}_dst"), dst as usize as f32));
        kv.push((format!("m{slot}_amt"), amt));
        kv.push((format!("m{slot}_bi"), 0.0));
    };
    route(&mut kv, Source::Lfo1, Dest::CPos, -0.78 * jaw);
    route(&mut kv, Source::Lfo1, Dest::CCross, 0.72 * jaw);
    route(&mut kv, Source::Lfo1, Dest::F2Cut, 0.66 * sweep);
    route(&mut kv, Source::Lfo3, Dest::APos, 0.44 * answer);
    route(&mut kv, Source::Lfo3, Dest::F1Cut, -0.24 * answer);
    route(&mut kv, Source::Lfo3, Dest::AWarp, 0.22 * answer);
    route(&mut kv, Source::Env2, Dest::AWarp, 0.65 * g("tt_snap"));
    route(&mut kv, Source::Lfo1, Dest::APos, g("tt_p_pos"));
    route(&mut kv, Source::Lfo1, Dest::AWarp, g("tt_p_fm"));
    route(&mut kv, Source::Lfo1, Dest::F1Cut, 0.4 * g("tt_p_mouth"));
    route(&mut kv, Source::Lfo1, Dest::APitch, g("tt_p_pitch") / 96.0);
    if from_b {
        route(&mut kv, Source::Lfo1, Dest::BPitch, g("tt_p_pitch") / 96.0);
    }
    route(
        &mut kv,
        Source::Lfo1,
        Dest::FxDistDrive,
        0.5 * g("tt_p_rage"),
    );
    route(&mut kv, Source::Lfo1, Dest::FxFsMix, 0.6 * g("tt_p_shift"));
    route(
        &mut kv,
        Source::Lfo1,
        Dest::FxFsShift,
        0.2 * g("tt_p_shift"),
    );
    route(&mut kv, Source::Lfo1, Dest::FxPhFreq, 0.5 * g("tt_p_phase"));
    route(&mut kv, Source::Lfo1, Dest::FxFltCut, 0.45 * g("tt_p_peak"));
    let vol = g("tt_vol");
    let gate = g("tt_p_vol");
    let pump = g("tt_pump");
    let base = vol * (1.0 - gate);
    route(&mut kv, Source::Lfo1, Dest::Amp, vol * gate / 1.5);
    let dive = g("tt_dive");
    kv.extend([
        ("e2_a".into(), 0.0005),
        ("e2_h".into(), 0.0),
        ("e2_d".into(), g("tt_dive_time")),
        ("e2_s".into(), 0.0),
        ("e2_r".into(), 0.01),
        ("e2_c".into(), 0.7),
    ]);
    route(&mut kv, Source::Env2, Dest::APitch, dive / 96.0);
    if from_b {
        route(&mut kv, Source::Env2, Dest::BPitch, dive / 96.0);
    }
    kv.extend([
        ("l2_shape".into(), idx(&LfoShape::ALL, LfoShape::Hit)),
        (
            "l2_sync".into(),
            SYNC_BEATS
                .iter()
                .position(|(_, n)| *n == "1/4")
                .map(|i| i as f32 + 1.0)
                .unwrap_or(6.0),
        ),
        ("l2_mode".into(), 0.0),
        ("l2_smooth".into(), 0.05),
    ]);
    route(
        &mut kv,
        Source::Lfo2,
        Dest::Amp,
        -0.9 * pump * base.max(0.05) / 1.5,
    );
    for k in slot as usize + 1..=super::mods::SLOTS {
        kv.push((format!("m{k}_amt"), 0.0));
    }
    kv.push(("vol".into(), base.max(0.0)));

    let xover = g("tt_xover");
    let w = g("tt_wide");
    kv.extend([
        ("fx_hyp_on".into(), if w > 0.005 { 1.0 } else { 0.0 }),
        ("fx_hyp_mix".into(), 0.55 * w),
        ("fx_hyp_voices".into(), 4.0),
        ("fx_hyp_detune".into(), 0.3),
        ("fx_hyp_rate".into(), 0.6),
    ]);
    let rage = g("tt_rage");
    kv.extend([
        (
            "fx_dist_on".into(),
            if rage > 0.005 || g("tt_p_rage") > 0.005 {
                1.0
            } else {
                0.0
            },
        ),
        ("fx_dist_shape".into(), g("tt_rage_type").round()),
        ("fx_dist_drive".into(), rage),
        (
            "fx_dist_align".into(),
            if g("tt_rage_mix") < 1. { 1. } else { 0. },
        ),
        ("fx_dist_mix".into(), g("tt_rage_mix")),
        ("fx_dist_tone".into(), 1.0),
        ("fx_dist_tilt".into(), 0.0),
        ("fx_dist_hp".into(), (xover * 1.6).min(400.0)),
    ]);
    let ott = g("tt_ott");
    kv.extend([
        ("fx_ott_on".into(), if ott > 0.005 { 1.0 } else { 0.0 }),
        ("fx_ott_depth".into(), ott),
        ("fx_ott_time".into(), 1.0),
        ("fx_ott_up".into(), 1.0),
        ("fx_ott_down".into(), 1.0),
    ]);
    let tame = g("tt_tame");
    let lift = if (0.5..8.5).contains(&g("tt_core")) {
        4.5 * g("tt_blend")
    } else {
        0.
    };
    kv.extend([
        (
            "fx_eq_on".into(),
            if tame > 0.005 || lift > 0. { 1.0 } else { 0.0 },
        ),
        ("fx_eq_lf".into(), 200.0),
        ("fx_eq_lg".into(), 0.0),
        ("fx_eq_mf".into(), 3500.0),
        ("fx_eq_mg".into(), -6.0 * tame),
        ("fx_eq_mq".into(), 1.6),
        ("fx_eq_hf".into(), if lift > 0. { 3050. } else { 13000. }),
        ("fx_eq_hg".into(), lift),
    ]);
    let sh = g("tt_shift");
    kv.extend([
        (
            "fx_fs_on".into(),
            if sh > 0.005 || g("tt_p_shift") > 0.005 {
                1.0
            } else {
                0.0
            },
        ),
        ("fx_fs_shift".into(), 15.0 + 380.0 * sh * sh),
        ("fx_fs_fb".into(), 0.55 * sh),
        ("fx_fs_mix".into(), 0.25 + 0.45 * sh),
    ]);
    let ph = g("tt_phase");
    kv.extend([
        ("fx_ph_on".into(), if ph > 0.005 { 1.0 } else { 0.0 }),
        ("fx_ph_rate".into(), 0.15),
        ("fx_ph_depth".into(), 0.45),
        ("fx_ph_fb".into(), 0.45),
        ("fx_ph_freq".into(), 900.0),
        ("fx_ph_mix".into(), 0.6 * ph),
    ]);
    let pk = g("tt_peak");
    kv.extend([
        ("fx_flt_on".into(), if pk > 0.005 { 1.0 } else { 0.0 }),
        ("fx_flt_type".into(), idx(&Kind::ALL, Kind::Peak)),
        ("fx_flt_cut".into(), 1100.0),
        ("fx_flt_res".into(), 0.55 + 0.35 * pk),
        ("fx_flt_mix".into(), 0.7 * pk),
    ]);
    let mt = g("tt_metal");
    kv.extend([
        ("fx_cv_on".into(), if mt > 0.005 { 1.0 } else { 0.0 }),
        ("fx_cv_ir".into(), 2.0),
        ("fx_cv_size".into(), 0.35 + 0.4 * mt),
        ("fx_cv_tone".into(), 0.75),
        ("fx_cv_mix".into(), 0.55 * mt),
    ]);
    let sp = g("tt_space");
    kv.extend([
        ("fx_rv_on".into(), if sp > 0.005 { 1.0 } else { 0.0 }),
        ("fx_rv_mix".into(), 0.3 * sp),
        ("fx_rv_size".into(), 0.35),
        ("fx_rv_decay".into(), 0.25),
        ("fx_rv_damp".into(), 0.6),
        ("fx_rv_pre".into(), 0.01),
    ]);
    kv.extend([("fx_lc_on".into(), 1.0), ("fx_lc_freq".into(), xover)]);
    kv.extend([
        ("fx_clip_on".into(), 1.0),
        ("fx_clip_drive".into(), g("tt_clip")),
        ("fx_clip_ceil".into(), -0.5),
        ("fx_bus".into(), BUS_DB + g("fx_out")),
    ]);
    for off in ["fx_fl_on", "fx_ch_on", "fx_dl_on", "fx_cmp_on"] {
        kv.push((off.into(), 0.0));
    }
    kv.extend(
        spec.iter()
            .filter(|p| p.key.starts_with("fx_color_"))
            .map(|p| (p.key.clone(), g(&p.key))),
    );
    kv.push(("fx_out".into(), 0.0));
    kv
}

#[cfg(test)]
fn presets() -> Vec<(String, Kv)> {
    super::presets::of("razlom")
}

#[cfg(test)]
#[path = "tartar_lab.rs"]
mod lab;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn every_tartar_preset_derives_known_keys() {
        let known: std::collections::HashSet<String> = super::super::patch::specs()
            .iter()
            .chain(super::super::fx::specs().iter())
            .map(|p| p.key.clone())
            .collect();
        let own: std::collections::HashSet<String> =
            specs().iter().map(|p| p.key.clone()).collect();
        let list = presets();
        assert!(list.len() >= 30, "пресетов {}", list.len());
        for (name, kv) in list {
            for (k, _) in &kv {
                assert!(
                    k == "_target" || own.contains(k),
                    "{name}: у Тартара нет ручки {k}"
                );
            }
            let v: HashMap<String, f32> = kv.into_iter().collect();
            for (k, _) in derive(&v) {
                assert!(known.contains(&k), "{name}: ядро не знает {k}");
            }
        }
    }

    pub(crate) fn analyse(kv: &Kv) -> [f32; 10] {
        analyse_with(kv, &[])
    }

    pub(crate) fn analyse_with(kv: &Kv, over: &[(&str, f32)]) -> [f32; 10] {
        use super::super::{fft::fft, fx, patch, voice};
        let sr = 48000usize;
        let mut ekv = derive(&kv.iter().cloned().collect());
        for (k, v) in over {
            ekv.retain(|(key, _)| key != k);
            ekv.push((k.to_string(), *v));
        }
        let mut syn = voice::Synth::new(patch::Patch::from_map(&patch::values(&ekv)), sr as u32);
        syn.bpm = 140.0;
        let mut chain = fx::Chain::new(sr as u32);
        chain.set(&ekv);
        let eighth = 60.0 / 140.0 / 2.0;
        let notes = [
            36u8, 36, 39, 36, 43, 41, 39, 34, 36, 36, 48, 36, 46, 43, 41, 39,
        ];
        let total = (16.0 * eighth * sr as f32) as usize;
        let (mut l, mut r) = (vec![0.0f32; total], vec![0.0f32; total]);
        let mut d = [0.0f32; 64];
        let mut t = 0;
        while t < total {
            let n = 64.min(total - t);
            let now = t as f32 / sr as f32;
            for (i, &k) in notes.iter().enumerate() {
                let on = i as f32 * eighth;
                if on >= now && on < now + n as f32 / sr as f32 {
                    syn.note_on(k, 112);
                }
                let off = on + eighth * 0.85;
                if off >= now && off < now + n as f32 / sr as f32 {
                    syn.note_off(k);
                }
            }
            let (lb, rb) = (&mut l[t..t + n], &mut r[t..t + n]);
            d[..n].fill(0.0);
            syn.render_split(lb, rb, &mut d[..n]);
            chain.set_mod(&syn.fx_mod());
            chain.process_direct(lb, rb, &d[..n], 140.0);
            t += n;
        }
        let nfft = 4096;
        let bands = [0.0f32, 90.0, 250.0, 800.0, 2500.0, 6000.0, 12000.0, 24000.0];
        let mut mid = vec![0.0f64; nfft / 2];
        let mut side = vec![0.0f64; nfft / 2];
        let mut f0 = 0;
        while f0 + nfft <= total {
            for (buf, sgn) in [(&mut mid, 1.0f32), (&mut side, -1.0)] {
                let mut re: Vec<f64> = (0..nfft)
                    .map(|i| {
                        let w = 0.5 - 0.5 * (std::f32::consts::TAU * i as f32 / nfft as f32).cos();
                        (0.5 * (l[f0 + i] + sgn * r[f0 + i]) * w) as f64
                    })
                    .collect();
                let mut im = vec![0.0f64; nfft];
                fft(&mut re, &mut im, false);
                for k in 0..nfft / 2 {
                    buf[k] += re[k] * re[k] + im[k] * im[k];
                }
            }
            f0 += nfft / 2;
        }
        let all: f64 = mid.iter().sum::<f64>() + side.iter().sum::<f64>();
        let mut out = [0.0f32; 10];
        for b in 0..7 {
            let (lo, hi) = (
                (bands[b] / sr as f32 * nfft as f32) as usize,
                (bands[b + 1] / sr as f32 * nfft as f32) as usize,
            );
            let e: f64 = (lo..hi.min(nfft / 2)).map(|k| mid[k] + side[k]).sum();
            out[b] = (10.0 * (e / all).max(1e-12).log10()) as f32;
        }
        let k120 = (120.0 / sr as f32 * nfft as f32) as usize;
        let (sl, ml): (f64, f64) = (
            (1..k120).map(|k| side[k]).sum(),
            (1..k120).map(|k| mid[k]).sum(),
        );
        out[7] = (10.0 * (sl / ml.max(1e-12)).max(1e-12).log10()) as f32;
        let rms =
            (l.iter().chain(r.iter()).map(|x| x * x).sum::<f32>() / (2 * total) as f32).sqrt();
        let peak = l.iter().chain(r.iter()).fold(0.0f32, |m, x| m.max(x.abs()));
        out[8] = 20.0 * (peak / rms.max(1e-9)).log10();
        out[9] = 20.0 * rms.max(1e-9).log10();
        out
    }

    #[test]
    #[ignore = "Manual level check before clipping"]
    fn tartar_preclip() {
        for (name, kv) in presets() {
            let m = analyse_with(&kv, &[("fx_clip_on", 0.0)]);
            eprintln!(
                "ДО КЛИППЕРА\t{name}\tпик {:.1} дБ\tRMS {:.1}",
                m[9] + m[8],
                m[9]
            );
        }
    }

    #[test]
    #[ignore = "Manual spectral analysis of presets"]
    fn tartar_quality() {
        eprintln!(
            "пресет\tсаб<90\t90-250\t250-800\t0.8-2.5к\t2.5-6к\t6-12к\t>12к\tбока<120\tпик-ф\tRMS"
        );
        for (name, kv) in presets() {
            let m = analyse(&kv);
            eprintln!(
                "{name}\t{}",
                m.iter()
                    .map(|x| format!("{x:.1}"))
                    .collect::<Vec<_>>()
                    .join("\t")
            );
        }
    }

    #[test]
    #[ignore = "Manual ELY_PROBE run with preset variations"]
    fn tartar_probe() {
        let spec = std::env::var("ELY_PROBE").unwrap_or_default();
        let (name, vars) = spec.split_once('|').unwrap_or((&spec, ""));
        let base = presets()
            .into_iter()
            .find(|(n, _)| n == name)
            .map(|(_, kv)| kv)
            .expect("нет пресета");
        for var in std::iter::once("").chain(vars.split(';')) {
            let mut kv = base.clone();
            let mut over: Vec<(String, f32)> = Vec::new();
            for pair in var.split(',').filter(|p| p.contains('=')) {
                let (k, v) = pair.split_once('=').unwrap();
                let v: f32 = v.parse().unwrap();
                if k.starts_with("tt_") {
                    kv.retain(|(key, _)| key != k);
                    kv.push((k.into(), v));
                } else {
                    over.push((k.into(), v));
                }
            }
            let ov: Vec<(&str, f32)> = over.iter().map(|(k, v)| (k.as_str(), *v)).collect();
            let m = analyse_with(&kv, &ov);
            eprintln!(
                "ПРОБА\t{var:<40}\t{}",
                m.iter()
                    .map(|x| format!("{x:.1}"))
                    .collect::<Vec<_>>()
                    .join("\t")
            );
        }
    }

    #[test]
    fn tartar_held_roles_and_contrast() {
        let mut centers = vec![];
        let mut subless = vec![];
        let mut lows = vec![];
        for (name, kv) in presets() {
            let (l, r) = super::lab::play(&kv, &[(0., 0.88, 41)], 1.);
            let peak = l.iter().chain(&r).map(|x| x.abs()).fold(0f32, f32::max);
            let rms =
                (l.iter().chain(&r).map(|x| x * x).sum::<f32>() / (2 * l.len()) as f32).sqrt();
            assert!(
                peak < 1. && rms > 0.01 && peak > 1.2 * rms,
                "{name} {peak} {rms}"
            );
            let p = super::lab::profile(&l[4800..41472], &r[4800..41472]);
            if name.starts_with("Low Layer") {
                lows.push(p.bands[0]);
            } else if !name.ends_with("+ Sub") {
                subless.push(p.bands[0]);
                centers.push(p.cen);
            }
        }
        subless.sort_by(f32::total_cmp);
        lows.sort_by(f32::total_cmp);
        assert!(subless[9 * subless.len() / 10] < -15.);
        assert!(lows[lows.len() / 2] > -6.);
        let contrast = centers
            .windows(2)
            .filter(|x| (x[0] / x[1]).log2().abs() > 0.5)
            .count();
        assert!(
            contrast > centers.len() / 3,
            "контрастных переходов {contrast}"
        );
    }

    #[test]
    fn library_has_no_twins() {
        let list = presets();
        assert!(list.len() >= 180, "пресетов {}", list.len());
        let keys = [
            "tt_table",
            "tt_fm_src",
            "tt_fm_ratio",
            "tt_char",
            "tt_mouth_type",
            "tt_p_shape",
            "tt_p_rate",
            "tt_rage_type",
            "tt_ratio",
            "tt_p_mode",
            "tt_fm_table",
            "tt_speed",
            "tt_p_n",
        ];
        let get = |kv: &Kv, k: &str| {
            kv.iter()
                .rev()
                .find(|(key, _)| key == k)
                .map(|(_, v)| *v)
                .unwrap_or(-1.0)
        };
        let mut twins = Vec::new();
        for (i, (a, ka)) in list.iter().enumerate() {
            for (b, kb) in list.iter().skip(i + 1) {
                if a.split_once(" · ").map(|x| x.0) != b.split_once(" · ").map(|x| x.0) {
                    continue;
                }
                let diff = keys
                    .iter()
                    .filter(|k| (get(ka, k) - get(kb, k)).abs() > 0.01)
                    .count();
                if diff < 2 {
                    twins.push(format!("«{a}» и «{b}» ({diff})"));
                }
            }
        }
        assert!(twins.is_empty(), "близнецы:\n{}", twins.join("\n"));
    }
}

#[test]
fn separate_mid_and_low_roles() {
    let bank = presets();
    let mut mids = 0;
    let mut cores = std::collections::HashSet::new();
    for (name, kv) in &bank {
        let params: HashMap<_, _> = derive(&kv.iter().cloned().collect()).into_iter().collect();
        if params["sub_on"] == 0. {
            mids += 1;
            assert!(params["fx_lc_freq"] >= 100., "{name}");
        }
        cores.insert(params["impact_core"] as u8);
        assert_eq!(params["noise_on"], 0., "{name}");
        assert_eq!(params["fx_cv_on"], 0., "{name}");
        assert!(params["fx_eq_hg"] <= 0., "{name}");
    }
    assert!(cores.len() >= 10);
    assert!(mids > bank.len() * 3 / 4 && mids < bank.len());
}

#[test]
fn held_tearout_has_articulated_upper_mids() {
    let kv = presets()
        .into_iter()
        .find(|(name, _)| name == "Tearout Cannon · Breach + Sub")
        .unwrap()
        .1;
    let (l, r) = lab::render_held(&kv);
    let p = lab::profile(&l[4800..70000], &r[4800..70000]);
    assert!(
        p.cen > 1800. && p.bands[4] > -17. && p.bands[6] < -10.,
        "центр {}, полосы {:?}",
        p.cen,
        p.bands
    );
}

#[test]
fn cannon_keeps_body_and_transients() {
    let bank = presets();
    for style in ["Spray", "Spiral", "Rubato"] {
        let name = format!("Tearout Cannon · {style}");
        let (_, kv) = bank.iter().find(|(n, _)| n == &name).unwrap();
        let (l, r) = lab::play(kv, &[(0., 0.95, 41)], 1.);
        let p = lab::profile(&l[4800..44544], &r[4800..44544]);
        let peak = l.iter().chain(&r).map(|x| x.abs()).fold(0f32, f32::max);
        let power = l.iter().chain(&r).map(|x| x * x).sum::<f32>() / (2 * l.len()) as f32;
        let crest = 10. * (peak * peak / power).log10();
        assert!(
            p.bands[1] > -18. && p.bands[0] < -16. && p.bands[4] > -17.,
            "{style} bands {:?}",
            p.bands
        );
        assert!((-22. ..-3.).contains(&p.side), "{style} side {}", p.side);
        assert!(
            crest > 10. && peak < 1.,
            "{style} crest {crest} peak {peak}"
        );
    }
}
