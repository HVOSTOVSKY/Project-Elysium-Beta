
pub const PROJECT_SR: u32 = 48_000;

#[inline]
pub fn hermite(buf: &[f32], pos: f64) -> f32 {
    let n = buf.len();
    if n == 0 || !(0.0..=(n - 1) as f64).contains(&pos) {
        return 0.0;
    }
    let i = pos as usize;
    let t = (pos - i as f64) as f32;
    let (y0, y1, y2, y3) = if i >= 1 && i + 2 < n {
        (buf[i - 1], buf[i], buf[i + 1], buf[i + 2])
    } else {
        let at = |k: isize| buf[(i as isize + k).clamp(0, n as isize - 1) as usize];
        (at(-1), at(0), at(1), at(2))
    };
    let c1 = 0.5 * (y2 - y0);
    let c2 = y0 - 2.5 * y1 + 2.0 * y2 - 0.5 * y3;
    let c3 = 0.5 * (y3 - y0) + 1.5 * (y1 - y2);
    ((c3 * t + c2) * t + c1) * t + y1
}

const TAPS: usize = 32; // Neighbors on either side
const PHASES: usize = 256; // Fractional sample positions in the kernel table
const BETA: f64 = 8.6; // Kaiser window, about -85 dB rejection

fn bessel_i0(x: f64) -> f64 {
    let mut sum = 1.0;
    let mut term = 1.0;
    let half = x / 2.0;
    for k in 1..40 {
        term *= half / k as f64;
        sum += term * term;
        if term * term < sum * 1e-12 {
            break;
        }
    }
    sum
}

fn kernel() -> Vec<f32> {
    let width = TAPS as f64;
    let norm = bessel_i0(BETA);
    (0..=(2 * TAPS) * PHASES)
        .map(|j| {
            let u = j as f64 / PHASES as f64 - width;
            let r = u / width;
            let w = if r.abs() >= 1.0 {
                0.0
            } else {
                bessel_i0(BETA * (1.0 - r * r).sqrt()) / norm
            };
            let s = if u.abs() < 1e-9 {
                1.0
            } else {
                let a = std::f64::consts::PI * u;
                a.sin() / a
            };
            (s * w) as f32
        })
        .collect()
}

pub fn resample(v: &[f32], from: u32, to: u32) -> Vec<f32> {
    if from == to || from == 0 || to == 0 || v.is_empty() {
        return v.to_vec();
    }
    let g = gcd(from, to);
    if to / g <= 1024 {
        return resample_poly(v, from / g, to / g);
    }
    resample_direct(v, from, to)
}

fn gcd(mut a: u32, mut b: u32) -> u32 {
    while b != 0 {
        (a, b) = (b, a % b);
    }
    a
}

fn resample_poly(v: &[f32], down: u32, up: u32) -> Vec<f32> {
    let ratio = down as f64 / up as f64;
    let fc = (1.0 / ratio).min(1.0) * 0.97;
    let table = kernel();
    let reach = (TAPS as f64 / fc).ceil() as isize;
    let last = (table.len() - 1) as f64;
    let width = (2 * reach) as usize;
    let mut weights = vec![0.0f32; up as usize * width];
    for ph in 0..up as usize {
        let frac = ph as f64 / up as f64;
        for j in 0..width {
            let p = (((j as isize - reach + 1) as f64 - frac) * fc + TAPS as f64) * PHASES as f64;
            if (0.0..last).contains(&p) {
                let i = p as usize;
                let t = (p - i as f64) as f32;
                weights[ph * width + j] = table[i] + (table[i + 1] - table[i]) * t;
            }
        }
    }
    let n = v.len() as isize;
    let n_out = (v.len() as u64 * up as u64 / down as u64) as usize;
    let mut out = Vec::with_capacity(n_out);
    for o in 0..n_out as u64 {
        let num = o * down as u64;
        let c = (num / up as u64) as isize;
        let ph = (num % up as u64) as usize;
        let w = &weights[ph * width..(ph + 1) * width];
        let lo = c - reach + 1;
        let mut acc = 0.0f64;
        if lo >= 0 && c + reach < n {
            for (x, &wj) in v[lo as usize..lo as usize + width].iter().zip(w) {
                acc += (x * wj) as f64;
            }
        } else {
            for (j, &wj) in w.iter().enumerate() {
                let k = lo + j as isize;
                if (0..n).contains(&k) {
                    acc += (v[k as usize] * wj) as f64;
                }
            }
        }
        out.push((acc * fc) as f32);
    }
    out
}

fn resample_direct(v: &[f32], from: u32, to: u32) -> Vec<f32> {
    let ratio = from as f64 / to as f64; // Source step
    let fc = (1.0 / ratio).min(1.0) * 0.97;
    let table = kernel();
    let reach = (TAPS as f64 / fc).ceil() as isize; // Source samples in each direction
    let last = (table.len() - 1) as f64;
    let n = v.len() as isize;
    let n_out = (v.len() as f64 / ratio).floor() as usize;
    let mut out = Vec::with_capacity(n_out);
    for o in 0..n_out {
        let x = o as f64 * ratio;
        let c = x.floor() as isize;
        let mut acc = 0.0f64;
        for k in (c - reach + 1).max(0)..=(c + reach).min(n - 1) {
            let p = ((k as f64 - x) * fc + TAPS as f64) * PHASES as f64;
            if !(0.0..last).contains(&p) {
                continue;
            }
            let i = p as usize;
            let t = (p - i as f64) as f32;
            acc += (v[k as usize] * (table[i] + (table[i + 1] - table[i]) * t)) as f64;
        }
        out.push((acc * fc) as f32);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn polyphase_resampling_matches_the_direct_one() {
        let x: Vec<f32> = (0..30_000)
            .map(|i| ((i * 7919) % 1013) as f32 / 506.0 - 1.0)
            .collect();
        for (from, to) in [
            (44_100u32, 48_000u32),
            (48_000, 44_100),
            (22_050, 48_000),
            (96_000, 48_000),
        ] {
            let a = resample_direct(&x, from, to);
            let b = resample(&x, from, to);
            assert_eq!(a.len(), b.len(), "{from}→{to}: длина");
            let worst = a
                .iter()
                .zip(&b)
                .fold(0.0f32, |m, (p, q)| m.max((p - q).abs()));
            assert!(worst < 1e-5, "{from}→{to}: расхождение {worst}");
        }
    }

    fn tone(sr: u32, hz: f32, secs: f32) -> Vec<f32> {
        (0..(sr as f32 * secs) as usize)
            .map(|i| (std::f32::consts::TAU * hz * i as f32 / sr as f32).sin() * 0.5)
            .collect()
    }

    fn worst_error(got: &[f32], want: &[f32], skip: usize) -> f32 {
        got.iter()
            .zip(want)
            .skip(skip)
            .take(got.len().saturating_sub(2 * skip))
            .fold(0.0f32, |m, (a, b)| m.max((a - b).abs()))
    }

    #[test]
    fn hermite_beats_linear_on_a_high_tone() {
        let x = tone(48_000, 6_000.0, 0.05);
        let mut lin = 0.0f32;
        let mut her = 0.0f32;
        for i in 4..x.len() - 4 {
            let pos = i as f64 + 0.37;
            let want = (std::f64::consts::TAU * 6_000.0 * pos / 48_000.0).sin() as f32 * 0.5;
            let l = x[i] + (x[i + 1] - x[i]) * 0.37;
            lin = lin.max((l - want).abs());
            her = her.max((hermite(&x, pos) - want).abs());
        }
        assert!(her < lin * 0.5, "Эрмит {her} не лучше линейки {lin}");
    }

    #[test]
    fn up_44k_to_48k_keeps_the_tone() {
        let src = tone(44_100, 1_000.0, 0.2);
        let got = resample(&src, 44_100, 48_000);
        assert!((got.len() as i64 - 9_600).abs() <= 1, "{}", got.len());
        let want = tone(48_000, 1_000.0, 0.2);
        let err = worst_error(&got, &want, 200);
        assert!(err < 2e-3, "ошибка {err}");
    }

    #[test]
    fn down_96k_drops_what_cannot_fit() {
        let src = tone(96_000, 30_000.0, 0.1);
        let got = resample(&src, 96_000, 48_000);
        let rms = (got
            .iter()
            .skip(200)
            .take(got.len() - 400)
            .map(|x| x * x)
            .sum::<f32>()
            / (got.len() - 400) as f32)
            .sqrt();
        assert!(rms < 0.005, "завернулось: rms {rms}");
        let keep = resample(&tone(96_000, 1_000.0, 0.1), 96_000, 48_000);
        let err = worst_error(&keep, &tone(48_000, 1_000.0, 0.1), 200);
        assert!(err < 3e-3, "полоса пострадала: {err}");
    }
}
