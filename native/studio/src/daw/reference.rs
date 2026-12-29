//! Reference — DAW.
use super::eq::k;

pub const BANDS: usize = 24;
const LO_HZ: f32 = 30.0;
const HI_HZ: f32 = 16_000.0;

pub fn center(b: usize) -> f32 {
    LO_HZ * (HI_HZ / LO_HZ).powf((b as f32 + 0.5) / BANDS as f32)
}

fn edge(b: usize) -> f32 {
    LO_HZ * (HI_HZ / LO_HZ).powf(b as f32 / BANDS as f32)
}

#[derive(Clone, Debug, PartialEq)]
pub struct Profile {
    pub bands: [f32; BANDS],
    pub crest_db: f32,
}

pub fn profile(x: &[f32], sr: u32) -> Option<Profile> {
    const N: usize = 4096;
    const HOP: usize = 2048;
    if x.len() < N || sr == 0 {
        return None;
    }
    let bin_hz = sr as f32 / N as f32;
    let mut power = [0.0f64; BANDS];
    let mut frames = 0usize;
    let mut s = 0;
    while s + N <= x.len() {
        let mut re: Vec<f64> = (0..N)
            .map(|i| {
                let w = 0.5 - 0.5 * (std::f64::consts::TAU * i as f64 / N as f64).cos();
                x[s + i] as f64 * w
            })
            .collect();
        let mut im = vec![0.0f64; N];
        super::forge::fft::fft(&mut re, &mut im, false);
        for (b, p) in power.iter_mut().enumerate() {
            let (lo, hi) = (
                (edge(b) / bin_hz).floor() as usize,
                ((edge(b + 1) / bin_hz).ceil() as usize).min(N / 2),
            );
            let lo = lo.max(1).min(hi.saturating_sub(1));
            let e: f64 = (lo..hi.max(lo + 1))
                .map(|i| re[i] * re[i] + im[i] * im[i])
                .sum::<f64>()
                / (hi.max(lo + 1) - lo) as f64;
            *p += e;
        }
        frames += 1;
        s += HOP;
    }
    let db: Vec<f32> = power
        .iter()
        .map(|p| (10.0 * (p / frames as f64).max(1e-24).log10()) as f32)
        .collect();

    let mid: Vec<f32> = (0..BANDS)
        .filter(|&b| (400.0..2_500.0).contains(&center(b)))
        .map(|b| db[b])
        .collect();
    let mean = mid.iter().sum::<f32>() / mid.len().max(1) as f32;
    let mut bands = [0.0f32; BANDS];
    for (o, v) in bands.iter_mut().zip(&db) {
        *o = v - mean;
    }
    let peak = x.iter().fold(0.0f32, |m, v| m.max(v.abs()));
    let rms =
        (x.iter().map(|v| (*v as f64) * (*v as f64)).sum::<f64>() / x.len() as f64).sqrt() as f32;
    Some(Profile {
        bands,
        crest_db: 20.0 * (peak / rms.max(1e-9)).log10(),
    })
}

pub const EDGES7: [f32; 8] = [
    0.0, 90.0, 250.0, 800.0, 2_500.0, 6_000.0, 12_000.0, 24_000.0,
];

pub fn bands7(x: &[f32], sr: u32) -> [f32; 7] {
    const N: usize = 4096;
    let mut e = [0.0f64; 7];
    if x.len() < N || sr == 0 {
        return [0.0; 7];
    }
    let bin_hz = sr as f32 / N as f32;
    let mut s = 0;
    while s + N <= x.len() {
        let mut re: Vec<f64> = (0..N)
            .map(|i| {
                x[s + i] as f64 * (0.5 - 0.5 * (std::f64::consts::TAU * i as f64 / N as f64).cos())
            })
            .collect();
        let mut im = vec![0.0f64; N];
        super::forge::fft::fft(&mut re, &mut im, false);
        for k in 1..N / 2 {
            let f = k as f32 * bin_hz;
            if let Some(b) = (0..7).find(|&b| f >= EDGES7[b] && f < EDGES7[b + 1]) {
                e[b] += re[k] * re[k] + im[k] * im[k];
            }
        }
        s += N;
    }
    let all: f64 = e.iter().sum::<f64>().max(1e-24);
    let mut out = [0.0f32; 7];
    for (o, v) in out.iter_mut().zip(e) {
        *o = (v / all) as f32;
    }
    out
}

pub fn delta(mix: &Profile, reference: &Profile) -> [f32; BANDS] {
    let raw: Vec<f32> = (0..BANDS)
        .map(|b| reference.bands[b] - mix.bands[b])
        .collect();
    let mut out = [0.0f32; BANDS];
    for (b, o) in out.iter_mut().enumerate() {
        let (a, z) = (b.saturating_sub(1), (b + 1).min(BANDS - 1));
        *o = raw[a..=z].iter().sum::<f32>() / (z - a + 1) as f32;
    }
    out
}

fn avg(d: &[f32; BANDS], lo: f32, hi: f32) -> f32 {
    let v: Vec<f32> = (0..BANDS)
        .filter(|&b| (lo..hi).contains(&center(b)))
        .map(|b| d[b])
        .collect();
    if v.is_empty() {
        0.0
    } else {
        v.iter().sum::<f32>() / v.len() as f32
    }
}

pub fn match_eq(d: &[f32; BANDS]) -> Vec<(usize, f32)> {
    let g = |x: f32| (x * 0.7).clamp(-6.0, 6.0);
    let lo = g(avg(d, 30.0, 140.0));
    let hi = g(avg(d, 7_000.0, 16_500.0));
    let bell = |a: f32, b: f32| g(avg(d, a, b));
    vec![
        (k::LO, lo),
        (k::LO_F, 120.0),
        (k::HI, hi),
        (k::HI_F, 8_000.0),
        (k::P1_G, bell(180.0, 500.0)),
        (k::P1_F, 300.0),
        (k::P1_Q, 1.0),
        (k::MID, bell(600.0, 1_800.0)),
        (k::MID_F, 1_000.0),
        (k::MID_Q, 0.7),
        (k::P3_G, bell(2_000.0, 6_000.0)),
        (k::P3_F, 3_500.0),
        (k::P3_Q, 1.0),
    ]
}

pub fn delta_path(d: &[f32; BANDS]) -> String {
    use std::fmt::Write as _;
    let mut out = String::new();
    for (b, v) in d.iter().enumerate() {
        let x = super::eq::x_of(center(b)) * 300.0;
        let y = (super::eq::y_of(*v) * 100.0).clamp(1.0, 99.0);
        let _ = write!(out, "{}{x:.1} {y:.1} ", if b == 0 { "M" } else { "L" });
    }
    out
}

pub fn summary(d: &[f32; BANDS], mix: &Profile, reference: &Profile) -> String {
    let part = |name: &str, a: f32, b: f32| {
        let v = avg(d, a, b);
        if v.abs() < 0.8 {
            String::new()
        } else {
            format!(
                "{name} {}{:.1} дБ",
                if v > 0.0 { "+" } else { "−" },
                v.abs()
            )
        }
    };
    let bits: Vec<String> = [
        part("низ", 30.0, 140.0),
        part("бубнение", 180.0, 500.0),
        part("середина", 600.0, 1_800.0),
        part("присутствие", 2_000.0, 6_000.0),
        part("воздух", 7_000.0, 16_500.0),
    ]
    .into_iter()
    .filter(|s| !s.is_empty())
    .collect();
    format!(
        "Эталону не хватает до микса: {}. Пик-фактор: микс {:.1} дБ, эталон {:.1} дБ.",
        if bits.is_empty() {
            "баланс близок".to_string()
        } else {
            bits.join(", ")
        },
        mix.crest_db,
        reference.crest_db
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    fn noise(n: usize, seed: u32) -> Vec<f32> {
        let mut s = seed;
        (0..n)
            .map(|_| {
                s = s.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
                (s >> 9) as f32 / (1u32 << 23) as f32 - 0.5
            })
            .collect()
    }

    #[test]
    fn a_bassier_reference_asks_for_a_low_shelf_up() {
        let mix = noise(48_000 * 4, 7);
        let mut lp = 0.0f32;
        let reference: Vec<f32> = mix
            .iter()
            .map(|v| {
                lp += (v - lp) * 0.01;
                v + lp * 6.0
            })
            .collect();
        let pm = profile(&mix, 48_000).unwrap();
        let pr = profile(&reference, 48_000).unwrap();
        let d = delta(&pm, &pr);
        assert!(d[1] > 3.0, "низ эталона богаче: {:?}", &d[..4]);
        let eq = match_eq(&d);
        let lo = eq.iter().find(|(i, _)| *i == k::LO).unwrap().1;
        assert!(lo > 2.0 && lo <= 6.0, "полка низа вверх: {lo}");
        let hi = eq.iter().find(|(i, _)| *i == k::HI).unwrap().1;
        assert!(hi.abs() < 1.5, "верх не трогаем: {hi}");
        assert!(!delta_path(&d).is_empty());
        assert!(summary(&d, &pm, &pr).contains("низ +"));
    }

    #[test]
    fn same_audio_matches_itself() {
        let x = noise(48_000 * 2, 3);
        let p = profile(&x, 48_000).unwrap();
        let d = delta(&p, &p);
        assert!(d.iter().all(|v| v.abs() < 1e-4));
        assert!(
            match_eq(&d).iter().all(
                |(i, v)| ![k::LO, k::HI, k::P1_G, k::MID, k::P3_G].contains(i) || v.abs() < 1e-4
            )
        );
    }
}
