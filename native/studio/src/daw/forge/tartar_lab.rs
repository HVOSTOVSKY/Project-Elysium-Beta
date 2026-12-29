//! Tartar lab — DAW.
use super::*;
use crate::daw::forge::{fft::fft, fx, patch, voice};

pub struct Prof {
    pub bands: [f32; 7],
    pub cen: f32,
    pub mv: f32,
    pub flat: f32,
    pub harm: f32,
    pub side: f32,
}

pub const TARGET: Prof = Prof {
    bands: [-3.5, -9.55, -10.55, -7.1, -10.5, -12.85, -18.05],
    cen: 2744.0,
    mv: 1.5,
    flat: 0.36,
    harm: 113.0,
    side: -2.85,
};

pub const CLEAN: Prof = Prof {
    bands: [-1.4, -12.0, -12.2, -13.5, -14.0, -17.2, -18.9],
    cen: 2237.0,
    mv: 2.19,
    flat: 0.30,
    harm: 100.0,
    side: -11.7,
};

pub fn render_held(kv: &Kv) -> (Vec<f32>, Vec<f32>) {
    let ev: Vec<(f32, f32, u8)> = [38u8, 41, 43]
        .iter()
        .enumerate()
        .map(|(i, &k)| (i as f32 * 1.8, i as f32 * 1.8 + 1.6, k))
        .collect();
    play(kv, &ev, 5.4)
}

pub fn render(kv: &Kv) -> (Vec<f32>, Vec<f32>) {
    let eighth = 60.0 / 140.0 / 2.0;
    let notes = [
        41u8, 41, 44, 41, 48, 46, 44, 39, 41, 41, 53, 41, 51, 48, 46, 44,
    ];
    let ev: Vec<(f32, f32, u8)> = notes
        .iter()
        .enumerate()
        .map(|(i, &k)| (i as f32 * eighth, i as f32 * eighth + eighth * 0.85, k))
        .collect();
    play(kv, &ev, 16.0 * eighth)
}

fn play(kv: &Kv, ev: &[(f32, f32, u8)], secs: f32) -> (Vec<f32>, Vec<f32>) {
    let sr = 48000usize;
    let ekv = derive(&kv.iter().cloned().collect());
    let mut syn = voice::Synth::new(patch::Patch::from_map(&patch::values(&ekv)), sr as u32);
    syn.bpm = 140.0;
    let mut chain = fx::Chain::new(sr as u32);
    chain.set(&ekv);
    let total = (secs * sr as f32) as usize;
    let (mut l, mut r) = (vec![0.0f32; total], vec![0.0f32; total]);
    let mut d = [0.0f32; 64];
    let mut t = 0;
    while t < total {
        let n = 64.min(total - t);
        let (now, next) = (t as f32 / sr as f32, (t + n) as f32 / sr as f32);
        for &(on, off, k) in ev {
            if on >= now && on < next {
                syn.note_on(k, 112);
            }
            if off >= now && off < next {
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
    (l, r)
}

fn median(mut v: Vec<f32>) -> f32 {
    if v.is_empty() {
        return 0.0;
    }
    v.sort_by(|a, b| a.total_cmp(b));
    v[v.len() / 2]
}

pub fn profile(l: &[f32], r: &[f32]) -> Prof {
    let sr = 48000.0f32;
    let n = 4096;
    let hop = 1024;
    let bin = sr / n as f32;
    let mut frames: Vec<(Vec<f32>, Vec<f32>)> = Vec::new();
    let mut s = 0;
    while s + n <= l.len() {
        let one = |sgn: f32| -> Vec<f32> {
            let mut re: Vec<f64> = (0..n)
                .map(|i| {
                    let w = 0.5 - 0.5 * (std::f32::consts::TAU * i as f32 / n as f32).cos();
                    (0.5 * (l[s + i] + sgn * r[s + i]) * w) as f64
                })
                .collect();
            let mut im = vec![0.0f64; n];
            fft(&mut re, &mut im, false);
            (0..n / 2)
                .map(|k| (re[k] * re[k] + im[k] * im[k]) as f32)
                .collect()
        };
        frames.push((one(1.0), one(-1.0)));
        s += hop;
    }
    let energy: Vec<f32> = frames
        .iter()
        .map(|(m, sd)| m.iter().sum::<f32>() + sd.iter().sum::<f32>())
        .collect();
    let emax = energy.iter().cloned().fold(0.0f32, f32::max);
    let live: Vec<bool> = energy.iter().map(|e| *e > emax * 1e-4).collect();
    let k_of = |hz: f32| ((hz / bin) as usize).min(n / 2);
    let edges = [0.0f32, 90.0, 250.0, 800.0, 2500.0, 6000.0, 12000.0, 24000.0];
    let mut spec = vec![0.0f64; n / 2];
    for ((m, sd), ok) in frames.iter().zip(&live) {
        if *ok {
            for k in 0..n / 2 {
                spec[k] += (m[k] + sd[k]) as f64;
            }
        }
    }
    let all: f64 = spec.iter().sum::<f64>().max(1e-30);
    let mut bands = [0.0f32; 7];
    for b in 0..7 {
        let e: f64 = spec[k_of(edges[b])..k_of(edges[b + 1])].iter().sum();
        bands[b] = (10.0 * (e / all).max(1e-12).log10()) as f32;
    }
    let (c0, c1) = (k_of(200.0), k_of(16000.0));
    let cen: Vec<f32> = frames
        .iter()
        .map(|(m, sd)| {
            let (mut w, mut e) = (0.0f32, 0.0f32);
            for k in c0..c1 {
                let p = m[k] + sd[k];
                w += p * k as f32 * bin;
                e += p;
            }
            w / e.max(1e-20)
        })
        .collect();
    let cen_live: Vec<f32> = cen
        .iter()
        .zip(&live)
        .filter(|(_, ok)| **ok)
        .map(|(c, _)| *c)
        .collect();
    let med = median(cen_live.iter().map(|c| c.max(50.0).log2()).collect());
    let (mut state, mut flips) = (0i32, 0u32);
    for (c, ok) in cen.iter().zip(&live) {
        if !*ok {
            continue;
        }
        let v = c.max(50.0).log2();
        if v > med + 0.25 && state <= 0 {
            flips += 1;
            state = 1;
        } else if v < med - 0.25 && state >= 0 {
            flips += 1;
            state = -1;
        }
    }
    let mv = flips as f32 / 2.0 / (l.len() as f32 / sr);
    let (f0, f1) = (k_of(300.0), k_of(5000.0));
    let (h0, h1) = (k_of(200.0), k_of(5000.0));
    let mut flats = Vec::new();
    let mut harms = Vec::new();
    let (mut sm, mut ss) = (0.0f64, 0.0f64);
    let (m0, m1) = (k_of(800.0), k_of(6000.0));
    for ((m, sd), ok) in frames.iter().zip(&live) {
        if !*ok {
            continue;
        }
        let p: Vec<f32> = (f0..f1).map(|k| m[k] + sd[k] + 1e-20).collect();
        let geo = (p.iter().map(|x| (*x as f64).ln()).sum::<f64>() / p.len() as f64).exp();
        let ari = p.iter().map(|x| *x as f64).sum::<f64>() / p.len() as f64;
        flats.push((geo / ari) as f32);
        let db: Vec<f32> = (h0..h1)
            .map(|k| 10.0 * (m[k] + sd[k] + 1e-20).log10())
            .collect();
        let top = db.iter().cloned().fold(f32::MIN, f32::max);
        harms.push(
            (1..db.len() - 1)
                .filter(|&i| db[i] > db[i - 1] && db[i] > db[i + 1] && db[i] > top - 30.0)
                .count() as f32,
        );
        for k in m0..m1 {
            sm += m[k] as f64;
            ss += sd[k] as f64;
        }
    }
    Prof {
        bands,
        cen: median(cen_live),
        mv,
        flat: median(flats),
        harm: median(harms),
        side: (10.0 * (ss / sm.max(1e-30)).max(1e-12).log10()) as f32,
    }
}

pub fn distance(p: &Prof, t: &Prof) -> f32 {
    let bands: f32 = (2..7).map(|i| (p.bands[i] - t.bands[i]).abs()).sum::<f32>() / 5.0;
    bands
        + 6.0 * (p.cen.max(1.0) / t.cen).log2().abs()
        + 20.0 * (p.flat - t.flat).abs()
        + (p.harm - t.harm).abs() / 10.0
        + (p.side - t.side).abs() / 3.0
        + 2.0 * (p.mv - t.mv).abs()
        + 0.5 * (p.bands[0] - t.bands[0]).abs()
}

const KNOBS: [(&str, f32, f32, f32); 21] = [
    ("tt_shift", 0.0, 1.0, 0.2),
    ("tt_phase", 0.0, 1.0, 0.2),
    ("tt_peak", 0.0, 1.0, 0.2),
    ("tt_p_shift", 0.0, 1.0, 0.2),
    ("tt_p_phase", 0.0, 1.0, 0.2),
    ("tt_p_peak", 0.0, 1.0, 0.2),
    ("tt_pos", 0.0, 1.0, 0.15),
    ("tt_fm", 0.0, 1.0, 0.15),
    ("tt_mouth", 0.0, 1.0, 0.12),
    ("tt_mouth_res", 0.0, 1.0, 0.15),
    ("tt_heat", 0.0, 1.0, 0.2),
    ("tt_rage", 0.0, 1.0, 0.12),
    ("tt_ott", 0.0, 1.0, 0.15),
    ("tt_uni", 1.0, 7.0, 1.0),
    ("tt_width", 0.0, 1.0, 0.2),
    ("tt_wide", 0.0, 1.0, 0.2),
    ("tt_char_amt", 0.0, 1.0, 0.15),
    ("tt_bite", 0.0, 0.6, 0.15),
    ("tt_p_pos", 0.0, 1.0, 0.15),
    ("tt_p_fm", 0.0, 1.0, 0.15),
    ("tt_p_mouth", 0.0, 1.0, 0.15),
];

fn get(kv: &Kv, k: &str) -> f32 {
    let spec = specs();
    kv.iter()
        .rev()
        .find(|(key, _)| key == k)
        .map(|(_, v)| *v)
        .unwrap_or_else(|| {
            spec.iter()
                .find(|p| p.key == k)
                .map(|p| p.def)
                .unwrap_or(0.0)
        })
}

fn set(kv: &mut Kv, k: &str, v: f32) {
    kv.retain(|(key, _)| key != k);
    kv.push((k.to_string(), v));
}

pub fn score(kv: &Kv) -> f32 {
    let (l, r) = render(kv);
    let a = distance(&profile(&l, &r), &TARGET);
    let (l, r) = render_held(kv);
    let b = distance(&profile(&l, &r), &CLEAN);
    0.5 * (a + b)
}

pub fn tune(kv: &Kv) -> (Kv, f32, f32) {
    let mut best = kv.clone();
    let start = score(&best);
    let mut cur = start;
    let mut mult = 1.0;
    for _ in 0..3 {
        for (k, lo, hi, step) in KNOBS {
            if k == "tt_char_amt" && get(&best, "tt_char") < 0.5 {
                continue;
            }
            for dir in [1.0f32, -1.0] {
                let v = get(&best, k);
                let mut nv = (v + dir * step * mult).clamp(lo, hi);
                if k == "tt_uni" {
                    nv = nv.round();
                }
                if (nv - v).abs() < 1e-4 {
                    continue;
                }
                let mut trial = best.clone();
                set(&mut trial, k, nv);
                let sc = score(&trial);
                if sc < cur - 0.05 {
                    cur = sc;
                    best = trial;
                    break;
                }
            }
        }
        mult *= 0.5;
    }
    (best, start, cur)
}

#[test]
#[ignore = "Long Tartar calibration producing TUNED_* output"]
fn tartar_tune() {
    let skip = ["808", "Саб", "Фил"];
    let only = std::env::var("ELY_TUNE").unwrap_or_default();
    let list: Vec<(String, Kv)> = presets()
        .into_iter()
        .filter(|(n, _)| {
            !skip.iter().any(|s| n.starts_with(s)) && (only.is_empty() || n.contains(&only))
        })
        .collect();
    let threads = std::thread::available_parallelism()
        .map(|n| n.get())
        .unwrap_or(4)
        .min(8);
    let out = std::sync::Mutex::new(Vec::new());
    std::thread::scope(|sc| {
        for chunk in list.chunks(list.len().div_ceil(threads).max(1)) {
            let out = &out;
            sc.spawn(move || {
                for (name, kv) in chunk {
                    let (best, a, b) = tune(kv);

                    let base = recipes()
                        .into_iter()
                        .find(|(n, _)| n == name)
                        .map(|(_, r)| r)
                        .unwrap_or_default();
                    let changed: Vec<String> = KNOBS
                        .iter()
                        .filter_map(|(k, ..)| {
                            let (o, n) = (get(&base, k), get(&best, k));
                            ((o - n).abs() > 1e-4).then(|| format!("(\"{k}\", {n:.3})"))
                        })
                        .collect();
                    eprintln!("ПОДГОНКА\t{name}\t{a:.1} → {b:.1}");
                    out.lock()
                        .unwrap()
                        .push(format!("    (\"{name}\", &[{}]),", changed.join(", ")));
                }
            });
        }
    });
    let mut lines = out.into_inner().unwrap();
    lines.sort();
    eprintln!("TUNED_BEGIN");
    for l in lines {
        eprintln!("{l}");
    }
    eprintln!("TUNED_END");
}

#[test]
#[ignore = "Manual Tartar preset analysis"]
fn tartar_report() {
    for (name, kv) in presets() {
        let (l, r) = render(&kv);
        let p = profile(&l, &r);
        eprintln!(
            "ОТЧЁТ\t{name}\tоценка {:.1}\tдалеко {:.1}\tярк {:.0}\tплоск {:.2}\tгарм {:.0}\tбока {:.1}\tдв/с {:.2}\tполосы {:?}",
            score(&kv),
            distance(&p, &TARGET),
            p.cen,
            p.flat,
            p.harm,
            p.side,
            p.mv,
            p.bands.map(|b| (b * 10.0).round() / 10.0)
        );
    }
}
