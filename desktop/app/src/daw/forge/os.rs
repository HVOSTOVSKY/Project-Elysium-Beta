
use std::sync::OnceLock;

const TAPS: usize = 47; // Odd length, center index 23
const CENTER: usize = TAPS / 2;

fn bessel_i0(x: f64) -> f64 {
    let mut sum = 1.0;
    let mut term = 1.0;
    let y = x * x / 4.0;
    for k in 1..40 {
        term *= y / (k * k) as f64;
        sum += term;
        if term < 1e-14 * sum {
            break;
        }
    }
    sum
}

fn taps() -> &'static (Vec<f32>, Vec<usize>) {
    static T: OnceLock<(Vec<f32>, Vec<usize>)> = OnceLock::new();
    T.get_or_init(|| {
        let beta = 8.0;
        let norm = bessel_i0(beta);
        let h: Vec<f32> = (0..TAPS)
            .map(|i| {
                let n = i as f64 - CENTER as f64;
                let sinc = if n == 0.0 {
                    1.0
                } else {
                    (std::f64::consts::PI * n / 2.0).sin() / (std::f64::consts::PI * n / 2.0)
                };
                let r = n / CENTER as f64;
                let w = bessel_i0(beta * (1.0 - r * r).max(0.0).sqrt()) / norm;
                (0.5 * sinc * w) as f32
            })
            .collect();
        let nz = (0..TAPS).filter(|&i| h[i].abs() > 1e-9).collect();
        (h, nz)
    })
}

const HALF: usize = CENTER + 1;

fn even_taps() -> &'static [f32; HALF] {
    static E: OnceLock<[f32; HALF]> = OnceLock::new();
    E.get_or_init(|| {
        let h = &taps().0;
        let mut e = [0.0f32; HALF];
        for (j, v) in e.iter_mut().enumerate() {
            *v = h[2 * j];
        }
        e
    })
}

#[derive(Clone)]
struct Hist {
    buf: [f32; 2 * HALF],
    at: usize,
}

impl Default for Hist {
    fn default() -> Self {
        Self {
            buf: [0.0; 2 * HALF],
            at: 0,
        }
    }
}

impl Hist {
    #[inline]
    fn push(&mut self, x: f32) {
        self.at = (self.at + HALF - 1) % HALF;
        self.buf[self.at] = x;
        self.buf[self.at + HALF] = x;
    }
    #[inline]
    fn dot_even(&self) -> f32 {
        let w = &self.buf[self.at..self.at + HALF];
        w.iter().zip(even_taps().iter()).map(|(a, b)| a * b).sum()
    }
    #[inline]
    fn get(&self, j: usize) -> f32 {
        self.buf[self.at + j]
    }
}

#[derive(Clone, Default)]
pub struct Halfband {
    up: Hist,
    da: Hist,
    db: Hist,
}

impl Halfband {
    #[inline]
    pub fn up(&mut self, x: f32) -> (f32, f32) {
        self.up.push(x);
        let h = &taps().0;
        (
            2.0 * self.up.dot_even(),
            2.0 * h[CENTER] * self.up.get(CENTER / 2),
        )
    }

    #[inline]
    pub fn down(&mut self, a: f32, b: f32) -> f32 {
        self.da.push(a);
        self.db.push(b);
        let h = &taps().0;
        self.db.dot_even() + h[CENTER] * self.da.get(CENTER / 2)
    }
}

#[derive(Clone, Default)]
pub struct Quad {
    a: Halfband,
    b1: Halfband,
    b2: Halfband,
    d1: Halfband,
    d2: Halfband,
    d3: Halfband,
}

impl Quad {
    pub const LATENCY: usize = 2 * CENTER - 1;

    #[inline]
    pub fn process(&mut self, x: f32, mut f: impl FnMut(f32) -> f32) -> f32 {
        let (u0, u1) = self.a.up(x);
        let (q0, q1) = self.b1.up(u0);
        let (q2, q3) = self.b2.up(u1);
        let (y0, y1, y2, y3) = (f(q0), f(q1), f(q2), f(q3));
        let h0 = self.d1.down(y0, y1);
        let h1 = self.d2.down(y2, y3);
        self.d3.down(h0, h1)
    }
}

#[derive(Clone, Default)]
pub struct Double {
    u: Halfband,
    d: Halfband,
}

impl Double {
    #[inline]
    pub fn process(&mut self, x: f32, mut f: impl FnMut(f32) -> f32) -> f32 {
        let (a, b) = self.u.up(x);
        let (ya, yb) = (f(a), f(b));
        self.d.down(ya, yb)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[derive(Clone)]
    struct RefRing {
        buf: [f32; TAPS],
        at: usize,
    }
    impl RefRing {
        fn new() -> Self {
            Self {
                buf: [0.0; TAPS],
                at: 0,
            }
        }
        fn push(&mut self, x: f32) {
            self.at = (self.at + 1) % TAPS;
            self.buf[self.at] = x;
        }
        fn conv(&self) -> f32 {
            let h = &taps().0;
            (0..TAPS)
                .map(|k| h[k] * self.buf[(self.at + TAPS - k) % TAPS])
                .sum()
        }
    }

    #[test]
    fn polyphase_halfband_matches_direct_convolution() {
        let x: Vec<f32> = (0..4000)
            .map(|i| ((i * 7919) % 1000) as f32 / 500.0 - 1.0)
            .collect();
        let (mut up, mut down) = (RefRing::new(), RefRing::new());
        let mut hb = Halfband::default();
        let mut worst = 0.0f32;
        for (i, &v) in x.iter().enumerate() {
            up.push(v);
            let a = 2.0 * up.conv();
            up.push(0.0);
            let b = 2.0 * up.conv();
            let (na, nb) = hb.up(v);
            worst = worst.max((a - na).abs()).max((b - nb).abs());
            let (da, db) = (x[(i * 3) % x.len()], x[(i * 5) % x.len()]);
            down.push(da);
            down.push(db);
            let r = down.conv();
            let n = hb.down(da, db);
            worst = worst.max((r - n).abs());
        }
        assert!(worst < 1e-5, "расхождение {worst}");
    }

    fn tone(freq: f32, sr: f32, n: usize) -> Vec<f32> {
        (0..n)
            .map(|i| (std::f32::consts::TAU * freq * i as f32 / sr).sin())
            .collect()
    }

    fn rms(v: &[f32]) -> f32 {
        (v.iter().map(|x| x * x).sum::<f32>() / v.len() as f32).sqrt()
    }

    #[test]
    fn passband_keeps_level() {
        let mut d = Double::default();
        let x = tone(1000.0, 48000.0, 9600);
        let y: Vec<f32> = x.iter().map(|&s| d.process(s, |v| v)).collect();
        let r = rms(&y[2000..]) / rms(&x[2000..]);
        assert!((r - 1.0).abs() < 0.03, "уровень {r}");
    }

    #[test]
    fn hard_clip_aliases_less_with_quad() {
        let sr = 48000.0;
        let x = tone(7000.0, sr, 4800);
        let clip = |v: f32| (v * 4.0).clamp(-1.0, 1.0);
        let naive: Vec<f32> = x.iter().map(|&s| clip(s)).collect();
        let mut q = Quad::default();
        let over: Vec<f32> = x.iter().map(|&s| q.process(s, clip)).collect();
        let probe = |v: &[f32], f: f32| {
            let (mut c, mut s) = (0.0f32, 0.0f32);
            for (i, &y) in v.iter().enumerate().skip(400) {
                let ph = std::f32::consts::TAU * f * i as f32 / sr;
                c += y * ph.cos();
                s += y * ph.sin();
            }
            (c * c + s * s).sqrt()
        };
        let alias_naive = probe(&naive, 13000.0);
        let alias_over = probe(&over, 13000.0);
        assert!(
            alias_over < alias_naive * 0.2,
            "{alias_over} vs {alias_naive}"
        );
    }
}
