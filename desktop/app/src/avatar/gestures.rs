use super::math::Q;
use base64::Engine;
use serde::Deserialize;
use std::collections::HashMap;
use std::path::Path;

#[derive(Deserialize)]
struct Packed {
    fps: f32,
    n: usize,
    bones: Vec<(String, u8)>,
    data: String,
}

pub struct Clip {
    name: &'static str,
    fps: f32,
    duration: f32,
    tracks: HashMap<String, Vec<Q>>,
}

const CLIPS: [&str; 22] = [
    "iris_paint",
    "iris_keys",
    "iris_idea",
    "iris_beat",
    "heart_bow",
    "heart_cheek",
    "heart_idle",
    "heart_nod",
    "heart_peek",
    "heart_phone",
    "heart_read",
    "heart_sip",
    "heart_sit",
    "heart_stretch",
    "heart_sway",
    "heart_talk",
    "heart_think",
    "heart_tilt",
    "heart_walk",
    "heart_wave",
    "heart_yawn",
    "f_wave",
];

const AMBIENT: [&str; 1] = ["heart_sway"];
const TRANSITION: f32 = 1.2;

pub fn blend(a: Q, b: Q, weight: f32) -> Q {
    let dot: f32 = a.iter().zip(b).map(|(a, b)| a * b).sum();
    let sign = if dot < 0.0 { -1.0 } else { 1.0 };
    let q: Q = std::array::from_fn(|i| a[i] * (1.0 - weight) + b[i] * weight * sign);
    let length = q.iter().map(|c| c * c).sum::<f32>().sqrt().max(1e-8);
    q.map(|c| c / length)
}

impl Clip {
    fn unpack(p: Packed) -> Option<Self> {
        if !(2..=3600).contains(&p.n) || !(1.0..=120.0).contains(&p.fps) {
            return None;
        }
        let bytes = base64::engine::general_purpose::STANDARD
            .decode(p.data)
            .ok()?;
        let mut rest = bytes.as_slice();
        let mut tracks = HashMap::new();
        for (name, moving) in p.bones {
            let frames = if moving == 0 { 1 } else { p.n };
            let (track, tail) = rest.split_at_checked(frames * 8)?;
            let keys = track
                .as_chunks::<8>()
                .0
                .iter()
                .map(|s| {
                    std::array::from_fn(|i| {
                        i16::from_le_bytes([s[2 * i], s[2 * i + 1]]) as f32 / 32767.0
                    })
                })
                .collect();
            tracks.insert(name, keys);
            rest = tail;
        }
        (rest.len() == p.n * 6).then_some(Self {
            name: "",
            fps: p.fps,
            duration: (p.n - 1) as f32 / p.fps,
            tracks,
        })
    }

    pub fn sample(&self, bone: &str, time: f32) -> Option<Q> {
        let track = self.tracks.get(bone)?;
        let frame = (time * self.fps).clamp(0.0, (track.len() - 1) as f32);
        Some(blend(
            track[frame.floor() as usize],
            track[frame.ceil() as usize],
            frame.fract(),
        ))
    }

    pub(super) fn is_ambient(&self) -> bool {
        AMBIENT.contains(&self.name)
    }

    pub(super) fn portrait_factor(&self, bone: &str) -> f32 {
        if !matches!(self.name, "heart_peek" | "heart_sit") {
            return 1.0;
        }
        match bone {
            "spine" => 0.55,
            "chest" => 0.5,
            "upperChest" => 0.45,
            "neck" => 0.3,
            "head" => 0.75,
            _ => 1.0,
        }
    }
}

#[derive(Clone, Copy, Debug, Default, Eq, PartialEq)]
pub enum Mode {
    #[default]
    Idle,
    Speaking,
    Thinking,
    Playing,
    Working,
}

#[derive(Default)]
pub struct Player {
    clips: HashMap<String, Clip>,
    next: usize,
    active: Option<&'static str>,
    mode: Mode,
    elapsed: f32,
    pause: f32,
    ending: bool,
    weight: f32,
}

impl Player {
    pub fn load(path: &Path) -> Self {
        let mut player = Self {
            pause: 2.0,
            ..Self::default()
        };
        let Ok(text) = std::fs::read_to_string(path) else {
            return player;
        };
        let Some((_, body)) = text.split_once("export default ") else {
            return player;
        };
        let Ok(mut bank) = serde_json::from_str::<HashMap<String, serde_json::Value>>(
            body.trim().trim_end_matches(';'),
        ) else {
            return player;
        };
        for key in CLIPS {
            if let Some(mut c) = bank
                .remove(key)
                .and_then(|v| serde_json::from_value(v).ok())
                .and_then(Clip::unpack)
            {
                c.name = key;
                player.clips.insert(key.to_string(), c);
            }
        }
        player
    }

    fn start(&mut self, mode: Mode) -> bool {
        let name = match mode {
            Mode::Speaking => "heart_talk",
            Mode::Thinking => "heart_think",
            Mode::Playing => "heart_peek",
            Mode::Working => "heart_read",
            Mode::Idle => {
                let mut found = None;
                for _ in 0..AMBIENT.len() {
                    let candidate = AMBIENT[self.next % AMBIENT.len()];
                    self.next += 1;
                    if self.clips.contains_key(candidate) {
                        found = Some(candidate);
                        break;
                    }
                }
                let Some(name) = found else {
                    return false;
                };
                name
            }
        };
        if !self.clips.contains_key(name) {
            return false;
        }
        self.active = Some(name);
        self.mode = mode;
        self.elapsed = 0.0;
        self.ending = false;
        self.weight = 0.0;
        true
    }

    pub fn trigger(&mut self, name: &str) -> bool {
        let wanted = name.strip_prefix("heart_").unwrap_or(name);
        let Some(clip) = CLIPS
            .iter()
            .copied()
            .find(|clip| *clip == wanted || clip.strip_prefix("heart_") == Some(wanted))
        else {
            return false;
        };
        if !self.clips.contains_key(clip) {
            return false;
        }
        self.active = Some(clip);
        self.mode = Mode::Idle;
        self.elapsed = 0.0;
        self.pause = 0.0;
        self.ending = false;
        self.weight = 0.0;
        true
    }

    pub fn directed(&self, body: &super::command::Body, now: f64) -> Option<(&Clip, f32, f32)> {
        let layers = &body.layers;
        let cue = &layers.gesture;
        if cue.weight(now) > 0. {
            let clip = self.clips.get(&format!("heart_{}", cue.name))?;
            let time = (now - cue.at) as f32;
            if time < clip.duration {
                return Some((
                    clip,
                    time,
                    cue.weight(now) * ((clip.duration - time) / 0.3).clamp(0., 1.),
                ));
            }
        }
        let cue = &layers.scene;
        let (key, alt) = match cue.name.as_str() {
            "paint" => ("iris_paint", "heart_read"),
            "compose" | "write" => ("iris_keys", "heart_think"),
            "edit" => ("heart_read", "heart_think"),
            "idea" => ("iris_idea", "heart_nod"),
            "reflect" => ("heart_think", "heart_tilt"),
            "listen" => ("iris_beat", "heart_sway"),
            _ => return None,
        };
        let clip = self.clips.get(key).or_else(|| self.clips.get(alt))?;
        let time = if clip.name == "iris_beat"
            && let Some(b) = body.beat(now)
        {
            b * clip.duration / 8.
        } else {
            ((now - cue.at) as f32).rem_euclid(clip.duration)
        };
        (cue.weight(now) > 0.).then_some((clip, time, cue.weight(now) * 0.86))
    }

    pub fn tick(&mut self, dt: f32, requested: Mode) -> Option<(&Clip, f32, f32)> {
        let dt = dt.min(0.1);
        if self.active.is_none() {
            if requested == Mode::Idle && self.pause > 0.0 {
                self.pause = (self.pause - dt).max(0.0);
                return None;
            }
            if !self.start(requested) {
                return None;
            }
        }

        self.ending |= self.mode != requested;
        let duration = self.clips.get(self.active?)?.duration;
        if self.ending {
            self.weight = (self.weight - dt / TRANSITION).max(0.0);
        } else {
            self.elapsed += dt;
            if self.mode == Mode::Idle {
                self.weight =
                    (self.elapsed.min(duration - self.elapsed) / TRANSITION).clamp(0.0, 1.0);
                self.weight = self.weight * self.weight * (3.0 - 2.0 * self.weight);
                self.ending = self.elapsed >= duration;
            } else {
                self.weight = (self.weight + dt / TRANSITION).min(1.0);
                if self.elapsed >= duration {
                    self.elapsed %= duration;
                }
            }
        }

        if self.weight <= 0.0 {
            let previous = self.mode;
            self.active = None;
            self.elapsed = 0.0;
            self.ending = false;
            self.pause = if requested == Mode::Idle {
                if previous == Mode::Idle { 18.0 } else { 2.0 }
            } else {
                0.0
            };
            return None;
        }
        let clip = self.clips.get(self.active?)?;
        Some((clip, self.elapsed, self.weight))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn constant_and_animated_tracks_crossfade_and_release_after_speech() {
        let identity = [0i16, 0, 0, 32767];
        let rotated = [0i16, 23170, 0, 23170];
        let mut bytes = Vec::new();
        for q in [identity, identity, rotated] {
            for component in q {
                bytes.extend(component.to_le_bytes());
            }
        }
        bytes.extend([0; 12]);
        let clip = Clip::unpack(Packed {
            fps: 1.0,
            n: 2,
            bones: vec![("neck".into(), 0), ("head".into(), 1)],
            data: base64::engine::general_purpose::STANDARD.encode(bytes),
        })
        .unwrap();
        let mut player = Player {
            clips: HashMap::from([("heart_talk".into(), clip)]),
            ..Player::default()
        };
        for _ in 0..14 {
            player.tick(0.1, Mode::Speaking);
        }
        let (clip, time, weight) = player.tick(0.1, Mode::Speaking).unwrap();
        assert_eq!(weight, 1.0);
        assert_eq!(clip.sample("neck", time).unwrap(), [0., 0., 0., 1.]);
        assert!(clip.sample("head", time).unwrap()[1] > 0.3);
        for _ in 0..13 {
            player.tick(0.1, Mode::Idle);
        }
        assert!(player.tick(0.1, Mode::Idle).is_none());
        assert!((1.8..=2.0).contains(&player.pause));
        assert!(player.trigger("talk"));
        assert!(!player.trigger("unknown"));
    }

    #[test]
    fn play_and_work_modes_use_real_activity_clips() {
        let clip = Clip::unpack(Packed {
            fps: 1.0,
            n: 2,
            bones: vec![("neck".into(), 0)],
            data: base64::engine::general_purpose::STANDARD.encode([0; 20]),
        })
        .unwrap();
        let mut player = Player {
            clips: HashMap::from([
                ("heart_peek".into(), clip),
                (
                    "heart_read".into(),
                    Clip::unpack(Packed {
                        fps: 1.0,
                        n: 2,
                        bones: vec![("neck".into(), 0)],
                        data: base64::engine::general_purpose::STANDARD.encode([0; 20]),
                    })
                    .unwrap(),
                ),
                (
                    "heart_talk".into(),
                    Clip::unpack(Packed {
                        fps: 1.0,
                        n: 2,
                        bones: vec![("neck".into(), 0)],
                        data: base64::engine::general_purpose::STANDARD.encode([0; 20]),
                    })
                    .unwrap(),
                ),
            ]),
            ..Player::default()
        };
        assert!(player.start(Mode::Playing));
        assert_eq!(player.active, Some("heart_peek"));
        assert!(player.start(Mode::Working));
        assert_eq!(player.active, Some("heart_read"));
        assert!(player.start(Mode::Speaking));
        assert_eq!(player.active, Some("heart_talk"));
    }

    #[test]
    fn ambient_is_slow_and_never_uses_peek() {
        const { assert!(TRANSITION >= 1.0) };
        assert!(!AMBIENT.contains(&"heart_peek"));
        assert!(AMBIENT.len() <= 4);
        assert!(CLIPS.contains(&"f_wave"));
        assert_eq!(AMBIENT, ["heart_sway"]);
    }

    fn packed_clip(name: &'static str, tracks: [(&'static str, Q); 5]) -> Clip {
        let mut data = Vec::new();
        let bones = tracks
            .into_iter()
            .map(|(bone, q)| {
                for value in q {
                    data.extend(((value * 32767.0).round() as i16).to_le_bytes());
                }
                (bone.to_string(), 0)
            })
            .collect();
        data.extend([0; 12]);
        let mut clip = Clip::unpack(Packed {
            fps: 30.0,
            n: 2,
            bones,
            data: base64::engine::general_purpose::STANDARD.encode(data),
        })
        .unwrap();
        clip.name = name;
        clip
    }

    fn five_bone_model() -> crate::avatar::vrm::Model {
        let roles = ["spine", "chest", "upperChest", "neck", "head"];
        let nodes = roles
            .iter()
            .enumerate()
            .map(|(i, role)| crate::avatar::vrm::Node {
                name: role.to_string(),
                t: [0.0, 0.1, 0.0],
                r: [0.0, 0.0, 0.0, 1.0],
                s: [1.0; 3],
                children: if i < 4 { vec![i + 1] } else { vec![] },
                mesh: None,
                skin: None,
            })
            .collect();
        crate::avatar::vrm::Model {
            nodes,
            roots: vec![0],
            meshes: vec![],
            skins: vec![],
            materials: vec![],
            images: vec![],
            bones: roles
                .into_iter()
                .enumerate()
                .map(|(i, role)| (role.to_string(), i))
                .collect(),
            shapes: HashMap::new(),
            springs: vec![],
            collider_groups: vec![],
        }
    }

    fn head_degrees(clip: &Clip) -> f32 {
        let model = five_bone_model();
        let rig = crate::avatar::rig(&model);
        let pose = crate::avatar::pose(
            &model,
            &rig,
            0.0,
            &crate::avatar::Input::default(),
            (0.0, 0.0),
            1.0,
            Some((clip, 0.0, 1.0)),
        );
        let head = pose[4];
        let cosine = ((head[0] + head[5] + head[10] - 1.0) / 2.0).clamp(-1.0, 1.0);
        cosine.acos().to_degrees()
    }

    fn check_portrait_limit(name: &'static str, tracks: [(&'static str, Q); 5]) {
        let mut clip = packed_clip("", tracks);
        let before = head_degrees(&clip);
        assert!(
            before > 75.0,
            "{name}: исходный кадр не воспроизводится: {before:.2}°"
        );
        clip.name = name;
        let after = head_degrees(&clip);
        assert!(after < 60.0, "{name}: голова всё ещё уходит на {after:.2}°");
    }

    #[test]
    fn peek_keeps_the_face_inside_the_portrait() {
        check_portrait_limit(
            "heart_peek",
            [
                ("spine", [-0.03295999, 0.13116855, 0.05197302, 0.9894406]),
                ("chest", [0.122013, -0.00042725913, 0.04837184, 0.99133277]),
                (
                    "upperChest",
                    [0.192_602_3, 0.07742546, 0.1015656, 0.9729301],
                ),
                ("neck", [-0.03274636, 0.44923246, 0.05130161, 0.8913541]),
                ("head", [-0.06692709, 0.0614948, 0.12076174, 0.988525]),
            ],
        );
    }

    #[test]
    fn sit_keeps_the_face_inside_the_portrait() {
        check_portrait_limit(
            "heart_sit",
            [
                ("spine", [-0.04275643, 0.0, 0.0, 0.9990844]),
                ("chest", [0.161_076_7, 0.0, 0.0, 0.9869381]),
                (
                    "upperChest",
                    [0.35544908, -0.0003357036, 0.0025330363, 0.9346904],
                ),
                ("neck", [0.0555742, 0.01528977, 0.001617481, 0.9983215]),
                ("head", [0.12018189, -0.00039674062, 0.03292947, 0.9922178]),
            ],
        );
    }
}
