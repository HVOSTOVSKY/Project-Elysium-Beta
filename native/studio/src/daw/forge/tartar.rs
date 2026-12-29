//! Tartar — DAW.
use std::collections::HashMap;
use std::sync::{Arc, OnceLock};

use super::drive::Shape;
use super::filter::Kind;
use super::mods::{Dest, LfoShape, MAX_PTS, SYNC_BEATS, Source};
use super::osc::Warp;
use super::patch::P;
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

fn knob(
    o: &mut Vec<P>,
    key: &str,
    name: &str,
    group: &str,
    min: f32,
    max: f32,
    def: f32,
    unit: &'static str,
    log: bool,
) {
    o.push(P {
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

fn menu(o: &mut Vec<P>, key: &str, name: &str, group: &str, items: Vec<String>, def: usize) {
    let max = items.len().saturating_sub(1) as f32;
    o.push(P {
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
        knob(&mut o, "tt_pos", "WT Pos", g, 0.0, 1.0, 0.0, "", false);
        knob(&mut o, "tt_oct", "Oct", g, -2.0, 1.0, 0.0, "", false);
        knob(&mut o, "tt_fm", "FM", g, 0.0, 1.0, 0.3, "", false);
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
            0.0,
            1.0,
            0.0,
            "",
            false,
        );
        knob(&mut o, "tt_uni", "Unison", g, 1.0, 7.0, 2.0, "", false);
        knob(&mut o, "tt_width", "Width", g, 0.0, 1.0, 0.35, "", false);
        let g = "Пасть";
        menu(&mut o, "tt_mouth_type", "Type", g, labels(&MOUTH), 0);
        knob(&mut o, "tt_mouth", "Open", g, 0.0, 1.0, 0.5, "", false);
        knob(&mut o, "tt_mouth_res", "Res", g, 0.0, 1.0, 0.4, "", false);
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
        knob(&mut o, "tt_p_pos", "→ WT Pos", g, 0.0, 1.0, 0.0, "", false);
        knob(&mut o, "tt_p_fm", "→ FM", g, 0.0, 1.0, 0.0, "", false);
        knob(&mut o, "tt_p_mouth", "→ Mouth", g, 0.0, 1.0, 0.0, "", false);
        knob(
            &mut o,
            "tt_p_pitch",
            "→ Pitch",
            g,
            0.0,
            12.0,
            0.0,
            "st",
            false,
        );
        knob(&mut o, "tt_p_rage", "→ Drive", g, 0.0, 1.0, 0.0, "", false);
        knob(&mut o, "tt_p_vol", "→ Volume", g, 0.0, 1.0, 0.0, "", false);
        knob(&mut o, "tt_p_shift", "→ Shift", g, 0.0, 1.0, 0.0, "", false);
        knob(
            &mut o,
            "tt_p_phase",
            "→ Phaser",
            g,
            0.0,
            1.0,
            0.0,
            "",
            false,
        );
        knob(&mut o, "tt_p_peak", "→ Peak", g, 0.0, 1.0, 0.0, "", false);
        let hidden = "~Пульс";
        knob(
            &mut o,
            "tt_p_n",
            "Points",
            hidden,
            0.0,
            MAX_PTS as f32,
            3.0,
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
                &format!("tt_p_x{k}"),
                "x",
                hidden,
                0.0,
                1.0,
                x,
                "",
                false,
            );
            knob(
                &mut o,
                &format!("tt_p_y{k}"),
                "y",
                hidden,
                0.0,
                1.0,
                y,
                "",
                false,
            );
            knob(
                &mut o,
                &format!("tt_p_c{k}"),
                "Curve",
                hidden,
                -1.0,
                1.0,
                0.0,
                "",
                false,
            );
        }
        let g = "Ярость";
        knob(&mut o, "tt_rage", "Drive", g, 0.0, 1.0, 0.35, "", false);
        menu(
            &mut o,
            "tt_rage_type",
            "Shape",
            g,
            Shape::ALL.iter().map(|(_, n)| n.to_string()).collect(),
            2,
        );
        knob(&mut o, "tt_bite", "Noise", g, 0.0, 1.0, 0.0, "", false);
        knob(&mut o, "tt_ott", "OTT", g, 0.0, 1.0, 0.5, "", false);

        knob(&mut o, "tt_shift", "Shift", g, 0.0, 1.0, 0.0, "", false);
        knob(&mut o, "tt_phase", "Phaser", g, 0.0, 1.0, 0.3, "", false);
        knob(&mut o, "tt_peak", "Peak", g, 0.0, 1.0, 0.0, "", false);

        knob(&mut o, "tt_metal", "Metal", g, 0.0, 1.0, 0.0, "", false);
        knob(&mut o, "tt_tame", "Tame 3k", g, 0.0, 1.0, 0.0, "", false);

        knob(&mut o, "tt_heat", "Heat", g, 0.0, 1.0, 0.4, "", false);
        let g = "Удар";
        menu(&mut o, "tt_voice", "Voice", g, strs(&VOICE), 0);
        knob(&mut o, "tt_glide", "Glide", g, 0.0, 0.5, 0.03, "s", false);
        knob(&mut o, "tt_dive", "Dive", g, -24.0, 24.0, 0.0, "st", false);
        knob(
            &mut o,
            "tt_dive_time",
            "Dive Time",
            g,
            0.01,
            1.0,
            0.08,
            "s",
            true,
        );
        knob(
            &mut o,
            "tt_release",
            "Release",
            g,
            0.01,
            2.0,
            0.08,
            "s",
            true,
        );
        knob(&mut o, "tt_pump", "Pump", g, 0.0, 1.0, 0.0, "", false);
        let g = "Sub";
        knob(&mut o, "tt_sub", "Sub", g, 0.0, 1.0, 0.7, "", false);
        menu(&mut o, "tt_sub_oct", "Oct", g, labels(&SUB_OCT), 0);
        knob(
            &mut o,
            "tt_xover",
            "Crossover",
            g,
            60.0,
            250.0,
            100.0,
            "Hz",
            true,
        );
        let g = "Выход";
        knob(&mut o, "tt_wide", "Width", g, 0.0, 1.0, 0.35, "", false);
        knob(&mut o, "tt_space", "Space", g, 0.0, 1.0, 0.0, "", false);
        knob(&mut o, "tt_clip", "Clipper", g, 0.0, 12.0, 3.0, "dB", false);
        knob(&mut o, "tt_vol", "Volume", g, 0.0, 1.5, 0.8, "", false);

        knob(
            &mut o,
            "fx_out",
            "Preset Level",
            "~Выход",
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
    s("b_route", 5.0);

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
    s("f2_on", 0.0);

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
        ("fx_dist_mix".into(), 1.0),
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
    kv.extend([
        ("fx_eq_on".into(), if tame > 0.005 { 1.0 } else { 0.0 }),
        ("fx_eq_lf".into(), 200.0),
        ("fx_eq_lg".into(), 0.0),
        ("fx_eq_mf".into(), 3500.0),
        ("fx_eq_mg".into(), -6.0 * tame),
        ("fx_eq_mq".into(), 1.6),
        ("fx_eq_hf".into(), 13000.0),
        ("fx_eq_hg".into(), 0.0),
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
    kv.push(("fx_out".into(), 0.0));
    kv
}

struct T(Kv);

impl T {
    fn new() -> T {
        T(Vec::new())
    }
    fn s(mut self, k: &str, x: f32) -> T {
        self.0.retain(|(key, _)| key != k);
        self.0.push((k.into(), x));
        self
    }
    fn sel(self, k: &str, label: &str) -> T {
        let spec = specs();
        let p = spec
            .iter()
            .find(|p| p.key == k)
            .unwrap_or_else(|| panic!("нет ручки {k}"));
        let i = p
            .menu
            .iter()
            .position(|m| m == label)
            .unwrap_or_else(|| panic!("{k}: нет пункта «{label}»"));
        self.s(k, i as f32)
    }
    fn table(self, t: &str, pos: f32) -> T {
        self.sel("tt_table", t).s("tt_pos", pos)
    }
    fn fm_sub(self, amt: f32) -> T {
        self.sel("tt_fm_src", "Sub").s("tt_fm", amt)
    }
    fn fm_b(self, amt: f32, table: &str, ratio: &str) -> T {
        self.sel("tt_fm_src", "Osc B")
            .s("tt_fm", amt)
            .sel("tt_fm_table", table)
            .sel("tt_fm_ratio", ratio)
    }
    fn mouth(self, kind: &str, open: f32, res: f32) -> T {
        self.sel("tt_mouth_type", kind)
            .s("tt_mouth", open)
            .s("tt_mouth_res", res)
    }
    fn to(self, pos: f32, fm: f32, mouth: f32) -> T {
        self.s("tt_p_pos", pos)
            .s("tt_p_fm", fm)
            .s("tt_p_mouth", mouth)
    }
    fn lvl(self, db: f32) -> T {
        self.s("_target", db)
    }
    fn done(self) -> Kv {
        self.0
    }
}

const TUNED: &[(&str, &[(&str, f32)])] = &[
    (
        "Брострэп · Визг-2011",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.450),
            ("tt_p_shift", 0.100),
            ("tt_pos", 0.650),
            ("tt_fm", 0.350),
            ("tt_mouth", 0.720),
            ("tt_heat", 0.600),
            ("tt_ott", 0.575),
            ("tt_width", 0.200),
            ("tt_wide", 0.650),
            ("tt_p_pos", 0.250),
            ("tt_p_mouth", 0.750),
        ],
    ),
    (
        "Брострэп · Визгливая кошка",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.450),
            ("tt_p_shift", 0.100),
            ("tt_pos", 0.750),
            ("tt_fm", 0.425),
            ("tt_mouth", 0.530),
            ("tt_mouth_res", 0.475),
            ("tt_heat", 0.600),
            ("tt_rage", 0.580),
            ("tt_ott", 0.575),
            ("tt_uni", 2.000),
            ("tt_width", 0.550),
            ("tt_wide", 0.700),
            ("tt_p_pos", 0.550),
            ("tt_p_fm", 0.250),
            ("tt_p_mouth", 0.425),
        ],
    ),
    (
        "Брострэп · Грузовик",
        &[
            ("tt_shift", 0.150),
            ("tt_phase", 0.350),
            ("tt_p_shift", 0.200),
            ("tt_p_phase", 0.300),
            ("tt_pos", 0.962),
            ("tt_fm", 0.075),
            ("tt_mouth", 0.580),
            ("tt_mouth_res", 0.713),
            ("tt_heat", 0.700),
            ("tt_rage", 0.710),
            ("tt_ott", 0.312),
            ("tt_uni", 3.000),
            ("tt_width", 0.550),
            ("tt_wide", 0.450),
            ("tt_p_fm", 0.000),
            ("tt_p_mouth", 0.850),
        ],
    ),
    (
        "Брострэп · Гудок",
        &[
            ("tt_shift", 0.250),
            ("tt_phase", 0.150),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.800),
            ("tt_fm", 0.375),
            ("tt_mouth_res", 0.725),
            ("tt_heat", 0.700),
            ("tt_rage", 0.660),
            ("tt_ott", 0.350),
            ("tt_width", 0.550),
            ("tt_wide", 0.700),
            ("tt_bite", 0.263),
            ("tt_p_pos", 0.425),
            ("tt_p_fm", 0.350),
            ("tt_p_mouth", 0.425),
        ],
    ),
    (
        "Брострэп · Двухтактный",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.250),
            ("tt_p_phase", 0.300),
            ("tt_pos", 0.325),
            ("tt_fm", 0.425),
            ("tt_mouth", 0.620),
            ("tt_mouth_res", 0.550),
            ("tt_heat", 0.550),
            ("tt_rage", 0.570),
            ("tt_width", 0.400),
            ("tt_wide", 0.650),
            ("tt_char_amt", 0.450),
            ("tt_bite", 0.150),
            ("tt_p_fm", 0.350),
            ("tt_p_mouth", 0.750),
        ],
    ),
    (
        "Брострэп · Дрель",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.400),
            ("tt_p_shift", 0.200),
            ("tt_p_phase", 0.100),
            ("tt_pos", 0.550),
            ("tt_fm", 0.050),
            ("tt_mouth", 0.720),
            ("tt_mouth_res", 0.575),
            ("tt_heat", 0.200),
            ("tt_rage", 0.570),
            ("tt_ott", 0.350),
            ("tt_width", 0.550),
            ("tt_wide", 0.150),
            ("tt_p_pos", 0.350),
        ],
    ),
    (
        "Брострэп · Клешня",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.100),
            ("tt_pos", 0.812),
            ("tt_mouth", 0.730),
            ("tt_mouth_res", 0.663),
            ("tt_heat", 0.700),
            ("tt_rage", 0.630),
            ("tt_wide", 0.600),
            ("tt_char_amt", 0.450),
            ("tt_bite", 0.225),
            ("tt_p_pos", 0.150),
            ("tt_p_mouth", 0.750),
        ],
    ),
    (
        "Брострэп · Космический краб",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.500),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.825),
            ("tt_mouth", 0.730),
            ("tt_mouth_res", 0.650),
            ("tt_heat", 0.750),
            ("tt_rage", 0.570),
            ("tt_ott", 0.463),
            ("tt_width", 0.550),
            ("tt_wide", 0.550),
            ("tt_char_amt", 0.450),
            ("tt_bite", 0.150),
            ("tt_p_mouth", 0.650),
        ],
    ),
    (
        "Брострэп · Лазерная пушка",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.100),
            ("tt_peak", 0.250),
            ("tt_p_phase", 0.100),
            ("tt_p_peak", 0.200),
            ("tt_pos", 0.225),
            ("tt_heat", 0.350),
            ("tt_rage", 0.470),
            ("tt_width", 0.500),
            ("tt_bite", 0.075),
            ("tt_p_pos", 0.213),
            ("tt_p_fm", 0.150),
        ],
    ),
    (
        "Брострэп · Мегафон",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.000),
            ("tt_p_shift", 0.200),
            ("tt_fm", 0.500),
            ("tt_mouth", 0.480),
            ("tt_mouth_res", 0.413),
            ("tt_heat", 0.750),
            ("tt_rage", 0.660),
            ("tt_ott", 0.425),
            ("tt_width", 0.550),
            ("tt_wide", 0.050),
            ("tt_bite", 0.225),
            ("tt_p_fm", 0.350),
            ("tt_p_mouth", 0.650),
        ],
    ),
    (
        "Брострэп · Монстр-трак",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.050),
            ("tt_pos", 0.238),
            ("tt_fm", 0.450),
            ("tt_mouth", 0.630),
            ("tt_mouth_res", 0.762),
            ("tt_heat", 0.750),
            ("tt_rage", 0.630),
            ("tt_width", 0.700),
            ("tt_wide", 0.650),
            ("tt_bite", 0.150),
            ("tt_p_pos", 0.062),
            ("tt_p_fm", 0.388),
            ("tt_p_mouth", 0.850),
        ],
    ),
    (
        "Брострэп · Пикирующий",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.500),
            ("tt_peak", 0.200),
            ("tt_p_phase", 0.050),
            ("tt_p_peak", 0.050),
            ("tt_mouth", 0.700),
            ("tt_rage", 0.570),
            ("tt_ott", 0.538),
            ("tt_p_pos", 0.375),
            ("tt_p_mouth", 0.575),
        ],
    ),
    (
        "Брострэп · Пила-зверь",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.450),
            ("tt_p_shift", 0.050),
            ("tt_p_phase", 0.300),
            ("tt_fm", 0.500),
            ("tt_mouth", 0.680),
            ("tt_mouth_res", 0.625),
            ("tt_heat", 0.500),
            ("tt_rage", 0.570),
            ("tt_uni", 2.000),
            ("tt_width", 0.650),
            ("tt_wide", 0.450),
            ("tt_bite", 0.150),
            ("tt_p_fm", 0.450),
            ("tt_p_mouth", 0.450),
        ],
    ),
    (
        "Брострэп · Разлёт",
        &[
            ("tt_p_phase", 0.100),
            ("tt_fm", 0.050),
            ("tt_mouth", 0.730),
            ("tt_mouth_res", 0.625),
            ("tt_heat", 0.300),
            ("tt_rage", 0.580),
            ("tt_ott", 0.575),
            ("tt_width", 0.700),
            ("tt_wide", 0.600),
            ("tt_bite", 0.188),
            ("tt_p_pos", 0.162),
            ("tt_p_fm", 0.075),
            ("tt_p_mouth", 0.750),
        ],
    ),
    (
        "Брострэп · Ракета",
        &[
            ("tt_phase", 0.100),
            ("tt_peak", 0.100),
            ("tt_p_shift", 0.200),
            ("tt_pos", 0.188),
            ("tt_fm", 0.150),
            ("tt_mouth", 0.450),
            ("tt_mouth_res", 0.538),
            ("tt_heat", 0.200),
            ("tt_rage", 0.340),
            ("tt_ott", 0.575),
            ("tt_width", 0.400),
            ("tt_wide", 0.650),
            ("tt_char_amt", 0.150),
            ("tt_bite", 0.038),
            ("tt_p_pos", 0.312),
            ("tt_p_fm", 0.150),
        ],
    ),
    (
        "Брострэп · Робот-бас",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.200),
            ("tt_p_shift", 0.050),
            ("tt_p_phase", 0.200),
            ("tt_mouth_res", 0.825),
            ("tt_heat", 0.650),
            ("tt_rage", 0.660),
            ("tt_ott", 0.463),
            ("tt_wide", 0.700),
            ("tt_char_amt", 0.250),
            ("tt_bite", 0.263),
            ("tt_p_pos", 0.075),
            ("tt_p_fm", 0.425),
            ("tt_p_mouth", 0.338),
        ],
    ),
    (
        "Брострэп · Сварка",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.650),
            ("tt_peak", 0.250),
            ("tt_pos", 0.775),
            ("tt_fm", 0.550),
            ("tt_mouth_res", 0.338),
            ("tt_heat", 0.300),
            ("tt_rage", 0.390),
            ("tt_ott", 0.388),
            ("tt_uni", 4.000),
            ("tt_width", 0.400),
            ("tt_wide", 0.700),
            ("tt_bite", 0.188),
            ("tt_p_pos", 0.250),
            ("tt_p_fm", 0.450),
            ("tt_p_mouth", 0.625),
        ],
    ),
    (
        "Брострэп · Свисток судьи",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.600),
            ("tt_p_shift", 0.200),
            ("tt_pos", 0.975),
            ("tt_fm", 0.300),
            ("tt_mouth_res", 0.875),
            ("tt_wide", 0.150),
            ("tt_bite", 0.225),
            ("tt_p_fm", 0.138),
            ("tt_p_mouth", 0.550),
        ],
    ),
    (
        "Брострэп · Сирена",
        &[
            ("tt_shift", 0.100),
            ("tt_phase", 0.350),
            ("tt_peak", 0.200),
            ("tt_p_phase", 0.200),
            ("tt_p_peak", 0.150),
            ("tt_pos", 0.150),
            ("tt_mouth_res", 0.750),
            ("tt_heat", 0.700),
            ("tt_ott", 0.538),
            ("tt_wide", 0.150),
            ("tt_char_amt", 0.150),
            ("tt_bite", 0.075),
            ("tt_p_pos", 0.188),
            ("tt_p_mouth", 0.688),
        ],
    ),
    (
        "Брострэп · Скрежет",
        &[
            ("tt_shift", 0.250),
            ("tt_phase", 0.100),
            ("tt_peak", 0.200),
            ("tt_p_phase", 0.050),
            ("tt_heat", 0.200),
            ("tt_ott", 0.350),
        ],
    ),
    (
        "Брострэп · Старый робот",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.000),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.813),
            ("tt_fm", 0.475),
            ("tt_mouth", 0.610),
            ("tt_mouth_res", 0.525),
            ("tt_heat", 0.750),
            ("tt_ott", 0.275),
            ("tt_uni", 3.000),
            ("tt_width", 0.550),
            ("tt_wide", 0.150),
            ("tt_bite", 0.263),
            ("tt_p_pos", 0.450),
            ("tt_p_fm", 0.388),
            ("tt_p_mouth", 0.663),
        ],
    ),
    (
        "Брострэп · Стерео-визг",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.600),
            ("tt_p_phase", 0.100),
            ("tt_pos", 0.600),
            ("tt_mouth_res", 0.650),
            ("tt_rage", 0.520),
            ("tt_wide", 0.700),
            ("tt_bite", 0.150),
            ("tt_p_fm", 0.000),
        ],
    ),
    (
        "Брострэп · Стробоскоп",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.400),
            ("tt_p_shift", 0.300),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.762),
            ("tt_fm", 0.275),
            ("tt_mouth", 0.780),
            ("tt_mouth_res", 0.613),
            ("tt_heat", 0.600),
            ("tt_rage", 0.660),
            ("tt_ott", 0.387),
            ("tt_uni", 3.000),
            ("tt_width", 0.550),
            ("tt_wide", 0.650),
            ("tt_bite", 0.225),
            ("tt_p_pos", 0.350),
            ("tt_p_fm", 0.000),
            ("tt_p_mouth", 0.375),
        ],
    ),
    (
        "Брострэп · Трансформер",
        &[
            ("tt_phase", 0.100),
            ("tt_pos", 0.350),
            ("tt_fm", 0.550),
            ("tt_mouth", 0.670),
            ("tt_mouth_res", 0.162),
            ("tt_rage", 0.570),
            ("tt_ott", 0.575),
            ("tt_uni", 4.000),
            ("tt_wide", 0.200),
            ("tt_char_amt", 0.550),
            ("tt_bite", 0.150),
            ("tt_p_mouth", 0.450),
        ],
    ),
    (
        "Брострэп · Тяга",
        &[
            ("tt_phase", 0.150),
            ("tt_p_shift", 0.100),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.825),
            ("tt_fm", 0.475),
            ("tt_mouth", 0.570),
            ("tt_mouth_res", 0.713),
            ("tt_heat", 0.600),
            ("tt_uni", 2.000),
            ("tt_wide", 0.550),
            ("tt_char_amt", 0.450),
            ("tt_p_pos", 0.162),
            ("tt_p_fm", 0.425),
            ("tt_p_mouth", 0.825),
        ],
    ),
    (
        "Брострэп · Тяжёлый металл",
        &[
            ("tt_phase", 0.450),
            ("tt_fm", 0.150),
            ("tt_mouth", 0.730),
            ("tt_mouth_res", 0.575),
            ("tt_ott", 0.650),
            ("tt_width", 0.200),
            ("tt_wide", 0.250),
            ("tt_p_mouth", 0.525),
        ],
    ),
    (
        "Брострэп · Финальный визг",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.000),
            ("tt_peak", 0.250),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.325),
            ("tt_mouth", 0.540),
            ("tt_mouth_res", 0.425),
            ("tt_rage", 0.330),
            ("tt_ott", 0.275),
            ("tt_uni", 6.000),
            ("tt_wide", 0.200),
            ("tt_char_amt", 0.500),
            ("tt_bite", 0.150),
            ("tt_p_mouth", 0.450),
        ],
    ),
    (
        "Брострэп · Фреза",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.000),
            ("tt_peak", 0.200),
            ("tt_p_peak", 0.200),
            ("tt_mouth", 0.480),
            ("tt_mouth_res", 0.488),
            ("tt_heat", 0.500),
            ("tt_rage", 0.510),
            ("tt_ott", 0.425),
            ("tt_uni", 3.000),
            ("tt_wide", 0.600),
            ("tt_p_pos", 0.550),
            ("tt_p_fm", 0.275),
            ("tt_p_mouth", 0.550),
        ],
    ),
    (
        "Брострэп · Хохот",
        &[
            ("tt_phase", 0.550),
            ("tt_p_phase", 0.050),
            ("tt_fm", 0.425),
            ("tt_mouth", 0.350),
            ("tt_mouth_res", 0.775),
            ("tt_heat", 0.650),
            ("tt_rage", 0.660),
            ("tt_ott", 0.650),
            ("tt_uni", 3.000),
            ("tt_wide", 0.450),
            ("tt_bite", 0.225),
            ("tt_p_fm", 0.250),
            ("tt_p_mouth", 0.750),
        ],
    ),
    (
        "Брострэп · Хрустальный визг",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.450),
            ("tt_p_shift", 0.050),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.350),
            ("tt_fm", 0.300),
            ("tt_mouth", 0.720),
            ("tt_mouth_res", 0.538),
            ("tt_heat", 0.700),
            ("tt_rage", 0.550),
            ("tt_ott", 0.575),
            ("tt_width", 0.550),
            ("tt_bite", 0.263),
            ("tt_p_fm", 0.025),
        ],
    ),
    (
        "Воббл · Гласный воббл",
        &[
            ("tt_shift", 0.150),
            ("tt_phase", 0.450),
            ("tt_p_phase", 0.050),
            ("tt_pos", 0.113),
            ("tt_fm", 0.250),
            ("tt_mouth", 0.380),
            ("tt_mouth_res", 0.800),
            ("tt_heat", 0.750),
            ("tt_rage", 0.560),
            ("tt_ott", 0.463),
            ("tt_width", 0.550),
            ("tt_wide", 0.000),
            ("tt_bite", 0.263),
            ("tt_p_pos", 0.550),
            ("tt_p_mouth", 0.425),
        ],
    ),
    (
        "Воббл · Гребёнка-воббл",
        &[
            ("tt_phase", 0.600),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.773),
            ("tt_fm", 0.250),
            ("tt_mouth", 0.600),
            ("tt_mouth_res", 0.613),
            ("tt_heat", 0.750),
            ("tt_rage", 0.510),
            ("tt_ott", 0.538),
            ("tt_uni", 3.000),
            ("tt_width", 0.500),
            ("tt_wide", 0.700),
            ("tt_bite", 0.263),
            ("tt_p_fm", 0.150),
        ],
    ),
    (
        "Воббл · Грязный 2010",
        &[
            ("tt_phase", 0.450),
            ("tt_peak", 0.050),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.625),
            ("tt_fm", 0.125),
            ("tt_mouth", 0.680),
            ("tt_mouth_res", 0.675),
            ("tt_heat", 0.600),
            ("tt_rage", 0.460),
            ("tt_ott", 0.575),
            ("tt_width", 0.250),
            ("tt_wide", 0.500),
            ("tt_bite", 0.225),
            ("tt_p_pos", 0.025),
            ("tt_p_fm", 0.000),
            ("tt_p_mouth", 0.850),
        ],
    ),
    (
        "Воббл · Дабовый",
        &[
            ("tt_shift", 0.050),
            ("tt_p_shift", 0.100),
            ("tt_p_phase", 0.100),
            ("tt_pos", 0.555),
            ("tt_fm", 0.175),
            ("tt_mouth", 0.530),
            ("tt_mouth_res", 0.863),
            ("tt_heat", 0.700),
            ("tt_rage", 0.510),
            ("tt_uni", 3.000),
            ("tt_width", 0.700),
            ("tt_wide", 0.200),
            ("tt_bite", 0.113),
            ("tt_p_pos", 0.250),
            ("tt_p_mouth", 0.950),
        ],
    ),
    (
        "Воббл · Двойной",
        &[
            ("tt_shift", 0.350),
            ("tt_phase", 0.600),
            ("tt_p_phase", 0.050),
            ("tt_pos", 0.810),
            ("tt_fm", 0.350),
            ("tt_mouth", 0.570),
            ("tt_mouth_res", 0.650),
            ("tt_heat", 0.700),
            ("tt_rage", 0.530),
            ("tt_ott", 0.463),
            ("tt_width", 0.450),
            ("tt_wide", 0.600),
            ("tt_p_fm", 0.275),
            ("tt_p_mouth", 0.475),
        ],
    ),
    (
        "Воббл · Йоу-йоу",
        &[
            ("tt_shift", 0.350),
            ("tt_phase", 0.250),
            ("tt_p_shift", 0.300),
            ("tt_pos", 0.713),
            ("tt_fm", 0.463),
            ("tt_mouth", 0.430),
            ("tt_mouth_res", 0.488),
            ("tt_heat", 0.600),
            ("tt_rage", 0.480),
            ("tt_uni", 4.000),
            ("tt_width", 0.550),
            ("tt_wide", 0.600),
            ("tt_bite", 0.150),
            ("tt_p_fm", 0.287),
            ("tt_p_mouth", 0.450),
        ],
    ),
    (
        "Воббл · Квадратный воббл",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.250),
            ("tt_p_phase", 0.200),
            ("tt_fm", 0.062),
            ("tt_mouth", 0.600),
            ("tt_mouth_res", 0.725),
            ("tt_heat", 0.600),
            ("tt_rage", 0.530),
            ("tt_uni", 3.000),
            ("tt_width", 0.550),
            ("tt_wide", 0.550),
            ("tt_bite", 0.150),
        ],
    ),
    (
        "Воббл · Квак-квак",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.350),
            ("tt_p_shift", 0.050),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.363),
            ("tt_fm", 0.325),
            ("tt_mouth", 0.630),
            ("tt_mouth_res", 0.725),
            ("tt_heat", 0.700),
            ("tt_rage", 0.530),
            ("tt_ott", 0.387),
            ("tt_uni", 3.000),
            ("tt_width", 0.650),
            ("tt_wide", 0.450),
            ("tt_bite", 0.225),
            ("tt_p_pos", 0.113),
            ("tt_p_mouth", 0.888),
        ],
    ),
    (
        "Воббл · Кислотный воббл",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.100),
            ("tt_mouth", 0.580),
            ("tt_mouth_res", 0.475),
            ("tt_heat", 0.250),
            ("tt_rage", 0.410),
            ("tt_uni", 4.000),
            ("tt_width", 0.450),
            ("tt_wide", 0.500),
            ("tt_p_mouth", 0.512),
        ],
    ),
    (
        "Воббл · Классика восьмыми",
        &[
            ("tt_phase", 0.650),
            ("tt_mouth", 0.630),
            ("tt_mouth_res", 0.762),
            ("tt_heat", 0.750),
            ("tt_rage", 0.510),
            ("tt_ott", 0.463),
            ("tt_uni", 3.000),
            ("tt_width", 0.600),
            ("tt_bite", 0.150),
            ("tt_p_pos", 0.225),
            ("tt_p_fm", 0.038),
            ("tt_p_mouth", 0.975),
        ],
    ),
    (
        "Воббл · Кольцевой",
        &[
            ("tt_shift", 0.050),
            ("tt_phase", 0.250),
            ("tt_peak", 0.050),
            ("tt_p_shift", 0.050),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.425),
            ("tt_fm", 0.325),
            ("tt_mouth", 0.580),
            ("tt_mouth_res", 0.450),
            ("tt_heat", 0.600),
            ("tt_rage", 0.360),
            ("tt_ott", 0.575),
            ("tt_uni", 4.000),
            ("tt_wide", 0.550),
            ("tt_bite", 0.150),
            ("tt_p_pos", 0.150),
            ("tt_p_fm", 0.150),
            ("tt_p_mouth", 0.312),
        ],
    ),
    (
        "Воббл · Медленный зверь",
        &[
            ("tt_shift", 0.100),
            ("tt_phase", 0.400),
            ("tt_p_shift", 0.100),
            ("tt_p_phase", 0.250),
            ("tt_pos", 0.225),
            ("tt_fm", 0.250),
            ("tt_mouth", 0.520),
            ("tt_mouth_res", 0.775),
            ("tt_heat", 0.600),
            ("tt_rage", 0.470),
            ("tt_ott", 0.575),
            ("tt_uni", 3.000),
            ("tt_width", 0.450),
            ("tt_wide", 0.550),
            ("tt_bite", 0.150),
            ("tt_p_fm", 0.225),
            ("tt_p_mouth", 0.838),
        ],
    ),
    (
        "Воббл · Насосный",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.400),
            ("tt_p_phase", 0.300),
            ("tt_pos", 1.000),
            ("tt_fm", 0.025),
            ("tt_mouth", 0.680),
            ("tt_mouth_res", 0.713),
            ("tt_heat", 0.650),
            ("tt_rage", 0.510),
            ("tt_uni", 3.000),
            ("tt_width", 0.500),
            ("tt_wide", 0.700),
            ("tt_bite", 0.075),
            ("tt_p_fm", 0.038),
            ("tt_p_mouth", 0.450),
        ],
    ),
    (
        "Воббл · Нежный",
        &[
            ("tt_shift", 0.100),
            ("tt_phase", 0.350),
            ("tt_p_shift", 0.050),
            ("tt_p_phase", 0.100),
            ("tt_pos", 0.663),
            ("tt_fm", 0.200),
            ("tt_mouth", 0.610),
            ("tt_mouth_res", 0.663),
            ("tt_heat", 0.750),
            ("tt_rage", 0.400),
            ("tt_ott", 0.387),
            ("tt_uni", 3.000),
            ("tt_width", 0.650),
            ("tt_wide", 0.650),
            ("tt_bite", 0.113),
            ("tt_p_pos", 0.150),
            ("tt_p_fm", 0.150),
            ("tt_p_mouth", 0.488),
        ],
    ),
    (
        "Воббл · Обратный",
        &[
            ("tt_phase", 0.200),
            ("tt_pos", 0.550),
            ("tt_fm", 0.250),
            ("tt_mouth", 0.570),
            ("tt_mouth_res", 0.650),
            ("tt_heat", 0.600),
            ("tt_rage", 0.330),
            ("tt_width", 0.550),
            ("tt_wide", 0.150),
            ("tt_p_pos", 0.188),
        ],
    ),
    (
        "Воббл · Плавный хаос",
        &[
            ("tt_phase", 0.200),
            ("tt_p_shift", 0.100),
            ("tt_pos", 0.885),
            ("tt_fm", 0.250),
            ("tt_mouth_res", 0.775),
            ("tt_heat", 0.700),
            ("tt_rage", 0.510),
            ("tt_ott", 0.463),
            ("tt_uni", 3.000),
            ("tt_width", 0.550),
            ("tt_wide", 0.700),
            ("tt_bite", 0.263),
            ("tt_p_pos", 0.275),
        ],
    ),
    (
        "Воббл · Половинки",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.100),
            ("tt_p_phase", 0.250),
            ("tt_pos", 0.650),
            ("tt_mouth", 0.630),
            ("tt_mouth_res", 0.725),
            ("tt_heat", 0.700),
            ("tt_rage", 0.560),
            ("tt_ott", 0.425),
            ("tt_uni", 3.000),
            ("tt_width", 0.650),
            ("tt_wide", 0.500),
            ("tt_bite", 0.038),
            ("tt_p_pos", 0.238),
            ("tt_p_mouth", 0.662),
        ],
    ),
    (
        "Воббл · Пульсар",
        &[
            ("tt_phase", 0.400),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.962),
            ("tt_mouth", 0.710),
            ("tt_mouth_res", 0.663),
            ("tt_heat", 0.700),
            ("tt_rage", 0.480),
            ("tt_uni", 3.000),
            ("tt_width", 0.450),
            ("tt_wide", 0.650),
            ("tt_char_amt", 0.363),
            ("tt_bite", 0.263),
            ("tt_p_pos", 0.150),
        ],
    ),
    (
        "Воббл · Разгон",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.450),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.612),
            ("tt_mouth", 0.630),
            ("tt_mouth_res", 0.762),
            ("tt_heat", 0.600),
            ("tt_rage", 0.530),
            ("tt_ott", 0.425),
            ("tt_width", 0.450),
            ("tt_wide", 0.400),
            ("tt_bite", 0.225),
            ("tt_p_pos", 0.075),
            ("tt_p_mouth", 0.675),
        ],
    ),
    (
        "Воббл · Резиновая лента",
        &[
            ("tt_phase", 0.350),
            ("tt_p_phase", 0.200),
            ("tt_fm", 0.000),
            ("tt_mouth", 0.630),
            ("tt_mouth_res", 0.762),
            ("tt_heat", 0.500),
            ("tt_rage", 0.410),
            ("tt_ott", 0.425),
            ("tt_width", 0.400),
            ("tt_wide", 0.650),
            ("tt_char_amt", 0.150),
            ("tt_bite", 0.150),
            ("tt_p_pos", 0.150),
            ("tt_p_mouth", 0.850),
        ],
    ),
    (
        "Воббл · Резкий спад",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.450),
            ("tt_p_shift", 0.100),
            ("tt_p_phase", 0.300),
            ("tt_pos", 0.950),
            ("tt_fm", 0.025),
            ("tt_mouth", 0.620),
            ("tt_mouth_res", 0.713),
            ("tt_heat", 0.600),
            ("tt_rage", 0.390),
            ("tt_ott", 0.425),
            ("tt_uni", 3.000),
            ("tt_wide", 0.600),
            ("tt_p_mouth", 0.625),
        ],
    ),
    (
        "Воббл · Свободный",
        &[
            ("tt_shift", 0.200),
            ("tt_p_phase", 0.100),
            ("tt_pos", 0.810),
            ("tt_fm", 0.175),
            ("tt_mouth", 0.570),
            ("tt_mouth_res", 0.725),
            ("tt_heat", 0.700),
            ("tt_rage", 0.480),
            ("tt_ott", 0.387),
            ("tt_width", 0.500),
            ("tt_wide", 0.250),
            ("tt_bite", 0.225),
            ("tt_p_fm", 0.150),
            ("tt_p_mouth", 0.738),
        ],
    ),
    (
        "Воббл · Ступенчатый воббл",
        &[
            ("tt_phase", 0.000),
            ("tt_pos", 0.488),
            ("tt_fm", 0.062),
            ("tt_mouth", 0.710),
            ("tt_mouth_res", 0.713),
            ("tt_heat", 0.750),
            ("tt_ott", 0.237),
            ("tt_uni", 4.000),
            ("tt_width", 0.650),
            ("tt_wide", 0.000),
            ("tt_bite", 0.263),
            ("tt_p_pos", 0.313),
            ("tt_p_fm", 0.113),
            ("tt_p_mouth", 0.712),
        ],
    ),
    (
        "Воббл · Триоли",
        &[
            ("tt_phase", 0.400),
            ("tt_p_phase", 0.050),
            ("tt_pos", 0.738),
            ("tt_fm", 0.062),
            ("tt_mouth", 0.520),
            ("tt_mouth_res", 0.613),
            ("tt_heat", 0.750),
            ("tt_rage", 0.510),
            ("tt_uni", 3.000),
            ("tt_wide", 0.700),
            ("tt_bite", 0.263),
            ("tt_p_pos", 0.225),
            ("tt_p_mouth", 0.675),
        ],
    ),
    (
        "Воббл · Тяжёлая классика",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.100),
            ("tt_p_shift", 0.200),
            ("tt_fm", 0.113),
            ("tt_mouth", 0.660),
            ("tt_mouth_res", 0.725),
            ("tt_heat", 0.750),
            ("tt_rage", 0.610),
            ("tt_ott", 0.575),
            ("tt_uni", 5.000),
            ("tt_width", 0.450),
            ("tt_wide", 0.700),
            ("tt_char_amt", 0.075),
            ("tt_p_pos", 0.175),
            ("tt_p_mouth", 0.900),
        ],
    ),
    (
        "Воббл · Ускорение",
        &[
            ("tt_phase", 0.200),
            ("tt_mouth", 0.660),
            ("tt_mouth_res", 0.762),
            ("tt_heat", 0.750),
            ("tt_rage", 0.510),
            ("tt_uni", 3.000),
            ("tt_width", 0.650),
            ("tt_wide", 0.600),
            ("tt_bite", 0.225),
            ("tt_p_pos", 0.150),
            ("tt_p_fm", 0.075),
            ("tt_p_mouth", 0.950),
        ],
    ),
    (
        "Воббл · Фазовый",
        &[
            ("tt_phase", 0.600),
            ("tt_p_shift", 0.100),
            ("tt_fm", 0.325),
            ("tt_mouth", 0.560),
            ("tt_mouth_res", 0.825),
            ("tt_heat", 0.700),
            ("tt_rage", 0.510),
            ("tt_ott", 0.575),
            ("tt_uni", 3.000),
            ("tt_width", 0.600),
            ("tt_wide", 0.250),
            ("tt_p_pos", 0.150),
            ("tt_p_fm", 0.225),
            ("tt_p_mouth", 0.375),
        ],
    ),
    (
        "Воббл · Хаотичный",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.550),
            ("tt_peak", 0.200),
            ("tt_p_peak", 0.100),
            ("tt_fm", 0.250),
            ("tt_mouth", 0.570),
            ("tt_mouth_res", 0.725),
            ("tt_rage", 0.360),
            ("tt_ott", 0.425),
            ("tt_uni", 3.000),
            ("tt_width", 0.150),
            ("tt_wide", 0.050),
        ],
    ),
    (
        "Воббл · Хоровой",
        &[
            ("tt_shift", 0.100),
            ("tt_phase", 0.250),
            ("tt_pos", 0.450),
            ("tt_mouth", 0.620),
            ("tt_heat", 0.700),
            ("tt_uni", 7.000),
            ("tt_wide", 0.600),
            ("tt_bite", 0.038),
            ("tt_p_mouth", 0.450),
        ],
    ),
    (
        "Воббл · Шестнадцатые",
        &[
            ("tt_phase", 0.400),
            ("tt_p_phase", 0.250),
            ("tt_pos", 0.350),
            ("tt_fm", 0.250),
            ("tt_mouth", 0.680),
            ("tt_mouth_res", 0.713),
            ("tt_heat", 0.500),
            ("tt_rage", 0.480),
            ("tt_ott", 0.613),
            ("tt_width", 0.550),
            ("tt_wide", 0.550),
            ("tt_bite", 0.150),
            ("tt_p_fm", 0.188),
            ("tt_p_mouth", 0.788),
        ],
    ),
    (
        "Металстеп и Нейро · Вой турбины",
        &[
            ("tt_phase", 0.200),
            ("tt_peak", 0.200),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.450),
            ("tt_fm", 0.125),
            ("tt_mouth", 0.750),
            ("tt_heat", 0.250),
            ("tt_rage", 0.360),
            ("tt_ott", 0.537),
            ("tt_wide", 0.550),
            ("tt_char_amt", 0.250),
            ("tt_p_fm", 0.075),
            ("tt_p_mouth", 0.650),
        ],
    ),
    (
        "Металстеп и Нейро · Гвоздодёр",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.600),
            ("tt_mouth", 0.620),
            ("tt_heat", 0.300),
            ("tt_ott", 0.575),
            ("tt_uni", 3.000),
            ("tt_wide", 0.550),
        ],
    ),
    (
        "Металстеп и Нейро · Глубоководный рис",
        &[
            ("tt_phase", 0.550),
            ("tt_p_phase", 0.050),
            ("tt_pos", 0.625),
            ("tt_fm", 0.025),
            ("tt_mouth", 0.660),
            ("tt_mouth_res", 0.563),
            ("tt_heat", 0.700),
            ("tt_rage", 0.480),
            ("tt_width", 0.700),
            ("tt_wide", 0.250),
            ("tt_p_mouth", 0.550),
        ],
    ),
    (
        "Металстеп и Нейро · Двигатель",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.650),
            ("tt_p_shift", 0.200),
            ("tt_pos", 0.662),
            ("tt_mouth", 0.620),
            ("tt_mouth_res", 0.188),
            ("tt_heat", 0.700),
            ("tt_uni", 1.000),
            ("tt_wide", 0.150),
            ("tt_char_amt", 0.250),
            ("tt_p_pos", 0.050),
            ("tt_p_fm", 0.263),
            ("tt_p_mouth", 0.550),
        ],
    ),
    (
        "Металстеп и Нейро · Двойной рёв",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.250),
            ("tt_peak", 0.250),
            ("tt_p_shift", 0.200),
            ("tt_p_phase", 0.050),
            ("tt_p_peak", 0.150),
            ("tt_pos", 0.450),
            ("tt_fm", 0.325),
            ("tt_mouth", 0.380),
            ("tt_mouth_res", 0.275),
            ("tt_heat", 0.200),
            ("tt_rage", 0.380),
            ("tt_ott", 0.425),
            ("tt_width", 0.150),
            ("tt_wide", 0.450),
            ("tt_p_fm", 0.450),
            ("tt_p_mouth", 0.250),
        ],
    ),
    (
        "Металстеп и Нейро · Кибер-нейро",
        &[
            ("tt_shift", 0.050),
            ("tt_phase", 0.550),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.725),
            ("tt_fm", 0.463),
            ("tt_mouth_res", 0.425),
            ("tt_heat", 0.700),
            ("tt_rage", 0.270),
            ("tt_ott", 0.237),
            ("tt_uni", 4.000),
            ("tt_width", 0.250),
            ("tt_wide", 0.050),
            ("tt_char_amt", 0.225),
            ("tt_bite", 0.188),
            ("tt_p_pos", 0.625),
            ("tt_p_fm", 0.325),
            ("tt_p_mouth", 0.250),
        ],
    ),
    (
        "Металстеп и Нейро · Колокольный звон",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.000),
            ("tt_peak", 0.300),
            ("tt_fm", 0.175),
            ("tt_mouth", 0.610),
            ("tt_mouth_res", 0.775),
            ("tt_rage", 0.330),
            ("tt_wide", 0.650),
            ("tt_bite", 0.038),
            ("tt_p_pos", 0.225),
            ("tt_p_fm", 0.150),
            ("tt_p_mouth", 0.450),
        ],
    ),
    (
        "Металстеп и Нейро · Колючая проволока",
        &[
            ("tt_shift", 0.100),
            ("tt_phase", 0.050),
            ("tt_peak", 0.350),
            ("tt_p_phase", 0.050),
            ("tt_p_peak", 0.350),
            ("tt_pos", 0.625),
            ("tt_fm", 0.175),
            ("tt_mouth_res", 0.750),
            ("tt_heat", 0.450),
            ("tt_rage", 0.560),
            ("tt_ott", 0.388),
            ("tt_width", 0.300),
            ("tt_wide", 0.700),
            ("tt_bite", 0.150),
            ("tt_p_mouth", 0.375),
        ],
    ),
    (
        "Металстеп и Нейро · Ледоруб",
        &[
            ("tt_p_shift", 0.200),
            ("tt_mouth", 0.540),
            ("tt_mouth_res", 0.425),
            ("tt_rage", 0.620),
            ("tt_ott", 0.425),
            ("tt_p_mouth", 0.550),
        ],
    ),
    (
        "Металстеп и Нейро · Литейный цех",
        &[
            ("tt_phase", 0.500),
            ("tt_peak", 0.200),
            ("tt_p_shift", 0.050),
            ("tt_pos", 0.775),
            ("tt_fm", 0.250),
            ("tt_ott", 0.312),
            ("tt_uni", 3.000),
            ("tt_wide", 0.550),
        ],
    ),
    (
        "Металстеп и Нейро · Ломаный нейро",
        &[
            ("tt_phase", 0.050),
            ("tt_peak", 0.100),
            ("tt_p_shift", 0.150),
            ("tt_p_phase", 0.150),
            ("tt_p_peak", 0.200),
            ("tt_fm", 0.000),
            ("tt_mouth", 0.680),
            ("tt_mouth_res", 0.325),
            ("tt_uni", 3.000),
            ("tt_width", 0.550),
            ("tt_wide", 0.550),
            ("tt_bite", 0.225),
            ("tt_p_pos", 0.350),
        ],
    ),
    (
        "Металстеп и Нейро · Мембрана",
        &[
            ("tt_shift", 0.100),
            ("tt_phase", 0.250),
            ("tt_p_phase", 0.100),
            ("tt_pos", 0.525),
            ("tt_fm", 0.450),
            ("tt_mouth", 0.620),
            ("tt_mouth_res", 0.750),
            ("tt_heat", 0.500),
            ("tt_rage", 0.430),
            ("tt_wide", 0.600),
            ("tt_char_amt", 0.150),
            ("tt_bite", 0.150),
            ("tt_p_pos", 0.450),
            ("tt_p_mouth", 0.550),
        ],
    ),
    (
        "Металстеп и Нейро · Нейро-кит",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.550),
            ("tt_p_phase", 0.050),
            ("tt_pos", 0.848),
            ("tt_fm", 0.125),
            ("tt_mouth", 0.620),
            ("tt_mouth_res", 0.575),
            ("tt_heat", 0.700),
            ("tt_rage", 0.610),
            ("tt_ott", 0.350),
            ("tt_width", 0.650),
            ("tt_wide", 0.700),
            ("tt_bite", 0.225),
            ("tt_p_pos", 0.425),
            ("tt_p_mouth", 0.275),
        ],
    ),
    (
        "Металстеп и Нейро · Нейро-лапша",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.450),
            ("tt_pos", 0.725),
            ("tt_fm", 0.425),
            ("tt_mouth", 0.670),
            ("tt_mouth_res", 0.450),
            ("tt_heat", 0.750),
            ("tt_rage", 0.580),
            ("tt_ott", 0.538),
            ("tt_width", 0.700),
            ("tt_wide", 0.700),
            ("tt_bite", 0.075),
            ("tt_p_pos", 0.075),
            ("tt_p_fm", 0.425),
            ("tt_p_mouth", 0.575),
        ],
    ),
    (
        "Металстеп и Нейро · Нейро-рис",
        &[
            ("tt_shift", 0.300),
            ("tt_p_shift", 0.050),
            ("tt_pos", 0.735),
            ("tt_fm", 0.062),
            ("tt_mouth", 0.830),
            ("tt_mouth_res", 0.463),
            ("tt_heat", 0.550),
            ("tt_rage", 0.480),
            ("tt_ott", 0.463),
            ("tt_width", 0.600),
            ("tt_wide", 0.700),
            ("tt_bite", 0.525),
            ("tt_p_pos", 0.350),
            ("tt_p_mouth", 0.525),
        ],
    ),
    (
        "Металстеп и Нейро · Нейро-фанк",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.550),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.735),
            ("tt_mouth", 0.490),
            ("tt_mouth_res", 0.725),
            ("tt_heat", 0.750),
            ("tt_rage", 0.610),
            ("tt_ott", 0.350),
            ("tt_uni", 7.000),
            ("tt_width", 0.600),
            ("tt_wide", 0.700),
            ("tt_bite", 0.188),
            ("tt_p_pos", 0.425),
            ("tt_p_fm", 0.038),
        ],
    ),
    (
        "Металстеп и Нейро · Нейро-хорал",
        &[
            ("tt_shift", 0.150),
            ("tt_phase", 0.150),
            ("tt_p_shift", 0.200),
            ("tt_pos", 0.275),
            ("tt_fm", 0.325),
            ("tt_mouth", 0.380),
            ("tt_mouth_res", 0.813),
            ("tt_heat", 0.700),
            ("tt_rage", 0.560),
            ("tt_uni", 6.000),
            ("tt_width", 0.700),
            ("tt_wide", 0.650),
            ("tt_bite", 0.263),
            ("tt_p_pos", 0.038),
            ("tt_p_fm", 0.225),
        ],
    ),
    (
        "Металстеп и Нейро · Палм-мьют",
        &[
            ("tt_shift", 0.350),
            ("tt_phase", 0.250),
            ("tt_p_shift", 0.350),
            ("tt_p_phase", 0.150),
            ("tt_mouth", 0.570),
            ("tt_mouth_res", 0.463),
            ("tt_heat", 0.700),
            ("tt_rage", 0.810),
            ("tt_ott", 0.387),
            ("tt_width", 0.450),
            ("tt_wide", 0.650),
            ("tt_char_amt", 0.350),
            ("tt_bite", 0.225),
            ("tt_p_fm", 0.325),
            ("tt_p_mouth", 0.450),
        ],
    ),
    (
        "Металстеп и Нейро · Пила-гитара",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.550),
            ("tt_p_shift", 0.200),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.413),
            ("tt_fm", 0.525),
            ("tt_mouth", 0.720),
            ("tt_mouth_res", 0.400),
            ("tt_heat", 0.350),
            ("tt_ott", 0.762),
            ("tt_wide", 0.650),
            ("tt_p_fm", 0.138),
            ("tt_p_mouth", 0.263),
        ],
    ),
    (
        "Металстеп и Нейро · Последний металл",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.500),
            ("tt_peak", 0.300),
            ("tt_p_shift", 0.100),
            ("tt_p_phase", 0.050),
            ("tt_p_peak", 0.150),
            ("tt_pos", 0.700),
            ("tt_mouth", 0.490),
            ("tt_mouth_res", 0.475),
            ("tt_heat", 0.450),
            ("tt_ott", 0.275),
            ("tt_uni", 4.000),
            ("tt_width", 0.450),
            ("tt_wide", 0.650),
            ("tt_char_amt", 0.450),
            ("tt_p_pos", 0.375),
        ],
    ),
    (
        "Металстеп и Нейро · Расплавленный рис",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.150),
            ("tt_fm", 0.300),
            ("tt_mouth", 0.670),
            ("tt_mouth_res", 0.450),
            ("tt_heat", 0.600),
            ("tt_rage", 0.520),
            ("tt_width", 0.400),
            ("tt_wide", 0.500),
            ("tt_char_amt", 0.263),
            ("tt_bite", 0.400),
            ("tt_p_pos", 0.175),
            ("tt_p_fm", 0.025),
            ("tt_p_mouth", 0.475),
        ],
    ),
    (
        "Металстеп и Нейро · Резонатор",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.500),
            ("tt_p_phase", 0.100),
            ("tt_pos", 0.735),
            ("tt_fm", 0.425),
            ("tt_mouth", 0.280),
            ("tt_mouth_res", 0.825),
            ("tt_heat", 0.450),
            ("tt_rage", 0.660),
            ("tt_ott", 0.537),
            ("tt_width", 0.250),
            ("tt_wide", 0.700),
            ("tt_bite", 0.263),
            ("tt_p_pos", 0.087),
            ("tt_p_fm", 0.325),
        ],
    ),
    (
        "Металстеп и Нейро · Рельсотрон",
        &[
            ("tt_shift", 0.250),
            ("tt_phase", 0.050),
            ("tt_peak", 0.350),
            ("tt_p_shift", 0.250),
            ("tt_p_peak", 0.300),
            ("tt_mouth", 0.670),
            ("tt_mouth_res", 0.863),
            ("tt_heat", 0.200),
            ("tt_rage", 0.320),
            ("tt_ott", 0.463),
            ("tt_uni", 3.000),
            ("tt_wide", 0.650),
            ("tt_char_amt", 0.500),
            ("tt_p_pos", 0.188),
            ("tt_p_mouth", 0.250),
        ],
    ),
    (
        "Металстеп и Нейро · Ржавая струна",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.650),
            ("tt_fm", 0.350),
            ("tt_heat", 0.500),
            ("tt_rage", 0.640),
            ("tt_width", 0.150),
            ("tt_wide", 0.650),
            ("tt_char_amt", 0.150),
            ("tt_bite", 0.075),
            ("tt_p_fm", 0.000),
        ],
    ),
    (
        "Металстеп и Нейро · Рёв печи",
        &[
            ("tt_phase", 0.000),
            ("tt_peak", 0.350),
            ("tt_p_shift", 0.100),
            ("tt_p_peak", 0.150),
            ("tt_pos", 0.250),
            ("tt_fm", 0.250),
            ("tt_mouth", 0.330),
            ("tt_rage", 0.380),
            ("tt_ott", 0.463),
            ("tt_uni", 4.000),
            ("tt_width", 0.050),
            ("tt_wide", 0.150),
            ("tt_char_amt", 0.375),
            ("tt_p_pos", 0.363),
            ("tt_p_fm", 0.225),
        ],
    ),
    (
        "Металстеп и Нейро · Сталевар",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.400),
            ("tt_peak", 0.200),
            ("tt_p_phase", 0.100),
            ("tt_mouth", 0.380),
            ("tt_mouth_res", 0.275),
            ("tt_heat", 0.100),
            ("tt_ott", 0.350),
            ("tt_uni", 3.000),
            ("tt_wide", 0.600),
            ("tt_p_pos", 0.450),
        ],
    ),
    (
        "Металстеп и Нейро · Тёмный рис",
        &[
            ("tt_shift", 0.150),
            ("tt_phase", 0.100),
            ("tt_p_shift", 0.200),
            ("tt_p_phase", 0.100),
            ("tt_pos", 0.650),
            ("tt_fm", 0.000),
            ("tt_heat", 0.600),
            ("tt_rage", 0.180),
            ("tt_p_pos", 0.450),
        ],
    ),
    (
        "Металстеп и Нейро · Флэнж-рис",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 1.000),
            ("tt_p_shift", 0.350),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.810),
            ("tt_fm", 0.025),
            ("tt_mouth", 0.480),
            ("tt_mouth_res", 0.750),
            ("tt_heat", 0.600),
            ("tt_rage", 0.500),
            ("tt_ott", 0.350),
            ("tt_uni", 5.000),
            ("tt_width", 0.600),
            ("tt_wide", 0.550),
            ("tt_bite", 0.150),
        ],
    ),
    (
        "Металстеп и Нейро · Хромированный",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.400),
            ("tt_p_shift", 0.250),
            ("tt_pos", 1.000),
            ("tt_mouth", 0.720),
            ("tt_mouth_res", 0.450),
            ("tt_heat", 0.500),
            ("tt_rage", 0.510),
            ("tt_width", 0.550),
            ("tt_wide", 0.650),
        ],
    ),
    (
        "Металстеп и Нейро · Чёрный лёд",
        &[
            ("tt_phase", 0.150),
            ("tt_peak", 0.200),
            ("tt_p_peak", 0.350),
            ("tt_pos", 0.650),
            ("tt_fm", 0.150),
            ("tt_mouth", 0.330),
            ("tt_mouth_res", 0.387),
            ("tt_width", 0.550),
            ("tt_wide", 0.150),
            ("tt_char_amt", 0.113),
        ],
    ),
    (
        "Риддим · Бумажный",
        &[
            ("tt_phase", 0.400),
            ("tt_pos", 0.725),
            ("tt_fm", 0.000),
            ("tt_mouth", 0.480),
            ("tt_mouth_res", 0.650),
            ("tt_heat", 0.750),
            ("tt_ott", 0.275),
            ("tt_uni", 3.000),
            ("tt_wide", 0.150),
            ("tt_bite", 0.113),
            ("tt_p_pos", 0.525),
            ("tt_p_mouth", 0.512),
        ],
    ),
    (
        "Риддим · Гейт-машина",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.150),
            ("tt_p_shift", 0.300),
            ("tt_pos", 0.575),
            ("tt_mouth", 0.580),
            ("tt_mouth_res", 0.762),
            ("tt_heat", 0.300),
            ("tt_rage", 0.620),
            ("tt_uni", 4.000),
            ("tt_wide", 0.650),
            ("tt_bite", 0.225),
            ("tt_p_pos", 0.275),
            ("tt_p_fm", 0.000),
            ("tt_p_mouth", 0.450),
        ],
    ),
    (
        "Риддим · Двойной тап",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.650),
            ("tt_peak", 0.050),
            ("tt_pos", 0.637),
            ("tt_fm", 0.300),
            ("tt_mouth", 0.480),
            ("tt_heat", 0.600),
            ("tt_rage", 0.620),
            ("tt_ott", 0.425),
            ("tt_wide", 0.550),
            ("tt_char_amt", 0.050),
            ("tt_p_pos", 0.350),
            ("tt_p_fm", 0.000),
            ("tt_p_mouth", 0.250),
        ],
    ),
    (
        "Риддим · Йо-йо",
        &[
            ("tt_phase", 0.600),
            ("tt_fm", 0.350),
            ("tt_mouth_res", 0.650),
            ("tt_ott", 0.650),
            ("tt_wide", 0.550),
            ("tt_p_pos", 0.650),
        ],
    ),
    (
        "Риддим · Капля",
        &[
            ("tt_phase", 0.400),
            ("tt_pos", 0.555),
            ("tt_fm", 0.425),
            ("tt_mouth", 0.520),
            ("tt_mouth_res", 0.850),
            ("tt_heat", 0.750),
            ("tt_rage", 0.610),
            ("tt_ott", 0.575),
            ("tt_width", 0.550),
            ("tt_wide", 0.600),
            ("tt_bite", 0.263),
            ("tt_p_fm", 0.250),
            ("tt_p_mouth", 0.450),
        ],
    ),
    (
        "Риддим · Квадратный кулак",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.500),
            ("tt_p_shift", 0.050),
            ("tt_p_phase", 0.150),
            ("tt_pos", 1.000),
            ("tt_mouth", 0.490),
            ("tt_mouth_res", 0.825),
            ("tt_heat", 0.700),
            ("tt_rage", 0.660),
            ("tt_ott", 0.425),
            ("tt_uni", 4.000),
            ("tt_width", 0.650),
            ("tt_wide", 0.650),
            ("tt_bite", 0.263),
            ("tt_p_fm", 0.213),
        ],
    ),
    (
        "Риддим · Квак",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.000),
            ("tt_peak", 0.150),
            ("tt_pos", 0.725),
            ("tt_fm", 0.412),
            ("tt_mouth", 0.540),
            ("tt_mouth_res", 0.437),
            ("tt_heat", 0.250),
            ("tt_rage", 0.480),
            ("tt_ott", 0.463),
            ("tt_width", 0.550),
            ("tt_wide", 0.700),
            ("tt_p_pos", 0.162),
            ("tt_p_fm", 0.250),
            ("tt_p_mouth", 0.825),
        ],
    ),
    (
        "Риддим · Кирпич",
        &[
            ("tt_shift", 0.100),
            ("tt_phase", 0.400),
            ("tt_p_shift", 0.050),
            ("tt_p_phase", 0.100),
            ("tt_mouth", 0.680),
            ("tt_mouth_res", 0.563),
            ("tt_heat", 0.600),
            ("tt_rage", 0.700),
            ("tt_uni", 3.000),
            ("tt_width", 0.550),
            ("tt_wide", 0.550),
            ("tt_bite", 0.150),
            ("tt_p_mouth", 0.287),
        ],
    ),
    (
        "Риддим · Колючий",
        &[
            ("tt_shift", 0.100),
            ("tt_phase", 0.650),
            ("tt_pos", 0.650),
            ("tt_fm", 0.350),
            ("tt_mouth_res", 0.450),
            ("tt_heat", 0.550),
            ("tt_rage", 0.510),
            ("tt_ott", 0.537),
            ("tt_uni", 4.000),
            ("tt_wide", 0.550),
            ("tt_char_amt", 0.500),
            ("tt_p_fm", 0.175),
        ],
    ),
    (
        "Риддим · Кристалл",
        &[
            ("tt_shift", 0.350),
            ("tt_phase", 0.550),
            ("tt_p_shift", 0.200),
            ("tt_p_phase", 0.150),
            ("tt_pos", 0.563),
            ("tt_fm", 0.400),
            ("tt_mouth", 0.610),
            ("tt_mouth_res", 0.863),
            ("tt_heat", 0.750),
            ("tt_rage", 0.610),
            ("tt_ott", 0.613),
            ("tt_uni", 4.000),
            ("tt_width", 0.450),
            ("tt_wide", 0.700),
            ("tt_bite", 0.225),
            ("tt_p_pos", 0.612),
            ("tt_p_fm", 0.425),
            ("tt_p_mouth", 0.375),
        ],
    ),
    (
        "Риддим · Крюк",
        &[
            ("tt_phase", 0.150),
            ("tt_p_phase", 0.100),
            ("tt_pos", 0.575),
            ("tt_fm", 0.350),
            ("tt_mouth", 0.570),
            ("tt_mouth_res", 0.488),
            ("tt_rage", 0.510),
            ("tt_ott", 0.275),
            ("tt_uni", 3.000),
            ("tt_wide", 0.650),
            ("tt_char_amt", 0.500),
            ("tt_bite", 0.263),
            ("tt_p_pos", 0.150),
            ("tt_p_fm", 0.250),
            ("tt_p_mouth", 0.525),
        ],
    ),
    (
        "Риддим · Ленивый",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.450),
            ("tt_p_shift", 0.100),
            ("tt_p_phase", 0.300),
            ("tt_pos", 0.787),
            ("tt_mouth_res", 0.738),
            ("tt_heat", 0.650),
            ("tt_rage", 0.660),
            ("tt_ott", 0.350),
            ("tt_uni", 4.000),
            ("tt_width", 0.650),
            ("tt_wide", 0.700),
            ("tt_bite", 0.225),
            ("tt_p_pos", 0.263),
            ("tt_p_fm", 0.000),
        ],
    ),
    (
        "Риддим · Механизм",
        &[
            ("tt_phase", 0.000),
            ("tt_pos", 0.850),
            ("tt_fm", 0.000),
            ("tt_mouth", 0.410),
            ("tt_mouth_res", 0.613),
            ("tt_heat", 0.750),
            ("tt_rage", 0.120),
            ("tt_ott", 0.237),
            ("tt_uni", 3.000),
            ("tt_wide", 0.050),
        ],
    ),
    (
        "Риддим · Мокрая гласная",
        &[
            ("tt_shift", 0.100),
            ("tt_phase", 0.450),
            ("tt_p_shift", 0.200),
            ("tt_p_phase", 0.300),
            ("tt_fm", 0.350),
            ("tt_mouth", 0.480),
            ("tt_mouth_res", 0.650),
            ("tt_heat", 0.650),
            ("tt_rage", 0.660),
            ("tt_ott", 0.463),
            ("tt_width", 0.650),
            ("tt_wide", 0.550),
            ("tt_bite", 0.263),
            ("tt_p_pos", 0.263),
        ],
    ),
    (
        "Риддим · Нервный",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.050),
            ("tt_peak", 0.200),
            ("tt_p_shift", 0.200),
            ("tt_p_phase", 0.200),
            ("tt_p_peak", 0.350),
            ("tt_pos", 0.950),
            ("tt_fm", 0.000),
            ("tt_mouth", 0.430),
            ("tt_mouth_res", 0.750),
            ("tt_heat", 0.600),
            ("tt_rage", 0.510),
            ("tt_ott", 0.650),
            ("tt_width", 0.450),
            ("tt_wide", 0.550),
            ("tt_bite", 0.150),
            ("tt_p_pos", 0.150),
            ("tt_p_mouth", 0.425),
        ],
    ),
    (
        "Риддим · Отрыжка",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.200),
            ("tt_p_shift", 0.050),
            ("tt_pos", 0.463),
            ("tt_fm", 0.475),
            ("tt_mouth", 0.190),
            ("tt_mouth_res", 0.662),
            ("tt_heat", 0.600),
            ("tt_rage", 0.570),
            ("tt_ott", 0.350),
            ("tt_uni", 3.000),
            ("tt_wide", 0.050),
            ("tt_p_pos", 0.425),
        ],
    ),
    (
        "Риддим · Пила-гейт",
        &[
            ("tt_phase", 0.100),
            ("tt_p_shift", 0.050),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.263),
            ("tt_fm", 0.375),
            ("tt_mouth", 0.700),
            ("tt_mouth_res", 0.663),
            ("tt_heat", 0.700),
            ("tt_rage", 0.570),
            ("tt_ott", 0.613),
            ("tt_uni", 3.000),
            ("tt_width", 0.550),
            ("tt_wide", 0.550),
            ("tt_bite", 0.225),
            ("tt_p_fm", 0.325),
            ("tt_p_mouth", 0.263),
        ],
    ),
    (
        "Риддим · Пищалка",
        &[
            ("tt_shift", 0.250),
            ("tt_phase", 0.600),
            ("tt_p_phase", 0.200),
            ("tt_mouth", 0.770),
            ("tt_mouth_res", 0.750),
            ("tt_heat", 0.700),
            ("tt_rage", 0.580),
            ("tt_ott", 0.612),
            ("tt_wide", 0.550),
            ("tt_p_mouth", 0.375),
        ],
    ),
    (
        "Риддим · Подпрыг",
        &[
            ("tt_shift", 0.250),
            ("tt_phase", 0.550),
            ("tt_p_phase", 0.250),
            ("tt_pos", 0.812),
            ("tt_fm", 0.350),
            ("tt_mouth", 0.490),
            ("tt_mouth_res", 0.750),
            ("tt_heat", 0.600),
            ("tt_rage", 0.630),
            ("tt_width", 0.550),
            ("tt_wide", 0.650),
            ("tt_char_amt", 0.475),
            ("tt_bite", 0.225),
            ("tt_p_fm", 0.325),
            ("tt_p_mouth", 0.175),
        ],
    ),
    (
        "Риддим · Полый",
        &[
            ("tt_shift", 0.350),
            ("tt_phase", 0.400),
            ("tt_p_shift", 0.300),
            ("tt_p_phase", 0.300),
            ("tt_mouth_res", 0.825),
            ("tt_heat", 0.650),
            ("tt_rage", 0.630),
            ("tt_ott", 0.387),
            ("tt_uni", 3.000),
            ("tt_width", 0.500),
            ("tt_wide", 0.700),
            ("tt_char_amt", 0.450),
            ("tt_bite", 0.225),
            ("tt_p_pos", 0.275),
            ("tt_p_mouth", 0.250),
        ],
    ),
    (
        "Риддим · Резиновый",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.150),
            ("tt_pos", 0.848),
            ("tt_fm", 0.525),
            ("tt_mouth", 0.460),
            ("tt_mouth_res", 0.675),
            ("tt_heat", 0.700),
            ("tt_rage", 0.660),
            ("tt_width", 0.450),
            ("tt_wide", 0.650),
            ("tt_char_amt", 0.450),
            ("tt_bite", 0.225),
            ("tt_p_pos", 0.275),
            ("tt_p_fm", 0.350),
            ("tt_p_mouth", 0.525),
        ],
    ),
    (
        "Риддим · Ржавая труба",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.000),
            ("tt_mouth_res", 0.925),
            ("tt_heat", 0.750),
            ("tt_rage", 0.660),
            ("tt_ott", 0.463),
            ("tt_width", 0.500),
            ("tt_wide", 0.700),
            ("tt_char_amt", 0.113),
            ("tt_bite", 0.263),
            ("tt_p_pos", 0.162),
            ("tt_p_fm", 0.175),
            ("tt_p_mouth", 0.550),
        ],
    ),
    (
        "Риддим · Рубленый",
        &[
            ("tt_phase", 0.650),
            ("tt_pos", 0.750),
            ("tt_fm", 0.050),
            ("tt_mouth", 0.380),
            ("tt_heat", 0.350),
            ("tt_rage", 0.630),
            ("tt_ott", 0.538),
            ("tt_uni", 3.000),
            ("tt_wide", 0.250),
            ("tt_bite", 0.150),
            ("tt_p_pos", 0.450),
            ("tt_p_fm", 0.000),
            ("tt_p_mouth", 0.550),
        ],
    ),
    (
        "Риддим · Свистун",
        &[
            ("tt_pos", 0.650),
            ("tt_fm", 0.300),
            ("tt_mouth", 0.410),
            ("tt_mouth_res", 0.750),
            ("tt_heat", 0.600),
            ("tt_rage", 0.570),
            ("tt_ott", 0.688),
            ("tt_uni", 3.000),
            ("tt_width", 0.550),
            ("tt_wide", 0.550),
            ("tt_bite", 0.150),
            ("tt_p_pos", 0.150),
            ("tt_p_fm", 0.250),
        ],
    ),
    (
        "Риддим · Ступенчатый",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.450),
            ("tt_p_phase", 0.100),
            ("tt_pos", 0.850),
            ("tt_fm", 0.100),
            ("tt_mouth", 0.380),
            ("tt_mouth_res", 0.738),
            ("tt_heat", 0.700),
            ("tt_rage", 0.570),
            ("tt_ott", 0.425),
            ("tt_uni", 4.000),
            ("tt_wide", 0.700),
            ("tt_bite", 0.263),
            ("tt_p_pos", 0.750),
            ("tt_p_mouth", 0.250),
        ],
    ),
    (
        "Риддим · Тупой нож",
        &[
            ("tt_shift", 0.100),
            ("tt_phase", 0.250),
            ("tt_p_phase", 0.100),
            ("tt_pos", 0.950),
            ("tt_fm", 0.338),
            ("tt_mouth", 0.540),
            ("tt_mouth_res", 0.663),
            ("tt_heat", 0.700),
            ("tt_rage", 0.630),
            ("tt_ott", 0.425),
            ("tt_width", 0.550),
            ("tt_wide", 0.700),
            ("tt_bite", 0.075),
            ("tt_p_pos", 0.175),
            ("tt_p_mouth", 0.350),
        ],
    ),
    (
        "Риддим · Хлюпик",
        &[
            ("tt_shift", 0.050),
            ("tt_phase", 0.350),
            ("tt_p_shift", 0.100),
            ("tt_pos", 0.150),
            ("tt_fm", 0.425),
            ("tt_mouth", 0.380),
            ("tt_mouth_res", 0.500),
            ("tt_heat", 0.600),
            ("tt_rage", 0.570),
            ("tt_uni", 3.000),
            ("tt_width", 0.550),
            ("tt_bite", 0.150),
            ("tt_p_pos", 0.150),
            ("tt_p_fm", 0.250),
        ],
    ),
    (
        "Риддим · Цифровой зуд",
        &[
            ("tt_p_phase", 0.050),
            ("tt_pos", 1.000),
            ("tt_fm", 0.113),
            ("tt_mouth_res", 0.387),
            ("tt_heat", 0.650),
            ("tt_rage", 0.120),
            ("tt_ott", 0.237),
            ("tt_width", 0.650),
            ("tt_wide", 0.300),
            ("tt_bite", 0.263),
        ],
    ),
    (
        "Риддим · Шприц",
        &[
            ("tt_shift", 0.200),
            ("tt_pos", 0.750),
            ("tt_fm", 0.025),
            ("tt_mouth", 0.680),
            ("tt_mouth_res", 0.875),
            ("tt_heat", 0.750),
            ("tt_rage", 0.610),
            ("tt_uni", 3.000),
            ("tt_wide", 0.700),
            ("tt_bite", 0.263),
            ("tt_p_pos", 0.050),
            ("tt_p_fm", 0.038),
        ],
    ),
    (
        "Риддим · Ящик",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.250),
            ("tt_mouth", 0.330),
            ("tt_mouth_res", 0.350),
            ("tt_heat", 0.500),
            ("tt_rage", 0.630),
            ("tt_ott", 0.425),
            ("tt_width", 0.600),
            ("tt_wide", 0.100),
            ("tt_char_amt", 0.450),
            ("tt_bite", 0.225),
            ("tt_p_pos", 0.313),
            ("tt_p_mouth", 0.250),
        ],
    ),
    (
        "Рык · Бетономешалка",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.200),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.625),
            ("tt_fm", 0.450),
            ("tt_mouth", 0.620),
            ("tt_heat", 0.600),
            ("tt_rage", 0.630),
            ("tt_ott", 0.650),
            ("tt_uni", 3.000),
            ("tt_wide", 0.150),
            ("tt_char_amt", 0.475),
            ("tt_bite", 0.150),
        ],
    ),
    (
        "Рык · Вулкан",
        &[
            ("tt_phase", 0.500),
            ("tt_pos", 0.750),
            ("tt_fm", 0.650),
            ("tt_mouth_res", 0.550),
            ("tt_heat", 0.100),
            ("tt_p_pos", 0.450),
        ],
    ),
    (
        "Рык · Гидравлика",
        &[
            ("tt_shift", 0.250),
            ("tt_phase", 0.050),
            ("tt_pos", 0.312),
            ("tt_mouth_res", 0.463),
            ("tt_heat", 0.650),
            ("tt_rage", 0.680),
            ("tt_ott", 0.650),
            ("tt_wide", 0.550),
            ("tt_char_amt", 0.150),
            ("tt_bite", 0.150),
            ("tt_p_pos", 0.350),
            ("tt_p_fm", 0.550),
        ],
    ),
    (
        "Рык · Глотка",
        &[
            ("tt_phase", 0.500),
            ("tt_p_phase", 0.050),
            ("tt_fm", 0.575),
            ("tt_mouth", 0.380),
            ("tt_mouth_res", 0.950),
            ("tt_heat", 0.700),
            ("tt_rage", 0.520),
            ("tt_ott", 0.575),
            ("tt_width", 0.450),
            ("tt_wide", 0.450),
            ("tt_bite", 0.188),
            ("tt_p_pos", 0.625),
            ("tt_p_mouth", 0.675),
        ],
    ),
    (
        "Рык · Говорун",
        &[
            ("tt_shift", 0.050),
            ("tt_phase", 0.400),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.475),
            ("tt_fm", 0.525),
            ("tt_mouth", 0.670),
            ("tt_heat", 0.750),
            ("tt_rage", 0.600),
            ("tt_ott", 0.650),
            ("tt_uni", 3.000),
            ("tt_width", 0.450),
            ("tt_bite", 0.263),
            ("tt_p_fm", 0.350),
            ("tt_p_mouth", 0.750),
        ],
    ),
    (
        "Рык · Голодный мотор",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.100),
            ("tt_peak", 0.200),
            ("tt_p_shift", 0.200),
            ("tt_p_peak", 0.200),
            ("tt_mouth", 0.570),
            ("tt_mouth_res", 0.350),
            ("tt_heat", 0.600),
            ("tt_rage", 0.380),
            ("tt_ott", 0.350),
            ("tt_wide", 0.550),
        ],
    ),
    (
        "Рык · Дьявольский хор",
        &[
            ("tt_shift", 0.300),
            ("tt_pos", 0.650),
            ("tt_fm", 0.512),
            ("tt_mouth", 0.450),
            ("tt_mouth_res", 0.550),
            ("tt_heat", 0.450),
            ("tt_rage", 0.620),
            ("tt_ott", 0.575),
            ("tt_uni", 3.000),
            ("tt_wide", 0.400),
            ("tt_p_pos", 0.250),
            ("tt_p_fm", 0.488),
            ("tt_p_mouth", 0.575),
        ],
    ),
    (
        "Рык · Зубило",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.500),
            ("tt_fm", 0.688),
            ("tt_mouth", 0.560),
            ("tt_mouth_res", 0.450),
            ("tt_heat", 0.550),
            ("tt_rage", 0.570),
            ("tt_ott", 0.575),
            ("tt_width", 0.500),
            ("tt_wide", 0.650),
            ("tt_char_amt", 0.225),
            ("tt_bite", 0.075),
            ("tt_p_mouth", 0.438),
        ],
    ),
    (
        "Рык · Кит-убийца",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.100),
            ("tt_p_phase", 0.200),
            ("tt_mouth_res", 0.638),
            ("tt_wide", 0.250),
            ("tt_p_pos", 0.225),
        ],
    ),
    (
        "Рык · Ксеноморф",
        &[
            ("tt_shift", 0.100),
            ("tt_phase", 0.000),
            ("tt_peak", 0.300),
            ("tt_p_peak", 0.300),
            ("tt_pos", 0.775),
            ("tt_fm", 0.400),
            ("tt_mouth", 0.540),
            ("tt_mouth_res", 0.750),
            ("tt_heat", 0.200),
            ("tt_rage", 0.330),
            ("tt_uni", 3.000),
            ("tt_width", 0.650),
            ("tt_wide", 0.550),
            ("tt_p_fm", 0.175),
            ("tt_p_mouth", 0.188),
        ],
    ),
    (
        "Рык · Лавина",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.100),
            ("tt_peak", 0.200),
            ("tt_p_peak", 0.150),
            ("tt_fm", 0.450),
            ("tt_mouth_res", 0.650),
            ("tt_heat", 0.600),
            ("tt_ott", 0.425),
            ("tt_char_amt", 0.225),
            ("tt_bite", 0.075),
        ],
    ),
    (
        "Рык · Медная глотка",
        &[
            ("tt_shift", 0.100),
            ("tt_phase", 0.600),
            ("tt_p_shift", 0.200),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.650),
            ("tt_fm", 0.600),
            ("tt_mouth", 0.430),
            ("tt_mouth_res", 0.575),
            ("tt_heat", 0.600),
            ("tt_rage", 0.680),
            ("tt_char_amt", 0.550),
            ("tt_bite", 0.150),
            ("tt_p_fm", 0.550),
            ("tt_p_mouth", 0.550),
        ],
    ),
    (
        "Рык · Мясорубка",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.000),
            ("tt_peak", 0.250),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.750),
            ("tt_fm", 0.150),
            ("tt_mouth_res", 0.350),
            ("tt_heat", 0.200),
            ("tt_ott", 0.425),
            ("tt_uni", 3.000),
            ("tt_wide", 0.550),
            ("tt_char_amt", 0.450),
            ("tt_bite", 0.188),
            ("tt_p_mouth", 0.263),
        ],
    ),
    (
        "Рык · Отбойник",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.600),
            ("tt_pos", 0.562),
            ("tt_width", 0.150),
            ("tt_char_amt", 0.425),
        ],
    ),
    (
        "Рык · Пасть дракона",
        &[
            ("tt_shift", 0.200),
            ("tt_p_shift", 0.200),
            ("tt_p_phase", 0.050),
            ("tt_pos", 0.600),
            ("tt_fm", 0.725),
            ("tt_mouth", 0.400),
            ("tt_mouth_res", 0.863),
            ("tt_heat", 0.700),
            ("tt_rage", 0.570),
            ("tt_ott", 0.575),
            ("tt_width", 0.250),
            ("tt_p_pos", 0.463),
            ("tt_p_fm", 0.438),
            ("tt_p_mouth", 0.162),
        ],
    ),
    (
        "Рык · Пещерный",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.200),
            ("tt_p_shift", 0.150),
            ("tt_p_phase", 0.150),
            ("tt_pos", 0.750),
            ("tt_fm", 0.600),
            ("tt_mouth", 0.610),
            ("tt_mouth_res", 0.663),
            ("tt_heat", 0.700),
            ("tt_rage", 0.630),
            ("tt_ott", 0.575),
            ("tt_width", 0.550),
            ("tt_wide", 0.600),
            ("tt_char_amt", 0.325),
            ("tt_bite", 0.225),
            ("tt_p_pos", 0.450),
            ("tt_p_fm", 0.150),
        ],
    ),
    (
        "Рык · Плазма",
        &[
            ("tt_phase", 0.050),
            ("tt_peak", 0.300),
            ("tt_p_phase", 0.100),
            ("tt_p_peak", 0.350),
            ("tt_pos", 0.550),
            ("tt_fm", 0.725),
            ("tt_mouth_res", 0.688),
            ("tt_heat", 0.250),
            ("tt_rage", 0.660),
            ("tt_ott", 0.237),
            ("tt_uni", 3.000),
            ("tt_wide", 0.150),
            ("tt_bite", 0.225),
            ("tt_p_pos", 0.250),
            ("tt_p_mouth", 0.225),
        ],
    ),
    (
        "Рык · Последний рык",
        &[
            ("tt_shift", 0.050),
            ("tt_phase", 0.450),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.650),
            ("tt_fm", 0.712),
            ("tt_mouth", 0.520),
            ("tt_mouth_res", 0.450),
            ("tt_heat", 0.250),
            ("tt_rage", 0.590),
            ("tt_ott", 0.237),
            ("tt_uni", 4.000),
            ("tt_width", 0.250),
            ("tt_wide", 0.700),
            ("tt_p_fm", 0.613),
        ],
    ),
    (
        "Рык · Пробой",
        &[
            ("tt_phase", 0.000),
            ("tt_peak", 0.150),
            ("tt_p_phase", 0.200),
            ("tt_p_peak", 0.150),
            ("tt_pos", 0.775),
            ("tt_mouth_res", 0.625),
            ("tt_ott", 0.237),
            ("tt_width", 0.450),
            ("tt_wide", 0.550),
            ("tt_bite", 0.038),
            ("tt_p_pos", 0.625),
            ("tt_p_mouth", 0.150),
        ],
    ),
    (
        "Рык · Ржавый йой",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.500),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.375),
            ("tt_mouth", 0.480),
            ("tt_mouth_res", 0.625),
            ("tt_heat", 0.600),
            ("tt_rage", 0.520),
            ("tt_width", 0.550),
            ("tt_p_pos", 0.650),
            ("tt_p_mouth", 0.550),
        ],
    ),
    (
        "Рык · Рёв из колодца",
        &[
            ("tt_phase", 0.250),
            ("tt_p_shift", 0.100),
            ("tt_fm", 0.475),
            ("tt_mouth", 0.240),
            ("tt_mouth_res", 0.775),
            ("tt_heat", 0.350),
            ("tt_rage", 0.680),
            ("tt_ott", 0.575),
            ("tt_uni", 3.000),
            ("tt_width", 0.550),
            ("tt_wide", 0.550),
            ("tt_bite", 0.188),
            ("tt_p_pos", 0.338),
        ],
    ),
    (
        "Рык · Слизень",
        &[
            ("tt_shift", 0.200),
            ("tt_p_shift", 0.200),
            ("tt_p_phase", 0.100),
            ("tt_pos", 0.550),
            ("tt_fm", 0.450),
            ("tt_mouth", 0.330),
            ("tt_mouth_res", 0.312),
            ("tt_heat", 0.600),
            ("tt_rage", 0.520),
            ("tt_wide", 0.150),
            ("tt_bite", 0.150),
            ("tt_p_fm", 0.350),
            ("tt_p_mouth", 0.650),
        ],
    ),
    (
        "Рык · Стальной язык",
        &[
            ("tt_shift", 0.250),
            ("tt_phase", 0.150),
            ("tt_peak", 0.300),
            ("tt_p_shift", 0.150),
            ("tt_p_phase", 0.200),
            ("tt_p_peak", 0.150),
            ("tt_pos", 0.175),
            ("tt_fm", 0.300),
            ("tt_mouth", 0.460),
            ("tt_mouth_res", 0.375),
            ("tt_heat", 0.500),
            ("tt_rage", 0.510),
            ("tt_ott", 0.425),
            ("tt_uni", 3.000),
            ("tt_width", 0.250),
            ("tt_wide", 0.150),
            ("tt_char_amt", 0.225),
            ("tt_p_pos", 0.225),
            ("tt_p_fm", 0.250),
        ],
    ),
    (
        "Рык · Тиски",
        &[
            ("tt_shift", 0.100),
            ("tt_phase", 0.500),
            ("tt_peak", 0.200),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.762),
            ("tt_fm", 0.550),
            ("tt_mouth_res", 0.325),
            ("tt_heat", 0.600),
            ("tt_rage", 0.620),
            ("tt_ott", 0.350),
            ("tt_wide", 0.450),
        ],
    ),
    (
        "Рык · Утробный",
        &[
            ("tt_shift", 0.100),
            ("tt_phase", 0.500),
            ("tt_p_shift", 0.200),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.563),
            ("tt_fm", 0.575),
            ("tt_mouth", 0.170),
            ("tt_mouth_res", 0.563),
            ("tt_heat", 0.750),
            ("tt_rage", 0.710),
            ("tt_ott", 0.425),
            ("tt_wide", 0.650),
            ("tt_char_amt", 0.250),
            ("tt_bite", 0.263),
            ("tt_p_pos", 0.688),
            ("tt_p_fm", 0.625),
        ],
    ),
    (
        "Рык · Хищник",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.500),
            ("tt_peak", 0.300),
            ("tt_p_phase", 0.050),
            ("tt_p_peak", 0.300),
            ("tt_pos", 0.350),
            ("tt_mouth", 0.520),
            ("tt_mouth_res", 0.750),
            ("tt_heat", 0.200),
            ("tt_rage", 0.440),
            ("tt_uni", 3.000),
            ("tt_wide", 0.450),
            ("tt_char_amt", 0.125),
            ("tt_bite", 0.075),
            ("tt_p_pos", 0.363),
            ("tt_p_fm", 0.075),
            ("tt_p_mouth", 0.475),
        ],
    ),
    (
        "Рык · Хрип",
        &[
            ("tt_phase", 0.000),
            ("tt_peak", 0.350),
            ("tt_p_peak", 0.350),
            ("tt_pos", 0.338),
            ("tt_mouth", 0.320),
            ("tt_mouth_res", 0.237),
            ("tt_heat", 0.450),
            ("tt_ott", 0.388),
            ("tt_uni", 3.000),
            ("tt_width", 0.200),
            ("tt_wide", 0.550),
            ("tt_char_amt", 0.438),
            ("tt_p_mouth", 0.287),
        ],
    ),
    (
        "Рык · Чугунный рёв",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.600),
            ("tt_fm", 0.650),
            ("tt_rage", 0.620),
            ("tt_width", 0.550),
            ("tt_wide", 0.250),
            ("tt_p_pos", 0.350),
            ("tt_p_fm", 0.450),
        ],
    ),
    (
        "Рык · Шершень",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.050),
            ("tt_peak", 0.200),
            ("tt_p_shift", 0.300),
            ("tt_p_phase", 0.200),
            ("tt_p_peak", 0.100),
            ("tt_pos", 0.250),
            ("tt_fm", 0.200),
            ("tt_mouth", 0.420),
            ("tt_rage", 0.330),
            ("tt_ott", 0.575),
            ("tt_width", 0.300),
            ("tt_wide", 0.600),
            ("tt_char_amt", 0.338),
            ("tt_p_pos", 0.225),
            ("tt_p_fm", 0.050),
            ("tt_p_mouth", 0.113),
        ],
    ),
    (
        "Рык · Электрорык",
        &[
            ("tt_shift", 0.350),
            ("tt_phase", 0.000),
            ("tt_p_shift", 0.350),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.863),
            ("tt_fm", 0.438),
            ("tt_mouth", 0.710),
            ("tt_mouth_res", 0.388),
            ("tt_heat", 0.750),
            ("tt_ott", 0.275),
            ("tt_uni", 3.000),
            ("tt_width", 0.600),
            ("tt_wide", 0.050),
            ("tt_char_amt", 0.625),
            ("tt_bite", 0.225),
            ("tt_p_pos", 0.725),
            ("tt_p_fm", 0.238),
            ("tt_p_mouth", 0.563),
        ],
    ),
    (
        "Тирраут · Арматура",
        &[
            ("tt_phase", 0.050),
            ("tt_peak", 0.350),
            ("tt_p_shift", 0.250),
            ("tt_mouth", 0.620),
            ("tt_mouth_res", 0.750),
            ("tt_heat", 0.500),
            ("tt_ott", 0.463),
            ("tt_uni", 3.000),
            ("tt_wide", 0.500),
            ("tt_p_pos", 0.125),
        ],
    ),
    (
        "Тирраут · Бензопила",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.200),
            ("tt_p_shift", 0.300),
            ("tt_p_phase", 0.200),
            ("tt_pos", 0.250),
            ("tt_fm", 0.750),
            ("tt_mouth", 0.720),
            ("tt_mouth_res", 0.563),
            ("tt_heat", 0.300),
            ("tt_rage", 0.670),
            ("tt_wide", 0.650),
            ("tt_char_amt", 0.325),
            ("tt_p_fm", 0.575),
            ("tt_p_mouth", 0.188),
        ],
    ),
    (
        "Тирраут · Бульдозер",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.400),
            ("tt_p_phase", 0.300),
            ("tt_pos", 0.825),
            ("tt_fm", 0.750),
            ("tt_mouth", 0.620),
            ("tt_mouth_res", 0.513),
            ("tt_heat", 0.750),
            ("tt_rage", 0.810),
            ("tt_ott", 0.387),
            ("tt_wide", 0.700),
            ("tt_char_amt", 0.463),
            ("tt_bite", 0.150),
            ("tt_p_fm", 0.350),
            ("tt_p_mouth", 0.550),
        ],
    ),
    (
        "Тирраут · Взрывник",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.000),
            ("tt_pos", 0.350),
            ("tt_fm", 0.750),
            ("tt_mouth", 0.380),
            ("tt_mouth_res", 0.350),
            ("tt_heat", 0.600),
            ("tt_rage", 0.390),
            ("tt_ott", 0.425),
            ("tt_width", 0.550),
            ("tt_wide", 0.450),
            ("tt_char_amt", 0.550),
            ("tt_p_pos", 0.150),
        ],
    ),
    (
        "Тирраут · Визг тормозов",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.000),
            ("tt_peak", 0.200),
            ("tt_p_shift", 0.100),
            ("tt_p_phase", 0.200),
            ("tt_p_peak", 0.100),
            ("tt_pos", 0.650),
            ("tt_fm", 0.175),
            ("tt_mouth", 0.820),
            ("tt_mouth_res", 0.450),
            ("tt_heat", 0.200),
            ("tt_rage", 0.440),
            ("tt_width", 0.450),
            ("tt_wide", 0.450),
            ("tt_bite", 0.075),
        ],
    ),
    (
        "Тирраут · Голодный рой",
        &[
            ("tt_phase", 0.000),
            ("tt_peak", 0.350),
            ("tt_p_peak", 0.350),
            ("tt_fm", 0.250),
            ("tt_mouth", 0.560),
            ("tt_mouth_res", 0.375),
            ("tt_heat", 0.500),
            ("tt_ott", 0.388),
            ("tt_wide", 0.350),
            ("tt_bite", 0.075),
            ("tt_p_fm", 0.150),
        ],
    ),
    (
        "Тирраут · Дробилка",
        &[
            ("tt_shift", 0.100),
            ("tt_phase", 0.000),
            ("tt_peak", 0.350),
            ("tt_p_peak", 0.200),
            ("tt_pos", 0.625),
            ("tt_mouth", 0.570),
            ("tt_mouth_res", 0.863),
            ("tt_heat", 0.100),
            ("tt_rage", 0.610),
            ("tt_uni", 3.000),
            ("tt_wide", 0.550),
            ("tt_p_pos", 0.338),
        ],
    ),
    (
        "Тирраут · Живой визг",
        &[
            ("tt_phase", 0.050),
            ("tt_peak", 0.300),
            ("tt_p_shift", 0.150),
            ("tt_p_phase", 0.300),
            ("tt_p_peak", 0.350),
            ("tt_pos", 0.250),
            ("tt_fm", 0.350),
            ("tt_mouth", 0.420),
            ("tt_mouth_res", 0.650),
            ("tt_ott", 0.388),
            ("tt_uni", 3.000),
            ("tt_width", 0.250),
            ("tt_wide", 0.650),
            ("tt_bite", 0.075),
            ("tt_p_mouth", 0.000),
        ],
    ),
    (
        "Тирраут · Животный",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.400),
            ("tt_p_phase", 0.050),
            ("tt_mouth", 0.430),
            ("tt_mouth_res", 0.850),
            ("tt_rage", 0.560),
            ("tt_char_amt", 0.375),
            ("tt_bite", 0.075),
            ("tt_p_mouth", 0.575),
        ],
    ),
    (
        "Тирраут · Кишки",
        &[
            ("tt_phase", 0.400),
            ("tt_peak", 0.200),
            ("tt_p_peak", 0.100),
            ("tt_pos", 0.550),
            ("tt_fm", 0.450),
            ("tt_mouth", 0.570),
            ("tt_heat", 0.250),
            ("tt_rage", 0.430),
            ("tt_wide", 0.550),
            ("tt_char_amt", 0.550),
            ("tt_p_pos", 0.550),
            ("tt_p_mouth", 0.550),
        ],
    ),
    (
        "Тирраут · Крушитель",
        &[
            ("tt_shift", 0.050),
            ("tt_phase", 0.500),
            ("tt_peak", 0.100),
            ("tt_p_phase", 0.100),
            ("tt_pos", 0.738),
            ("tt_fm", 0.512),
            ("tt_rage", 0.760),
            ("tt_ott", 0.275),
            ("tt_width", 0.300),
        ],
    ),
    (
        "Тирраут · Кузня",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.600),
            ("tt_peak", 0.200),
            ("tt_p_shift", 0.200),
            ("tt_p_phase", 0.300),
            ("tt_pos", 0.450),
            ("tt_fm", 0.350),
            ("tt_mouth", 0.340),
            ("tt_mouth_res", 0.725),
            ("tt_rage", 0.380),
            ("tt_ott", 0.350),
            ("tt_width", 0.550),
            ("tt_char_amt", 0.150),
            ("tt_p_pos", 0.150),
            ("tt_p_fm", 0.250),
            ("tt_p_mouth", 0.550),
        ],
    ),
    (
        "Тирраут · Металлолом",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.100),
            ("tt_peak", 0.200),
            ("tt_p_peak", 0.300),
            ("tt_pos", 0.350),
            ("tt_mouth_res", 0.850),
            ("tt_heat", 0.500),
            ("tt_ott", 0.350),
            ("tt_width", 0.550),
        ],
    ),
    (
        "Тирраут · Мутант",
        &[
            ("tt_phase", 0.150),
            ("tt_peak", 0.350),
            ("tt_p_shift", 0.150),
            ("tt_p_phase", 0.050),
            ("tt_p_peak", 0.300),
            ("tt_pos", 0.650),
            ("tt_fm", 0.700),
            ("tt_mouth", 0.540),
            ("tt_mouth_res", 0.725),
            ("tt_heat", 0.600),
            ("tt_rage", 0.680),
            ("tt_ott", 0.237),
            ("tt_uni", 3.000),
            ("tt_wide", 0.550),
            ("tt_char_amt", 0.500),
            ("tt_p_pos", 0.363),
            ("tt_p_fm", 0.350),
            ("tt_p_mouth", 0.413),
        ],
    ),
    (
        "Тирраут · Обрыв",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.000),
            ("tt_heat", 0.350),
            ("tt_ott", 0.463),
            ("tt_char_amt", 0.200),
            ("tt_p_fm", 0.425),
        ],
    ),
    (
        "Тирраут · Перегрызатель",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.100),
            ("tt_peak", 0.200),
            ("tt_p_shift", 0.050),
            ("tt_p_peak", 0.200),
            ("tt_pos", 0.450),
            ("tt_fm", 0.425),
            ("tt_mouth", 0.480),
            ("tt_mouth_res", 0.450),
            ("tt_heat", 0.700),
            ("tt_rage", 0.610),
            ("tt_char_amt", 0.550),
        ],
    ),
    (
        "Тирраут · Предел",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.100),
            ("tt_peak", 0.200),
            ("tt_p_shift", 0.200),
            ("tt_p_peak", 0.200),
            ("tt_fm", 0.450),
            ("tt_mouth", 0.430),
            ("tt_mouth_res", 0.450),
            ("tt_heat", 0.300),
            ("tt_ott", 0.350),
            ("tt_wide", 0.550),
        ],
    ),
    (
        "Тирраут · Разрыв аорты",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.000),
            ("tt_peak", 0.200),
            ("tt_p_peak", 0.200),
            ("tt_pos", 0.863),
            ("tt_fm", 0.325),
            ("tt_mouth_res", 0.338),
            ("tt_heat", 0.150),
            ("tt_uni", 3.000),
            ("tt_width", 0.650),
            ("tt_wide", 0.550),
            ("tt_char_amt", 0.500),
            ("tt_bite", 0.150),
            ("tt_p_pos", 0.450),
            ("tt_p_mouth", 0.287),
        ],
    ),
    (
        "Тирраут · Раскол",
        &[
            ("tt_shift", 0.100),
            ("tt_phase", 0.100),
            ("tt_peak", 0.200),
            ("tt_fm", 0.700),
            ("tt_rage", 0.430),
            ("tt_ott", 0.350),
            ("tt_width", 0.550),
            ("tt_wide", 0.550),
        ],
    ),
    (
        "Тирраут · Расплав",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.600),
            ("tt_p_phase", 0.100),
            ("tt_pos", 0.375),
            ("tt_fm", 0.575),
            ("tt_mouth", 0.570),
            ("tt_mouth_res", 0.675),
            ("tt_heat", 0.500),
            ("tt_rage", 0.730),
            ("tt_ott", 0.650),
            ("tt_uni", 3.000),
            ("tt_wide", 0.150),
            ("tt_char_amt", 0.300),
            ("tt_p_mouth", 0.350),
        ],
    ),
    (
        "Тирраут · Рвань",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.650),
            ("tt_pos", 0.150),
            ("tt_fm", 0.775),
            ("tt_heat", 0.500),
            ("tt_p_fm", 0.675),
        ],
    ),
    (
        "Тирраут · Ржавый пресс",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.100),
            ("tt_peak", 0.200),
            ("tt_p_shift", 0.200),
            ("tt_pos", 0.150),
            ("tt_mouth_res", 0.450),
            ("tt_heat", 0.350),
            ("tt_width", 0.550),
            ("tt_p_mouth", 0.575),
        ],
    ),
    (
        "Тирраут · Сдвиг реальности",
        &[
            ("tt_shift", 0.800),
            ("tt_peak", 0.200),
            ("tt_p_shift", 0.700),
            ("tt_p_phase", 0.300),
            ("tt_p_peak", 0.200),
            ("tt_pos", 0.250),
            ("tt_mouth", 0.620),
            ("tt_rage", 0.380),
            ("tt_ott", 0.463),
            ("tt_width", 0.200),
            ("tt_wide", 0.550),
            ("tt_p_mouth", 0.438),
        ],
    ),
    (
        "Тирраут · Слом",
        &[
            ("tt_phase", 0.000),
            ("tt_peak", 0.350),
            ("tt_p_peak", 0.300),
            ("tt_pos", 0.688),
            ("tt_fm", 0.087),
            ("tt_mouth", 0.570),
            ("tt_heat", 0.500),
            ("tt_ott", 0.237),
            ("tt_uni", 3.000),
            ("tt_width", 0.400),
            ("tt_wide", 0.550),
            ("tt_p_fm", 0.588),
            ("tt_p_mouth", 0.150),
        ],
    ),
    (
        "Тирраут · Термит",
        &[
            ("tt_phase", 0.650),
            ("tt_peak", 0.200),
            ("tt_p_phase", 0.100),
            ("tt_p_peak", 0.200),
            ("tt_pos", 0.050),
            ("tt_fm", 0.675),
            ("tt_mouth_res", 0.700),
            ("tt_ott", 0.463),
            ("tt_wide", 0.650),
            ("tt_char_amt", 0.150),
            ("tt_bite", 0.250),
            ("tt_p_pos", 0.150),
        ],
    ),
    (
        "Тирраут · Топор",
        &[
            ("tt_shift", 0.300),
            ("tt_phase", 0.500),
            ("tt_pos", 0.687),
            ("tt_fm", 0.275),
            ("tt_mouth", 0.610),
            ("tt_heat", 0.300),
            ("tt_rage", 0.670),
            ("tt_width", 0.650),
            ("tt_wide", 0.650),
            ("tt_bite", 0.075),
            ("tt_p_mouth", 0.250),
        ],
    ),
    (
        "Тирраут · Треск",
        &[
            ("tt_shift", 0.250),
            ("tt_phase", 0.000),
            ("tt_peak", 0.350),
            ("tt_p_shift", 0.300),
            ("tt_p_phase", 0.200),
            ("tt_p_peak", 0.300),
            ("tt_fm", 0.350),
            ("tt_mouth", 0.460),
            ("tt_mouth_res", 0.863),
            ("tt_heat", 0.500),
            ("tt_rage", 0.320),
            ("tt_uni", 3.000),
            ("tt_width", 0.250),
            ("tt_wide", 0.650),
            ("tt_bite", 0.575),
        ],
    ),
    (
        "Тирраут · Удушье",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.400),
            ("tt_peak", 0.200),
            ("tt_p_phase", 0.300),
            ("tt_pos", 0.275),
            ("tt_fm", 0.425),
            ("tt_mouth_res", 0.975),
            ("tt_heat", 0.300),
            ("tt_rage", 0.440),
            ("tt_ott", 0.350),
            ("tt_width", 0.550),
            ("tt_wide", 0.550),
            ("tt_bite", 0.150),
        ],
    ),
    (
        "Тирраут · Хребет",
        &[
            ("tt_shift", 0.200),
            ("tt_phase", 0.050),
            ("tt_peak", 0.300),
            ("tt_p_phase", 0.200),
            ("tt_p_peak", 0.350),
            ("tt_pos", 0.650),
            ("tt_fm", 0.350),
            ("tt_mouth", 0.560),
            ("tt_mouth_res", 0.675),
            ("tt_heat", 0.350),
            ("tt_ott", 0.575),
            ("tt_uni", 3.000),
            ("tt_p_pos", 0.225),
            ("tt_p_fm", 0.425),
            ("tt_p_mouth", 0.550),
        ],
    ),
    (
        "Тирраут · Шрапнель",
        &[
            ("tt_shift", 0.700),
            ("tt_phase", 0.000),
            ("tt_peak", 0.200),
            ("tt_pos", 0.463),
            ("tt_fm", 0.675),
            ("tt_mouth_res", 0.425),
            ("tt_uni", 3.000),
            ("tt_wide", 0.600),
            ("tt_char_amt", 0.250),
            ("tt_p_mouth", 0.150),
        ],
    ),
];

pub fn presets() -> Vec<(String, Kv)> {
    recipes()
        .into_iter()
        .map(|(name, mut kv)| {
            if let Some((_, over)) = TUNED.iter().find(|(n, _)| *n == name) {
                for (k, v) in over.iter() {
                    kv.retain(|(key, _)| key != k);
                    kv.push((k.to_string(), *v));
                }
            }
            (name, kv)
        })
        .collect()
}

fn recipes() -> Vec<(String, Kv)> {
    lib::library()
}

#[path = "tartar_lib.rs"]
mod lib;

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
    fn tartar_presets_stay_near_reference() {
        let mut far = Vec::new();
        let mut ds = Vec::new();
        for (name, kv) in presets() {
            let (l, r) = super::lab::render(&kv);
            let p = super::lab::profile(&l, &r);
            let crest = {
                let rms = (l.iter().chain(r.iter()).map(|x| x * x).sum::<f32>()
                    / (2 * l.len()) as f32)
                    .sqrt();
                20.0 * (l.iter().chain(r.iter()).fold(0.0f32, |m, x| m.max(x.abs()))
                    / rms.max(1e-9))
                .log10()
            };
            assert!(
                (4.0..=17.0).contains(&crest),
                "{name}: пик-фактор {crest:.1} дБ"
            );
            let d = super::lab::score(&kv);
            if d > 30.0 {
                far.push(format!(
                    "{name}: {d:.1} (ярк {:.0}, гарм {:.0}, бока {:.1})",
                    p.cen, p.harm, p.side
                ));
            }
            ds.push(d);
        }
        assert!(far.is_empty(), "далеко от эталонов:\n{}", far.join("\n"));
        ds.sort_by(f32::total_cmp);
        let median = ds[ds.len() / 2];
        assert!(
            median < 12.0,
            "середина библиотеки ушла от эталонов: {median:.1}"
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
                if lib::category(a) != lib::category(b) {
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
