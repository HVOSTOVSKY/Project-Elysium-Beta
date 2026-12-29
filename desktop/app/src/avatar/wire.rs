use super::{Input, viseme};

pub(super) fn parse(line: &str) -> Option<(bool, Input, &str)> {
    let p: Vec<&str> = line.splitn(14, '|').collect();
    if matches!(p.len(), 7 | 11 | 13 | 14) {
        let f = |x: &str| {
            x.parse::<f32>()
                .ok()
                .filter(|v| v.is_finite())
                .unwrap_or(0.0)
                .clamp(-1.0, 1.0)
        };
        let w = |x: &str| {
            x.parse::<f32>()
                .ok()
                .filter(|v| v.is_finite())
                .unwrap_or(0.0)
                .clamp(0.0, 1.0)
        };
        let vowel = if p.len() >= 11 {
            match p[7] {
                "a" => viseme::Vowel::A,
                "i" => viseme::Vowel::I,
                "u" => viseme::Vowel::U,
                "e" => viseme::Vowel::E,
                "o" => viseme::Vowel::O,
                "v_fv" => viseme::Vowel::Fv,
                "v_l" => viseme::Vowel::L,
                "v_sz" => viseme::Vowel::Sz,
                _ => viseme::Vowel::None,
            }
        } else {
            viseme::Vowel::None
        };
        let input = Input {
            body: p
                .get(13)
                .and_then(|s| serde_json::from_str(s).ok())
                .unwrap_or_default(),
            speaking: p[1] == "1",
            thinking: p[2] == "1",
            playing: p.len() >= 13 && p[11] == "1",
            busy: p.len() >= 13 && p[12] == "1",
            mouth: viseme::Frame {
                vowel,
                open: if p.len() >= 11 { w(p[8]) } else { 0.0 },
                small: if p.len() >= 11 { w(p[9]) } else { 0.0 },
                close: if p.len() >= 11 { w(p[10]) } else { 0.0 },
            },
            look: (f(p[3]), f(p[4])),
            emotion: p[5].to_string(),
        };

        return Some((p[0] == "1", input, p[6]));
    }
    None
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn mouth_survives_busy_packet() {
        let old = "1|1|0|0|0|soft|wave|i|0.75|0.2|0.1";
        let m = parse(old).unwrap().1.mouth;
        assert_eq!(m.vowel, viseme::Vowel::I);
        let (_, input, gesture) = parse("1|1|0|0|0|soft|wave|i|0.75|0.2|0.1|1|1").unwrap();
        assert!(input.busy && input.playing);
        assert_eq!(gesture, "wave");
        assert_eq!(m, input.mouth);
    }
}
