
use serde_json::json;

use super::limiter::tests::run;

#[test]
fn send_reverb_and_delay_can_be_fully_wet() {
    for (kind, p) in [
        ("reverb", json!({"size": 0.6, "damp": 0.3, "dry": 0.0})),
        (
            "delay",
            json!({"time": 0.5, "feedback": 0.3, "pingpong": 0.0, "dry": 0.0}),
        ),
    ] {
        let mut l = vec![0.0f32; 24_000]; // Half a beat of echo at 120 BPM is 12,000 samples.
        l[100] = 1.0;
        let mut r = l.clone();
        run(kind, p, &mut l, &mut r);
        assert!(
            l[100].abs() < 1e-3,
            "{kind}: сухой щелчок прошёл ({})",
            l[100]
        );
        let tail = l[200..].iter().fold(0.0f32, |m, v| m.max(v.abs()));
        assert!(tail > 1e-3, "{kind}: хвоста нет");
    }
}

#[test]
fn reverb_predelay_holds_the_tail_back() {
    let mut l = vec![0.0f32; 24_000];
    l[0] = 1.0;
    let mut r = l.clone();
    run(
        "reverb",
        json!({"size": 0.6, "dry": 0.0, "pre": 60.0}),
        &mut l,
        &mut r,
    );
    let early = l[..2_600].iter().fold(0.0f32, |m, v| m.max(v.abs()));
    assert!(early < 1e-4, "хвост раньше 54 мс: {early}");
}

#[test]
fn delay_repeats_lose_the_top_with_a_high_cut() {
    let src: Vec<f32> = (0..24_000)
        .map(|i| {
            if i < 4_800 {
                ((i as f32) * 9_000.0 / 48_000.0 * std::f32::consts::TAU).sin() * 0.5
            } else {
                0.0
            }
        })
        .collect();
    let echo = |hi: f32| {
        let (mut l, mut r) = (src.clone(), src.clone());
        run(
            "delay",
            json!({"time": 0.5, "feedback": 0.0, "pingpong": 0.0, "dry": 0.0, "hi_cut": hi}),
            &mut l,
            &mut r,
        );
        (l[12_000..16_800].iter().map(|v| v * v).sum::<f32>() / 4_800.0).sqrt()
    };
    let (open, cut) = (echo(20_000.0), echo(2_000.0));
    assert!(cut < open * 0.4, "срез не работает: {open} → {cut}");
}

#[test]
fn ping_pong_bounces_a_mono_source() {
    let n = 48_000;
    let mut l = vec![0.0f32; n];
    l[0] = 1.0;
    let mut r = l.clone();
    run(
        "delay",
        json!({"time": 0.5, "feedback": 0.6, "pingpong": 1.0, "dry": 0.0}),
        &mut l,
        &mut r,
    );
    let at = |x: &[f32], k: usize| {
        x[k * 12_000..k * 12_000 + 200]
            .iter()
            .fold(0.0f32, |m, v| m.max(v.abs()))
    };
    assert!(
        at(&l, 1) > 0.3 && at(&r, 1) < 0.05,
        "первое эхо: L {} R {}",
        at(&l, 1),
        at(&r, 1)
    );
    assert!(
        at(&r, 2) > 0.1 && at(&l, 2) < 0.05,
        "второе эхо: L {} R {}",
        at(&l, 2),
        at(&r, 2)
    );
}

pub fn spectrum(x: &[f32], step: f32, top: f32) -> Vec<(f32, f32)> {
    let n = x.len();
    let w: Vec<f32> = (0..n)
        .map(|i| 0.5 - 0.5 * (std::f32::consts::TAU * i as f32 / n as f32).cos())
        .collect();
    let mut out = Vec::new();
    let mut f = step;
    while f < top {
        let (mut re, mut im) = (0.0f64, 0.0f64);
        let k = std::f64::consts::TAU * f64::from(f) / 48_000.0;
        for (i, v) in x.iter().enumerate() {
            let a = f64::from(v * w[i]);
            re += a * (k * i as f64).cos();
            im += a * (k * i as f64).sin();
        }
        out.push((f, ((re * re + im * im).sqrt() * 4.0 / n as f64) as f32));
        f += step;
    }
    out
}

fn saw(hz: f32, n: usize) -> Vec<f32> {
    (0..n)
        .map(|i| {
            let t = i as f32 / 48_000.0;
            (1..=40)
                .filter(|k| *k as f32 * hz < 12_000.0)
                .map(|k| (std::f32::consts::TAU * hz * k as f32 * t).sin() / k as f32)
                .sum::<f32>()
                * 0.3
        })
        .collect()
}

#[test]
fn frequency_shift_moves_saw_harmonics() {
    let (mut l, mut r) = (saw(220.0, 48_000), saw(220.0, 48_000));
    run(
        "forge_fs",
        json!({"fs_shift": 100.0, "fs_fb": 0.0, "fs_mix": 1.0}),
        &mut l,
        &mut r,
    );
    let sp = spectrum(&l[24_000..28_800], 10.0, 6_000.0);
    let top = sp.iter().max_by(|a, b| a.1.total_cmp(&b.1)).unwrap();
    assert_eq!(top.0, 320.0, "основная гармоника 220 + 100: {top:?}");
    let second = sp
        .iter()
        .filter(|(f, _)| (*f - 540.0).abs() < 1.0)
        .map(|x| x.1)
        .fold(0.0f32, f32::max);
    assert!(
        second > 0.1,
        "вторая гармоника 440 + 100 слишком тихая: {second}"
    );
}

#[test]
fn frequency_shift_tracks_sines_across_the_spectrum() {
    for hz in [60.0f32, 220.0, 1000.0, 5000.0, 12000.0] {
        let mut l: Vec<f32> = (0..48_000)
            .map(|i| 0.5 * (std::f32::consts::TAU * hz * i as f32 / 48_000.0).sin())
            .collect();
        let mut r = l.clone();
        run(
            "forge_fs",
            json!({"fs_shift": 200.0, "fs_fb": 0.0, "fs_mix": 1.0}),
            &mut l,
            &mut r,
        );
        let sp = spectrum(&l[24_000..33_600], 5.0, 16_000.0);
        let top = sp.iter().max_by(|a, b| a.1.total_cmp(&b.1)).unwrap();
        assert!(
            (top.0 - (hz + 200.0)).abs() <= 5.0 && top.1 > 0.45,
            "{hz} Гц + 200: сильнейший пик {top:?}"
        );
        let original = sp
            .iter()
            .filter(|(f, _)| (*f - hz).abs() < 1.0)
            .map(|x| x.1)
            .fold(0.0f32, f32::max);
        assert!(
            original < 0.02,
            "{hz} Гц: исходная частота не подавлена: {original}"
        );
    }
}


fn rms(x: &[f32]) -> f32 {
    (x.iter().map(|v| v * v).sum::<f32>() / x.len().max(1) as f32).sqrt()
}

fn tone(hz: f32, amp: f32, n: usize) -> Vec<f32> {
    (0..n)
        .map(|i| amp * (std::f32::consts::TAU * hz * i as f32 / 48_000.0).sin())
        .collect()
}

fn comp_gr(p: serde_json::Value, src: &[f32]) -> f32 {
    let (mut l, mut r) = (src.to_vec(), src.to_vec());
    run("comp", p, &mut l, &mut r);
    let h = src.len() / 2;
    20.0 * (rms(&src[h..]) / rms(&l[h..]).max(1e-9)).log10()
}

#[test]
fn the_soft_knee_starts_before_the_threshold() {
    let src = tone(1_000.0, 0.1, 48_000);
    let hard = comp_gr(
        json!({"threshold": -20.0, "ratio": 4.0, "attack": 1.0, "release": 50.0}),
        &src,
    );
    let soft = comp_gr(
        json!({"threshold": -20.0, "ratio": 4.0, "attack": 1.0, "release": 50.0, "knee": 12.0}),
        &src,
    );
    assert!(hard < 0.3, "жёсткое колено у порога сжимает: {hard}");
    assert!(soft > 0.7, "мягкое колено у порога не сжимает: {soft}");
}

#[test]
fn the_sidechain_high_pass_ignores_the_bass() {
    let src = tone(50.0, 0.5, 48_000);
    let plain = comp_gr(
        json!({"threshold": -24.0, "ratio": 4.0, "attack": 5.0, "release": 80.0}),
        &src,
    );
    let hp = comp_gr(
        json!({"threshold": -24.0, "ratio": 4.0, "attack": 5.0, "release": 80.0, "sc_hp": 300.0}),
        &src,
    );
    assert!(
        plain > 6.0 && hp < plain * 0.35,
        "без среза {plain} дБ, со срезом {hp} дБ"
    );
}

#[test]
fn rms_detection_ignores_short_spikes() {
    let mut src = tone(1_000.0, 0.05, 48_000);
    for k in (0..48_000).step_by(4_800) {
        src[k] = 0.9;
    }
    let peak = comp_gr(
        json!({"threshold": -24.0, "ratio": 6.0, "attack": 0.5, "release": 300.0}),
        &src,
    );
    let rms_m = comp_gr(
        json!({"threshold": -24.0, "ratio": 6.0, "attack": 0.5, "release": 300.0, "rms": 1.0}),
        &src,
    );
    assert!(rms_m < peak * 0.5, "пик {peak} дБ, RMS {rms_m} дБ");
}

#[test]
fn auto_makeup_brings_the_level_back() {
    let src = tone(1_000.0, 0.05, 48_000); // No compression below threshold
    let g = -comp_gr(json!({"threshold": -24.0, "ratio": 4.0, "auto": 1.0}), &src);
    assert!((g - 9.0).abs() < 0.5, "автоподъём {g} дБ");
}
