use std::collections::HashMap;
use std::sync::OnceLock;
type Kv = Vec<(String, f32)>;
type Bank = Vec<(String, Kv)>;
#[cfg(test)]
#[path = "flux/meter.rs"]
mod meter;
#[path = "rompler_lib.rs"]
mod rompler_lib;
#[path = "trim.rs"]
mod trim;

fn load(id: &str, source: &str) -> Bank {
    let mut files: HashMap<_, _> = if id == "orfey" {
        rompler_lib::library().into_iter().collect()
    } else {
        HashMap::new()
    };
    let mut bank: Bank = Vec::new();
    for line in source.lines() {
        let (name, data) = line.split_once('\t').expect("имя и параметры");
        let mut map: std::collections::BTreeMap<String, f32> =
            serde_json::from_str(data).expect("параметры пресета");
        if id == "orfey" {
            let label = name.split_once(" · ").expect("источник").1;
            let Some(&idx) = files.get(label) else {
                continue;
            };
            map.insert("or_inst".into(), idx);
        }
        if let Some(db) = trim::level(id, name) {
            if id == "razlom" {
                map.insert("fx_out".into(), db);
            } else {
                map.insert("fx_clip_on".into(), 1.);
                let ceiling = match id {
                    "nyx" | "sirin" | "ansambl" => -3.2,
                    _ => -1.8,
                };
                map.insert("fx_clip_ceil".into(), ceiling);
                map.insert("fx_bus".into(), db.clamp(-24., 12.));
                map.insert("fx_clip_drive".into(), (db - 12.).max(0.));
                map.insert("fx_out".into(), 0.);
            }
        }
        bank.push((name.into(), map.into_iter().collect()));
    }
    if id == "orfey" {
        for (name, _) in &bank {
            files.remove(name.split_once(" · ").unwrap().1);
        }
        let mut extra: Vec<_> = files.into_iter().collect();
        extra.sort_by(|a, b| a.0.cmp(&b.0));
        for (label, idx) in extra {
            if matches!(
                label.as_str(),
                "VCSL · Идиофоны · Bell Tree Individual"
                    | "VCSL · Идиофоны · Finger Cymbals"
                    | "VCSL · Идиофоны · Guiro"
                    | "VCSL · Барабаны · Tom 2"
            ) {
                continue;
            }
            bank.push((
                format!("Local · {label}"),
                vec![
                    ("or_inst".into(), idx),
                    ("or_focus".into(), 0.38),
                    ("or_hall".into(), 0.09),
                ],
            ));
        }
    }
    bank
}
pub fn of(id: &str) -> Bank {
    macro_rules! banks {
        ($($key:literal),*) => {
            match id {
                $($key => {
                    static BANK: OnceLock<Bank> = OnceLock::new();
                    let data = include_str!(concat!("flux/", $key, ".tsv"));
                    BANK.get_or_init(|| load(id, data)).clone()
                },)*
                _ => Vec::new(),
            }
        };
    }
    banks!(
        "sirin", "razlom", "sylph", "nyx", "kislota", "ansambl", "udar", "pixel", "orfey"
    )
}

pub fn engine_kv(id: &str, kv: &[(String, f32)]) -> Kv {
    match id {
        "razlom" => super::tartar::derive(&kv.iter().cloned().collect()),
        _ => kv.to_vec(),
    }
}

pub const IDS: [&str; 9] = [
    "razlom", "sirin", "sylph", "nyx", "pixel", "kislota", "ansambl", "udar", "orfey",
];

#[cfg(test)]
mod inst {
    use crate::daw::forge::{fx, own, patch, voice};
    use std::collections::{HashMap, HashSet};

    pub enum Inst {
        Synth(voice::Synth),
        Own(Box<dyn own::Own>),
    }

    impl Inst {
        pub fn new(id: &str, kv: &[(String, f32)], sr: u32) -> Self {
            if let Some(mut o) = own::make(id, sr) {
                o.set(&kv.iter().cloned().collect::<HashMap<_, _>>());
                o.set_bpm(140.0);
                return Inst::Own(o);
            }
            let kv = super::engine_kv(id, kv);
            let mut s = voice::Synth::new(patch::Patch::from_map(&patch::values(&kv)), sr);
            s.bpm = 140.0;
            Inst::Synth(s)
        }
        pub fn on(&mut self, key: u8, vel: u8) {
            match self {
                Inst::Synth(s) => s.note_on(key, vel),
                Inst::Own(o) => o.note_on(key, vel),
            }
        }
        pub fn off(&mut self, key: u8) {
            match self {
                Inst::Synth(s) => s.note_off(key),
                Inst::Own(o) => o.note_off(key),
            }
        }
        pub fn render(&mut self, l: &mut [f32], r: &mut [f32], chain: &mut fx::Chain, bpm: f32) {
            let mut direct = [0.0f32; 64];
            for (l, r) in l.chunks_mut(64).zip(r.chunks_mut(64)) {
                let d = &mut direct[..l.len()];
                d.fill(0.0);
                match self {
                    Inst::Synth(s) => {
                        s.render_split(l, r, d);
                        chain.set_mod(&s.fx_mod());
                    }
                    Inst::Own(o) => o.render(l, r),
                }
                chain.process_direct(l, r, d, bpm);
            }
        }
    }

    pub fn known(id: &str) -> HashSet<String> {
        let own = match (own::specs(id), id) {
            (Some(s), _) => s,
            (None, "razlom") => super::super::tartar::specs(),
            _ => patch::specs(),
        };
        own.iter()
            .chain(fx::specs().iter())
            .chain(fx::specs_bus2().iter())
            .map(|p| p.key.clone())
            .collect()
    }

    pub fn probe_for(id: &str, kv: &[(String, f32)]) -> u8 {
        if id == "orfey" {
            let idx = kv
                .iter()
                .find(|(k, _)| k == "or_inst")
                .map(|(_, v)| v.round().max(0.0) as usize)
                .unwrap_or(0);
            return crate::daw::forge::rompler::center_key(idx);
        }
        probe(id)
    }

    pub fn probe(id: &str) -> u8 {
        match id {
            "razlom" | "kislota" | "udar" => 36,
            _ => 60,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::daw::forge::fx;

    #[test]
    fn own_engines_have_no_twins() {
        use crate::daw::forge::own;
        let only = std::env::var("ELY_TWINS_ID").ok();
        let mut all = Vec::new();
        for id in ["pixel", "kislota", "nyx", "sylph", "ansambl"] {
            if only.as_deref().is_some_and(|o| o != id) {
                continue;
            }
            let specs: Vec<_> = own::specs(id)
                .unwrap()
                .iter()
                .chain(fx::specs().iter())
                .cloned()
                .collect();
            let list = of(id);
            assert!(list.len() >= 180, "{id}: пресетов {}", list.len());
            let val = |kv: &Kv, k: &str, def: f32| {
                kv.iter()
                    .rev()
                    .find(|(key, _)| key == k)
                    .map(|(_, v)| *v)
                    .unwrap_or(def)
            };
            let differ = |a: &Kv, b: &Kv| {
                specs
                    .iter()
                    .filter(|sp| sp.key != "fx_out")
                    .filter(|sp| {
                        let (x, y) = (val(a, &sp.key, sp.def), val(b, &sp.key, sp.def));
                        if !sp.menu.is_empty() {
                            x.round() != y.round()
                        } else if sp.log {
                            (x.max(1e-6) / y.max(1e-6)).log2().abs() > 0.5
                        } else {
                            (x - y).abs() > 0.15 * (sp.max - sp.min)
                        }
                    })
                    .count()
            };
            let cat = |n: &str| n.split(" · ").next().unwrap_or("").to_string();
            let mut twins = Vec::new();
            for (i, (a, ka)) in list.iter().enumerate() {
                for (b, kb) in list.iter().skip(i + 1) {
                    if cat(a) == cat(b) && differ(ka, kb) < 2 {
                        twins.push(format!("«{a}» и «{b}»"));
                    }
                }
            }
            if !twins.is_empty() {
                all.push(format!(
                    "{id}: близнецов {}:\n{}",
                    twins.len(),
                    twins.join("\n")
                ));
            }
        }
        assert!(all.is_empty(), "{}", all.join("\n"));
    }

    #[test]
    fn seiren_has_no_twins() {
        let list = of("sirin");
        assert!(list.len() >= 240, "пресетов {}", list.len());
        let keys = [
            "a_table",
            "a_warp",
            "b_on",
            "b_table",
            "f1_on",
            "f1_type",
            "l1_shape",
            "c_on",
            "c_mode",
            "a_uni",
            "fx_ch_on",
            "fx_dl_on",
            "fx_rv_on",
            "fx_cv_on",
            "fx_ph_on",
            "fx_dist_on",
            "fx_dim_on",
            "noise_on",
            "a_stack",
            "a_pos",
            "f1_cut",
            "e1_d",
            "e1_a",
            "m1_dst",
            "m2_dst",
            "f1_env",
            "mono",
            "sub_on",
            "b_semi",
            "c_src",
            "noise_type",
            "fx_cv_ir",
        ];
        let get = |kv: &Kv, k: &str| -> f32 {
            let v = kv
                .iter()
                .rev()
                .find(|(key, _)| key == k)
                .map(|(_, v)| *v)
                .unwrap_or(-1.0);
            match k {
                "a_pos" | "f1_env" => (v / 0.2).round(),
                "f1_cut" | "e1_d" | "e1_a" if v > 0.0 => v.log2().round(),
                _ => v,
            }
        };
        let cat = |n: &str| n.split(" · ").next().unwrap_or("").to_string();
        let mut twins = Vec::new();
        for (i, (a, ka)) in list.iter().enumerate() {
            for (b, kb) in list.iter().skip(i + 1) {
                if cat(a) == cat(b)
                    && keys
                        .iter()
                        .filter(|k| (get(ka, k) - get(kb, k)).abs() > 0.01)
                        .count()
                        < 2
                {
                    twins.push(format!("«{a}» и «{b}»"));
                }
            }
        }
        assert!(twins.is_empty(), "близнецы:\n{}", twins.join("\n"));
    }

    #[test]
    fn every_preset_plays_loud_enough_and_clean() {
        let mut bad = Vec::new();
        for id in IDS {
            for (name, kv) in of(id) {
                let known = inst::known(id);
                for (k, _) in &kv {
                    assert!(known.contains(k), "{name}: нет ручки {k}");
                }
                let mut s = inst::Inst::new(id, &kv, 48000);
                let mut chain = fx::Chain::new(48000);
                chain.set(&engine_kv(id, &kv));
                s.on(inst::probe_for(id, &kv), 110);
                let (mut l, mut r) = (vec![0.0f32; 512], vec![0.0f32; 512]);
                let mut peak = 0.0f32;
                let mut energy = 0.0f32;
                for _ in 0..(48000 * 2 / 512) {
                    l.fill(0.0);
                    r.fill(0.0);
                    s.render(&mut l, &mut r, &mut chain, 140.0);
                    for (&a, &b) in l.iter().zip(r.iter()) {
                        assert!(a.is_finite() && b.is_finite(), "{name}: не число");
                        peak = peak.max(a.abs()).max(b.abs());
                        energy += a * a + b * b;
                    }
                }
                if energy <= 1.0 {
                    bad.push(format!("{name}: тихо ({energy})"));
                }
                if peak >= 6.0 {
                    bad.push(format!("{name}: пик {peak}"));
                }
            }
        }
        assert!(bad.is_empty(), "{}", bad.join("\n"));
    }
}

#[cfg(test)]
mod demo {
    use super::*;
    use crate::daw::forge::fx;

    fn beat(eighth: f32) -> Vec<(f32, f32, u8)> {
        let mut ev = Vec::new();
        let at = |i: f32| i * eighth;
        for i in 0..16 {
            ev.push((
                at(i as f32),
                at(i as f32) + 0.01,
                if i == 15 { 46 } else { 42 },
            ));
        }
        for (i, k) in [
            (0.0, 36),
            (0.0, 49),
            (3.0, 36),
            (4.0, 38),
            (4.0, 39),
            (7.0, 37),
            (8.0, 36),
            (10.0, 56),
            (11.0, 36),
            (12.0, 38),
            (12.0, 39),
            (13.5, 45),
            (14.0, 41),
        ] {
            ev.push((at(i), at(i) + 0.01, k));
        }
        ev
    }

    fn play(
        id: &str,
        kv: &[(String, f32)],
        events: &[(f32, f32, u8)],
        secs: f32,
        out: &mut Vec<(f32, f32)>,
    ) {
        let sr = 48000;
        let mut s = inst::Inst::new(id, kv, sr);
        let mut chain = fx::Chain::new(sr);
        chain.set(&engine_kv(id, kv));
        let block = 256;
        let total = (secs * sr as f32) as usize;
        let (mut l, mut r) = (vec![0.0f32; block], vec![0.0f32; block]);
        let mut t = 0usize;
        while t < total {
            let now = t as f32 / sr as f32;
            let next = (t + block) as f32 / sr as f32;
            for &(on, off, key) in events {
                if on >= now && on < next {
                    s.on(key, 112);
                }
                if off >= now && off < next {
                    s.off(key);
                }
            }
            l.fill(0.0);
            r.fill(0.0);
            s.render(&mut l, &mut r, &mut chain, 140.0);
            out.extend(l.iter().zip(r.iter()).map(|(&a, &b)| (a, b)));
            t += block;
        }
        out.extend(std::iter::repeat_n((0.0, 0.0), sr as usize / 3));
    }

    #[test]
    #[ignore = "Calibrate DSP cost in release mode"]
    fn forge_cost() {
        use crate::daw::forge::{patch, voice};
        use std::time::Instant;
        let only = std::env::var("ELY_COST_ID").ok();
        let chord = std::env::var_os("ELY_COST_CHORD").is_some();
        for id in ["razlom", "sirin"] {
            if only.as_deref().is_some_and(|o| o != id) {
                continue;
            }
            let mut rows = Vec::new();
            for (name, kv) in of(id) {
                let ekv = engine_kv(id, &kv);
                let mut s = voice::Synth::new(patch::Patch::from_map(&patch::values(&ekv)), 48_000);
                s.bpm = 140.0;
                let mut chain = fx::Chain::new(48_000);
                chain.set(&ekv);
                let (mut tv, mut tc) = (0f64, 0f64);
                let (mut l, mut r, mut d) = ([0f32; 64], [0f32; 64], [0f32; 64]);
                let secs = 2.0;
                let blocks = (48_000.0 * secs / 64.0) as usize;
                let keys = if id == "razlom" {
                    [36u8, 36, 39, 43]
                } else {
                    [60, 64, 67, 71]
                };
                for b in 0..blocks {
                    if chord && b % 160 == 0 {
                        for k in [36u8, 43, 48] {
                            s.note_on(k + ((b / 160) % 2) as u8 * 2, 110);
                        }
                    } else if b % 160 == 0 {
                        let k = keys[(b / 160) % 4];
                        if id == "razlom" {
                            s.all_off();
                            s.note_on(k, 110);
                        } else {
                            s.note_on(k, 100);
                        }
                    }
                    l.fill(0.0);
                    r.fill(0.0);
                    d.fill(0.0);
                    let t = Instant::now();
                    s.render_split(&mut l, &mut r, &mut d);
                    tv += t.elapsed().as_secs_f64();
                    let t = Instant::now();
                    chain.set_mod(&s.fx_mod());
                    chain.process_direct(&mut l, &mut r, &d, 140.0);
                    tc += t.elapsed().as_secs_f64();
                }
                rows.push((name, tv * 1000.0 / secs, tc * 1000.0 / secs));
            }
            rows.sort_by(|a, b| (b.1 + b.2).total_cmp(&(a.1 + a.2)));
            let med = rows[rows.len() / 2].clone();
            eprintln!(
                "ЦЕНА {id}: медиана {} — голоса {:.0}, эффекты {:.0} мс/с",
                med.0, med.1, med.2
            );
            for (n, v, c) in rows.iter().take(12) {
                eprintln!("ЦЕНА\t{n}\tголоса {v:.0}\tэффекты {c:.0}");
            }
        }
    }

    #[test]
    #[ignore = "Manual preset loudness calibration"]
    fn forge_loudness() {
        let eighth = 60.0 / 140.0 / 2.0;
        let bass: Vec<(f32, f32, u8)> = [
            36, 36, 39, 36, 43, 41, 39, 34, 36, 36, 48, 36, 46, 43, 41, 39,
        ]
        .iter()
        .enumerate()
        .map(|(i, &k)| (i as f32 * eighth, i as f32 * eighth + eighth * 0.85, k))
        .collect();
        let chords: Vec<(f32, f32, u8)> = [
            [60u8, 64, 67, 71],
            [57, 60, 64, 67],
            [53, 57, 60, 64],
            [55, 59, 62, 65],
        ]
        .iter()
        .enumerate()
        .flat_map(|(i, c)| c.iter().map(move |&k| (i as f32, i as f32 + 0.9, k)))
        .collect();
        let drums = beat(eighth);
        let only: Option<Vec<String>> = std::env::var("ELY_LOUD_ID")
            .ok()
            .map(|v| v.split(',').map(str::to_string).collect());
        for id in IDS {
            if only.as_ref().is_some_and(|o| !o.iter().any(|x| x == id)) {
                continue;
            }
            for (name, mut kv) in of(id) {
                kv.retain(|(k, _)| k != "fx_out");
                let mut out = Vec::new();
                let (ev, secs) = match id {
                    "razlom" | "kislota" => (&bass, 16.0 * eighth + 0.4),
                    "udar" => (&drums, 16.0 * eighth + 1.0),
                    _ => (&chords, 4.6),
                };
                let moved: Vec<(f32, f32, u8)>;
                let ev = if id == "orfey" {
                    let shift = inst::probe_for(id, &kv) as i32 - 64;
                    moved = ev
                        .iter()
                        .map(|&(a, b, k)| (a, b, (k as i32 + shift).clamp(0, 127) as u8))
                        .collect();
                    &moved
                } else {
                    ev
                };
                play(id, &kv, ev, secs, &mut out);
                let e: f32 =
                    out.iter().map(|(a, b)| 0.5 * (a * a + b * b)).sum::<f32>() / out.len() as f32;
                eprintln!(
                    "ЗАМЕР\t(\"{id}/{name}\", {:.1}),",
                    10.0 * e.max(1e-12).log10()
                );
            }
        }
    }

    #[test]
    #[ignore = "Audition writes ELY_DEMO or /tmp/forge_demo.wav"]
    fn forge_demo() {
        let path = std::env::var("ELY_DEMO").unwrap_or_else(|_| "/tmp/forge_demo.wav".into());
        let eighth = 60.0 / 140.0 / 2.0;
        let bass: Vec<(f32, f32, u8)> = [
            36, 36, 39, 36, 43, 41, 39, 34, 36, 36, 48, 36, 46, 43, 41, 39,
        ]
        .iter()
        .enumerate()
        .map(|(i, &k)| (i as f32 * eighth, i as f32 * eighth + eighth * 0.85, k))
        .collect();
        let chords: Vec<(f32, f32, u8)> = [
            [60u8, 64, 67, 71],
            [57, 60, 64, 67],
            [53, 57, 60, 64],
            [55, 59, 62, 65],
        ]
        .iter()
        .enumerate()
        .flat_map(|(i, c)| {
            c.iter()
                .map(move |&k| (i as f32 * 1.0, i as f32 * 1.0 + 0.9, k))
        })
        .collect();
        let drums = beat(eighth);
        let heavy: Vec<(f32, f32, u8)> = [
            41, 41, 44, 41, 48, 46, 44, 39, 41, 41, 53, 41, 51, 48, 46, 44,
        ]
        .iter()
        .enumerate()
        .map(|(i, &k)| (i as f32 * eighth, i as f32 * eighth + eighth * 0.85, k))
        .collect();
        let mut out = Vec::new();
        let only = std::env::var("ELY_DEMO_ID").unwrap_or_default();
        let dir = std::env::var("ELY_DEMO_DIR").ok();
        let write = |path: &str, data: &[(f32, f32)]| {
            let peak = data
                .iter()
                .fold(0.0f32, |m, (a, b)| m.max(a.abs()).max(b.abs()))
                .max(1e-6);
            let k = if peak > 0.98 { 0.98 / peak } else { 1.0 };
            let spec = hound::WavSpec {
                channels: 2,
                sample_rate: 48000,
                bits_per_sample: 16,
                sample_format: hound::SampleFormat::Int,
            };
            let mut w = hound::WavWriter::create(path, spec).unwrap();
            for (a, b) in data {
                w.write_sample((a * k * 32767.0) as i16).unwrap();
                w.write_sample((b * k * 32767.0) as i16).unwrap();
            }
            w.finalize().unwrap();
            peak
        };
        for id in IDS {
            if !only.is_empty() && only != id {
                continue;
            }
            for (n, (name, kv)) in of(id).into_iter().enumerate() {
                eprintln!("демо: {name}");
                let (ev, secs) = match id {
                    "razlom" => (&heavy, 16.0 * eighth + 0.4),
                    "kislota" => (&bass, 16.0 * eighth + 0.4),
                    "udar" => (&drums, 16.0 * eighth + 1.0),
                    _ => (&chords, 4.6),
                };
                let mut one = Vec::new();
                play(id, &kv, ev, secs, &mut one);
                if let Some(d) = &dir {
                    let safe: String = name
                        .chars()
                        .map(|c| if c.is_alphanumeric() { c } else { '_' })
                        .collect();
                    write(&format!("{d}/{id}_{n:02}_{safe}.wav"), &one);
                }
                out.extend(one);
            }
        }
        let peak = write(&path, &out);
        eprintln!("демо записано: {path}, пик {peak:.2}");
    }
}

#[test]
fn modern_bank_contract() {
    for id in IDS {
        let patches = of(id);
        let mut seen = std::collections::HashSet::new();
        let specs = match id {
            "razlom" => super::tartar::specs(),
            "sirin" => super::patch::specs(),
            _ => super::own::specs(id).unwrap(),
        };
        let fx = super::fx::specs();
        let fx2 = super::fx::specs_bus2();
        let bounds: std::collections::HashMap<_, _> = specs
            .iter()
            .chain(fx.iter())
            .chain(fx2.iter())
            .map(|p| (p.key.as_str(), p.min..=p.max))
            .collect();

        for (name, params) in &patches {
            assert!(seen.insert(name), "{id} · {name}");
            let mut keys = std::collections::HashSet::new();
            for (k, v) in params {
                assert!(
                    keys.insert(k) && bounds[k.as_str()].contains(v),
                    "{id} {name} {k}"
                );
            }
            if id == "razlom" {
                let synth: HashMap<_, _> = engine_kv(id, params).into_iter().collect();
                assert!(synth["impact_core"] >= 1.0);
            }
        }
    }
}

#[test]
fn flux_contract() {
    for (id, control, count) in [
        ("sirin", "c_cross", 250),
        ("razlom", "tt_travel", 192),
        ("sylph", "au_bloom", 184),
        ("nyx", "nx_strike", 184),
        ("pixel", "ir_edge", 184),
        ("kislota", "ox_bark", 184),
        ("ansambl", "ly_bridge", 184),
        ("udar", "dr_skin", 13),
        ("orfey", "or_focus", 0),
    ] {
        let bank = of(id);
        assert!(bank.len() >= count, "{id}");
        let mut seen = std::collections::HashSet::new();
        for (name, kv) in bank {
            assert!(
                kv.iter().any(|(k, v)| k == control && *v > 0.0),
                "{id} {name}: {control}"
            );
            let mut dry: Vec<_> = kv
                .iter()
                .filter(|(k, _)| !k.starts_with("fx_"))
                .map(|(k, v)| (k.as_str(), v.to_bits()))
                .collect();
            dry.sort_unstable();
            assert!(seen.insert(format!("{dry:?}")), "{id} {name}");
        }
    }
}

#[test]
fn flux_articulation() {
    let synth = |mode: f32, blend: f32| {
        let params = vec![
            ("tt_core".to_string(), mode),
            ("tt_impact".to_string(), 0.8),
            ("tt_blend".to_string(), blend),
        ];
        let mut s = inst::Inst::new("razlom", &params, 48000);
        let mut c = super::fx::Chain::new(48000);
        c.set(&engine_kv("razlom", &params));
        s.on(35, 115);
        let mut result = Vec::new();
        for _ in 0..64 {
            let (mut l, mut r) = ([0.; 256], [0.; 256]);
            s.render(&mut l, &mut r, &mut c, 150.);
            result.extend(l);
        }
        result
    };
    let dry = synth(0., 1.);
    assert_eq!(dry, synth(1., 0.));
    let mut previous = vec![dry];
    for mode in 1..=8 {
        let wet = synth(mode as f32, 1.);
        assert!(wet.iter().all(|v| v.is_finite()));
        for other in &previous {
            assert!(
                wet.iter()
                    .zip(other)
                    .map(|(a, b)| (a - b).abs())
                    .sum::<f32>()
                    > 8.,
                "core {mode}"
            );
        }
        previous.push(wet);
    }
}

#[test]
fn flux_catalog() {
    for (id, min) in [
        ("razlom", 300),
        ("sirin", 320),
        ("nyx", 200),
        ("sylph", 200),
        ("ansambl", 200),
        ("kislota", 200),
        ("udar", 40),
    ] {
        let bank = of(id);
        assert!(bank.len() >= min, "{id} {}", bank.len());
        assert!(
            bank.iter()
                .all(|(n, _)| !n.starts_with("Pulse ·") && !n.starts_with("Prism ·"))
        );
    }
    assert_eq!(of("pixel").len(), 184);
    assert_eq!(of("pixel")[0].0, "Лиды · Герой уровня");
}
