use std::collections::HashMap;
use std::sync::OnceLock;

pub(super) fn level(id: &str, name: &str) -> Option<f32> {
    static TRIM: OnceLock<HashMap<&str, f32>> = OnceLock::new();
    TRIM.get_or_init(|| {
        include_str!("trim.tsv")
            .lines()
            .map(|line| {
                let (key, db) = line.split_once('\t').expect("имя пресета и уровень");
                (key, db.parse().expect("уровень в дБ"))
            })
            .collect()
    })
    .get(format!("{id}/{name}").as_str())
    .copied()
}

#[test]
fn trims_are_unique_and_bounded() {
    let mut seen = std::collections::HashSet::new();
    for line in include_str!("trim.tsv").lines() {
        let (key, db) = line.split_once('\t').unwrap();
        assert!(
            seen.insert(key) && (-24.0..=24.0).contains(&db.parse::<f32>().unwrap()),
            "{key}"
        );
    }
}

#[test]
#[ignore = "Repeated chords across the factory bank at 48 kHz"]
fn factory_chord_headroom() {
    use super::{IDS, engine_kv, inst, of};
    use crate::daw::forge::fx;

    for id in IDS {
        for (name, kv) in of(id) {
            let mut synth = inst::Inst::new(id, &kv, 48000);
            let mut chain = fx::Chain::new(48000);
            chain.set(&engine_kv(id, &kv));
            let key = inst::probe_for(id, &kv);
            let notes = match id {
                "udar" => vec![36, 38, 39, 42],
                "kislota" | "razlom" => vec![36],
                "orfey" => vec![key],
                _ => vec![key, key + 3, key + 7, key + 10],
            };
            let mut peak = 0.0_f32;
            for i in 0..750 {
                if i % 188 == 0 {
                    for &pitch in &notes {
                        synth.on(pitch, 100);
                    }
                }
                if i % 188 == 164 {
                    for &pitch in &notes {
                        synth.off(pitch);
                    }
                }
                let (mut l, mut r) = ([0.0; 128], [0.0; 128]);
                synth.render(&mut l, &mut r, &mut chain, 120.0);
                for sample in l.iter().chain(&r) {
                    assert!(sample.is_finite(), "{id} {name}");
                    peak = peak.max(sample.abs());
                }
            }
            assert!((0.0001..1.0).contains(&peak), "{id} {name} peak {peak}");
        }
    }
}
