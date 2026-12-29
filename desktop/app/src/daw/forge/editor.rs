
use super::table::N;
use super::{fx, patch, voice};

pub type Frames = Vec<Vec<f32>>;

pub fn draw(frame: &mut [f32], (x0, y0): (f32, f32), (x1, y1): (f32, f32)) {
    if frame.is_empty() || ![x0, y0, x1, y1].into_iter().all(f32::is_finite) {
        return;
    }
    let n = frame.len();
    let (a, b) = (
        (x0.clamp(0.0, 1.0) * (n - 1) as f32),
        (x1.clamp(0.0, 1.0) * (n - 1) as f32),
    );
    let (lo, hi, ylo, yhi) = if a <= b {
        (a, b, y0, y1)
    } else {
        (b, a, y1, y0)
    };
    let (i0, i1) = (lo.round() as usize, hi.round() as usize);
    for (i, sample) in frame.iter_mut().enumerate().take(i1 + 1).skip(i0) {
        let t = if i1 > i0 {
            (i - i0) as f32 / (i1 - i0) as f32
        } else {
            0.0
        };
        *sample = (ylo + (yhi - ylo) * t).clamp(-1.0, 1.0);
    }
}

pub fn shape(kind: &str) -> Vec<f32> {
    let mut seed = 0x2545_f491u32;
    (0..N)
        .map(|i| {
            let x = i as f32 / N as f32;
            match kind {
                "tri" => 1.0 - 4.0 * (x - 0.5).abs(),
                "saw" => 2.0 * x - 1.0,
                "square" => {
                    if x < 0.5 {
                        1.0
                    } else {
                        -1.0
                    }
                }
                "noise" => {
                    seed ^= seed << 13;
                    seed ^= seed >> 17;
                    seed ^= seed << 5;
                    seed as f32 / u32::MAX as f32 * 2.0 - 1.0
                }
                _ => (x * std::f32::consts::TAU).sin(),
            }
        })
        .collect()
}

pub fn smooth(frame: &mut [f32]) {
    let n = frame.len();
    let src = frame.to_vec();
    let w = 12;
    for i in 0..n {
        let mut s = 0.0;
        for k in 0..=2 * w {
            s += src[(i + n + k - w) % n];
        }
        frame[i] = s / (2 * w + 1) as f32;
    }
}

pub fn normalize(frames: &mut Frames) {
    let peak = frames.iter().flatten().fold(0.0f32, |m, x| m.max(x.abs()));
    if peak > 1e-6 {
        for x in frames.iter_mut().flatten() {
            *x /= peak;
        }
    }
}

pub fn morph(frames: &mut Frames, count: usize) {
    let (Some(first), Some(last)) = (frames.first().cloned(), frames.last().cloned()) else {
        return;
    };
    let count = count.clamp(2, 256);
    *frames = (0..count)
        .map(|k| {
            let t = k as f32 / (count - 1) as f32;
            first
                .iter()
                .zip(last.iter())
                .map(|(a, b)| a + (b - a) * t)
                .collect()
        })
        .collect();
}

pub fn from_wav(path: &std::path::Path) -> Result<Frames, String> {
    let (_, mono) = super::audio::decode(path, None)?;
    let mut frames: Frames = if mono.len() >= N {
        mono.as_chunks::<N>()
            .0
            .iter()
            .take(256)
            .map(|frame| frame.to_vec())
            .collect()
    } else {
        vec![
            (0..N)
                .map(|i| {
                    let x = i as f32 * mono.len() as f32 / N as f32;
                    let a = x as usize % mono.len();
                    let b = (a + 1) % mono.len();
                    mono[a] + (mono[b] - mono[a]) * x.fract()
                })
                .collect(),
        ]
    };
    normalize(&mut frames);
    Ok(frames)
}

pub fn resample(values: &[(String, f32)], secs: f32, count: usize) -> Frames {
    let hz = 55.0f32;
    let sr = (N as f32 * hz) as u32; // Period of exactly N samples
    let mut p = patch::Patch::from_map(&patch::values(values));
    p.glide = 0.0;
    let mut s = voice::Synth::new(p, sr);
    let mut chain = fx::Chain::new(sr);
    chain.set(values);
    s.note_on(33, 110);
    let periods = ((secs * hz) as usize).max(count);
    let mut all = Vec::with_capacity(periods * N);
    let (mut l, mut r) = (vec![0.0f32; N], vec![0.0f32; N]);
    for _ in 0..periods {
        l.fill(0.0);
        r.fill(0.0);
        for (l, r) in l.chunks_mut(64).zip(r.chunks_mut(64)) {
            s.render(l, r);
            chain.set_mod(&s.fx_mod());
            chain.process(l, r, 140.0);
        }
        all.extend(l.iter().zip(r.iter()).map(|(a, b)| 0.5 * (a + b)));
    }
    let mut frames: Frames = (0..count.clamp(1, 256))
        .map(|k| {
            let at = 1 + k * (periods - 1).max(1) / count.max(1);
            let at = at.min(periods - 1);
            all[at * N..(at + 1) * N].to_vec()
        })
        .collect();
    normalize(&mut frames);
    frames
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn invalid_stroke_preserves_frame_and_reverse_stroke_interpolates() {
        draw(&mut [], (0., 0.), (1., 1.));
        let mut frame = [1.; 3];
        draw(&mut frame, (0., f32::NAN), (1., 0.));
        assert_eq!(frame, [1.; 3]);
        draw(&mut frame, (1., 1.), (0., -1.));
        assert_eq!(frame, [-1., 0., 1.]);
    }

    #[test]
    fn draw_fills_line_and_shapes_work() {
        let mut f = vec![0.0; N];
        draw(&mut f, (0.0, -1.0), (1.0, 1.0));
        assert!(
            (f[0] + 1.0).abs() < 1e-3 && (f[N - 1] - 1.0).abs() < 1e-3 && f[N / 2].abs() < 0.01
        );
        let mut frames = vec![shape("sine"), shape("square")];
        morph(&mut frames, 16);
        assert_eq!(frames.len(), 16);
        smooth(&mut frames[0]);
    }

    #[test]
    fn resampled_growl_is_a_moving_table() {
        let kv = vec![
            ("a_table".to_string(), 4.0),
            ("a_warp".into(), 9.0),
            ("a_wamt".into(), 0.4),
            ("l1_sync".into(), 6.0),
            ("m1_src".into(), 5.0),
            ("m1_dst".into(), 1.0),
            ("m1_amt".into(), 0.8),
        ];
        let frames = resample(&kv, 1.0, 16);
        assert_eq!(frames.len(), 16);
        assert!(
            frames
                .iter()
                .all(|f| f.len() == N && f.iter().all(|x| x.is_finite()))
        );
        let diff: f32 = frames[0]
            .iter()
            .zip(frames[8].iter())
            .map(|(a, b)| (a - b).abs())
            .sum();
        assert!(diff > 1.0, "кадры одинаковые: {diff}");
    }
}
