
use super::*;

pub(super) fn fx_wins_model(
    p: &Value,
    wins: &[(usize, usize)],
    reference: Option<&([f32; crate::daw::reference::BANDS], String)>,
) -> Vec<crate::DFxWin> {
    wins.iter()
        .filter_map(|&(ins, slot)| {
            let f = &pj::insert(p, ins)["fx"][slot];
            let kind = model::fx_kind(&txt(&f["type"]))?;
            if kind == model::FxKind::Vst3 {
                return None;
            }
            let params = fx_params(kind)
                .iter()
                .enumerate()
                .map(|(j, sp)| {
                    let v = f["p"][sp.key].as_f64().unwrap_or(sp.def as f64);
                    param(
                        format!("fx:{ins}:{slot}:p:{j}"),
                        sp.label,
                        v,
                        [sp.min, sp.max, sp.def],
                        sp.unit,
                        sp.log,
                    )
                })
                .collect::<Vec<_>>();
            let name = model::fx_name(kind).1.to_string();
            let mut nodes = Vec::new();
            let mut ghosts = Vec::new();
            let (mut curve3, mut curve4) = (String::new(), String::new());
            let mut curve5 = String::new();
            let (graph, curve2) = if kind == model::FxKind::Scope {
                let sp = model::FxDef::from_json(f)
                    .map(|d| d.p)
                    .unwrap_or([0.0; model::NP]);
                let (spec, wave, peaks) = scope_view(
                    &crate::daw::engine::scope_samples(ins, slot),
                    &sp,
                    (ins, slot),
                );
                if sp[0] >= 0.5 {
                    (curve3, curve4, _) = scope_view(
                        &crate::daw::engine::scope_samples(
                            ins,
                            slot + crate::daw::engine::COMPARE_SLOT,
                        ),
                        &sp,
                        (ins, slot + 1000),
                    );
                }
                curve5 = peaks;
                let view = sp[5].round() as i32;
                let (spec, wave) = match view {
                    1 => (spec, String::new()),
                    2 => (String::new(), wave),
                    _ => (spec, wave),
                };
                (("scope".to_string(), spec), wave)
            } else if kind == model::FxKind::Clipper {
                let ceiling = model::FxDef::from_json(f).map_or(-1.0, |d| d.p[0]);
                let (out, inp) = crate::daw::clipper::paths(
                    &crate::daw::engine::scope_samples(ins, slot),
                    ceiling,
                );
                (("clip".to_string(), out), inp)
            } else if kind == model::FxKind::Eq {
                if ins == 0
                    && let Some((d, _)) = reference
                {
                    curve3 = crate::daw::reference::delta_path(d);
                }
                let vals = model::FxDef::from_json(f)
                    .map(|d| d.p)
                    .unwrap_or_else(crate::daw::eq::defaults);
                nodes = crate::daw::eq::nodes(&vals)
                    .into_iter()
                    .map(|(x, y)| crate::DPt { x, y })
                    .collect();
                let dyn_now = crate::daw::engine::eq_dyn(ins, slot);
                for (b, gk) in [
                    crate::daw::eq::k::P1_G,
                    crate::daw::eq::k::MID,
                    crate::daw::eq::k::P3_G,
                ]
                .into_iter()
                .enumerate()
                {
                    if dyn_now[b].abs() >= 0.1 {
                        let x = nodes[2 + b].x;
                        ghosts.push(crate::DPt {
                            x,
                            y: crate::daw::eq::y_of(vals[gk] + dyn_now[b]),
                        });
                    }
                }
                let (spec, _) = scope_paths(&crate::daw::engine::scope_samples(ins, slot));
                (
                    (
                        "eq".to_string(),
                        crate::daw::eq::curve_path(&vals, 48_000.0),
                    ),
                    spec,
                )
            } else {
                (fx_graph(p, ins, slot), String::new())
            };
            Some(crate::DFxWin {
                ins: ins as i32,
                slot: slot as i32,
                name: s(name.clone()),
                title: s(format!(
                    "{name} · вставка {} · слот {}",
                    if ins == 0 {
                        "M".into()
                    } else {
                        ins.to_string()
                    },
                    slot + 1
                )),
                params: vm(params),
                curve: s(graph.1),
                curve2: s(curve2),
                graph: s(graph.0),
                mix: f["mix"].as_f64().unwrap_or(1.0) as f32,
                on: f["on"].as_bool() != Some(false),
                branches: vm(if kind == model::FxKind::Patcher {
                    patch_branches(f, ins, slot)
                } else {
                    Vec::new()
                }),
                nodes: vm(nodes),
                curve3: s(curve3),
                ghosts: vm(ghosts),
                curve4: s(curve4),
                curve5: s(curve5),
                gr: if matches!(kind, model::FxKind::Comp | model::FxKind::Clipper) {
                    crate::daw::engine::take_gr(ins, slot)
                } else {
                    -1.0
                },
                note: s(if kind == model::FxKind::Tune {
                    heard_note(crate::daw::engine::tune_heard(ins, slot))
                } else {
                    String::new()
                }),
            })
        })
        .collect()
}

pub(super) fn fx_graph(p: &Value, ins: usize, slot: usize) -> (String, String) {
    use model::FxKind as K;
    let Some(mut def) = model::FxDef::from_json(&pj::insert(p, ins)["fx"][slot]) else {
        return Default::default();
    };
    if def.kind == K::Gross {
        use std::fmt::Write as _;
        let preset = def.p[0].round().max(0.0) as usize;
        let mut d = String::new();
        for i in 0..=256 {
            let b = i as f64 / 256.0 * 8.0;
            let y = match crate::daw::fx::gross_gain(preset, b) {
                Some(g) => 96.0 - (1.0 - def.p[1] as f64 * (1.0 - g as f64)) * 92.0,
                None => 96.0 - crate::daw::fx::gross_source(preset, b) / 8.0 * 92.0,
            };
            let _ = write!(
                d,
                "{}{:.1} {:.1} ",
                if i == 0 { "M" } else { "L" },
                i as f64 / 256.0 * 300.0,
                y
            );
        }
        return ("beat".into(), d);
    }
    if def.kind == K::Pump {
        use std::fmt::Write as _;
        let mut d = String::new();
        for i in 0..=256 {
            let ph = (i as f32 / 128.0).fract();
            let y = 96.0 - crate::daw::ducker::gain_at(&def.p, ph) as f64 * 92.0;
            let _ = write!(
                d,
                "{}{:.1} {:.1} ",
                if i == 0 { "M" } else { "L" },
                i as f64 / 256.0 * 300.0,
                y
            );
        }
        return ("beat".into(), d);
    }
    let mode = match def.kind {
        K::Eq | K::Filter | K::Forge(1) | K::Forge(11) | K::Forge(4) | K::Forge(5) | K::DeEsser => {
            "freq"
        }
        K::Reverb | K::Delay | K::Forge(2) | K::Forge(3) | K::Forge(9) => "time",
        K::Comp
        | K::Limiter
        | K::Clipper
        | K::Drive
        | K::Master
        | K::Forge(0)
        | K::Forge(10)
        | K::Gain => "level",
        _ => return Default::default(),
    };
    thread_local! {
        static CACHE: RefCell<HashMap<String, String>> = RefCell::new(HashMap::new());
    }
    let sig = format!("{:?}{:?}", def.kind, def.p);
    if let Some(c) = CACHE.with(|c| c.borrow().get(&sig).cloned()) {
        return (mode.into(), c);
    }
    def.mix = 1.0;
    def.on = true;
    let n = 48;
    let pts: Vec<(f32, f32)> = match mode {
        "freq" => {
            let freqs: Vec<f32> = (0..n)
                .map(|i| 20.0 * 1000f32.powf(i as f32 / (n - 1) as f32))
                .collect();
            crate::daw::engine::fx_response(&def, &freqs)
                .into_iter()
                .enumerate()
                .map(|(i, v)| {
                    (
                        i as f32 / (n - 1) as f32,
                        0.5 - v.clamp(-18.0, 18.0) / 36.0 * 0.92,
                    )
                })
                .collect()
        }
        "time" => crate::daw::engine::fx_impulse(&def, 2.0, 96)
            .into_iter()
            .enumerate()
            .map(|(i, v)| (i as f32 / 95.0, (-v.clamp(-60.0, 0.0) / 60.0) * 0.96 + 0.02))
            .collect(),
        _ => {
            let levels: Vec<f32> = (0..n)
                .map(|i| -60.0 + 60.0 * i as f32 / (n - 1) as f32)
                .collect();
            crate::daw::engine::fx_transfer(&def, &levels)
                .into_iter()
                .enumerate()
                .map(|(i, v)| {
                    (
                        i as f32 / (n - 1) as f32,
                        (-v.clamp(-60.0, 6.0) / 66.0) * 0.96 + 0.02,
                    )
                })
                .collect()
        }
    };
    use std::fmt::Write as _;
    let mut d = String::new();
    for (i, (x, y)) in pts.iter().enumerate() {
        let _ = write!(
            d,
            "{}{:.1} {:.1} ",
            if i == 0 { "M" } else { "L" },
            x * 300.0,
            (y * 100.0).clamp(1.0, 99.0)
        );
    }
    CACHE.with(|c| {
        let mut c = c.borrow_mut();
        if c.len() > 64 {
            c.clear();
        }
        c.insert(sig, d.clone());
    });
    (mode.into(), d)
}

pub(super) fn scope_view(x: &[f32], p: &[f32], key: (usize, usize)) -> (String, String, String) {
    use std::fmt::Write as _;
    const N: usize = 8192;
    const COLS: usize = 240;
    if x.len() < 1024 {
        return Default::default();
    }
    let (slope, speed, smooth, hold) = (
        f64::from(p[1]),
        f64::from(p[2].clamp(0.0, 0.97)),
        f64::from(p[3].clamp(0.0, 1.0)),
        p[4] >= 0.5,
    );
    let tail = &x[x.len().saturating_sub(N)..];
    let (mut re, mut im) = (vec![0.0f64; N], vec![0.0f64; N]);
    let len = tail.len();
    let mut wsum = 0.0;
    for (i, v) in tail.iter().enumerate() {
        let w = 0.5 - 0.5 * (std::f64::consts::TAU * i as f64 / len as f64).cos();
        wsum += w;
        re[i] = f64::from(*v) * w;
    }
    crate::daw::forge::fft::fft(&mut re, &mut im, false);
    let bin_hz = 48_000.0 / N as f64;
    let frac = 1.0 / (24.0 - smooth * 22.0);
    let mut frame = vec![0.0f64; COLS];
    for (c, out) in frame.iter_mut().enumerate() {
        let f = 20.0 * 1000f64.powf(c as f64 / (COLS - 1) as f64);
        let (f0, f1) = (f * 2f64.powf(-frac / 2.0), f * 2f64.powf(frac / 2.0));
        let (b0, b1) = (
            (f0 / bin_hz).floor() as usize,
            ((f1 / bin_hz).ceil() as usize).max((f0 / bin_hz).floor() as usize + 1),
        );
        let mut pow = 0.0f64;
        let mut n = 0.0f64;
        for b in b0.max(1)..=b1.min(N / 2 - 1) {
            pow += re[b] * re[b] + im[b] * im[b];
            n += 1.0;
        }
        let mag = (pow / n.max(1.0)).sqrt() / (wsum / 2.0);
        let db = 20.0 * mag.max(1e-9).log10() + slope * (f / 1000.0).log2();
        *out = db.clamp(-120.0, 12.0);
    }
    type SpectrumHistory = HashMap<(usize, usize), (Vec<f64>, Vec<f64>)>;
    thread_local! {
        static STATE: RefCell<SpectrumHistory> = RefCell::new(HashMap::new());
    }
    let (now, peaks) = STATE.with(|st| {
        let mut st = st.borrow_mut();
        let (sm, pk) = st
            .entry(key)
            .or_insert_with(|| (frame.clone(), frame.clone()));
        for c in 0..COLS {
            sm[c] = if frame[c] > sm[c] {
                frame[c] * 0.7 + sm[c] * 0.3
            } else {
                frame[c] * (1.0 - speed) + sm[c] * speed
            };
            pk[c] = if sm[c] > pk[c] { sm[c] } else { pk[c] - 0.35 };
        }
        (sm.clone(), pk.clone())
    });
    let y = |db: f64| (-db.clamp(-96.0, 0.0) / 96.0 * 96.0 + 2.0).clamp(1.0, 99.0);
    let path = |v: &[f64]| {
        let mut d = String::new();
        for (c, db) in v.iter().enumerate() {
            let _ = write!(
                d,
                "{}{:.1} {:.1} ",
                if c == 0 { "M" } else { "L" },
                c as f64 / (COLS - 1) as f64 * 300.0,
                y(*db)
            );
        }
        d
    };
    let spec = path(&now);
    let peak = if hold { path(&peaks) } else { String::new() };
    let w = &x[x.len().saturating_sub(4096)..];
    let start = (1..w.len().saturating_sub(1024))
        .find(|&i| w[i - 1] <= 0.0 && w[i] > 0.0)
        .unwrap_or(0);
    let seg = &w[start..(start + 1024).min(w.len())];
    let mut wave = String::new();
    for (i, v) in seg.iter().enumerate().step_by(2) {
        let yv = 50.0 - f64::from(v.clamp(-1.0, 1.0)) * 46.0;
        let _ = write!(
            wave,
            "{}{:.1} {yv:.1} ",
            if i == 0 { "M" } else { "L" },
            i as f64 / seg.len().max(1) as f64 * 300.0
        );
    }
    (spec, wave, peak)
}

pub(super) fn settings_model(p: &Value, x: &St) -> DSet {
    if let Some(i) = x.sample_edit
        && p["clips"].get(i).and_then(|c| c.get("path")).is_some()
    {
        let c = &p["clips"][i];
        let path = txt(&c["path"]);
        let name = c["name"].as_str().map(str::to_owned).unwrap_or_else(|| {
            std::path::Path::new(&path)
                .file_stem()
                .map(|n| n.to_string_lossy().into_owned())
                .unwrap_or_else(|| "Луп".into())
        });
        let loaded = model::sample(&path);
        let bpm = loaded
            .as_ref()
            .map(|sm| crate::daw::stretch::detect_bpm(&sm.l, sm.sr))
            .unwrap_or(0.0);
        let marks = loaded
            .as_ref()
            .map(|sm| crate::daw::stretch::detect_slices(&sm.l, sm.sr))
            .unwrap_or_default();
        let bpm_txt = if bpm > 0.0 {
            format!(" · {bpm:.0} BPM")
        } else {
            String::new()
        };
        let hd = pj::preview_wave_hd(&path);
        let loop_a = c["loop_a"].as_f64().unwrap_or(0.0).clamp(0.0, 1.0) as f32;
        let loop_b = c["loop_b"].as_f64().unwrap_or(1.0).clamp(0.0, 1.0) as f32;
        return DSet {
            open: true,
            kind: s("loop"),
            name: s(name),
            insert: c["insert"].as_i64().unwrap_or(0) as i32,
            sample: s(format!("{path}{bpm_txt}")),
            color: crate::rgb(0x8fd3ff),
            wave: boxes(hd.0),
            wave2: boxes(hd.1),
            loop_on: c["loop"].as_bool() == Some(true),
            loop_a,
            loop_b,
            marks: vm(pj::thin_marks(&marks, 0.012)),
            params: vm(vec![
                param(
                    format!("loop:{i}:pitch"),
                    "Высота",
                    c["pitch"].as_f64().unwrap_or(0.0),
                    [-24.0, 24.0, 0.0],
                    "пт",
                    false,
                ),
                param(
                    format!("loop:{i}:speed"),
                    "Время",
                    c["speed"].as_f64().unwrap_or(1.0),
                    [0.25, 4.0, 1.0],
                    "×",
                    true,
                ),
                param(
                    format!("loop:{i}:gain"),
                    "Громкость",
                    c["gain"].as_f64().unwrap_or(1.0),
                    [0.0, 2.0, 1.0],
                    "",
                    false,
                ),
                param(
                    format!("loop:{i}:fade_in"),
                    "Фейд входа",
                    c["fade_in"].as_f64().unwrap_or(0.0),
                    [0.0, clip_beats(p, c) as f32, 0.0],
                    "доли",
                    false,
                ),
                param(
                    format!("loop:{i}:fade_out"),
                    "Фейд выхода",
                    c["fade_out"].as_f64().unwrap_or(0.0),
                    [0.0, clip_beats(p, c) as f32, 0.0],
                    "доли",
                    false,
                ),
                param(
                    format!("loop:{i}:in"),
                    "Луп от",
                    loop_a as f64,
                    [0.0, 1.0, 0.0],
                    "%",
                    false,
                ),
                param(
                    format!("loop:{i}:out"),
                    "Луп до",
                    loop_b as f64,
                    [0.0, 1.0, 1.0],
                    "%",
                    false,
                ),
            ]),
            ..DSet::default()
        };
    }
    if let Some(i) = x.automation {
        let clip = &p["clips"][i];
        if let Some(target) = model::Target::parse(&txt(&clip["auto"]["target"])) {
            use std::fmt::Write;
            let beats = clip_beats(p, clip).max(0.0625);
            let offset = clip["offset"].as_f64().unwrap_or(0.0).max(0.0);
            let points = model::automation_points(clip);
            let visible: Vec<_> = points
                .iter()
                .copied()
                .filter(|(t, _)| (offset..=offset + beats).contains(t))
                .collect();
            let mut curve = String::new();
            if let Some(first) = model::automation_value(&points, offset) {
                let _ = write!(curve, "M 0 {:.3}", (1.0 - first) * 100.0);
                for &(time, value) in &visible {
                    let _ = write!(
                        curve,
                        " L {:.3} {:.3}",
                        (time - offset) / beats * 320.0,
                        (1.0 - value) * 100.0
                    );
                }
                let last = model::automation_value(&points, offset + beats).unwrap_or(first);
                let _ = write!(curve, " L 320 {:.3}", (1.0 - last) * 100.0);
            }
            return DSet {
                open: true,
                kind: s("auto"),
                name: s(target.label()),
                auto_beats: beats as f32,
                auto_curve: s(curve),
                auto_points: boxes(
                    visible
                        .into_iter()
                        .map(|(time, value)| {
                            (((time - offset) / beats) as f32, 0.0, 1.0 - value, 0.0)
                        })
                        .collect(),
                ),
                ..DSet::default()
            };
        }
    }
    let Some(i) = x
        .settings
        .filter(|i| *i < p["tracks"].as_array().map(|a| a.len()).unwrap_or(0))
    else {
        return DSet::default();
    };
    let t = &p["tracks"][i];
    let inst = txt(&t["instrument"]);
    let o = &t["sampler"];
    let mut params = Vec::new();
    let mut wave = Vec::new();
    let mut device_group = String::new();
    let mut device_id = String::new();
    let mut device_tabs = Vec::new();
    let mut device_charts = Vec::new();
    let mut osc_a = Vec::new();
    let mut osc_b = Vec::new();
    if inst == "vst" {
        let stored = model::vst_params(t);
        for pm in vst_inspect(&txt(&t["vst"]["plugin"]), &stored)
            .into_iter()
            .take(40)
        {
            let (pm, text) = pm;
            let v = stored
                .iter()
                .find(|(id, _)| *id == pm.id)
                .map(|x| x.1)
                .unwrap_or(pm.value);
            params.push(param(
                format!("vst3:{i}:{}", pm.id),
                &format!("{} · {text}", pm.title),
                v,
                [0.0, 1.0, pm.default as f32],
                "",
                false,
            ));
        }
    }
    if inst == "сэмплер" {
        let f = |k: &str, d: f64| o[k].as_f64().unwrap_or(d);
        if !o["pads"].is_array() {
            params.push(param(
                format!("smp:{i}:start"),
                "Начало",
                f("start", 0.0),
                [0.0, 1.0, 0.0],
                "%",
                false,
            ));
            params.push(param(
                format!("smp:{i}:end"),
                "Конец",
                f("end", 1.0),
                [0.0, 1.0, 1.0],
                "%",
                false,
            ));
        }
        params.push(param(
            format!("smp:{i}:a"),
            "Атака",
            f("a", 0.001),
            [0.001, 2.0, 0.001],
            "с",
            true,
        ));
        params.push(param(
            format!("smp:{i}:d"),
            "Спад",
            f("d", 0.0),
            [0.0, 4.0, 0.0],
            "с",
            false,
        ));
        params.push(param(
            format!("smp:{i}:s"),
            "Уровень",
            f("s", 1.0),
            [0.0, 1.0, 1.0],
            "%",
            false,
        ));
        params.push(param(
            format!("smp:{i}:r"),
            "Затухание",
            f("r", 0.05),
            [0.002, 4.0, 0.05],
            "с",
            true,
        ));
        if let Some(sm) = model::sample(&txt(&t["sample"])) {
            wave = pj::preview_wave(&txt(&t["sample"]), 0.0, sm.l.len() as f64 / sm.sr as f64);
        }
    } else if inst == "элизиум" {
        let id = txt(&t["ely"]["id"]);
        device_tabs = device_groups(&id);
        device_group = device_tabs
            .iter()
            .find(|g| **g == x.device_group)
            .or_else(|| device_tabs.first())
            .cloned()
            .unwrap_or_default();
        let specs = faust::specs(&id);
        let values = &t["ely"]["params"];
        let value = |key: &str| -> f32 {
            values[key].as_f64().map(|v| v as f32).unwrap_or_else(|| {
                specs
                    .iter()
                    .find(|sp| sp.key == key)
                    .map(|sp| sp.init)
                    .unwrap_or_default()
            })
        };
        let mut chart = |title: &str, detail: &str, path: String, group: &str, on: bool| {
            device_charts.push(crate::DChart {
                title: s(title),
                detail: s(detail),
                curve: s(path),
                group: s(group),
                on,
            });
        };
        if faust::is_forge(&id) && device_group.starts_with("Осц") {
            for (prefix, group) in [("a", "Осц A"), ("b", "Осц B")] {
                let get = |k: &str| value(&format!("{prefix}_{k}"));
                let label = specs
                    .iter()
                    .find(|sp| sp.key == format!("{prefix}_table"))
                    .and_then(|sp| {
                        sp.menu
                            .iter()
                            .find(|(i, _)| (*i - get("table")).abs() < 0.5)
                    })
                    .map(|(_, n)| n.split(':').next().unwrap_or(n).to_string())
                    .unwrap_or_default();
                chart(
                    group,
                    &format!("{label} · {:.0}%", get("pos") * 100.0),
                    faust::forge_curve(get("table"), get("pos"), get("warp"), get("wamt")),
                    group,
                    get("on") > 0.0,
                );
            }
        } else if faust::is_forge(&id) {
        } else if id == "sirin" && !device_group.starts_with("Огибающая") {
            for (prefix, group) in [("a", "Осц A"), ("b", "Осц B")] {
                let get = |k: &str| value(&format!("{prefix}_{k}"));
                let bank = get("bank");
                let bank_name = specs
                    .iter()
                    .find(|sp| sp.key == format!("{prefix}_bank"))
                    .and_then(|sp| sp.menu.iter().find(|(i, _)| *i == bank))
                    .map(|(_, n)| n.as_str())
                    .unwrap_or("Таблица");
                chart(
                    group,
                    bank_name,
                    faust::sirin_curve(bank, get("pos"), get("warp")),
                    group,
                    get("on") > 0.0,
                );
            }
        } else if id == "razlom" && !device_group.starts_with("Громкость") {
            let a = value("a_pos");
            let b = value("b_pos");
            let bank_label = |key: &str| {
                let picked = value(key);
                specs
                    .iter()
                    .find(|sp| sp.key == key)
                    .and_then(|sp| sp.menu.iter().find(|(i, _)| (*i - picked).abs() < 0.5))
                    .map(|(_, name)| name.as_str())
                    .unwrap_or("Таблица")
            };
            chart(
                "Осц A",
                &format!("{} · {:.0}%", bank_label("a_bank"), a * 100.0),
                faust::razlom_curve(value("a_bank"), a, value("a_warp")),
                "Осц A",
                true,
            );
            chart(
                "Осц B",
                &format!("{} · {:+.1} пт", bank_label("b_bank"), value("b_semi")),
                faust::razlom_curve(value("b_bank"), b, value("b_warp")),
                "Осц B",
                value("b_lvl") + value("a_pm") + value("a_ring") > 0.0,
            );
        } else if id == "pixel" && device_group == "Импульсы" {
            for (i, key) in ["p1", "p2"].into_iter().enumerate() {
                let duty = [0.125, 0.25, 0.5, 0.75][value(key).round().clamp(0.0, 3.0) as usize];
                let x = duty * 320.0;
                chart(
                    if i == 0 {
                        "Импульс A"
                    } else {
                        "Импульс B"
                    },
                    &format!("{:.1}% · PWM ±{:.0}%", duty * 100.0, value("pwm") * 100.0),
                    format!("M 0 20 H {x:.1} V 80 H 320"),
                    "Импульсы",
                    i == 0 || value("p2_lvl") > 0.0,
                );
            }
        } else if id == "nyx" && matches!(device_group.as_str(), "Пара A" | "Пара B" | "Алгоритм")
        {
            for (key, group) in [("a", "Пара A"), ("b", "Пара B")] {
                use std::fmt::Write as _;
                let carrier = value(&format!("{key}_car"));
                let modulator = value(&format!("{key}_mod"));
                let index = value(&format!("{key}_idx"));
                let mut curve = String::new();
                for i in 0..=160 {
                    let phase = i as f32 * std::f32::consts::TAU / 160.0;
                    let y =
                        50.0 - 35.0 * (carrier * phase + index * (modulator * phase).sin()).sin();
                    let _ = write!(
                        curve,
                        "{} {} {y:.1} ",
                        if i == 0 { "M" } else { "L" },
                        i * 2
                    );
                }
                chart(
                    group,
                    &format!("несущая {carrier:.2} × модулятор {modulator:.2}"),
                    curve,
                    group,
                    value(&format!("{key}_mix")) > 0.0,
                );
            }
        } else if id != "udar" && !specs.is_empty() {
            let (group, prefix) = match (id.as_str(), device_group.as_str()) {
                ("sirin", "Огибающая 2 (модуляция)") => {
                    (device_group.as_str(), "e2")
                }
                ("sirin", _) => ("Огибающая 1 (громкость)", "e1"),
                ("sylph", "Мод. огибающая 1") => (device_group.as_str(), "m1"),
                ("sylph", "Мод. огибающая 2") => (device_group.as_str(), "m2"),
                ("sylph", _) => ("Громкость", "a"),
                _ => ("Громкость", "env"),
            };
            let get = |k: &str| value(&format!("{prefix}_{k}"));
            chart(
                group,
                "ADSR",
                envelope_curve(get("a"), get("d"), get("s"), get("r")),
                group,
                true,
            );
        }
        let dual = id == "razlom" && (device_group == "Осц A" || device_group == "Осц B");
        for sp in specs.iter().chain(faust::effect_specs()).filter(|sp| {
            !sp.hidden
                && if dual {
                    sp.group == "Осц A" || sp.group == "Осц B"
                } else {
                    sp.group == device_group
                }
        }) {
            let v = t["ely"]["params"][&sp.key]
                .as_f64()
                .unwrap_or(sp.init as f64);
            let unit = if sp.unit.is_empty() && sp.min == 0.0 && sp.max == 1.0 && sp.step < 1.0 {
                "%"
            } else {
                &sp.unit
            };
            let mut p = param(
                format!("ely:{i}:{}", sp.key),
                &sp.name,
                v,
                [sp.min, sp.max, sp.init],
                unit,
                sp.log,
            );
            p.automatable = sp.automatable();
            if !sp.menu.is_empty() {
                p.choice = s(sp
                    .menu
                    .iter()
                    .find(|(value, _)| (*value - v as f32).abs() < 0.001)
                    .map(|(_, name)| name.as_str())
                    .unwrap_or("Выбрать"));
            }
            if dual {
                if sp.group == "Осц A" {
                    osc_a.push(p);
                } else {
                    osc_b.push(p);
                }
            } else {
                params.push(p);
            }
        }
        device_id = id;
    } else if inst == "синт" {
        let pt = &t["patch"];
        let g = |a: &str, b: &str, d: f64| pt[a][b].as_f64().unwrap_or(d);
        let k = |a: &str, b: &str| format!("syn:{i}:{a}.{b}");
        params.push(param(
            k("osc1", "pos"),
            "Осц.1 позиция",
            g("osc1", "pos", 0.66),
            [0.0, 1.0, 0.66],
            "%",
            false,
        ));
        params.push(param(
            k("osc1", "unison"),
            "Осц.1 унисон",
            g("osc1", "unison", 1.0),
            [1.0, 8.0, 1.0],
            "",
            false,
        ));
        params.push(param(
            k("osc1", "detune"),
            "Осц.1 расстройка",
            g("osc1", "detune", 0.15),
            [0.0, 1.0, 0.15],
            "%",
            false,
        ));
        params.push(param(
            k("osc2", "level"),
            "Осц.2 громкость",
            if pt["osc2"]["on"].as_bool() == Some(true) {
                g("osc2", "level", 0.5)
            } else {
                0.0
            },
            [0.0, 1.0, 0.0],
            "%",
            false,
        ));
        params.push(param(
            k("osc2", "semi"),
            "Осц.2 полутоны",
            g("osc2", "semi", 0.0),
            [-12.0, 12.0, 0.0],
            "пт",
            false,
        ));
        params.push(param(
            k("sub", "level"),
            "Суб",
            if pt["sub"]["on"].as_bool() == Some(true) {
                g("sub", "level", 0.5)
            } else {
                0.0
            },
            [0.0, 1.0, 0.0],
            "%",
            false,
        ));
        params.push(param(
            k("noise", "level"),
            "Шум",
            g("noise", "level", 0.0),
            [0.0, 1.0, 0.0],
            "%",
            false,
        ));
        params.push(param(
            k("filter", "cutoff"),
            "Срез",
            g("filter", "cutoff", 8000.0),
            [20.0, 20000.0, 8000.0],
            "Гц",
            true,
        ));
        params.push(param(
            k("filter", "res"),
            "Резонанс",
            g("filter", "res", 0.15),
            [0.0, 0.95, 0.15],
            "%",
            false,
        ));
        params.push(param(
            k("filter", "env"),
            "Огибающая фильтра",
            g("filter", "env", 0.0),
            [-1.0, 1.0, 0.0],
            "",
            false,
        ));
        params.push(param(
            k("fenv", "d"),
            "Спад фильтра",
            g("fenv", "d", 0.3),
            [0.001, 4.0, 0.3],
            "с",
            true,
        ));
        params.push(param(
            k("amp", "a"),
            "Атака",
            g("amp", "a", 0.005),
            [0.001, 4.0, 0.005],
            "с",
            true,
        ));
        params.push(param(
            k("amp", "d"),
            "Спад",
            g("amp", "d", 0.2),
            [0.001, 4.0, 0.2],
            "с",
            true,
        ));
        params.push(param(
            k("amp", "s"),
            "Уровень",
            g("amp", "s", 0.8),
            [0.0, 1.0, 0.8],
            "%",
            false,
        ));
        params.push(param(
            k("amp", "r"),
            "Затухание",
            g("amp", "r", 0.25),
            [0.001, 6.0, 0.25],
            "с",
            true,
        ));
        params.push(param(
            format!("syn:{i}:volume"),
            "Громкость",
            pt["volume"].as_f64().unwrap_or(0.8),
            [0.0, 1.0, 0.8],
            "%",
            false,
        ));
    }
    let forge_m = if inst == "элизиум" && faust::is_forge(&txt(&t["ely"]["id"])) {
        forge_win::model(i, t, x, &txt(&t["ely"]["id"]))
    } else {
        DForge::default()
    };
    let ftype = match txt(&t["patch"]["filter"]["type"]).as_str() {
        "hp" => "ВЧ",
        "bp" => "полоса",
        "notch" => "режекция",
        _ => "НЧ",
    };
    let table1 = txt(&t["patch"]["osc1"]["table"]);
    let table2 = txt(&t["patch"]["osc2"]["table"]);
    DSet {
        open: true,
        idx: i as i32,
        name: s(txt(&t["name"])),
        inst: s(match inst.as_str() {
            "элизиум" => faust::title(&txt(&t["ely"]["id"])).into(),
            "vst" => txt(&t["vst"]["plugin"]),
            _ => inst.clone(),
        }),
        kind: s(match inst.as_str() {
            "сэмплер" => "smp",
            "синт" => "syn",
            "элизиум" => "ely",
            "vst" => "vst",
            _ => "gm",
        }),
        preset: s(t["ely"]["preset"]
            .as_str()
            .filter(|n| !n.is_empty())
            .unwrap_or(
                if t["ely"]["params"]
                    .as_object()
                    .is_some_and(|p| !p.is_empty())
                    && t["ely"]["params"] != faust::initial_patch(&txt(&t["ely"]["id"]))
                {
                    "Изменённый патч"
                } else {
                    "Начальный патч"
                },
            )),
        device_group: s(device_group),
        device_id: s(device_id),
        device_tabs: vm(device_tabs.into_iter().map(s).collect()),
        device_charts: vm(device_charts),
        forge: forge_m,
        osc_a: vm(osc_a),
        osc_b: vm(osc_b),
        auto_beats: 0.0,
        auto_curve: s(""),
        auto_points: boxes(Vec::new()),
        insert: t["insert"].as_i64().unwrap_or(0) as i32,
        cut: t["cut"].as_i64().unwrap_or(0) as i32,
        cut_by: t["cut_by"].as_i64().unwrap_or(0) as i32,
        group: s(txt(&t["group"])),
        sample: s(txt(&t["sample"])),
        root: s(note_name(t["root"].as_i64().unwrap_or(60))),
        reverse: o["reverse"].as_bool() == Some(true),
        normalize: o["normalize"].as_bool() == Some(true),
        fixed: o["fixed"].as_bool() == Some(true),
        table1: s(if table1.is_empty() {
            "basic".into()
        } else {
            table1
        }),
        table2: s(if table2.is_empty() {
            "basic".into()
        } else {
            table2
        }),
        ftype: s(ftype),
        wave: boxes(wave),
        wave2: Default::default(),
        params: vm(params),
        color: color_of(t, i),
        loop_on: false,
        loop_a: 0.0,
        loop_b: 1.0,
        marks: vm(Vec::new()),
        pads: vm(o["pads"]
            .as_array()
            .into_iter()
            .flatten()
            .map(|pd| DPad {
                name: s(txt(&pd["name"])),
                has: !txt(&pd["file"]).is_empty(),
                choke: pd["choke"].as_i64().unwrap_or(0) as i32,
            })
            .collect()),
    }
}

pub(super) fn roll_model(p: &Value, x: &St) -> (Vec<DNote>, i32, i32) {
    let Some(pt) = pattern(p, x.pat) else {
        return (Vec::new(), 48, 84);
    };
    let tracks = p["tracks"].as_array().cloned().unwrap_or_default();
    let mut out = Vec::new();
    let (mut lo, mut hi) = (127i64, 0i64);
    for (i, n) in pt["notes"].as_array().into_iter().flatten().enumerate() {
        let ch = n["track"].as_u64().unwrap_or(0) as usize;
        let pitch = n["pitch"].as_i64().unwrap_or(60);
        let ghost = ch != x.chan;
        if !ghost {
            lo = lo.min(pitch);
            hi = hi.max(pitch);
        }
        out.push(DNote {
            idx: i as i32,
            start: n["start"].as_f64().unwrap_or(0.0) as f32,
            dur: n["dur"].as_f64().unwrap_or(0.25) as f32,
            pitch: pitch as i32,
            vel: (n["vel"].as_f64().unwrap_or(100.0) / 127.0) as f32,
            lane: pj::lane_value(n, x.roll_lane),
            selected: !ghost && x.sel_notes.contains(&i),
            ghost,
            muted: n["mute"].as_bool() == Some(true),
            color: tracks
                .get(ch)
                .map(|t| color_of(t, ch))
                .unwrap_or(crate::rgb(0xc9a7ff)),
        });
    }
    out.sort_by_key(|n| !n.ghost);
    if lo > hi {
        (lo, hi) = (48, 72);
    }
    (out, (lo - 12).max(0) as i32, (hi + 12).min(127) as i32)
}

pub fn show(app: &AppWindow) {
    let p = piece();
    if p.is_null() {
        return;
    }
    let bpb = bar_of(&p);
    show_range(app);
    st(|x| {
        if pattern(&p, x.pat).is_none() {
            x.pat = p["patterns"][0]["id"].as_i64().unwrap_or(1);
        }
        let n = p["tracks"].as_array().map(|a| a.len()).unwrap_or(0);
        x.chan = x.chan.min(n.saturating_sub(1));
        x.solo_ch.resize(n, false);
        x.solo_ins.resize(pj::n_inserts(&p) + 1, false);
        x.sel_ins = x.sel_ins.min(pj::n_inserts(&p));
    });
    let key = s(crate::daw::shelf::active_key(&p));
    app.set_daw_key_auto(
        p["key_lock"].as_bool() != Some(true) && crate::daw::shelf::detected(&p).is_some(),
    );
    let mut view = app.get_music_piece();
    if view.key != key {
        app.set_daw_roll_key(vm(harmony::key_rows(&key)));
        view.key = key;
        app.set_music_piece(view);
    }
    let reference = st(|x| x.reference.clone());
    ST.with(|cell| {
        let x = cell.borrow();
        let pbeats = pj::pattern_beats(&p, x.pat);
        let count = ((pbeats / pj::STEP).round() as usize).clamp(4, 512);
        app.set_daw_song_mode(x.song_mode);
        app.set_daw_bpb(bpb as f32);
        app.set_daw_bars(vm(if model::meter_map(&p).len() > 1 {
            let until = p["clips"].as_array().into_iter().flatten()
                .map(|c| c["start"].as_f64().unwrap_or(0.0) + c["beats"].as_f64().unwrap_or(4.0)).fold(0.0, f64::max);
            model::bar_lines(&p, until.max(bpb * 32.0) + bpb * 16.0).into_iter().map(|b| b as f32).collect()
        } else { Vec::new() }));
        app.set_daw_pats(vm(pats_model(&p, x.pat)));
        let pt = pattern(&p, x.pat).cloned().unwrap_or(Value::Null);
        app.set_daw_pat_name(s(txt(&pt["name"])));
        app.set_daw_pat_beats(pbeats as f32);
        app.set_daw_pat_id(x.pat as i32);
        let mut picks: Vec<DPick> = Vec::new();
        for (i, pt) in p["patterns"].as_array().into_iter().flatten().enumerate() {
            let id = pt["id"].as_i64().unwrap_or(0);
            picks.push(DPick { kind: 0, id: id as i32, name: s(txt(&pt["name"])), color: color_of(pt, i), on: matches!(x.source, Source::Pattern(v) if v == id) });
        }
        let used_audio: std::collections::HashSet<&str> = p["clips"].as_array().into_iter()
            .flatten().filter_map(|c| c["path"].as_str()).collect();
        for (i, path) in x.lib.iter().enumerate().filter(|(_, path)| used_audio.contains(path.as_str())
            || matches!(&x.source, Source::Audio(a) if a == *path)
            || matches!(&x.source, Source::Clip(c) if c["path"].as_str() == Some(path.as_str()))) {
            let name = std::path::Path::new(path).file_stem().map(|v| v.to_string_lossy().into_owned()).unwrap_or_default();
            picks.push(DPick { kind: 1, id: i as i32, name: s(name), color: crate::rgb(0x8fd3ff), on: matches!(&x.source, Source::Audio(a) if a == path) || matches!(&x.source, Source::Clip(c) if c["path"].as_str() == Some(path.as_str())) });
        }
        for (i, c) in p["clips"].as_array().into_iter().flatten().enumerate() {
            if c.get("auto").is_some() {
                let t = model::Target::parse(&txt(&c["auto"]["target"])).map(|t| t.label()).unwrap_or_default();
                picks.push(DPick { kind: 2, id: i as i32, name: s(t), color: crate::rgb(0x9be38a), on: matches!(x.source, Source::Auto(v) if v == i) });
            }
        }
        app.set_daw_picks(vm(picks));
        app.set_daw_lanes(vm(lanes_model(&p, x.lane_solo)));
        let clips = clips_model(&p, &x.sel_clips);
        let mut markers: Vec<_> = timeline::markers(&p).collect();
        markers.sort_by(|a, b| a.1.total_cmp(&b.1));
        let marker_end = markers.last().map_or(0.0, |(_, at, _)| *at + bpb);
        let marker_view = markers.iter().enumerate().map(|(i, &(index, beat, name))| DMarker {
            idx: index as i32, beat: beat as f32,
            name: s(match p["playlist"]["markers"][index]["meter"].as_array() {
                Some(m) => format!("{name} · {}/{}", m.first().and_then(|v| v.as_i64()).unwrap_or(4), m.get(1).and_then(|v| v.as_i64()).unwrap_or(4)),
                None => name.to_string(),
            }),
            gap: markers.get(i + 1).map_or(0.0, |(_, at, _)| (*at - beat) as f32),
        }).collect();
        app.set_daw_markers(vm(marker_view));
        let song_end = clips.iter().map(|c| (c.x + c.w) as f64).fold(marker_end, f64::max);
        app.set_daw_song_beats(((song_end / bpb).ceil() * bpb).max(bpb * 32.0) as f32);
        app.set_daw_clips(vm(clips));
        let (chans, _) = chans_model(&p, &x, count);
        app.set_daw_chans(vm(chans));
        app.set_daw_steps(count as i32);
        app.set_daw_swing(p["rack"]["swing"].as_f64().unwrap_or(0.0) as f32);
        app.set_daw_filter(s(if x.filter.is_empty() { "Все".to_string() } else { x.filter.clone() }));
        let (notes, lo, hi) = roll_model(&p, &x);
        app.set_daw_roll(vm(notes));
        {
            let v = slint::ComponentHandle::global::<crate::DawView>(app);
            let lane = x.roll_lane.min(pj::LANES.len() - 1);
            let deaf = !pj::hears(&p["tracks"][x.chan], lane);
            v.set_roll_lane_name(s(if deaf { format!("{} · инструмент не слышит", pj::LANES[lane].1) } else { pj::LANES[lane].1.to_string() }));
            v.set_roll_lane_bi(pj::lane_bi(lane));
            v.set_roll_lane_deaf(deaf);
        }
        let (cur_lo, cur_hi) = (app.get_daw_roll_lo(), app.get_daw_roll_hi());
        if (cur_lo == 0 && cur_hi == 0) || lo < cur_lo || hi > cur_hi {
            app.set_daw_roll_lo(lo.min(if cur_hi == 0 { lo } else { cur_lo }));
            app.set_daw_roll_hi(hi.max(cur_hi));
        }
        app.set_daw_roll_beats(pbeats as f32);
        app.set_daw_roll_cursor(x.roll_cursor as f32);
        let t = &p["tracks"][x.chan];
        app.set_daw_roll_chan(s(txt(&t["name"])));
        app.set_daw_roll_color(color_of(t, x.chan));
        app.set_daw_ins(vm(ins_model(&p, &x)));
        app.set_daw_sel_ins(x.sel_ins as i32);
        let (slots, params, title) = slots_model(&p, &x);
        app.set_daw_fx_curve(s(fx_curve(&p, x.sel_ins, x.sel_slot)));
        {
            let f = &pj::insert(&p, x.sel_ins)["fx"][x.sel_slot];
            app.set_daw_fx_on(f["on"].as_bool() != Some(false));
            app.set_daw_fx_mix(f["mix"].as_f64().unwrap_or(1.0) as f32);
            app.set_daw_sel_slot(x.sel_slot as i32);
            app.set_daw_fx_open(false);
        }
        app.set_daw_fx_wins(vm(fx_wins_model(&p, &x.fx_wins, reference.as_ref())));
        app.set_daw_slots(vm(slots));
        app.set_daw_macros(vm(macros_model(&p, x.sel_ins)));
        let (snaps, snap_on) = crate::daw::mix_snap::state(&p);
        app.set_daw_snaps(s(snaps));
        app.set_daw_snap_on(s(snap_on));
        app.set_daw_params(vm(params));
        app.set_daw_slot_title(s(title));
        app.set_daw_set(settings_model(&p, &x));
        app.set_daw_pl_tool(s(x.pl_tool.to_string()));
        app.set_daw_by_length(x.by_length);
        app.set_daw_roll_tool(s(x.roll_tool.to_string()));
        let name = |v: f64| { let v = if v == -3.0 { -2.0 } else { v }; SNAPS.iter().find(|(_, g)| (*g - v).abs() < 1e-9).map(|(n, _)| if v == -2.0 { "Авто" } else { *n }).unwrap_or("Шаг") };
        app.set_daw_pl_snap(s(name(x.pl_snap)));
        app.set_daw_pl_snap_beats(if x.pl_snap == -2.0 { -2.0 } else if x.pl_snap < 0.0 { bar_of(&p) as f32 } else { x.pl_snap as f32 });
        app.set_daw_roll_snap(s(name(x.roll_snap)));
        app.set_daw_cursor(x.cursor as f32);
        show_preset_browser(app, &p, &x);
        match &x.menu {
            Some((Menu::Preset(..), _)) => app.set_daw_menu_open(false),
            Some((_, items)) => {
                app.set_daw_menu(vm(items.iter().map(s).collect::<Vec<_>>()));
                app.set_daw_menu_open(true);
            }
            None => app.set_daw_menu_open(false),
        }
        app.set_daw_prompt_open(x.prompt.is_some());
    });
}

#[cfg(test)]
mod tests {
    use super::*;
    use slint::Model;

    #[test]
    fn master_eq_window_uses_defaults_for_a_new_slot() {
        let piece = json!({"mixer": {"master": {"fx": [
            {"type": "eq", "on": true, "mix": 1.0, "p": {}}
        ]}}});
        ST.with(|cell| {
            let _state = cell.borrow_mut();
            let windows = fx_wins_model(&piece, &[(0, 0)], None);
            assert_eq!(windows.len(), 1);
            assert_eq!(windows[0].graph, "eq");
            assert_eq!(windows[0].nodes.row_count(), 7);
            assert!(!windows[0].curve.is_empty());
        });
    }
}
