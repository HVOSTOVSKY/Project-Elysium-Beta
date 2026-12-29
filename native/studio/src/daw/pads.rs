//! Pads — DAW.
use serde_json::{Value, json};

pub const ROOT: u8 = 36;
pub const N: usize = 16;

const DEFAULT: [(&str, &str, u8); N] = [
    ("Бочка", "Бочки/Бочка живая (сильно).wav", 0),
    ("Римшот", "Малые/Малый край (средне).wav", 0),
    ("Малый", "Малые/Малый (сильно).wav", 0),
    ("Хлопок", "Хлопки/Хлопок.wav", 0),
    ("Малый 2", "Малые/Малый глубокий (сильно).wav", 0),
    ("Том низ", "Томы/Том напольный (сильно).wav", 0),
    ("Хэт закр.", "Хэты/Хэт закрытый (сильно).wav", 1),
    ("Том 2", "Томы/Том средне-низкий (сильно).wav", 0),
    ("Хэт педаль", "Хэты/Хэт педаль (сильно).wav", 1),
    ("Том 3", "Томы/Том средне-высокий (сильно).wav", 0),
    ("Хэт откр.", "Хэты/Хэт открытый (сильно).wav", 1),
    ("Том верх", "Томы/Том высокий (сильно).wav", 0),
    ("808", "808 и суб/808 короткая.wav", 0),
    ("Крэш", "Тарелки/Крэш (сильно).wav", 0),
    ("Бубен", "Перкуссия/Бубен 1 (Hit Mid).wav", 0),
    ("Райд", "Тарелки/Райд (сильно).wav", 0),
];

const KIT: &str = "Стартовый набор";

pub fn default_pads() -> Vec<Value> {
    DEFAULT
        .iter()
        .map(|(name, file, choke)| {
            let rel = format!("{KIT}/{file}");
            let ok = super::model::samples_root().join(&rel).exists();
            json!({ "name": name, "file": if ok { rel } else { String::new() }, "choke": choke })
        })
        .collect()
}

pub fn name_of(file: &str) -> String {
    let stem = std::path::Path::new(file)
        .file_stem()
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_default();
    stem.split(" (").next().unwrap_or(&stem).trim().to_string()
}

fn join(pads: &[Value]) -> (Vec<f32>, Vec<f32>, Vec<f32>) {
    let mut l = Vec::new();
    let mut r = Vec::new();
    let mut starts = Vec::with_capacity(N);
    for k in 0..N {
        starts.push(l.len());
        let file = pads.get(k).and_then(|p| p["file"].as_str()).unwrap_or("");
        match super::model::sample(file) {
            Some(s) => {
                let step = s.sr as f64 / SR as f64;
                let n = (s.l.len() as f64 / step).floor() as usize;
                let at = |v: &[f32], j: usize| v.get(j).copied().unwrap_or(0.0);
                for i in 0..n {
                    let x = i as f64 * step;
                    let j = x as usize;
                    let w = (x - j as f64) as f32;
                    l.push(at(&s.l, j) + (at(&s.l, j + 1) - at(&s.l, j)) * w);
                    r.push(at(&s.r, j) + (at(&s.r, j + 1) - at(&s.r, j)) * w);
                }
            }

            None => {
                l.extend([0.0; 64]);
                r.extend([0.0; 64]);
            }
        }
    }
    let total = l.len().max(1) as f32;
    let slices = starts.iter().map(|s| *s as f32 / total).collect();
    (l, r, slices)
}

const SR: u32 = 48_000;

pub fn build(pads: &[Value]) -> Result<(String, Vec<f32>), String> {
    let (l, r, slices) = join(pads);
    let key: String = pads
        .iter()
        .map(|p| p["file"].as_str().unwrap_or(""))
        .collect::<Vec<_>>()
        .join("\n");
    let mut h: u64 = 0xcbf29ce484222325;
    for b in key.bytes() {
        h = (h ^ b as u64).wrapping_mul(0x100000001b3);
    }
    let rel = format!("Пэды/набор-{h:016x}.wav");
    let path = super::model::samples_root().join(&rel);
    if !path.exists() {
        std::fs::create_dir_all(path.parent().unwrap()).map_err(|e| e.to_string())?;
        let spec = hound::WavSpec {
            channels: 2,
            sample_rate: SR,
            bits_per_sample: 32,
            sample_format: hound::SampleFormat::Float,
        };
        let mut w = hound::WavWriter::create(&path, spec).map_err(|e| e.to_string())?;
        for i in 0..l.len() {
            w.write_sample(l[i]).map_err(|e| e.to_string())?;
            w.write_sample(r[i]).map_err(|e| e.to_string())?;
        }
        w.finalize().map_err(|e| e.to_string())?;
    }
    Ok((rel, slices))
}

pub fn apply(track: &mut Value) -> Result<(), String> {
    let pads: Vec<Value> = track["sampler"]["pads"]
        .as_array()
        .cloned()
        .unwrap_or_default();
    let (rel, slices) = build(&pads)?;
    let chokes: Vec<u64> = (0..N)
        .map(|k| pads.get(k).and_then(|p| p["choke"].as_u64()).unwrap_or(0))
        .collect();
    track["sample"] = json!(rel);
    track["root"] = json!(ROOT);
    let o = &mut track["sampler"];
    o["slices"] = json!(slices);
    o["chokes"] = json!(chokes);
    o["oneshot"] = json!(true);
    o["fixed"] = json!(true);
    o["normalize"] = json!(false);
    o["r"] = json!(0.01);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pad_names_drop_the_velocity_note() {
        assert_eq!(name_of("Хэты/Хэт открытый (сильно).wav"), "Хэт открытый");
        assert_eq!(name_of("/x/Kick 01.wav"), "Kick 01");
    }

    #[test]
    fn empty_pads_still_give_sixteen_ordered_slices() {
        let (l, _, slices) = join(&[]);
        assert_eq!(slices.len(), N);
        assert!(slices.windows(2).all(|w| w[0] < w[1]), "{slices:?}");
        assert_eq!(l.len(), 64 * N);
    }
}
