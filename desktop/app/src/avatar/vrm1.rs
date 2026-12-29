use serde_json::{Value, json};

fn items(v: &Value) -> impl Iterator<Item = &Value> {
    v.as_array().into_iter().flatten()
}

fn expression(name: &str) -> &str {
    match name {
        "aa" => "a",
        "ih" => "i",
        "ou" => "u",
        "ee" => "e",
        "oh" => "o",
        "happy" => "joy",
        "sad" => "sorrow",
        "relaxed" => "fun",
        "blinkLeft" => "blink_l",
        "blinkRight" => "blink_r",
        s => s,
    }
}

fn bone(name: &str) -> &str {
    match name {
        "leftThumbMetacarpal" => "leftThumbProximal",
        "rightThumbMetacarpal" => "rightThumbProximal",
        "leftThumbProximal" => "leftThumbIntermediate",
        "rightThumbProximal" => "rightThumbIntermediate",
        s => s,
    }
}

fn get<'a>(list: &'a Value, n: &Value) -> Option<&'a Value> {
    list.get(usize::try_from(n.as_u64()?).ok()?)
}

fn physics(sec: &Value) -> Value {
    let mut colliders = Vec::new();
    for c in items(&sec["colliders"]) {
        let mut circles = Vec::new();
        let sphere = &c["shape"]["sphere"];
        let capsule = &c["shape"]["capsule"];
        if sphere.is_object() {
            circles.push(sphere.clone());
        } else if capsule.is_object() {
            let radius = capsule["radius"].as_f64().unwrap_or_default();
            if radius > 0.0 {
                let a = super::f3(&capsule["offset"], [0.; 3]);
                let b = super::f3(&capsule["tail"], [0.; 3]);
                let distance = (0..3).map(|i| (a[i] - b[i]).powi(2)).sum::<f32>().sqrt();
                let n = ((distance as f64 / (radius * 0.7)).ceil() as usize).clamp(1, 48);
                for j in 0..=n {
                    let offset: [f32; 3] =
                        std::array::from_fn(|i| a[i] + (b[i] - a[i]) * j as f32 / n as f32);
                    circles.push(json!({"offset":offset,"radius":radius}));
                }
            }
        }
        colliders.push(json!({"node":c["node"],"colliders":circles}));
    }
    let mut groups = Vec::new();
    for spring in items(&sec["springs"]) {
        let mut ids = Vec::new();
        for group in items(&spring["colliderGroups"]) {
            if let Some(g) = get(&sec["colliderGroups"], group) {
                ids.extend(items(&g["colliders"]).filter_map(Value::as_u64));
            }
        }
        ids.sort_unstable();
        ids.dedup();
        let joints: Vec<_> = items(&spring["joints"]).collect();
        for pair in joints.windows(2) {
            let p = pair[0];
            groups.push(json!({"tip":pair[1]["node"],"bones":[p["node"]],"stiffiness":p["stiffness"],"dragForce":p["dragForce"],"gravityDir":p["gravityDir"],"gravityPower":p["gravityPower"],"hitRadius":p["hitRadius"],"colliderGroups":ids}));
        }
    }
    json!({"colliderGroups":colliders,"boneGroups":groups})
}

pub(super) fn read(doc: &Value) -> Value {
    let ext = &doc["extensions"];
    let body = &ext["VRMC_vrm"];
    let mut bones = Vec::new();
    for (name, n) in body["humanoid"]["humanBones"]
        .as_object()
        .into_iter()
        .flatten()
    {
        bones.push(json!({"node":n["node"],"bone":bone(name)}));
    }
    let mut expressions = Vec::new();
    for kind in ["preset", "custom"] {
        for (name, exp) in body["expressions"][kind].as_object().into_iter().flatten() {
            let mut binds = Vec::new();
            for b in items(&exp["morphTargetBinds"]) {
                if let Some(node) = get(&doc["nodes"], &b["node"])
                    && let Some(mesh) = node["mesh"].as_u64()
                {
                    binds.push(json!({"mesh":mesh,"index":b["index"],"weight":100.0*b["weight"].as_f64().unwrap_or(1.0)}));
                }
            }
            expressions.push(json!({"presetName":expression(name),"binds":binds}));
        }
    }
    let mut mats = Vec::new();
    for m in items(&doc["materials"]) {
        let t = &m["extensions"]["VRMC_materials_mtoon"];
        if t.is_object() {
            mats.push(json!({"name":m["name"],
 "floatProperties":{"_ShadeShift":t["shadingShiftFactor"],"_ShadeToony":t["shadingToonyFactor"],"_RimFresnelPower":t["parametricRimFresnelPowerFactor"],"_RimLift":t["parametricRimLiftFactor"]},
 "vectorProperties":{"_ShadeColor":t["shadeColorFactor"],"_RimColor":t["parametricRimColorFactor"]},
 "textureProperties":{"_ShadeTexture":t["shadeMultiplyTexture"]["index"],"_SphereAdd":t["matcapTexture"]["index"]}}));
        }
    }
    json!({"humanoid":{"humanBones":bones},"blendShapeMaster":{"blendShapeGroups":expressions},"materialProperties":mats,"secondaryAnimation":physics(&ext["VRMC_springBone"])})
}
