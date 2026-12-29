use serde_json::{Value, json};

use super::engine::audition_render;
use super::model::{self, Mode, Sample};
use super::project;

pub const SECONDS: f64 = 12.0;
pub const TARGETS: [f64; 3] = [-16.0, -14.0, -10.0];

#[derive(Clone, Copy)]
pub(super) struct Meter {
    pub loudness: f64,
    pub peak: f64,
    pub correlation: f64,
}

#[derive(Default)]
struct Biquad {
    z1: f64,
    z2: f64,
}

impl Biquad {
    fn tick(&mut self, x: f64, b: [f64; 3], a: [f64; 2]) -> f64 {
        let y = b[0] * x + self.z1;
        self.z1 = b[1] * x - a[0] * y + self.z2;
        self.z2 = b[2] * x - a[1] * y;
        y
    }
}

impl Meter {
    pub fn read(audio: &Sample) -> Self {
        debug_assert_eq!(audio.sr, 48_000);
        const STEP: usize = 4_800;
        const SHELF_B: [f64; 3] = [1.53512485958697, -2.69169618940638, 1.19839281085285];
        const SHELF_A: [f64; 2] = [-1.69065929318241, 0.73248077421585];
        const HIGH_A: [f64; 2] = [-1.99004745483398, 0.99007225036621];
        let mut left_filters = (Biquad::default(), Biquad::default());
        let mut right_filters = (Biquad::default(), Biquad::default());
        let k = |x, filters: &mut (Biquad, Biquad)| {
            filters.1.tick(
                filters.0.tick(x, SHELF_B, SHELF_A),
                [1.0, -2.0, 1.0],
                HIGH_A,
            )
        };
        let (mut ll, mut rr, mut lr) = (0.0, 0.0, 0.0);
        let steps: Vec<f64> = audio
            .l
            .as_chunks::<STEP>()
            .0
            .iter()
            .zip(audio.r.as_chunks::<STEP>().0.iter())
            .map(|(l, r)| {
                l.iter()
                    .zip(r)
                    .map(|(&l, &r)| {
                        let (l, r) = (f64::from(l), f64::from(r));
                        ll += l * l;
                        rr += r * r;
                        lr += l * r;
                        k(l, &mut left_filters).powi(2) + k(r, &mut right_filters).powi(2)
                    })
                    .sum::<f64>()
                    / STEP as f64
            })
            .collect();
        let gates: Vec<f64> = steps
            .windows(4)
            .map(|b| b.iter().sum::<f64>() / 4.0)
            .filter(|&e| e >= 10f64.powf((-70.0 + 0.691) / 10.0))
            .collect();
        let mean = |sum: f64, count: usize| sum / count.max(1) as f64;
        let relative = 0.1 * mean(gates.iter().sum(), gates.len());
        let (sum, count) = gates
            .iter()
            .filter(|&&v| v >= relative)
            .fold((0.0, 0), |(sum, n), v| (sum + v, n + 1));
        Self {
            loudness: -0.691 + 10.0 * mean(sum, count).log10(),
            peak: 20.0 * f64::from(audio.peak).log10(),
            correlation: (lr / (ll * rr).sqrt().max(1e-18)).clamp(-1.0, 1.0),
        }
    }

    pub fn context(self) -> Value {
        json!({"lufs": self.loudness, "sample_peak_dbfs": self.peak, "stereo_correlation": self.correlation})
    }
}

const BINS: usize = 800;

pub struct LiveLoud {
    sr: u32,
    shelf: ([f64; 3], [f64; 2]),
    high: [f64; 2],
    filt: [(Biquad, Biquad); 2],
    acc: f64,
    n: usize,
    block: usize,
    blocks: [f64; 30],
    filled: usize,
    at: usize,
    hist: [[f32; 3]; 2],
    pub true_peak: f32,
    mom: Box<[(u32, f64); BINS]>,
    st: Box<[(u32, f64); BINS]>,
    ring: [[f32; super::limiter::RING]; 2],
    rat: usize,
    pub program_peak: f32,
}

impl LiveLoud {
    pub fn new(sr: u32) -> Self {
        let fs = f64::from(sr.max(8_000));
        let (f0, g, q) = (1681.974450955533, 3.999843853973347, 0.7071752369554196);
        let k = (std::f64::consts::PI * f0 / fs).tan();
        let vh = 10f64.powf(g / 20.0);
        let vb = vh.powf(0.4996667741545416);
        let a0 = 1.0 + k / q + k * k;
        let shelf = (
            [
                (vh + vb * k / q + k * k) / a0,
                2.0 * (k * k - vh) / a0,
                (vh - vb * k / q + k * k) / a0,
            ],
            [2.0 * (k * k - 1.0) / a0, (1.0 - k / q + k * k) / a0],
        );
        let (f0, q) = (38.13547087602444, 0.5003270373238773);
        let k = (std::f64::consts::PI * f0 / fs).tan();
        let d = 1.0 + k / q + k * k;
        let high = [2.0 * (k * k - 1.0) / d, (1.0 - k / q + k * k) / d];
        LiveLoud {
            sr,
            shelf,
            high,
            filt: Default::default(),
            acc: 0.0,
            n: 0,
            block: (fs / 10.0) as usize,
            blocks: [0.0; 30],
            filled: 0,
            at: 0,
            hist: [[0.0; 3]; 2],
            true_peak: 0.0,
            mom: Box::new([(0, 0.0); BINS]),
            st: Box::new([(0, 0.0); BINS]),
            ring: [[0.0; super::limiter::RING]; 2],
            rat: 0,
            program_peak: 0.0,
        }
    }

    pub fn sr(&self) -> u32 {
        self.sr
    }

    pub fn feed(&mut self, l: &[f32], r: &[f32]) {
        for (&a, &b) in l.iter().zip(r) {
            let mut e = 0.0;
            for (ch, x) in [a, b].into_iter().enumerate() {
                let f = &mut self.filt[ch];
                let y = f.1.tick(
                    f.0.tick(f64::from(x), self.shelf.0, self.shelf.1),
                    [1.0, -2.0, 1.0],
                    self.high,
                );
                e += y * y;
                let h = &mut self.hist[ch];
                let (y0, y1, y2, y3) = (h[0], h[1], h[2], x);
                let mut peak = y2.abs();
                for t in [0.25f32, 0.5, 0.75] {
                    let c1 = 0.5 * (y2 - y0);
                    let c2 = y0 - 2.5 * y1 + 2.0 * y2 - 0.5 * y3;
                    let c3 = 0.5 * (y3 - y0) + 1.5 * (y1 - y2);
                    peak = peak.max((((c3 * t + c2) * t + c1) * t + y1).abs());
                }
                self.true_peak = self.true_peak.max(peak);
                *h = [y1, y2, y3];
                self.ring[ch][self.rat] = x;
            }
            self.rat = (self.rat + 1) % super::limiter::RING;
            let tp = super::limiter::ring_peak(&self.ring[0], self.rat)
                .max(super::limiter::ring_peak(&self.ring[1], self.rat));
            self.program_peak = self.program_peak.max(tp);
            self.acc += e;
            self.n += 1;
            if self.n >= self.block {
                self.blocks[self.at] = self.acc / self.n as f64;
                self.at = (self.at + 1) % self.blocks.len();
                self.filled = (self.filled + 1).min(self.blocks.len());
                self.acc = 0.0;
                self.n = 0;
                if self.filled >= 4 {
                    let e = self.mean_last(4);
                    Self::put(&mut self.mom, e);
                }
                if self.filled >= 30 {
                    let e = self.mean_last(30);
                    Self::put(&mut self.st, e);
                }
            }
        }
    }

    fn mean_last(&self, count: usize) -> f64 {
        let count = count.min(self.filled);
        if count == 0 {
            return 0.0;
        }
        let len = self.blocks.len();
        (1..=count)
            .map(|i| self.blocks[(self.at + len - i) % len])
            .sum::<f64>()
            / count as f64
    }

    fn lufs(e: f64) -> f32 {
        if e <= 1e-12 {
            -70.0
        } else {
            (-0.691 + 10.0 * e.log10()).max(-70.0) as f32
        }
    }

    pub fn short_term(&self) -> f32 {
        Self::lufs(self.mean_last(30))
    }

    pub fn integrated(&self) -> f32 {
        let (n, e) = Self::above(&self.mom, -70.0);
        if n == 0 {
            return -70.0;
        }
        let rel = Self::lufs(e / f64::from(n)) - 10.0;
        let (n, e) = Self::above(&self.mom, rel);
        if n == 0 {
            -70.0
        } else {
            Self::lufs(e / f64::from(n))
        }
    }

    fn put(h: &mut [(u32, f64); BINS], e: f64) {
        let l = Self::lufs(e);
        if l <= -70.0 {
            return;
        }
        let b = (((l + 70.0) * 10.0) as usize).min(BINS - 1);
        h[b].0 += 1;
        h[b].1 += e;
    }

    fn above(h: &[(u32, f64); BINS], gate: f32) -> (u32, f64) {
        h.iter()
            .enumerate()
            .filter(|(b, _)| -70.0 + *b as f32 * 0.1 >= gate - 0.05)
            .fold((0, 0.0), |(n, e), (_, c)| (n + c.0, e + c.1))
    }

    pub fn lra(&self) -> f32 {
        let (n, e) = Self::above(&self.st, -70.0);
        if n < 2 {
            return 0.0;
        }
        let rel = Self::lufs(e / f64::from(n)) - 20.0;
        let first = (((rel + 70.0) * 10.0).max(0.0) as usize).min(BINS - 1);
        let total: u32 = self.st[first..].iter().map(|c| c.0).sum();
        if total < 2 {
            return 0.0;
        }
        let q = |p: f32| {
            let want = ((total - 1) as f32 * p).round() as u32;
            let mut seen = 0;
            for (b, c) in self.st.iter().enumerate().skip(first) {
                seen += c.0;
                if seen > want {
                    return -70.0 + b as f32 * 0.1;
                }
            }
            0.0
        };
        q(0.95) - q(0.10)
    }

    pub fn program_peak_db(&self) -> f32 {
        20.0 * self.program_peak.max(1e-9).log10()
    }

    pub fn reset_program(&mut self) {
        self.mom.fill((0, 0.0));
        self.st.fill((0, 0.0));
        self.program_peak = 0.0;
    }

    pub fn momentary(&self) -> f32 {
        Self::lufs(self.mean_last(4))
    }
}

pub(super) fn fit_target(p: &Value, slot: usize, target: f32) -> Result<(Value, String), String> {
    let mut q = p.clone();
    let measure = |q: &Value| -> Result<f32, String> {
        let song = model::build(q, &Mode::Song, &[], &[]);
        let end = song.length + 1.0;
        let mix = super::engine::render_span(std::sync::Arc::new(song), 0.0, end)?;
        let mut m = LiveLoud::new(48_000);
        m.feed(&mix.l, &mix.r);
        Ok(m.integrated())
    };
    if !q["mixer"]["master"]["fx"][slot].is_object() {
        return Err("На мастере нет «Мастера» в этом слоте.".into());
    }
    let unity = f64::from(super::engine::MASTER_UNITY);
    q["mixer"]["master"]["vol"] = json!(unity);
    let mut loud = q["mixer"]["master"]["fx"][slot]["p"]["loud"]
        .as_f64()
        .unwrap_or(4.0)
        .clamp(0.0, 12.0);
    let mut got = measure(&q)?;
    if got <= -69.0 {
        return Err("В песне тишина — подгонять нечего.".into());
    }
    for _ in 0..5 {
        let err = f64::from(target - got);
        if err.abs() < 0.3 {
            break;
        }
        let next = (loud + err).clamp(0.0, 12.0);
        if (next - loud).abs() < 0.05 {
            break;
        }
        loud = next;
        q["mixer"]["master"]["fx"][slot]["p"]["loud"] = json!(loud);
        got = measure(&q)?;
    }
    let mut vol = unity;
    let err = target - got;
    if err < -0.3 {
        vol = unity * 10f64.powf(f64::from(err) / 20.0);
        q["mixer"]["master"]["vol"] = json!(vol);
        got += err;
    }
    let short = target - got;
    let mut note = format!(
        "{got:.1} LUFS: «Громкость» {loud:+.1} дБ, фейдер мастера {:+.1} дБ",
        20.0 * (vol / unity).log10()
    )
    .replace('.', ",")
    .replace('-', "−");
    if short > 0.5 {
        note.push_str(" — громче не вышло: «Громкость» на пределе, добавь плотности");
    }
    Ok((q, note))
}

#[cfg(test)]
mod live_tests {
    use super::*;

    #[test]
    fn sine_peak_minus_17_reads_about_minus_17_lufs() {
        for sr in [44_100u32, 48_000] {
            let mut m = LiveLoud::new(sr);
            let amp = 10f32.powf(-20.0 / 20.0) * std::f32::consts::SQRT_2;
            let x: Vec<f32> = (0..sr as usize * 4)
                .map(|i| (std::f32::consts::TAU * 997.0 * i as f32 / sr as f32).sin() * amp)
                .collect();
            m.feed(&x, &x);
            let st = m.short_term();
            assert!((st - (-17.0)).abs() < 0.6, "{sr}: {st}");
            let tp = 20.0 * m.true_peak.log10();
            assert!((tp - (-17.0)).abs() < 0.5, "true peak {tp}");
        }
    }

    fn small_song(target: f64) -> Value {
        json!({
            "id": "fit-test", "updated": 1, "tempo": 120, "meter": [4, 4], "key": "Cm",
            "tracks": [{"name": "Пиксель", "instrument": "элизиум", "ely": {"id": "pixel", "params": {}}},
                       {"name": "Бас", "instrument": "элизиум", "ely": {"id": "razlom", "params": {}}}],
            "patterns": [{"id": 1, "beats": 8.0, "notes": [
                {"track": 0, "pitch": 60, "start": 0, "dur": 2, "vel": 110}, {"track": 0, "pitch": 63, "start": 2, "dur": 2, "vel": 100},
                {"track": 0, "pitch": 67, "start": 4, "dur": 2, "vel": 105}, {"track": 1, "pitch": 36, "start": 0, "dur": 8, "vel": 100}]}],
            "clips": [{"lane": 0, "pattern": 1, "start": 0.0}, {"lane": 0, "pattern": 1, "start": 8.0}],
            "mixer": {"inserts": [], "master": {"vol": 0.8, "fx": [{"type": "master", "on": true, "mix": 1.0,
                "p": {"density": 0.3, "loud": 2.0, "target": target}}]}},
        })
    }

    #[test]
    fn the_master_fits_its_target_loudness() {
        for target in [-16.0f32, -30.0] {
            let p = small_song(f64::from(target));
            let (fitted, note) = fit_target(&p, 0, target).expect("подгон");
            let song = model::build(&fitted, &Mode::Song, &[], &[]);
            let len = song.length;
            let mix =
                super::super::engine::render_span(std::sync::Arc::new(song), 0.0, len).unwrap();
            let mut m = LiveLoud::new(48_000);
            m.feed(&mix.l, &mix.r);
            let got = m.integrated();
            assert!(
                (got - target).abs() < 0.6,
                "цель {target}: вышло {got} ({note})"
            );
        }
    }

    fn sine(sr: u32, secs: f32, lufs_target: f32) -> Vec<f32> {
        let amp = 10f32.powf((lufs_target - 3.0) / 20.0) * std::f32::consts::SQRT_2;
        (0..(sr as f32 * secs) as usize)
            .map(|i| (std::f32::consts::TAU * 997.0 * i as f32 / sr as f32).sin() * amp)
            .collect()
    }

    #[test]
    fn integrated_loudness_gates_out_silence() {
        let mut m = LiveLoud::new(48_000);
        let x = sine(48_000, 6.0, -17.0);
        m.feed(&x, &x);
        let quiet = vec![0.0f32; 48_000 * 6];
        m.feed(&quiet, &quiet);
        let i = m.integrated();
        assert!((i - (-17.0)).abs() < 0.6, "интегральная {i}");
    }

    #[test]
    fn loudness_range_spans_quiet_and_loud_parts() {
        let mut m = LiveLoud::new(48_000);
        for t in [-17.0, -27.0] {
            let x = sine(48_000, 10.0, t);
            m.feed(&x, &x);
        }
        let lra = m.lra();
        assert!((lra - 10.0).abs() < 1.5, "LRA {lra}");
        m.reset_program();
        assert!(m.integrated() <= -69.0, "после сброса — пусто");
    }

    #[test]
    fn program_true_peak_is_interpolated() {
        let mut m = LiveLoud::new(48_000);
        let x: Vec<f32> = (0..48_000)
            .map(|i| {
                0.5 * (std::f32::consts::TAU * 12_000.0 * i as f32 / 48_000.0
                    + std::f32::consts::FRAC_PI_4)
                    .sin()
            })
            .collect();
        m.feed(&x, &x);
        let tp = m.program_peak_db();
        assert!((tp - (-6.02)).abs() < 0.15, "истинный пик {tp}");
    }
}

fn fx(key: &str, params: Value) -> Value {
    json!({"type": key, "on": true, "mix": 1, "p": params})
}

pub(super) fn analyze(p: &Value, mode: &Mode, at: f64) -> Result<(Sample, Meter), String> {
    if p["mixer"]["master"]["fx"].as_array().map_or(0, Vec::len) >= 10 {
        return Err("На мастере нет свободного слота для лимитера.".into());
    }
    let audio = audition_render(model::build(p, mode, &[], &[]), at, SECONDS)?;
    let met = Meter::read(&audio);
    if !met.loudness.is_finite() || met.peak < -65.0 {
        return Err("В выбранном отрывке тишина. Поставь курсор на звучащий участок.".into());
    }
    Ok((audio, met))
}

pub(super) fn fit(
    p: &mut Value,
    mode: &Mode,
    at: f64,
    target: f64,
    before: Meter,
    tone: &Value,
) -> Result<(Sample, Meter, String), String> {
    let master = project::insert_mut(p, 0).ok_or("Мастер недоступен.")?;
    let slots = project::arr(master, "fx");
    let available = 10usize.saturating_sub(slots.len());
    if available == 0 {
        return Err("На мастере нет свободного слота.".into());
    }
    let mut names = Vec::new();
    let val = |key: &str, low: f64, high: f64, def: f64| -> f64 {
        tone[key]
            .as_f64()
            .filter(|v| v.is_finite())
            .unwrap_or(def)
            .clamp(low, high)
    };
    let (lo, mid, hi) = (
        val("lo", -3.0, 3.0, 0.0),
        val("mid", -3.0, 3.0, 0.0),
        val("hi", -3.0, 3.0, 0.0),
    );
    let width = val("width", 0.75, 1.2, 1.0);
    let crest = before.peak - before.loudness;
    let glue = val("glue", 0.0, 1.0, ((crest - 10.0) / 14.0).clamp(0.0, 0.55));
    if names.len() + 1 < available && lo.abs() + mid.abs() + hi.abs() > 0.15 {
        slots.push(fx("eq", json!({"lo": lo, "mid": mid, "hi": hi})));
        names.push("EQ");
    }
    if names.len() + 1 < available && glue > 0.05 {
        slots.push(fx(
            "comp",
            json!({"threshold": (before.peak - 8.0).clamp(-32.0, -5.0),
            "ratio": 1.0 + 1.8 * glue, "attack": 25, "release": 140, "makeup": 0}),
        ));
        names.push("Компрессор");
    }
    if names.len() + 1 < available && (width - 1.0).abs() > 0.025 {
        let w = if before.correlation < 0.15 {
            width.min(1.0)
        } else {
            width
        };
        if (w - 1.0).abs() > 0.025 {
            slots.push(fx("stereo", json!({"width": w, "mono_bass": 0})));
            names.push("Стерео M/S");
        }
    }
    let index = slots.len();
    let mut gain = (target - before.loudness).clamp(-12.0, 18.0);
    slots.push(fx(
        "limiter",
        json!({"ceiling": -1.2, "input": gain, "release": 85}),
    ));
    names.push("Лимитер");
    p["mixer"]["master"]["vol"] = json!(super::engine::MASTER_UNITY);
    let mut best: Option<(Sample, Meter, f64)> = None;
    for _ in 0..3 {
        p["mixer"]["master"]["fx"][index]["p"]["input"] = json!(gain);
        let audio = audition_render(model::build(p, mode, &[], &[]), at, SECONDS)?;
        let met = Meter::read(&audio);
        if !met.loudness.is_finite() {
            return Err("Цепочка заглушила отрывок.".into());
        }
        let error = target - met.loudness;
        if best
            .as_ref()
            .is_none_or(|(_, m, _)| error.abs() < (target - m.loudness).abs())
        {
            best = Some((audio, met, gain));
        }
        let next = (gain + error).clamp(-12.0, 18.0);
        if error.abs() < 0.35 || (next - gain).abs() < 0.05 {
            break;
        }
        gain = next;
    }
    let (audio, met, best_gain) = best.ok_or("Нет измерений отрывка.")?;
    p["mixer"]["master"]["fx"][index]["p"]["input"] = json!(best_gain);
    Ok((audio, met, names.join(" → ")))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn stereo_reference_level_and_silence_gate() {
        let l: Vec<f32> = (0..48_000)
            .map(|i| (std::f32::consts::TAU * i as f32 / 48.0).sin() * 0.1)
            .collect();
        let audio = Sample {
            sr: 48_000,
            peak: 0.1,
            r: l.clone(),
            l,
        };
        let met = Meter::read(&audio);
        assert!((met.loudness + 20.0).abs() < 0.1, "{}", met.loudness);
        assert!((met.peak + 20.0).abs() < 0.01);
        assert!((met.correlation - 1.0).abs() < 0.001);
        let silence = Sample {
            sr: 48_000,
            peak: 0.0,
            l: vec![0.0; 48_000],
            r: vec![0.0; 48_000],
        };
        assert!(!Meter::read(&silence).loudness.is_finite());
    }
}
