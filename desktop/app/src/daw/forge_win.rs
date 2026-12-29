
use super::*;
use crate::{DCol, DPt};

use crate::daw::forge::mods::{Dest, LFOS, LfoShape, MACROS, MAX_PTS, SLOTS, Source};

pub const FORGE_TABS: [&str; 6] = ["Osc", "FX", "FX 2", "FX 3", "Matrix", "Table"];

fn tabs_for(id: &str) -> Vec<&'static str> {
    match id {
        "razlom" => vec!["Тартар", "FX", "Table"],
        "pixel" => vec!["Талос", "FX"],
        "kislota" => vec!["Оксис", "FX"],
        "nyx" => vec!["Никта", "FX"],
        "sylph" => vec!["Часть A", "Часть B", "FX"],
        "ansambl" => vec!["Лира", "FX"],
        "udar" => vec!["Кротос", "FX"],
        "orfey" => vec!["Орфей", "FX"],
        _ => FORGE_TABS.to_vec(),
    }
}

fn lfo_prefix(id: &str, l: usize) -> String {
    if id == "razlom" {
        "tt_p".into()
    } else {
        format!("l{l}")
    }
}

fn values_of(t: &Value, specs: &[faust::Spec]) -> HashMap<String, f32> {
    let mut v: HashMap<String, f32> = specs.iter().map(|sp| (sp.key.clone(), sp.init)).collect();
    if let Some(o) = t["ely"]["params"].as_object() {
        for (k, x) in o {
            if let Some(f) = x.as_f64() {
                v.insert(k.clone(), f as f32);
            }
        }
    }
    v
}

fn rings(v: &HashMap<String, f32>, armed: usize) -> HashMap<&'static str, (f32, bool)> {
    let g = |k: String| v.get(&k).copied().unwrap_or(0.0);
    let mut out: HashMap<&'static str, (f32, bool)> = HashMap::new();
    for n in 1..=SLOTS {
        let src = g(format!("m{n}_src")).round() as usize;
        let dst = Dest::from_index(g(format!("m{n}_dst")));
        let amt = g(format!("m{n}_amt"));
        if src == 0 || dst == Dest::None || amt == 0.0 || (armed > 0 && src != armed) {
            continue;
        }
        let e = out.entry(dst.key()).or_insert((0.0, false));
        e.0 += amt;
        e.1 |= g(format!("m{n}_bi")) >= 0.5;
    }
    out
}

pub(super) fn model(i: usize, t: &Value, x: &St, id: &str) -> DForge {
    use crate::daw::forge::ui;
    let specs = faust::specs(id);
    let tabs = tabs_for(id);
    let tab = if tabs.contains(&x.device_group.as_str()) {
        x.device_group.clone()
    } else {
        tabs[0].to_string()
    };
    let vals = values_of(t, &specs);
    let get = |k: &str| -> f32 { vals.get(k).copied().unwrap_or(0.0) };
    let armed = x.forge_arm as usize;
    let ring = rings(&vals, armed);
    let mk = |sp: &faust::Spec| -> DParam {
        let v = get(&sp.key) as f64;
        let unit = if sp.unit.is_empty() && sp.min == 0.0 && sp.max == 1.0 && sp.menu.is_empty() {
            "%"
        } else {
            &sp.unit
        };
        let mut p = param(
            format!("ely:{i}:{}", sp.key),
            &sp.name,
            v,
            [sp.min, sp.max, sp.init],
            unit,
            sp.log,
        );
        p.automatable = sp.automatable();
        if !sp.menu.is_empty() {
            p.choice = s(sp
                .menu
                .iter()
                .find(|(m, _)| (*m - v as f32).abs() < 0.5)
                .map(|(_, n)| n.split(':').next().unwrap_or(n).to_string())
                .unwrap_or_else(|| "Выбрать".into()));
        }
        p.modable = sp.menu.is_empty() && Dest::of_key(&sp.key).is_some();
        if let Some((amt, bi)) = ring.get(sp.key.as_str()) {
            p.mod_amt = *amt;
            p.mod_bi = *bi;
        }
        p
    };
    let group = |g: &str, skip_on: bool| -> Vec<DParam> {
        specs
            .iter()
            .filter(|sp| sp.group == g && !(skip_on && sp.key.ends_with("_on")))
            .map(mk)
            .collect()
    };
    let by_keys = |keys: &[String]| -> Vec<DParam> {
        keys.iter()
            .filter_map(|k| specs.iter().find(|sp| &sp.key == k))
            .map(mk)
            .collect()
    };
    let section =
        |key: &str, title: &str, kind: &str, params: Vec<DParam>, on: bool| DForgeSection {
            key: s(key),
            title: s(title),
            kind: s(kind),
            params: vm(params),
            curve: s(""),
            curve2: s(""),
            on,
            chips: vm(Vec::new()),
            chip: s(""),
            src: 0,
            armed: false,
            pts: vm(Vec::new()),
        };
    let mut out = Vec::new();
    match tab.as_str() {
        "Table" => {
            use crate::daw::forge::table;
            let slot = x.tbl_slot.clamp(1, table::USER_SLOTS);
            let frames = if x.tbl_frames.is_empty() {
                table::user_frames(slot)
            } else {
                x.tbl_frames.clone()
            };
            let n = frames.len();
            let f = x.tbl_frame.min(n - 1);
            let mut sec = section(
                "",
                &format!("Своя таблица {slot} · кадр {} из {n}", f + 1),
                "table",
                Vec::new(),
                true,
            );
            let mut path = String::new();
            {
                use std::fmt::Write as _;
                let fr = &frames[f];
                for i in 0..=256 {
                    let v = fr[(i * (fr.len() - 1)) / 256];
                    let _ = write!(
                        path,
                        "{} {:.1} {:.1} ",
                        if i == 0 { "M" } else { "L" },
                        i as f32 * 320.0 / 256.0,
                        50.0 - 46.0 * v
                    );
                }
            }
            sec.curve = s(path);
            let idx = table::NAMES
                .iter()
                .position(|(n, _)| *n == format!("user{slot}"))
                .unwrap_or(0) as f32;
            sec.curve2 = s(ui::table_3d(
                idx,
                if n > 1 {
                    f as f32 / (n - 1) as f32
                } else {
                    0.0
                },
                0.0,
                0.0,
            )
            .0);
            sec.chips = vm((1..=table::USER_SLOTS).map(|k| s(k.to_string())).collect());
            sec.chip = s(slot.to_string());
            out.push(sec);
        }
        "Тартар" => {
            use crate::daw::forge::{patch, tartar};
            let eng = tartar::derive(&vals);
            let ev: HashMap<String, f32> = eng.iter().cloned().collect();
            let eg = |k: &str| ev.get(k).copied().unwrap_or(0.0);
            let mut ryk = section("", "Рык", "osc", group("Рык", false), true);
            let (back, front) =
                ui::table_3d(eg("a_table"), eg("a_pos"), eg("a_warp2"), eg("a_wamt2"));
            ryk.curve = s(back);
            ryk.curve2 = s(front);
            out.push(ryk);
            out.push(section("", "Тембр", "plain", group("Тембр", false), true));
            let mut mouth = section(
                "",
                "Пасть",
                "filter",
                group("Пасть", false),
                eg("f1_on") >= 0.5,
            );
            mouth.curve = s(if eg("f1_on") >= 0.5 {
                ui::filter_response(eg("f1_type"), eg("f1_cut"), eg("f1_res"), 0.0)
            } else {
                "M 0 40 L 320 40".to_string()
            });
            out.push(mouth);
            out.push(section("", "Ярость", "plain", group("Ярость", false), true));
            let mut pulse = section("", "Пульс", "lfo", group("Пульс", false), true);
            let lp = patch::Patch::from_map(&patch::values(&eng)).lfo[0];
            pulse.curve = s(ui::lfo(&lp));
            pulse.pts = vm(ui::lfo_points(&lp)
                .into_iter()
                .map(|(x, y)| DPt { x, y })
                .collect());
            out.push(pulse);
            out.push(section("", "Удар", "plain", group("Удар", false), true));
            out.push(section("", "Sub", "plain", group("Sub", false), true));
            out.push(section("", "Выход", "plain", group("Выход", false), true));
        }
        "Талос" => {
            use crate::daw::forge::chip;
            let mut ch = section("", "Channel", "env", group("Channel", false), true);
            ch.curve = s(chip::wave_path(&vals));
            out.push(ch);
            let mut env = section("", "Envelope", "env", group("Envelope", false), true);
            env.curve = s(chip::env_path(&vals));
            out.push(env);
            for g in ["Arp", "Pitch", "Hardware"] {
                out.push(section("", g, "plain", group(g, false), true));
            }
        }
        "Оксис" => {
            use crate::daw::forge::{oxis, ui};
            let mut osc = section("", "Osc", "env", group("Osc", false), true);
            osc.curve = s(oxis::wave_path(&vals));
            out.push(osc);
            let g = |k: &str, d: f32| vals.get(k).copied().unwrap_or(d);
            let mut flt = section("", "Filter", "filter", group("Filter", false), true);
            flt.curve = s(ui::filter_response(
                oxis::response_kind(&vals),
                g("ox_cut", 520.0),
                g("ox_res", 0.65),
                0.0,
            ));
            out.push(flt);
            out.push(section("", "Accent", "plain", group("Accent", false), true));
            let mut amp = section("", "Amp", "env", group("Amp", false), true);
            amp.curve = s(oxis::amp_path(&vals));
            out.push(amp);
            out.push(section("", "Slide", "plain", group("Slide", false), true));
            out.push(section("", "Drive", "plain", group("Drive", false), true));
        }
        "Никта" => {
            use crate::daw::forge::fm;
            let mut alg = section("", "Algorithm", "env", group("Algorithm", false), true);
            alg.curve = s(fm::alg_path(&vals));
            out.push(alg);
            for n in 1..=fm::OPS {
                let g = format!("Op {n}");
                let lvl = vals.get(&format!("nx{n}_level")).copied().unwrap_or(0.0);
                let mut op = section("", &g, "env", group(&g, false), lvl > 0.0);
                op.curve = s(fm::env_path(&vals, n));
                out.push(op);
            }
            out.push(section("", "LFO", "plain", group("LFO", false), true));
        }
        "Часть A" | "Часть B" => {
            use crate::daw::forge::{analog, filter::Kind, ui};
            let (p, up) = if tab == "Часть A" {
                ("a", "A")
            } else {
                ("b", "B")
            };
            out.push(section("", "Global", "plain", group("Global", false), true));
            let g = |k: &str, d: f32| vals.get(&format!("au{p}_{k}")).copied().unwrap_or(d);
            let mut osc = section(
                "",
                "Osc",
                "env",
                group(&format!("{up} · Osc"), false),
                g("vol", 0.8) > 0.0,
            );
            osc.curve = s(analog::osc_path(&vals, p));
            out.push(osc);
            let mut flt = section(
                "",
                "Filter",
                "filter",
                group(&format!("{up} · Filter"), false),
                true,
            );
            let kind = [Kind::Lp24, Kind::Lp12, Kind::Bp, Kind::Hp12]
                [(g("ftype", 0.0).round().max(0.0) as usize).min(3)];
            let ki = Kind::ALL.iter().position(|(k, _)| *k == kind).unwrap_or(0) as f32;
            flt.curve = s(if g("ftype", 0.0).round() as i32 == 4 {
                "M 0 40 L 320 40".to_string()
            } else {
                ui::filter_response(ki, g("cut", 2500.0), g("res", 0.15), 0.0)
            });
            out.push(flt);
            let mut fe = section(
                "",
                "Filter Env",
                "env",
                group(&format!("{up} · Filter Env"), false),
                true,
            );
            fe.curve = s(analog::env_path(&vals, p, false));
            out.push(fe);
            let mut amp = section("", "Amp", "env", group(&format!("{up} · Amp"), false), true);
            amp.curve = s(analog::env_path(&vals, p, true));
            out.push(amp);
            out.push(section(
                "",
                "LFO",
                "plain",
                group(&format!("{up} · LFO"), false),
                true,
            ));
        }
        "Лира" => {
            use crate::daw::forge::lira;
            let mut m = section("", "Model", "env", group("Model", false), true);
            m.curve = s(lira::model_path(&vals));
            out.push(m);
            for g in ["Exciter", "Resonator", "Ensemble", "Envelope"] {
                out.push(section("", g, "plain", group(g, false), true));
            }
        }
        "Кротос" => {
            use crate::daw::forge::drums;
            const EN: [&str; 9] = [
                "Kick",
                "Snare",
                "Clap",
                "Closed Hat",
                "Open Hat",
                "Crash",
                "Toms",
                "Rim",
                "Cowbell",
            ];
            for (i, (id, title, _)) in drums::PIECES.iter().enumerate() {
                let lvl = vals.get(&format!("{id}_level")).copied().unwrap_or(0.8);
                let mut pad = section(
                    &format!("{id}_level"),
                    EN.get(i).copied().unwrap_or(title),
                    "pad",
                    group(title, false),
                    lvl >= 0.5,
                );
                pad.chips = vm(vec![s("▶")]);
                out.push(pad);
            }
            out.push(section("", "Kit", "plain", group("Кит", false), true));
        }
        "Орфей" => {
            use crate::daw::forge::rompler;
            let idx = vals.get("or_inst").copied().unwrap_or(0.0).round().max(0.0) as usize;
            let mut ins = section("", "Instrument", "arts", group("Instrument", false), true);
            ins.curve = s(rompler::overview(idx));
            ins.chips = vm(rompler::articulations_of(idx)
                .into_iter()
                .map(|(_, l)| s(l))
                .collect());
            out.push(ins);
            out.push(section("", "Play", "plain", group("Play", false), true));
            out.push(section("", "Tone", "plain", group("Tone", false), true));
        }
        "FX" | "FX 2" | "FX 3" => {
            let want = match tab.as_str() {
                "FX 2" => "FX2:",
                "FX 3" => "FX3:",
                _ => "FX:",
            };
            let mut groups: Vec<String> = Vec::new();
            for sp in specs.iter().filter(|sp| sp.group.starts_with(want)) {
                if !groups.contains(&sp.group) {
                    groups.push(sp.group.clone());
                }
            }
            for g in groups {
                let on_key = specs
                    .iter()
                    .find(|sp| sp.group == g && sp.key.ends_with("_on"))
                    .map(|sp| sp.key.clone());
                let on = on_key.as_deref().map(|k| get(k) >= 0.5).unwrap_or(true);
                let title = g.trim_start_matches(want).trim().to_string();
                out.push(section(
                    on_key.as_deref().unwrap_or(""),
                    &title,
                    "fx",
                    group(&g, true),
                    on,
                ));
            }
        }
        "Matrix" => {
            let mut blank = false;
            for n in 1..=SLOTS {
                let keys = [
                    format!("m{n}_src"),
                    format!("m{n}_dst"),
                    format!("m{n}_amt"),
                    format!("m{n}_bi"),
                    format!("m{n}_via"),
                ];
                let used = get(&keys[0]) >= 0.5 && get(&keys[1]) >= 0.5;
                if !used && blank {
                    continue;
                }
                blank |= !used;
                let mut sec = section(
                    &format!("{n}"),
                    &format!("{n}"),
                    "slot",
                    by_keys(&keys),
                    used,
                );
                if used {
                    sec.chips = vm(vec![s("✕")]);
                }
                out.push(sec);
            }
        }
        _ => {
            for (p, title) in [("a", "Osc A"), ("b", "Osc B")] {
                if get(&format!("{p}_linked")) >= 0.5 {
                    out.push(section(
                        &format!("{p}_on"),
                        &format!("{title} · Imported"),
                        "plain",
                        group(title, true),
                        get(&format!("{p}_on")) >= 0.5,
                    ));
                    continue;
                }
                let mut sec = section(
                    &format!("{p}_on"),
                    title,
                    "osc",
                    group(title, true),
                    get(&format!("{p}_on")) >= 0.5,
                );
                let (back, front) = ui::table_3d(
                    get(&format!("{p}_table")),
                    get(&format!("{p}_pos")),
                    get(&format!("{p}_warp")),
                    get(&format!("{p}_wamt")),
                );
                sec.curve = s(back);
                sec.curve2 = s(front);
                out.push(sec);
            }
            out.push(section(
                "sub_on",
                "Sub",
                "plain",
                group("Sub", true),
                get("sub_on") >= 0.5,
            ));
            let mut noise = section(
                "noise_on",
                "Noise",
                "noise",
                group("Noise", true),
                get("noise_on") >= 0.5,
            );
            noise.chips = vm(vec![s("Файл…")]);
            out.push(noise);
            let fi = x.forge_filt.clamp(1, 2);
            let (fp, ft) = if fi == 1 {
                ("f1", "Filter 1")
            } else {
                ("f2", "Filter 2")
            };
            let mut fparams = group(ft, true);
            if fi == 2 {
                fparams.extend(by_keys(&["f_serial".to_string()]));
            }
            let mut sec = section(
                &format!("{fp}_on"),
                "Filter",
                "filter",
                fparams,
                get(&format!("{fp}_on")) >= 0.5,
            );
            sec.curve = s(ui::filter_response(
                get(&format!("{fp}_type")),
                get(&format!("{fp}_cut")),
                get(&format!("{fp}_res")),
                get(&format!("{fp}_drive")),
            ));
            sec.chips = vm(vec![s("1"), s("2")]);
            sec.chip = s(fi.to_string());
            out.push(sec);
            out.push(section(
                "vd_on",
                "Voice Drive",
                "plain",
                group("Voice Drive", true),
                get("vd_on") >= 0.5,
            ));
            let e = x.forge_env.clamp(1, 4);
            let eg = if e == 1 {
                "Env 1 (Amp)".to_string()
            } else {
                format!("Env {e}")
            };
            let mut env = section("", "Env", "env", group(&eg, false), true);
            let ek = |k: &str| get(&format!("e{e}_{k}"));
            env.curve = s(ui::envelope(
                ek("a"),
                ek("h"),
                ek("d"),
                ek("s"),
                ek("r"),
                ek("c"),
            ));
            env.chips = vm(vec![s("1"), s("2"), s("3"), s("4")]);
            env.chip = s(format!("{e}"));
            env.src = match e {
                2 => Source::Env2,
                3 => Source::Env3,
                4 => Source::Env4,
                _ => Source::AmpEnv,
            } as i32;
            env.armed = armed == env.src as usize;
            out.push(env);
            let l = x.forge_lfo.clamp(1, LFOS as u8) as usize;
            let mut lfo = section("", "LFO", "lfo", group(&format!("LFO {l}"), false), true);
            let kv: Vec<(String, f32)> = vals.iter().map(|(k, v)| (k.clone(), *v)).collect();
            let lp =
                crate::daw::forge::patch::Patch::from_map(&crate::daw::forge::patch::values(&kv))
                    .lfo[l - 1];
            lfo.curve = s(ui::lfo(&lp));
            lfo.pts = vm(ui::lfo_points(&lp)
                .into_iter()
                .map(|(x, y)| DPt { x, y })
                .collect());
            lfo.chips = vm((1..=LFOS).map(|k| s(k.to_string())).collect());
            lfo.chip = s(format!("{l}"));
            lfo.src = Source::lfo(l - 1) as i32;
            lfo.armed = armed == lfo.src as usize;
            out.push(lfo);
            let mut mac = section("", "Macros", "macros", group("Macros", false), true);
            mac.chips = vm((1..=MACROS).map(|k| s(format!("✛{k}"))).collect());
            mac.chip = s(
                if (Source::Macro1 as usize..=Source::Macro8 as usize).contains(&armed) {
                    format!("✛{}", armed - Source::Macro1 as usize + 1)
                } else {
                    String::new()
                },
            );
            out.push(mac);
            out.push(section("", "Voice", "plain", group("Voice", false), true));
            let imported = get("c_linked") >= 0.5;
            let wave = get("c_mode").round() == 6.0;
            let (title, kind) = if imported {
                ("Osc C · Imported", "plain")
            } else if wave {
                ("Osc C · WT", "osc")
            } else {
                ("Osc C", "grain")
            };
            let mut c = section(
                "c_on",
                title,
                kind,
                group("Osc C", true),
                get("c_on") >= 0.5,
            );
            if wave && !imported {
                let (back, front) =
                    ui::table_3d(get("c_table"), get("c_pos"), get("c_warp"), get("c_wamt"));
                c.curve = s(back);
                c.curve2 = s(front);
            } else if !imported {
                use crate::daw::forge::noise;
                let i = get("c_src").round().max(0.0) as usize;
                let buf = noise::get(noise::GRAINS.get(i).map(|(n, _)| *n).unwrap_or("choir"));
                c.curve = s(noise::overview(&buf));
                let x = get("c_pos").clamp(0.0, 1.0) * 320.0;
                c.curve2 = s(format!("M {x:.1} 0 L {x:.1} 100"));
            }
            c.chips = vm(vec![s("Файл…"), s("SFZ…")]);
            out.push(c);
        }
    }
    let (skin, tagline) = match id {
        "razlom" => (
            "tartar",
            "Бас-движок тяжёлой музыки: саб отдельно и в моно, ярость только по середине, клиппер шины",
        ),
        "sirin" => (
            "seiren",
            "Волновой синтезатор: таблицы с морфом, унисон 16, warp, матрица 64, LFO по точкам",
        ),
        "sylph" => (
            "aura",
            "Аналог на две части: ШИМ, лестница, хорус I/II, слой и раздел",
        ),
        "nyx" => (
            "nyx",
            "FM на 4 оператора: 8 алгоритмов, колокола, EP, металл",
        ),
        "pixel" => ("irida", "Чиптюн: импульсы, треугольник, разрядность"),
        "kislota" => ("oxis", "303: диодная лестница, акцент с накопителем, слайд"),
        "ansambl" => (
            "lira",
            "Физмодели: щипок, смычок, духовые, хор, молоточки — ансамблем",
        ),
        "udar" => ("krotos", "Драм-машина: 9 барабанов, ▶ — удар, ноты GM"),
        "orfey" => (
            "orfey",
            "Оркестр: записанные инструменты, round robin, слои силы, артикуляции",
        ),
        _ => ("seiren", ""),
    };
    let arm = if armed > 0 {
        let name = Source::ALL.get(armed).map(|(_, n)| *n).unwrap_or("");
        format!(
            "✛ {name}: тяни любую ручку — это глубина модуляции · ПКМ по ручке — снять · ✛ ещё раз — готово"
        )
    } else {
        String::new()
    };
    let columns = if matches!(tab.as_str(), "FX" | "FX 2" | "FX 3") {
        let mut cols: Vec<(f32, Vec<DForgeSection>)> = (0..4).map(|_| (0.0, Vec::new())).collect();
        for sec in out.iter() {
            use slint::Model;
            let h = 34.0 + 51.0 * (sec.params.row_count() as f32 / 5.0).ceil();
            let k = (0..4)
                .min_by(|a, b| cols[*a].0.total_cmp(&cols[*b].0))
                .unwrap_or(0);
            cols[k].0 += h + 6.0;
            cols[k].1.push(sec.clone());
        }
        cols.into_iter()
            .map(|(_, v)| DCol { secs: vm(v) })
            .collect()
    } else {
        Vec::new()
    };
    DForge {
        on: true,
        skin: s(skin),
        tab: s(tab),
        tagline: s(tagline),
        sections: vm(out),
        arm: s(arm),
        tabs: vm(tabs.iter().map(|t| s(*t)).collect()),
        columns: vm(columns),
    }
}

fn set_ely(app: &AppWindow, ch: usize, kv: &[(String, f32)], fin: bool) {
    set_ely_with(app, ch, kv, fin, true);
}

fn set_ely_with(app: &AppWindow, ch: usize, kv: &[(String, f32)], fin: bool, redraw: bool) {
    if st(|x| x.before.is_none()) {
        let b = PIECE.lock().unwrap()["piece"].clone();
        st(|x| x.before = Some(b));
    }
    {
        let mut g = PIECE.lock().unwrap();
        let t = &mut g["piece"]["tracks"][ch];
        if !t["ely"]["params"].is_object() {
            t["ely"]["params"] = json!({});
        }
        for (k, v) in kv {
            t["ely"]["params"][k] = json!(*v);
        }
        t["ely"]["preset"] = json!("");
    }
    let p = PIECE.lock().unwrap()["piece"].clone();
    send(Cmd::FaustParams(ch, model::faust_params(&p["tracks"][ch])));
    if fin {
        let before = st(|x| x.before.take()).unwrap_or(Value::Null);
        if before != p {
            st(|x| {
                x.undo.push(before);
                x.redo.clear();
            });
            save(app, &client());
        }
    }
    if redraw || fin {
        show(app);
    }
}

fn refresh_lfo(app: &AppWindow) {
    use slint::Model;
    let Some(ch) = st(|x| x.settings) else { return };
    let p = PIECE.lock().unwrap()["piece"].clone();
    let t = &p["tracks"][ch];
    let id = txt(&t["ely"]["id"]);
    let fresh = st(|x| model(ch, t, x, &id));
    let set = app.get_daw_set();
    let secs = set.forge.sections;
    for i in 0..secs.row_count() {
        let (Some(old), Some(new)) = (secs.row_data(i), fresh.sections.row_data(i)) else {
            continue;
        };
        if old.kind == "lfo" && new.kind == "lfo" {
            secs.set_row_data(
                i,
                DForgeSection {
                    curve: new.curve,
                    pts: new.pts,
                    ..old
                },
            );
        }
    }
}

fn channel_values(p: &Value, ch: usize) -> (String, HashMap<String, f32>) {
    let id = txt(&p["tracks"][ch]["ely"]["id"]);
    let specs = faust::specs(&id);
    (id, values_of(&p["tracks"][ch], &specs))
}

fn finish_import(token: &std::sync::Arc<()>, ch: usize) -> bool {
    st(|q| {
        if !q
            .forge_job
            .as_ref()
            .is_some_and(|t| std::sync::Arc::ptr_eq(t, token))
        {
            return false;
        }
        q.forge_job = None;
        q.settings == Some(ch)
    })
}

fn import_asset<T: Send + 'static>(
    app: &AppWindow,
    p: &Value,
    ch: usize,
    prepare: impl FnOnce() -> Option<Result<T, String>> + Send + 'static,
    apply: impl FnOnce(&AppWindow, T) -> Result<String, String> + Send + 'static,
) {
    use std::sync::Arc;
    let token = Arc::new(());
    st(|q| q.forge_job = Some(token.clone()));
    let original = p["tracks"][ch].clone();
    let weak = slint::ComponentHandle::as_weak(app);
    std::thread::spawn(move || {
        let result = prepare();
        let _ = weak.upgrade_in_event_loop(move |app| {
            let active = finish_import(&token, ch);
            let Some(result) = result else { return };
            if !active || !app.get_music_piece().open || piece()["tracks"][ch] != original {
                return;
            }
            match result.and_then(|data| apply(&app, data)) {
                Ok(info) => crate::toast(&app, &info, false),
                Err(e) => crate::toast(&app, &format!("Слот не изменён. {e}"), true),
            }
        });
    });
}

fn pick_sound(title: &str) -> Option<std::path::PathBuf> {
    rfd::FileDialog::new()
        .add_filter("Звук", &crate::daw::forge::audio::EXTS)
        .set_title(title)
        .pick_file()
}

pub(super) fn act(
    app: &AppWindow,
    p: &Value,
    what: &str,
    a: i32,
    b: i32,
    xv: f32,
    text: &str,
) -> bool {
    match what {
        "forge-tab" => {
            let id = st(|x| x.settings)
                .map(|ch| txt(&p["tracks"][ch]["ely"]["id"]))
                .unwrap_or_default();
            if tabs_for(&id).contains(&text) {
                st(|x| x.device_group = text.to_string());
                show(app);
            }
        }
        "forge-chip" => {
            let mut it = text.splitn(3, '|');
            let (kind, key, chip) = (
                it.next().unwrap_or(""),
                it.next().unwrap_or(""),
                it.next().unwrap_or(""),
            );
            let n = chip.trim_start_matches('✛').parse::<i64>().unwrap_or(0);
            match kind {
                "env" => st(|x| x.forge_env = n.clamp(1, 4) as u8),
                "arts" => {
                    if let Some(ch) = st(|x| x.settings) {
                        let (_, v) = channel_values(p, ch);
                        let idx =
                            v.get("or_inst").copied().unwrap_or(0.0).round().max(0.0) as usize;
                        if let Some((k, _)) = crate::daw::forge::rompler::articulations_of(idx)
                            .into_iter()
                            .find(|(_, l)| l == chip)
                        {
                            crate::daw::engine::send(crate::daw::engine::Cmd::Audition(ch, k, 1));
                        }
                    }
                    return true;
                }
                "pad" => {
                    let piece = key.trim_end_matches("_level");
                    if let Some((_, _, note)) = crate::daw::forge::drums::PIECES
                        .iter()
                        .find(|(id, _, _)| *id == piece)
                        && let Some(ch) = st(|x| x.settings)
                    {
                        crate::daw::engine::send(crate::daw::engine::Cmd::Audition(ch, *note, 110));
                    }
                    return true;
                }
                "lfo" => st(|x| x.forge_lfo = n.clamp(1, LFOS as i64) as u8),
                "filter" => st(|x| x.forge_filt = n.clamp(1, 2) as u8),
                "macros" => {
                    let src = Source::macro_(n.clamp(1, MACROS as i64) as usize - 1) as u8;
                    st(|x| x.forge_arm = if x.forge_arm == src { 0 } else { src });
                }
                "grain" | "noise" if chip == "Файл…" => {
                    use crate::daw::forge::noise;
                    let Some(ch) = st(|x| x.settings) else {
                        return true;
                    };
                    let (_, values) = channel_values(p, ch);
                    let grain = kind == "grain";
                    let (sources, param, title) = if grain {
                        (&noise::GRAINS, "c_src", "Сэмпл для зёрен")
                    } else {
                        (&noise::NOISES, "noise_type", "Свой шум")
                    };
                    let current = values.get(param).copied().unwrap_or_default().round() as usize;
                    let slot = if sources
                        .get(current)
                        .is_some_and(|(name, _)| name.starts_with(kind))
                    {
                        current
                    } else {
                        let Some(first) =
                            sources.iter().position(|(name, _)| name.starts_with(kind))
                        else {
                            return true;
                        };
                        first
                    };
                    let (name, label) = sources[slot];
                    import_asset(
                        app,
                        p,
                        ch,
                        move || Some(noise::prepare(name, &pick_sound(title)?)),
                        move |app, job| {
                            noise::apply(job)?;
                            if grain {
                                set_ely(
                                    app,
                                    ch,
                                    &[
                                        ("c_src".into(), slot as f32),
                                        ("c_on".into(), 1.0),
                                        ("c_linked".into(), 0.0),
                                        ("c_mode".into(), 0.0),
                                    ],
                                    true,
                                );
                            } else {
                                set_ely(
                                    app,
                                    ch,
                                    &[("noise_type".into(), slot as f32), ("noise_on".into(), 1.0)],
                                    true,
                                );
                            }
                            Ok(format!("Сэмпл записан в «{label}»"))
                        },
                    );
                    return true;
                }
                "grain" if chip == "SFZ…" => {
                    use crate::daw::forge::multi;
                    let Some(ch) = st(|x| x.settings) else {
                        return true;
                    };
                    let (_, v) = channel_values(p, ch);
                    let slot = v
                        .get("c_multi")
                        .copied()
                        .unwrap_or(0.0)
                        .round()
                        .clamp(0.0, 3.0) as usize
                        + 1;
                    import_asset(
                        app,
                        p,
                        ch,
                        move || {
                            let path = rfd::FileDialog::new()
                                .add_filter("SFZ", &["sfz"])
                                .set_title("Мультисэмпл (SFZ)")
                                .pick_file()?;
                            Some(multi::prepare(slot, &path))
                        },
                        move |app, job| {
                            let n = multi::apply(job)?;
                            set_ely(
                                app,
                                ch,
                                &[
                                    ("c_mode".into(), 4.0),
                                    ("c_on".into(), 1.0),
                                    ("c_linked".into(), 0.0),
                                ],
                                true,
                            );
                            Ok(format!("SFZ в слоте User {slot} · регионов {n}"))
                        },
                    );
                    return true;
                }
                "slot" if chip == "✕" => {
                    if let (Some(ch), Ok(n)) = (st(|x| x.settings), key.parse::<usize>()) {
                        let kv = vec![
                            (format!("m{n}_src"), 0.0),
                            (format!("m{n}_dst"), 0.0),
                            (format!("m{n}_amt"), 0.0),
                            (format!("m{n}_bi"), 0.0),
                            (format!("m{n}_via"), 0.0),
                        ];
                        set_ely(app, ch, &kv, true);
                        return true;
                    }
                }
                _ => {}
            }
            show(app);
        }
        "forge-arm" => {
            let src = a.clamp(0, Source::ALL.len() as i32 - 1) as u8;
            st(|x| x.forge_arm = if x.forge_arm == src { 0 } else { src });
            show(app);
        }
        "forge-mod" | "forge-unmod" => {
            let armed = st(|x| x.forge_arm) as usize;
            let Some(ch) = st(|x| x.settings) else {
                return true;
            };
            let key = text.rsplit(':').next().unwrap_or("");
            let Some(dest) = Dest::of_key(key) else {
                return true;
            };
            if armed == 0 {
                return true;
            }
            let (_, v) = channel_values(p, ch);
            let g = |k: String| v.get(&k).copied().unwrap_or(0.0);
            let same = (1..=SLOTS).find(|n| {
                g(format!("m{n}_src")).round() as usize == armed
                    && Dest::from_index(g(format!("m{n}_dst"))) == dest
                    && g(format!("m{n}_amt")) != 0.0
            });
            let free = || {
                (1..=SLOTS).find(|n| g(format!("m{n}_src")) < 0.5 || g(format!("m{n}_amt")) == 0.0)
            };
            let amt = if what == "forge-unmod" {
                0.0
            } else {
                xv.clamp(-1.0, 1.0)
            };
            let Some(n) = same.or_else(free) else {
                crate::toast(app, "Все 64 слота матрицы заняты", true);
                return true;
            };
            let kv = if amt.abs() < 0.005 && (a == 1 || what == "forge-unmod") {
                vec![
                    (format!("m{n}_src"), 0.0),
                    (format!("m{n}_dst"), 0.0),
                    (format!("m{n}_amt"), 0.0),
                    (format!("m{n}_bi"), 0.0),
                    (format!("m{n}_via"), 0.0),
                ]
            } else {
                vec![
                    (format!("m{n}_src"), armed as f32),
                    (format!("m{n}_dst"), dest as usize as f32),
                    (format!("m{n}_amt"), amt),
                ]
            };
            let fin = a == 1 || what == "forge-unmod";
            set_ely_with(app, ch, &kv, fin, fin);
        }
        "forge-type" => {
            let Some((pid, txt_in)) = text.split_once('|') else {
                return true;
            };
            let Some(ch) = st(|x| x.settings) else {
                return true;
            };
            let key = pid.rsplit(':').next().unwrap_or("");
            let id = txt(&p["tracks"][ch]["ely"]["id"]);
            let specs = faust::specs(&id);
            let Some(sp) = specs.iter().find(|sp| sp.key == key) else {
                return true;
            };
            match parse_typed(txt_in, sp) {
                Some(v) => knob(app, pid, v.clamp(sp.min, sp.max), true),
                None => crate::toast(app, &format!("Не понял значение «{txt_in}»"), true),
            }
        }
        "lfo-pt" => lfo_edit(app, p, a, b, xv),
        "forge-toggle" => {
            if let Some(ch) = st(|x| x.settings) {
                let (_, v) = channel_values(p, ch);
                let now = v.get(text).copied().unwrap_or(0.0);
                knob(
                    app,
                    &format!("ely:{ch}:{text}"),
                    if now >= 0.5 { 0.0 } else { 1.0 },
                    true,
                );
            }
        }
        w if w.starts_with("tbl-") => table_act(app, p, w, a, b, xv, text),
        _ => return false,
    }
    true
}

fn parse_typed(text: &str, sp: &faust::Spec) -> Option<f32> {
    let t = text.trim().to_lowercase().replace(',', ".");
    if !sp.menu.is_empty()
        && let Some((v, _)) = sp
            .menu
            .iter()
            .find(|(_, n)| n.to_lowercase() == t || n.to_lowercase().starts_with(&t))
    {
        return Some(*v);
    }
    let num: String = t
        .chars()
        .take_while(|c| c.is_ascii_digit() || matches!(c, '.' | '-' | '+'))
        .collect();
    let rest = t[num.len()..].trim().to_string();
    let mut v: f32 = num.parse().ok()?;
    let unit = sp.unit.as_str();
    match rest.as_str() {
        "k" | "khz" | "кгц" | "к" => v *= 1000.0,
        "ms" | "мс" if unit == "s" || unit == "с" => v /= 1000.0,
        "%" => v /= 100.0,
        _ => {
            if rest.is_empty() && unit.is_empty() && sp.min == 0.0 && sp.max == 1.0 && v > 1.0 {
                v /= 100.0;
            }
        }
    }
    Some(v)
}

fn lfo_pts(v: &HashMap<String, f32>, l: &str) -> Vec<(f32, f32, f32)> {
    let g = |k: String| v.get(&k).copied().unwrap_or(0.0);
    let shape = LfoShape::from_index(g(format!("{l}_shape")));
    match shape {
        LfoShape::Custom => {
            let n = (g(format!("{l}_n")).round() as usize).clamp(2, MAX_PTS);
            (1..=n)
                .map(|k| {
                    (
                        g(format!("{l}_x{k}")),
                        g(format!("{l}_y{k}")),
                        g(format!("{l}_c{k}")),
                    )
                })
                .collect()
        }
        LfoShape::Sine => vec![(0.0, 0.0, 0.0), (0.5, 1.0, -0.35), (1.0, 0.0, 0.35)],
        LfoShape::Tri => vec![(0.0, 0.0, 0.0), (0.5, 1.0, 0.0), (1.0, 0.0, 0.0)],
        LfoShape::SawUp => vec![(0.0, 0.0, 0.0), (1.0, 1.0, 0.0)],
        LfoShape::SawDown => vec![(0.0, 1.0, 0.0), (1.0, 0.0, 0.0)],
        LfoShape::Square | LfoShape::SampleHold | LfoShape::Smooth => vec![
            (0.0, 1.0, 0.0),
            (0.5, 1.0, 0.0),
            (0.5, 0.0, 0.0),
            (1.0, 0.0, 0.0),
        ],
        s => s.points().to_vec(),
    }
}

fn lfo_write(l: &str, pts: &[(f32, f32, f32)]) -> Vec<(String, f32)> {
    let custom = LfoShape::ALL
        .iter()
        .position(|(s, _)| *s == LfoShape::Custom)
        .unwrap_or(0) as f32;
    let mut kv = vec![
        (format!("{l}_shape"), custom),
        (format!("{l}_n"), pts.len() as f32),
    ];
    for (k, (x, y, c)) in pts.iter().enumerate() {
        let k = k + 1;
        kv.push((format!("{l}_x{k}"), (x * 1000.0).round() / 1000.0));
        kv.push((format!("{l}_y{k}"), (y * 1000.0).round() / 1000.0));
        kv.push((format!("{l}_c{k}"), (c * 1000.0).round() / 1000.0));
    }
    kv
}

fn lfo_edit(app: &AppWindow, p: &Value, a: i32, b: i32, xv: f32) {
    let Some(ch) = st(|x| x.settings) else { return };
    let (kind, keys) = (a / 10, a % 10);
    let (shift, ctrl) = (keys & 1 != 0, keys & 2 != 0);
    let (id, v) = channel_values(p, ch);
    let l = lfo_prefix(&id, st(|x| x.forge_lfo).clamp(1, LFOS as u8) as usize);
    let l = l.as_str();
    let mut pts = lfo_pts(&v, l);
    let (mx, my) = (xv.clamp(0.0, 1.0), b as f32 / 10000.0);
    let mut vy = ((94.0 - my * 100.0) / 88.0).clamp(0.0, 1.0);
    let mut vx = mx;
    if shift {
        vx = (vx * 16.0).round() / 16.0;
        vy = (vy * 8.0).round() / 8.0;
    }
    let near = |pts: &[(f32, f32, f32)]| -> Option<usize> {
        pts.iter()
            .enumerate()
            .map(|(i, (x, y, _))| {
                let (dx, dy) = ((x - mx) * 320.0, (94.0 - 88.0 * y) - my * 100.0);
                (i, (dx * dx + dy * dy).sqrt())
            })
            .filter(|(_, d)| *d < 10.0)
            .min_by(|a, b| a.1.total_cmp(&b.1))
            .map(|(i, _)| i)
    };
    let last = pts.len().saturating_sub(1);
    match kind {
        0 => {
            if ctrl {
                let seg = pts
                    .iter()
                    .position(|(x, _, _)| *x > mx)
                    .unwrap_or(last)
                    .max(1);
                st(|x| {
                    x.lfo_bend = Some((seg, my, pts[seg].2));
                    x.lfo_drag = None;
                });
                set_ely_with(app, ch, &lfo_write(l, &pts), false, false);
                refresh_lfo(app);
                return;
            }
            let idx = match near(&pts) {
                Some(i) => i,
                None if pts.len() < MAX_PTS => {
                    let at = pts
                        .iter()
                        .position(|(x, _, _)| *x > vx)
                        .unwrap_or(pts.len());
                    pts.insert(at, (vx, vy, 0.0));
                    at
                }
                None => return,
            };
            st(|x| {
                x.lfo_drag = Some(idx);
                x.lfo_bend = None;
            });
            set_ely_with(app, ch, &lfo_write(l, &pts), false, false);
            refresh_lfo(app);
        }
        1 => {
            if let Some((seg, y0, c0)) = st(|x| x.lfo_bend) {
                let prev = pts.get(seg.wrapping_sub(1)).map(|q| q.1).unwrap_or(0.0);
                if let Some(pt) = pts.get_mut(seg) {
                    let dir = if prev <= pt.1 { 1.0 } else { -1.0 };
                    pt.2 = (c0 + (y0 - my) * 4.0 * dir).clamp(-1.0, 1.0);
                }
                set_ely_with(app, ch, &lfo_write(l, &pts), false, false);
                refresh_lfo(app);
                return;
            }
            let Some(i) = st(|x| x.lfo_drag) else { return };
            if i >= pts.len() {
                return;
            }
            let lo = if i == 0 { 0.0 } else { pts[i - 1].0 };
            let hi = if i == last { 1.0 } else { pts[i + 1].0 };
            pts[i].0 = if i == 0 {
                0.0
            } else if i == last {
                1.0
            } else {
                vx.clamp(lo, hi)
            };
            pts[i].1 = vy;
            set_ely_with(app, ch, &lfo_write(l, &pts), false, false);
            refresh_lfo(app);
        }
        2 => {
            st(|x| {
                x.lfo_drag = None;
                x.lfo_bend = None;
            });
            set_ely(app, ch, &lfo_write(l, &pts), true);
        }
        3 | 4 => {
            if let Some(i) = near(&pts)
                && i != 0
                && i != last
                && pts.len() > 2
            {
                pts.remove(i);
                set_ely(app, ch, &lfo_write(l, &pts), true);
            }
        }
        _ => {}
    }
}

fn table_act(app: &AppWindow, p: &Value, what: &str, a: i32, b: i32, x: f32, text: &str) {
    use crate::daw::forge::{editor, table};
    let ensure = || {
        st(|q| {
            if q.tbl_frames.is_empty() {
                q.tbl_frames = table::user_frames(q.tbl_slot.clamp(1, table::USER_SLOTS));
            }
        })
    };
    if !matches!(what, "tbl-file" | "tbl-resample" | "tbl-frame") {
        st(|q| q.forge_job = None);
    }
    let save_tbl = || {
        let (slot, frames) = st(|q| (q.tbl_slot, q.tbl_frames.clone()));
        if let Err(e) = table::save_user(slot, &frames) {
            crate::toast(app, &format!("Таблица не записалась: {e}"), true);
        }
    };
    match what {
        "tbl-slot" => st(|q| {
            q.tbl_slot = (a.max(1) as usize).min(table::USER_SLOTS);
            q.tbl_frames.clear();
            q.tbl_frame = 0;
        }),
        "tbl-frame" => {
            ensure();
            st(|q| {
                q.tbl_frame =
                    (q.tbl_frame as i64 + a as i64).clamp(0, q.tbl_frames.len() as i64 - 1) as usize
            });
        }
        "tbl-draw" => {
            ensure();
            let pt = (a as f32 / 10000.0, 1.0 - 2.0 * (b as f32 / 10000.0));
            st(|q| {
                let from = if x > 0.5 {
                    pt
                } else {
                    q.tbl_last.unwrap_or(pt)
                };
                let f = q.tbl_frame.min(q.tbl_frames.len() - 1);
                editor::draw(&mut q.tbl_frames[f], from, pt);
                q.tbl_last = Some(pt);
            });
        }
        "tbl-up" => {
            st(|q| q.tbl_last = None);
            save_tbl();
        }
        "tbl-add" => {
            ensure();
            st(|q| {
                let f = q.tbl_frame.min(q.tbl_frames.len() - 1);
                let copy = q.tbl_frames[f].clone();
                if q.tbl_frames.len() < 256 {
                    q.tbl_frames.insert(f + 1, copy);
                    q.tbl_frame = f + 1;
                }
            });
            save_tbl();
        }
        "tbl-del" => {
            ensure();
            st(|q| {
                if q.tbl_frames.len() > 1 {
                    let f = q.tbl_frame.min(q.tbl_frames.len() - 1);
                    q.tbl_frames.remove(f);
                    q.tbl_frame = f.saturating_sub(1);
                }
            });
            save_tbl();
        }
        "tbl-morph" => {
            ensure();
            st(|q| {
                editor::morph(&mut q.tbl_frames, 32);
                q.tbl_frame = 0;
            });
            save_tbl();
        }
        "tbl-shape" => {
            ensure();
            st(|q| {
                let f = q.tbl_frame.min(q.tbl_frames.len() - 1);
                q.tbl_frames[f] = editor::shape(text);
            });
            save_tbl();
        }
        "tbl-smooth" => {
            ensure();
            st(|q| {
                let f = q.tbl_frame.min(q.tbl_frames.len() - 1);
                editor::smooth(&mut q.tbl_frames[f]);
            });
            save_tbl();
        }
        "tbl-norm" => {
            ensure();
            st(|q| editor::normalize(&mut q.tbl_frames));
            save_tbl();
        }
        "tbl-file" | "tbl-resample" => {
            let Some(ch) = st(|q| q.settings) else { return };
            let slot = st(|q| q.tbl_slot);
            let source = (what == "tbl-resample").then(|| {
                let track = &p["tracks"][ch]["ely"];
                let kv: Vec<_> = track["params"]
                    .as_object()
                    .into_iter()
                    .flatten()
                    .filter_map(|(k, v)| v.as_f64().map(|x| (k.clone(), x as f32)))
                    .collect();
                (txt(&track["id"]), kv)
            });
            let is_resample = source.is_some();
            if is_resample {
                crate::toast(app, "Строю таблицу из звука патча…", false);
            }
            import_asset(
                app,
                p,
                ch,
                move || {
                    let frames = if let Some((id, kv)) = source {
                        let values = crate::daw::forge::presets::engine_kv(&id, &kv);
                        Ok(editor::resample(&values, 1.5, 32))
                    } else {
                        editor::from_wav(&pick_sound("Таблица из файла")?)
                    };
                    Some(frames.and_then(|frames| table::prepare(slot, frames)))
                },
                move |app, job| {
                    let frames = table::apply(job)?;
                    let n = frames.len();
                    st(|q| {
                        q.tbl_frames = frames;
                        q.tbl_frame = 0;
                    });
                    show(app);
                    Ok(format!("Таблица {slot} · кадров {n}"))
                },
            );
            return;
        }
        "tbl-use" => {
            let Some(ch) = st(|q| q.settings) else { return };
            let slot = st(|q| q.tbl_slot);
            let idx = table::NAMES
                .iter()
                .position(|(n, _)| *n == format!("user{slot}"))
                .unwrap_or(0) as f32;
            if txt(&p["tracks"][ch]["ely"]["id"]) == "razlom" {
                let spec = crate::daw::forge::tartar::specs();
                let menu = spec
                    .iter()
                    .find(|q| q.key == "tt_table")
                    .map(|q| q.menu.clone())
                    .unwrap_or_default();
                let i = menu
                    .iter()
                    .position(|m| *m == format!("своя {slot}"))
                    .unwrap_or(0) as f32;
                set_ely(app, ch, &[("tt_table".into(), i)], true);
                return;
            }
            let osc = if text == "b" { "b" } else { "a" };
            set_ely(
                app,
                ch,
                &[(format!("{osc}_table"), idx), (format!("{osc}_on"), 1.0)],
                true,
            );
            return;
        }
        _ => {}
    }
    show(app);
}

pub fn live_tick(app: &AppWindow) {
    use crate::{DLive, ForgeLive};
    use slint::ComponentHandle;
    let g = app.global::<ForgeLive>();
    let Some(ch) = st(|x| x.settings) else {
        if g.get_live().on {
            g.set_live(DLive::default());
        }
        return;
    };
    let snap = crate::daw::forge::live::get(ch).unwrap_or_default();
    if !snap.on {
        if g.get_live().on {
            g.set_live(DLive::default());
        }
        return;
    }
    let p = PIECE.lock().unwrap()["piece"].clone();
    let t = &p["tracks"][ch];
    let id = txt(&t["ely"]["id"]);
    if !faust::is_forge(&id) {
        return;
    }
    let (l, idx_a, idx_b, warp_a, warp_b) = if id == "razlom" {
        let v = values_of(t, &faust::specs(&id));
        let e: HashMap<String, f32> = crate::daw::forge::tartar::derive(&v).into_iter().collect();
        let g = |k: &str| e.get(k).copied().unwrap_or(0.0);
        (0usize, g("a_table"), g("b_table"), g("a_warp"), g("b_warp"))
    } else {
        let v = values_of(t, &faust::specs(&id));
        let g = |k: &str| v.get(k).copied().unwrap_or(0.0);
        (
            st(|x| x.forge_lfo).clamp(1, LFOS as u8) as usize - 1,
            g("a_table"),
            g("b_table"),
            g("a_warp"),
            g("b_warp"),
        )
    };
    let (ph, val) = snap.lfo[l];
    use crate::daw::forge::ui;
    g.set_live(DLive {
        on: true,
        lfo_x: ph * 320.0,
        lfo_y: 94.0 - 88.0 * val,
        a_front: s(ui::table_front(idx_a, snap.pos[0], warp_a, snap.warp[0])),
        b_front: s(ui::table_front(idx_b, snap.pos[1], warp_b, snap.warp[1])),
    });
}

#[cfg(test)]
mod import_tests {
    use super::*;
    use std::sync::Arc;

    #[test]
    fn only_current_import_in_the_same_window_is_applied_once() {
        let old = Arc::new(());
        let current = Arc::new(());
        st(|q| q.settings = Some(2));
        st(|q| q.forge_job = Some(old.clone()));
        st(|q| q.forge_job = Some(current.clone()));
        assert!(!finish_import(&old, 2));
        assert!(finish_import(&current, 2));
        assert!(!finish_import(&current, 2));
        st(|q| q.forge_job = Some(current.clone()));
        st(|q| q.settings = None);
        st(|q| q.settings = Some(2));
        assert!(!finish_import(&current, 2));
        st(|q| q.forge_job = Some(current.clone()));
        st(|q| *q = St::default());
        st(|q| q.settings = Some(2));
        assert!(!finish_import(&current, 2));
        st(|q| *q = St::default());
    }
}
