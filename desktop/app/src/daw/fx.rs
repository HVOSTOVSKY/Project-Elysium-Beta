

pub fn db(g: f32) -> f32 {
    10f32.powf(g / 20.0)
}

struct Comb {
    buf: Vec<f32>,
    i: usize,
    store: f32,
}

impl Comb {
    fn new(n: usize) -> Self {
        Comb {
            buf: vec![0.0; n],
            i: 0,
            store: 0.0,
        }
    }
    fn tick(&mut self, x: f32, feedback: f32, damp: f32) -> f32 {
        let y = self.buf[self.i];
        self.store = y * (1.0 - damp) + self.store * damp;
        self.buf[self.i] = x + self.store * feedback;
        self.i = (self.i + 1) % self.buf.len();
        y
    }
}

struct Allpass {
    buf: Vec<f32>,
    i: usize,
}

impl Allpass {
    fn new(n: usize) -> Self {
        Allpass {
            buf: vec![0.0; n],
            i: 0,
        }
    }
    fn tick(&mut self, x: f32) -> f32 {
        let b = self.buf[self.i];
        let y = -x + b;
        self.buf[self.i] = x + b * 0.5;
        self.i = (self.i + 1) % self.buf.len();
        y
    }
}

pub struct Reverb {
    combs: [Vec<Comb>; 2],
    alls: [Vec<Allpass>; 2],
    pre: Vec<[f32; 2]>,
    pi: usize,
    lc: [f32; 2],
}

impl Reverb {
    pub fn new(sr: u32) -> Self {
        let k = sr as f32 / 44_100.0;
        let c = [1116, 1188, 1277, 1356, 1422, 1491, 1557, 1617];
        let a = [556, 441, 341, 225];
        let mk = |sp: usize| -> (Vec<Comb>, Vec<Allpass>) {
            (
                c.iter()
                    .map(|&n| Comb::new(((n + sp) as f32 * k) as usize))
                    .collect(),
                a.iter()
                    .map(|&n| Allpass::new(((n + sp) as f32 * k) as usize))
                    .collect(),
            )
        };
        let (cl, al) = mk(0);
        let (cr, ar) = mk(23);
        Reverb {
            combs: [cl, cr],
            alls: [al, ar],
            pre: vec![[0.0; 2]; (sr as usize / 5).max(1)],
            pi: 0,
            lc: [0.0; 2],
        }
    }

    pub fn process_full(
        &mut self,
        l: f32,
        r: f32,
        room: f32,
        damp: f32,
        pre: usize,
        lc: f32,
    ) -> (f32, f32) {
        let n = self.pre.len();
        let d = pre.min(n - 1);
        let (il, ir) = if d == 0 {
            (l, r)
        } else {
            self.pre[self.pi] = [l, r];
            let [a, b] = self.pre[(self.pi + n - d) % n];
            self.pi = (self.pi + 1) % n;
            (a, b)
        };
        let (mut a, mut b) = self.process_with(il, ir, room, damp);
        if lc > 0.0 {
            self.lc[0] += (a - self.lc[0]) * lc;
            self.lc[1] += (b - self.lc[1]) * lc;
            a -= self.lc[0];
            b -= self.lc[1];
        }
        (a, b)
    }

    pub fn process_with(&mut self, l: f32, r: f32, room: f32, damp: f32) -> (f32, f32) {
        let input = (l + r) * 0.015;
        let mut out = [0.0f32; 2];
        for s in 0..2 {
            let mut acc = 0.0;
            for c in &mut self.combs[s] {
                acc += c.tick(input, room, damp);
            }
            for a in &mut self.alls[s] {
                acc = a.tick(acc);
            }
            out[s] = acc;
        }
        (out[0], out[1])
    }
}

pub struct Delay {
    buf: [Vec<f32>; 2],
    i: usize,
    lp: [f32; 2],
    hp: [f32; 2],
}

impl Delay {
    pub fn new(sr: u32) -> Self {
        let n = sr as usize * 4;
        Delay {
            buf: [vec![0.0; n], vec![0.0; n]],
            i: 0,
            lp: [0.0; 2],
            hp: [0.0; 2],
        }
    }

    pub fn process_tone(
        &mut self,
        l: f32,
        r: f32,
        delay_samples: usize,
        feedback: f32,
        pingpong: bool,
        (lp_a, hp_a): (f32, f32),
    ) -> (f32, f32) {
        let n = self.buf[0].len();
        let d = delay_samples.clamp(1, n - 1);
        let j = (self.i + n - d) % n;
        let (mut ol, mut or) = (self.buf[0][j], self.buf[1][j]);
        if lp_a < 1.0 || hp_a > 0.0 {
            for (ch, v) in [&mut ol, &mut or].into_iter().enumerate() {
                self.lp[ch] += (*v - self.lp[ch]) * lp_a;
                self.hp[ch] += (self.lp[ch] - self.hp[ch]) * hp_a;
                *v = self.lp[ch] - self.hp[ch];
            }
        }
        if pingpong {
            self.buf[0][self.i] = (l + r) * 0.5 + or * feedback;
            self.buf[1][self.i] = ol * feedback;
        } else {
            self.buf[0][self.i] = l + ol * feedback;
            self.buf[1][self.i] = r + or * feedback;
        }
        self.i = (self.i + 1) % n;
        (ol, or)
    }
}

#[derive(Default)]
pub struct Comp {
    env: f32,
    pub reduction: f32,
    hp: [[f32; 2]; 2],
    ms: f32,
}

impl Comp {
    pub fn gain_pro(&mut self, kl: f32, kr: f32, sr: f32, p: &[f32]) -> f32 {
        let (thr, ratio, att, rel) = (p[0], p[1].max(1.0), p[2], p[3]);
        let (knee, rms, sc_hp, auto) = (p[6].max(0.0), p[7] >= 0.5, p[8], p[9] >= 0.5);
        let (mut a, mut b) = (kl, kr);
        if sc_hp > 20.5 {
            let k = 1.0 - (-std::f32::consts::TAU * sc_hp / sr).exp();
            for (ch, v) in [&mut a, &mut b].into_iter().enumerate() {
                for st in self.hp[ch].iter_mut() {
                    *st += (*v - *st) * k;
                    *v -= *st;
                }
            }
        }
        let key = if rms {
            let k = 1.0 - (-1.0 / (0.01 * sr)).exp();
            self.ms += ((a * a + b * b) * 0.5 - self.ms) * k;
            self.ms.max(0.0).sqrt()
        } else {
            a.abs().max(b.abs())
        };
        let ca = (-1.0 / (att.max(0.1) * 0.001 * sr)).exp();
        let cr = (-1.0 / (rel.max(1.0) * 0.001 * sr)).exp();
        let c = if key > self.env { ca } else { cr };
        self.env = key + (self.env - key) * c;
        let over = 20.0 * self.env.max(1e-6).log10() - thr;
        let slope = 1.0 - 1.0 / ratio;
        let red = if knee > 0.0 && 2.0 * over.abs() <= knee {
            slope * (over + knee / 2.0).powi(2) / (2.0 * knee)
        } else if over > 0.0 {
            over * slope
        } else {
            0.0
        };
        self.reduction = self.reduction.max(red);
        let makeup = p[4] + if auto { -thr * slope * 0.5 } else { 0.0 };
        db(makeup - red)
    }
}

pub struct Tune {
    buf: Vec<[f32; 2]>,
    abs: u64,
    ana: Vec<f32>,
    ai: usize,
    half: f32,
    odd: bool,
    since: usize,
    diff: Vec<f32>,
    ratio: f32,
    want: f32,
    pub heard: f32,
    period: f32,
    next: f64,
    center: f64,
    grains: Vec<TGrain>,
    lag: f64,
}

pub const TUNE_TONIC: usize = super::model::NP - 2;
pub const TUNE_KIND: usize = super::model::NP - 1;

#[derive(Clone, Copy)]
struct TGrain {
    start: f64,
    step: f32,
    len: usize,
    pos: usize,
    norm: f32,
}

const ANA: usize = 1024;
const HOP: usize = 256;

impl Tune {
    pub fn new(sr: u32) -> Self {
        let lag = (sr as f64 / 65.0).ceil() + 32.0;
        let n = ((lag as usize + 2 * (sr as usize / 60)) * 2).next_power_of_two();
        Tune {
            buf: vec![[0.0, 0.0]; n],
            abs: 0,
            ana: vec![0.0; ANA],
            ai: 0,
            half: 0.0,
            odd: false,
            since: 0,
            diff: vec![0.0; ANA / 2],
            ratio: 1.0,
            want: 1.0,
            heard: 0.0,
            period: 0.0,
            next: 0.0,
            center: 0.0,
            grains: Vec::with_capacity(8),
            lag,
        }
    }

    fn yin(&mut self, rate: f32) -> f32 {
        let lo = (rate / 1000.0) as usize;
        let hi = ((rate / 65.0) as usize).min(ANA / 2 - 1);
        let w = ANA - hi;
        let mut lin = [0.0f32; ANA];
        let (head, tail) = self.ana.split_at(self.ai);
        lin[..tail.len()].copy_from_slice(tail);
        lin[tail.len()..].copy_from_slice(head);
        let energy: f32 = lin[..w].iter().map(|v| v * v).sum::<f32>() / w as f32;
        if energy < 1e-6 {
            return 0.0;
        }
        let mut run = 0.0;
        self.diff[0] = 1.0;
        for tau in 1..=hi {
            let (a, b) = (&lin[..w], &lin[tau..tau + w]);
            let mut acc = [0.0f32; 8];
            let chunks = w / 8;
            for c in 0..chunks {
                for (j, slot) in acc.iter_mut().enumerate() {
                    let e = a[c * 8 + j] - b[c * 8 + j];
                    *slot += e * e;
                }
            }
            let mut d: f32 = acc.iter().sum();
            for k in chunks * 8..w {
                let e = a[k] - b[k];
                d += e * e;
            }
            run += d;
            self.diff[tau] = if run > 0.0 { d * tau as f32 / run } else { 1.0 };
        }
        let mut best = None;
        let mut tau = lo.max(2);
        while tau < hi {
            if self.diff[tau] < 0.15 {
                while tau + 1 < hi && self.diff[tau + 1] < self.diff[tau] {
                    tau += 1;
                }
                best = Some(tau);
                break;
            }
            tau += 1;
        }
        let Some(t) = best else { return 0.0 };
        let (a, b, c) = (self.diff[t - 1], self.diff[t], self.diff[t + 1]);
        let den = a - 2.0 * b + c;
        let shift = if den.abs() > 1e-9 {
            0.5 * (a - c) / den
        } else {
            0.0
        };
        rate / (t as f32 + shift.clamp(-1.0, 1.0))
    }

    pub fn process(&mut self, l: f32, r: f32, sr: f32, p: &[f32; super::model::NP]) -> (f32, f32) {
        let n = self.buf.len();
        self.buf[(self.abs % n as u64) as usize] = [l, r];
        self.half += (l + r) * 0.25;
        self.odd = !self.odd;
        if !self.odd {
            self.ana[self.ai] = self.half;
            self.ai = (self.ai + 1) % ANA;
            self.half = 0.0;
            self.since += 1;
            if self.since >= HOP {
                self.since = 0;
                let f0 = self.yin(sr * 0.5);
                self.heard = f0;
                self.period = if f0 > 0.0 { sr / f0 } else { 0.0 };
                self.want = if f0 > 0.0 { target_ratio(f0, p) } else { 1.0 };
            }
        }
        let speed = p[1].clamp(0.0, 1.0);
        let tc = 0.2 * (1.0 - speed) * (1.0 - speed) + 0.0005;
        let k = 1.0 - (-1.0 / (tc * sr)).exp();
        let goal = self.want.powf(p[0].clamp(0.0, 1.0));
        self.ratio += (goal - self.ratio) * k;
        let t = self.abs as f64;
        let (period, ratio) = if self.period > 0.0 {
            (self.period as f64, self.ratio as f64)
        } else {
            (sr as f64 * 0.01, 1.0)
        };
        let keep = p[5].clamp(0.0, 1.0) as f64;
        let step = ratio.powf(1.0 - keep);
        while t >= self.next {
            let target = t + period - self.lag;
            let m = ((target - self.center) / period).round();
            let mut center = self.center + m * period;
            if (center - target).abs() > period {
                center = target;
            }
            self.center = center;
            let len = ((2.0 * period / step).round() as usize).max(8);
            let norm = (len as f64 * 0.5 / (period / ratio)).max(0.5) as f32;
            if self.grains.len() < 12 {
                self.grains.push(TGrain {
                    start: center - period,
                    step: step as f32,
                    len,
                    pos: 0,
                    norm,
                });
            }
            self.next += period / ratio;
        }
        let mut out = [0.0f32; 2];
        let buf = &self.buf;
        for g in &mut self.grains {
            let w = 0.5 - 0.5 * (std::f32::consts::TAU * g.pos as f32 / g.len as f32).cos();
            let v = ring(buf, g.start + g.pos as f64 * g.step as f64);
            out[0] += v[0] * w / g.norm;
            out[1] += v[1] * w / g.norm;
            g.pos += 1;
        }
        self.grains.retain(|g| g.pos < g.len);
        self.abs += 1;
        (out[0], out[1])
    }
}

fn ring(buf: &[[f32; 2]], pos: f64) -> [f32; 2] {
    let n = buf.len();
    let i = pos.floor();
    let fr = (pos - i) as f32;
    let k = (i as i64).rem_euclid(n as i64) as usize;
    let (a, b) = (buf[k], buf[(k + 1) % n]);
    [a[0] + (b[0] - a[0]) * fr, a[1] + (b[1] - a[1]) * fr]
}

pub fn target_ratio(f0: f32, p: &[f32; super::model::NP]) -> f32 {
    let midi = 69.0 + 12.0 * (f0 / 440.0).log2();
    let tonic = if p[3] < 11.5 {
        p[3].round() as i32
    } else {
        p[TUNE_TONIC].round() as i32
    };
    let from_piece = (p[TUNE_KIND].round() as usize).min(super::harmony::SCALES.len() - 1);
    let scale: Option<usize> = match p[4].round() as i32 {
        1 => None,                                // Chromatic
        2 => Some(0),                             // Major
        3 => Some(1),                             // Natural minor
        4 => Some(2),                             // Harmonic minor
        _ => (p[2] >= 0.5).then_some(from_piece), // Follow the composition's scale setting.
    };
    let allowed: Vec<i32> = match scale {
        Some(kind) => super::harmony::SCALES[kind]
            .2
            .iter()
            .map(|s| (s + tonic).rem_euclid(12))
            .collect(),
        None => (0..12).collect(),
    };
    let base = midi.round() as i32;
    let goal = (base - 7..=base + 7)
        .filter(|m| allowed.contains(&m.rem_euclid(12)))
        .min_by(|a, b| {
            (*a as f32 - midi)
                .abs()
                .total_cmp(&(*b as f32 - midi).abs())
        })
        .unwrap_or(base);
    let cents = (goal as f32 - midi) * 100.0;
    if cents.abs() < p[6].clamp(0.0, 1.0) * 25.0 {
        return 1.0;
    }
    2f32.powf((goal as f32 - midi) / 12.0)
}

fn smooth(value: &mut f32, target: f32, coeff: f32) {
    *value += (target - *value) * coeff;
}

fn rate(sr: f32, ms: f32) -> f32 {
    1.0 - (-1000.0 / (ms * sr)).exp()
}

#[derive(Default)]
pub struct Master {
    hp: [(f32, f32); 2],
    xo: [[super::fx_pro::Lr4; 3]; 2],
    env: [f32; 3],
    lim: Option<Box<super::limiter::Limiter>>,
    dry: super::limiter::Lag,
}

impl Master {
    pub fn process(
        &mut self,
        l: &mut [f32],
        r: &mut [f32],
        sr: f32,
        p: [f32; super::model::NP],
        mix: f32,
    ) {
        let f1 = p[6].clamp(40.0, 500.0);
        let f2 = p[7].clamp(1000.0, 12_000.0).max(f1 * 2.0);
        let (c1, c2) = (super::fx_pro::butter(f1, sr), super::fx_pro::butter(f2, sr));
        let neutral =
            p[0] <= 1e-4 && p[1].abs() < 1e-4 && p[2].abs() < 1e-4 && (p[3] - 1.0).abs() < 1e-4;
        let rc = 1.0 / (std::f32::consts::TAU * 150.0);
        let hp_a = rc / (rc + 1.0 / sr);
        let att = 1.0 - (-1.0 / (0.010 * sr)).exp();
        let rel = 1.0 - (-1.0 / (0.120 * sr)).exp();
        let density = p[0].clamp(0.0, 1.0);
        let ratio = 1.0 + density * 3.0;
        let thr = db(-10.0 - 14.0 * density);
        let (lo_g, hi_g) = (db(p[1]), db(p[2]));
        let width = p[3].clamp(0.0, 2.0);
        let ceiling = db(p[4].min(0.0));
        let drive = db(p[5].max(0.0));
        let lim_rel = super::limiter::release_coef(90.0, sr);
        let lim = self
            .lim
            .get_or_insert_with(|| Box::new(super::limiter::Limiter::new(sr, 3.0)));
        for i in 0..l.len() {
            let (x, y) = (l[i], r[i]);
            let mut low = [0.0f32; 2];
            let mut mid = [0.0f32; 2];
            let mut high = [0.0f32; 2];
            if neutral {
                mid = [x, y];
            } else {
                for (ch, v) in [x, y].into_iter().enumerate() {
                    let (lo, rest) = self.xo[ch][0].split(v, &c1);
                    let (m, h) = self.xo[ch][1].split(rest, &c2);
                    let (la, lb) = self.xo[ch][2].split(lo, &c2);
                    low[ch] = la + lb;
                    mid[ch] = m;
                    high[ch] = h;
                }
            }
            let mut bands = [low, mid, high];
            for (b, band) in bands.iter_mut().enumerate() {
                let lvl = (band[0] * band[0] + band[1] * band[1]) * 0.5;
                let k = if lvl > self.env[b] { att } else { rel };
                self.env[b] += (lvl - self.env[b]) * k;
                let rms = self.env[b].sqrt();
                let g = if rms > thr {
                    (thr / rms).powf(1.0 - 1.0 / ratio)
                } else {
                    1.0
                };
                let makeup = 1.0 + density * 0.35;
                band[0] *= g * makeup;
                band[1] *= g * makeup;
            }
            let hm = (bands[2][0] + bands[2][1]) * 0.5 * hi_g;
            let hs = (bands[2][0] - bands[2][1]) * 0.5 * hi_g * width;
            let ox = bands[0][0] * lo_g + bands[1][0] + hm + hs;
            let oy = bands[0][1] * lo_g + bands[1][1] + hm - hs;
            let (mid, mut side) = ((ox + oy) * 0.5, (ox - oy) * 0.5);
            for st in self.hp.iter_mut() {
                let out = hp_a * (st.1 + side - st.0);
                st.0 = side;
                st.1 = out;
                side = out;
            }
            let (ox, oy) = (mid + side, mid - side);
            let (ox, oy) = lim.tick(ox * drive, oy * drive, ceiling, lim_rel);
            let (dx, dy) = self.dry.tick(x, y, lim.latency());
            l[i] = dx + (ox - dx) * mix;
            r[i] = dy + (oy - dy) * mix;
        }
    }
}

pub const GROSS: [&str; 8] = [
    "Гейт 1/16",
    "Гейт 1/8",
    "Ломаный гейт",
    "Насос по долям",
    "Заикание 1/8",
    "Заикание в конце такта",
    "Замедление ×0,5",
    "Остановка ленты (2 такта)",
];

pub fn gross_gain(preset: usize, b: f64) -> Option<f32> {
    let step = ((b.rem_euclid(4.0)) * 4.0) as usize % 16;
    match preset {
        0 => Some(if step.is_multiple_of(2) { 1.0 } else { 0.0 }),
        1 => Some(if (step / 2).is_multiple_of(2) {
            1.0
        } else {
            0.0
        }),
        2 => Some(
            [
                1.0, 1.0, 0.0, 1.0, 0.0, 0.0, 1.0, 0.0, 1.0, 0.0, 1.0, 1.0, 0.0, 1.0, 0.0, 0.0,
            ][step],
        ),
        3 => Some(((b.rem_euclid(1.0) * 3.0).min(1.0) as f32).powf(0.6)),
        _ => None,
    }
}

pub fn gross_source(preset: usize, b: f64) -> f64 {
    match preset {
        4 => {
            let seg = (b / 0.5).floor() * 0.5;
            seg + (b - seg).rem_euclid(0.125)
        }
        5 if b.rem_euclid(4.0) >= 3.0 => {
            let seg = b.floor();
            seg + (b - seg).rem_euclid(0.0625)
        }
        6 => {
            let bar = (b / 4.0).floor() * 4.0;
            bar + (b - bar) * 0.5
        }
        7 => {
            let per = 8.0;
            let ph = b.rem_euclid(per);
            if ph >= per - 1.0 {
                let t = ph - (per - 1.0);
                b - ph + (per - 1.0) + (t - t * t / 2.0)
            } else {
                b
            }
        }
        _ => b,
    }
}

pub struct Gross {
    buf: Vec<[f32; 2]>,
    w: usize,
    free: f64,
    gain: f32,
}

impl Gross {
    pub fn new(sr: u32) -> Self {
        Gross {
            buf: vec![[0.0; 2]; sr as usize * 8],
            w: 0,
            free: 0.0,
            gain: 1.0,
        }
    }

    pub fn process(
        &mut self,
        (l, r): (&mut [f32], &mut [f32]),
        sr: f32,
        tempo: f64,
        song: Option<f64>,
        p: [f32; super::model::NP],
        mix: f32,
    ) {
        let preset = (p[0].round().max(0.0) as usize).min(GROSS.len() - 1);
        let depth = p[1].clamp(0.0, 1.0);
        let k = 1.0 - (-1.0 / (p[2].max(0.5) * 0.001 * sr)).exp();
        let per = tempo / 60.0 / sr as f64;
        let base = song.unwrap_or(self.free);
        let n = self.buf.len();
        for i in 0..l.len() {
            let (x, y) = (l[i], r[i]);
            self.buf[self.w] = [x, y];
            let b = base + i as f64 * per;
            let (wx, wy) = match gross_gain(preset, b) {
                Some(g) => {
                    let want = 1.0 - depth * (1.0 - g);
                    self.gain += (want - self.gain) * k;
                    (x * self.gain, y * self.gain)
                }
                None => {
                    let delay = ((b - gross_source(preset, b)) / per).clamp(0.0, (n - 2) as f64);
                    let pos = (self.w as f64 - delay).rem_euclid(n as f64);
                    let a = pos as usize % n;
                    let f = pos.fract() as f32;
                    let (s0, s1) = (self.buf[a], self.buf[(a + 1) % n]);
                    let (tx, ty) = (s0[0] + (s1[0] - s0[0]) * f, s0[1] + (s1[1] - s0[1]) * f);
                    (x + (tx - x) * depth, y + (ty - y) * depth)
                }
            };
            l[i] = x + (wx - x) * mix;
            r[i] = y + (wy - y) * mix;
            self.w = (self.w + 1) % n;
        }
        self.free = base + l.len() as f64 * per;
    }
}

pub struct Vocoder {
    bands: Vec<(Band, Band, Band, f32)>, // Mono modulator, left and right carrier, envelope
    sr: f32,
}

#[derive(Clone, Copy, Default)]
struct Band {
    b: [f32; 3],
    a: [f32; 2],
    z: [f32; 2],
}

impl Band {
    fn pass(f: f32, sr: f32, high: bool) -> Band {
        let w = std::f32::consts::TAU * f.clamp(20.0, sr * 0.45) / sr;
        let (c, alpha) = (w.cos(), w.sin() / (2.0 * std::f32::consts::FRAC_1_SQRT_2));
        let a0 = 1.0 + alpha;
        let b = if high {
            [(1.0 + c) / 2.0, -(1.0 + c), (1.0 + c) / 2.0]
        } else {
            [(1.0 - c) / 2.0, 1.0 - c, (1.0 - c) / 2.0]
        };
        Band {
            b: [b[0] / a0, b[1] / a0, b[2] / a0],
            a: [-2.0 * c / a0, (1.0 - alpha) / a0],
            z: [0.0; 2],
        }
    }

    fn bandpass(f: f32, q: f32, sr: f32) -> Band {
        let w = std::f32::consts::TAU * f / sr;
        let alpha = w.sin() / (2.0 * q);
        let a0 = 1.0 + alpha;
        Band {
            b: [alpha / a0, 0.0, -alpha / a0],
            a: [-2.0 * w.cos() / a0, (1.0 - alpha) / a0],
            z: [0.0; 2],
        }
    }
    #[inline]
    fn tick(&mut self, x: f32) -> f32 {
        let y = self.b[0] * x + self.z[0];
        self.z[0] = self.b[1] * x - self.a[0] * y + self.z[1];
        self.z[1] = self.b[2] * x - self.a[1] * y;
        y
    }
}

pub struct Split {
    lo: [[Band; 2]; 2],
    hi: [[Band; 2]; 2],
    f: (f32, f32),
    sr: f32,
}

impl Split {
    pub fn new(sr: u32) -> Self {
        let mut s = Split {
            lo: [[Band::default(); 2]; 2],
            hi: [[Band::default(); 2]; 2],
            f: (0.0, 0.0),
            sr: sr as f32,
        };
        s.tune(200.0, 3000.0);
        s
    }

    fn tune(&mut self, f1: f32, f2: f32) {
        if (f1, f2) == self.f {
            return;
        }
        self.f = (f1, f2);
        for ch in 0..2 {
            for st in 0..2 {
                let (zl, zh) = (self.lo[ch][st].z, self.hi[ch][st].z);
                self.lo[ch][st] = Band {
                    z: zl,
                    ..Band::pass(f1, self.sr, false)
                };
                self.hi[ch][st] = Band {
                    z: zh,
                    ..Band::pass(f2.max(f1 * 1.2), self.sr, true)
                };
            }
        }
    }

    #[inline]
    pub fn tick(&mut self, ch: usize, x: f32, f1: f32, f2: f32) -> (f32, f32, f32) {
        if ch == 0 {
            self.tune(f1, f2);
        }
        let [a, b] = &mut self.lo[ch];
        let low = b.tick(a.tick(x));
        let [c, d] = &mut self.hi[ch];
        let high = d.tick(c.tick(x));
        (low, x - low - high, high)
    }
}

impl Vocoder {
    pub const BANDS: usize = 16;

    pub fn new(sr: u32) -> Self {
        let sr = sr as f32;
        let bands = (0..Self::BANDS)
            .map(|i| {
                let f = 100.0 * (8000.0f32 / 100.0).powf(i as f32 / (Self::BANDS - 1) as f32);
                let b = Band::bandpass(f.min(sr * 0.45), 6.0, sr);
                (b, b, b, 0.0)
            })
            .collect();
        Vocoder { bands, sr }
    }

    pub fn process(
        &mut self,
        l: &mut [f32],
        r: &mut [f32],
        key: Option<(&[f32], &[f32])>,
        p: [f32; super::model::NP],
        mix: f32,
    ) {
        let Some((kl, kr)) = key else { return };
        let att = 1.0 - (-1.0 / (0.002 * self.sr)).exp();
        let rel = 1.0 - (-1.0 / (p[1].max(5.0) * 0.001 * self.sr)).exp();
        let bright = p[2].clamp(0.0, 1.0);
        let out = db(p[3]);
        let n = self.bands.len();
        for i in 0..l.len() {
            let m = (kl[i] + kr[i]) * 0.5;
            let (mut ol, mut or) = (0.0f32, 0.0f32);
            for (k, (bm, bl, br, env)) in self.bands.iter_mut().enumerate() {
                let lv = bm.tick(m).abs();
                *env += (lv - *env) * if lv > *env { att } else { rel };
                let tilt = 1.0 + bright * 2.0 * k as f32 / (n - 1) as f32;
                let g = *env * tilt * 6.0;
                ol += bl.tick(l[i]) * g;
                or += br.tick(r[i]) * g;
            }
            l[i] += (ol * out - l[i]) * mix;
            r[i] += (or * out - r[i]) * mix;
        }
    }
}

#[derive(Default)]
pub struct DeEsser {
    z: [[f32; 2]; 2],
    band: f32,
    full: f32,
    reduction: f32,
}

impl DeEsser {
    pub fn process(
        &mut self,
        l: &mut [f32],
        r: &mut [f32],
        sr: f32,
        p: [f32; super::model::NP],
        mix: f32,
    ) {
        let w = std::f32::consts::TAU * p[0].min(sr * 0.44) / sr;
        let alpha = w.sin() / 2.2;
        let b = alpha / (1.0 + alpha);
        let a1 = -2.0 * w.cos() / (1.0 + alpha);
        let a2 = (1.0 - alpha) / (1.0 + alpha);
        let detect = rate(sr, 4.0);
        let release = rate(sr, p[3]);
        let threshold = db(p[1]);
        let max_cut = 1.0 - db(-p[2]);
        for (l, r) in l.iter_mut().zip(r) {
            let filter = |z: &mut [f32; 2], x: f32| {
                let y = b * x + z[0];
                z[0] = z[1] - a1 * y;
                z[1] = -b * x - a2 * y;
                y
            };
            let band = [filter(&mut self.z[0], *l), filter(&mut self.z[1], *r)];
            smooth(&mut self.band, band[0].abs().max(band[1].abs()), detect);
            smooth(&mut self.full, l.abs().max(r.abs()), detect);
            let excess = ((self.band - threshold) / threshold.max(0.001)).clamp(0.0, 1.0);
            let bright = ((self.band / self.full.max(1e-6) - 0.18) / 0.35).clamp(0.0, 1.0);
            let target = max_cut * excess * bright;
            let coeff = if target > self.reduction {
                detect
            } else {
                release
            };
            smooth(&mut self.reduction, target, coeff);
            *l -= mix * self.reduction * band[0];
            *r -= mix * self.reduction * band[1];
        }
    }
}

#[derive(Default)]
pub struct VocalExpand {
    envelope: f32,
    attenuation: f32,
}

impl VocalExpand {
    pub fn process(
        &mut self,
        l: &mut [f32],
        r: &mut [f32],
        sr: f32,
        p: [f32; super::model::NP],
        mix: f32,
    ) {
        let threshold = db(p[0]);
        let minimum_gain = db(-p[1]);
        let attack = rate(sr, 2.0);
        let release = rate(sr, p[2]);
        let fall = rate(sr, 30.0);
        for (l, r) in l.iter_mut().zip(r) {
            let signal = l.abs().max(r.abs());
            let coeff = if signal > self.envelope { attack } else { fall };
            smooth(&mut self.envelope, signal, coeff);
            let depth = (1.0 - self.envelope / threshold).clamp(0.0, 1.0);
            let target = 1.0 - minimum_gain.powf(depth);
            let coeff = if target < self.attenuation {
                attack
            } else {
                release
            };
            smooth(&mut self.attenuation, target, coeff);
            let gain = 1.0 - mix * self.attenuation;
            *l *= gain;
            *r *= gain;
        }
    }
}

#[cfg(test)]
mod tune_tests {
    use super::*;

    fn freq(x: &[f32], sr: f32) -> f32 {
        let part = &x[x.len() / 2..];
        let ups = part
            .windows(2)
            .filter(|w| w[0] < 0.0 && w[1] >= 0.0)
            .count();
        ups as f32 * sr / part.len() as f32
    }

    fn run(hz: f32, p6: [f32; 6]) -> f32 {
        let mut p = [0.0f32; crate::daw::model::NP];
        p[..6].copy_from_slice(&p6);
        let sr = 48_000.0;
        let mut t = Tune::new(48_000);
        let out: Vec<f32> = (0..96_000)
            .map(|i| {
                let x = (i as f32 * hz / sr * std::f32::consts::TAU).sin() * 0.5;
                t.process(x, x, sr, &p).0
            })
            .collect();
        freq(&out, sr)
    }

    #[test]
    fn pulls_to_the_nearest_note_or_scale_degree() {
        let chroma = run(227.0, [1.0, 1.0, 0.0, 0.0, 0.0, 0.0]);
        assert!((chroma - 233.1).abs() < 2.0, "хроматика: {chroma}");
        let major = run(227.0, [1.0, 1.0, 1.0, 0.0, 0.0, 0.0]);
        assert!((major - 220.0).abs() < 2.0, "до мажор: {major}");
        let dry = run(227.0, [0.0, 1.0, 1.0, 0.0, 0.0, 0.0]);
        assert!((dry - 227.0).abs() < 1.5, "без поправки: {dry}");
    }

    #[test]
    fn low_baritone_is_shifted_without_beating() {
        let sr = 48_000.0;
        let hz = 103.0; // Between G sharp (103.8 Hz) and G (98 Hz)
        let mut p = [0.0f32; crate::daw::model::NP];
        p[..5].copy_from_slice(&[1.0, 1.0, 0.0, 12.0, 1.0]); // Chromatic
        p[5] = 1.0;
        let mut t = Tune::new(48_000);
        let out: Vec<f32> = (0..144_000)
            .map(|i| {
                let ph = i as f32 * hz / sr * std::f32::consts::TAU;
                let x = 0.4 * ph.sin() + 0.2 * (2.0 * ph).sin() + 0.1 * (3.0 * ph).sin();
                t.process(x, x, sr, &p).0
            })
            .collect();
        let tail = &out[72_000..];
        let f = freq_of_fundamental(tail, sr);
        assert!((f - 103.83).abs() < 1.5, "высота {f}");
        let rms: Vec<f32> = tail
            .chunks(960)
            .map(|c| (c.iter().map(|x| x * x).sum::<f32>() / c.len() as f32).sqrt())
            .collect();
        let mean = rms.iter().sum::<f32>() / rms.len() as f32;
        let worst = rms
            .iter()
            .map(|r| (r - mean).abs() / mean)
            .fold(0.0f32, f32::max);
        assert!(worst < 0.12, "огибающая гуляет на {worst:.2}");
    }

    #[test]
    fn humanize_leaves_small_deviations_and_mode_knobs_pick_the_scale() {
        let mut p = [0.0f32; crate::daw::model::NP];
        p[3] = 12.0;
        p[4] = 1.0; // Chromatic
        let f = 440.0 * 2f32.powf(0.1 / 12.0);
        p[6] = 1.0;
        assert_eq!(target_ratio(f, &p), 1.0);
        p[6] = 0.0;
        assert!(target_ratio(f, &p) < 1.0);
        p[3] = 2.0;
        p[4] = 4.0;
        let bb = 466.16;
        let r = target_ratio(bb * 1.02, &p);
        assert!(
            (bb * 1.02 * r - 466.16).abs() < 1.0 || (bb * 1.02 * r - 440.0).abs() < 1.0,
            "{}",
            bb * 1.02 * r
        );
        p[4] = 2.0;
        let r = target_ratio(bb * 1.02, &p);
        assert!(
            (bb * 1.02 * r - 493.88).abs() < 1.0,
            "ре мажор: {}",
            bb * 1.02 * r
        );
    }

    fn freq_of_fundamental(x: &[f32], sr: f32) -> f32 {
        let (lo, hi) = ((sr / 400.0) as usize, (sr / 60.0) as usize);
        let n = x.len() - hi;
        let mut best = (0usize, f32::MIN);
        for lag in lo..hi {
            let c: f32 = (0..n).step_by(2).map(|i| x[i] * x[i + lag]).sum();
            if c > best.1 {
                best = (lag, c);
            }
        }
        sr / best.0 as f32
    }

    #[test]
    fn default_tuning_leaves_natural_vibrato_alone() {
        let def =
            crate::daw::model::FxDef::from_json(&serde_json::json!({"type": "tune"})).unwrap();
        let ten_cents_sharp = 440.0 * 2f32.powf(0.1 / 12.0);
        assert_eq!(target_ratio(ten_cents_sharp, &def.p), 1.0);
    }

    #[test]
    fn vocal_tuning_does_not_clip_or_drop_out() {
        let sr = 48_000.0;
        let mut t = Tune::new(48_000);
        let mut p = [0.0f32; crate::daw::model::NP];
        p[0] = 1.0;
        p[2] = 1.0;
        p[5] = 1.0;
        let mut peak = 0.0f32;
        let mut quiet = 0;
        for i in 0..240_000 {
            let phase = i as f32 * 233.0 / sr * std::f32::consts::TAU;
            let x = 0.2 * phase.sin() + 0.04 * (2.0 * phase).sin();
            let (l, r) = t.process(x, x, sr, &p);
            assert!(l.is_finite() && r.is_finite());
            peak = peak.max(l.abs()).max(r.abs());
            if i > 48_000 && l.abs() + r.abs() < 1e-5 {
                quiet += 1;
            }
        }
        assert!(peak < 0.8, "клиппинг: {peak}");
        assert!(quiet < 24_000, "провал звука на {quiet} отсчётов");
    }

    #[test]
    fn yin_hears_the_fundamental_not_an_overtone() {
        let sr = 48_000.0;
        let mut t = Tune::new(48_000);
        for i in 0..48_000 {
            let ph = i as f32 * 110.0 / sr * std::f32::consts::TAU;
            let x = 0.3 * ph.sin() + 0.5 * (2.0 * ph).sin() + 0.2 * (3.0 * ph).sin();
            t.process(x, x, sr, &[0.0; crate::daw::model::NP]);
        }
        assert!((t.heard - 110.0).abs() < 2.0, "слышит {}", t.heard);
    }
}

#[cfg(test)]
mod master_tests {
    use super::*;

    fn pad(p6: [f32; 6]) -> [f32; crate::daw::model::NP] {
        let mut p = [0.0f32; crate::daw::model::NP];
        p[..6].copy_from_slice(&p6);
        p[6] = 120.0;
        p[7] = 4000.0;
        p
    }

    #[test]
    fn neutral_master_is_transparent_and_loud_one_holds_the_ceiling() {
        let sr = 48_000.0;
        let sig: Vec<f32> = (0..48_000)
            .map(|i| (i as f32 * 0.03).sin() * 0.05 + (i as f32 * 0.4).sin() * 0.05)
            .collect();
        let (mut l, mut r) = (sig.clone(), sig.clone());
        Master::default().process(&mut l, &mut r, sr, pad([0.0, 0.0, 0.0, 1.0, 0.0, 0.0]), 1.0);
        let lat = crate::daw::limiter::Limiter::new(sr, 3.0).latency();
        let err = l[lat..]
            .iter()
            .zip(&sig)
            .map(|(a, b)| (a - b).abs())
            .fold(0.0f32, f32::max);
        assert!(err < 2e-3, "нейтральный мастер красит: {err}");
        let (mut l, mut r) = (sig.clone(), sig.clone());
        Master::default().process(
            &mut l,
            &mut r,
            sr,
            pad([0.6, 0.0, 0.0, 1.0, -1.0, 12.0]),
            1.0,
        );
        let peak = l.iter().chain(&r).fold(0.0f32, |m, x| m.max(x.abs()));
        let rms = |x: &[f32]| (x.iter().map(|v| v * v).sum::<f32>() / x.len() as f32).sqrt();
        assert!(peak <= db(-1.0) + 1e-4, "пик {peak}");
        assert!(rms(&l) > rms(&sig) * 2.0, "громче не стало");
        let (mut l, mut r): (Vec<f32>, Vec<f32>) = (0..48_000)
            .map(|i| {
                let x = (i as f32 * 50.0 / sr * std::f32::consts::TAU).sin() * 0.3;
                (x, -x)
            })
            .unzip();
        Master::default().process(&mut l, &mut r, sr, pad([0.0, 0.0, 0.0, 1.0, 0.0, 0.0]), 1.0);
        let side = l[24_000..]
            .iter()
            .zip(&r[24_000..])
            .map(|(a, b)| (a - b).abs())
            .fold(0.0f32, f32::max);
        assert!(side < 0.12, "низ не моно: {side}");
    }
}

#[cfg(test)]
mod gross_tests {
    use super::*;

    #[test]
    fn gate_and_time_templates_do_their_job() {
        assert_eq!(gross_gain(0, 0.0), Some(1.0));
        assert_eq!(
            gross_gain(0, 0.25),
            Some(0.0),
            "вторая шестнадцатая закрыта"
        );
        assert!(gross_gain(4, 0.0).is_none(), "заикание — шаблон времени");
        assert!((gross_source(4, 0.2) - 0.075).abs() < 1e-9);
        assert!((gross_source(6, 2.0) - 1.0).abs() < 1e-9);
        assert!(gross_source(7, 7.9) < 7.9 && gross_source(7, 7.9) > 7.0);
        let mut g = Gross::new(48_000);
        let mut p = [0.0f32; crate::daw::model::NP];
        p[1] = 1.0;
        p[2] = 0.5;
        let (mut l, mut r) = (vec![1.0f32; 48_000], vec![1.0f32; 48_000]);
        g.process((&mut l, &mut r), 48_000.0, 120.0, Some(0.0), p, 1.0);
        assert!(l[3000] > 0.95 && l[9000] < 0.05, "{} {}", l[3000], l[9000]);
    }
}

#[cfg(test)]
mod vocoder_tests {
    use super::*;

    #[test]
    fn voice_shapes_the_synth_and_silence_mutes_it() {
        let sr = 48_000.0;
        let n = 24_000;
        let saw: Vec<f32> = (0..n)
            .map(|i| ((i as f32 * 110.0 / sr).fract() * 2.0 - 1.0) * 0.5)
            .collect();
        let voice: Vec<f32> = (0..n)
            .map(|i| (i as f32 * 1000.0 / sr * std::f32::consts::TAU).sin() * 0.5)
            .collect();
        let mut p = [0.0f32; crate::daw::model::NP];
        p[1] = 60.0;
        let mut v = Vocoder::new(48_000);
        let (mut l, mut r) = (saw.clone(), saw.clone());
        v.process(&mut l, &mut r, Some((&voice, &voice)), p, 1.0);
        let rms = |x: &[f32]| (x.iter().map(|a| a * a).sum::<f32>() / x.len() as f32).sqrt();
        assert!(
            rms(&l[n / 2..]) > 0.01,
            "голос открыл полосы: {}",
            rms(&l[n / 2..])
        );
        let mut v = Vocoder::new(48_000);
        let silent = vec![0.0f32; n];
        let (mut l, mut r) = (saw.clone(), saw);
        v.process(&mut l, &mut r, Some((&silent, &silent)), p, 1.0);
        assert!(rms(&l[n / 2..]) < 1e-4, "без голоса — тишина");
    }
}
