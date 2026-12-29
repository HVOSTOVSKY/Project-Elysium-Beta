use super::{Params, State, TAU};

impl State {
    pub(super) fn split(
        &mut self,
        p: &Params,
        hz: f32,
        sr: f32,
        bpm: f32,
        velocity: f32,
        input: f32,
    ) -> (f32, f32) {
        let dt = 1. / sr;
        let f = hz.clamp(16., sr * 0.04) * dt;
        let t = self.clock;
        self.clock = (t + dt * bpm * p.speed / 60.).fract();
        let hit = (-self.age * 53.).exp() * velocity * p.impact;
        self.age = (self.age + dt).min(10.);
        let arc = 0.5 - 0.5 * (TAU * t).cos();
        let fall = (1. - t).powi(3) * (t * 55.).min(1.);
        let bend = match p.model {
            9 | 13 | 16 => fall,
            10 | 15 => 1. - arc,
            12 | 17 => (0.5 + 0.5 * (TAU * (t + 0.14 * (2. * TAU * t).sin())).sin()).powi(2),
            14 => (arc * 3.).min(1.),
            18 => (1. - arc).powi(3),
            _ => arc,
        };
        let a = p.travel * bend;
        let q = 0.78 - p.ring * 0.64;
        self.phase = (self.phase + f * (1. + 1.6 * hit)).fract();
        self.mod1 = (self.mod1 + f * p.ratio).fract();
        self.mod2 = (self.mod2 + f * (1. + 0.018 * p.ring)).fract();
        let x = TAU * self.phase;
        let y = TAU * self.mod1;
        let z = TAU * self.mod2;
        let idx = (0.48 + 6.3 * a + 2.2 * hit).min(0.32 / (f * p.ratio));
        let fm = (x + idx * y.sin()).sin();
        let mut side = 0.;
        let body = match p.model {
            9 => {
                let punch = (3. * x + idx * (y + (0.85 + a) * (x * 5.).sin()).sin()).sin();
                let peak = self.banks[0].run(punch, 420. + a * 2450., q, sr);
                (0.53 * punch + 1.85 * peak) * (0.5 + 0.5 * bend)
            }
            10 => {
                let hollow = ((x.sin() + 0.33 * (3. * x).sin()) * (2. + a * 3.)).tanh();
                let tone = (y + 0.9 * x.sin()).sin();
                let pass = self.banks[0].run(hollow + tone * 0.6, 240. + a * 1190., q, sr);
                hollow * 0.34 + 1.7 * pass
            }
            11 => {
                let pair = (z + 1.7 * (2. * z).sin()).sin();
                let bass = (x + 1.7 * (x * 2.).sin()).sin();
                let sum = 0.48 * (bass + pair) + 0.28 * fm;
                side = 0.23 * (bass - pair);
                sum - self.banks[0].run(sum, 230. + a * 1280., q, sr)
            }
            12 => {
                let throat = (2.6 * (fm + 0.6 * input)).tanh();
                let low = self.banks[0].run(throat, 270. + 640. * a, q, sr);
                let high = self.banks[1].run(throat, 2240. - 1270. * a, q * 0.73, sr);
                0.12 * throat + 1.6 * low + 1.75 * high
            }
            13 => {
                let rubber = (x * 2. + (0.4 + 6. * a) * y.sin()).sin();
                let bp = self.banks[0].run(rubber, 370. + 2600. * a, q, sr);
                0.42 * rubber + 1.6 * bp
            }
            14 => {
                let twin = (z + (2. * z).sin() * a).sin();
                let chord = (x + 0.55 * (3. * x).sin()).sin() + 0.57 * y.sin() + 0.44 * twin;
                side = 0.26 * (twin - x.sin());
                0.48 * chord + self.banks[0].run(chord, 700. + a * 1200., q, sr)
            }
            15 => {
                let pulse = (3.4 * (x.sin() + 0.62 * (x * 2. + a * 4.).sin())).tanh();
                let notch = self.banks[0].run(pulse, 340. + 2080. * a, q, sr);
                0.78 * pulse - notch + 0.2 * fm
            }
            16 => {
                self.overtone = (self.overtone + f * (2. + a * 10.)).fract();
                let zap = (TAU * self.overtone + (0.7 + 2. * a) * y.sin()).sin();
                zap * (0.42 + 0.55 * bend)
            }
            17 => {
                let carrier = (3. * x + (1.7 + 2. * a) * input).sin();
                let fold = (carrier * (1.3 + 3.4 * a) + 0.85 * y.sin()).sin();
                0.52 * fold + 1.2 * self.banks[0].run(fold, 330. + a * 2930., q, sr)
            }
            18 => {
                let reed = (x + (2. + 2. * a) * (y + 0.55 * x.sin()).sin()).sin();
                let pluck = self.banks[0].run(reed, 530. + a * 2950., q, sr);
                0.45 * reed + 1.4 * pluck
            }
            19 => {
                let choir = (2. * z + a * y.sin()).sin();
                let mid = (2. * x + 2.5 * a * (x * 3.).sin()).sin();
                side = 0.24 * (mid - choir);
                0.36 * (mid + choir) + self.banks[0].run(mid + input, 650. + a * 1350., q, sr)
            }
            _ => (x + (0.08 + 0.42 * a) * y.sin()).sin() * 0.75,
        };
        let gate = 1. - p.chop * (1. - bend).powi(2);
        let energy = match p.model {
            9 | 12 | 17 => 3.3,
            10 | 13 | 15 | 18 => 2.2,
            _ => 1.3,
        };
        let detail = p.detail;
        let drive = energy + p.impact * 0.9;
        let dry = (body * drive).tanh();
        let fold = match p.model {
            9 | 17 => (body * (5. + a * 6.) + y.sin()).sin(),
            12 | 13 => (body * (3. + a * 4.) + 0.6 * fm).sin(),
            16 | 18 => (body * (3. + 2. * a)).sin(),
            _ => (dry * (2.5 + a * 3.)).sin(),
        };
        let source = dry + detail * (fold + 0.28 * input);
        self.low += (source - self.low) * (TAU * 1850. / sr).min(1.);
        let top = ((source - self.low) * (1.8 + 2.8 * detail)).tanh();
        self.edge += (top - self.edge) * (TAU * 2500. / sr).min(1.);
        self.air += ((top - self.edge) - self.air) * (TAU * 9500. / sr).min(1.);
        let focus = self.banks[2].run(self.air, 1100. + 3300. * a, 0.65, sr);
        let bright = self.air + 0.65 * focus;
        let chest = if p.body > 0. {
            let mix = ((hz - 98.) / 54.).clamp(0., 1.);
            let fundamental = x.sin();
            let second = (2. * x + 0.32 * a * fundamental).sin();
            let weight = second + mix * (fundamental - second);
            let env = 0.52 + 0.28 * bend + 0.85 * hit;
            p.body * env * (weight + (0.17 + 0.16 * a) * (3. * x).sin())
        } else {
            0.
        };
        let mid = (0.7 * dry * (1. - 0.86 * detail) + detail * 1.3 * bright + chest) * gate;
        let spread = if matches!(p.model, 11 | 12 | 13 | 14 | 17 | 19) {
            0.57
        } else {
            0.
        } + p.air * 0.65;
        if spread > 0. {
            let mut w = bright;
            for (mem, k) in self.diffuse.iter_mut().zip([0.61, 0.74, 0.88]) {
                let v = *mem - k * w;
                *mem = w + k * v;
                w = v;
            }
            side += spread * w * detail;
        }
        self.smear += (side - self.smear) * (TAU * 270. / sr).min(1.);
        let width = (side - self.smear) * gate;
        (mid + width, mid - width)
    }
}
