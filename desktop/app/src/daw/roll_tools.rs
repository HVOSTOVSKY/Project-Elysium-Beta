
pub type Note = (f64, f64, u8, u8, usize);

const EPS: f64 = 1e-6;

fn sorted(mut n: Vec<Note>) -> Vec<Note> {
    n.sort_by(|a, b| a.0.total_cmp(&b.0).then(a.2.cmp(&b.2)));
    n
}

pub fn legato(notes: Vec<Note>) -> Vec<Note> {
    let n = sorted(notes);
    n.iter()
        .map(|&(s, d, p, v, source)| {
            let next = n
                .get(n.partition_point(|x| x.0 <= s + EPS))
                .map_or(f64::INFINITY, |x| x.0);
            (s, if next.is_finite() { next - s } else { d }, p, v, source)
        })
        .collect()
}

pub fn arpeggiate(notes: Vec<Note>, step: f64) -> Vec<Note> {
    let step = step.max(1.0 / 64.0);
    let mut out = Vec::new();
    for chord in chords(sorted(notes)) {
        let start = chord[0].0;
        let len = chord.iter().map(|n| n.1).fold(0.0, f64::max);
        let count = ((len / step).round() as usize).max(1);
        for k in 0..count {
            let n = chord[k % chord.len()];
            out.push((start + k as f64 * step, step, n.2, n.3, n.4));
        }
    }
    out
}

pub fn strum(notes: Vec<Note>, delay: f64) -> Vec<Note> {
    let mut out = Vec::new();
    for chord in chords(sorted(notes)) {
        for (k, &(s, d, p, v, source)) in chord.iter().enumerate() {
            let off = delay * k as f64;
            out.push((s + off, (d - off).max(1.0 / 64.0), p, v, source));
        }
    }
    out
}

pub fn chop(notes: Vec<Note>, step: f64) -> Vec<Note> {
    let step = step.max(1.0 / 64.0);
    let mut out = Vec::new();
    for (s, d, p, v, source) in sorted(notes) {
        let mut t = 0.0;
        while t < d - EPS {
            out.push((s + t, step.min(d - t), p, v, source));
            t += step;
        }
    }
    out
}

pub fn glue(notes: Vec<Note>) -> Vec<Note> {
    let mut by_pitch: Vec<Note> = sorted(notes);
    by_pitch.sort_by(|a, b| a.2.cmp(&b.2).then(a.0.total_cmp(&b.0)));
    let mut out: Vec<Note> = Vec::new();
    for n in by_pitch {
        if let Some(last) = out.last_mut()
            && last.2 == n.2
            && n.0 <= last.0 + last.1 + 1.0 / 64.0
        {
            let end = (last.0 + last.1).max(n.0 + n.1);
            last.1 = end - last.0;
            last.3 = last.3.max(n.3);
            continue;
        }
        out.push(n);
    }
    sorted(out)
}

pub fn flip_time(notes: Vec<Note>) -> Vec<Note> {
    let lo = notes.iter().map(|n| n.0).fold(f64::INFINITY, f64::min);
    let hi = notes
        .iter()
        .map(|n| n.0 + n.1)
        .fold(f64::NEG_INFINITY, f64::max);
    sorted(
        notes
            .into_iter()
            .map(|(s, d, p, v, source)| (lo + hi - (s + d), d, p, v, source))
            .collect(),
    )
}

pub fn flip_pitch(notes: Vec<Note>) -> Vec<Note> {
    let lo = notes.iter().map(|n| n.2 as i32).min().unwrap_or(60);
    let hi = notes.iter().map(|n| n.2 as i32).max().unwrap_or(60);
    notes
        .into_iter()
        .map(|(s, d, p, v, source)| (s, d, (lo + hi - p as i32).clamp(0, 127) as u8, v, source))
        .collect()
}

pub fn humanize(notes: Vec<Note>, time: f64, vel: f64, seed: u32) -> Vec<Note> {
    let mut r = seed | 1;
    let mut rnd = || {
        r ^= r << 13;
        r ^= r >> 17;
        r ^= r << 5;
        (r as f64 / u32::MAX as f64) * 2.0 - 1.0
    };
    notes
        .into_iter()
        .map(|(s, d, p, v, source)| {
            let ds = rnd() * time;
            let dv = rnd() * vel * 127.0;
            (
                (s + ds).max(0.0),
                d,
                p,
                (v as f64 + dv).round().clamp(1.0, 127.0) as u8,
                source,
            )
        })
        .collect()
}

pub fn limit_to_key(notes: Vec<Note>, key: &str) -> Vec<Note> {
    notes
        .into_iter()
        .map(|(s, d, p, v, source)| {
            (
                s,
                d,
                super::harmony::snap_pitch(key, p as i64, 0, 127) as u8,
                v,
                source,
            )
        })
        .collect()
}

pub fn scale_velocity(notes: Vec<Note>, k: f64) -> Vec<Note> {
    notes
        .into_iter()
        .map(|(s, d, p, v, source)| {
            (
                s,
                d,
                p,
                (v as f64 * k).round().clamp(1.0, 127.0) as u8,
                source,
            )
        })
        .collect()
}

fn chords(n: Vec<Note>) -> Vec<Vec<Note>> {
    let mut out: Vec<Vec<Note>> = Vec::new();
    for x in n {
        match out.last_mut() {
            Some(c) if (c[0].0 - x.0).abs() < EPS => c.push(x),
            _ => out.push(vec![x]),
        }
    }
    out
}

pub fn groove(mut notes: Vec<Note>, step: f64, ratio: f64, strength: f64) -> Vec<Note> {
    for note in &mut notes {
        let tick = (note.0 / step).round();
        let target = step * (tick + tick.rem_euclid(2.0) * (2.0 * ratio - 1.0));
        note.0 += strength * (target - note.0);
    }
    notes
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn studio_groove_keeps_chords_together() {
        let chord = vec![(0.52, 0.1, 60, 90, 0), (0.52, 0.1, 67, 86, 1)];
        let a = groove(chord.clone(), 0.5, 2.0 / 3.0, 1.0);
        assert_eq!(a[0].0, a[1].0);
        assert!((a[0].0 - 2.0 / 3.0).abs() < EPS);
        assert_eq!(a, groove(a.clone(), 0.5, 2.0 / 3.0, 1.0));
        assert_eq!(groove(chord, 0.5, 0.5, 0.5)[0].0, 0.51);
    }

    fn c_major() -> Vec<Note> {
        vec![
            (0.0, 2.0, 60, 100, 0),
            (0.0, 2.0, 64, 100, 0),
            (0.0, 2.0, 67, 100, 0),
        ]
    }

    #[test]
    fn legato_reaches_the_next_chord() {
        let n = legato(vec![
            (0.0, 0.5, 60, 90, 0),
            (0.0, 0.25, 64, 90, 0),
            (2.0, 0.5, 62, 90, 0),
        ]);
        assert_eq!(
            n,
            vec![
                (0.0, 2.0, 60, 90, 0),
                (0.0, 2.0, 64, 90, 0),
                (2.0, 0.5, 62, 90, 0)
            ]
        );
    }

    #[test]
    fn arpeggio_walks_up_the_chord() {
        let n = arpeggiate(c_major(), 0.5);
        assert_eq!(
            n.iter().map(|x| x.2).collect::<Vec<_>>(),
            vec![60, 64, 67, 60]
        );
        assert_eq!(
            n.iter().map(|x| x.0).collect::<Vec<_>>(),
            vec![0.0, 0.5, 1.0, 1.5]
        );
    }

    #[test]
    fn strum_delays_each_string() {
        let n = strum(c_major(), 0.1);
        assert_eq!(
            n.iter().map(|x| x.0).collect::<Vec<_>>(),
            vec![0.0, 0.1, 0.2]
        );
        assert!((n[2].1 - 1.8).abs() < 1e-9, "конец аккорда общий");
    }

    #[test]
    fn chop_and_glue_are_inverse() {
        let one = vec![(1.0, 1.0, 62, 80, 0)];
        let chopped = chop(one.clone(), 0.25);
        assert_eq!(chopped.len(), 4);
        assert_eq!(glue(chopped), one);
    }

    #[test]
    fn flips_mirror_time_and_pitch() {
        let n = flip_time(vec![(0.0, 1.0, 60, 90, 0), (3.0, 1.0, 62, 90, 0)]);
        assert_eq!(n, vec![(0.0, 1.0, 62, 90, 0), (3.0, 1.0, 60, 90, 0)]);
        let p = flip_pitch(vec![
            (0.0, 1.0, 60, 90, 0),
            (1.0, 1.0, 67, 90, 0),
            (2.0, 1.0, 64, 90, 0),
        ]);
        assert_eq!(p.iter().map(|x| x.2).collect::<Vec<_>>(), vec![67, 60, 63]);
    }

    #[test]
    fn humanize_is_bounded_and_repeatable() {
        let base: Vec<Note> = (0..32)
            .map(|i| (i as f64 * 0.25, 0.25, 60, 100, i))
            .collect();
        let a = humanize(base.clone(), 0.02, 0.1, 7);
        assert_eq!(a, humanize(base.clone(), 0.02, 0.1, 7));
        assert!(
            a.iter()
                .zip(&base)
                .all(|(x, y)| (x.0 - y.0).abs() <= 0.02 + 1e-9 && (x.3 as i32 - 100).abs() <= 13)
        );
        assert!(
            a.iter().zip(&base).any(|(x, y)| x != y),
            "ничего не сдвинулось"
        );
    }

    #[test]
    fn key_limit_snaps_out_of_key_notes() {
        let n = limit_to_key(vec![(0.0, 1.0, 61, 90, 0), (1.0, 1.0, 60, 90, 0)], "C");
        assert!(
            n.iter()
                .all(|x| [0, 2, 4, 5, 7, 9, 11].contains(&(x.2 % 12))),
            "{n:?}"
        );
        assert_eq!(n[1].2, 60, "ступень лада не трогается");
    }
}
