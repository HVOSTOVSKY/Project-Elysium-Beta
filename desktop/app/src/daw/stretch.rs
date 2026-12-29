
use std::sync::{Arc, OnceLock};

use super::model::Sample;

#[derive(Clone, Copy, Debug, PartialEq)]
struct Grain {
    win: usize,
    hop: usize,
    search: i32,
    coarse: i32,
}

const SHORT: Grain = Grain {
    win: 512,
    hop: 128,
    search: 160,
    coarse: 4,
};
const LONG: Grain = Grain {
    win: 2048,
    hop: 512,
    search: 512,
    coarse: 8,
};

impl Grain {
    fn window(self) -> &'static [f32] {
        static SHORT_W: OnceLock<Vec<f32>> = OnceLock::new();
        static LONG_W: OnceLock<Vec<f32>> = OnceLock::new();
        let slot = if self.win == LONG.win {
            &LONG_W
        } else {
            &SHORT_W
        };
        slot.get_or_init(|| {
            let hann: Vec<f32> = (0..self.win)
                .map(|k| 0.5 - 0.5 * (std::f32::consts::TAU * k as f32 / self.win as f32).cos())
                .collect();
            let grains = self.win / self.hop + 2;
            let mut acc = vec![0.0f32; grains * self.hop + self.win];
            for grain in 0..grains {
                for (k, w) in hann.iter().enumerate() {
                    acc[grain * self.hop + k] += w;
                }
            }
            let scale = 1.0 / acc[self.win].max(1.0);
            hann.into_iter().map(|w| w * scale).collect()
        })
    }
}

#[derive(Clone, Debug, PartialEq)]
pub struct Spec {
    pub offset: f64,
    pub speed: f32,
    pub pitch: f32,
    pub loop_on: bool,
    pub loop_a: f32,
    pub loop_b: f32,
    pub span: f64,
    pub warps: Vec<f64>,
    pub tonal: bool,
}

pub fn spec(
    offset_beats: f64,
    speed: f32,
    pitch: f32,
    (loop_on, loop_a, loop_b): (bool, f32, f32),
    tempo: f64,
    span_beats: f64,
    warps: &[f32],
) -> Spec {
    let tempo = tempo.max(20.0);
    Spec {
        offset: (offset_beats.max(0.0) * 60.0 / tempo).max(0.0),
        speed: speed.clamp(0.25, 4.0),
        pitch: pitch.clamp(-24.0, 24.0),
        loop_on: loop_on && loop_b > loop_a + 0.005,
        loop_a: loop_a.clamp(0.0, 1.0),
        loop_b: loop_b.clamp(0.0, 1.0),
        span: (span_beats.max(0.0) * 60.0 / tempo).max(0.0),
        warps: warps.iter().map(|m| (*m as f64).clamp(0.0, 1.0)).collect(),
        tonal: false,
    }
}

pub fn window_beats(offset: f64, proposed: f64, file_beats: f64, speed: f32) -> f64 {
    let room = ((file_beats - offset.max(0.0)) / speed.max(0.25) as f64).max(0.25);
    proposed.clamp(0.25, room)
}

pub fn length_speed(speed: f32, old_beats: f64, new_beats: f64) -> (f64, f32) {
    let old = old_beats.max(0.25);
    let min_len = (speed as f64 * old / 4.0).max(0.25);
    let max_len = (speed as f64 * old / 0.25).max(min_len);
    let beats = new_beats.clamp(min_len, max_len);
    let next = (speed as f64 * old / beats).clamp(0.25, 4.0) as f32;
    (beats, next)
}

#[cfg(test)]
fn warp_source(out_sec: f64, span: f64, offset: f64, speed: f32, marks: &[f64], dur: f64) -> f64 {
    let table = warp_table(span, offset, speed, marks, dur);
    warp_at(&table, out_sec, span, offset, speed)
}

fn warp_table(span: f64, offset: f64, speed: f32, marks: &[f64], dur: f64) -> Vec<f64> {
    if marks.len() < 2 || span <= 1e-4 || dur <= 0.0 {
        return Vec::new();
    }
    let end = (offset + span * speed as f64).min(dur);
    let mut src = vec![offset.max(0.0)];
    for &mark in marks {
        let at = mark.clamp(0.0, 1.0) * dur;
        if at > src[0] + 1e-4 && at < end - 1e-4 {
            src.push(at);
        }
    }
    src.push(end.max(src[0] + 1e-4));
    src.sort_by(|a, b| a.total_cmp(b));
    src.dedup_by(|a, b| (*a - *b).abs() < 1e-4);
    if src.len() < 2 {
        return Vec::new();
    }
    src
}

fn warp_at(src: &[f64], out_sec: f64, span: f64, offset: f64, speed: f32) -> f64 {
    let n = src.len();
    if n < 2 {
        return offset + out_sec * speed as f64;
    }
    let x = out_sec.clamp(0.0, span);
    let i = (((x / span) * (n - 1) as f64).floor() as usize + 1).clamp(1, n - 1);
    let o0 = span * ((i - 1) as f64) / ((n - 1) as f64);
    let o1 = span * (i as f64) / ((n - 1) as f64);
    let u = if o1 > o0 { (x - o0) / (o1 - o0) } else { 0.0 };
    src[i - 1] + (src[i] - src[i - 1]) * u
}

pub struct Player {
    sample: Arc<Sample>,
    out_sr: u32,
    spec: Spec,
    direct: bool,
    fast: Option<i64>,
    origin: usize,
    out_l: Vec<f32>,
    out_r: Vec<f32>,
    next_grain: i32,
    table: Vec<f64>,
    g: Grain,
    lag: Vec<(i64, f32)>,
}

impl Player {
    pub fn new(sample: Arc<Sample>, out_sr: u32, spec: Spec) -> Self {
        let direct =
            spec.warps.len() < 2 && (spec.speed - 1.0).abs() < 1e-3 && spec.pitch.abs() < 1e-3;
        let dur = sample.l.len() as f64 / sample.sr.max(1) as f64;
        let table = warp_table(spec.span, spec.offset, spec.speed, &spec.warps, dur);
        let g = if spec.tonal && spec.warps.len() < 2 {
            LONG
        } else {
            SHORT
        };
        let off = spec.offset * f64::from(sample.sr.max(1));
        let fast = (direct
            && !spec.loop_on
            && sample.sr == out_sr.max(1)
            && table.is_empty()
            && (off - off.round()).abs() < 1e-6)
            .then(|| off.round() as i64);
        Player {
            sample,
            out_sr: out_sr.max(1),
            spec,
            direct,
            fast,
            origin: 0,
            out_l: Vec::new(),
            out_r: Vec::new(),
            next_grain: 0,
            table,
            g,
            lag: Vec::new(),
        }
    }

    pub fn at(&mut self, index: usize) -> (f32, f32) {
        if self.sample.l.len() < 2 {
            return (0.0, 0.0);
        }
        if let Some(end) = self.audible()
            && index >= end
        {
            return (0.0, 0.0);
        }
        if let Some(off) = self.fast {
            let i = index as i64 + off;
            let n = self.sample.l.len() as i64;
            if (0..n - 1).contains(&i) {
                return (self.sample.l[i as usize], self.sample.r[i as usize]);
            }
            if i < 0 || i >= n {
                return (0.0, 0.0);
            }
        }
        if self.direct {
            let secs = self.source_secs(index as f64 / self.out_sr as f64);
            return self.read_secs(secs);
        }
        let need = (index / self.g.hop) as i32;
        if self.out_l.is_empty() || index < self.origin || need > self.next_grain + 16 {
            self.restart(need);
        }
        while self.next_grain <= need {
            self.mix_grain(self.next_grain);
            self.next_grain += 1;
        }
        let local = index - self.origin;
        let sample = if local < self.out_l.len() {
            (self.out_l[local], self.out_r[local])
        } else {
            (0.0, 0.0)
        };
        self.discard(index);
        sample
    }

    fn audible(&self) -> Option<usize> {
        if self.spec.loop_on {
            return None;
        }
        if self.spec.warps.len() >= 2 && self.spec.span > 0.0 {
            return Some((self.spec.span * self.out_sr as f64).ceil() as usize);
        }
        let dur = self.sample.l.len() as f64 / self.sample.sr.max(1) as f64;
        let avail = (dur - self.spec.offset).max(0.0) / self.spec.speed.max(0.05) as f64;
        Some((avail * self.out_sr as f64).ceil() as usize)
    }

    fn source_secs(&self, out_sec: f64) -> f64 {
        warp_at(
            &self.table,
            out_sec,
            self.spec.span,
            self.spec.offset,
            self.spec.speed,
        )
    }

    fn restart(&mut self, need: i32) {
        let first = need - (self.g.win / self.g.hop) as i32 + 1;
        self.origin = if first < 0 {
            0
        } else {
            first as usize * self.g.hop
        };
        self.next_grain = first;
        self.out_l.clear();
        self.out_r.clear();
    }

    fn discard(&mut self, index: usize) {
        let keep = index.saturating_sub(self.g.win * 2);
        if keep <= self.origin + 4096 {
            return;
        }
        let drop = keep - self.origin;
        if drop < self.out_l.len() {
            self.out_l.drain(0..drop);
            self.out_r.drain(0..drop);
            self.origin = keep;
        }
    }

    fn mix_grain(&mut self, grain: i32) {
        let step =
            2f64.powf(self.spec.pitch as f64 / 12.0) * self.sample.sr as f64 / self.out_sr as f64;
        let base = self.grain_base(grain);
        self.prep_lag(step, base);
        let delta = self.best_delta(grain, step, base);
        let window = self.g.window();
        for (k, &w) in window.iter().enumerate() {
            let dest = grain * self.g.hop as i32 + k as i32;
            if dest < self.origin as i32 {
                continue;
            }
            let local = dest as usize - self.origin;
            if self.out_l.len() <= local {
                self.out_l.resize(local + 1, 0.0);
                self.out_r.resize(local + 1, 0.0);
            }
            let (l, r) = self.grain_sample(base, k, delta, step);
            self.out_l[local] += l * w;
            self.out_r[local] += r * w;
        }
    }

    fn best_delta(&self, grain: i32, step: f64, base: f64) -> f64 {
        let g = self.g;
        let overlap = g.win - g.hop;
        let start = grain * g.hop as i32 - self.origin as i32;
        if start < 0 || start as usize + overlap > self.out_l.len() {
            return 0.0;
        }
        let mut energy = 0.0f32;
        for k in 0..overlap {
            let at = start as usize + k;
            energy += self.out_l[at].abs() + self.out_r[at].abs();
        }
        if energy < 1e-4 {
            return 0.0;
        }
        let mut best_d = 0i32;
        let mut best = f32::MIN;
        let mut d = -g.search;
        while d <= g.search {
            let score = self.corr_any(grain, d, step, overlap, base, g.coarse as usize);
            if score > best {
                best = score;
                best_d = d;
            }
            d += g.coarse;
        }
        let coarse = best_d;
        for d in coarse - g.coarse..=coarse + g.coarse {
            let score = self.corr_any(grain, d, step, overlap, base, (g.coarse / 2) as usize);
            if score > best {
                best = score;
                best_d = d;
            }
        }
        best_d as f64
    }

    fn prep_lag(&mut self, step: f64, base: f64) {
        self.lag.clear();
        if self.spec.loop_on {
            return;
        }
        let overlap = self.g.win - self.g.hop;
        let sr = self.sample.sr as f64;
        for k in 0..overlap {
            let pos = (base + ((k as f64 - self.g.win as f64 / 2.0) * step) / sr) * sr;
            let i = pos.floor();
            self.lag.push((i as i64, (pos - i) as f32));
        }
    }

    fn corr_any(
        &self,
        grain: i32,
        delta: i32,
        step: f64,
        overlap: usize,
        base: f64,
        stride: usize,
    ) -> f32 {
        if self.lag.len() != overlap {
            return self.corr(grain, delta, step, overlap, base, stride);
        }
        let start = (grain * self.g.hop as i32 - self.origin as i32) as usize;
        let src = &self.sample.l;
        let n = src.len() as i64;
        let mut score = 0.0f32;
        for k in (0..overlap).step_by(stride) {
            let (i0, f) = self.lag[k];
            let i = i0 + delta as i64;
            let v = if i >= 0 && i < n - 2 {
                let a = src[i as usize];
                a + (src[i as usize + 1] - a) * f
            } else if i < 0 || i >= n {
                0.0
            } else {
                linear(src, i as f64 + f as f64)
            };
            score += self.out_l[start + k] * v;
        }
        score
    }

    fn corr(
        &self,
        grain: i32,
        delta: i32,
        step: f64,
        overlap: usize,
        base: f64,
        stride: usize,
    ) -> f32 {
        let start = (grain * self.g.hop as i32 - self.origin as i32) as usize;
        let mut score = 0.0f32;
        for k in (0..overlap).step_by(stride) {
            let secs = base
                + (delta as f64 + (k as f64 - self.g.win as f64 / 2.0) * step)
                    / self.sample.sr as f64;
            score += self.out_l[start + k] * self.read_left(secs);
        }
        score
    }

    fn grain_base(&self, grain: i32) -> f64 {
        let center =
            (grain * self.g.hop as i32 + self.g.win as i32 / 2) as f64 / self.out_sr as f64;
        self.source_secs(center)
    }

    fn grain_sample(&self, base: f64, k: usize, delta: f64, step: f64) -> (f32, f32) {
        let secs =
            base + (delta + (k as f64 - self.g.win as f64 / 2.0) * step) / self.sample.sr as f64;
        self.read_secs(secs)
    }

    fn read_secs(&self, secs: f64) -> (f32, f32) {
        let sr = self.sample.sr.max(1) as f64;
        let dur = self.sample.l.len() as f64 / sr;
        let Some(pos) = self.map_secs(secs, dur) else {
            return (0.0, 0.0);
        };
        let mut l = interp(&self.sample.l, pos * sr);
        let mut r = interp(&self.sample.r, pos * sr);
        if self.spec.loop_on {
            let (a, b) = self.loop_secs(dur);
            let fade = 0.008;
            let dist = b - pos;
            if (0.0..fade).contains(&dist) {
                let w = (dist / fade) as f32;
                let back = (a + (fade - dist)) * sr;
                l = l * w + interp(&self.sample.l, back) * (1.0 - w);
                r = r * w + interp(&self.sample.r, back) * (1.0 - w);
            }
        }
        (l, r)
    }

    fn read_left(&self, secs: f64) -> f32 {
        let sr = self.sample.sr.max(1) as f64;
        let dur = self.sample.l.len() as f64 / sr;
        self.map_secs(secs, dur)
            .map_or(0.0, |pos| linear(&self.sample.l, pos * sr))
    }

    fn map_secs(&self, mut secs: f64, dur: f64) -> Option<f64> {
        if !self.spec.loop_on {
            return (0.0..dur).contains(&secs).then_some(secs);
        }
        let (a, b) = self.loop_secs(dur);
        let span = (b - a).max(1.0 / self.sample.sr.max(1) as f64);
        if secs >= b {
            secs = a + (secs - a).rem_euclid(span);
        }
        (0.0..dur).contains(&secs).then_some(secs)
    }

    fn loop_secs(&self, dur: f64) -> (f64, f64) {
        let a = (self.spec.loop_a as f64).clamp(0.0, 0.98) * dur;
        let b = (self.spec.loop_b as f64).clamp(self.spec.loop_a as f64 + 0.01, 1.0) * dur;
        (a, b.max(a + 1.0 / self.sample.sr.max(1) as f64))
    }
}

fn linear(buf: &[f32], pos: f64) -> f32 {
    if buf.len() < 2 {
        return 0.0;
    }
    let pos = pos.clamp(0.0, buf.len() as f64 - 1.001);
    let i = pos as usize;
    let frac = (pos - i as f64) as f32;
    buf[i] + (buf[i + 1] - buf[i]) * frac
}

fn interp(buf: &[f32], pos: f64) -> f32 {
    if buf.len() < 2 {
        return 0.0;
    }
    super::interp::hermite(buf, pos.clamp(0.0, buf.len() as f64 - 1.001))
}

const RHYTHM_CONTRAST: f32 = 1.5;
const MIN_HITS_PER_SEC: f32 = 0.4;

const ENV_SPAN: usize = 4;

fn onset_env(mono: &[f32], sr: u32) -> (Vec<f32>, usize) {
    let hop = (sr as usize / 200).max(1);
    let frames: Vec<f32> = mono
        .chunks(hop)
        .map(|f| f.iter().fold(0.0f32, |acc, x| acc + x * x) / f.len() as f32)
        .collect();
    let mut prev = 0.0f32;
    let mut sum = 0.0f32;
    let mut env = Vec::with_capacity(frames.len());
    for (i, &e) in frames.iter().enumerate() {
        sum += e;
        if i >= ENV_SPAN {
            sum -= frames[i - ENV_SPAN];
        }
        let energy = sum / ENV_SPAN.min(i + 1) as f32;
        env.push((energy - prev).max(0.0));
        prev = energy;
    }
    (env, hop)
}

pub fn detect_bpm(mono: &[f32], sr: u32) -> f32 {
    rhythm(mono, sr).0
}

pub fn rhythm(mono: &[f32], sr: u32) -> (f32, f32) {
    if mono.len() < sr as usize / 2 || sr == 0 {
        return (0.0, 0.0);
    }
    let secs = mono.len() as f32 / sr as f32;
    if (strong_onsets(mono, sr).0.len() as f32) < (secs * MIN_HITS_PER_SEC).max(2.0) {
        return (0.0, 0.0);
    }
    let (env, hop) = onset_env(mono, sr);
    if env.iter().all(|x| *x < 1e-8) {
        return (0.0, 0.0);
    }
    let frame_hz = sr as f32 / hop as f32;
    let score = |bpm: f32| -> f32 {
        let lag = (frame_hz * 60.0 / bpm).round() as usize;
        if lag < 2 || lag * 2 >= env.len() {
            return 0.0;
        }
        let mut corr = 0.0f32;
        let mut n = 0usize;
        let mut i = 0;
        while i + lag < env.len() {
            corr += env[i] * env[i + lag];
            n += 1;
            i += 1;
        }
        if n == 0 { 0.0 } else { corr / n as f32 }
    };
    let mut best_bpm = 120.0f32;
    let mut best = 0.0f32;
    let mut all = Vec::with_capacity(221);
    let mut bpm = 70.0f32;
    while bpm <= 180.0 {
        let corr = score(bpm);
        all.push(corr);
        if corr > best {
            best = corr;
            best_bpm = bpm;
        }
        bpm += 0.5;
    }
    all.sort_by(|a, b| a.total_cmp(b));
    let median = all[all.len() / 2];
    let contrast = if median > 1e-12 {
        best / median
    } else if best > 0.0 {
        f32::MAX
    } else {
        0.0
    };
    if contrast < RHYTHM_CONTRAST {
        return (0.0, contrast);
    }
    let doubled = best_bpm * 2.0;
    let tempo = if doubled <= 180.0 && score(doubled) > best * 0.85 {
        doubled
    } else {
        best_bpm
    };
    (tempo, contrast)
}

pub fn bpm_in_name(name: &str) -> f32 {
    let low = name.to_lowercase();
    let Some(at) = low.find("bpm") else {
        return 0.0;
    };
    let head = low[..at].trim_end_matches([' ', '_', '-']);
    let start = head
        .char_indices()
        .rev()
        .find(|(_, c)| !(c.is_ascii_digit() || *c == '.'))
        .map_or(0, |(i, c)| i + c.len_utf8());
    head[start..]
        .parse::<f32>()
        .ok()
        .filter(|b| (40.0..=300.0).contains(b))
        .unwrap_or(0.0)
}

pub fn fit_to_tempo(file_secs: f64, sample_bpm: f32, project_bpm: f64, bar: f64) -> (f32, f64) {
    let bar = bar.max(0.25);
    let raw = file_secs.max(0.01) * sample_bpm as f64 / 60.0;
    let beats = (raw / bar).round().max(1.0) * bar;
    let speed = (file_secs * project_bpm.max(20.0) / 60.0 / beats).clamp(0.25, 4.0) as f32;
    (speed, beats)
}

pub const MAX_SLICES: usize = 64;
const JUMP_DB: f32 = 6.0;
const FLOOR_DB: f32 = -35.0;
const POST: usize = 4; // Four 5 ms frames after the event
const PRE: usize = 18; // 90 ms before the event
const PRE_GAP: usize = 2; // Leave a gap to exclude the attack from the baseline.

fn strong_onsets(mono: &[f32], sr: u32) -> (Vec<usize>, usize) {
    let hop = (sr as usize / 200).max(1);
    let frames: Vec<f64> = mono
        .chunks(hop)
        .map(|f| f.iter().fold(0.0f64, |a, x| a + (*x as f64) * (*x as f64)) / f.len() as f64)
        .collect();
    let n = frames.len();
    let mut prefix = Vec::with_capacity(n + 1);
    prefix.push(0.0f64);
    for e in &frames {
        prefix.push(prefix.last().copied().unwrap_or(0.0) + e);
    }
    let mean = |a: usize, b: usize| (prefix[b] - prefix[a]) / (b - a).max(1) as f64;
    let jump = 10f64.powf(JUMP_DB as f64 / 10.0);
    let floor = 10f64.powf(FLOOR_DB as f64 / 10.0); // Energy-based selection
    let gap = (0.08 * sr as f32 / hop as f32).round().max(1.0) as usize;
    let mut out: Vec<usize> = Vec::new();
    let mut i = PRE_GAP + 1;
    while i + POST <= n {
        let post = mean(i, i + POST);
        let pre = mean(i.saturating_sub(PRE + PRE_GAP), i - PRE_GAP).max(1e-12);
        if post >= floor && post >= pre * jump {
            let mut best = i;
            let mut rise = f64::MIN;
            for k in i..(i + POST + 2).min(n) {
                let d = frames[k] - if k > 0 { frames[k - 1] } else { 0.0 };
                if d > rise {
                    rise = d;
                    best = k;
                }
            }
            if out.last().is_none_or(|last| best >= last + gap) {
                out.push(best);
            }
            i = best + gap;
            continue;
        }
        i += 1;
    }
    (out, hop)
}

pub fn detect_slices(mono: &[f32], sr: u32) -> Vec<f32> {
    if mono.len() < sr as usize / 10 || sr == 0 {
        return Vec::new();
    }
    let (hits, hop) = strong_onsets(mono, sr);
    if hits.len() < 2 {
        return Vec::new();
    }
    hits.into_iter()
        .take(MAX_SLICES)
        .map(|i| (i * hop) as f32 / mono.len() as f32)
        .collect()
}

#[cfg(test)]
mod tests {
    #[test]
    fn the_prepared_lag_correlation_matches_the_old_one() {
        let sample = tone(48_000, 1.0, 233.0);
        for (speed, pitch) in [(0.8f32, 0.0f32), (1.25, 0.0), (1.0, 3.0), (1.1, -5.0)] {
            let spec = spec(0.0, speed, pitch, (false, 0.0, 1.0), 120.0, 2.0, &[]);
            let mut p = Player::new(Arc::clone(&sample), 48_000, spec);
            let step = 2f64.powf(pitch as f64 / 12.0);
            let overlap = p.g.win - p.g.hop;
            let mut checked = 0;
            for i in (0..90_000).step_by(997) {
                p.at(i);
                let grain = p.next_grain - 1;
                let base = p.grain_base(grain);
                let start = grain * p.g.hop as i32 - p.origin as i32;
                if start < 0 || start as usize + overlap > p.out_l.len() {
                    continue;
                }
                p.prep_lag(step, base);
                for d in [-p.g.search, -7, 0, 5, p.g.search] {
                    let old = p.corr(grain, d, step, overlap, base, 2);
                    let new = p.corr_any(grain, d, step, overlap, base, 2);
                    assert!(
                        (old - new).abs() <= 1e-4 * (1.0 + old.abs()),
                        "скорость {speed}, высота {pitch}, сдвиг {d}: {old} против {new}"
                    );
                }
                checked += 1;
            }
            assert!(checked > 20, "проверено гранул: {checked}");
        }
    }

    #[test]
    fn the_fast_clip_path_matches_interpolation() {
        use std::sync::Arc;
        let sr = 48_000u32;
        let l: Vec<f32> = (0..48_000)
            .map(|i| ((i * 7919) % 997) as f32 / 500.0 - 1.0)
            .collect();
        let sample = Arc::new(crate::daw::model::Sample {
            sr,
            l: l.clone(),
            r: l.clone(),
            peak: 1.0,
        });
        for (offset, fast) in [(0.25f64, true), (0.25 + 0.3 / 48_000.0, false)] {
            let spec = Spec {
                offset,
                speed: 1.0,
                pitch: 0.0,
                loop_on: false,
                loop_a: 0.0,
                loop_b: 1.0,
                span: 0.1,
                warps: Vec::new(),
                tonal: false,
            };
            let mut p = Player::new(sample.clone(), sr, spec.clone());
            assert_eq!(p.fast.is_some(), fast, "смещение {offset}");
            let mut slow = Player::new(sample.clone(), sr, spec);
            slow.fast = None;
            for i in [0usize, 1, 100, 2_000, 35_998, 35_999, 36_000, 40_000] {
                let (want, _) = slow.at(i);
                let (a, _) = p.at(i);
                assert!((a - want).abs() < 1e-6, "отсчёт {i}: {a} против {want}");
            }
        }
    }

    #[test]
    fn warped_long_loop_is_cheap_enough_for_realtime() {
        use std::sync::Arc;
        let sr = 48_000u32;
        let n = sr as usize * 60;
        let l: Vec<f32> = (0..n).map(|i| (i as f32 * 0.013).sin() * 0.3).collect();
        let sample = Arc::new(crate::daw::model::Sample {
            sr,
            l: l.clone(),
            r: l,
            peak: 0.3,
        });
        let warps: Vec<f64> = (1..240).map(|k| k as f64 / 240.0).collect();
        let spec = Spec {
            offset: 0.0,
            speed: 1.04,
            pitch: 0.0,
            loop_on: false,
            loop_a: 0.0,
            loop_b: 1.0,
            span: 57.0,
            warps,
            tonal: false,
        };
        let mut acc = 0.0f32;
        let spent = best_cpu(|| {
            let mut p = Player::new(sample.clone(), sr, spec.clone());
            for i in 0..sr as usize {
                acc += p.at(sr as usize * 10 + i).0;
            }
        });
        assert!(acc.is_finite());
        assert!(
            spent < 0.08,
            "секунда плывущего лупа считается {spent:.3} с"
        );
    }

    #[cfg(unix)]
    fn thread_seconds() -> f64 {
        let mut time = std::mem::MaybeUninit::<libc::timespec>::uninit();
        let status = unsafe { libc::clock_gettime(libc::CLOCK_THREAD_CPUTIME_ID, time.as_mut_ptr()) };
        assert_eq!(status, 0, "{}", std::io::Error::last_os_error());
        let time = unsafe { time.assume_init() };
        time.tv_sec as f64 + time.tv_nsec as f64 * 1e-9
    }

    #[cfg(windows)]
    fn thread_seconds() -> f64 {
        use windows_sys::Win32::Foundation::FILETIME;
        use windows_sys::Win32::System::Threading::{GetCurrentThread, GetThreadTimes};

        let [mut created, mut exited, mut kernel, mut user] = [FILETIME::default(); 4];
        let status = unsafe {
            GetThreadTimes(
                GetCurrentThread(),
                &mut created,
                &mut exited,
                &mut kernel,
                &mut user,
            )
        };
        assert_ne!(status, 0, "{}", std::io::Error::last_os_error());
        let ticks = |t: FILETIME| ((t.dwHighDateTime as u64) << 32) | t.dwLowDateTime as u64;
        (ticks(kernel) + ticks(user)) as f64 * 1e-7
    }

    fn best_cpu(mut f: impl FnMut()) -> f64 {
        #[cfg(any(unix, windows))]
        let now = thread_seconds;
        #[cfg(not(any(unix, windows)))]
        let start = std::time::Instant::now();
        #[cfg(not(any(unix, windows)))]
        let now = || start.elapsed().as_secs_f64();
        (0..3)
            .map(|_| {
                let t = now();
                f();
                now() - t
            })
            .fold(f64::MAX, f64::min)
    }

    #[test]
    fn long_window_pad_is_cheap_enough_for_realtime() {
        let sr = 48_000u32;
        let n = sr as usize * 20;
        let l: Vec<f32> = (0..n).map(|i| (i as f32 * 0.0072).sin() * 0.3).collect();
        let sample = Arc::new(crate::daw::model::Sample {
            sr,
            l: l.clone(),
            r: l,
            peak: 0.3,
        });
        let mut s = spec(0.0, 0.8, 0.0, (false, 0.0, 1.0), 120.0, 40.0, &[]);
        s.tonal = true;
        assert_eq!(Player::new(sample.clone(), sr, s.clone()).g, LONG);
        let mut acc = 0.0f32;
        let spent = best_cpu(|| {
            let mut p = Player::new(sample.clone(), sr, s.clone());
            for i in 0..sr as usize {
                acc += p.at(sr as usize * 3 + i).0;
            }
        });
        assert!(acc.is_finite());
        assert!(
            spent < 0.08,
            "секунда пэда в длинном окне считается {spent:.3} с"
        );
    }

    #[test]
    fn long_window_keeps_a_low_tone_smooth() {
        let sample = tone(48_000, 3.0, 55.0);
        let ripple = |tonal: bool| {
            let mut s = spec(0.0, 0.83, 0.0, (false, 0.0, 1.0), 120.0, 4.0, &[]);
            s.tonal = tonal;
            let mut p = Player::new(Arc::clone(&sample), 48_000, s);
            let out = play(&mut p, 12_000, 96_000);
            let rms: Vec<f32> = out
                .chunks(873)
                .map(|c| (c.iter().map(|x| x * x).sum::<f32>() / c.len() as f32).sqrt())
                .collect();
            let mean = rms.iter().sum::<f32>() / rms.len() as f32;
            rms.iter().map(|r| (r - mean).abs()).fold(0.0f32, f32::max) / mean
        };
        let short = ripple(false);
        let long = ripple(true);
        assert!(
            long < short,
            "длинное окно не ровнее: {long} против {short}"
        );
        assert!(long < 0.08, "дребезг огибающей {long}");
    }

    use super::*;

    fn tone(sr: u32, secs: f32, hz: f32) -> Arc<Sample> {
        let n = (sr as f32 * secs) as usize;
        let l: Vec<f32> = (0..n)
            .map(|i| (std::f32::consts::TAU * hz * i as f32 / sr as f32).sin() * 0.5)
            .collect();
        let r = l.clone();
        Arc::new(Sample {
            sr,
            l,
            r,
            peak: 0.5,
        })
    }

    fn power(x: &[f32], sr: u32, hz: f32) -> f32 {
        let w = std::f32::consts::TAU * hz / sr as f32;
        let coeff = 2.0 * w.cos();
        let mut s1 = 0.0f32;
        let mut s2 = 0.0f32;
        for &v in x {
            let s0 = v + coeff * s1 - s2;
            s2 = s1;
            s1 = s0;
        }
        s1 * s1 + s2 * s2 - coeff * s1 * s2
    }

    fn play(player: &mut Player, from: usize, to: usize) -> Vec<f32> {
        (from..to).map(|i| player.at(i).0).collect()
    }

    #[test]
    fn plain_playback_reads_the_file() {
        let sample = tone(48_000, 0.3, 440.0);
        let want = sample.l[1000];
        let mut player = Player::new(
            sample,
            48_000,
            spec(0.0, 1.0, 0.0, (false, 0.0, 1.0), 120.0, 1.0, &[]),
        );
        assert!((player.at(1000).0 - want).abs() < 1e-3);
    }

    #[test]
    fn speed_keeps_pitch_and_shortens_the_file() {
        let sample = tone(48_000, 0.4, 440.0);
        let mut player = Player::new(
            sample,
            48_000,
            spec(0.0, 2.0, 0.0, (false, 0.0, 1.0), 120.0, 1.0, &[]),
        );
        let heard = play(&mut player, 2_000, 8_000);
        let at_440 = power(&heard, 48_000, 440.0);
        let at_880 = power(&heard, 48_000, 880.0);
        assert!(
            at_440 > at_880 * 4.0,
            "строй уехал в октаву: 440={at_440} 880={at_880}"
        );
        assert!(
            player.at(20_000).0.abs() < 0.02,
            "после конца файла должна быть тишина"
        );
    }

    #[test]
    fn pitch_keeps_the_length() {
        let sample = tone(48_000, 0.4, 440.0);
        let mut player = Player::new(
            sample,
            48_000,
            spec(0.0, 1.0, 12.0, (false, 0.0, 1.0), 120.0, 1.0, &[]),
        );
        let late = play(&mut player, 14_000, 18_000);
        assert!(
            late.iter().map(|x| x * x).sum::<f32>() > 1.0,
            "октава вверх оборвала файл"
        );
        let early = play(&mut player, 4_000, 10_000);
        let at_880 = power(&early, 48_000, 880.0);
        let at_440 = power(&early, 48_000, 440.0);
        assert!(
            at_880 > at_440 * 4.0,
            "высота не сдвинулась: 880={at_880} 440={at_440}"
        );
    }

    #[test]
    fn stretch_holds_level() {
        let n = 48_000;
        let l = vec![0.4f32; n];
        let sample = Arc::new(Sample {
            sr: 48_000,
            l,
            r: vec![0.4; n],
            peak: 0.4,
        });
        let mut player = Player::new(
            sample,
            48_000,
            spec(0.0, 0.75, 0.0, (false, 0.0, 1.0), 120.0, 1.0, &[]),
        );
        let mid = player.at(20_000).0;
        assert!((mid - 0.4).abs() < 0.06, "уровень поплыл: {mid}");
    }

    #[test]
    fn loop_repeats_the_marked_region() {
        let mut l = vec![0.0f32; 24_000];
        l[..6_000].fill(0.5);
        let sample = Arc::new(Sample {
            sr: 48_000,
            l,
            r: vec![0.0; 24_000],
            peak: 0.5,
        });
        let mut player = Player::new(
            Arc::clone(&sample),
            48_000,
            spec(0.0, 1.0, 0.0, (true, 0.0, 0.25), 120.0, 1.0, &[]),
        );
        assert!(player.at(19_200).0 > 0.4, "луп не завернул кусок");
        let once = Player::new(
            sample,
            48_000,
            spec(0.0, 1.0, 0.0, (false, 0.0, 0.25), 120.0, 1.0, &[]),
        );
        let mut once = once;
        assert!(once.at(19_200).0.abs() < 0.02);
    }

    #[test]
    fn tempo_fit_matches_bars_without_pitch() {
        let (speed, beats) = fit_to_tempo(2.0, 120.0, 140.0, 4.0);
        assert!((beats - 4.0).abs() < 1e-6);
        let timeline = beats * 60.0 / 140.0;
        let eaten = timeline * speed as f64;
        assert!(
            (eaten - 2.0).abs() < 1e-3,
            "файл не уложился в такт: съедено {eaten}"
        );
    }

    #[test]
    fn bpm_of_half_second_clicks_is_120() {
        let mut x = vec![0.0f32; 48_000 * 4];
        for n in 0..8 {
            let at = n * 24_000;
            x[at..at + 400].fill(0.8);
        }
        let bpm = detect_bpm(&x, 48_000);
        assert!((bpm - 120.0).abs() < 2.0, "{bpm}");
    }

    fn pad(sr: u32, secs: f32) -> Vec<f32> {
        let mut seed = 0x1234_5678u32;
        (0..(sr as f32 * secs) as usize)
            .map(|i| {
                let t = i as f32 / sr as f32;
                let swell = 0.55 + 0.45 * (std::f32::consts::TAU * 0.23 * t).sin();
                let chord: f32 = [196.0f32, 233.08, 293.66, 392.0]
                    .iter()
                    .map(|hz| (std::f32::consts::TAU * hz * t).sin())
                    .sum::<f32>()
                    * 0.12;
                seed = seed.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
                let noise = (seed >> 9) as f32 / (1u32 << 23) as f32 - 0.5;
                (chord + noise * 0.02) * swell
            })
            .collect()
    }

    #[test]
    fn a_pad_has_no_tempo_and_no_slices() {
        let x = pad(48_000, 6.0);
        assert_eq!(detect_bpm(&x, 48_000), 0.0);
        let marks = detect_slices(&x, 48_000);
        assert!(marks.is_empty(), "пэд нарезан: {marks:?}");
    }

    #[test]
    fn tempo_can_come_from_the_name() {
        assert_eq!(
            bpm_in_name("Импорт/Cymatics - TEXTURE Stone - 140 BPM G Min-3c54.wav"),
            140.0
        );
        assert_eq!(bpm_in_name("loop_92bpm.wav"), 92.0);
        assert_eq!(bpm_in_name("Tonal Ambience _IceHall_ - G_ Min.wav"), 0.0);
        assert_eq!(bpm_in_name("bpm.wav"), 0.0);
        assert_eq!(bpm_in_name("Ударные 145 BPM-1.wav"), 145.0);
        assert_eq!(bpm_in_name("Ударные145bpm"), 145.0);
    }

    #[test]
    fn quiet_ticks_below_minus_35_db_are_not_hits() {
        let mut x = vec![0.0f32; 48_000];
        for &t in &[0.1f32, 0.35, 0.6, 0.85] {
            let i = (t * 48_000.0) as usize;
            for k in 0..180 {
                x[i + k] = 0.01 * (1.0 - k as f32 / 180.0); // −40 dBFS
            }
        }
        assert!(detect_slices(&x, 48_000).is_empty());
    }

    #[test]
    fn slices_land_on_the_hits() {
        let mut x = vec![0.0f32; 48_000];
        for &t in &[0.1f32, 0.35, 0.6, 0.85] {
            let i = (t * 48_000.0) as usize;
            for k in 0..180 {
                x[i + k] = 0.9 * (1.0 - k as f32 / 180.0);
            }
        }
        let marks = detect_slices(&x, 48_000);
        assert_eq!(marks.len(), 4, "{marks:?}");
        for (mark, t) in marks.iter().zip([0.1f32, 0.35, 0.6, 0.85]) {
            assert!((mark - t).abs() < 0.03, "{mark} вместо {t}");
        }
    }

    #[test]
    fn window_edge_stops_at_the_file_and_length_keeps_pitch_ratio() {
        assert!((window_beats(1.0, 8.0, 4.0, 1.0) - 3.0).abs() < 1e-6);
        assert!((window_beats(0.0, 1.0, 4.0, 1.0) - 1.0).abs() < 1e-6);
        let (beats, speed) = length_speed(1.0, 4.0, 8.0);
        assert!((beats - 8.0).abs() < 1e-6);
        assert!((speed - 0.5).abs() < 1e-6);
        assert!((speed as f64 * beats - 4.0).abs() < 1e-3);
    }

    #[test]
    fn warp_puts_an_early_hit_on_the_middle() {
        let linear = warp_source(0.5, 1.0, 0.0, 1.0, &[], 1.0);
        assert!((linear - 0.5).abs() < 1e-6);
        let warped = warp_source(1.0 / 3.0, 1.0, 0.0, 1.0, &[0.2, 0.8], 1.0);
        assert!(
            (warped - 0.2).abs() < 0.05,
            "ранний удар должен сесть на первую долю сетки, вышло {warped}"
        );
        assert!((warped - linear).abs() > 0.05);
    }
}
