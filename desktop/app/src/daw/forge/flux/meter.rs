use super::{IDS, engine_kv, inst, of};
use crate::daw::{forge::fx, mastering::LiveLoud, voice::Rack};

#[test]
#[ignore = "Entire factory bank at 48 kHz"]
fn flux_meter() {
    let only = std::env::var("FLUX_ID").ok();
    for id in IDS {
        if only.as_deref().is_some_and(|filter| id != filter) {
            continue;
        }
        for (name, mut kv) in of(id) {
            if std::env::var("FLUX_FILTER").is_ok_and(|s| !name.contains(&s)) {
                continue;
            }
            let raw = std::env::var_os("FLUX_RAW").is_some();
            if raw {
                kv.retain(|(k, _)| {
                    !matches!(
                        k.as_str(),
                        "fx_out" | "fx_clip_on" | "fx_clip_ceil" | "fx_bus" | "fx_clip_drive"
                    )
                });
            }
            let mut synth = inst::Inst::new(id, &kv, 48000);
            let mut chain = fx::Chain::new(48000);
            chain.set(&engine_kv(id, &kv));
            let root = inst::probe_for(id, &kv);
            let keys = match id {
                "udar" => vec![36, 38, 39, 42],
                "razlom" | "kislota" | "orfey" => vec![root],
                _ if name.starts_with("Бас")
                    || kv.iter().any(|(k, v)| k.ends_with("mono") && *v > 0.5) =>
                {
                    vec![36]
                }
                _ => vec![root, root + 3, root + 7, root + 10],
            };
            let (mut peak, mut sum, mut side) = (0.0_f32, 0.0_f64, 0.0_f64);
            let mut hash = 0u64;
            for i in 0..375 {
                if i == 0 || i == 200 {
                    for &k in &keys {
                        synth.on(k, if i == 0 { 101 } else { 120 });
                    }
                }
                if i == 170 || i == 300 {
                    for &k in &keys {
                        synth.off(k);
                    }
                }
                let (mut l, mut r) = ([0.; 256], [0.; 256]);
                synth.render(&mut l, &mut r, &mut chain, 140.);
                for (&a, b) in l.iter().zip(r) {
                    assert!(a.is_finite() && b.is_finite(), "{id} {name}");
                    sum += (a * a + b * b) as f64;
                    side += ((a - b) * (a - b)) as f64;
                    peak = peak.max(a.abs()).max(b.abs());
                    hash = hash.rotate_left(5) ^ u64::from(a.to_bits());
                }
            }
            println!(
                "FLUX\t{id}/{name}\t{peak:.7}\t{:.3}\t{:.4}\t{hash}",
                10. * (sum / 192000.).log10(),
                side / (2. * sum)
            );
            if !raw {
                assert!(peak > 0.0001 && peak < 1.0, "{id} {name} peak {peak}");
            }
        }
    }
}

#[test]
fn held_sirin_neighbors_keep_audible_level() {
    let bank = of("sirin");
    let get = |name: &str| &bank.iter().find(|(n, _)| n == name).unwrap().1;
    let ripple = get("Future Chord · Ripple");
    let velvet = get("Trance Gate · Velvet");
    let mut rack = Rack::new("sirin", 48000, ripple).unwrap();
    let mut meter = LiveLoud::new(48000);
    rack.note_on(60, 110);
    let levels = [ripple, velvet, ripple].map(|kv| {
        rack.set_params(kv);
        for _ in 0..300 {
            let (mut l, mut r) = ([0.; 480], [0.; 480]);
            rack.render(&mut l, &mut r);
            meter.feed(&l, &r);
        }
        meter.short_term()
    });
    eprintln!("Ripple → Velvet → Ripple: {levels:?} LUFS");
    assert!(
        levels.iter().all(|v| (-28.0..-14.0).contains(v)),
        "{levels:?} LUFS"
    );
    assert!(
        levels.windows(2).all(|v| (v[0] - v[1]).abs() < 4.),
        "{levels:?} LUFS"
    );
}

#[test]
#[ignore = "Factory gain check on a single key in Rack"]
fn factory_key_loudness() {
    let only = std::env::var("FLUX_ID").ok();
    let mut bad = Vec::new();
    for id in ["sirin", "razlom", "ansambl", "nyx", "sylph", "kislota"] {
        if only.as_deref().is_some_and(|filter| id != filter) {
            continue;
        }
        for (name, kv) in of(id) {
            let mut rack = Rack::new(id, 48000, &kv).unwrap();
            let mut meter = LiveLoud::new(48000);
            rack.note_on(inst::probe(id), 110);
            let mut attack = 0.;
            for block in 1..=120 {
                let (mut l, mut r) = ([0.; 480], [0.; 480]);
                rack.render(&mut l, &mut r);
                meter.feed(&l, &r);
                if block == 40 {
                    attack = meter.momentary();
                }
            }
            let held = meter.short_term();
            let peak = meter.program_peak;
            println!("KEY\t{id}/{name}\t{attack:.2}\t{held:.2}\t{peak:.5}");
            if !attack.is_finite()
                || !held.is_finite()
                || !(-28.0..-9.0).contains(&held.max(attack - 1.25))
                || !(0.0..1.0).contains(&peak)
            {
                bad.push(format!(
                    "{id}/{name}: {attack:.2}, {held:.2} LUFS, пик {peak:.5}"
                ));
            }
        }
    }
    assert!(bad.is_empty(), "{}", bad.join("\n"));
}
