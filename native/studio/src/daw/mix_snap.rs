//! Mix snap — DAW.
use serde_json::{Value, json};

use super::project as pj;

pub const KEYS: [&str; 4] = ["A", "B", "C", "D"];

fn insert_state(x: &Value) -> Value {
    let fx: Vec<Value> = x["fx"].as_array().into_iter().flatten().map(|f| json!({
        "type": f["type"].clone(), "p": f["p"].clone(), "mix": f["mix"].clone(), "on": f["on"].clone(),
    })).collect();
    json!({ "vol": x["vol"].clone(), "pan": x["pan"].clone(), "mute": x["mute"].clone(), "fx": fx })
}

pub fn save(p: &mut Value, key: &str) {
    let n = pj::n_inserts(p);
    let inserts: Vec<Value> = (0..=n).map(|k| insert_state(pj::insert(p, k))).collect();
    let tracks: Vec<Value> = p["tracks"]
        .as_array()
        .into_iter()
        .flatten()
        .map(|t| json!({ "volume": t["volume"].clone(), "pan": t["pan"].clone() }))
        .collect();
    if !p["mixer_snaps"].is_object() {
        p["mixer_snaps"] = json!({});
    }
    p["mixer_snaps"][key] = json!({ "tracks": tracks, "inserts": inserts });
    p["mixer_snap_on"] = json!(key);
}

fn put(dst: &mut Value, src: &Value, key: &str) {
    if !src[key].is_null() {
        dst[key] = src[key].clone();
    }
}

pub fn recall(p: &mut Value, key: &str) -> bool {
    let snap = p["mixer_snaps"][key].clone();
    if !snap.is_object() {
        return false;
    }
    for (i, s) in snap["tracks"].as_array().into_iter().flatten().enumerate() {
        if let Some(t) = p["tracks"].get_mut(i) {
            put(t, s, "volume");
            put(t, s, "pan");
        }
    }
    for (k, s) in snap["inserts"].as_array().into_iter().flatten().enumerate() {
        let Some(x) = pj::insert_mut(p, k) else {
            continue;
        };
        put(x, s, "vol");
        put(x, s, "pan");
        put(x, s, "mute");
        for (j, sf) in s["fx"].as_array().into_iter().flatten().enumerate() {
            let Some(f) = x["fx"].get_mut(j) else {
                continue;
            };
            if f["type"] != sf["type"] {
                continue;
            }
            put(f, sf, "p");
            put(f, sf, "mix");
            put(f, sf, "on");
        }
    }
    p["mixer_snap_on"] = json!(key);
    true
}

pub fn state(p: &Value) -> (String, String) {
    let have: String = KEYS
        .iter()
        .filter(|k| p["mixer_snaps"][**k].is_object())
        .copied()
        .collect();
    (have, p["mixer_snap_on"].as_str().unwrap_or("").to_string())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_and_b_mixes_switch_in_one_click() {
        let mut p = json!({
            "tracks": [{ "volume": 0.8, "pan": 0.0 }],
            "mixer": { "master": { "vol": 0.8 }, "inserts": [
                { "vol": 0.7, "fx": [{ "type": "reverb", "p": { "size": 0.3 }, "mix": 0.5, "on": true }] }
            ] }
        });
        save(&mut p, "A");
        p["tracks"][0]["volume"] = json!(0.4);
        p["mixer"]["inserts"][0]["fx"][0]["p"]["size"] = json!(0.9);
        save(&mut p, "B");
        assert!(recall(&mut p, "A"));
        assert_eq!(p["tracks"][0]["volume"], json!(0.8));
        assert_eq!(p["mixer"]["inserts"][0]["fx"][0]["p"]["size"], json!(0.3));

        p["mixer"]["inserts"][0]["fx"][0] = json!({ "type": "delay", "p": { "time": 0.5 } });
        assert!(recall(&mut p, "B"));
        assert_eq!(
            p["mixer"]["inserts"][0]["fx"][0]["p"],
            json!({ "time": 0.5 })
        );
        assert_eq!(state(&p), ("AB".to_string(), "B".to_string()));
        assert!(!recall(&mut p, "D"));
    }
}
