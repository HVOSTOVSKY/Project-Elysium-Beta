//! Fx rack — DAW.
use serde_json::{Value, json};

use super::model::{self, FxDef, fx_params};
use super::project as pj;

pub const MACROS: usize = 8;

fn num(v: &Value, key: &str) -> Option<f64> {
    v[key].as_f64()
}

pub fn apply(fx: &mut [FxDef], v: &Value) {
    for m in v["macros"].as_array().into_iter().flatten() {
        let val = num(m, "v").unwrap_or(0.0).clamp(0.0, 1.0) as f32;
        for l in m["links"].as_array().into_iter().flatten() {
            let (Some(slot), Some(param)) = (l["slot"].as_u64(), l["param"].as_u64()) else {
                continue;
            };
            let Some(f) = fx.get_mut(slot as usize) else {
                continue;
            };
            let Some(sp) = fx_params(f.kind).get(param as usize) else {
                continue;
            };
            let lo = num(l, "lo").unwrap_or(sp.min as f64) as f32;
            let hi = num(l, "hi").unwrap_or(sp.max as f64) as f32;
            f.p[param as usize] = (lo + (hi - lo) * val).clamp(sp.min, sp.max);
        }
    }
}

fn macro_mut(p: &mut Value, ins: usize, k: usize) -> Option<&mut Value> {
    let x = pj::insert_mut(p, ins)?;
    let list = pj::arr(x, "macros");
    while list.len() <= k {
        let n = list.len() + 1;
        list.push(json!({ "name": format!("Макро {n}"), "v": 0.0, "links": [] }));
    }
    list.get_mut(k)
}

pub fn set_value(p: &mut Value, ins: usize, k: usize, v: f64) {
    if k < MACROS {
        if let Some(m) = macro_mut(p, ins, k) {
            m["v"] = json!(v.clamp(0.0, 1.0));
        }
    }
}

pub fn link(p: &mut Value, ins: usize, k: usize, knob_id: &str) -> Result<String, String> {
    let parts: Vec<&str> = knob_id.split(':').collect();
    let n = |i: usize| parts.get(i).and_then(|x| x.parse::<usize>().ok());
    let (Some("fx"), Some(kin), Some(slot), Some("p"), Some(param)) = (
        parts.first().copied(),
        n(1),
        n(2),
        parts.get(3).copied(),
        n(4),
    ) else {
        return Err("Сначала тронь ручку эффекта в окне эффекта этой вставки.".into());
    };
    if kin != ins {
        return Err("Последняя ручка — с другой вставки: макро ведёт только свою цепочку.".into());
    }
    let f = pj::insert(p, ins)["fx"]
        .get(slot)
        .cloned()
        .unwrap_or(Value::Null);
    let kind = model::fx_kind(&model::txt(&f["type"])).ok_or("Такого эффекта в слоте нет.")?;
    let sp = fx_params(kind)
        .get(param)
        .ok_or("У эффекта нет такой ручки.")?;
    let now = f["p"][sp.key].as_f64().unwrap_or(sp.def as f64);
    let hi = if now >= sp.max as f64 - 1e-6 {
        sp.min as f64
    } else {
        sp.max as f64
    };
    let name = format!("{} · {}", model::fx_name(kind).1, sp.label);
    let m = macro_mut(p, ins, k).ok_or("Нет вставки.")?;
    let links = pj::arr(m, "links");
    links.retain(|l| {
        !(l["slot"].as_u64() == Some(slot as u64) && l["param"].as_u64() == Some(param as u64))
    });
    links.push(json!({ "slot": slot, "param": param, "lo": now, "hi": hi, "name": name }));

    m["v"] = json!(0.0);
    Ok(format!("Макро {} ведёт «{name}»", k + 1))
}

pub fn unlink_all(p: &mut Value, ins: usize, k: usize) {
    if let Some(m) = macro_mut(p, ins, k) {
        m["links"] = json!([]);
    }
}

pub fn rename(p: &mut Value, ins: usize, k: usize, name: &str) {
    if let Some(m) = macro_mut(p, ins, k) {
        m["name"] = json!(name.chars().take(24).collect::<String>());
    }
}

pub fn list(p: &Value, ins: usize) -> Vec<(String, f32, usize)> {
    let saved = pj::insert(p, ins)["macros"]
        .as_array()
        .cloned()
        .unwrap_or_default();
    (0..MACROS)
        .map(|k| match saved.get(k) {
            Some(m) => (
                model::txt(&m["name"]),
                num(m, "v").unwrap_or(0.0) as f32,
                m["links"].as_array().map_or(0, |a| a.len()),
            ),
            None => (format!("Макро {}", k + 1), 0.0, 0),
        })
        .collect()
}

pub fn links_text(p: &Value, ins: usize, k: usize) -> String {
    pj::insert(p, ins)["macros"][k]["links"]
        .as_array()
        .map(|a| {
            a.iter()
                .map(|l| model::txt(&l["name"]))
                .collect::<Vec<_>>()
                .join(", ")
        })
        .unwrap_or_default()
}

pub fn chains_dir() -> std::path::PathBuf {
    model::music_root().join("chains")
}

pub fn chains() -> Vec<(String, std::path::PathBuf)> {
    let mut out: Vec<(String, std::path::PathBuf)> = std::fs::read_dir(chains_dir())
        .into_iter()
        .flatten()
        .flatten()
        .map(|e| e.path())
        .filter(|path| path.extension().is_some_and(|x| x == "json"))
        .map(|path| {
            (
                path.file_stem()
                    .map(|s| s.to_string_lossy().into_owned())
                    .unwrap_or_default(),
                path,
            )
        })
        .collect();
    out.sort_by(|a, b| a.0.to_lowercase().cmp(&b.0.to_lowercase()));
    out
}

pub fn save(p: &Value, ins: usize, name: &str) -> Result<std::path::PathBuf, String> {
    let clean: String = name
        .chars()
        .map(|c| {
            if c.is_alphanumeric() || matches!(c, ' ' | '-' | '_') {
                c
            } else {
                '_'
            }
        })
        .take(60)
        .collect::<String>()
        .trim()
        .to_string();
    if clean.is_empty() {
        return Err("Нужно имя цепочки.".into());
    }
    let x = pj::insert(p, ins);
    let body = json!({ "elysium_chain": 1, "name": name, "fx": x["fx"].clone(), "macros": x["macros"].clone() });
    let dir = chains_dir();
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let path = dir.join(format!("{clean}.json"));
    std::fs::write(&path, serde_json::to_vec_pretty(&body).unwrap_or_default())
        .map_err(|e| e.to_string())?;
    Ok(path)
}

pub fn load(p: &mut Value, ins: usize, path: &std::path::Path) -> Result<(), String> {
    let body: Value = serde_json::from_slice(&std::fs::read(path).map_err(|e| e.to_string())?)
        .map_err(|e| e.to_string())?;
    if !body["fx"].is_array() {
        return Err("В файле нет цепочки эффектов.".into());
    }
    let x = pj::insert_mut(p, ins).ok_or("Нет такой вставки.")?;
    x["fx"] = body["fx"].clone();
    x["macros"] = if body["macros"].is_array() {
        body["macros"].clone()
    } else {
        json!([])
    };
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn piece() -> Value {
        json!({ "mixer": { "master": {}, "inserts": [{ "name": "Вокал", "fx": [
            { "type": "reverb", "p": { "size": 0.6, "damp": 0.3 }, "on": true, "mix": 1.0 },
            { "type": "delay", "p": {}, "on": true, "mix": 1.0 }
        ] }] } })
    }

    #[test]
    fn a_macro_moves_two_effects_at_once() {
        let mut p = piece();
        link(&mut p, 1, 0, "fx:1:0:p:0").unwrap();
        link(&mut p, 1, 0, "fx:1:1:p:1").unwrap();
        set_value(&mut p, 1, 0, 1.0);
        let x = pj::insert(&p, 1).clone();
        let mut fx: Vec<FxDef> = x["fx"]
            .as_array()
            .unwrap()
            .iter()
            .filter_map(FxDef::from_json)
            .collect();
        apply(&mut fx, &x);
        assert!(
            (fx[0].p[0] - 1.0).abs() < 1e-6,
            "размер ревера ушёл к краю: {}",
            fx[0].p[0]
        );
        let delay_fb = &fx_params(fx[1].kind)[1];
        assert!((fx[1].p[1] - delay_fb.max).abs() < 1e-6);
        assert!(link(&mut p, 1, 1, "ins:1:vol").is_err(), "не ручка эффекта");
        assert!(link(&mut p, 1, 1, "fx:2:0:p:0").is_err(), "чужая вставка");
    }

    #[test]
    fn a_chain_survives_save_and_load() {
        let mut p = piece();
        link(&mut p, 1, 2, "fx:1:0:p:1").unwrap();
        let name = format!("тест-цепочка-{}", std::process::id());
        let path = save(&p, 1, &name).unwrap();
        let mut q = piece();
        pj::insert_mut(&mut q, 1).unwrap()["fx"] = json!([]);
        load(&mut q, 1, &path).unwrap();
        let _ = std::fs::remove_file(&path);
        assert_eq!(pj::insert(&q, 1)["fx"].as_array().unwrap().len(), 2);
        assert_eq!(list(&q, 1)[2].2, 1, "макро 3 ведёт одну ручку");
    }
}
