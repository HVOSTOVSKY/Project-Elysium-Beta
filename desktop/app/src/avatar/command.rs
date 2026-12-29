use serde::{Deserialize, Serialize};
use std::sync::Mutex;
use std::time::{Duration, SystemTime, UNIX_EPOCH};

#[derive(Clone, Default, Deserialize, Serialize, Debug)]
#[serde(default)]
pub struct Cue {
    pub name: String,
    pub at: f64,
    pub duration: f32,
    pub strength: f32,
    pub x: f32,
    pub y: f32,
}
#[derive(Clone, Default, Deserialize, Serialize, Debug)]
#[serde(default)]
pub struct Layers {
    pub pose: Cue,
    pub gaze: Cue,
    pub expression: Cue,
    pub gesture: Cue,
    pub aura: Cue,
    pub scene: Cue,
}
#[derive(Clone, Default, Deserialize, Serialize, Debug)]
pub struct Transport {
    pub beat: f64,
    pub bpm: f64,
    pub at: f64,
}
#[derive(Clone, Default, Deserialize, Serialize, Debug)]
#[serde(default)]
pub struct Body {
    pub layers: Layers,
    pub transport: Option<Transport>,
}

static BODY: Mutex<Option<Body>> = Mutex::new(None);
static DAW: Mutex<Option<Transport>> = Mutex::new(None);

pub(super) fn now() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs_f64()
}

pub fn clock(playing: bool, beat: f64, bpm: f64) {
    *DAW.lock().unwrap() =
        (playing && beat.is_finite() && bpm > 0. && bpm.is_finite()).then(|| Transport {
            beat,
            bpm,
            at: now(),
        });
}

pub(crate) fn poll() {
    std::thread::spawn(|| {
        let client = crate::daemon::Client::active();
        let mut sent = false;
        loop {
            let clock = DAW.lock().unwrap().clone().filter(|v| now() - v.at < 0.6);
            if let Some(v) = clock {
                let _ = client.post(
                    "/api/avatar/transport",
                    serde_json::json!({"beat":v.beat,"bpm":v.bpm}),
                );
                sent = true;
            } else if sent {
                let _ = client.post("/api/avatar/transport", serde_json::json!({"stop":true}));
                sent = false;
            }
            let active = super::ACTIVE.load(std::sync::atomic::Ordering::Relaxed);
            if active
                && let Ok(data) = client.get("/api/avatar/layers")
                && data["version"] == 1
                && let Ok(body) = serde_json::from_value(data)
            {
                *BODY.lock().unwrap() = Some(body);
            }
            std::thread::sleep(Duration::from_millis(if active || sent {
                180
            } else {
                450
            }));
        }
    });
}

pub(super) fn packet() -> String {
    let mut body = BODY.lock().unwrap().clone().unwrap_or_default();
    if let Some(clock) = DAW.lock().unwrap().clone().filter(|v| now() - v.at < 0.6) {
        body.transport = Some(clock);
    }
    serde_json::to_string(&body).unwrap_or_default()
}

impl Cue {
    pub fn weight(&self, now: f64) -> f32 {
        let age = (now - self.at) as f32;
        let d = self.duration.clamp(0., 60.);
        if !(0.0..d).contains(&age) {
            return 0.;
        }
        let a = (age.min(d - age) / (d * 0.32).min(0.35)).clamp(0., 1.);
        a * a * (3. - 2. * a) * self.strength.clamp(0., 1.)
    }
}
impl Body {
    pub fn beat(&self, now: f64) -> Option<f32> {
        let v = self.transport.as_ref()?;
        let delta = now - v.at;
        if !(0.0..1.5).contains(&delta) || !(1.0..=1000.0).contains(&v.bpm) {
            return None;
        }
        Some((v.beat + delta * v.bpm / 60.).rem_euclid(8.) as f32)
    }
    pub fn gaze(&self, now: f64, cursor: (f32, f32)) -> (f32, f32) {
        let g = &self.layers.gaze;
        let mut k = g.weight(now);
        let target = match g.name.as_str() {
            "point" => (g.x.clamp(-1., 1.), g.y.clamp(-1., 1.)),
            "studio" => (0.46, 0.38),
            "user" => (0., 0.),
            "cursor" => cursor,
            _ => {
                let scene = &self.layers.scene;
                if !matches!(scene.name.as_str(), "paint" | "compose" | "edit" | "write") {
                    return cursor;
                }
                k = scene.weight(now);
                (0.26, 0.4)
            }
        };
        (
            cursor.0 + (target.0 - cursor.0) * k,
            cursor.1 + (target.1 - cursor.1) * k,
        )
    }
    pub fn accent(&self, now: f64) -> [f32; 4] {
        let a = &self.layers.aura;
        let scene = &self.layers.scene;
        let mut k = a.weight(now);
        let color = match a.name.as_str() {
            "rose" => [1., 0.18, 0.38],
            "lilac" => [0.65, 0.33, 1.],
            "ice" => [0.12, 0.74, 1.],
            "off" if k > 0. => return [0.; 4],
            _ => [1., 0.66, 0.19],
        };
        k = k.max(scene.weight(now) * 0.32);
        if let Some(b) = self.beat(now) {
            k = k.max(0.25 + 0.75 * (-6. * b.fract()).exp());
        }
        [color[0], color[1], color[2], k]
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn independent_envelopes_and_clock_expire() {
        let body:Body=serde_json::from_str(r#"{"layers":{"gaze":{"name":"point","x":-0.8,"y":0.2,"duration":3,"strength":0.5,"at":10}},"transport":{"at":10,"beat":1,"bpm":120}}"#).unwrap();
        assert_eq!(body.gaze(10., (0., 0.)), (0., 0.));
        assert_eq!(body.gaze(11., (0., 0.)), (-0.4, 0.1));
        assert_eq!(body.gaze(13., (0., 0.)), (0., 0.));
        assert_eq!(body.beat(10.25), Some(1.5));
        assert_eq!(body.beat(12.), None);
        assert!(body.accent(10.)[3] > body.accent(10.25)[3]);
    }
}
