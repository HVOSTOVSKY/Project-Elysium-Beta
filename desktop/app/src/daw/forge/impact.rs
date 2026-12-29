#[path = "split.rs"]
mod split;
use std::f32::consts::TAU;

#[derive(Clone, Copy, Debug, Default)]
pub struct Params {
    pub model: u8,
    pub blend: f32,
    pub impact: f32,
    pub ratio: f32,
    pub speed: f32,
    pub travel: f32,
    pub ring: f32,
    pub chop: f32,
    pub body: f32,
    pub air: f32,
    pub detail: f32,
}

#[derive(Clone, Copy, Default)]
struct Band {
    low: f32,
    band: f32,
}

impl Band {
    fn run(&mut self, x: f32, hz: f32, damping: f32, sr: f32) -> f32 {
        let g = (std::f32::consts::PI * (hz / sr).clamp(0.0001, 0.18)).tan();
        let bp = (self.band + g * (x - self.low)) / (1. + g * (g + damping));
        let lp = self.low + g * bp;
        self.band = 2. * bp - self.band;
        self.low = 2. * lp - self.low;
        bp * damping
    }
}

#[derive(Default)]
pub struct State {
    phase: f32,
    mod1: f32,
    mod2: f32,
    clock: f32,
    overtone: f32,
    age: f32,
    noise: u32,
    low: f32,
    edge: f32,
    smear: f32,
    air: f32,
    diffuse: [f32; 3],
    banks: [Band; 3],
}

impl State {
    pub fn reset(&mut self) {
        *self = Self {
            noise: 0x7f4a7c15,
            ..Self::default()
        };
    }
    #[inline]
    pub fn tick(
        &mut self,
        p: &Params,
        hz: f32,
        sr: f32,
        bpm: f32,
        velocity: f32,
        input: f32,
    ) -> (f32, f32) {
        if p.model >= 9 {
            return self.split(p, hz, sr, bpm, velocity, input);
        }
        let dt = 1. / sr;
        let root = hz.clamp(16., sr * 0.045);
        let cycle = self.clock;
        let attack = (-self.age * 105.).exp();
        let strike = (-self.age * 27.).exp() * p.impact * velocity;
        self.age = (self.age + dt).min(10.);
        self.clock = (cycle + dt * bpm * p.speed / 60.).fract();
        let sweep = 0.5 - 0.5 * (TAU * cycle).cos();
        let contour = match p.model {
            1 | 4 => (-cycle * 7.).exp(),
            2 => (1. - cycle).powi(3),
            3 => sweep,
            5 => 0.5 + 0.5 * (TAU * (cycle + 0.13 * (TAU * cycle * 2.).sin())).sin(),
            6 => cycle * cycle,
            7 => 1. - sweep,
            _ => 0.5 + 0.5 * (TAU * (cycle * 2. + 0.17 * sweep)).cos(),
        };
        let travel = contour * p.travel;
        let f = root * dt;
        self.phase = (self.phase + f * (1. + attack * p.impact * 2.8)).fract();
        self.mod1 = (self.mod1 + f * (p.ratio + 0.035 * travel)).fract();
        self.mod2 = (self.mod2 + f * (p.ratio * 1.5 + 0.5 + 0.04 * p.ring)).fract();
        let a = TAU * self.phase;
        let b = (TAU * self.mod1).sin();
        let c = (TAU * self.mod2).sin();
        let w = 1.4 + travel * 6.5 + 4. * strike;
        let body = match p.model {
            1 => (2. * a + w * (TAU * self.mod1 + c * 2.4).sin()).sin(),
            2 => ((a + b * w).sin() * 4.7).tanh() * (0.72 + 0.28 * c),
            3 => (a * 2. + w * b + input * 1.4).sin() + 0.46 * (a * 3. + c * 2.7).cos(),
            4 => (a * 3. + w * c).sin() * (b * 3.8).tanh(),
            5 => (a + 2.1 * (a * 2. + travel * 3.).sin() + w * b).sin(),
            6 => ((a * 4. + b * 1.7).sin() * w + 1.2 * c).sin(),
            7 => (a * 2. + c * 1.4).sin() * (0.6 + 0.4 * b) + 0.5 * (a * 4. + b * w).sin(),
            _ => (input * w * 1.6 + 2.7 * b + 1.4 * (a + w * c).cos()).sin(),
        };
        self.noise = self.noise.wrapping_mul(1664525).wrapping_add(1013904223);
        let grit = self.noise as i32 as f32 / 2147483648.;
        let hit = strike * (0.52 * grit + 0.65 * (a * 11. + c * 4.).sin());
        let teeth = (a * 13. + b * 6. + c * 2. + body * (3. + 6. * travel)).sin();
        let bite = if matches!(p.model, 2 | 3 | 7) {
            0.39
        } else {
            0.19
        };
        let hz = (root * 24.).clamp(1800., 4050.);
        self.overtone = (self.overtone + dt * hz * (1. + 0.16 * travel)).fract();
        let carrier = (self.overtone * TAU + 3. * b + 2.5 * teeth + 4. * travel).sin();
        let edge = teeth * (0.26 + 0.27 * travel) + grit * 0.057 + carrier * bite;
        let feed = body + hit + 0.24 * input + edge;
        let q = 0.56 - 0.43 * p.ring;
        let centre = [370., 680., 260., 510., 380., 840., 230., 460.][p.model as usize - 1];
        let one = self.banks[0].run(feed, centre * (1. + 2.9 * travel) + root * 1.3, q, sr);
        let two = self.banks[1].run(feed, 2700. - 1520. * travel + 3. * root, q * 0.83, sr);
        let air = self.banks[2].run(feed, 3700. + 2300. * travel, 0.46, sr);
        let gate = 1. - p.chop * (1. - contour).powi(2);
        let raw = (0.24 * body + one * 1.24 + two * 1.12 + air * 0.53 + hit) * gate;
        self.low += (raw - self.low) * (TAU * 152. / sr).min(1.);
        self.edge += (edge - self.edge) * (TAU * 1450. / sr).min(1.);
        let top = edge - self.edge;
        let mid = ((raw - self.low + top * gate * 1.37) * 1.5).tanh() * 0.61;
        let spread = top + 0.56 * air - 0.32 * two;
        self.smear += (spread - self.smear) * (TAU * 2700. / sr).min(1.);
        let side = (spread - 2. * self.smear) * 0.87 * gate;
        (mid + side, mid - side)
    }
}
