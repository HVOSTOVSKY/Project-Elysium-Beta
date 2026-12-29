
#[derive(Clone, Copy, Debug, Default, Eq, PartialEq)]
pub enum Vowel {
    A,
    I,
    U,
    E,
    O,
    Fv,
    Sz,
    L,
    #[default]
    None,
}

impl Vowel {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::A => "a",
            Self::I => "i",
            Self::U => "u",
            Self::E => "e",
            Self::O => "o",
            Self::Fv => "v_fv",
            Self::Sz => "v_sz",
            Self::L => "v_l",
            Self::None => "",
        }
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub struct Frame {
    pub vowel: Vowel,
    pub open: f32,
    pub small: f32,
    pub close: f32,
}

#[derive(Clone, Debug, Default)]
pub struct Clip {
    pub seconds: f32,
    frames: Vec<(f32, Frame)>,
}

fn phoneme(c: char) -> (Frame, f32) {
    if c == '\n' {
        return (
            Frame {
                close: 0.9,
                ..Frame::default()
            },
            0.8,
        );
    }
    if c.is_whitespace() {
        return (
            Frame {
                close: 0.45,
                ..Frame::default()
            },
            0.35,
        );
    }
    if c.is_ascii_punctuation() || "—…«»".contains(c) {
        return (
            Frame {
                close: 0.9,
                ..Frame::default()
            },
            1.2,
        );
    }
    let vowel = |v, open| {
        (
            Frame {
                vowel: v,
                open,
                ..Frame::default()
            },
            1.5,
        )
    };
    match c.to_lowercase().next().unwrap_or(c) {
        'а' | 'a' | 'я' => vowel(Vowel::A, 0.85),
        'э' | 'e' | 'е' => vowel(Vowel::E, 0.75),
        'и' | 'i' | 'ы' => vowel(Vowel::I, 0.65),
        'о' | 'o' | 'ё' => vowel(Vowel::O, 0.85),
        'у' | 'u' | 'ю' => vowel(Vowel::U, 0.8),
        'ф' | 'в' | 'f' | 'v' => (
            Frame {
                vowel: Vowel::Fv,
                open: 0.85,
                ..Frame::default()
            },
            0.75,
        ),
        'л' | 'l' => (
            Frame {
                vowel: Vowel::L,
                open: 0.8,
                ..Frame::default()
            },
            0.75,
        ),
        'м' | 'п' | 'б' | 'm' | 'p' | 'b' => (
            Frame {
                close: 0.85,
                ..Frame::default()
            },
            0.75,
        ),
        'с' | 'з' | 'ш' | 'щ' | 'ж' | 'ч' | 'ц' => (
            Frame {
                vowel: Vowel::Sz,
                open: 0.82,
                small: 0.65,
                ..Frame::default()
            },
            0.75,
        ),
        _ => (
            Frame {
                vowel: Vowel::E,
                open: 0.15,
                small: 0.25,
                close: 0.0,
            },
            0.75,
        ),
    }
}

pub fn compile(text: &str, seconds: f32) -> Clip {
    if !seconds.is_finite() || seconds <= 0.0 {
        return Clip::default();
    }
    let weighted: Vec<(Frame, f32)> = text.chars().map(phoneme).collect();
    let total: f32 = weighted.iter().map(|(_, weight)| weight).sum();
    let lead = seconds.min(0.06);
    let tail = seconds.min(0.1);
    let usable = seconds - lead - tail;
    if total <= 0.0 || usable <= 0.0 {
        return Clip {
            seconds,
            frames: vec![(seconds, Frame::default())],
        };
    }
    let mut frames = vec![(lead, Frame::default())];
    let mut elapsed = 0.0;
    for (frame, weight) in weighted {
        elapsed += weight;
        frames.push((lead + usable * elapsed / total, frame));
    }
    frames.push((seconds, Frame::default()));
    Clip { seconds, frames }
}

impl Clip {
    pub fn sample(&self, at: f32) -> Frame {
        if at <= 0.0 || at >= self.seconds {
            return Frame::default();
        }
        self.frames
            .iter()
            .find(|(end, _)| *end > at)
            .map(|(_, frame)| *frame)
            .unwrap_or_default()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn vowels_and_lip_closing_follow_the_audio_clock() {
        let clip = compile("Ама", 2.0);
        assert_eq!(clip.seconds, 2.0);
        assert_eq!(clip.sample(0.3).vowel, Vowel::A);
        assert!(clip.sample(0.3).open > 0.5);
        assert!(clip.sample(1.1).close > 0.5);
        assert_eq!(clip.sample(2.0), Frame::default());
    }

    #[test]
    fn sibilants_and_back_vowels_have_distinct_shapes() {
        let clip = compile("сок", 2.0);
        assert!(clip.sample(0.2).small > 0.4);
        assert_eq!(clip.sample(1.2).vowel, Vowel::O);
    }

    #[test]
    fn punctuation_pauses_instead_of_moving_the_mouth() {
        let clip = compile("А, Б", 2.0);
        assert!(clip.sample(0.8).close > 0.5);
        assert_eq!(clip.sample(0.8).vowel, Vowel::None);
    }

    #[test]
    fn empty_and_zero_length_audio_are_silent() {
        assert_eq!(compile("", 2.0).sample(0.5), Frame::default());
        assert_eq!(compile("А", 0.0).sample(0.0), Frame::default());
        assert_eq!(compile("А", -1.0).sample(0.1), Frame::default());
    }
}
