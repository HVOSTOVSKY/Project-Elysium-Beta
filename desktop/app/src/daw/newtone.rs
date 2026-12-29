
pub const STEP: f64 = 0.01;

#[derive(Clone, Debug, PartialEq)]
pub struct Seg {
    pub a: usize,
    pub b: usize,
    pub midi: f32,
    pub shift: f32,
}

pub fn track(mono: &[f32], sr: u32) -> Vec<f32> {
    const DEC: usize = 4;
    const WIN: usize = 512;
    let rate = sr as f32 / DEC as f32;
    let x: Vec<f32> = mono
        .chunks(DEC)
        .map(|c| c.iter().sum::<f32>() / c.len() as f32)
        .collect();
    let hop = (rate as f64 * STEP).round().max(1.0) as usize;
    let lo = (rate / 1000.0) as usize;
    let hi = ((rate / 65.0) as usize).min(WIN / 2 - 1);
    let w = WIN - hi;
    let mut diff = vec![1.0f32; hi + 2];
    let frames = x.len() / hop + 1;
    let mut out = Vec::with_capacity(frames);
    for f in 0..frames {
        let start = (f * hop).saturating_sub(WIN / 2);
        if start + WIN > x.len() {
            out.push(0.0);
            continue;
        }
        let s = &x[start..start + WIN];
        let energy = s[..w].iter().map(|v| v * v).sum::<f32>() / w as f32;
        if energy < 1e-5 {
            out.push(0.0);
            continue;
        }
        let mut run = 0.0;
        for tau in 1..=hi {
            let mut d = 0.0;
            for k in 0..w {
                let e = s[k] - s[k + tau];
                d += e * e;
            }
            run += d;
            diff[tau] = if run > 0.0 { d * tau as f32 / run } else { 1.0 };
        }
        let mut best = None;
        let mut tau = lo.max(2);
        while tau < hi {
            if diff[tau] < 0.15 {
                while tau + 1 < hi && diff[tau + 1] < diff[tau] {
                    tau += 1;
                }
                best = Some(tau);
                break;
            }
            tau += 1;
        }
        out.push(match best {
            Some(t) => {
                let (a, b, c) = (diff[t - 1], diff[t], diff[t + 1]);
                let den = a - 2.0 * b + c;
                let sh = if den.abs() > 1e-9 {
                    (0.5 * (a - c) / den).clamp(-1.0, 1.0)
                } else {
                    0.0
                };
                let f0 = rate / (t as f32 + sh);
                69.0 + 12.0 * (f0 / 440.0).log2()
            }
            None => 0.0,
        });
    }
    out
}

pub fn segments(curve: &[f32]) -> Vec<Seg> {
    let mut out = Vec::new();
    let mut i = 0;
    while i < curve.len() {
        if curve[i] <= 0.0 {
            i += 1;
            continue;
        }
        let a = i;
        let mut sum = curve[i];
        let mut n = 1.0f32;
        let mut gap = 0;
        let mut end = i + 1;
        i += 1;
        while i < curve.len() {
            let v = curve[i];
            if v <= 0.0 {
                gap += 1;
                if gap > 3 {
                    break;
                }
            } else {
                if (v - sum / n).abs() > 0.8 {
                    break;
                }
                gap = 0;
                sum += v;
                n += 1.0;
                if n > 12.0 {
                    sum *= 12.0 / n;
                    n = 12.0;
                }
                end = i + 1;
            }
            i += 1;
        }
        i = end;
        if end - a >= 6 {
            let mut v: Vec<f32> = curve[a..end].iter().copied().filter(|x| *x > 0.0).collect();
            v.sort_by(f32::total_cmp);
            out.push(Seg {
                a,
                b: end,
                midi: v[v.len() / 2],
                shift: 0.0,
            });
        }
    }
    out
}

pub fn ratio_curve(segs: &[Seg], frames: usize) -> Vec<f32> {
    let mut semis = vec![0.0f32; frames];
    for s in segs.iter().filter(|s| s.shift != 0.0) {
        for (k, v) in semis.iter_mut().enumerate().take(s.b.min(frames)).skip(s.a) {
            let edge = (k - s.a).min(s.b - 1 - k) as f32;
            *v = s.shift * (edge / 3.0).min(1.0);
        }
    }
    semis.iter().map(|s| 2f32.powf(s / 12.0)).collect()
}

pub fn shift(x: &[f32], sr: u32, curve: &[f32], ratio: &[f32]) -> Vec<f32> {
    let len = x.len();
    let per = sr as f64 * STEP;
    let frame = |t: f64| (t / per) as usize;
    let period = |t: f64| -> f64 {
        match curve.get(frame(t)).copied() {
            Some(m) if m > 0.0 => sr as f64 / (440.0 * 2f64.powf((m as f64 - 69.0) / 12.0)),
            _ => sr as f64 * 0.005,
        }
    };
    let mut marks = Vec::new();
    let mut t = 0.0;
    while t < len as f64 {
        marks.push(t);
        t += period(t).max(16.0);
    }
    let mut y = vec![0.0f32; len];
    let mut norm = vec![0.0f32; len];
    let mut s = 0.0;
    let mut near = 0usize;
    while s < len as f64 {
        let r = ratio.get(frame(s)).copied().unwrap_or(1.0).max(0.25) as f64;
        while near + 1 < marks.len() && (marks[near + 1] - s).abs() <= (marks[near] - s).abs() {
            near += 1;
        }
        let m = marks[near];
        let p = period(m).max(16.0);
        let half = p.round() as i64;
        for j in -half..=half {
            let o = s.round() as i64 + j;
            let src = m.round() as i64 + j;
            if o < 0 || o as usize >= len || src < 0 || src as usize >= len {
                continue;
            }
            let w =
                (0.5 + 0.5 * (std::f64::consts::PI * j as f64 / (half + 1) as f64).cos()) as f32;
            y[o as usize] += x[src as usize] * w;
            norm[o as usize] += w;
        }
        s += (period(s) / r).max(16.0);
    }
    for (v, n) in y.iter_mut().zip(&norm) {
        if *n > 1e-3 {
            *v /= n;
        }
    }
    y
}

pub fn note_name(m: f32) -> String {
    const N: [&str; 12] = [
        "C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B",
    ];
    let k = m.round() as i32;
    format!("{}{}", N[k.rem_euclid(12) as usize], k.div_euclid(12) - 1)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tone(f: f32, secs: f32, sr: u32) -> Vec<f32> {
        (0..(secs * sr as f32) as usize)
            .map(|i| (i as f32 * f / sr as f32 * std::f32::consts::TAU).sin() * 0.4)
            .collect()
    }

    #[test]
    fn two_sung_notes_are_found() {
        let sr = 48_000;
        let mut x = tone(220.0, 0.4, sr); // A3 = 57
        x.extend(vec![0.0; 4800]);
        x.extend(tone(261.63, 0.4, sr)); // C4 = 60
        let segs = segments(&track(&x, sr));
        assert_eq!(segs.len(), 2, "{segs:?}");
        assert!((segs[0].midi - 57.0).abs() < 0.2, "{}", segs[0].midi);
        assert!((segs[1].midi - 60.0).abs() < 0.2, "{}", segs[1].midi);
        assert_eq!(note_name(segs[1].midi), "C4");
    }

    #[test]
    fn shifting_a_note_up_a_tone_keeps_its_length() {
        let sr = 48_000;
        let x = tone(220.0, 0.6, sr);
        let mut segs = segments(&track(&x, sr));
        assert_eq!(segs.len(), 1);
        segs[0].shift = 2.0;
        let frames = (x.len() as f64 / (sr as f64 * STEP)) as usize + 1;
        let curve = track(&x, sr);
        let y = shift(&x, sr, &curve, &ratio_curve(&segs, frames));
        assert_eq!(y.len(), x.len());
        let got = segments(&track(&y, sr));
        assert_eq!(got.len(), 1, "{got:?}");
        assert!(
            (got[0].midi - 59.0).abs() < 0.3,
            "A3 + 2 = B3 (59): {}",
            got[0].midi
        );
    }

    #[test]
    fn no_shift_leaves_the_sound_alone() {
        let sr = 48_000;
        let x = tone(330.0, 0.3, sr);
        let y = shift(&x, sr, &track(&x, sr), &[1.0; 40]);
        let err = x
            .iter()
            .zip(&y)
            .skip(2048)
            .take(x.len() - 4096)
            .map(|(a, b)| (a - b).abs())
            .fold(0.0f32, f32::max);
        assert!(err < 1e-3, "{err}");
    }
}
