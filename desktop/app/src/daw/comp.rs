
use serde_json::{Value, json};

pub const XF_SECS: f64 = 0.010;

fn span_of(c: &Value) -> (f64, f64) {
    let s = c["start"].as_f64().unwrap_or(0.0);
    (s, s + c["beats"].as_f64().unwrap_or(0.0))
}

fn set_span(c: &mut Value, start: f64, end: f64) {
    let (s, _) = span_of(c);
    let off = c["offset"].as_f64().unwrap_or(0.0);
    c["offset"] = json!(off + (start - s));
    c["start"] = json!(start);
    c["beats"] = json!(end - start);
}

pub fn put(
    clips: &mut Vec<Value>,
    take: usize,
    span: (f64, f64),
    lane: u64,
    xf: f64,
) -> Result<usize, String> {
    let src = clips.get(take).cloned().ok_or("Нет такого клипа.")?;
    let group = src["take_group"].as_u64().ok_or("Это не дубль записи.")?;
    let (cs, ce) = span_of(&src);
    let (lo, hi) = (span.0.max(cs), span.1.min(ce));
    if hi - lo < xf * 2.0 {
        return Err("Отрезок вне дубля или слишком короткий.".into());
    }
    let a = (lo - xf * 0.5).max(cs);
    let b = (hi + xf * 0.5).min(ce);
    let mut keep = Vec::with_capacity(clips.len() + 2);
    for c in clips.drain(..) {
        if c["comp_group"].as_u64() != Some(group) {
            keep.push(c);
            continue;
        }
        let (s, e) = span_of(&c);
        if e <= a || s >= b {
            keep.push(c);
        } else if s >= a && e <= b {
        } else if s < a && e > b {
            let mut left = c.clone();
            set_span(&mut left, s, a + xf);
            left["fade_out"] = json!(xf);
            let mut right = c;
            set_span(&mut right, b - xf, e);
            right["fade_in"] = json!(xf);
            keep.push(left);
            keep.push(right);
        } else if s < a {
            let mut c = c;
            set_span(&mut c, s, a + xf);
            c["fade_out"] = json!(xf);
            keep.push(c);
        } else {
            let mut c = c;
            set_span(&mut c, b - xf, e);
            c["fade_in"] = json!(xf);
            keep.push(c);
        }
    }
    *clips = keep;
    let take_no = src["take"].as_u64().unwrap_or(0);
    let mut new = json!({
        "path": src["path"], "start": a, "offset": src["offset"].as_f64().unwrap_or(0.0) + (a - cs),
        "beats": b - a, "lane": lane, "name": format!("Чистовик · дубль {take_no}"),
        "insert": src["insert"], "gain": src["gain"], "pan": src["pan"], "speed": 1, "pitch": 0,
        "comp_group": group, "fade_in": xf, "fade_out": xf,
    });
    if new["insert"].is_null() {
        new["insert"] = json!(0);
    }
    clips.push(new);
    for c in clips
        .iter_mut()
        .filter(|c| c["take_group"].as_u64() == Some(group))
    {
        c["mute"] = json!(true);
    }
    Ok(clips.len() - 1)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn takes() -> Vec<Value> {
        vec![
            json!({"path": "takes/a.wav", "start": 0.0, "beats": 8.0, "offset": 0.0, "lane": 1, "take_group": 7, "take": 1}),
            json!({"path": "takes/b.wav", "start": 0.0, "beats": 8.0, "offset": 0.0, "lane": 2, "take_group": 7, "take": 2}),
            json!({"path": "loops/drums.wav", "start": 0.0, "beats": 8.0, "lane": 0}),
        ]
    }

    fn comp(clips: &[Value]) -> Vec<(f64, f64, String, f64, f64)> {
        let mut v: Vec<_> = clips
            .iter()
            .filter(|c| c["comp_group"].is_u64())
            .map(|c| {
                let (s, e) = span_of(c);
                (
                    s,
                    e,
                    c["path"].as_str().unwrap().to_string(),
                    c["fade_in"].as_f64().unwrap_or(0.0),
                    c["fade_out"].as_f64().unwrap_or(0.0),
                )
            })
            .collect();
        v.sort_by(|a, b| a.0.total_cmp(&b.0));
        v
    }

    #[test]
    fn best_bits_of_two_takes_make_one_clean_lane() {
        let xf = 0.02;
        let mut c = takes();
        put(&mut c, 0, (0.0, 8.0), 9, xf).unwrap(); // Entire first take
        put(&mut c, 1, (2.0, 4.0), 9, xf).unwrap(); // Middle section from the second take
        let lane = comp(&c);
        assert_eq!(lane.len(), 3, "{lane:?}");
        assert_eq!(lane[1].2, "takes/b.wav");
        assert!((lane[0].1 - lane[1].0 - xf).abs() < 1e-9, "{lane:?}");
        assert!((lane[1].1 - lane[2].0 - xf).abs() < 1e-9, "{lane:?}");
        assert!(lane[0].4 > 0.0 && lane[1].3 > 0.0 && lane[2].3 > 0.0);
        let right = c
            .iter()
            .find(|x| x["comp_group"].is_u64() && x["start"].as_f64().unwrap() > 3.0)
            .unwrap();
        assert!(
            (right["offset"].as_f64().unwrap() - right["start"].as_f64().unwrap()).abs() < 1e-9
        );
        assert!(
            c.iter()
                .filter(|x| x["take_group"].is_u64())
                .all(|x| x["mute"] == json!(true))
        );
        assert!(c[2].get("mute").is_none());
    }

    #[test]
    fn a_new_bit_over_the_whole_old_one_replaces_it() {
        let mut c = takes();
        put(&mut c, 0, (2.0, 4.0), 9, 0.02).unwrap();
        put(&mut c, 1, (1.0, 6.0), 9, 0.02).unwrap();
        let lane = comp(&c);
        assert_eq!(lane.len(), 1);
        assert_eq!(lane[0].2, "takes/b.wav");
        assert!(put(&mut c, 2, (0.0, 2.0), 9, 0.02).is_err(), "не дубль");
    }
}
