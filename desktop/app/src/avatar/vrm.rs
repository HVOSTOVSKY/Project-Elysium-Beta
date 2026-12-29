
use std::collections::HashMap;

use serde_json::Value;

use super::math::{M4, Q, V3};

#[derive(Clone, Copy, PartialEq)]
pub enum Alpha {
    Opaque,
    Mask,
    Blend,
}

pub struct Material {
    pub reactive: bool,
    pub color: [f32; 4],
    pub image: Option<usize>,
    pub alpha: Alpha,
    pub cutoff: f32,
    pub double: bool,
    pub shade: [f32; 3],
    pub shade_image: Option<usize>,
    pub toony: f32,
    pub shift: f32,
    pub rim: [f32; 3],
    pub rim_power: f32,
    pub rim_lift: f32,
    pub sphere: Option<usize>,
    pub indirect: f32,
}

pub struct Prim {
    pub pos: Vec<V3>,
    pub nrm: Vec<V3>,
    pub uv: Vec<[f32; 2]>,
    pub joints: Vec<[u16; 4]>,
    pub weights: Vec<[f32; 4]>,
    pub idx: Vec<u32>,
    pub targets: Vec<Vec<V3>>,
    pub material: usize,
}

#[allow(dead_code)]
pub struct Node {
    pub name: String,
    pub t: V3,
    pub r: Q,
    pub s: V3,
    pub children: Vec<usize>,
    pub mesh: Option<usize>,
    pub skin: Option<usize>,
}

pub struct Skin {
    pub joints: Vec<usize>,
    pub ibm: Vec<M4>,
}

#[derive(Clone)]
pub struct Collider {
    pub node: usize,
    pub offset: V3,
    pub radius: f32,
}

#[derive(Clone)]
pub struct SpringGroup {
    pub tip: Option<usize>,
    pub bones: Vec<usize>,
    pub stiffness: f32,
    pub drag: f32,
    pub gravity: V3,
    pub power: f32,
    pub radius: f32,
    pub colliders: Vec<usize>,
}

pub struct Model {
    pub nodes: Vec<Node>,
    pub roots: Vec<usize>,
    pub meshes: Vec<Vec<Prim>>,
    pub skins: Vec<Skin>,
    pub materials: Vec<Material>,
    pub images: Vec<(u32, u32, Vec<u8>)>,
    pub bones: HashMap<String, usize>,
    pub shapes: HashMap<String, Vec<(usize, usize, f32)>>,
    pub springs: Vec<SpringGroup>,
    pub collider_groups: Vec<Vec<Collider>>,
}

struct Gltf<'a> {
    j: Value,
    bin: &'a [u8],
}

impl<'a> Gltf<'a> {
    fn view(&self, i: usize) -> (&'a [u8], usize) {
        let v = &self.j["bufferViews"][i];
        let off = v["byteOffset"].as_u64().unwrap_or(0) as usize;
        let len = v["byteLength"].as_u64().unwrap_or(0) as usize;
        (
            &self.bin[off..off + len],
            v["byteStride"].as_u64().unwrap_or(0) as usize,
        )
    }

    fn floats(&self, acc: usize) -> (Vec<f32>, usize) {
        let a = &self.j["accessors"][acc];
        let count = a["count"].as_u64().unwrap_or(0) as usize;
        let n = match a["type"].as_str().unwrap_or("SCALAR") {
            "VEC2" => 2,
            "VEC3" => 3,
            "VEC4" => 4,
            "MAT4" => 16,
            _ => 1,
        };
        let ct = a["componentType"].as_u64().unwrap_or(5126);
        let norm = a["normalized"].as_bool().unwrap_or(false);
        let csize = match ct {
            5120 | 5121 => 1,
            5122 | 5123 => 2,
            _ => 4,
        };
        let mut out = vec![0f32; count * n];
        let Some(bv) = a["bufferView"].as_u64() else {
            return (out, n);
        };
        let (data, stride) = self.view(bv as usize);
        let base = a["byteOffset"].as_u64().unwrap_or(0) as usize;
        let stride = if stride == 0 { csize * n } else { stride };
        for i in 0..count {
            for k in 0..n {
                let o = base + i * stride + k * csize;
                let v = match ct {
                    5126 => f32::from_le_bytes([data[o], data[o + 1], data[o + 2], data[o + 3]]),
                    5121 => {
                        let x = data[o] as f32;
                        if norm { x / 255. } else { x }
                    }
                    5120 => {
                        let x = data[o] as i8 as f32;
                        if norm { (x / 127.).max(-1.) } else { x }
                    }
                    5123 => {
                        let x = u16::from_le_bytes([data[o], data[o + 1]]) as f32;
                        if norm { x / 65535. } else { x }
                    }
                    5122 => {
                        let x = i16::from_le_bytes([data[o], data[o + 1]]) as f32;
                        if norm { (x / 32767.).max(-1.) } else { x }
                    }
                    5125 => {
                        u32::from_le_bytes([data[o], data[o + 1], data[o + 2], data[o + 3]]) as f32
                    }
                    _ => 0.,
                };
                out[i * n + k] = v;
            }
        }
        if let Some(sp) = a.get("sparse") {
            let cnt = sp["count"].as_u64().unwrap_or(0) as usize;
            let ia = &sp["indices"];
            let (idata, _) = self.view(ia["bufferView"].as_u64().unwrap_or(0) as usize);
            let ioff = ia["byteOffset"].as_u64().unwrap_or(0) as usize;
            let ict = ia["componentType"].as_u64().unwrap_or(5125);
            let va = &sp["values"];
            let (vdata, _) = self.view(va["bufferView"].as_u64().unwrap_or(0) as usize);
            let voff = va["byteOffset"].as_u64().unwrap_or(0) as usize;
            for s in 0..cnt {
                let idx = match ict {
                    5121 => idata[ioff + s] as usize,
                    5123 => {
                        u16::from_le_bytes([idata[ioff + s * 2], idata[ioff + s * 2 + 1]]) as usize
                    }
                    _ => u32::from_le_bytes([
                        idata[ioff + s * 4],
                        idata[ioff + s * 4 + 1],
                        idata[ioff + s * 4 + 2],
                        idata[ioff + s * 4 + 3],
                    ]) as usize,
                };
                for k in 0..n {
                    let o = voff + (s * n + k) * 4;
                    if idx < count {
                        out[idx * n + k] = f32::from_le_bytes([
                            vdata[o],
                            vdata[o + 1],
                            vdata[o + 2],
                            vdata[o + 3],
                        ]);
                    }
                }
            }
        }
        (out, n)
    }

    fn v3(&self, acc: usize) -> Vec<V3> {
        let (f, _) = self.floats(acc);
        f.chunks(3).map(|c| [c[0], c[1], c[2]]).collect()
    }
}

fn f3(v: &Value, d: V3) -> V3 {
    v.as_array()
        .map(|a| {
            [
                a[0].as_f64().unwrap_or(0.) as f32,
                a[1].as_f64().unwrap_or(0.) as f32,
                a[2].as_f64().unwrap_or(0.) as f32,
            ]
        })
        .unwrap_or(d)
}

fn vrm_vector(v: &Value, default: V3, collider: bool) -> V3 {
    if !v.is_object() {
        return f3(v, default);
    }
    let mut xyz = ["x", "y", "z"].map(|k| v[k].as_f64().unwrap_or_default() as f32);
    if collider {
        xyz[2] = -xyz[2];
    }
    xyz
}

fn texture_cap(name: &str) -> u32 {
    match name {
        "_18" | "N00_000_Hair_00_nml" | "_19" => 2048,
        _ => 1024,
    }
}

#[path = "vrm1.rs"]
mod vrm1;

pub fn load(path: &std::path::Path) -> Result<Model, String> {
    let data = std::fs::read(path).map_err(|e| format!("{}: {e}", path.display()))?;
    if data.len() < 20 || &data[..4] != b"glTF" {
        return Err("не glb".into());
    }
    let jlen = u32::from_le_bytes([data[12], data[13], data[14], data[15]]) as usize;
    let mut j: Value =
        serde_json::from_slice(data.get(20..20 + jlen).ok_or("обрезан JSON модели")?)
            .map_err(|e| e.to_string())?;
    let bstart = 20 + jlen;
    if data.len() < bstart + 8 {
        return Err("нет блока BIN".into());
    }
    let blen = u32::from_le_bytes([
        data[bstart],
        data[bstart + 1],
        data[bstart + 2],
        data[bstart + 3],
    ]) as usize;
    let bin = data
        .get(bstart + 8..bstart + 8 + blen)
        .ok_or("обрезан BIN модели")?;
    if j["extensions"]["VRMC_vrm"].is_object() {
        j["extensions"]["VRM"] = vrm1::read(&j);
    }
    let g = Gltf { j, bin };
    let j = &g.j;

    let nodes: Vec<Node> = j["nodes"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|n| Node {
            name: n["name"].as_str().unwrap_or("").to_string(),
            t: f3(&n["translation"], [0.; 3]),
            r: n["rotation"]
                .as_array()
                .map(|a| {
                    [
                        a[0].as_f64().unwrap_or(0.) as f32,
                        a[1].as_f64().unwrap_or(0.) as f32,
                        a[2].as_f64().unwrap_or(0.) as f32,
                        a[3].as_f64().unwrap_or(1.) as f32,
                    ]
                })
                .unwrap_or([0., 0., 0., 1.]),
            s: f3(&n["scale"], [1.; 3]),
            children: n["children"]
                .as_array()
                .map(|a| {
                    a.iter()
                        .filter_map(|x| x.as_u64().map(|v| v as usize))
                        .collect()
                })
                .unwrap_or_default(),
            mesh: n["mesh"].as_u64().map(|v| v as usize),
            skin: n["skin"].as_u64().map(|v| v as usize),
        })
        .collect();
    let scene = j["scene"].as_u64().unwrap_or(0) as usize;
    let roots: Vec<usize> = j["scenes"][scene]["nodes"]
        .as_array()
        .map(|a| {
            a.iter()
                .filter_map(|x| x.as_u64().map(|v| v as usize))
                .collect()
        })
        .unwrap_or_default();

    let skins: Vec<Skin> = j["skins"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|s| {
            let joints: Vec<usize> = s["joints"]
                .as_array()
                .map(|a| {
                    a.iter()
                        .filter_map(|x| x.as_u64().map(|v| v as usize))
                        .collect()
                })
                .unwrap_or_default();
            let ibm = match s["inverseBindMatrices"].as_u64() {
                Some(acc) => {
                    let (f, _) = g.floats(acc as usize);
                    f.chunks(16)
                        .map(|c| {
                            let mut m = [0f32; 16];
                            m.copy_from_slice(c);
                            m
                        })
                        .collect()
                }
                None => vec![super::math::ID; joints.len()],
            };
            Skin { joints, ibm }
        })
        .collect();

    let meshes: Vec<Vec<Prim>> = j["meshes"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|m| {
            m["primitives"]
                .as_array()
                .cloned()
                .unwrap_or_default()
                .iter()
                .map(|p| {
                    let at = &p["attributes"];
                    let pos = at["POSITION"]
                        .as_u64()
                        .map(|a| g.v3(a as usize))
                        .unwrap_or_default();
                    let nrm = at["NORMAL"]
                        .as_u64()
                        .map(|a| g.v3(a as usize))
                        .unwrap_or_else(|| vec![[0., 0., 1.]; pos.len()]);
                    let uv = at["TEXCOORD_0"]
                        .as_u64()
                        .map(|a| {
                            g.floats(a as usize)
                                .0
                                .chunks(2)
                                .map(|c| [c[0], c[1]])
                                .collect()
                        })
                        .unwrap_or_else(|| vec![[0., 0.]; pos.len()]);
                    let joints = at["JOINTS_0"]
                        .as_u64()
                        .map(|a| {
                            g.floats(a as usize)
                                .0
                                .chunks(4)
                                .map(|c| [c[0] as u16, c[1] as u16, c[2] as u16, c[3] as u16])
                                .collect()
                        })
                        .unwrap_or_else(|| vec![[0; 4]; pos.len()]);
                    let weights = at["WEIGHTS_0"]
                        .as_u64()
                        .map(|a| {
                            g.floats(a as usize)
                                .0
                                .chunks(4)
                                .map(|c| [c[0], c[1], c[2], c[3]])
                                .collect()
                        })
                        .unwrap_or_else(|| vec![[1., 0., 0., 0.]; pos.len()]);
                    let idx = p["indices"]
                        .as_u64()
                        .map(|a| g.floats(a as usize).0.iter().map(|x| *x as u32).collect())
                        .unwrap_or_else(|| (0..pos.len() as u32).collect());
                    let targets = p["targets"]
                        .as_array()
                        .cloned()
                        .unwrap_or_default()
                        .iter()
                        .map(|t| {
                            t["POSITION"]
                                .as_u64()
                                .map(|a| g.v3(a as usize))
                                .unwrap_or_default()
                        })
                        .collect();
                    Prim {
                        pos,
                        nrm,
                        uv,
                        joints,
                        weights,
                        idx,
                        targets,
                        material: p["material"].as_u64().unwrap_or(0) as usize,
                    }
                })
                .collect()
        })
        .collect();

    let textures: Vec<usize> = j["textures"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|t| t["source"].as_u64().unwrap_or(0) as usize)
        .collect();
    let mtoon: HashMap<String, Value> = j["extensions"]["VRM"]["materialProperties"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .into_iter()
        .map(|m| (m["name"].as_str().unwrap_or("").to_string(), m))
        .collect();
    let materials: Vec<Material> = j["materials"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|m| {
            let pbr = &m["pbrMetallicRoughness"];
            let color = pbr["baseColorFactor"]
                .as_array()
                .map(|a| {
                    [
                        a[0].as_f64().unwrap_or(1.) as f32,
                        a[1].as_f64().unwrap_or(1.) as f32,
                        a[2].as_f64().unwrap_or(1.) as f32,
                        a[3].as_f64().unwrap_or(1.) as f32,
                    ]
                })
                .unwrap_or([1.; 4]);
            let image = pbr["baseColorTexture"]["index"]
                .as_u64()
                .and_then(|t| textures.get(t as usize).copied());
            let alpha = match m["alphaMode"].as_str().unwrap_or("OPAQUE") {
                "MASK" => Alpha::Mask,
                "BLEND" => Alpha::Blend,
                _ => Alpha::Opaque,
            };
            let mt = mtoon
                .get(m["name"].as_str().unwrap_or(""))
                .cloned()
                .unwrap_or(Value::Null);
            let fl = |k: &str, d: f32| {
                mt["floatProperties"][k]
                    .as_f64()
                    .map(|x| x as f32)
                    .unwrap_or(d)
            };
            let v3 = |k: &str, d: [f32; 3]| {
                mt["vectorProperties"][k]
                    .as_array()
                    .filter(|a| a.len() >= 3)
                    .map(|a| {
                        [
                            a[0].as_f64().unwrap_or(0.) as f32,
                            a[1].as_f64().unwrap_or(0.) as f32,
                            a[2].as_f64().unwrap_or(0.) as f32,
                        ]
                    })
                    .unwrap_or(d)
            };
            let tx = |k: &str| {
                mt["textureProperties"][k]
                    .as_u64()
                    .and_then(|t| textures.get(t as usize).copied())
            };
            let has = !mt.is_null();
            Material {
                reactive: m["name"] == "ElysiumPulse",
                color,
                image,
                alpha,
                cutoff: m["alphaCutoff"].as_f64().unwrap_or(0.5) as f32,
                double: m["doubleSided"].as_bool().unwrap_or(false),
                shade: v3(
                    "_ShadeColor",
                    if has {
                        [0.97, 0.81, 0.86]
                    } else {
                        [0.8, 0.78, 0.85]
                    },
                ),
                shade_image: tx("_ShadeTexture").or(image),
                toony: fl("_ShadeToony", 0.9),
                shift: fl("_ShadeShift", 0.0),
                rim: v3("_RimColor", [0.0; 3]),
                rim_power: fl("_RimFresnelPower", 1.0).max(0.01),
                rim_lift: fl("_RimLift", 0.0),
                sphere: tx("_SphereAdd"),
                indirect: fl("_IndirectLightIntensity", 0.1),
            }
        })
        .collect();

    let images: Vec<(u32, u32, Vec<u8>)> = j["images"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|im| {
            let bytes = im["bufferView"]
                .as_u64()
                .map(|v| g.view(v as usize).0)
                .unwrap_or(&[]);
            match image::load_from_memory(bytes) {
                Ok(img) => {
                    let img = if img.width().max(img.height())
                        > texture_cap(im["name"].as_str().unwrap_or(""))
                    {
                        img.thumbnail(
                            texture_cap(im["name"].as_str().unwrap_or("")),
                            texture_cap(im["name"].as_str().unwrap_or("")),
                        )
                    } else {
                        img
                    };
                    let r = img.to_rgba8();
                    (r.width(), r.height(), r.into_raw())
                }
                Err(_) => (1, 1, vec![255, 255, 255, 255]),
            }
        })
        .collect();

    let vrm = &j["extensions"]["VRM"];
    let secondary = &vrm["secondaryAnimation"];
    let collider_groups: Vec<Vec<Collider>> = secondary["colliderGroups"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|group| {
            let node = group["node"].as_u64().unwrap_or(0) as usize;
            group["colliders"]
                .as_array()
                .cloned()
                .unwrap_or_default()
                .iter()
                .map(|collider| Collider {
                    node,
                    offset: vrm_vector(&collider["offset"], [0.0; 3], true),
                    radius: collider["radius"].as_f64().unwrap_or(0.05) as f32,
                })
                .collect()
        })
        .collect();
    let springs: Vec<SpringGroup> = secondary["boneGroups"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .map(|group| SpringGroup {
            tip: group["tip"].as_u64().map(|i| i as usize),
            bones: group["bones"]
                .as_array()
                .map(|a| {
                    a.iter()
                        .filter_map(|v| v.as_u64().map(|v| v as usize))
                        .collect()
                })
                .unwrap_or_default(),
            stiffness: group["stiffiness"].as_f64().unwrap_or(1.0) as f32,
            drag: group["dragForce"].as_f64().unwrap_or(0.4) as f32,
            gravity: vrm_vector(&group["gravityDir"], [0.0, -1.0, 0.0], false),
            power: group["gravityPower"].as_f64().unwrap_or(0.0) as f32,
            radius: group["hitRadius"].as_f64().unwrap_or(0.01) as f32,
            colliders: group["colliderGroups"]
                .as_array()
                .map(|a| {
                    a.iter()
                        .filter_map(|v| v.as_u64().map(|v| v as usize))
                        .collect()
                })
                .unwrap_or_default(),
        })
        .collect();
    let bones: HashMap<String, usize> = vrm["humanoid"]["humanBones"]
        .as_array()
        .cloned()
        .unwrap_or_default()
        .iter()
        .filter_map(|b| {
            Some((
                b["bone"].as_str()?.to_string(),
                b["node"].as_u64()? as usize,
            ))
        })
        .collect();
    let shapes: HashMap<String, Vec<(usize, usize, f32)>> =
        vrm["blendShapeMaster"]["blendShapeGroups"]
            .as_array()
            .cloned()
            .unwrap_or_default()
            .iter()
            .map(|g| {
                let name = g["presetName"]
                    .as_str()
                    .filter(|p| !p.is_empty() && *p != "unknown")
                    .unwrap_or_else(|| g["name"].as_str().unwrap_or(""))
                    .to_lowercase();
                let binds = g["binds"]
                    .as_array()
                    .cloned()
                    .unwrap_or_default()
                    .iter()
                    .map(|b| {
                        (
                            b["mesh"].as_u64().unwrap_or(0) as usize,
                            b["index"].as_u64().unwrap_or(0) as usize,
                            b["weight"].as_f64().unwrap_or(100.) as f32 / 100.,
                        )
                    })
                    .collect();
                (name, binds)
            })
            .collect();

    Ok(Model {
        nodes,
        roots,
        meshes,
        skins,
        materials,
        images,
        bones,
        shapes,
        springs,
        collider_groups,
    })
}

#[cfg(test)]
mod vrm_vectors {
    use super::*;
    #[test]
    fn preserves_nonzero_offsets_and_converts_depth_once() {
        let v = serde_json::json!({"x":0.04, "y":-0.1, "z":0.03});
        assert_eq!(vrm_vector(&v, [0.; 3], true), [0.04, -0.1, -0.03]);
        assert_eq!(vrm_vector(&v, [0.; 3], false), [0.04, -0.1, 0.03]);
    }
}

#[test]
fn vrm1_expression_targets_mesh_and_thumb() {
    let doc = serde_json::json!({
        "nodes":[{},{"mesh":5}],
        "extensions":{"VRMC_vrm":{
            "humanoid":{"humanBones":{"leftThumbMetacarpal":{"node":8},"leftThumbProximal":{"node":10}}},
            "expressions":{"preset":{"aa":{"morphTargetBinds":[{"node":1,"index":4,"weight":0.75}]}}}
        },"VRMC_springBone":{"colliders":[{"node":8,"shape":{"capsule":{"offset":[0,0,0],"tail":[0,0,0.1],"radius":0.05}}}],"colliderGroups":[{"colliders":[0]}],"springs":[{"joints":[{"node":3},{"node":5}],"colliderGroups":[0]}]}}
    });
    let data = vrm1::read(&doc);
    let exp = &data["blendShapeMaster"]["blendShapeGroups"][0];
    assert_eq!(exp["presetName"], "a");
    assert_eq!(exp["binds"][0]["mesh"], 5);
    assert_eq!(exp["binds"][0]["weight"], 75.0);
    assert!(
        data["humanoid"]["humanBones"]
            .as_array()
            .unwrap()
            .iter()
            .any(|v| v["bone"] == "leftThumbIntermediate" && v["node"] == 10)
    );
    let secondary = &data["secondaryAnimation"];
    assert_eq!(secondary["boneGroups"][0]["bones"][0], 3);
    assert!(
        secondary["colliderGroups"][0]["colliders"]
            .as_array()
            .unwrap()
            .len()
            >= 3
    );
}
