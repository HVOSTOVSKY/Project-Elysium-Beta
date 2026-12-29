//! Rack tools — DAW.
use serde_json::Value;

use super::model::pattern;
use super::project as pj;

pub fn vels(p: &Value, pid: i64, ch: usize, count: usize) -> Vec<f32> {
    let mut v = vec![-1.0f32; count];
    if let Some(pt) = pattern(p, pid) {
        for n in pt["notes"].as_array().into_iter().flatten() {
            if n["track"].as_u64() != Some(ch as u64) || n["mute"].as_bool() == Some(true) {
                continue;
            }
            let k = (n["start"].as_f64().unwrap_or(-1.0) / pj::STEP).round();
            if k >= 0.0 && (k as usize) < count {
                v[k as usize] = (n["vel"].as_f64().unwrap_or(100.0) / 127.0).clamp(0.0, 1.0) as f32;
            }
        }
    }
    v
}

pub fn set_vel(p: &mut Value, pid: i64, ch: usize, k: usize, v: f32) -> bool {
    let Some(pt) = pj::pattern_mut(p, pid) else {
        return false;
    };
    let at = k as f64 * pj::STEP;
    let vel = (v.clamp(0.0, 1.0) * 127.0).round().max(1.0) as i64;
    for n in pj::arr(pt, "notes").iter_mut() {
        if n["track"].as_u64() == Some(ch as u64)
            && (n["start"].as_f64().unwrap_or(-1.0) - at).abs() < 1e-6
        {
            if n["vel"].as_i64() == Some(vel) {
                return false;
            }
            n["vel"] = vel.into();
            return true;
        }
    }
    false
}

fn remap(p: &mut Value, pid: i64, ch: usize, count: usize, to: impl Fn(usize) -> Option<usize>) {
    let Some(pt) = pj::pattern_mut(p, pid) else {
        return;
    };
    let notes = pj::arr(pt, "notes");
    notes.retain_mut(|n| {
        if n["track"].as_u64() != Some(ch as u64) {
            return true;
        }
        let k = (n["start"].as_f64().unwrap_or(-1.0) / pj::STEP).round();
        if k < 0.0 || k as usize >= count {
            return true;
        }
        match to(k as usize) {
            Some(j) => {
                n["start"] = (j as f64 * pj::STEP).into();
                true
            }
            None => false,
        }
    });
}

pub fn shift(p: &mut Value, pid: i64, ch: usize, count: usize, dir: i32) {
    let c = count.max(1) as i64;
    remap(p, pid, ch, count, |k| {
        Some((k as i64 + dir as i64).rem_euclid(c) as usize)
    });
}

pub fn invert(p: &mut Value, pid: i64, ch: usize, count: usize) {
    let had = pj::steps(p, pid, ch, count);
    for (k, on) in had.into_iter().enumerate() {
        pj::set_step(p, pid, ch, k, !on);
    }
}

pub fn fill(p: &mut Value, pid: i64, ch: usize, count: usize, every: usize) {
    for k in 0..count {
        pj::set_step(p, pid, ch, k, false);
        if every > 0 && k % every == 0 {
            pj::set_step(p, pid, ch, k, true);
        }
    }
}

pub fn random(p: &mut Value, pid: i64, ch: usize, count: usize, seed: u32) {
    let mut r = seed | 1;
    let mut rnd = || {
        r ^= r << 13;
        r ^= r >> 17;
        r ^= r << 5;
        r as f32 / u32::MAX as f32
    };
    for k in 0..count {
        let chance = match k % 4 {
            0 => {
                if k % 8 == 0 {
                    0.75
                } else {
                    0.5
                }
            }
            2 => 0.35,
            _ => 0.2,
        };
        let on = rnd() < chance;
        pj::set_step(p, pid, ch, k, on);
        if on {
            set_vel(p, pid, ch, k, 0.55 + 0.4 * rnd());
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn piece() -> Value {
        json!({"tracks": [{"name": "Бочка"}], "patterns": [{"id": 1, "notes": [
            {"track": 0, "pitch": 60, "start": 0.0, "dur": 0.25, "vel": 127},
            {"track": 0, "pitch": 60, "start": 0.75, "dur": 0.25, "vel": 64}]}]})
    }

    #[test]
    fn shift_wraps_and_keeps_velocity() {
        let mut p = piece();
        shift(&mut p, 1, 0, 16, -1);
        assert_eq!(pj::steps(&p, 1, 0, 16).iter().positions(), vec![2, 15]);
        let v = vels(&p, 1, 0, 16);
        assert!(
            (v[15] - 1.0).abs() < 1e-3 && (v[2] - 64.0 / 127.0).abs() < 1e-3,
            "{v:?}"
        );
    }

    #[test]
    fn invert_fill_and_velocity() {
        let mut p = piece();
        invert(&mut p, 1, 0, 8);
        assert_eq!(
            pj::steps(&p, 1, 0, 8).iter().positions(),
            vec![1, 2, 4, 5, 6, 7]
        );
        fill(&mut p, 1, 0, 16, 8);
        assert_eq!(pj::steps(&p, 1, 0, 16).iter().positions(), vec![0, 8]);
        assert!(set_vel(&mut p, 1, 0, 8, 0.5));
        assert!(!set_vel(&mut p, 1, 0, 3, 0.5), "пустой шаг силы не имеет");
        assert_eq!(vels(&p, 1, 0, 16)[8], 64.0 / 127.0);
    }

    #[test]
    fn random_is_repeatable_and_leans_on_downbeats() {
        let (mut a, mut b) = (piece(), piece());
        random(&mut a, 1, 0, 64, 9);
        random(&mut b, 1, 0, 64, 9);
        assert_eq!(a, b);
        let s = pj::steps(&a, 1, 0, 64);
        let down = (0..64).step_by(8).filter(|&k| s[k]).count();
        let off = (0..64).filter(|k| k % 4 == 1).filter(|&k| s[k]).count();
        assert!(down * 2 > off, "сильные доли {down}/8, слабые {off}/16");
    }

    trait Positions {
        fn positions(self) -> Vec<usize>;
    }
    impl<'a, I: Iterator<Item = &'a bool>> Positions for I {
        fn positions(self) -> Vec<usize> {
            self.enumerate()
                .filter(|(_, b)| **b)
                .map(|(i, _)| i)
                .collect()
        }
    }
}
