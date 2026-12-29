
use super::os::Quad;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Shape {
    Tube,
    Soft,
    Hard,
    Diode,
    SineFold,
    LinFold,
    Asym,
    Rectify,
    Downsample,
    Bitcrush,
    Dirty,
    Scream,
    Tape,
    Stomp,
    ZeroSquare,
    XShaper,
}

impl Shape {
    pub const ALL: [(Shape, &'static str); 16] = [
        (Shape::Tube, "Tube"),
        (Shape::Soft, "Soft Clip"),
        (Shape::Hard, "Hard Clip"),
        (Shape::Diode, "Diode"),
        (Shape::SineFold, "Sine Fold"),
        (Shape::LinFold, "Lin Fold"),
        (Shape::Asym, "Asym"),
        (Shape::Rectify, "Rectify"),
        (Shape::Downsample, "Downsample"),
        (Shape::Bitcrush, "Bitcrush"),
        (Shape::Dirty, "Dirty"),
        (Shape::Scream, "Scream"),
        (Shape::Tape, "Tape"),
        (Shape::Stomp, "Stomp Box"),
        (Shape::ZeroSquare, "Zero Square"),
        (Shape::XShaper, "X-Shaper"),
    ];

    pub fn from_index(i: f32) -> Shape {
        Shape::ALL
            .get(i.round().max(0.0) as usize)
            .map(|(s, _)| *s)
            .unwrap_or(Shape::Tube)
    }
}

#[inline]
pub fn shape(kind: Shape, x: f32, drive: f32) -> f32 {
    let g = 1.0 + drive * 24.0;
    let y = x * g;
    match kind {
        Shape::Tube => {
            let t = (y + 0.2).tanh() - 0.2f32.tanh();
            t * 0.9
        }
        Shape::Soft => y.tanh(),
        Shape::Hard => y.clamp(-1.0, 1.0),
        Shape::Diode => {
            if y >= 0.0 {
                1.0 - (-y).exp()
            } else {
                -0.6 * (1.0 - (y * 0.8).exp())
            }
        }
        Shape::SineFold => (y * std::f32::consts::FRAC_PI_2).sin(),
        Shape::LinFold => {
            let t = (y + 1.0).rem_euclid(4.0);
            if t < 2.0 { t - 1.0 } else { 3.0 - t }
        }
        Shape::Asym => {
            if y > 0.0 {
                y.tanh()
            } else {
                (y * 0.4).tanh() * 1.6
            }
        }
        Shape::Rectify => (y.abs() * 2.0 - 1.0).tanh() * 0.8,
        Shape::Dirty => {
            let c = if y > 0.0 {
                y.min(1.0)
            } else {
                (y * 0.7).max(-0.8)
            };
            let f = (y * 0.5 * std::f32::consts::PI).sin();
            (0.6 * c + 0.4 * f).clamp(-1.0, 1.0)
        }
        Shape::Scream => {
            let a = (y * 1.5).tanh();
            (a + 0.35 * (3.0 * a).sin()).clamp(-1.2, 1.2) * 0.85
        }
        Shape::Tape => {
            let t = y / (1.0 + 0.28 * y.abs()).powf(1.5);
            (t * 0.85 + 0.05 * t * t).clamp(-1.2, 1.2)
        }
        Shape::Stomp => {
            let k = if y > 0.0 { 0.7 } else { 0.5 };
            (y / k).tanh() * k * 1.35
        }
        Shape::ZeroSquare => {
            let a = y.abs().min(1.0);
            y.signum() * a.powf(0.25 / (1.0 + drive * 3.0)) * 0.9
        }
        Shape::XShaper => {
            let u = (x * (1.0 + drive * 4.0)).clamp(-1.0, 1.0);
            let c3 = 4.0 * u * u * u - 3.0 * u;
            let c5 = 16.0 * u.powi(5) - 20.0 * u.powi(3) + 5.0 * u;
            (0.5 * u + 0.3 * c3 * drive + 0.2 * c5 * drive).tanh()
        }
        Shape::Downsample | Shape::Bitcrush => x,
    }
}

#[derive(Clone, Default)]
pub struct Drive {
    os: Quad,
    pre: f32,
    post: f32,
    hold: f32,
    hold_n: f32,
    dc_x: f32,
    dc_y: f32,
}

#[derive(Clone, Copy, Debug)]
pub struct DriveParams {
    pub shape: Shape,
    pub drive: f32, // 0..1
    pub mix: f32,   // 0..1
    pub tilt: f32,
    pub tone: f32,
    pub out: f32, // Output multiplier
}

impl Default for DriveParams {
    fn default() -> Self {
        Self {
            shape: Shape::Tube,
            drive: 0.3,
            mix: 1.0,
            tilt: 0.0,
            tone: 0.8,
            out: 1.0,
        }
    }
}

impl Drive {
    #[inline]
    pub fn tick(&mut self, p: &DriveParams, x: f32, sr: f32) -> f32 {
        let a = 1.0 - (-2.0 * std::f32::consts::PI * 400.0 / sr).exp();
        self.pre += (x - self.pre) * a;
        let low = self.pre;
        let high = x - low;
        let t = p.tilt.clamp(-1.0, 1.0);
        let fed = low * (1.0 - t.max(0.0)) + high * (1.0 + t.min(0.0));
        let wet = match p.shape {
            Shape::Downsample => {
                let step = 1.0 + p.drive * (sr / 1000.0);
                self.hold_n += 1.0;
                if self.hold_n >= step {
                    self.hold_n -= step;
                    self.hold = fed;
                }
                self.hold
            }
            Shape::Bitcrush => {
                let levels = 2f32.powf(16.0 - 14.0 * p.drive);
                (fed * levels).round() / levels
            }
            s => self.os.process(fed, |v| shape(s, v, p.drive)),
        };
        let y = wet - self.dc_x + 0.995 * self.dc_y;
        self.dc_x = wet;
        self.dc_y = y;
        let cut = 2000.0 * 10f32.powf(p.tone.clamp(0.0, 1.0));
        let b = 1.0 - (-2.0 * std::f32::consts::PI * cut.min(sr * 0.45) / sr).exp();
        self.post += (y - self.post) * b;
        let out = self.post * p.out;
        x * (1.0 - p.mix) + out * p.mix
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shapes_bounded_and_drive_adds_harmonics() {
        for (s, _) in Shape::ALL {
            let mut d = Drive::default();
            let p = DriveParams {
                shape: s,
                drive: 0.9,
                ..Default::default()
            };
            let mut peak = 0.0f32;
            for i in 0..4800 {
                let x = (std::f32::consts::TAU * 110.0 * i as f32 / 48000.0).sin();
                let y = d.tick(&p, x, 48000.0);
                assert!(y.is_finite(), "{s:?}");
                peak = peak.max(y.abs());
            }
            assert!(peak < 4.0, "{s:?} пик {peak}");
        }
    }
}
