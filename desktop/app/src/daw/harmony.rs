
const NAMES: [&str; 12] = [
    "C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B",
];

pub const SCALES: [(&str, &str, &[i32], bool); 11] = [
    ("", "мажор", &[0, 2, 4, 5, 7, 9, 11], false),
    ("m", "натуральный минор", &[0, 2, 3, 5, 7, 8, 10], true),
    (
        "m harm",
        "гармонический минор",
        &[0, 2, 3, 5, 7, 8, 11],
        true,
    ),
    ("m mel", "мелодический минор", &[0, 2, 3, 5, 7, 9, 11], true),
    (" dor", "дорийский", &[0, 2, 3, 5, 7, 9, 10], true),
    (" phr", "фригийский", &[0, 1, 3, 5, 7, 8, 10], true),
    (" lyd", "лидийский", &[0, 2, 4, 6, 7, 9, 11], false),
    (" mix", "миксолидийский", &[0, 2, 4, 5, 7, 9, 10], false),
    (" pent", "мажорная пентатоника", &[0, 2, 4, 7, 9], false),
    ("m pent", "минорная пентатоника", &[0, 3, 5, 7, 10], true),
    ("m blues", "блюзовый", &[0, 3, 5, 6, 7, 10], true),
];

pub const ROOTS: [&str; 12] = NAMES;

fn split_key(key: &str) -> (i32, usize) {
    let text = key.trim();
    let (pc, rest) = [
        ("C#", 1),
        ("Db", 1),
        ("D#", 3),
        ("Eb", 3),
        ("F#", 6),
        ("Gb", 6),
        ("G#", 8),
        ("Ab", 8),
        ("A#", 10),
        ("Bb", 10),
        ("C", 0),
        ("D", 2),
        ("E", 4),
        ("F", 5),
        ("G", 7),
        ("A", 9),
        ("B", 11),
    ]
    .iter()
    .find(|(n, _)| text.starts_with(n))
    .map(|(n, pc)| (*pc, &text[n.len()..]))
    .unwrap_or((0, text));
    let rest = rest.trim_end();
    let kind = SCALES
        .iter()
        .position(|(suf, _, _, _)| *suf == rest)
        .unwrap_or(if rest.starts_with('m') { 1 } else { 0 });
    (pc, kind)
}

pub fn key_parts(key: &str) -> (i32, usize) {
    split_key(key)
}

pub fn parse_key(key: &str) -> (i32, bool) {
    let (pc, kind) = split_key(key);
    (pc, SCALES[kind].3)
}

pub fn scale_steps(key: &str) -> &'static [i32] {
    SCALES[split_key(key).1].2
}

pub fn key_title(key: &str) -> String {
    let (pc, kind) = split_key(key);
    format!("{} · {}", NAMES[pc as usize], SCALES[kind].1)
}

pub fn key_of(root: usize, kind: usize) -> String {
    format!(
        "{}{}",
        NAMES[root % 12],
        SCALES[kind.min(SCALES.len() - 1)].0
    )
}

fn scale(minor: bool) -> [i32; 7] {
    if minor {
        [0, 2, 3, 5, 7, 8, 10]
    } else {
        [0, 2, 4, 5, 7, 9, 11]
    }
}

pub fn key_rows(key: &str) -> Vec<i32> {
    let (root, _) = parse_key(key);
    let scale = scale_steps(key);
    (0..12)
        .map(|pitch| {
            let step = (pitch - root).rem_euclid(12);
            if step == 0 {
                2
            } else {
                i32::from(scale.contains(&step))
            }
        })
        .collect()
}

pub fn snap_pitch(key: &str, pitch: i64, low: i64, high: i64) -> i64 {
    let rows = key_rows(key);
    (low..=high)
        .filter(|p| rows[p.rem_euclid(12) as usize] != 0)
        .min_by_key(|p| (*p - pitch).abs())
        .unwrap_or(pitch.clamp(low, high))
}

pub fn chords(key: &str) -> Vec<(String, Vec<u8>)> {
    let (tonic, minor) = parse_key(key);
    let steps = scale_steps(key);
    if steps.len() == 7 && split_key(key).1 > 1 {
        const ROMAN: [&str; 7] = ["I", "II", "III", "IV", "V", "VI", "VII"];
        return (0..7)
            .map(|d| {
                let r = steps[d];
                let third = (steps[(d + 2) % 7] - r).rem_euclid(12);
                let fifth = (steps[(d + 4) % 7] - r).rem_euclid(12);
                let name = match (third, fifth) {
                    (4, 7) => ROMAN[d].to_string(),
                    (3, 7) => ROMAN[d].to_lowercase(),
                    (3, 6) => format!("{}°", ROMAN[d].to_lowercase()),
                    _ => format!("{}+", ROMAN[d]),
                };
                let root_pc = (tonic + r).rem_euclid(12);
                let notes = [0, third, fifth]
                    .iter()
                    .map(|iv| (60 + root_pc + iv).clamp(36, 96) as u8)
                    .collect();
                (format!("{name} · {}", NAMES[root_pc as usize]), notes)
            })
            .collect();
    }
    let scale = scale(minor);
    let degrees: &[(&str, &[i32])] = if minor {
        &[
            ("i", &[0, 3, 7]),
            ("ii°", &[0, 3, 6]),
            ("III", &[0, 4, 7]),
            ("iv", &[0, 3, 7]),
            ("v", &[0, 3, 7]),
            ("VI", &[0, 4, 7]),
            ("VII", &[0, 4, 7]),
            ("V7", &[0, 4, 7, 10]),
            ("iv7", &[0, 3, 7, 10]),
        ]
    } else {
        &[
            ("I", &[0, 4, 7]),
            ("ii", &[0, 3, 7]),
            ("iii", &[0, 3, 7]),
            ("IV", &[0, 4, 7]),
            ("V", &[0, 4, 7]),
            ("vi", &[0, 3, 7]),
            ("vii°", &[0, 3, 6]),
            ("V7", &[0, 4, 7, 10]),
            ("IVmaj7", &[0, 4, 7, 11]),
            ("ii7", &[0, 3, 7, 10]),
        ]
    };
    degrees
        .iter()
        .enumerate()
        .map(|(i, (name, shape))| {
            let degree = match *name {
                "ii7" => 1,
                "IVmaj7" | "iv7" => 3,
                "V7" => 4,
                _ => i,
            };
            let root_pc = (tonic + scale[degree]) % 12;
            let root = 60 + root_pc;
            let notes = shape
                .iter()
                .map(|iv| (root + iv).clamp(36, 96) as u8)
                .collect::<Vec<_>>();
            let label = format!("{name} · {}", NAMES[root_pc as usize]);
            (label, notes)
        })
        .collect()
}

pub fn spell(pitches: &[i32]) -> String {
    if pitches.is_empty() {
        return "Выдели ноты в ролле".into();
    }
    let mut pcs: Vec<i32> = pitches.iter().map(|p| p.rem_euclid(12)).collect();
    pcs.sort_unstable();
    pcs.dedup();
    let shapes: &[(&[i32], &str)] = &[
        (&[0, 4, 7], ""),
        (&[0, 3, 7], "m"),
        (&[0, 3, 6], "dim"),
        (&[0, 4, 8], "aug"),
        (&[0, 4, 7, 10], "7"),
        (&[0, 4, 7, 11], "maj7"),
        (&[0, 3, 7, 10], "m7"),
        (&[0, 3, 6, 9], "dim7"),
        (&[0, 3, 6, 10], "m7b5"),
        (&[0, 4, 7, 9], "6"),
    ];
    let bass = pitches.iter().copied().min().unwrap_or(60).rem_euclid(12);
    let mut roots = vec![bass];
    roots.extend(pcs.iter().copied().filter(|pc| *pc != bass));
    for root in roots {
        let rel: Vec<i32> = pcs.iter().map(|pc| (pc - root).rem_euclid(12)).collect();
        for (shape, symbol) in shapes {
            if shape.iter().all(|s| rel.contains(s)) && rel.len() == shape.len() {
                let mut text = format!("{}{symbol}", NAMES[root as usize]);
                if bass != root {
                    text.push('/');
                    text.push_str(NAMES[bass as usize]);
                }
                return text;
            }
        }
    }
    pcs.iter()
        .map(|pc| NAMES[*pc as usize])
        .collect::<Vec<_>>()
        .join("–")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn major_tonic_is_c_e_g() {
        let chords = chords("C");
        assert_eq!(chords[0].1, vec![60, 64, 67]);
        assert!(
            chords
                .iter()
                .any(|(name, notes)| name.starts_with("V7") && notes == &vec![67, 71, 74, 77])
        );
    }

    #[test]
    fn seventh_chords_start_on_the_named_degree_in_all_keys() {
        for root in 0..12 {
            for (mode, name, offset, shape) in [
                (0, "ii7", 2, [0, 3, 7, 10]),
                (0, "IVmaj7", 5, [0, 4, 7, 11]),
                (0, "V7", 7, [0, 4, 7, 10]),
                (1, "iv7", 5, [0, 3, 7, 10]),
                (1, "V7", 7, [0, 4, 7, 10]),
            ] {
                let key = key_of(root, mode);
                let pc = (root + offset) % 12;
                let label = format!("{name} · {}", ROOTS[pc]);
                let notes = shape.map(|iv| 60 + pc as u8 + iv);
                assert!(
                    chords(&key).iter().any(|(n, v)| *n == label && *v == notes),
                    "{key} {label}"
                );
            }
        }
    }

    #[test]
    fn spell_names_a_minor_seventh() {
        assert_eq!(spell(&[57, 60, 64, 67]), "Am7");
    }
}

#[cfg(test)]
mod scale_tests {
    use super::*;

    #[test]
    fn scale_rows_and_drag_targets_respect_key_and_midi_range() {
        assert_eq!(key_rows("Dm"), vec![1, 0, 2, 0, 1, 1, 0, 1, 0, 1, 1, 0]);
        assert_eq!(snap_pitch("Dm", 63, 0, 127), 62);
        assert_eq!(snap_pitch("Dm", 63, 63, 127), 64);
        assert_eq!(snap_pitch("C", 127, 0, 127), 127);
    }

    #[test]
    fn scale_kinds_parse_and_round_trip() {
        assert_eq!(split_key("Am"), (9, 1));
        assert_eq!(split_key("F#"), (6, 0));
        assert_eq!(split_key("D dor"), (2, 4));
        assert_eq!(split_key("Em pent"), (4, 9));
        assert_eq!(split_key("C mix"), (0, 7));
        for root in 0..12 {
            for kind in 0..SCALES.len() {
                assert_eq!(
                    split_key(&key_of(root, kind)),
                    (root as i32, kind),
                    "{}",
                    key_of(root, kind)
                );
            }
        }
        let rows = key_rows("D dor");
        assert_eq!((rows[11], rows[10]), (1, 0));
        assert_eq!(key_rows("Am blues").iter().filter(|&&r| r > 0).count(), 6);
        assert_eq!(key_title("A dor"), "A · дорийский");
        let dor = chords("D dor");
        assert_eq!(dor[3].0, "IV · G", "в дорийском IV мажорная: {dor:?}");
    }
}
