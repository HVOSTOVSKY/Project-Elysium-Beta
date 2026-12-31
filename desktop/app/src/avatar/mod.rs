
pub mod command;
mod gestures;
mod gl;
mod ik;
pub mod math;
pub mod spring;
pub mod viseme;
pub mod vrm;
pub(crate) mod visibility;
mod wire;

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use math::{ID, M4, V3, dir, euler, look_at, mul, perspective, point, qmul, trs};

#[derive(Default, Clone)]
pub struct Input {
    pub body: command::Body,
    pub speaking: bool,
    pub thinking: bool,
    pub playing: bool,
    pub busy: bool,
    pub emotion: String,
    pub mouth: viseme::Frame,
    pub look: (f32, f32),
}

pub struct Frame {
    pub w: u32,
    pub h: u32,
    pub px: Vec<u8>,
}

pub static INPUT: Mutex<Option<Input>> = Mutex::new(None);
pub static FRAME: Mutex<Option<Arc<Frame>>> = Mutex::new(None);
pub static ERROR: Mutex<String> = Mutex::new(String::new());
static PENDING_GESTURE: Mutex<String> = Mutex::new(String::new());
static ACTIVE: AtomicBool = AtomicBool::new(false);
static STARTED: AtomicBool = AtomicBool::new(false);

pub fn set_active(on: bool) {
    ACTIVE.store(on, Ordering::Relaxed);
}

pub fn set_input(i: Input) {
    *INPUT.lock().unwrap() = Some(i);
}

pub fn perform(name: &str) {
    *PENDING_GESTURE.lock().unwrap() = name.to_string();
}

pub fn model_path() -> std::path::PathBuf {
    std::env::var_os("ELYSIUM_AVATAR_MODEL")
        .filter(|p| !p.is_empty())
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| avatar_dir().join("eliza.vrm"))
}

fn avatar_dir() -> std::path::PathBuf {
    crate::profile::root().join("avatar")
}

pub fn start(w: i32, h: i32) {
    if STARTED.load(Ordering::Relaxed) || STARTED.swap(true, Ordering::SeqCst) {
        return;
    }
    let _ = std::thread::Builder::new()
        .name("ely-avatar".into())
        .spawn(move || {
            if let Err(e) = supervise(w, h) {
                eprintln!("аватар: {e}");
                *ERROR.lock().unwrap() = e;
            }
        });
}

fn supervise(w: i32, h: i32) -> Result<(), String> {
    use std::io::{Read, Write};
    use std::process::{Command, Stdio};
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    let mut child = Command::new(exe)
        .args(["--avatar-worker", &w.to_string(), &h.to_string()])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .map_err(|e| format!("рабочий процесс: {e}"))?;
    let mut stdin = child.stdin.take().ok_or("нет stdin")?;
    let mut stdout = child.stdout.take().ok_or("нет stdout")?;
    std::thread::spawn(move || {
        loop {
            let i = INPUT.lock().unwrap().clone().unwrap_or_default();
            let gesture = std::mem::take(&mut *PENDING_GESTURE.lock().unwrap());
            let line = format!(
                "{}|{}|{}|{:.3}|{:.3}|{}|{}|{}|{:.3}|{:.3}|{:.3}|{}|{}|{}\n",
                ACTIVE.load(Ordering::Relaxed) as u8,
                i.speaking as u8,
                i.thinking as u8,
                i.look.0,
                i.look.1,
                i.emotion,
                gesture,
                i.mouth.vowel.as_str(),
                i.mouth.open,
                i.mouth.small,
                i.mouth.close,
                i.playing as u8,
                i.busy as u8,
                command::packet(),
            );
            if stdin.write_all(line.as_bytes()).is_err() {
                break;
            }
            std::thread::sleep(Duration::from_millis(50));
        }
    });
    let size = (w * h * 4) as usize;
    let mut buf = vec![0u8; size];
    loop {
        if stdout.read_exact(&mut buf).is_err() {
            let _ = child.kill();
            return Err("рабочий процесс аватара завершился".into());
        }
        *FRAME.lock().unwrap() = Some(Arc::new(Frame {
            w: w as u32,
            h: h as u32,
            px: buf.clone(),
        }));
    }
}

pub fn worker_main(w: i32, h: i32) {
    use std::io::{BufRead, Write};
    use std::sync::mpsc::channel;

    // Only the render thread may shut down the process. Exiting from the
    // input thread can tear EGL down in the middle of a draw call.
    let (events, incoming) = channel();
    let eof = events.clone();
    std::thread::spawn(move || {
        for line in std::io::stdin().lock().lines() {
            let Ok(line) = line else { break };
            if let Some((active, input, gesture)) = wire::parse(&line) {
                ACTIVE.store(active, Ordering::Relaxed);
                *INPUT.lock().unwrap() = Some(input);
                if !gesture.is_empty() {
                    *PENDING_GESTURE.lock().unwrap() = gesture.to_string();
                }
            }
        }
        let _ = eof.send(WorkerEvent::Closed);
    });
    // A parent can close stdin while its output pipe is full. Keep the
    // renderer interruptible and allow only one frame in flight.
    let (frames, output) = channel::<Vec<u8>>();
    std::thread::spawn(move || {
        let mut out = std::io::stdout().lock();
        for pixels in output {
            if out.write_all(&pixels).and_then(|_| out.flush()).is_err() {
                let _ = events.send(WorkerEvent::Closed);
                break;
            }
            if events.send(WorkerEvent::Flushed).is_err() {
                break;
            }
        }
    });
    if let Err(e) = run(w, h, frames, incoming) {
        eprintln!("аватар: {e}");
        std::process::exit(1);
    }
}

enum WorkerEvent {
    Flushed,
    Closed,
}

struct Rig {
    rest_local: Vec<M4>,
    parent: Vec<Option<usize>>,
    order: Vec<usize>,
    rest_rotation: Vec<math::Q>,
    arm_out: (f32, f32),
    arms: (Option<ik::Arm>, Option<ik::Arm>),
}

fn rig(m: &vrm::Model) -> Rig {
    let n = m.nodes.len();
    let mut parent = vec![None; n];
    for (i, node) in m.nodes.iter().enumerate() {
        for &c in &node.children {
            if c < n {
                parent[c] = Some(i);
            }
        }
    }
    let mut order = Vec::with_capacity(n);
    fn walk(m: &vrm::Model, i: usize, order: &mut Vec<usize>) {
        order.push(i);
        for &c in &m.nodes[i].children {
            walk(m, c, order);
        }
    }
    for &r in &m.roots {
        walk(m, r, &mut order);
    }
    let rest_local: Vec<M4> = m.nodes.iter().map(|nd| trs(nd.t, nd.r, nd.s)).collect();
    let rest = globals(&rest_local, &parent, &order);
    let bone = |b: &str| m.bones.get(b).map(|&i| point(&rest[i], [0.; 3]));
    let side = |up: &str, low: &str| match (bone(up), bone(low)) {
        (Some(a), Some(b)) => (b[0] - a[0]).signum(),
        _ => 1.0,
    };
    let mut rest_rotation = vec![[0., 0., 0., 1.]; n];
    for &i in &order {
        rest_rotation[i] = parent[i].map_or(m.nodes[i].r, |p| qmul(rest_rotation[p], m.nodes[i].r));
    }
    let arm_out = (
        side("leftUpperArm", "leftLowerArm"),
        side("rightUpperArm", "rightLowerArm"),
    );
    let make_arm = |upper: &str, lower: &str, hand: &str, outward: f32| match (
        bone(upper),
        bone(lower),
        bone(hand),
        m.bones.get(upper),
        m.bones.get(lower),
    ) {
        (Some(u), Some(l), Some(h), Some(&ui), Some(&li)) => Some(ik::Arm::new(
            rest_rotation[ui],
            rest_rotation[li],
            u,
            l,
            h,
            outward,
        )),
        _ => None,
    };
    let arms = (
        make_arm("leftUpperArm", "leftLowerArm", "leftHand", arm_out.0),
        make_arm("rightUpperArm", "rightLowerArm", "rightHand", arm_out.1),
    );
    Rig {
        rest_local,
        parent,
        order,
        rest_rotation,
        arm_out,
        arms,
    }
}

fn globals(local: &[M4], parent: &[Option<usize>], order: &[usize]) -> Vec<M4> {
    let mut g = vec![ID; local.len()];
    for &i in order {
        g[i] = match parent[i] {
            Some(p) => mul(&g[p], &local[i]),
            None => local[i],
        };
    }
    g
}

fn pose_local(
    m: &vrm::Model,
    r: &Rig,
    t: f32,
    inp: &Input,
    look: (f32, f32),
    face: f32,
    gesture: Option<(&gestures::Clip, f32, f32)>,
) -> Vec<M4> {
    let mut local = r.rest_local.clone();
    let arm_bone = |name: &str| {
        matches!(
            name,
            "leftUpperArm" | "rightUpperArm" | "leftLowerArm" | "rightLowerArm"
        )
    };
    let mut rot = |name: &str, q: [f32; 4]| {
        if let Some(&i) = m.bones.get(name) {
            let nd = &m.nodes[i];
            let mut rotation = if arm_bone(name) {
                let arm = if name.starts_with("left") {
                    r.arms.0.as_ref()
                } else {
                    r.arms.1.as_ref()
                };
                arm.map(|arm| {
                    let (upper, lower) = arm.solve();
                    if name.ends_with("UpperArm") {
                        upper
                    } else {
                        lower
                    }
                })
                .unwrap_or(q)
            } else {
                q
            };
            let track_name = match name {
                "leftThumbProximal" => "leftThumbMetacarpal",
                "rightThumbProximal" => "rightThumbMetacarpal",
                "leftThumbIntermediate" => "leftThumbProximal",
                "rightThumbIntermediate" => "rightThumbProximal",
                _ => name,
            };
            if let Some((clip, time, weight)) = gesture
                && !(clip.is_ambient() && arm_bone(name))
                && let Some(mut target) = clip.sample(track_name, time)
            {
                target[0] *= face;
                target[2] *= face;
                let rest = r.rest_rotation[i];
                let inverse = [-rest[0], -rest[1], -rest[2], rest[3]];
                let delta = qmul(qmul(inverse, target), rest);
                rotation = gestures::blend(rotation, delta, weight * clip.portrait_factor(name));
            }
            local[i] = trs(nd.t, qmul(nd.r, rotation), nd.s);
        }
    };
    let breath = (t * 1.6).sin();
    let (lo, ro) = r.arm_out;
    rot("leftUpperArm", euler(0.0, 0.0, -lo * 1.22 + breath * 0.01));
    rot("rightUpperArm", euler(0.0, 0.0, -ro * 1.22 - breath * 0.01));
    rot("leftLowerArm", euler(0.0, -lo * 0.25, 0.0));
    rot("rightLowerArm", euler(0.0, -ro * 0.25, 0.0));
    rot("leftShoulder", euler(0.0, 0.0, -lo * 0.05));
    rot("rightShoulder", euler(0.0, 0.0, -ro * 0.05));
    let now = command::now();
    let pose = &inp.body.layers.pose;
    let amount = pose.weight(now);
    let (pitch, roll) = match pose.name.as_str() {
        "lean" => (0.13, 0.),
        "listen" => (0.055, 0.09),
        "relax" => (0.04, -0.08),
        "proud" => (-0.08, 0.),
        _ => (0., 0.),
    };
    let beat = inp.body.beat(now).map_or(0., |b| (-6. * b.fract()).exp());
    rot(
        "chest",
        euler(
            breath * 0.012 + pitch * amount + beat * 0.037,
            0.,
            roll * amount,
        ),
    );
    rot(
        "spine",
        euler(0.0, (t * 0.35).sin() * 0.02, (t * 0.27).sin() * 0.015),
    );
    let (lx, ly) = look;
    let sway = 0.018 * (t * 0.68).sin() + 0.009 * (t * 0.31).cos();
    rot("hips", euler(0., sway * 0.4, sway));
    let tilt = if inp.thinking { 0.12 } else { 0.0 } + 0.05 * beat - roll * amount * 0.3;
    rot("neck", euler(ly * 0.1 * face, lx * 0.18, 0.0));
    rot(
        "head",
        euler(
            ly * 0.16 * face + (t * 0.5).sin() * 0.02,
            lx * 0.3 + (t * 0.3).sin() * 0.04,
            tilt + (t * 0.4).sin() * 0.02 - lx * 0.04 * face,
        ),
    );
    for bone in ["upperChest", "leftHand", "rightHand"] {
        rot(bone, [0., 0., 0., 1.]);
    }
    for name in m.bones.keys() {
        if ["Thumb", "Index", "Middle", "Ring", "Little"]
            .iter()
            .any(|finger| name.contains(finger))
        {
            let outward = if name.starts_with("left") { lo } else { ro };
            rot(name, euler(0.0, 0.0, -outward * 0.13));
        }
    }
    rot("leftEye", euler(ly * 0.12 * face, lx * 0.22, 0.0));
    rot("rightEye", euler(ly * 0.12 * face, lx * 0.22, 0.0));
    local
}

#[cfg(test)]
fn pose(
    m: &vrm::Model,
    r: &Rig,
    t: f32,
    inp: &Input,
    look: (f32, f32),
    face: f32,
    gesture: Option<(&gestures::Clip, f32, f32)>,
) -> Vec<M4> {
    let local = pose_local(m, r, t, inp, look, face, gesture);
    globals(&local, &r.parent, &r.order)
}

fn expressions(t: f32, inp: &Input, blink: f32) -> Vec<(&'static str, f32)> {
    let mut out = vec![("blink", blink)];
    if inp.speaking {
        if inp.mouth.vowel != viseme::Vowel::None {
            out.push((inp.mouth.vowel.as_str(), inp.mouth.open));
        }
        if inp.mouth.small > 0.001 {
            out.push(("v_small", inp.mouth.small));
        }
        if inp.mouth.close > 0.001 {
            out.push(("v_close", inp.mouth.close));
        }
        if inp.mouth == viseme::Frame::default() {
            let open = 0.18 + 0.5 * ((t * 11.0).sin() * (t * 3.7).sin()).abs();
            out.push(("a", open));
            out.push(("o", 0.15 * (t * 7.0).sin().abs()));
        }
    }
    let e = &inp.body.layers.expression;
    let explicit = e.weight(command::now());
    if explicit > 0. {
        let key = match e.name.as_str() {
            "delight" => "delight",
            "excited" => "excited",
            "shy" => "shy",
            "tired" => "tired",
            "inspired" => "inspired",
            "smirk" => "smirk",
            "thoughtful" => "thoughtful",
            "focus" => "focus",
            "angry" => "angry",
            "sorrow" => "sorrow",
            "surprised" => "surprised",
            _ => "",
        };
        if !key.is_empty() {
            out.push((
                key,
                explicit * (1. - blink * 0.7) * if inp.speaking { 0.38 } else { 1. },
            ));
        }
    }
    let (name, w) = match inp.emotion.as_str() {
        "happy" | "joy" => ("joy", 0.7),
        "playful" => ("fun", 0.6),
        "relaxed" | "calm" => ("fun", 0.3),
        "sad" => ("sorrow", 0.6),
        "angry" => ("angry", 0.6),
        "surprised" | "surprise" => ("surprised", 0.7),
        _ => ("", 0.0),
    };
    if !name.is_empty() {
        out.push((name, w * (1. - explicit)));
    }
    out
}

fn run(
    w: i32,
    h: i32,
    frames: std::sync::mpsc::Sender<Vec<u8>>,
    events: std::sync::mpsc::Receiver<WorkerEvent>,
) -> Result<(), String> {
    let t0 = Instant::now();
    let model = vrm::load(&model_path())?;
    let _ = t0;
    let mut gpu = gl::Gpu::new(w, h)?;
    gpu.upload(&model)?;
    let rig = rig(&model);
    let mut secondary = spring::State::new(&model, &rig);
    let mut gestures = gestures::Player::load(&avatar_dir().join("eliza-moves.js"));
    let born = Instant::now();
    let mut blink_at = 2.0f32;
    let mut blink_t = -1.0f32;
    let mut last = 0.0f32;
    let mut look = (0.0f32, 0.0f32);
    let face = {
        let g0 = globals(&rig.rest_local, &rig.parent, &rig.order);
        let head = model
            .bones
            .get("head")
            .map(|&i| point(&g0[i], [0.; 3]))
            .unwrap_or([0., 1.4, 0.]);
        let left = model
            .bones
            .get("leftUpperArm")
            .map(|&i| point(&g0[i], [0.; 3]))
            .unwrap_or([0.2, 1.3, 0.]);
        if left[0] < head[0] { -1.0f32 } else { 1.0 }
    };
    let mesh_nodes: Vec<(usize, usize, Option<usize>)> = model
        .nodes
        .iter()
        .enumerate()
        .filter_map(|(i, n)| n.mesh.map(|m| (i, m, n.skin)))
        .collect();
    loop {
        if let Ok(WorkerEvent::Closed) = events.try_recv() {
            return Ok(());
        }
        if !ACTIVE.load(Ordering::Relaxed) {
            std::thread::sleep(Duration::from_millis(100));
            last = born.elapsed().as_secs_f32();
            continue;
        }
        let frame_start = Instant::now();
        let t = born.elapsed().as_secs_f32();
        let dt = (t - last).max(0.0);
        last = t;
        let inp = INPUT.lock().unwrap().clone().unwrap_or_default();
        if blink_t < 0.0 && t > blink_at {
            blink_t = 0.0;
        }
        let mut blink = 0.0;
        if blink_t >= 0.0 {
            blink_t += dt;
            blink = (1.0 - (blink_t / 0.07 - 1.0).abs()).max(0.0);
            if blink_t > 0.14 {
                blink_t = -1.0;
                blink_at = t + 1.8 + ((t * 7.31).sin() * 0.5 + 0.5) * 4.0;
            }
        }
        let k = 1.0 - (-dt * 7.0).exp();
        let now = command::now();
        let target = inp.body.gaze(now, inp.look);
        look.0 += (target.0 - look.0) * k;
        look.1 += (target.1 - look.1) * k;
        let motion = if inp.speaking {
            gestures::Mode::Speaking
        } else if inp.playing {
            gestures::Mode::Playing
        } else if inp.thinking {
            gestures::Mode::Thinking
        } else if inp.busy {
            gestures::Mode::Working
        } else {
            gestures::Mode::Idle
        };
        if motion == gestures::Mode::Idle {
            let requested = std::mem::take(&mut *PENDING_GESTURE.lock().unwrap());
            if !requested.is_empty() {
                gestures.trigger(&requested);
            }
        }
        let gesture = if gestures.directed(&inp.body, now).is_some() {
            gestures.directed(&inp.body, now)
        } else {
            gestures.tick(dt, motion)
        };
        let mut local = pose_local(&model, &rig, t, &inp, look, face, gesture);
        secondary.apply(&model, &rig, &mut local, dt);
        let g = globals(&local, &rig.parent, &rig.order);
        let mut morph: std::collections::HashMap<(usize, usize), f32> = Default::default();
        for (name, wgt) in expressions(t, &inp, blink) {
            if name == "v_small"
                && inp.mouth.vowel == viseme::Vowel::Sz
                && model.shapes.contains_key("v_sz")
            {
                continue;
            }
            let name = if model.shapes.contains_key(name) {
                name
            } else {
                match name {
                    "v_fv" => "v_close",
                    "v_l" => "e",
                    "delight" | "excited" => "joy",
                    "shy" | "smirk" | "inspired" => "fun",
                    "tired" | "thoughtful" => "sorrow",
                    "focus" => "angry",
                    _ => name,
                }
            };
            for &(mesh, idx, bw) in model.shapes.get(name).map(|v| v.as_slice()).unwrap_or(&[]) {
                *morph.entry((mesh, idx)).or_default() += wgt * bw;
            }
        }
        let mut verts: Vec<Vec<f32>> = Vec::with_capacity(gpu.prims().len());
        for gp in gpu.prims() {
            let p = &model.meshes[gp.mesh][gp.prim];
            let node = mesh_nodes.iter().find(|x| x.1 == gp.mesh);
            let joints: Option<Vec<M4>> = node.and_then(|n| n.2).map(|s| {
                let sk = &model.skins[s];
                sk.joints
                    .iter()
                    .zip(sk.ibm.iter())
                    .map(|(&j, ibm)| mul(&g[j], ibm))
                    .collect()
            });
            let node_m = node.map(|n| g[n.0]).unwrap_or(ID);
            let active: Vec<(usize, f32)> = (0..p.targets.len())
                .filter_map(|k| {
                    morph
                        .get(&(gp.mesh, k))
                        .copied()
                        .filter(|w| *w > 0.001)
                        .map(|w| (k, w.min(1.0)))
                })
                .collect();
            let mut out = Vec::with_capacity(p.pos.len() * 6);
            for i in 0..p.pos.len() {
                let mut v: V3 = p.pos[i];
                for &(k, wgt) in &active {
                    if let Some(d) = p.targets[k].get(i) {
                        v = [v[0] + d[0] * wgt, v[1] + d[1] * wgt, v[2] + d[2] * wgt];
                    }
                }
                let (pw, nw) = match &joints {
                    Some(js) => {
                        let mut acc = [0f32; 16];
                        let jw = p.weights[i];
                        for k in 0..4 {
                            if jw[k] > 0.0
                                && let Some(jm) = js.get(p.joints[i][k] as usize)
                            {
                                for e in 0..16 {
                                    acc[e] += jm[e] * jw[k];
                                }
                            }
                        }
                        (point(&acc, v), dir(&acc, p.nrm[i]))
                    }
                    None => (point(&node_m, v), dir(&node_m, p.nrm[i])),
                };
                out.extend_from_slice(&pw);
                out.extend_from_slice(&nw);
            }
            verts.push(out);
        }
        let head = model
            .bones
            .get("head")
            .map(|&i| point(&g[i], [0.; 3]))
            .unwrap_or([0., 1.4, 0.]);
        let left = model
            .bones
            .get("leftUpperArm")
            .map(|&i| point(&g[i], [0.; 3]))
            .unwrap_or([0.2, 1.3, 0.]);
        let zsign = if left[0] < head[0] { -1.0 } else { 1.0 };
        let target = [head[0], head[1] + 0.05, head[2]];
        let eye = [head[0], head[1] + 0.08, head[2] + zsign * 1.7];
        let vp = mul(
            &perspective(18f32.to_radians(), w as f32 / h as f32, 0.1, 20.0),
            &look_at(eye, target, [0., 1., 0.]),
        );
        let fwd = [0.0, -0.03, -zsign];
        let right = [zsign, 0.0, 0.0];
        let up = [0.0, 1.0, -0.03 * zsign];
        let light = [
            -0.45 * right[0] - 0.7 * fwd[0],
            0.55,
            -0.45 * right[2] - 0.7 * fwd[2],
        ];
        gpu.accent = inp.body.accent(now);
        let px = gpu.draw(&model, &verts, &vp, [0.0, 0.0, zsign], light, (right, up));
        if frames.send(px).is_err() || !matches!(events.recv(), Ok(WorkerEvent::Flushed)) {
            return Ok(());
        }
        let spent = frame_start.elapsed();
        if spent < Duration::from_millis(33) {
            std::thread::sleep(Duration::from_millis(33) - spent);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    #[ignore = "GUI renders one frame of a real model to the AVATAR_OUT PNG"]
    fn avatar_frame() {
        use std::io::{Read, Write};
        use std::process::{Command, Stdio};

        let profile = std::path::Path::new(env!("OUT_DIR"))
            .ancestors()
            .nth(3)
            .unwrap();
        let bundled = if profile.file_name().is_some_and(|name| name == "debug") {
            profile.parent().unwrap().join("release/elysium-desktop")
        } else {
            profile.join("elysium-desktop")
        };
        let exe = std::env::var_os("ELYSIUM_AVATAR_WORKER")
            .map(std::path::PathBuf::from)
            .unwrap_or(bundled);
        assert!(
            exe.is_file(),
            "сначала cargo build --release: {}",
            exe.display()
        );
        let mut child = Command::new(exe)
            .args(["--avatar-worker", "300", "360"])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .expect("avatar worker");
        let mut input = child.stdin.take().unwrap();
        let mut output = child.stdout.take().unwrap();
        let look = std::env::var("AVATAR_LOOK")
            .ok()
            .and_then(|v| {
                let p: Vec<f32> = v.split(',').filter_map(|x| x.parse().ok()).collect();
                (p.len() == 2).then(|| (p[0], p[1]))
            })
            .unwrap_or((0.0, 0.0));
        writeln!(input, "1|0|0|{:.3}|{:.3}||", look.0, look.1).unwrap();
        input.flush().unwrap();
        let (tx, rx) = std::sync::mpsc::channel();
        std::thread::spawn(move || {
            loop {
                let mut px = vec![0u8; 300 * 360 * 4];
                if output.read_exact(&mut px).is_err() || tx.send(px).is_err() {
                    break;
                }
            }
        });
        let started = std::time::Instant::now();
        let mut captured = None;
        while captured.is_none()
            || look != (0.0, 0.0) && started.elapsed() < std::time::Duration::from_millis(2500)
        {
            match rx.recv_timeout(std::time::Duration::from_secs(20)) {
                Ok(px) => captured = Some(px),
                Err(_) => break,
            }
        }
        drop(input);
        let _ = child.kill();
        let _ = child.wait();
        let px = captured.expect("worker не отдал кадр");
        let img = image::RgbaImage::from_raw(300, 360, px).unwrap();
        img.save(std::env::var("AVATAR_OUT").unwrap_or_else(|_| "/tmp/avatar_frame.png".into()))
            .unwrap();
        eprintln!("кадр сохранён");
    }

    #[test]
    fn speech_timeline_drives_consonant_shapes() {
        let input = Input {
            speaking: true,
            mouth: viseme::compile("м", 1.0).sample(0.5),
            ..Input::default()
        };
        let got = expressions(0.0, &input, 0.0);
        assert!(
            got.iter()
                .any(|(name, weight)| *name == "v_close" && *weight > 0.5)
        );
        assert!(!got.iter().any(|(name, _)| *name == "a"));
    }
}
