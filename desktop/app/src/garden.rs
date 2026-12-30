
use serde_json::Value;
use slint::{Color, Image, Rgba8Pixel, SharedPixelBuffer};

use crate::game_sheet::txt;
use crate::{Flower, GardenMoment, s};

pub struct Rng(u32);

impl Rng {
    pub fn new(seed: u64) -> Self {
        Rng(seed as u32)
    }
    pub fn next(&mut self) -> f64 {
        self.0 = self.0.wrapping_add(0x6D2B79F5);
        let mut t = self.0;
        t = (t ^ (t >> 15)).wrapping_mul(t | 1);
        t ^= t.wrapping_add((t ^ (t >> 7)).wrapping_mul(t | 61));
        ((t ^ (t >> 14)) as f64) / 4294967296.0
    }
}

pub fn hsl(text: &str) -> (f32, f32, f32) {
    let mut parts = text
        .trim_start_matches("hsl(")
        .trim_end_matches(')')
        .split(',');
    let mut read = |fallback| {
        parts
            .next()
            .and_then(|p| p.trim().trim_end_matches('%').parse::<f32>().ok())
            .filter(|x| x.is_finite())
            .unwrap_or(fallback)
    };
    let h = read(0.0);
    let sat = read(50.0).clamp(0.0, 100.0) / 100.0;
    let l = read(50.0).clamp(0.0, 100.0) / 100.0;
    let c = (1.0 - (2.0 * l - 1.0).abs()) * sat;
    let hp = (h.rem_euclid(360.0)) / 60.0;
    let x = c * (1.0 - (hp % 2.0 - 1.0).abs());
    let (r, g, b) = match hp as i32 {
        0 => (c, x, 0.0),
        1 => (x, c, 0.0),
        2 => (0.0, c, x),
        3 => (0.0, x, c),
        4 => (x, 0.0, c),
        _ => (c, 0.0, x),
    };
    let m = l - c / 2.0;
    (r + m, g + m, b + m)
}

fn color(rgb: (f32, f32, f32)) -> Color {
    Color::from_rgb_f32(rgb.0, rgb.1, rgb.2)
}

fn intensity(mo: &Value) -> f64 {
    mo["warmth"].as_f64().unwrap_or(0.5).clamp(0.0, 1.2)
}

fn colors(mo: &Value) -> [(f32, f32, f32); 3] {
    let list: Vec<String> = mo["colors"]
        .as_array()
        .map(|a| a.iter().map(txt).collect())
        .unwrap_or_default();
    let get = |i: usize| {
        hsl(list
            .get(i)
            .map(String::as_str)
            .unwrap_or("hsl(270,60%,70%)"))
    };
    [get(0), get(1), get(2)]
}

pub fn field_height(n: usize) -> f32 {
    (140.0 + n as f32 * 7.0).clamp(280.0, 520.0)
}

fn space_flowers(flowers: &mut [Flower], height: f32) {
    // Start with the newest blooms. Keep the original position whenever it is clear.
    // The narrow desktop layout leaves 800 logical pixels between the side insets.
    let scale = (110.0 / flowers.len().max(1) as f32).sqrt().min(1.0);
    for i in 0..flowers.len() {
        let (placed, rest) = flowers.split_at_mut(i);
        let current = &mut rest[0];
        current.size *= scale;
        let margin = 1.5 * current.size + 5.0;
        current.y = current.y.clamp(margin, height - margin);
        let mut best = (0.0, current.x);
        for k in 0..48 {
            let x = (current.x + k as f32 * 0.618_034).fract();
            let mut clearance = f32::INFINITY;
            for prev in placed.iter().rev() {
                let dy = current.y - prev.y;
                let dx = (x - prev.x) * 800.0;
                let radius = current.size + prev.size + 6.0;
                clearance = clearance.min((dx * dx + dy * dy) / (radius * radius));
                if clearance <= best.0 {
                    break;
                }
            }
            if clearance > best.0 {
                best = (clearance, x);
            }
            if clearance >= 1.0 {
                break;
            }
        }
        current.x = best.1;
    }
}

pub fn flowers(moments: &[Value]) -> Vec<Flower> {
    let h = field_height(moments.len());
    let n = moments.len();
    let mut out: Vec<Flower> = moments
        .iter()
        .enumerate()
        .map(|(i, mo)| {
            let mut r = Rng::new(mo["seed"].as_u64().unwrap_or(1));
            let depth = i as f64 / (n.max(2) - 1) as f64;
            let x = r.next();
            let y = h as f64 - 30.0 - depth * (h as f64 - 80.0) + (r.next() - 0.5) * 26.0;
            let warmth = intensity(mo);
            let size = (14.0 + 10.0 * warmth) * (1.0 - depth * 0.45);
            let sway = r.next() * std::f64::consts::TAU;
            let [a, b, c] = colors(mo);
            Flower {
                idx: i as i32,
                x: x as f32,
                y: y as f32,
                size: size as f32 * 1.15,
                sway: sway as f32,
                warm: warmth > 0.8,
                c1: color(a),
                c2: color(b),
                c3: color(c),
                title: s(format!(
                    "{} · {}",
                    txt(&mo["title"]),
                    crate::panels::when(mo["at"].as_f64().unwrap_or(0.0))
                )),
            }
        })
        .collect();
    space_flowers(&mut out, h);
    out.sort_by(|p, q| p.y.partial_cmp(&q.y).unwrap_or(std::cmp::Ordering::Equal));
    out
}

pub fn art(mo: &Value, w: u32, h: u32) -> SharedPixelBuffer<Rgba8Pixel> {
    let mut r = Rng::new(mo["seed"].as_u64().unwrap_or(1));
    let cols = colors(mo);
    let warmth = intensity(mo) as f32;
    let (wf, hf) = (w as f32, h as f32);
    let mut px = vec![[0f32; 3]; (w * h) as usize];
    for y in 0..h {
        for x in 0..w {
            let t = (x as f32 / wf + y as f32 / hf) / 2.0;
            let a = [0x12 as f32, 0x0d as f32, 0x22 as f32];
            let b = [0x24 as f32, 0x16 as f32, 0x3a as f32];
            px[(y * w + x) as usize] = [
                (a[0] + (b[0] - a[0]) * t) / 255.0,
                (a[1] + (b[1] - a[1]) * t) / 255.0,
                (a[2] + (b[2] - a[2]) * t) / 255.0,
            ];
        }
    }
    for i in 0..7 {
        let cx = r.next() as f32 * wf;
        let cy = r.next() as f32 * hf;
        let rad = (0.25 + r.next() as f32 * 0.45) * wf.max(hf);
        let c = cols[i % 3];
        for y in 0..h {
            for x in 0..w {
                let d = ((x as f32 - cx).powi(2) + (y as f32 - cy).powi(2)).sqrt() / rad;
                if d < 1.0 {
                    let a = 0.35 * (1.0 - d);
                    let p = &mut px[(y * w + x) as usize];
                    p[0] += c.0 * a;
                    p[1] += c.1 * a;
                    p[2] += c.2 * a;
                }
            }
        }
    }
    let flows = 14 + mo["turns"].as_u64().unwrap_or(0).min(40) as usize;
    for i in 0..flows {
        let (mut x, mut y, mut ang) = (
            r.next() as f32 * wf,
            r.next() as f32 * hf,
            r.next() as f32 * std::f32::consts::TAU,
        );
        let c = cols[i % 3];
        let alpha = 0.15 + r.next() as f32 * 0.35;
        let width = 0.6 + r.next() as f32 * 2.2;
        for _ in 0..40 {
            ang += (r.next() as f32 - 0.5) * (1.2 - warmth * 0.6);
            let (nx, ny) = (x + ang.cos() * 6.0, y + ang.sin() * 6.0);
            for k in 0..6 {
                let t = k as f32 / 6.0;
                dot(
                    &mut px,
                    w,
                    h,
                    (x + (nx - x) * t, y + (ny - y) * t),
                    width / 2.0,
                    c,
                    alpha,
                );
            }
            x = nx;
            y = ny;
        }
    }
    for _ in 0..(3 + (warmth * 4.0).round() as usize) {
        let (fx, fy, size, rot) = (
            r.next() as f32 * wf,
            r.next() as f32 * hf,
            6.0 + r.next() as f32 * 14.0,
            r.next() as f32 * 6.0,
        );
        flower(&mut px, w, h, (fx, fy), size, rot.sin() * 0.08, &cols);
    }
    let mut buf = SharedPixelBuffer::<Rgba8Pixel>::new(w, h);
    for (d, p) in buf.make_mut_slice().iter_mut().zip(px.iter()) {
        *d = Rgba8Pixel {
            r: (p[0].min(1.0) * 255.0) as u8,
            g: (p[1].min(1.0) * 255.0) as u8,
            b: (p[2].min(1.0) * 255.0) as u8,
            a: 255,
        };
    }
    buf
}

fn blend(px: &mut [[f32; 3]], w: u32, h: u32, x: i32, y: i32, c: (f32, f32, f32), a: f32) {
    if x < 0 || y < 0 || x >= w as i32 || y >= h as i32 {
        return;
    }
    let p = &mut px[(y as u32 * w + x as u32) as usize];
    p[0] = p[0] * (1.0 - a) + c.0 * a;
    p[1] = p[1] * (1.0 - a) + c.1 * a;
    p[2] = p[2] * (1.0 - a) + c.2 * a;
}

fn dot(
    px: &mut [[f32; 3]],
    w: u32,
    h: u32,
    (cx, cy): (f32, f32),
    rad: f32,
    c: (f32, f32, f32),
    a: f32,
) {
    let r = rad.max(0.5);
    for y in (cy - r - 1.0) as i32..=(cy + r + 1.0) as i32 {
        for x in (cx - r - 1.0) as i32..=(cx + r + 1.0) as i32 {
            let d = ((x as f32 + 0.5 - cx).powi(2) + (y as f32 + 0.5 - cy).powi(2)).sqrt();
            let cover = (r + 0.5 - d).clamp(0.0, 1.0);
            if cover > 0.0 {
                blend(px, w, h, x, y, c, a * cover * 0.35);
            }
        }
    }
}

fn flower(
    px: &mut [[f32; 3]],
    w: u32,
    h: u32,
    (fx, fy): (f32, f32),
    size: f32,
    base: f32,
    cols: &[(f32, f32, f32); 3],
) {
    let span = size * 1.2;
    for y in (fy - span) as i32..=(fy + span) as i32 {
        for x in (fx - span) as i32..=(fx + span) as i32 {
            let (dx, dy) = (x as f32 + 0.5 - fx, y as f32 + 0.5 - fy);
            if (dx * dx + dy * dy).sqrt() < size * 0.2 {
                blend(px, w, h, x, y, cols[2], 1.0);
                continue;
            }
            for i in 0..6 {
                let a = base + (i as f32 + 1.0) * std::f32::consts::PI / 3.0;
                let (sn, cs) = a.sin_cos();
                let (lx, ly) = (dx * cs + dy * sn, -dx * sn + dy * cs);
                let (ex, ey) = (lx / (size * 0.22), (ly + size * 0.55) / (size * 0.55));
                if ex * ex + ey * ey <= 1.0 {
                    blend(
                        px,
                        w,
                        h,
                        x,
                        y,
                        if i % 2 == 1 { cols[0] } else { cols[1] },
                        0.92,
                    );
                    break;
                }
            }
        }
    }
}

pub fn sound(mo: &Value, rate: u32) -> Vec<f32> {
    let mut r = Rng::new(mo["seed"].as_u64().unwrap_or(1));
    let warmth = intensity(mo);
    let major = warmth > 0.7;
    let root = 196.0 * 2f64.powf((r.next() * 7.0).floor() / 12.0);
    let steps: [f64; 5] = if major {
        [0.0, 4.0, 7.0, 11.0, 14.0]
    } else {
        [0.0, 3.0, 7.0, 10.0, 14.0]
    };
    let n = (rate as f64 * 12.6) as usize;
    let mut dry = vec![0f32; n];
    let sr = rate as f64;
    for st in &steps[..3] {
        let f = root * 2f64.powf(st / 12.0) / 2.0;
        for (i, v) in dry.iter_mut().enumerate().take((sr * 12.2) as usize) {
            let t = i as f64 / sr;
            let env = if t < 3.0 {
                0.22 * t / 3.0
            } else {
                0.22 * (1.0 - (t - 3.0) / 9.0).max(0.0)
            };
            *v += (env * (2.0 * std::f64::consts::PI * f * t).sin()) as f32;
        }
    }
    let bells = 9 + (warmth * 6.0).round() as usize;
    for _ in 0..bells {
        let at = 0.6 + r.next() * 10.0;
        let f = root
            * 2.0
            * 2f64.powf(steps[(r.next() * steps.len() as f64) as usize % steps.len()] / 12.0);
        let start = (at * sr) as usize;
        for k in 0..(sr * 2.5) as usize {
            let t = k as f64 / sr;
            let env = if t < 0.02 {
                0.12 * t / 0.02
            } else {
                0.12 * (0.001f64 / 0.12).powf((t - 0.02) / 2.38)
            };
            let ph = (f * t).fract();
            let tri = 4.0 * (ph - 0.5).abs() - 1.0;
            if let Some(v) = dry.get_mut(start + k) {
                *v += (env * tri) as f32;
            }
        }
    }
    let d = (0.33 * sr) as usize;
    for i in d..n {
        dry[i] += dry[i - d] * 0.42;
    }
    for value in &mut dry {
        *value = *value * 0.16 * 2.2;
    }
    dry
}

pub fn moment_text(mo: &Value) -> GardenMoment {
    let when = crate::panels::when(mo["at"].as_f64().unwrap_or(0.0));
    GardenMoment {
        has: true,
        id: mo["id"].as_i64().unwrap_or(0) as i32,
        title: s(txt(&mo["title"])),
        when: s(when),
        why: s(txt(&mo["why"])),
        mood: s(txt(&mo["mood"])),
        summary: s(txt(&mo["summary"])),
        art: Image::default(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn dense_garden_has_distinct_stable_centers() {
        for n in [11, 114, 240] {
            let memories = vec![serde_json::json!({"seed": 17, "warmth": 1.15}); n];
            let field = flowers(&memories);
            assert_eq!(field.len(), n);
            let mut seen = vec![false; n];
            for (i, a) in field.iter().enumerate() {
                assert!((0.0..=1.0).contains(&a.x));
                seen[a.idx as usize] = true;
                for b in &field[..i] {
                    let dx = (a.x - b.x) * 800.0;
                    let dy = a.y - b.y;
                    assert!(dx.hypot(dy) > a.size.max(b.size) + 2.0);
                }
            }
            assert!(seen.iter().all(|found| *found));
            for (a, b) in field.iter().zip(flowers(&memories)) {
                assert_eq!((a.idx, a.x, a.y), (b.idx, b.x, b.y));
            }
        }
    }

    #[test]
    fn mulberry_matches_js() {
        let mut r = Rng::new(1);
        assert!((r.next() - 0.6270739405881613).abs() < 1e-12);
        assert!((r.next() - 0.002735721180215478).abs() < 1e-12);
    }

    #[test]
    fn hsl_red() {
        let (r, g, b) = hsl("hsl(0,100%,50%)");
        assert!((r - 1.0).abs() < 1e-5 && g.abs() < 1e-5 && b.abs() < 1e-5);
    }

    #[test]
    fn preview_sanitizes_palette_and_intensity() {
        let (r, g, b) = hsl("hsl(NaN,240%,180%)");
        for channel in [r, g, b] {
            assert!((0.0..=1.0).contains(&channel));
        }
        assert!(flowers(&[serde_json::json!({"warmth": -9.0})])[0].size >= 0.0);
    }

    #[test]
    fn preview_sound_has_bounded_work() {
        let moment = serde_json::json!({"warmth": 1e30});
        let regular = serde_json::json!({"warmth": 1.2});
        assert!(sound(&moment, 8_000) == sound(&regular, 8_000));
    }
}
