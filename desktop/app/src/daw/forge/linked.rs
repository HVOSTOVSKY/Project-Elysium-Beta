use super::super::{audio, grain, multi, noise, osc, spectral, table};
use serde_json::Value;
use std::{path::Path, sync::Arc};

pub enum Layer {
    Wave(Arc<table::Wavetable>),
    Sample(Arc<Vec<f32>>, grain::GrainParams),
    Spectrum(spectral::Spectrum, f32, f32, bool),
    Multi(multi::Multi),
}
#[derive(Default)]
pub struct Bank {
    pub layers: [Option<Layer>; 3],
    pub noise: Option<Arc<Vec<f32>>>,
}

pub fn id(params: &[(String, f32)]) -> Option<String> {
    let mut parts = [0; 4];
    for (k, v) in params {
        let i = match k.as_str() {
            "s2_id0" => 0,
            "s2_id1" => 1,
            "s2_id2" => 2,
            "s2_id3" => 3,
            _ => continue,
        };
        parts[i] = v.round().clamp(0., 1048575.) as u32;
    }
    (parts != [0; 4]).then(|| parts.iter().map(|n| format!("{n:05x}")).collect())
}

fn wave(samples: Vec<f32>) -> Result<Layer, String> {
    if !(2048..=2048 * 256).contains(&samples.len())
        || !samples.len().is_multiple_of(2048)
        || !samples.iter().all(|v| v.is_finite())
    {
        return Err("Таблица должна содержать 1–256 кадров по 2048 отсчётов".into());
    }
    let frames = samples
        .as_chunks::<2048>()
        .0
        .iter()
        .map(|row| row.iter().map(|&v| v as f64).collect())
        .collect();
    Ok(Layer::Wave(Arc::new(table::build("linked", frames))))
}

pub fn read(dir: &Path, key: &str) -> Result<Arc<Bank>, String> {
    let file = dir.join(format!("{key}.json"));
    let bytes =
        std::fs::read(&file).map_err(|_| "Нет ресурсов Сайрена. Повтори импорт пресета.")?;
    let data: Value = serde_json::from_slice(&bytes).map_err(|e| e.to_string())?;
    let mut bank = Bank::default();
    let mut multis = std::collections::HashMap::<std::path::PathBuf, multi::Multi>::new();
    for (i, name) in ["a", "b", "c", "noise"].iter().enumerate() {
        let item = &data[*name];
        if item.is_null() {
            continue;
        }
        if i < 3 && item["embedded"].is_array() {
            let samples: Vec<f32> =
                serde_json::from_value(item["embedded"].clone()).map_err(|e| e.to_string())?;
            bank.layers[i] = Some(wave(samples)?);
            continue;
        }
        let library = data["root"]
            .as_str()
            .filter(|name| !name.is_empty())
            .ok_or("Нет папки библиотеки")?;
        let root = Path::new(library)
            .canonicalize()
            .map_err(|_| "Нет папки библиотеки")?;
        let root = root.as_path();
        if i < 3
            && item["type"] == "MultiSample"
            && let Some(sfz) = item["embedded_sfz"].as_str()
        {
            let relative = Path::new(item["path"].as_str().ok_or("Нет пути SFZ")?);
            let folder = root
                .join(relative.parent().ok_or("Нет каталога SFZ")?)
                .canonicalize()
                .map_err(|e| e.to_string())?;
            if !folder.starts_with(root) || !folder.is_dir() {
                return Err("Каталог SFZ вне библиотеки".into());
            }
            bank.layers[i] = Some(Layer::Multi(multi::load_linked(
                &folder.join("embedded.sfz"),
                root,
                Some(sfz),
            )?));
            continue;
        }
        let path = root
            .join(item["path"].as_str().ok_or("Нет пути")?)
            .canonicalize()
            .map_err(|_| format!("Файл {} недоступен", item["path"]))?;
        if !path.starts_with(root) || !path.is_file() {
            return Err("Файл вне библиотеки".into());
        }
        if i == 3 {
            bank.noise = Some(Arc::new(
                audio::decode_linked(&path, Some(noise::SR as u32))?.1,
            ));
            continue;
        }
        let number = |k: &str, d: f32| item[k].as_f64().map_or(d, |v| v as f32);
        let semi = 60.0 - number("base", 60.);
        bank.layers[i] = Some(match item["type"].as_str() {
            Some("WT") => wave(audio::decode_linked(&path, None)?.1)?,
            Some("MultiSample") => {
                if !multis.contains_key(&path) {
                    multis.insert(path.clone(), multi::load_linked(&path, root, None)?);
                }
                Layer::Multi(multis[&path].clone())
            }
            Some("Spectral") => Layer::Spectrum(
                spectral::analyse(&audio::decode_linked(&path, Some(noise::SR as u32))?.1),
                semi,
                number("scan", 0.),
                item["track"] != false,
            ),
            Some("Sample" | "Granular") => Layer::Sample(
                Arc::new(audio::decode_linked(&path, Some(noise::SR as u32))?.1),
                grain::GrainParams {
                    on: true,
                    semi,
                    mode: number("mode", 3.) as u8,
                    keytrack: item["track"] != false,
                    scan: number("scan", 0.),
                    density: number("density", 30.),
                    len: number("length", 0.08),
                    rand_pos: number("spread", 0.),
                    ..Default::default()
                },
            ),
            _ => return Err("Неизвестный тип слоя".into()),
        });
    }
    Ok(Arc::new(bank))
}

pub enum Player {
    Sample(Box<grain::Granulator>),
    Spectrum(Box<spectral::Voice>, f32),
    Multi(Box<multi::Player>),
}
impl Player {
    pub fn new(layer: &Layer, seed: u32) -> Option<Self> {
        Some(match layer {
            Layer::Wave(_) => return None,
            Layer::Sample(..) => Self::Sample(Box::new(grain::Granulator::new(seed))),
            Layer::Spectrum(..) => Self::Spectrum(Box::default(), 0.),
            Layer::Multi(_) => Self::Multi(Box::default()),
        })
    }
    pub fn start(&mut self, layer: &Layer, key: u8, vel: u8) {
        match (self, layer) {
            (Self::Sample(g), _) => g.retrigger(),
            (Self::Spectrum(s, last), _) => {
                s.start();
                *last = 0.;
            }
            (Self::Multi(m), Layer::Multi(bank)) => m.start(bank, key, vel),
            _ => {}
        }
    }
    pub fn tick(
        &mut self,
        layer: &Layer,
        p: &osc::OscParams,
        (pitch, pos): (f32, f32),
        sr: f32,
        gate: bool,
        first: bool,
    ) -> (f32, f32) {
        let shift = 12. * p.octave as f32 + p.semi as f32 + p.fine / 100.;
        let mono = match (self, layer) {
            (Self::Sample(g), Layer::Sample(buf, base)) => {
                let mut gp = *base;
                gp.semi += shift;
                gp.level = p.level;
                gp.pan = p.pan;
                gp.pos = pos;
                return g.tick(buf, &gp, pitch, sr, noise::SR, 0., 0., 0., 0.);
            }
            (Self::Spectrum(s, last), Layer::Spectrum(sp, semi, scan, track)) => {
                if first {
                    *last = s.tick(
                        sp,
                        &spectral::Params {
                            pos,
                            scan: *scan,
                            semi: shift + semi,
                            warp: 0,
                            amt: 0.,
                        },
                        if *track { pitch } else { 60. },
                    );
                }
                *last
            }
            (Self::Multi(m), Layer::Multi(_)) => m.tick(pitch + shift, sr, gate),
            _ => 0.,
        } * p.level
            * std::f32::consts::SQRT_2;
        let a = (p.pan + 1.) * std::f32::consts::FRAC_PI_4;
        (mono * a.cos(), mono * a.sin())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn s2_manifest_keeps_frames_and_isolation() {
        let path = std::env::temp_dir().join(format!("seiren-{}", std::process::id()));
        std::fs::create_dir_all(&path).unwrap();
        let key = id(&[("s2_id1".into(), 1048575.)]).unwrap();
        assert_eq!(key, "00000fffff0000000000");
        let samples: Vec<f32> = (0..4096)
            .map(|i| {
                (std::f32::consts::TAU * i as f32 / 2048.).sin() * if i < 2048 { 1. } else { -1. }
            })
            .collect();
        let data = serde_json::json!({"b":{"type":"WT","embedded":samples}});
        let file = path.join(format!("{key}.json"));
        std::fs::write(&file, data.to_string()).unwrap();
        let bank = read(&path, &key).unwrap();
        assert!(bank.layers[0].is_none());
        let Some(Layer::Wave(t)) = &bank.layers[1] else {
            panic!()
        };
        assert!(t.sample(0.25, 0., 0) > 0.9 && t.sample(0.25, 1., 0) < -0.9);
        let dir = path.join("tables");
        std::fs::create_dir(&dir).unwrap();
        let outside = serde_json::json!({
            "root": dir, "a": {"type": "WT", "path": format!("../{key}.json")}
        });
        std::fs::write(&file, outside.to_string()).unwrap();
        assert_eq!(
            read(&path, &key).err().as_deref(),
            Some("Файл вне библиотеки")
        );
        std::fs::remove_dir(dir).unwrap();
        std::fs::remove_file(file).unwrap();
        std::fs::remove_dir(&path).unwrap();
        assert!(read(&path, &key).is_err());
    }
}
