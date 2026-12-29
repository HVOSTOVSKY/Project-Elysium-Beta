
use std::sync::Arc;

use super::model::{NoteX, Sample, SamplerOpts};
use super::synth::Svf;

struct Voice {
    key: u8,
    a: f64,
    b: f64,
    pos: f64,
    step: f64,
    gain: f32,
    env: f32,
    stage: u8, // 0 attack, 1 decay, 2 sustain, 3 release
    fast: bool,
    slice: usize,
    gl: f32,
    gr: f32,
    filt: Option<(f32, f32, [Svf; 2])>,
}

pub struct SamplerRt {
    s: Arc<Sample>,
    o: SamplerOpts,
    sr: f32,
    voices: Vec<Voice>,
    norm: f32,
}

impl SamplerRt {
    pub fn new(s: Arc<Sample>, o: SamplerOpts, sr: u32) -> Self {
        let norm = if o.normalize && s.peak > 1e-4 {
            0.95 / s.peak
        } else {
            1.0
        };
        SamplerRt {
            s,
            o,
            sr: sr as f32,
            voices: Vec::new(),
            norm,
        }
    }

    fn bounds(&self) -> (f64, f64) {
        let n = self.s.l.len() as f64;
        let a = (self.o.start.min(self.o.end) as f64 * n).floor();
        let b = (self.o.end.max(self.o.start) as f64 * n).ceil().min(n);
        (a, b.max(a + 1.0))
    }

    #[cfg(test)]
    pub fn note_on(&mut self, key: u8, vel: u8) {
        self.note_on_x(key, vel, &NoteX::default());
    }

    pub fn note_on_x(&mut self, key: u8, vel: u8, x: &NoteX) {
        if self.voices.len() >= 32 {
            self.voices.remove(0);
        }
        let (a, b, semis, slice) = if self.o.slices.is_empty() {
            let (a, b) = self.bounds();
            (
                a,
                b,
                if self.o.fixed {
                    0.0
                } else {
                    key as f64 - self.o.root as f64
                },
                usize::MAX,
            )
        } else {
            let Some(i) = (key as usize)
                .checked_sub(self.o.root as usize)
                .filter(|i| *i < self.o.slices.len())
            else {
                return;
            };
            let n = self.s.l.len() as f64;
            let a = (self.o.slices[i] as f64 * n).floor();
            let b = self
                .o
                .slices
                .get(i + 1)
                .map_or(n, |e| (*e as f64 * n).ceil())
                .min(n);
            let g = self.o.chokes.get(i).copied().unwrap_or(0);
            if g > 0 {
                for v in &mut self.voices {
                    if self.o.chokes.get(v.slice).copied() == Some(g) {
                        v.stage = 3;
                        v.fast = true;
                    }
                }
            }
            (a, b.max(a + 2.0), 0.0, i)
        };
        let step = 2f64.powf((semis + f64::from(x.fine) / 100.0) / 12.0) * self.s.sr as f64
            / self.sr as f64;
        let (gl, gr) = (1.0 - x.pan.max(0.0), 1.0 + x.pan.min(0.0));
        let filt = (x.cut < 0.499 || x.res > 0.501).then(|| {
            let hz = 20_000.0 * 2f32.powf(-(0.5 - x.cut.min(0.5)) * 14.0);
            (hz, (x.res - 0.5).max(0.0) * 1.8, [Svf::default(); 2])
        });
        let pos = if self.o.reverse { (b - 2.0).max(a) } else { a };
        self.voices.push(Voice {
            key,
            a,
            b,
            pos,
            step,
            gain: (vel as f32 / 127.0).powf(1.2),
            env: 0.0,
            stage: 0,
            fast: false,
            slice,
            gl,
            gr,
            filt,
        });
    }

    pub fn note_off(&mut self, key: u8) {
        if self.o.oneshot {
            return;
        }
        for v in &mut self.voices {
            if v.key == key {
                v.stage = 3;
            }
        }
    }

    pub fn all_off(&mut self) {
        for v in &mut self.voices {
            v.stage = 3;
        }
    }

    pub fn cut(&mut self) {
        for v in &mut self.voices {
            v.stage = 3;
            v.fast = true;
        }
    }

    pub fn render(&mut self, l: &mut [f32], r: &mut [f32]) {
        let dt = 1.0 / self.sr;
        let o = &self.o;
        let (sl, sr) = (&self.s.l, &self.s.r);
        for v in &mut self.voices {
            let (a, b) = (v.a, v.b);
            for i in 0..l.len() {
                match v.stage {
                    0 => {
                        v.env += dt / o.a;
                        if v.env >= 1.0 {
                            v.env = 1.0;
                            v.stage = if o.d > 0.0 { 1 } else { 2 };
                        }
                    }
                    1 => {
                        v.env -= (1.0 - o.s) * dt / o.d.max(0.001);
                        if v.env <= o.s {
                            v.env = o.s;
                            v.stage = 2;
                        }
                    }
                    3 => {
                        let rel = if v.fast { 0.004 } else { o.r };
                        v.env *= (-6.9 * dt / rel).exp();
                        if v.env < 1e-4 {
                            v.env = 0.0;
                            v.pos = -10.0;
                            break;
                        }
                    }
                    _ => {}
                }
                if v.pos < a || v.pos >= b - 1.0 {
                    v.pos = -10.0;
                    break;
                }
                let k = v.pos as usize;
                let w = (v.pos - k as f64) as f32;
                let g = v.gain * v.env * self.norm;
                let (mut a0, mut b0) = (
                    sl[k] + (sl[k + 1] - sl[k]) * w,
                    sr[k] + (sr[k + 1] - sr[k]) * w,
                );
                if let Some((hz, res, f)) = &mut v.filt {
                    a0 = f[0].tick(a0, *hz, *res, self.sr, 0);
                    b0 = f[1].tick(b0, *hz, *res, self.sr, 0);
                }
                l[i] += a0 * g * v.gl;
                r[i] += b0 * g * v.gr;
                if o.reverse {
                    v.pos -= v.step
                } else {
                    v.pos += v.step
                }
            }
        }
        self.voices.retain(|v| v.pos > -5.0);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn note_properties_pan_tune_and_filter_a_voice() {
        let sr = 48_000u32;
        let tone: Vec<f32> = (0..sr as usize)
            .map(|i| (std::f32::consts::TAU * 3000.0 * i as f32 / sr as f32).sin() * 0.5)
            .collect();
        let s = Arc::new(Sample {
            sr,
            l: tone.clone(),
            r: tone,
            peak: 0.5,
        });
        let play = |x: NoteX| {
            let mut o = opts();
            o.normalize = false;
            let mut rt = SamplerRt::new(s.clone(), o, sr);
            rt.note_on_x(60, 127, &x);
            let (mut l, mut r) = (vec![0f32; 9600], vec![0f32; 9600]);
            rt.render(&mut l, &mut r);
            let e = |v: &[f32]| v[2400..].iter().map(|x| x * x).sum::<f32>();
            (
                e(&l),
                e(&r),
                rt.voices.first().map(|v| v.step).unwrap_or(0.0),
            )
        };
        let (l0, r0, step0) = play(NoteX::default());
        let (l1, r1, _) = play(NoteX {
            pan: -0.8,
            ..NoteX::default()
        });
        assert!(
            (l1 / l0 - 1.0).abs() < 0.01 && (r1 / r0 - 0.04).abs() < 0.005,
            "панорама: {l1} / {r1}"
        );
        let (_, _, step1) = play(NoteX {
            fine: 100.0,
            ..NoteX::default()
        });
        assert!(
            (step1 / step0 - 2f64.powf(1.0 / 12.0)).abs() < 1e-9,
            "тонкая высота: {step1} / {step0}"
        );
        let (l2, _, _) = play(NoteX {
            cut: 0.1,
            ..NoteX::default()
        });
        assert!(l2 < l0 * 0.1, "срез не закрыл верх: {l2} против {l0}");
    }

    fn opts() -> SamplerOpts {
        SamplerOpts {
            root: 60,
            start: 0.0,
            end: 1.0,
            reverse: false,
            normalize: true,
            a: 0.001,
            d: 0.0,
            s: 1.0,
            r: 0.01,
            fixed: false,
            slices: Vec::new(),
            oneshot: false,
            chokes: Vec::new(),
        }
    }

    #[test]
    fn pads_ring_out_and_closed_hat_chokes_open() {
        let l: Vec<f32> = vec![0.5; 14_400];
        let s = Arc::new(Sample {
            sr: 48_000,
            l: l.clone(),
            r: l,
            peak: 0.5,
        });
        let mut o = opts();
        o.normalize = false;
        o.slices = vec![0.0, 1.0 / 3.0, 2.0 / 3.0];
        o.oneshot = true;
        o.chokes = vec![0, 1, 1];
        let mut rt = SamplerRt::new(s, o, 48_000);
        rt.note_on(62, 127);
        rt.note_off(62);
        let (mut a, mut b) = (vec![0f32; 1000], vec![0f32; 1000]);
        rt.render(&mut a, &mut b);
        assert!(
            a[900] > 0.4,
            "пэд звучит до конца, отпускание клавиши его не глушит: {}",
            a[900]
        );
        rt.note_on(60, 127);
        rt.note_on(61, 127);
        let (mut a, mut b) = (vec![0f32; 1000], vec![0f32; 1000]);
        rt.render(&mut a, &mut b);
        assert_eq!(
            rt.voices.len(),
            2,
            "открытый заглушён закрытым, бочка звучит"
        );
        assert!(rt.voices.iter().all(|v| v.key != 62));
    }

    #[test]
    fn octave_up_plays_twice_as_fast_and_ends() {
        let s = Arc::new(Sample {
            sr: 48_000,
            l: vec![0.5; 4800],
            r: vec![0.5; 4800],
            peak: 0.5,
        });
        let mut rt = SamplerRt::new(s, opts(), 48_000);
        rt.note_on(72, 127);
        let (mut l, mut r) = (vec![0f32; 2000], vec![0f32; 2000]);
        rt.render(&mut l, &mut r);
        assert!(l[1000] > 0.8, "нормализовано к ~0,95: {}", l[1000]);
        rt.render(&mut l, &mut r);
        assert!(rt.voices.is_empty());
    }

    #[test]
    fn reverse_plays_the_sample_backwards() {
        let l: Vec<f32> = (0..4800).map(|i| i as f32 / 4800.0).collect();
        let s = Arc::new(Sample {
            sr: 48_000,
            l: l.clone(),
            r: l,
            peak: 1.0,
        });
        let mut o = opts();
        o.normalize = false;
        o.fixed = true;
        o.reverse = true;
        let mut rt = SamplerRt::new(s, o, 48_000);
        rt.note_on(60, 127);
        let (mut a, mut b) = (vec![0f32; 1000], vec![0f32; 1000]);
        rt.render(&mut a, &mut b);
        assert!(a[500] > 0.5, "реверс звучит с конца сэмпла: {}", a[500]);
        assert!(a[900] < a[500], "и идёт назад");
    }

    #[test]
    fn slices_play_their_own_piece_at_native_pitch() {
        let mut l: Vec<f32> = vec![0.2; 2400];
        l.extend(vec![0.8; 2400]);
        let s = Arc::new(Sample {
            sr: 48_000,
            l: l.clone(),
            r: l,
            peak: 0.8,
        });
        let mut o = opts();
        o.normalize = false;
        o.slices = vec![0.0, 0.5];
        let mut rt = SamplerRt::new(s, o, 48_000);
        rt.note_on(61, 127);
        let (mut a, mut b) = (vec![0f32; 1000], vec![0f32; 1000]);
        rt.render(&mut a, &mut b);
        assert!((a[500] - 0.8).abs() < 0.02, "второй срез: {}", a[500]);
        let (mut a, mut b) = (vec![0f32; 3000], vec![0f32; 3000]);
        rt.render(&mut a, &mut b);
        assert!(
            rt.voices.is_empty(),
            "срез кончился на своей границе (2400 отсчётов)"
        );
        rt.note_on(60, 127);
        let (mut a, mut b) = (vec![0f32; 1000], vec![0f32; 1000]);
        rt.render(&mut a, &mut b);
        assert!((a[500] - 0.2).abs() < 0.02, "первый срез: {}", a[500]);
        rt.note_on(70, 127);
        assert_eq!(rt.voices.len(), 1, "клавиша без среза молчит");
    }
}
