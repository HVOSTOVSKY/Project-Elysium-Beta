use std::collections::HashMap;

use super::math::{M4, Q, V3, mul, point, trs};
use super::{Rig, globals, vrm};

#[derive(Clone, Copy)]
struct Particle {
    position: V3,
    previous: V3,
    group: usize,
    tail: V3,
    step: f32,
}

pub(super) struct State {
    particles: HashMap<usize, Particle>,
}

fn unit(v: V3) -> V3 {
    let length = v.iter().map(|x| x * x).sum::<f32>().sqrt().max(1e-8);
    v.map(|x| x / length)
}

fn add(a: V3, b: V3) -> V3 {
    [a[0] + b[0], a[1] + b[1], a[2] + b[2]]
}

fn sub(a: V3, b: V3) -> V3 {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}

fn scale(v: V3, k: f32) -> V3 {
    v.map(|x| x * k)
}

fn distance(a: V3, b: V3) -> f32 {
    sub(a, b).iter().map(|x| x * x).sum::<f32>().sqrt()
}

fn inverse(q: Q) -> Q {
    [-q[0], -q[1], -q[2], q[3]]
}

fn rotation(m: &M4) -> Q {
    let trace = m[0] + m[5] + m[10];
    let mut q = if trace > 0.0 {
        let s = (trace + 1.0).sqrt() * 2.0;
        [
            (m[6] - m[9]) / s,
            (m[8] - m[2]) / s,
            (m[1] - m[4]) / s,
            s / 4.0,
        ]
    } else if m[0] > m[5] && m[0] > m[10] {
        let s = (1.0 + m[0] - m[5] - m[10]).sqrt() * 2.0;
        [
            s / 4.0,
            (m[1] + m[4]) / s,
            (m[8] + m[2]) / s,
            (m[6] - m[9]) / s,
        ]
    } else if m[5] > m[10] {
        let s = (1.0 + m[5] - m[0] - m[10]).sqrt() * 2.0;
        [
            (m[1] + m[4]) / s,
            s / 4.0,
            (m[6] + m[9]) / s,
            (m[8] - m[2]) / s,
        ]
    } else {
        let s = (1.0 + m[10] - m[0] - m[5]).sqrt() * 2.0;
        [
            (m[8] + m[2]) / s,
            (m[6] + m[9]) / s,
            s / 4.0,
            (m[1] - m[4]) / s,
        ]
    };
    let length = q.iter().map(|x| x * x).sum::<f32>().sqrt().max(1e-8);
    q.iter_mut().for_each(|x| *x /= length);
    q
}

fn between(a: V3, b: V3) -> Q {
    let a = unit(a);
    let b = unit(b);
    let cross = [
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    ];
    let dot = a
        .iter()
        .zip(b)
        .map(|(x, y)| x * y)
        .sum::<f32>()
        .clamp(-1.0, 1.0);
    if dot < -0.9999 {
        let axis = if a[0].abs() < 0.8 {
            unit([0., a[2], -a[1]])
        } else {
            unit([-a[2], 0., a[0]])
        };
        return [axis[0], axis[1], axis[2], 0.0];
    }
    let q = [cross[0], cross[1], cross[2], 1.0 + dot];
    let length = q.iter().map(|x| x * x).sum::<f32>().sqrt().max(1e-8);
    q.map(|x| x / length)
}

fn outside(p: V3, pivot: V3, length: f32, center: V3, radius: f32) -> V3 {
    if distance(p, center) >= radius {
        return p;
    }
    let d = distance(pivot, center);
    if d < 1e-6 {
        return p;
    }
    let axis = scale(sub(center, pivot), d.recip());
    let along = ((length * length + d * d - radius * radius) / (2. * d)).clamp(-length, length);
    let v = sub(p, pivot);
    let dot = v.iter().zip(axis).map(|(x, y)| x * y).sum::<f32>();
    let mut tangent = sub(v, scale(axis, dot));
    if distance(tangent, [0.; 3]) < 1e-6 {
        tangent = if axis[0].abs() < 0.8 {
            [0., axis[2], -axis[1]]
        } else {
            [-axis[2], 0., axis[0]]
        };
    }
    add(
        pivot,
        add(
            scale(axis, along),
            scale(
                unit(tangent),
                (length * length - along * along).max(0.).sqrt(),
            ),
        ),
    )
}

impl State {
    pub(super) fn new(model: &vrm::Model, rig: &Rig) -> Self {
        let rest = globals(&rig.rest_local, &rig.parent, &rig.order);
        let mut particles = HashMap::new();
        let mut groups = vec![None; model.nodes.len()];
        for (group, spring) in model.springs.iter().enumerate() {
            for &bone in &spring.bones {
                if let Some(g) = groups.get_mut(bone) {
                    *g = Some(group);
                }
            }
        }
        for &i in &rig.order {
            if model.bones.values().any(|&bone| bone == i) {
                groups[i] = None;
                continue;
            }
            let Some(group) = groups[i].or_else(|| {
                rig.parent[i]
                    .and_then(|p| groups[p])
                    .filter(|&g| model.springs[g].tip.is_none())
            }) else {
                continue;
            };
            groups[i] = Some(group);
            let node = &model.nodes[i];
            let tail = node
                .children
                .iter()
                .filter(|&&child| model.springs[group].tip.is_none_or(|tip| tip == child))
                .filter_map(|&child| model.nodes.get(child))
                .find(|c| distance(c.t, [0.; 3]) > 1e-6)
                .map(|c| c.t)
                .unwrap_or_else(|| {
                    let world = unit(sub(
                        point(&rest[i], [0.; 3]),
                        rig.parent[i]
                            .map(|p| point(&rest[p], [0.; 3]))
                            .unwrap_or([0.; 3]),
                    ));
                    let local: V3 = std::array::from_fn(|j| {
                        (0..3).map(|k| world[k] * rest[i][j * 4 + k]).sum()
                    });
                    scale(unit(local), 0.07)
                });
            if distance(tail, [0.; 3]) < 1e-6 {
                continue;
            }
            let position = point(&rest[i], tail);
            particles.insert(
                i,
                Particle {
                    position,
                    previous: position,
                    group,
                    tail,
                    step: 0.,
                },
            );
        }
        Self { particles }
    }

    pub(super) fn apply(&mut self, model: &vrm::Model, rig: &Rig, local: &mut [M4], dt: f32) {
        if !dt.is_finite() || dt <= 0. || self.particles.is_empty() {
            return;
        }
        let steps = (dt.min(0.1) * 60.).ceil().max(1.) as usize;
        let step = dt.min(0.1) / steps as f32;
        let mut global = globals(local, &rig.parent, &rig.order);
        for _ in 0..steps {
            for &i in &rig.order {
                let parent = rig.parent[i].map(|p| global[p]).unwrap_or(super::math::ID);
                global[i] = mul(&parent, &local[i]);
                let Some(p) = self.particles.get_mut(&i) else {
                    continue;
                };
                let spring = &model.springs[p.group];
                let node = &model.nodes[i];
                let bind = mul(&parent, &rig.rest_local[i]);
                let pivot = point(&bind, [0.; 3]);
                let target = point(&bind, p.tail);
                let length = distance(target, pivot);
                if length < 1e-6 {
                    continue;
                }
                let axis = unit(sub(target, pivot));
                let old = if distance(p.position, target) > 0.45 {
                    p.previous = target;
                    target
                } else {
                    p.position
                };
                let damping = (1. - spring.drag.clamp(0., 1.)).powf(step * 60.);
                let velocity = scale(sub(old, p.previous), damping * step / p.step.max(1e-5));
                let force = add(
                    scale(axis, spring.stiffness.max(0.)),
                    scale(spring.gravity, spring.power),
                );
                let trial = add(add(old, velocity), scale(force, step * step * 60.));
                let mut ray = unit(sub(trial, pivot));
                if distance(ray, [0.; 3]) < 0.5 {
                    ray = axis;
                }
                let deviation = sub(ray, axis);
                let angle = distance(ray, axis);
                let limit = if node.name.contains("EliSkirt") {
                    0.25
                } else {
                    0.48
                };
                if angle > limit {
                    ray = unit(add(axis, scale(deviation, limit / angle)));
                }
                let mut next = add(pivot, scale(ray, length));
                for _ in 0..2 {
                    for &group in &spring.colliders {
                        let Some(colliders) = model.collider_groups.get(group) else {
                            continue;
                        };
                        for c in colliders {
                            if let Some(m) = global.get(c.node) {
                                next = outside(
                                    next,
                                    pivot,
                                    length,
                                    point(m, c.offset),
                                    c.radius + spring.radius,
                                );
                            }
                        }
                    }
                }
                let correction = between(axis, sub(next, pivot));
                let delta = super::math::qmul(correction, rotation(&bind));
                let r = super::math::qmul(inverse(rotation(&parent)), delta);
                local[i] = trs(node.t, r, node.s);
                global[i] = mul(&parent, &local[i]);
                p.previous = if angle > limit { next } else { old };
                p.position = next;
                p.step = step;
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::avatar::math::{ID, trs};
    use crate::avatar::{Rig as AvatarRig, vrm::Node};

    fn model(with_collider: bool) -> vrm::Model {
        let child = if with_collider { 0.02 } else { 0.1 };
        vrm::Model {
            nodes: vec![
                Node {
                    name: "root".into(),
                    t: [0.0; 3],
                    r: [0.0, 0.0, 0.0, 1.0],
                    s: [1.0; 3],
                    children: vec![1],
                    mesh: None,
                    skin: None,
                },
                Node {
                    name: "hair".into(),
                    t: [0.0, -child, 0.0],
                    r: [0.0, 0.0, 0.0, 1.0],
                    s: [1.0; 3],
                    children: vec![],
                    mesh: None,
                    skin: None,
                },
            ],
            roots: vec![0],
            meshes: vec![],
            skins: vec![],
            materials: vec![],
            images: vec![],
            bones: HashMap::new(),
            shapes: HashMap::new(),
            springs: vec![vrm::SpringGroup {
                tip: None,
                bones: vec![1],
                stiffness: 0.8,
                drag: 0.4,
                gravity: [0.0, -1.0, 0.0],
                power: 0.0,
                radius: 0.005,
                colliders: if with_collider { vec![0] } else { vec![] },
            }],
            collider_groups: if with_collider {
                vec![vec![vrm::Collider {
                    node: 0,
                    offset: [0., -0.075, 0.01],
                    radius: 0.05,
                }]]
            } else {
                vec![]
            },
        }
    }

    #[test]
    fn root_drives_descendants_and_tip_bends_at_joint() {
        let mut m = model(false);
        m.nodes[1].children = vec![2];
        m.nodes.push(Node {
            name: "tip".into(),
            t: [0., -0.08, 0.],
            r: [0., 0., 0., 1.],
            s: [1.; 3],
            children: vec![],
            mesh: None,
            skin: None,
        });
        let rig = crate::avatar::rig(&m);
        let mut state = State::new(&m, &rig);
        assert!(state.particles.contains_key(&2));
        let mut local = rig.rest_local.clone();
        local[0] = trs([0.03, 0., 0.], [0., 0., 0., 1.], [1.; 3]);
        state.apply(&m, &rig, &mut local, 1. / 60.);
        let g = globals(&local, &rig.parent, &rig.order);
        let tip = point(&g[2], [0.; 3]);
        assert!(tip[0] < 0.029);
        assert!(distance(tip, position(&state)) < 0.0001);
        assert!((distance(point(&g[1], [0.; 3]), tip) - 0.08).abs() < 0.0001);
    }

    fn position(state: &State) -> V3 {
        state.particles[&1].position
    }

    #[test]
    fn particle_lags_and_recovers_without_stretching() {
        let model = model(false);
        let rig = crate::avatar::rig(&model);
        let mut state = State::new(&model, &rig);
        let mut local = rig.rest_local.clone();
        local[0] = trs([0.2, 0.0, 0.0], [0.0, 0.0, 0.0, 1.0], [1.0; 3]);
        state.apply(&model, &rig, &mut local, 1.0 / 30.0);
        assert!(position(&state)[0] < 0.19, "{:?}", position(&state));
        for _ in 0..119 {
            state.apply(&model, &rig, &mut local, 1.0 / 30.0);
        }
        let got = position(&state);
        assert!((got[0] - 0.2).abs() < 0.01, "{got:?}");
        let length = (got[0] - 0.2).hypot(got[1] + 0.1);
        assert!((length - 0.07).abs() < 0.002, "{got:?} length={length}");
    }

    #[test]
    fn collider_pushes_hair_out_of_the_body() {
        let model = model(true);
        let rig: AvatarRig = crate::avatar::rig(&model);
        let mut state = State::new(&model, &rig);
        let mut local = rig.rest_local.clone();
        state.apply(&model, &rig, &mut local, 1.0 / 30.0);
        let got = position(&state);
        let distance = distance(got, model.collider_groups[0][0].offset);
        assert!(distance >= 0.054, "{got:?} distance={distance}");
    }

    #[test]
    fn no_spring_groups_keep_the_original_pose() {
        let mut model = model(false);
        model.springs.clear();
        let rig = crate::avatar::rig(&model);
        let mut state = State::new(&model, &rig);
        let mut local = rig.rest_local.clone();
        state.apply(&model, &rig, &mut local, 1.0 / 30.0);
        assert_eq!(local[0], ID);
    }

    #[test]
    #[ignore = "Local regression check for first-generation Iris chains"]
    fn iris_chain_probe() {
        let path = std::env::var("ELYSIUM_AVATAR_MODEL").unwrap();
        let m = vrm::load(std::path::Path::new(&path)).unwrap();
        let r = crate::avatar::rig(&m);
        let mut s = State::new(&m, &r);
        let mut local = r.rest_local.clone();
        let mut worst = 0_f32;
        let mut max_angle = 0_f32;
        let mut hair = 0;
        let mut skirt = 0;
        for &i in s.particles.keys() {
            hair += usize::from(m.nodes[i].name.contains("Sec_Hair"));
            skirt += usize::from(m.nodes[i].name.contains("EliSkirt"));
        }
        assert_eq!(skirt, 80);
        assert_eq!(
            hair,
            m.nodes
                .iter()
                .filter(|n| n.name.contains("Sec_Hair"))
                .count()
        );
        assert!(hair > 0);
        for f in 0..360 {
            local.clone_from(&r.rest_local);
            for key in ["hips", "head"] {
                let i = m.bones[key];
                let q = super::super::math::euler(
                    0.,
                    0.25 * (f as f32 * 0.07).sin(),
                    0.1 * (f as f32 * 0.12).sin(),
                );
                local[i] = trs(
                    m.nodes[i].t,
                    super::super::math::qmul(m.nodes[i].r, q),
                    m.nodes[i].s,
                );
            }
            s.apply(&m, &r, &mut local, 1. / 60.);
            let g = globals(&local, &r.parent, &r.order);
            for (&i, p) in &s.particles {
                let actual = point(&g[i], p.tail);
                assert!(actual.iter().all(|x| x.is_finite()));
                worst = worst.max(distance(actual, p.position));
                let parent = r.parent[i].unwrap();
                let axis = point(&mul(&g[parent], &r.rest_local[i]), p.tail);
                let x = distance(axis, actual) / distance(p.tail, [0.; 3]);
                max_angle = max_angle.max(x);
            }
        }
        eprintln!(
            "Iris {} particles, {hair} hair, {skirt} skirt, max tip error {worst:.7}m, max relative deflection {max_angle:.4}",
            s.particles.len()
        );
        assert!(worst < 0.0001);
        assert!(max_angle > 0.02 && max_angle < 1.);
    }
}
