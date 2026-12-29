
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, OnceLock, Weak};

use super::multi::{note, parse};
use super::patch::{P, knob, menu};

const VOICES: usize = 48;

pub struct Zone {
    pub lo: u8,
    pub hi: u8,
    pub lovel: u8,
    pub hivel: u8,
    pub center: f32,
    pub gain: f32,
    pub sr: f32,
    pub data: Arc<Vec<f32>>,
    pub attack: f32,
    pub release: f32,
    pub seq_len: u32,
    pub seq_pos: u32,
    pub lorand: f32,
    pub hirand: f32,
    pub sw_last: Option<u8>,
    pub on_release: bool,
    pub group: i64,
    pub off_by: i64,
    pub one_shot: bool,
    pub keytrack: f32,
    pub veltrack: f32,
}

pub struct Instrument {
    pub zones: Vec<Zone>,
    pub sw: Option<(u8, u8)>,
    pub sw_default: Option<u8>,
    pub labels: Vec<(u8, String)>,
}

pub fn library_dir() -> PathBuf {
    let music = super::super::model::music_root();
    orchestra(&music, None)
}

fn orchestra(music: &Path, legacy: Option<&Path>) -> PathBuf {
    if let Ok(path) = std::fs::read_to_string(music.join("orchestra.path")) {
        let custom = PathBuf::from(path.trim());
        if custom.is_absolute() && custom.is_dir() {
            return custom;
        }
    }
    let local = music.join("libraries/VSCO-2-CE");
    if !local.is_dir()
        && let Some(old) = legacy.filter(|p| p.is_dir())
    {
        return old.to_owned();
    }
    local
}

pub fn files() -> &'static Vec<PathBuf> {
    static F: OnceLock<Vec<PathBuf>> = OnceLock::new();
    F.get_or_init(|| {
        let main = library_dir();
        let sfz = |p: &Path| p.extension().is_some_and(|e| e.eq_ignore_ascii_case("sfz"));
        let mut v: Vec<PathBuf> = std::fs::read_dir(&main)
            .into_iter()
            .flatten()
            .flatten()
            .map(|e| e.path())
            .filter(|p| sfz(p))
            .collect();
        v.sort();
        let Some(root) = main.parent() else { return v };
        let vcsl = root.join("VCSL");
        if vcsl.is_dir() {
            super::vcsl::generate(&vcsl);
        }
        let mut libs: Vec<PathBuf> = std::fs::read_dir(root)
            .into_iter()
            .flatten()
            .flatten()
            .map(|e| e.path())
            .filter(|p| p.is_dir() && *p != main)
            .collect();
        let packaged = super::super::model::music_root().join("samples/VCSL");
        if packaged.is_dir() && packaged != vcsl && !vcsl.is_dir() {
            libs.push(packaged);
        }
        libs.sort();
        for lib in libs {
            let mut found = Vec::new();
            walk(&lib, 0, &mut found);
            found.sort();
            v.extend(found);
        }
        v
    })
}

fn walk(dir: &Path, depth: usize, out: &mut Vec<PathBuf>) {
    const SKIP: [&str; 7] = [
        "keymaps", "mappings", "Data", "Samples", "samples", ".git", "Assets",
    ];
    if depth > 5 {
        return;
    }
    for e in std::fs::read_dir(dir).into_iter().flatten().flatten() {
        let p = e.path();
        let name = e.file_name().to_string_lossy().to_string();
        if p.is_dir() {
            if !SKIP.contains(&name.as_str()) {
                walk(&p, depth + 1, out);
            }
        } else if p.extension().is_some_and(|x| x.eq_ignore_ascii_case("sfz")) {
            out.push(p);
        }
    }
}

pub fn preprocess(path: &Path) -> Result<String, String> {
    fn go(
        path: &Path,
        root: &Path,
        defs: &mut Vec<(String, String)>,
        depth: usize,
        out: &mut String,
    ) -> Result<(), String> {
        if depth > 8 {
            return Err("слишком глубокие #include".into());
        }
        let text = std::fs::read_to_string(path).map_err(|e| format!("{}: {e}", path.display()))?;
        let here = path.parent().unwrap_or(root).to_path_buf();
        for raw in text.lines() {
            let line = raw.trim_start();
            if let Some(rest) = line.strip_prefix("#define") {
                let mut it = rest.split_whitespace();
                if let (Some(k), Some(v)) = (it.next(), it.next()) {
                    defs.retain(|(n, _)| n != k);
                    defs.push((k.to_string(), v.to_string()));
                    defs.sort_by_key(|(n, _)| std::cmp::Reverse(n.len()));
                }
                continue;
            }
            let subst = |t: &str, defs: &Vec<(String, String)>| {
                let mut t = t.to_string();
                for (k, v) in defs.iter() {
                    if t.contains(k.as_str()) {
                        t = t.replace(k.as_str(), v);
                    }
                }
                t
            };
            let mut rest = raw;
            while let Some(at) = rest.find("#include") {
                out.push_str(&subst(&rest[..at], defs));
                let after = rest[at + "#include".len()..].trim_start();
                let (name, tail) = match after.strip_prefix('"') {
                    Some(q) => match q.find('"') {
                        Some(e) => (&q[..e], &q[e + 1..]),
                        None => (q, ""),
                    },
                    None => after.split_once(char::is_whitespace).unwrap_or((after, "")),
                };
                let name = subst(name, defs).replace('\\', "/");
                let a = here.join(&name);
                let inc = if a.is_file() { a } else { root.join(&name) };
                out.push('\n');
                go(&inc, root, defs, depth + 1, out)?;
                rest = tail;
            }
            out.push_str(&subst(rest, defs));
            out.push('\n');
        }
        Ok(())
    }
    let root = path.parent().map(Path::to_path_buf).unwrap_or_default();
    let mut out = String::new();
    go(path, &root, &mut Vec::new(), 0, &mut out)?;
    Ok(out)
}

pub fn available() -> bool {
    !files().is_empty()
}

pub fn label(stem: &str) -> String {
    const NAMES: [(&str, &str); 26] = [
        ("TimpaniRolls", "Литавры · Rolls"),
        ("TubularBells", "Трубчатые колокола"),
        ("UprightPiano", "Пианино"),
        ("VSUpright", "Пианино VS"),
        ("GM-StylePerc", "Перкуссия GM"),
        ("Glockenspiel", "Глокеншпиль"),
        ("Xylophone", "Ксилофон"),
        ("Marimba", "Маримба"),
        ("Timpani", "Литавры"),
        ("Harp", "Арфа"),
        ("Organ", "Орган"),
        ("ViolinEns", "Скрипки (группа)"),
        ("ViolaEns", "Альты (группа)"),
        ("CelloEns", "Виолончели (группа)"),
        ("SViolin", "Скрипка соло"),
        ("Contrabass", "Контрабас"),
        ("Bassoon", "Фагот"),
        ("Clarinet", "Кларнет"),
        ("Flute", "Флейта"),
        ("Oboe", "Гобой"),
        ("Piccolo", "Пикколо"),
        ("FHorn", "Валторна"),
        ("Trombone", "Тромбон"),
        ("Trumpet", "Труба"),
        ("Tuba", "Туба"),
        ("Saxophone", "Саксофон"),
    ];
    let (base, quiet) = match stem.strip_suffix("-Quiet") {
        Some(b) => (b, true),
        None => (stem, false),
    };
    let (name, rest) = NAMES
        .iter()
        .find(|(k, _)| base.starts_with(k))
        .map(|(k, n)| (n.to_string(), &base[k.len()..]))
        .unwrap_or((base.to_string(), ""));
    const ARTS: [(&str, &str); 22] = [
        ("-KS", "Keyswitch"),
        ("SusVib", "Sustain Vib"),
        ("SusNV", "Sustain"),
        ("SusVB", "Sustain Vib"),
        ("Sus", "Sustain"),
        ("ExpVib", "Expressive Vib"),
        ("Vib", "Vibrato"),
        ("Stac", "Staccato"),
        ("Spic", "Spiccato"),
        ("Pizz", "Pizzicato"),
        ("Trem", "Tremolo"),
        ("HarmonMuteSus", "Harmon Mute"),
        ("StraightMuteSus", "Straight Mute"),
        ("Mute", "Mute"),
        ("LoudPedal", "Loud + Pedal"),
        ("QuietPedal", "Quiet + Pedal"),
        ("Loud", "Loud"),
        ("Quiet", "Quiet"),
        ("1", ""),
        ("2", "2"),
        ("NV", "Sustain"),
        ("VB", "Vibrato"),
    ];
    let art = ARTS
        .iter()
        .find(|(k, _)| rest == *k || rest.trim_start_matches('-') == k.trim_start_matches('-'))
        .map(|(_, a)| a.to_string())
        .unwrap_or_else(|| rest.trim_start_matches('-').to_string());
    let mut out = if art.is_empty() {
        name
    } else {
        format!("{name} · {art}")
    };
    if quiet {
        out.push_str(" (тихо)");
    }
    out
}

pub fn labels() -> Vec<String> {
    let f = files();
    if f.is_empty() {
        return vec!["(библиотека не найдена)".into()];
    }
    f.iter().map(|p| label_of(p)).collect()
}

pub fn relative_library_path(p: &Path) -> Option<&Path> {
    let samples = super::super::model::music_root().join("samples");
    if p.starts_with(samples.join("VCSL")) {
        return p.strip_prefix(samples).ok();
    }
    let root = library_dir()
        .parent()
        .map(Path::to_path_buf)
        .unwrap_or_default();
    p.strip_prefix(&root).ok()
}

pub fn library_of(p: &Path) -> String {
    relative_library_path(p)
        .and_then(|r| r.components().next())
        .map(|c| c.as_os_str().to_string_lossy().to_string())
        .unwrap_or_default()
}

pub fn label_of(p: &Path) -> String {
    let stem = p
        .file_stem()
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_default();
    let pretty = |s: &str| {
        s.replace(['_', '-'], " ")
            .split_whitespace()
            .collect::<Vec<_>>()
            .join(" ")
    };
    match library_of(p).as_str() {
        "VSCO-2-CE" | "" => label(&stem),
        "SalamanderGrandPiano" => "Рояль Salamander (Yamaha C5)".into(),
        "GregSullivan.E-Pianos" => format!("Электропиано · {}", pretty(&stem)),
        "karoryfer.swirly-drums" => format!("Ударные Swirly · {}", pretty(&stem)),
        "VCSL" => {
            let fam = relative_library_path(p)
                .and_then(|r| r.components().nth(1))
                .map(|c| c.as_os_str().to_string_lossy().to_string())
                .unwrap_or_default();
            format!("{} · {}", vcsl_family(&fam), pretty(&stem))
        }
        other => format!("{} · {}", pretty(other), pretty(&stem)),
    }
}

pub fn vcsl_family(f: &str) -> &'static str {
    match f {
        "Aerophones" => "Духовые",
        "Chordophones" => "Струнные",
        "Electrophones" => "Электро",
        "Idiophones" => "Идиофоны",
        "Membranophones" => "Барабаны",
        _ => "VCSL",
    }
}

pub fn index_of(stem: &str) -> f32 {
    files()
        .iter()
        .position(|p| p.file_stem().is_some_and(|s| s == stem))
        .unwrap_or(0) as f32
}

pub fn specs() -> Arc<Vec<P>> {
    static S: OnceLock<Arc<Vec<P>>> = OnceLock::new();
    S.get_or_init(|| {
        let mut o = Vec::new();
        let g = "Instrument";
        menu(&mut o, "or_inst", "Instrument", g, labels(), 0);
        menu(
            &mut o,
            "or_rr",
            "Round Robin",
            g,
            vec!["On".into(), "Off".into()],
            0,
        );
        knob(&mut o, "or_vol", "Volume", g, [0.0, 2.0, 1.0], "", false);
        let g = "Play";
        knob(
            &mut o,
            "or_attack",
            "Attack",
            g,
            [0.0, 3.0, 0.0],
            "s",
            false,
        );
        knob(
            &mut o,
            "or_release",
            "Release ×",
            g,
            [0.1, 6.0, 1.0],
            "",
            true,
        );
        knob(&mut o, "or_vel", "Velocity", g, [0.0, 1.0, 0.5], "", false);
        knob(
            &mut o,
            "or_tune",
            "Tune",
            g,
            [-12.0, 12.0, 0.0],
            "st",
            false,
        );
        knob(
            &mut o,
            "or_fine",
            "Fine",
            g,
            [-50.0, 50.0, 0.0],
            "ct",
            false,
        );
        let g = "Tone";
        knob(
            &mut o,
            "or_focus",
            "Mic Focus",
            g,
            [0.0, 1.0, 0.0],
            "",
            false,
        );
        knob(
            &mut o,
            "or_bright",
            "Brightness",
            g,
            [200.0, 20_000.0, 20_000.0],
            "Hz",
            true,
        );
        knob(&mut o, "or_width", "Width", g, [0.0, 1.0, 0.4], "", false);
        knob(&mut o, "or_hall", "Room", g, [0.0, 1.0, 0.0], "", false);
        Arc::new(o)
    })
    .clone()
}

pub fn load(sfz: &Path) -> Result<Instrument, String> {
    let text = preprocess(sfz)?;
    let dir = sfz.parent().map(Path::to_path_buf).unwrap_or_default();
    let mut default_path = PathBuf::new();
    let mut global: HashMap<String, String> = HashMap::new();
    let mut master: HashMap<String, String> = HashMap::new();
    let mut group: HashMap<String, String> = HashMap::new();
    let mut inst = Instrument {
        zones: Vec::new(),
        sw: None,
        sw_default: None,
        labels: Vec::new(),
    };
    let mut regions: Vec<(PathBuf, HashMap<String, String>)> = Vec::new();
    for (head, ops) in parse(&text) {
        match head.as_str() {
            "control" => {
                for (k, v) in &ops {
                    if k == "default_path" {
                        default_path = PathBuf::from(v.replace('\\', "/"));
                    }
                }
            }
            "global" => {
                global = ops.into_iter().collect();
                master.clear();
                group.clear();
            }
            "master" => {
                master = ops.into_iter().collect();
                group.clear();
            }
            "group" => {
                group = ops.into_iter().collect();
                let mut all = master.clone();
                all.extend(group.clone());
                let sw = |k: &str| all.get(k).and_then(|v| note(v));
                if let (Some(lo), Some(hi)) = (sw("sw_lokey"), sw("sw_hikey")) {
                    inst.sw = Some(match inst.sw {
                        Some((a, b)) => (a.min(lo), b.max(hi)),
                        None => (lo, hi),
                    });
                }
                if let Some(d) = sw("sw_default") {
                    inst.sw_default = Some(d);
                }
                if let (Some(last), Some(lbl)) = (sw("sw_last"), all.get("sw_label"))
                    && !inst.labels.iter().any(|(k, _)| *k == last)
                {
                    inst.labels.push((last, lbl.clone()));
                }
            }
            "region" => {
                let mut op = global.clone();
                op.extend(master.clone());
                op.extend(group.clone());
                op.extend(ops);
                let Some(sample) = op.get("sample") else {
                    continue;
                };
                if sample.starts_with('*') {
                    continue;
                }
                let path = dir.join(&default_path).join(sample.replace('\\', "/"));
                regions.push((path, op));
            }
            _ => {}
        }
    }
    let mut uniq: Vec<PathBuf> = regions.iter().map(|(p, _)| p.clone()).collect();
    uniq.sort();
    uniq.dedup();
    let threads = std::thread::available_parallelism()
        .map(|n| n.get())
        .unwrap_or(4)
        .clamp(1, 12);
    let chunk = uniq.len().div_ceil(threads).max(1);
    let decoded: HashMap<PathBuf, (u32, Arc<Vec<f32>>)> = std::thread::scope(|sc| {
        let jobs: Vec<_> = uniq
            .chunks(chunk)
            .map(|part| {
                sc.spawn(move || {
                    part.iter()
                        .filter_map(|p| {
                            super::audio::decode(p, None)
                                .ok()
                                .map(|(sr, v)| (p.clone(), (sr, Arc::new(v))))
                        })
                        .collect::<Vec<_>>()
                })
            })
            .collect();
        jobs.into_iter()
            .flat_map(|j| j.join().unwrap_or_default())
            .collect()
    });
    for (path, op) in regions {
        let Some((sr, data)) = decoded.get(&path).cloned() else {
            continue;
        };
        let num = |k: &str, d: f32| op.get(k).and_then(|v| v.parse::<f32>().ok()).unwrap_or(d);
        let key = op.get("key").and_then(|v| note(v));
        inst.zones.push(Zone {
            lo: op.get("lokey").and_then(|v| note(v)).or(key).unwrap_or(0),
            hi: op.get("hikey").and_then(|v| note(v)).or(key).unwrap_or(127),
            lovel: num("lovel", 0.0) as u8,
            hivel: num("hivel", 127.0) as u8,
            center: op
                .get("pitch_keycenter")
                .and_then(|v| note(v))
                .or(key)
                .unwrap_or(60) as f32
                - num("transpose", 0.0)
                - num("tune", 0.0) / 100.0,
            gain: 10f32.powf(num("volume", 0.0) / 20.0) * num("amplitude", 100.0) / 100.0,
            sr: sr as f32,
            data,
            attack: num("ampeg_attack", 0.002).max(0.0005),
            release: num("ampeg_release", 0.3).max(0.005),
            seq_len: num("seq_length", 1.0).max(1.0) as u32,
            seq_pos: num("seq_position", 1.0).max(1.0) as u32,
            lorand: num("lorand", 0.0),
            hirand: num("hirand", 1.0),
            sw_last: op.get("sw_last").and_then(|v| note(v)),
            on_release: op.get("trigger").is_some_and(|t| t.starts_with("release")),
            group: num("group", 0.0) as i64,
            off_by: num("off_by", 0.0) as i64,
            one_shot: op.get("loop_mode").is_some_and(|m| m == "one_shot"),
            keytrack: num("pitch_keytrack", 100.0) / 100.0,
            veltrack: op
                .get("amp_veltrack")
                .and_then(|v| v.parse::<f32>().ok())
                .map_or(-1.0, |v| v.clamp(0.0, 100.0) / 100.0),
        });
    }
    if inst.zones.is_empty() {
        return Err("в SFZ нет регионов с читаемыми сэмплами".into());
    }
    inst.labels.sort_by_key(|(k, _)| *k);
    Ok(inst)
}

fn shared(path: &Path) -> Option<Arc<Instrument>> {
    static CACHE: OnceLock<Mutex<HashMap<PathBuf, Weak<Instrument>>>> = OnceLock::new();
    let cache = CACHE.get_or_init(Default::default);
    if let Some(got) = cache
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .get(path)
        .and_then(Weak::upgrade)
    {
        return Some(got);
    }
    let inst = Arc::new(
        load(path)
            .map_err(|e| eprintln!("Орфей: {}: {e}", path.display()))
            .ok()?,
    );
    cache
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .insert(path.to_path_buf(), Arc::downgrade(&inst));
    Some(inst)
}

#[derive(Clone, Copy, Default)]
struct Params {
    focus: f32,
    inst: usize,
    rr: bool,
    vol: f32,
    attack: f32,
    release: f32,
    vel: f32,
    tune: f32,
    bright: f32,
    width: f32,
    hall: f32,
}

#[derive(Clone, Copy, Default)]
struct Voice {
    on: bool,
    key: u8,
    gate: bool,
    zone: usize,
    pos: f64,
    step: f64,
    env: f32,
    stage: u8,
    attack: f32,
    release: f32,
    gain: f32,
    pan: f32,
    stamp: u64,
    presence: f32,
    touch: f32,
    lp: [f32; 2],
}

struct Loading {
    index: usize,
    result: Arc<OnceLock<Option<Arc<Instrument>>>>,
}

pub struct Orfey {
    p: Params,
    sr: f32,
    inst: Option<Arc<Instrument>>,
    loaded: usize,
    loading: Option<Loading>,
    voices: Vec<Voice>,
    clock: u64,
    seq: u32,
    rnd: u32,
    switch: Option<u8>,
    last_vel: [u8; 128],
    room: Vec<f32>,
    room_at: usize,
}

impl Orfey {
    pub fn new(sr: u32) -> Self {
        let mut o = Orfey {
            p: Params::default(),
            sr: sr as f32,
            inst: None,
            loaded: usize::MAX,
            loading: None,
            voices: vec![Voice::default(); VOICES],
            clock: 0,
            seq: 0,
            rnd: 0x2545_f491,
            switch: None,
            last_vel: [64; 128],
            room: vec![0.0; (sr as f32 * 0.09) as usize],
            room_at: 0,
        };
        o.set(&HashMap::new());
        o
    }

    pub fn set(&mut self, given: &HashMap<String, f32>) {
        let spec = specs();
        let g = |k: &str| {
            given.get(k).copied().unwrap_or_else(|| {
                spec.iter()
                    .find(|p| p.key == k)
                    .map(|p| p.def)
                    .unwrap_or(0.0)
            })
        };
        self.p = Params {
            focus: g("or_focus").clamp(0.0, 1.0),
            inst: g("or_inst").round().max(0.0) as usize,
            rr: g("or_rr") < 0.5,
            vol: g("or_vol"),
            attack: g("or_attack"),
            release: g("or_release"),
            vel: g("or_vel"),
            tune: g("or_tune") + g("or_fine") / 100.0,
            bright: g("or_bright"),
            width: g("or_width"),
            hall: g("or_hall"),
        };
        self.request(self.p.inst);
    }

    fn request(&mut self, idx: usize) {
        if self.loaded == idx {
            return;
        }
        let Some(path) = files().get(idx) else { return };
        if !super::super::pool::is_audio() {
            self.loading = None;
            if let Some(inst) = shared(path) {
                self.adopt(idx, inst);
            }
            return;
        }
        if self.loading.is_some() {
            return;
        }
        let result = Arc::new(OnceLock::new());
        let slot = Arc::clone(&result);
        if std::thread::Builder::new()
            .name("ely-orfey-load".into())
            .spawn(move || {
                let _ = slot.set(shared(path));
            })
            .is_ok()
        {
            self.loading = Some(Loading { index: idx, result });
        }
    }

    fn poll_load(&mut self) {
        let Some(job) = &self.loading else { return };
        let Some(result) = job.result.get() else {
            return;
        };
        let index = job.index;
        let instrument = result.clone();
        self.loading = None;
        if self.p.inst != index {
            self.request(self.p.inst);
        } else if let Some(inst) = instrument {
            self.adopt(index, inst);
        }
    }

    fn adopt(&mut self, idx: usize, inst: Arc<Instrument>) {
        self.switch = inst
            .sw_default
            .or_else(|| inst.labels.first().map(|(k, _)| *k));
        self.inst = Some(inst);
        self.loaded = idx;
        self.loading = None;
        for v in &mut self.voices {
            v.on = false;
        }
    }

    fn rand(&mut self) -> f32 {
        self.rnd ^= self.rnd << 13;
        self.rnd ^= self.rnd >> 17;
        self.rnd ^= self.rnd << 5;
        self.rnd as f32 / u32::MAX as f32
    }

    pub fn note_on(&mut self, key: u8, vel: u8) {
        self.poll_load();
        let Some(inst) = self.inst.clone() else {
            return;
        };
        if let Some((lo, hi)) = inst.sw
            && (lo..=hi).contains(&key)
        {
            self.switch = Some(key);
            return;
        }
        self.last_vel[key as usize & 127] = vel;
        self.seq = self.seq.wrapping_add(1);
        self.start(&inst, key, vel, false);
    }

    fn start(&mut self, inst: &Instrument, key: u8, vel: u8, release: bool) {
        self.clock += 1;
        let r = self.rand();
        let p = self.p;
        let seq = self.seq;
        let sw = self.switch;
        for (zi, z) in inst.zones.iter().enumerate() {
            if z.on_release != release || key < z.lo || key > z.hi || vel < z.lovel || vel > z.hivel
            {
                continue;
            }
            if z.sw_last.is_some() && sw.is_some() && z.sw_last != sw {
                continue;
            }
            if p.rr && z.seq_len > 1 && (seq % z.seq_len) + 1 != z.seq_pos {
                continue;
            }
            if !p.rr && z.seq_pos > 1 {
                continue;
            }
            if r < z.lorand || r >= z.hirand.max(z.lorand + 1e-6) {
                continue;
            }
            if z.group != 0 {
                for v in self
                    .voices
                    .iter_mut()
                    .filter(|v| v.on && inst.zones[v.zone].off_by == z.group)
                {
                    v.stage = 2;
                    v.release = v.release.min(0.03);
                }
            }
            let idx = (0..VOICES)
                .find(|&i| !self.voices[i].on)
                .unwrap_or_else(|| {
                    (0..VOICES)
                        .min_by_key(|&i| self.voices[i].stamp)
                        .unwrap_or(0)
                });
            let semis = (key as f32 - z.center) * z.keytrack + p.tune;
            let rate = 2f64.powf((semis / 12.0) as f64) * z.sr as f64 / self.sr as f64;
            let v = vel as f32 / 127.0;
            let curve = 1.0 - (1.0 - v * v);
            let mut vel_gain = 1.0 - p.vel * (1.0 - curve);
            if z.veltrack >= 0.0 {
                vel_gain *= 1.0 - z.veltrack * (1.0 - curve);
            }
            let pan = ((key as f32 - 64.0) / 40.0).clamp(-1.0, 1.0) * p.width;
            self.voices[idx] = Voice {
                on: true,
                key,
                gate: !release,
                zone: zi,
                pos: 0.0,
                step: rate,
                env: 0.0,
                stage: 0,
                attack: z.attack + p.attack,
                release: z.release * p.release,
                gain: z.gain * vel_gain,
                pan,
                stamp: self.clock,
                presence: 0.0,
                touch: vel as f32 / 127.0,
                lp: [0.0; 2],
            };
        }
    }

    pub fn note_off(&mut self, key: u8) {
        let Some(inst) = self.inst.clone() else {
            return;
        };
        for v in self
            .voices
            .iter_mut()
            .filter(|v| v.on && v.gate && v.key == key)
        {
            v.gate = false;
            if !inst.zones[v.zone].one_shot {
                v.stage = 2;
            }
        }
        if inst.zones.iter().any(|z| z.on_release) {
            let vel = self.last_vel[key as usize & 127].max(1);
            self.start(&inst, key, vel, true);
        }
    }

    pub fn all_off(&mut self) {
        for v in self.voices.iter_mut().filter(|v| v.on) {
            v.gate = false;
            v.stage = 2;
        }
    }

    pub fn kill(&mut self) {
        for v in &mut self.voices {
            v.on = false;
        }
    }

    pub fn render(&mut self, left: &mut [f32], right: &mut [f32]) {
        self.poll_load();
        let Some(inst) = self.inst.clone() else {
            return;
        };
        let p = self.p;
        let sr = self.sr;
        let dt = 1.0 / sr;
        let lp_k = 1.0 - (-std::f32::consts::TAU * p.bright.min(sr * 0.45) / sr).exp();
        let mic = 1.0 - (-std::f32::consts::TAU * 1950.0 / sr).exp();
        let open = p.bright >= 19_000.0;
        for v in self.voices.iter_mut().filter(|v| v.on) {
            let z = &inst.zones[v.zone];
            let data = &z.data;
            let att_k = 1.0 - (-dt / (v.attack * 0.3)).exp();
            let rel_k = (-dt / (v.release * 0.3)).exp();
            let a = (v.pan + 1.0) * std::f32::consts::FRAC_PI_4;
            let (gl, gr) = (
                a.cos() * std::f32::consts::SQRT_2,
                a.sin() * std::f32::consts::SQRT_2,
            );
            for i in 0..left.len() {
                let ip = v.pos as usize;
                if ip + 1 >= data.len() {
                    v.on = false;
                    break;
                }
                let mut x = crate::daw::interp::hermite(data, v.pos);
                v.pos += v.step;
                match v.stage {
                    0 => {
                        v.env += (1.0 - v.env) * att_k;
                        if v.env > 0.999 {
                            v.stage = 1;
                        }
                    }
                    1 => {}
                    _ => {
                        v.env *= rel_k;
                        if v.env < 1e-4 {
                            v.on = false;
                            break;
                        }
                    }
                }
                if p.focus > 0.0 {
                    v.presence += mic * (x - v.presence);
                    x += (x - v.presence) * p.focus * (1.8 * v.touch - 0.78);
                }
                if !open {
                    v.lp[0] += (x - v.lp[0]) * lp_k;
                    v.lp[1] += (v.lp[0] - v.lp[1]) * lp_k;
                    x = v.lp[1];
                }
                let y = x * v.env * v.gain * p.vol * 0.5;
                left[i] += y * gl;
                right[i] += y * gr;
            }
        }
        if p.hall > 0.0 {
            let n = self.room.len();
            for i in 0..left.len() {
                let m = 0.5 * (left[i] + right[i]);
                self.room[self.room_at] = m;
                let tap = |d: usize, room: &[f32], at: usize| room[(at + n - d % n) % n];
                let ms = |t: f32| (t * sr / 1000.0) as usize;
                let el = tap(ms(13.0), &self.room, self.room_at) * 0.5
                    + tap(ms(37.0), &self.room, self.room_at) * 0.35
                    + tap(ms(71.0), &self.room, self.room_at) * 0.25;
                let er = tap(ms(19.0), &self.room, self.room_at) * 0.5
                    + tap(ms(43.0), &self.room, self.room_at) * 0.35
                    + tap(ms(83.0), &self.room, self.room_at) * 0.25;
                self.room_at = (self.room_at + 1) % n;
                left[i] += el * p.hall;
                right[i] += er * p.hall;
            }
        }
    }
}

pub fn center_key(idx: usize) -> u8 {
    let Some(inst) = files().get(idx).and_then(|p| shared(p)) else {
        return 60;
    };
    if !inst.zones.is_empty()
        && inst.zones.iter().all(|z| z.one_shot || z.keytrack == 0.0)
        && let Some(z) = inst.zones.iter().max_by(|a, b| {
            let pa = a.data.iter().fold(0.0f32, |m, x| m.max(x.abs()));
            let pb = b.data.iter().fold(0.0f32, |m, x| m.max(x.abs()));
            pa.total_cmp(&pb)
        })
    {
        return ((z.lo as u16 + z.hi as u16) / 2) as u8;
    }
    let sw = inst.sw;
    let mut keys: Vec<u8> = inst
        .zones
        .iter()
        .filter(|z| sw.is_none_or(|(a, b)| z.lo > b || z.hi < a))
        .map(|z| ((z.lo as u16 + z.hi as u16) / 2) as u8)
        .collect();
    keys.sort_unstable();
    keys.get(keys.len() / 2).copied().unwrap_or(60)
}

pub fn overview(idx: usize) -> String {
    use std::fmt::Write as _;
    let Some(inst) = files().get(idx).and_then(|p| shared(p)) else {
        return "M 0 50 L 320 50".into();
    };
    let key = center_key(idx);
    let Some(z) = inst
        .zones
        .iter()
        .find(|z| key >= z.lo && key <= z.hi)
        .or(inst.zones.first())
    else {
        return String::new();
    };
    let d = &z.data;
    let step = (d.len() / 160).max(1);
    let peak = d.iter().fold(1e-6f32, |m, x| m.max(x.abs()));
    let mut out = String::new();
    for i in 0..160 {
        let a = d
            .iter()
            .skip(i * step)
            .take(step)
            .fold(0.0f32, |m, x| m.max(x.abs()))
            / peak;
        let _ = write!(
            out,
            "M {x:.1} {:.1} L {x:.1} {:.1} ",
            50.0 - 44.0 * a,
            50.0 + 44.0 * a,
            x = i as f32 * 2.0
        );
    }
    out
}

pub fn articulations_of(idx: usize) -> Vec<(u8, String)> {
    files()
        .get(idx)
        .and_then(|p| shared(p))
        .map(|i| i.labels.clone())
        .unwrap_or_default()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn packaged_vcsl_has_the_same_family_as_an_external_library() {
        let path = super::super::super::model::music_root()
            .join("samples/VCSL/Aerophones/Flutes/Flute.sfz");
        assert_eq!(library_of(&path), "VCSL");
        assert_eq!(label_of(&path), "Духовые · Flute");

    }

    fn fixture() -> PathBuf {
        static N: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
        let n = N.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let dir = std::env::temp_dir().join(format!("orfey-test-{}-{n}", std::process::id()));
        std::fs::create_dir_all(dir.join("s")).unwrap();
        let write = |name: &str, hz: f32, amp: f32| {
            let spec = hound::WavSpec {
                channels: 1,
                sample_rate: 48_000,
                bits_per_sample: 16,
                sample_format: hound::SampleFormat::Int,
            };
            let mut w = hound::WavWriter::create(dir.join("s").join(name), spec).unwrap();
            for i in 0..48_000 {
                w.write_sample(
                    ((i as f32 * hz / 48_000.0 * std::f32::consts::TAU).sin() * amp * 32_000.0)
                        as i16,
                )
                .unwrap();
            }
            w.finalize().unwrap();
        };
        write("soft.wav", 440.0, 0.3);
        write("loud.wav", 440.0, 0.9);
        write("rr2.wav", 660.0, 0.5);
        write("stac.wav", 880.0, 0.5);
        std::fs::write(dir.join("t.sfz"), "<control>\ndefault_path=s\\\n\
            <group>\nsw_lokey=c1 sw_hikey=d1 sw_last=c1 sw_default=c1 sw_label=Sus\nseq_length=2 seq_position=1\nampeg_release=0.1\n\
            <region> sample=soft.wav lokey=48 hikey=80 pitch_keycenter=69 lovel=0 hivel=63\n\
            <region> sample=loud.wav lokey=48 hikey=80 pitch_keycenter=69 lovel=64 hivel=127\n\
            <group>\nsw_last=c1 seq_length=2 seq_position=2\n\
            <region> sample=rr2.wav lokey=48 hikey=80 pitch_keycenter=69\n\
            <group>\nsw_lokey=c1 sw_hikey=d1 sw_last=d1 sw_label=Stac\n\
            <region> sample=stac.wav lokey=48 hikey=80 pitch_keycenter=69\n").unwrap();
        dir.join("t.sfz")
    }

    fn engine(path: &Path) -> Orfey {
        let mut o = Orfey::new(48_000);
        let inst = Arc::new(load(path).unwrap());
        o.adopt(0, inst);
        o
    }

    fn finished(index: usize, value: Option<Arc<Instrument>>) -> Loading {
        Loading {
            index,
            result: Arc::new(OnceLock::from(value)),
        }
    }

    #[test]
    fn returning_to_current_instrument_cancels_an_older_load() {
        let mut o = engine(&fixture());
        o.loading = Some(finished(1, o.inst.clone()));
        o.request(0);
        o.render(&mut [0.; 64], &mut [0.; 64]);
        assert_eq!(o.loaded, 0);
        assert!(o.loading.is_none());
    }

    #[test]
    fn initial_load_must_not_overwrite_a_later_choice() {
        let mut o = engine(&fixture());
        o.loaded = usize::MAX;
        o.p.inst = usize::MAX - 1;
        o.loading = Some(finished(1, o.inst.take()));
        o.render(&mut [0.; 64], &mut [0.; 64]);
        assert!(o.inst.is_none());
    }

    #[test]
    fn failed_load_can_be_retried_before_the_next_note() {
        let mut o = engine(&fixture());
        o.p.inst = 1;
        o.loading = Some(finished(1, None));
        o.render(&mut [0.; 64], &mut [0.; 64]);
        assert!(o.loading.is_none());
        assert_eq!(o.loaded, 0);
        o.loading = Some(finished(1, o.inst.clone()));
        o.note_on(69, 100);
        assert_eq!(o.loaded, 1);
        assert!(o.voices.iter().any(|v| v.on));
    }

    fn play(o: &mut Orfey, key: u8, vel: u8) -> Vec<f32> {
        o.note_on(key, vel);
        let (mut l, mut r) = (vec![0.0f32; 4_800], vec![0.0f32; 4_800]);
        o.render(&mut l, &mut r);
        o.note_off(key);
        let (mut a, mut b) = (vec![0.0f32; 9_600], vec![0.0f32; 9_600]);
        o.render(&mut a, &mut b);
        o.kill();
        l
    }

    fn zc(x: &[f32]) -> usize {
        x.windows(2).filter(|w| w[0] <= 0.0 && w[1] > 0.0).count()
    }

    fn rms(x: &[f32]) -> f32 {
        (x.iter().map(|v| v * v).sum::<f32>() / x.len().max(1) as f32).sqrt()
    }

    #[test]
    fn parses_switches_labels_and_zones() {
        let i = load(&fixture()).unwrap();
        assert_eq!(i.zones.len(), 4);
        assert_eq!(i.sw, Some((24, 26)));
        assert_eq!(
            i.labels,
            vec![(24, "Sus".to_string()), (26, "Stac".to_string())]
        );
        let p = parse("<group> sw_last=c2 sw_label=C2 Sustain Vibrato\nseq_length=1\n");
        assert_eq!(
            p[0].1[1],
            ("sw_label".to_string(), "C2 Sustain Vibrato".to_string())
        );
    }

    #[test]
    fn velocity_picks_the_layer() {
        let mut o = engine(&fixture());
        o.p.vel = 0.0;
        o.p.rr = false; // Compare the first round-robin variation only.
        let soft = play(&mut o, 69, 40);
        let loud = play(&mut o, 69, 120);
        assert!(
            rms(&loud[2_000..]) > rms(&soft[2_000..]) * 2.0,
            "слой силы: {} vs {}",
            rms(&loud[2_000..]),
            rms(&soft[2_000..])
        );
    }

    #[test]
    fn round_robin_alternates_and_can_be_off() {
        let mut o = engine(&fixture());
        let a = zc(&play(&mut o, 69, 40));
        let b = zc(&play(&mut o, 69, 40));
        assert_ne!(a, b, "повтор ноты играет тот же сэмпл: {a} / {b}");
        o.p.rr = false;
        let c = zc(&play(&mut o, 69, 40));
        let d = zc(&play(&mut o, 69, 40));
        assert_eq!(c, d, "без round robin — всегда первый");
    }

    #[test]
    fn keyswitch_changes_articulation_and_is_silent() {
        let mut o = engine(&fixture());
        let ks = play(&mut o, 26, 100);
        assert!(rms(&ks) < 1e-6, "клавиша-переключатель звучит");
        let stac = zc(&play(&mut o, 69, 100));
        assert!(stac > 80, "после d1 — staccato (880 Гц): {stac}");
        play(&mut o, 24, 100);
        o.seq = 1;
        let sus = zc(&play(&mut o, 69, 100));
        assert!(sus < 50, "после c1 — снова sustain (440 Гц): {sus}");
    }

    #[test]
    fn pitch_follows_the_key() {
        let mut o = engine(&fixture());
        o.p.rr = false;
        let a = zc(&play(&mut o, 69, 40));
        let down = zc(&play(&mut o, 57, 40));
        assert!(
            (a as f32 / down as f32 - 2.0).abs() < 0.15,
            "октава вниз: {a} → {down}"
        );
    }

    fn drum_fixture() -> PathBuf {
        static N: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
        let n = N.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let dir = std::env::temp_dir().join(format!("orfey-drums-{}-{n}", std::process::id()));
        std::fs::create_dir_all(dir.join("s")).unwrap();
        std::fs::create_dir_all(dir.join("maps")).unwrap();
        let write = |name: &str, hz: f32, secs: f32| {
            let spec = hound::WavSpec {
                channels: 1,
                sample_rate: 48_000,
                bits_per_sample: 16,
                sample_format: hound::SampleFormat::Int,
            };
            let mut w = hound::WavWriter::create(dir.join("s").join(name), spec).unwrap();
            for i in 0..(48_000.0 * secs) as usize {
                w.write_sample(
                    ((i as f32 * hz / 48_000.0 * std::f32::consts::TAU).sin() * 16_000.0) as i16,
                )
                .unwrap();
            }
            w.finalize().unwrap();
        };
        write("ohat.wav", 3_000.0, 1.0);
        write("chat.wav", 5_000.0, 0.2);
        write("kick.wav", 60.0, 1.0);
        write("rel.wav", 2_000.0, 0.1);
        std::fs::write(
            dir.join("maps/hats.sfz"),
            "<group> group=1 off_by=2\n<region> sample=ohat.wav key=$OHAT\n\
            <group> group=2\n<region> sample=chat.wav key=42\n",
        )
        .unwrap();
        std::fs::write(dir.join("kit.sfz"), "#define $OHAT 46\n#define $EXT wav\n<control> default_path=s/\n\
            #include \"maps/hats.sfz\"\n<group> loop_mode=one_shot pitch_keytrack=0\n<region> sample=kick.$EXT lokey=35 hikey=36 pitch_keycenter=36\n\
            <group>\n<region> sample=ohat.wav key=60\n<region> sample=rel.wav key=60 trigger=release\n").unwrap();
        dir.join("kit.sfz")
    }

    #[test]
    fn defines_and_includes_expand() {
        let i = load(&drum_fixture()).unwrap();
        assert!(
            i.zones
                .iter()
                .any(|z| z.lo == 46 && z.group == 1 && z.off_by == 2),
            "#define в #include не раскрылся"
        );
        assert!(i.zones.iter().any(|z| z.one_shot && z.keytrack == 0.0));
        assert!(i.zones.iter().any(|z| z.on_release));
    }

    #[test]
    fn midline_include_with_scoped_defines() {
        let dir = std::env::temp_dir().join(format!("orfey-midinc-{}", std::process::id()));
        std::fs::create_dir_all(dir.join("Data")).unwrap();
        std::fs::write(dir.join("Data/v1.txt"), "#define $VEL v1\n").unwrap();
        std::fs::write(dir.join("Data/v2.txt"), "#define $VEL v2\n").unwrap();
        std::fs::write(
            dir.join("Data/reg.txt"),
            "//Notes\n<region> sample=C4$VEL.wav key=60\n",
        )
        .unwrap();
        std::fs::write(
            dir.join("p.sfz"),
            "<group> #include \"Data/v1.txt\" lovel=1 hivel=63 #include \"Data/reg.txt\"\n\
            <group> #include \"Data/v2.txt\" lovel=64 hivel=127 #include \"Data/reg.txt\"\n",
        )
        .unwrap();
        let text = preprocess(&dir.join("p.sfz")).unwrap();
        let _ = std::fs::remove_dir_all(&dir);
        assert!(
            !text.contains("#include") && !text.contains("$VEL"),
            "{text}"
        );
        let a = text.find("C4v1.wav").expect("слой 1");
        let b = text.find("C4v2.wav").expect("слой 2");
        assert!(
            text.find("hivel=63").unwrap() < a
                && a < text.find("lovel=64").unwrap()
                && text.find("lovel=64").unwrap() < b,
            "{text}"
        );
    }

    #[test]
    fn closed_hat_chokes_the_open_one() {
        let mut o = engine(&drum_fixture());
        o.note_on(46, 110);
        let (mut l, mut r) = (vec![0.0f32; 2_400], vec![0.0f32; 2_400]);
        o.render(&mut l, &mut r);
        o.note_on(42, 110);
        let (mut a, mut b) = (vec![0.0f32; 19_200], vec![0.0f32; 19_200]);
        o.render(&mut a, &mut b);
        assert!(
            rms(&a[12_000..]) < 1e-3,
            "открытый хэт звучит после закрытого: {}",
            rms(&a[12_000..])
        );
    }

    #[test]
    fn one_shot_ignores_note_off_and_drum_keeps_pitch() {
        let mut o = engine(&drum_fixture());
        o.note_on(35, 110);
        o.note_off(35);
        let (mut l, mut r) = (vec![0.0f32; 24_000], vec![0.0f32; 24_000]);
        o.render(&mut l, &mut r);
        assert!(rms(&l[20_000..]) > 0.01, "бочка оборвалась на отпускании");
        o.kill();
        let a = zc(&play(&mut o, 35, 100));
        let b = zc(&play(&mut o, 36, 100));
        assert_eq!(a, b, "барабан сменил высоту");
    }

    #[test]
    fn release_sample_sounds_on_note_off() {
        let mut o = engine(&drum_fixture());
        o.note_on(60, 100);
        let (mut l, mut r) = (vec![0.0f32; 4_800], vec![0.0f32; 4_800]);
        o.render(&mut l, &mut r);
        o.note_off(60);
        assert!(
            o.voices
                .iter()
                .any(|v| v.on && o.inst.as_ref().unwrap().zones[v.zone].on_release),
            "звук отпускания не завёлся"
        );
    }

    #[test]
    #[ignore = "Load all instruments from large sample libraries"]
    fn orfey_scan() {
        let mut bad = Vec::new();
        for (i, p) in files().iter().enumerate() {
            let t = std::time::Instant::now();
            match load(p) {
                Ok(inst) => eprintln!(
                    "ОРФЕЙ\t{i}\t{}\tзон {}\t{:.1} с",
                    label_of(p),
                    inst.zones.len(),
                    t.elapsed().as_secs_f32()
                ),
                Err(e) => bad.push(format!("{}: {e}", p.display())),
            }
        }
        assert!(bad.is_empty(), "не грузятся:\n{}", bad.join("\n"));
    }

    #[test]
    fn explicit_profile_and_installed_orchestra_take_priority_over_legacy() {
        let job = crate::daw::deliver::Scratch::beside(&std::env::temp_dir().join("collections"))
            .unwrap();
        let root = &job.0;
        let legacy = root.join("old");
        std::fs::create_dir(&legacy).unwrap();
        let local = root.join("libraries/VSCO-2-CE");
        assert_eq!(orchestra(root, Some(&legacy)), legacy);
        assert_eq!(orchestra(root, None), local);
        std::fs::create_dir_all(&local).unwrap();
        assert_eq!(orchestra(root, Some(&legacy)), local);
        std::fs::write(root.join("orchestra.path"), legacy.to_str().unwrap()).unwrap();
        assert_eq!(orchestra(root, None), legacy);
    }

    #[test]
    fn library_labels_read_well() {
        assert_eq!(
            label("ViolinEnsSusVib-Quiet"),
            "Скрипки (группа) · Sustain Vib (тихо)"
        );
        assert_eq!(label("Clarinet-KS"), "Кларнет · Keyswitch");
        assert_eq!(label("TimpaniRolls"), "Литавры · Rolls");
        assert_eq!(label("Harp"), "Арфа");
    }
}
