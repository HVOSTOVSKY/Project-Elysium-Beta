//! Anim — design.
use super::doc::{Key, Node};

pub fn ease(kind: &str, u: f32) -> f32 {
    let u = u.clamp(0.0, 1.0);
    match kind {
        "linear" => u,
        "in" => u * u * u,
        "out" => 1.0 - (1.0 - u).powi(3),

        "spring" => 1.0 - (-6.0 * u).exp() * (12.0 * u).cos(),
        _ => {
            if u < 0.5 {
                4.0 * u * u * u
            } else {
                1.0 - (-2.0 * u + 2.0).powi(3) / 2.0
            }
        }
    }
}

pub fn sample(keys: &[Key], t: f32) -> Option<Key> {
    let first = keys.first()?;
    if t <= first.t {
        return Some(first.clone());
    }
    for w in keys.windows(2) {
        let (a, b) = (&w[0], &w[1]);
        if t <= b.t {
            let u = ease(
                &a.ease,
                if b.t > a.t {
                    (t - a.t) / (b.t - a.t)
                } else {
                    1.0
                },
            );
            let l = |p: f32, q: f32| p + (q - p) * u;
            return Some(Key {
                t,
                x: l(a.x, b.x),
                y: l(a.y, b.y),
                w: l(a.w, b.w),
                h: l(a.h, b.h),
                rot: l(a.rot, b.rot),
                opacity: l(a.opacity, b.opacity),
                ease: a.ease.clone(),
            });
        }
    }
    keys.last().cloned()
}

pub fn apply(n: &mut Node, t: f32) {
    if let Some(k) = sample(&n.keys, t) {
        (n.x, n.y, n.w, n.h, n.rot, n.opacity) = (k.x, k.y, k.w, k.h, k.rot, k.opacity);
    }
    for c in &mut n.children {
        apply(c, t);
    }
}

pub fn set_key(n: &mut Node, t: f32) {
    let ease = n
        .keys
        .iter()
        .rev()
        .find(|k| k.t <= t)
        .map(|k| k.ease.clone())
        .unwrap_or_default();
    let key = Key {
        t,
        x: n.x,
        y: n.y,
        w: n.w,
        h: n.h,
        rot: n.rot,
        opacity: n.opacity,
        ease,
    };
    match n.keys.iter_mut().find(|k| (k.t - t).abs() < 1e-3) {
        Some(k) => *k = key,
        None => {
            n.keys.push(key);
            n.keys.sort_by(|a, b| a.t.total_cmp(&b.t));
        }
    }
}

pub fn auto_key(n: &mut Node, before: &Node, t: f32) {
    if !n.keys.is_empty()
        && n.keys == before.keys
        && (n.x, n.y, n.w, n.h, n.rot, n.opacity)
            != (
                before.x,
                before.y,
                before.w,
                before.h,
                before.rot,
                before.opacity,
            )
    {
        set_key(n, t);
    }
    for c in &mut n.children {
        if let Some(b) = before.children.iter().find(|b| b.id == c.id) {
            auto_key(c, b, t);
        }
    }
}

pub fn times(n: &Node) -> Vec<f32> {
    fn walk(n: &Node, out: &mut Vec<f32>) {
        out.extend(n.keys.iter().map(|k| k.t));
        for c in &n.children {
            walk(c, out);
        }
    }
    let mut out = Vec::new();
    walk(n, &mut out);
    out.sort_by(f32::total_cmp);
    out.dedup_by(|a, b| (*a - *b).abs() < 1e-3);
    out
}

pub fn at(frame: &Node, t: f32) -> Node {
    let mut f = frame.clone();
    apply(&mut f, t);
    f
}

pub fn frames(dur: f32, fps: u32) -> (usize, f32) {
    let fps = fps.clamp(1, 60);
    (
        ((dur.max(0.0) * fps as f32).round() as usize).max(1),
        1.0 / fps as f32,
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::design::doc::Kind;

    fn moving() -> Node {
        let mut n = Node {
            id: "n".into(),
            ..Node::new(Kind::Rect, 0.0, 0.0, 100.0, 100.0)
        };
        set_key(&mut n, 0.0);
        n.x = 200.0;
        n.opacity = 0.0;
        set_key(&mut n, 2.0);
        n
    }

    #[test]
    fn keys_interpolate_with_easing() {
        let mut n = moving();
        n.keys[0].ease = "linear".into();
        let k = sample(&n.keys, 1.0).unwrap();
        assert_eq!((k.x, k.opacity), (100.0, 0.5));
        assert_eq!(sample(&n.keys, -1.0).unwrap().x, 0.0);
        assert_eq!(sample(&n.keys, 9.0).unwrap().x, 200.0);
        n.keys[0].ease = "".into();

        assert!(sample(&n.keys, 0.5).unwrap().x < 50.0);
        assert!((sample(&n.keys, 1.0).unwrap().x - 100.0).abs() < 1e-3);
        assert!(ease("spring", 0.3) > 1.0, "пружина перелетает");
        assert!((ease("spring", 1.0) - 1.0).abs() < 0.01);
    }

    #[test]
    fn scrub_and_autokey() {
        let mut f = Node {
            id: "f".into(),
            children: vec![moving()],
            ..Node::new(Kind::Frame, 0.0, 0.0, 800.0, 600.0)
        };
        apply(&mut f, 1.0);
        assert!((f.children[0].x - 100.0).abs() < 1e-3);

        let before = f.clone();
        f.children[0].y = 300.0;
        auto_key(&mut f, &before, 1.0);
        assert_eq!(f.children[0].keys.len(), 3);
        assert_eq!(f.children[0].keys[1].y, 300.0);
        assert_eq!(times(&f), vec![0.0, 1.0, 2.0]);

        let mut plain = Node {
            id: "p".into(),
            ..Node::new(Kind::Rect, 0.0, 0.0, 10.0, 10.0)
        };
        let b = plain.clone();
        plain.x = 5.0;
        auto_key(&mut plain, &b, 1.0);
        assert!(plain.keys.is_empty());

        let g = at(&f, 2.0);
        assert_eq!(g.children[0].x, 200.0);
        assert_eq!(frames(3.0, 24), (72, 1.0 / 24.0));
    }
}
