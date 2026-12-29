
use std::collections::HashMap;
use std::sync::{Arc, OnceLock};

use serde_json::Value;

use super::synth;

#[derive(Clone, Debug)]
pub struct Spec {
    pub key: String,
    pub name: String,
    pub group: String,
    pub order: i32,
    pub unit: String,
    pub log: bool,
    pub hidden: bool,
    pub button: bool,
    pub menu: Vec<(f32, String)>,
    pub init: f32,
    pub min: f32,
    pub max: f32,
    pub step: f32,
}

impl Spec {
    pub fn automatable(&self) -> bool {
        !self.hidden && self.menu.is_empty() && !self.button && self.max > self.min
    }

    pub fn normalized(&self, value: f32) -> f32 {
        let value = value.clamp(self.min, self.max);
        if self.log && self.min > 0.0 {
            (value / self.min).ln() / (self.max / self.min).ln()
        } else {
            (value - self.min) / (self.max - self.min)
        }
    }

    pub fn denormalize(&self, t: f32) -> f32 {
        if self.log && self.min > 0.0 {
            self.min * (self.max / self.min).powf(t)
        } else {
            self.min + (self.max - self.min) * t
        }
    }
}

pub const NATIVE: [(&str, &str); 9] = [
    ("sirin", "Сейрен"),
    ("sylph", "Аура"),
    ("nyx", "Никта"),
    ("udar", "Кротос"),
    ("pixel", "Талос"),
    ("razlom", "Тартар"),
    ("kislota", "Оксис"),
    ("ansambl", "Лира"),
    ("orfey", "Орфей"),
];

pub fn owns(id: &str) -> bool {
    NATIVE.iter().any(|(key, _)| *key == id)
}

pub fn is_native(id: &str) -> bool {
    owns(id)
}

pub fn title(id: &str) -> &'static str {
    NATIVE
        .iter()
        .find(|(key, _)| *key == id)
        .map(|(_, name)| *name)
        .unwrap_or("инструмент")
}

pub fn prepare(_id: &str) {}

pub fn initial_patch(id: &str) -> Value {
    let first = super::forge::presets::of(id)
        .into_iter()
        .next()
        .map(|(_, kv)| kv)
        .unwrap_or_default();
    Value::Object(
        first
            .into_iter()
            .map(|(k, v)| (k, serde_json::json!(v)))
            .collect(),
    )
}

pub fn specs(id: &str) -> Arc<Vec<Spec>> {
    if is_forge(id) {
        forge_specs_for(id)
    } else {
        Arc::new(Vec::new())
    }
}

pub fn is_forge(id: &str) -> bool {
    super::forge::presets::IDS.contains(&id)
}

fn forge_specs_for(id: &str) -> Arc<Vec<Spec>> {
    if let Some(own) = super::forge::own::specs(id) {
        static OWN: OnceLock<std::sync::Mutex<HashMap<String, Arc<Vec<Spec>>>>> = OnceLock::new();
        let mut cache = OWN
            .get_or_init(Default::default)
            .lock()
            .unwrap_or_else(|e| e.into_inner());
        return cache
            .entry(id.to_string())
            .or_insert_with(|| {
                Arc::new(
                    own.iter()
                        .chain(super::forge::fx::specs().iter())
                        .enumerate()
                        .map(|(i, p)| to_spec(i, p))
                        .collect(),
                )
            })
            .clone();
    }
    if id == "razlom" {
        static T: OnceLock<Arc<Vec<Spec>>> = OnceLock::new();
        return T
            .get_or_init(|| {
                Arc::new(
                    super::forge::tartar::specs()
                        .iter()
                        .enumerate()
                        .map(|(i, p)| to_spec(i, p))
                        .collect(),
                )
            })
            .clone();
    }
    forge_specs()
}

fn to_spec(i: usize, p: &super::forge::patch::P) -> Spec {
    Spec {
        key: p.key.clone(),
        name: p.name.clone(),
        group: p.group.clone(),
        order: i as i32,
        unit: p.unit.to_string(),
        log: p.log,
        hidden: p.group.starts_with('~'),
        button: false,
        menu: p
            .menu
            .iter()
            .enumerate()
            .map(|(k, n)| (k as f32, n.clone()))
            .collect(),
        init: p.def,
        min: p.min,
        max: p.max,
        step: if p.menu.is_empty() { 0.001 } else { 1.0 },
    }
}

fn forge_specs() -> Arc<Vec<Spec>> {
    static S: OnceLock<Arc<Vec<Spec>>> = OnceLock::new();
    S.get_or_init(|| {
        use super::forge::{fx, patch};
        let list = patch::specs()
            .iter()
            .chain(fx::specs().iter())
            .chain(fx::specs_bus2().iter())
            .enumerate()
            .map(|(i, p)| Spec {
                key: p.key.clone(),
                name: p.name.clone(),
                group: p.group.clone(),
                order: i as i32,
                unit: p.unit.to_string(),
                log: p.log,
                hidden: p.group.starts_with('~'),
                button: false,
                menu: p
                    .menu
                    .iter()
                    .enumerate()
                    .map(|(k, n)| (k as f32, n.clone()))
                    .collect(),
                init: p.def,
                min: p.min,
                max: p.max,
                step: if p.menu.is_empty() { 0.001 } else { 1.0 },
            })
            .collect();
        Arc::new(list)
    })
    .clone()
}

#[cfg(test)]
pub static PROF: [std::sync::atomic::AtomicU64; 5] =
    [const { std::sync::atomic::AtomicU64::new(0) }; 5];

struct ForgeRt {
    bank: Option<Arc<super::forge::patch::linked::Bank>>,
    own: Option<Box<dyn super::forge::own::Own>>,
    synth: super::forge::voice::Synth,
    chain: super::forge::fx::Chain,
    chain2: super::forge::fx::Chain,
    chain3: Option<Box<super::forge::fx::Chain>>,
    dirty: bool,
    block: Box<super::forge::voice::Block>,
}

pub fn effect_specs() -> &'static [Spec] {
    effect_list().as_slice()
}

pub fn presets(id: &str) -> Vec<(String, Value)> {
    if is_forge(id) {
        return super::forge::presets::of(id)
            .into_iter()
            .map(|(name, kv)| {
                (
                    name,
                    Value::Object(
                        kv.into_iter()
                            .map(|(k, v)| (k, serde_json::json!(v)))
                            .collect(),
                    ),
                )
            })
            .collect();
    }
    Vec::new()
}

pub fn forge_catalog() -> Value {
    let mut devices = serde_json::Map::new();
    for (id, name) in NATIVE {
        let params: Vec<_> = specs(id).iter().map(|sp| serde_json::json!({
            "id":sp.key,"group":sp.group,"name":sp.name,"min":sp.min,"max":sp.max,
            "default":sp.init,"unit":sp.unit,"menu":sp.menu,"hidden":sp.hidden,"step":sp.step
        })).collect();
        let bank: serde_json::Map<String, Value> = presets(id).into_iter().collect();
        devices.insert(
            id.into(),
            serde_json::json!({"name":name,"params":params,"presets":bank}),
        );
    }
    Value::Object(devices)
}

pub fn sirin_curve(bank: f32, position: f32, warp: f32) -> String {
    use std::fmt::Write;
    let data = synth::sirin_samples();
    let frame = position.clamp(0.0, 1.0) * 7.0;
    let a = frame.floor() as usize;
    let b = (a + 1).min(7);
    let start = bank.clamp(0.0, 7.0) as usize * 8;
    let lookup = |frame: usize, sample: usize| data[(start + frame) * 8 * 2048 + sample];
    let mut path = String::new();
    for i in 0..=192 {
        let phase = i as f32 / 192.0;
        let warped = phase + warp * phase * (1.0 - phase);
        let at = warped * 2048.0;
        let sample = at.floor() as usize % 2048;
        let next = (sample + 1) % 2048;
        let mix = |a: f32, b: f32, x: f32| a + (b - a) * x;
        let read = |frame| mix(lookup(frame, sample), lookup(frame, next), at.fract());
        let y = 50.0 - 39.0 * mix(read(a), read(b), frame.fract());
        let _ = write!(
            path,
            "{} {:.2} {y:.2} ",
            if i == 0 { "M" } else { "L" },
            phase * 320.0
        );
    }
    path
}

pub fn forge_curve(table: f32, position: f32, warp: f32, amount: f32) -> String {
    use super::forge::{osc::Warp, table as wt};
    use std::fmt::Write;
    let name = wt::NAMES
        .get(table.round().max(0.0) as usize)
        .map(|(n, _)| *n)
        .unwrap_or("analog");
    let t = wt::get(name);
    let w = Warp::from_index(warp);
    let mut path = String::new();
    if matches!(w, Warp::Off | Warp::Rm) {
        for (i, sample) in t.frame_curve(position, 193).iter().enumerate() {
            let y = 50.0 - 39.0 * sample;
            let _ = write!(
                path,
                "{} {:.2} {y:.2} ",
                if i == 0 { "M" } else { "L" },
                i as f32 / 192.0 * 320.0
            );
        }
        return path;
    }
    for i in 0..=192 {
        let phase = i as f32 / 192.0;
        let (ph, _) = match w {
            Warp::Fm => (
                (phase + amount * 0.3 * (phase * std::f32::consts::TAU).sin()).rem_euclid(1.0),
                1.0,
            ),
            Warp::Off | Warp::Rm => (phase, 1.0),
            _ => w.apply(phase, amount),
        };
        let y = 50.0 - 39.0 * t.sample(ph, position, 0);
        let _ = write!(
            path,
            "{} {:.2} {y:.2} ",
            if i == 0 { "M" } else { "L" },
            phase * 320.0
        );
    }
    path
}

pub fn razlom_curve(bank: f32, position: f32, warp: f32) -> String {
    sirin_curve(bank, position, warp)
}

pub struct Rack {
    id: String,
    specs: Arc<Vec<Spec>>,
    base: HashMap<String, f32>,
    live: HashMap<String, f32>,
    automated: Vec<(String, f32)>,
    bpm: f32,
    beat: f64,
    transport_set: bool,
    forge: Box<ForgeRt>,
    pub channel: usize,
}

impl Rack {
    pub fn new(id: &str, sr: u32, params: &[(String, f32)]) -> Option<Self> {
        if !owns(id) || !is_forge(id) {
            return None;
        }
        use super::forge::{fx, patch, voice};
        let mut synth = voice::Synth::new(patch::Patch::from_map(&patch::values(&[])), sr);
        let bank = if id == "sirin" {
            if let Some(key) = patch::linked::id(params) {
                let bank = patch::linked::read(&super::model::music_root().join("seiren"), &key)
                    .map_err(|e| eprintln!("Сайрен: {e}"))
                    .ok()?;
                synth.prepare_layers(&bank);
                Some(bank)
            } else {
                None
            }
        } else {
            None
        };
        let mut rack = Self {
            id: id.to_string(),
            specs: specs(id),
            base: HashMap::new(),
            live: HashMap::new(),
            automated: Vec::new(),
            bpm: 120.0,
            beat: 0.0,
            transport_set: false,
            channel: usize::MAX,
            forge: Box::new(ForgeRt {
                own: super::forge::own::make(id, sr),
                synth,
                bank,
                chain: fx::Chain::new(sr),
                chain2: fx::Chain::bus2(sr),
                chain3: (id == "sirin").then(|| Box::new(fx::Chain::bus3(sr))),
                dirty: true,
                block: voice::Block::new(),
            }),
        };
        rack.set_params(params);
        Some(rack)
    }

    pub fn set_params(&mut self, params: &[(String, f32)]) {
        self.automated.clear();
        self.base.clear();
        for spec in self.specs.iter() {
            let value = params
                .iter()
                .find(|(key, _)| key == &spec.key)
                .map(|(_, v)| *v)
                .unwrap_or(spec.init);
            self.base
                .insert(spec.key.clone(), value.clamp(spec.min, spec.max));
        }
        self.live.clone_from(&self.base);
        self.forge.dirty = true;
        if !self.base.contains_key("glide") {
            let glide = params
                .iter()
                .find(|(key, _)| key == "glide")
                .map(|(_, v)| *v)
                .unwrap_or(0.0)
                .clamp(0.0, 4.0);
            self.base.insert("glide".into(), glide);
            self.live.insert("glide".into(), glide);
        }
    }

    pub fn automate(&mut self, id: &str, key: &str, amount: f32) {
        if self.id != id {
            return;
        }
        let Some(spec) = self.specs.iter().find(|s| s.key == key && s.automatable()) else {
            return;
        };
        if !self.automated.iter().any(|(k, _)| k == key) {
            self.automated.push((
                key.to_string(),
                self.live.get(key).copied().unwrap_or(spec.init),
            ));
        }
        self.live
            .insert(key.to_string(), spec.denormalize(amount.clamp(0.0, 1.0)));
        self.forge.dirty = true;
    }

    pub fn reset_automation(&mut self) {
        while let Some((key, value)) = self.automated.pop() {
            self.live.insert(key, value);
            self.forge.dirty = true;
        }
    }

    fn apply(id: &str, live: &HashMap<String, f32>, f: &mut ForgeRt) {
        use super::forge::patch;
        let raw: Vec<(String, f32)> = live.iter().map(|(k, v)| (k.clone(), *v)).collect();
        let kv = super::forge::presets::engine_kv(id, &raw);
        match &mut f.own {
            Some(own) => own.set(live),
            None => {
                let mut patch = patch::Patch::from_map(&patch::values(&kv));
                patch.bank = f.bank.clone();
                if let Some(buf) = f.bank.as_ref().and_then(|b| b.noise.clone()) {
                    patch.noise_buf = Some(buf);
                }
                f.synth.set_patch(patch);
            }
        }
        f.chain.set(&kv);
        f.chain2.set(&kv);
        if let Some(chain) = &mut f.chain3 {
            chain.set(&kv);
        }
        f.dirty = false;
    }

    pub fn note_on(&mut self, key: u8, vel: u8) {
        self.note_on_x(key, vel, &crate::daw::model::NoteX::default());
    }

    pub fn note_on_x(&mut self, key: u8, vel: u8, x: &crate::daw::model::NoteX) {
        let f = &mut self.forge;
        if f.dirty {
            Self::apply(&self.id, &self.live, f);
        }
        match &mut f.own {
            Some(own) => own.note_on(key, vel),
            None => f.synth.note_on_x(key, vel, x),
        }
    }

    pub fn note_off(&mut self, key: u8) {
        if let Some(own) = &mut self.forge.own {
            own.note_off(key);
        }
        self.forge.synth.note_off(key);
    }

    pub fn all_off(&mut self) {
        if let Some(own) = &mut self.forge.own {
            own.all_off();
        }
        self.forge.synth.all_off();
    }

    pub fn kill(&mut self) {
        if let Some(own) = &mut self.forge.own {
            own.kill();
        }
        self.forge.synth.kill();
    }

    pub fn set_transport(&mut self, bpm: f32, beat: f64) {
        self.bpm = bpm.max(20.0);
        self.beat = beat.max(0.0);
        self.transport_set = true;
    }

    pub fn render(&mut self, left: &mut [f32], right: &mut [f32]) {
        left.fill(0.0);
        right.fill(0.0);
        {
            let f = &mut self.forge;
            #[cfg(test)]
            let t0 = std::time::Instant::now();
            if f.dirty {
                Self::apply(&self.id, &self.live, f);
                #[cfg(test)]
                PROF[0].fetch_add(
                    t0.elapsed().as_nanos() as u64,
                    std::sync::atomic::Ordering::Relaxed,
                );
            }
            f.synth.bpm = self.bpm;
            match &mut f.own {
                Some(own) => {
                    own.set_bpm(self.bpm);
                    own.render(left, right);
                    f.chain.process(left, right, self.bpm);
                }
                None => {
                    if self.transport_set {
                        f.synth.set_clock(self.beat * 60.0 / f64::from(self.bpm));
                    }
                    use super::forge::voice::{BLOCK_MAX, SUB};
                    let bus2 = f.synth.uses_bus2();
                    let blk = &mut f.block;
                    for (bl, br) in left.chunks_mut(BLOCK_MAX).zip(right.chunks_mut(BLOCK_MAX)) {
                        #[cfg(test)]
                        let t1 = std::time::Instant::now();
                        f.synth.render_block(bl.len(), bus2, blk);
                        #[cfg(test)]
                        PROF[3].fetch_add(1, std::sync::atomic::Ordering::Relaxed);
                        #[cfg(test)]
                        PROF[4].fetch_add(bl.len() as u64, std::sync::atomic::Ordering::Relaxed);
                        #[cfg(test)]
                        PROF[1].fetch_add(
                            t1.elapsed().as_nanos() as u64,
                            std::sync::atomic::Ordering::Relaxed,
                        );
                        #[cfg(test)]
                        let t2 = std::time::Instant::now();
                        for (j, (l, r)) in bl.chunks_mut(SUB).zip(br.chunks_mut(SUB)).enumerate() {
                            let (a, n) = (j * SUB, l.len());
                            l.copy_from_slice(&blk.l[a..a + n]);
                            r.copy_from_slice(&blk.r[a..a + n]);
                            if let (true, Some(chain)) =
                                (f.synth.patch.send_active[1], &mut f.chain3)
                            {
                                chain.set_mod(&blk.fx[j]);
                                chain.process(
                                    &mut blk.b3l[a..a + n],
                                    &mut blk.b3r[a..a + n],
                                    self.bpm,
                                );
                                let gain = f.synth.patch.send_gain[1];
                                for i in 0..n {
                                    l[i] += gain * blk.b3l[a + i];
                                    r[i] += gain * blk.b3r[a + i];
                                }
                            }
                            if bus2 {
                                if f.synth.patch.send_active[0] {
                                    f.chain2.set_mod(&blk.fx[j]);
                                } else {
                                    f.chain2.set_legacy_mod(&blk.fx[j]);
                                }
                                f.chain2.process(
                                    &mut blk.b2l[a..a + n],
                                    &mut blk.b2r[a..a + n],
                                    self.bpm,
                                );
                                for i in 0..n {
                                    l[i] += f.synth.patch.send_gain[0] * blk.b2l[a + i];
                                    r[i] += f.synth.patch.send_gain[0] * blk.b2r[a + i];
                                }
                            }
                            f.chain.set_mod(&blk.fx[j]);
                            f.chain.process_direct(l, r, &blk.d[a..a + n], self.bpm);
                        }
                        #[cfg(test)]
                        PROF[2].fetch_add(
                            t2.elapsed().as_nanos() as u64,
                            std::sync::atomic::Ordering::Relaxed,
                        );
                    }
                    if self.channel != usize::MAX {
                        super::forge::live::put(self.channel, f.synth.live());
                    }
                }
            }
            self.transport_set = false;
        }
    }
}

fn effect_list() -> &'static Vec<Spec> {
    static LIST: OnceLock<Vec<Spec>> = OnceLock::new();
    LIST.get_or_init(|| {
        parse_controls(include_str!(
            "../../../../../modules/studio/music/ely.lib"
        ))
    })
}

fn parse_controls(src: &str) -> Vec<Spec> {
    let mut out = Vec::new();
    for kind in ["hslider(\"", "vslider(\"", "nentry(\"", "button(\""] {
        let mut rest = src;
        while let Some(at) = rest.find(kind) {
            rest = &rest[at + kind.len()..];
            let Some(quote) = rest.find('"') else { break };
            let label = &rest[..quote];
            let after = &rest[quote + 1..];
            let button = kind.starts_with("button");
            let (init, min, max, step) = if button {
                (0.0, 0.0, 1.0, 1.0)
            } else {
                numbers(after)
            };
            out.push(spec_from(label, init, min, max, step, button));
            rest = after;
        }
    }
    out.sort_by_key(|s| (s.order, s.key.clone()));
    out
}

fn numbers(text: &str) -> (f32, f32, f32, f32) {
    let nums: Vec<f32> = text
        .split(|c: char| !(c.is_ascii_digit() || c == '.' || c == '-'))
        .filter_map(|s| s.parse().ok())
        .take(4)
        .collect();
    if nums.len() >= 4 {
        (nums[0], nums[1], nums[2], nums[3])
    } else {
        (0.0, 0.0, 1.0, 0.001)
    }
}

fn spec_from(label: &str, init: f32, min: f32, max: f32, step: f32, button: bool) -> Spec {
    let key = label.split('[').next().unwrap_or(label).to_string();
    let mut spec = Spec {
        name: key.clone(),
        group: String::new(),
        order: 0,
        unit: String::new(),
        log: false,
        hidden: matches!(key.as_str(), "freq" | "gain" | "gate"),
        button,
        menu: Vec::new(),
        init,
        min,
        max,
        step,
        key,
    };
    let mut rest = label;
    while let Some(start) = rest.find('[') {
        rest = &rest[start + 1..];
        let Some(end) = rest.find(']') else { break };
        let body = &rest[..end];
        rest = &rest[end + 1..];
        if body == "log" {
            spec.log = true;
            continue;
        }
        let Some((tag, value)) = body.split_once(':') else {
            continue;
        };
        match tag {
            "n" => spec.name = value.to_string(),
            "g" => spec.group = value.to_string(),
            "o" => spec.order = value.parse().unwrap_or(0),
            "u" => spec.unit = value.to_string(),
            "hide" => spec.hidden = value != "0",
            "menu" => {
                spec.menu = value
                    .split(';')
                    .enumerate()
                    .filter_map(|(i, item)| {
                        let (k, name) = item.split_once('=')?;
                        Some((
                            k.trim().parse().unwrap_or(i as f32),
                            name.trim().to_string(),
                        ))
                    })
                    .collect();
            }
            _ => {}
        }
    }
    spec
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn factory_presets_match_the_native_parameter_registry() {
        for (id, _) in NATIVE {
            let controls = specs(id);
            let parameters: HashMap<_, _> = controls.iter().map(|p| (p.key.as_str(), p)).collect();
            assert!(!parameters.is_empty());
            assert_eq!(parameters.len(), controls.len(), "дубли ключей {id}");
            for p in controls.iter() {
                assert!((p.min..=p.max).contains(&p.init), "{id} {}", p.key);
            }
            let mut names = std::collections::HashSet::new();
            for (name, values) in presets(id) {
                assert!(names.insert(name.clone()), "{id} {name}");
                for (key, value) in values.as_object().unwrap() {
                    let control = parameters
                        .get(key.as_str())
                        .unwrap_or_else(|| panic!("{id} {name} — нет параметра {key}"));
                    let value = value.as_f64().unwrap() as f32;
                    assert!(
                        (control.min - 1e-5..=control.max + 1e-5).contains(&value),
                        "{id} {name} {key} = {value}"
                    );
                }
            }
        }
    }

    #[test]
    fn every_instrument_is_finite_and_audible() {
        for (id, _) in NATIVE {
            if id == "orfey" && !super::super::forge::rompler::available() {
                continue;
            }
            let mut rack = Rack::new(id, 48_000, &[]).unwrap();
            let key = if id == "orfey" {
                super::super::forge::rompler::center_key(0)
            } else if id == "udar" {
                36
            } else {
                48
            };
            rack.note_on(key, 112);
            let (mut left, mut right) = ([0.0; 64], [0.0; 64]);
            let mut energy = 0.0;
            for _ in 0..180 {
                rack.render(&mut left, &mut right);
                assert!(left.iter().chain(&right).all(|x| x.is_finite()), "{id}");
                energy += left.iter().map(|x| x * x).sum::<f32>();
            }
            assert!(energy > 0.002, "{id} молчит: {energy}");
            assert!(
                specs(id).iter().any(|s| !s.hidden && !s.group.is_empty()),
                "{id}: нет ручек"
            );
        }
    }

    fn render_sirin(params: &[(&str, f32)], total: usize) -> Vec<f32> {
        let owned: Vec<(String, f32)> = params.iter().map(|(k, v)| ((*k).into(), *v)).collect();
        let mut rack = Rack::new("sirin", 48_000, &owned).unwrap();
        rack.note_on(48, 112);
        let mut out = Vec::new();
        let (mut left, mut right) = ([0.0; 64], [0.0; 64]);
        while out.len() < total {
            rack.render(&mut left, &mut right);
            out.extend_from_slice(&left);
        }
        out.truncate(total);
        out
    }

    #[test]
    fn sirin_unison_blend_drops_the_side_voices() {
        let common = [
            ("a_uni", 7.0),
            ("a_det", 1.0),
            ("a_spread", 1.0),
            ("a_pos", 0.7),
            ("b_on", 0.0),
            ("f_type", 5.0),
            ("e1_a", 0.001),
            ("e1_s", 1.0),
            ("e1_d", 2.0),
        ];
        let mut center = common.to_vec();
        center.push(("a_blend", 0.0));
        let mut wide = common.to_vec();
        wide.push(("a_blend", 1.0));
        assert_ne!(
            render_sirin(&center, 8_000),
            render_sirin(&wide, 8_000),
            "смесь унисона не слышна"
        );
    }

    fn render_sylph(params: &[(&str, f32)], total: usize) -> Vec<f32> {
        let owned: Vec<(String, f32)> = params.iter().map(|(k, v)| ((*k).into(), *v)).collect();
        let mut rack = Rack::new("sylph", 48_000, &owned).unwrap();
        rack.note_on(48, 112);
        let mut out = Vec::new();
        let (mut left, mut right) = ([0.0; 64], [0.0; 64]);
        while out.len() < total {
            rack.render(&mut left, &mut right);
            out.extend_from_slice(&left);
        }
        out.truncate(total);
        out
    }

    #[test]
    fn sylph_filter_off_is_not_a_highpass() {
        let off = [("aua_ftype", 4.0), ("aua_cut", 220.0), ("au_chorus", 0.0)];
        let hp = [("aua_ftype", 3.0), ("aua_cut", 220.0), ("au_chorus", 0.0)];
        assert_ne!(
            render_sylph(&off, 6_000),
            render_sylph(&hp, 6_000),
            "выключенный фильтр A звучит как ВЧ"
        );
    }

    #[test]
    fn sylph_second_envelope_opens_filter_b() {
        let common = [
            ("aua_vol", 0.0),
            ("aub_saw", 1.0),
            ("aub_vol", 0.8),
            ("aub_cut", 280.0),
            ("aub_fa", 0.001),
            ("aub_fd", 3.0),
            ("aub_fs", 1.0),
            ("au_chorus", 0.0),
        ];
        let mut still = common.to_vec();
        still.push(("aub_env", 0.0));
        let mut open = common.to_vec();
        open.push(("aub_env", 0.8));
        assert_ne!(
            render_sylph(&still, 6_000),
            render_sylph(&open, 6_000),
            "огибающая не открывает фильтр части B"
        );
    }

    #[test]
    fn sylph_lfo_shape_is_not_always_a_sine() {
        let common = [
            ("aua_cut", 500.0),
            ("aua_lfo_rate", 7.0),
            ("aua_lfo_cut", 1.0),
            ("au_chorus", 0.0),
        ];
        let mut sine = common.to_vec();
        sine.push(("aua_lfo_shape", 0.0));
        let mut square = common.to_vec();
        square.push(("aua_lfo_shape", 2.0));
        assert_ne!(
            render_sylph(&sine, 8_000),
            render_sylph(&square, 8_000),
            "форма LFO Ауры всегда синус"
        );
    }

    #[test]
    fn sylph_unison_is_not_capped_at_four() {
        let four = [("aua_uni", 4.0), ("aua_spread", 1.0), ("au_chorus", 0.0)];
        let six = [("aua_uni", 6.0), ("aua_spread", 1.0), ("au_chorus", 0.0)];
        assert_ne!(
            render_sylph(&four, 8_000),
            render_sylph(&six, 8_000),
            "унисон Ауры обрезан на четырёх голосах"
        );
    }

    #[test]
    fn sylph_second_lfo_trembles() {
        let common = [
            ("aub_saw", 1.0),
            ("aub_vol", 0.8),
            ("aub_lfo_rate", 9.0),
            ("aub_lfo_shape", 2.0),
            ("au_chorus", 0.0),
        ];
        let mut still = common.to_vec();
        still.push(("aub_lfo_amp", 0.0));
        let mut deep = common.to_vec();
        deep.push(("aub_lfo_amp", 0.95));
        assert_ne!(
            render_sylph(&still, 8_000),
            render_sylph(&deep, 8_000),
            "LFO части B не качает громкость"
        );
    }

    fn render_nyx(params: &[(&str, f32)], total: usize) -> Vec<f32> {
        let owned: Vec<(String, f32)> = params.iter().map(|(k, v)| ((*k).into(), *v)).collect();
        let mut rack = Rack::new("nyx", 48_000, &owned).unwrap();
        rack.note_on(60, 110);
        let mut out = Vec::new();
        let (mut left, mut right) = ([0.0; 64], [0.0; 64]);
        while out.len() < total {
            rack.render(&mut left, &mut right);
            out.extend_from_slice(&left);
        }
        out.truncate(total);
        out
    }

    #[test]
    fn nyx_pair_b_detune_changes_the_pitch() {
        let down = [("nx2_level", 0.0), ("nx1_det", -24.0), ("nx1_s", 1.0)];
        let up = [("nx2_level", 0.0), ("nx1_det", 24.0), ("nx1_s", 1.0)];
        assert_ne!(
            render_nyx(&down, 4_000),
            render_nyx(&up, 4_000),
            "расстройка Никты не слышна"
        );
    }

    #[test]
    fn nyx_harmonic_reaches_the_carrier() {
        let pure = [("nx2_level", 0.0), ("nx1_s", 1.0)];
        let bright = [("nx2_level", 0.8), ("nx2_s", 1.0), ("nx1_s", 1.0)];
        assert_ne!(
            render_nyx(&pure, 4_000),
            render_nyx(&bright, 4_000),
            "модулятор Никты не доходит до звучащего"
        );
    }

    #[test]
    fn nyx_pair_b_sustain_is_an_envelope() {
        let die = [
            ("nx2_level", 0.9),
            ("nx2_d", 0.04),
            ("nx2_s", 0.0),
            ("nx1_s", 1.0),
            ("nx1_d", 3.0),
        ];
        let hold = [
            ("nx2_level", 0.9),
            ("nx2_d", 0.04),
            ("nx2_s", 1.0),
            ("nx1_s", 1.0),
            ("nx1_d", 3.0),
        ];
        assert_ne!(
            render_nyx(&die, 8_000),
            render_nyx(&hold, 8_000),
            "удержание модулятора не огибающая"
        );
    }

    #[test]
    #[ignore = "Manual Tartar rack cost measurement"]
    fn rack_cost() {
        use std::sync::atomic::Ordering;
        let (name, kv) = crate::daw::forge::presets::of("razlom")
            .into_iter()
            .find(|(n, _)| n.starts_with("Metalstep"))
            .unwrap();
        for (piece, transport) in [(256usize, false), (256, true), (255, true)] {
            for c in &PROF {
                c.store(0, Ordering::Relaxed);
            }
            let mut rack = Rack::new("razlom", 48_000, &kv).unwrap();
            if piece == 255 {
                for k in [48, 55, 60, 64] {
                    rack.note_on(k, 100);
                }
            } else {
                rack.note_on(36, 110);
            }
            let (mut l, mut r) = (vec![0f32; piece], vec![0f32; piece]);
            let total = 48_000 * 2;
            let t = std::time::Instant::now();
            let mut done = 0;
            while done < total {
                if transport {
                    rack.set_transport(140.0, done as f64 / 48_000.0 * 140.0 / 60.0);
                }
                rack.render(&mut l, &mut r);
                done += piece;
            }
            let ms = t.elapsed().as_secs_f64() * 1000.0 / 2.0;
            let p: Vec<f64> = PROF
                .iter()
                .map(|c| c.load(Ordering::Relaxed) as f64 / 2e6)
                .collect();
            eprintln!(
                "СТОЙКА {name} кусок {piece} транспорт {transport}: {ms:.0} мс/с (патч {:.0}, голоса {:.0}, эффекты {:.0})",
                p[0], p[1], p[2]
            );
        }
    }

    fn render_kislota(params: &[(&str, f32)], notes: &[u8], total: usize) -> Vec<f32> {
        let owned: Vec<(String, f32)> = params.iter().map(|(k, v)| ((*k).into(), *v)).collect();
        let mut rack = Rack::new("kislota", 48_000, &owned).unwrap();
        for note in notes {
            rack.note_on(*note, 110);
        }
        let mut out = Vec::new();
        let (mut left, mut right) = ([0.0; 64], [0.0; 64]);
        while out.len() < total {
            rack.render(&mut left, &mut right);
            out.extend_from_slice(&left);
        }
        out.truncate(total);
        out
    }

    #[test]
    fn kislota_accent_is_loud_not_only_a_filter() {
        let common = [
            ("ox_env", 0.0),
            ("ox_cut", 2400.0),
            ("ox_res", 0.2),
            ("ox_decay", 0.45),
            ("ox_drive", 0.1),
            ("ox_sub", 0.2),
        ];
        let mut soft = common.to_vec();
        soft.push(("ox_accent", 0.0));
        let mut hard = common.to_vec();
        hard.push(("ox_accent", 1.0));
        assert_ne!(
            render_kislota(&soft, &[40], 4_000),
            render_kislota(&hard, &[40], 4_000),
            "акцент Оксиса не меняет громкость"
        );
    }

    #[test]
    fn kislota_holds_one_note() {
        let params = [
            ("ox_env", 0.0),
            ("ox_cut", 3000.0),
            ("ox_res", 0.1),
            ("ox_decay", 0.6),
            ("ox_accent", 0.4),
            ("ox_sub", 0.2),
        ];
        let stacked = render_kislota(&params, &[36, 72], 3_000);
        let single = render_kislota(&params, &[72], 3_000);
        let rms = |xs: &[f32]| (xs.iter().map(|x| x * x).sum::<f32>() / xs.len() as f32).sqrt();
        let ratio = rms(&stacked) / rms(&single).max(1e-6);
        assert!(ratio < 1.4, "две ноты без снятия звучат вместе: {ratio}");
    }

    fn render_ansambl(params: &[(&str, f32)], total: usize) -> Vec<f32> {
        let owned: Vec<(String, f32)> = params.iter().map(|(k, v)| ((*k).into(), *v)).collect();
        let mut rack = Rack::new("ansambl", 48_000, &owned).unwrap();
        rack.note_on(60, 100);
        let mut out = Vec::new();
        let (mut left, mut right) = ([0.0; 64], [0.0; 64]);
        while out.len() < total {
            rack.render(&mut left, &mut right);
            out.extend_from_slice(&left);
        }
        out.truncate(total);
        out
    }

    #[test]
    fn ansambl_chorus_moves_the_ensemble() {
        let common = [
            ("ly_model", 3.0),
            ("ly_ens", 3.0),
            ("ly_det", 8.0),
            ("ly_width", 0.3),
            ("ly_low", 0.0),
        ];
        let mut dry = common.to_vec();
        dry.push(("ly_chorus", 0.0));
        let mut wet = common.to_vec();
        wet.push(("ly_chorus", 1.0));
        assert_ne!(
            render_ansambl(&dry, 12_000),
            render_ansambl(&wet, 12_000),
            "хор Лиры не двигает звук"
        );
    }

    #[test]
    fn ansambl_lower_octave_is_heard() {
        let common = [("ly_model", 3.0), ("ly_chorus", 0.0), ("ly_det", 4.0)];
        let mut thin = common.to_vec();
        thin.push(("ly_low", 0.0));
        let mut deep = common.to_vec();
        deep.push(("ly_low", 1.0));
        assert_ne!(
            render_ansambl(&thin, 4_000),
            render_ansambl(&deep, 4_000),
            "нижняя октава Лиры не слышна"
        );
    }

    fn render_udar(params: &[(&str, f32)], note: u8, total: usize, right: bool) -> Vec<f32> {
        let owned: Vec<(String, f32)> = params.iter().map(|(k, v)| ((*k).into(), *v)).collect();
        let mut rack = Rack::new("udar", 48_000, &owned).unwrap();
        rack.note_on(note, 112);
        let mut out = Vec::new();
        let (mut left, mut right_ch) = ([0.0; 64], [0.0; 64]);
        while out.len() < total {
            rack.render(&mut left, &mut right_ch);
            out.extend_from_slice(if right { &right_ch } else { &left });
        }
        out.truncate(total);
        out
    }

    #[test]
    fn udar_hat_color_is_not_the_same_noise() {
        let dark = render_udar(&[("chat_tone", 0.1)], 42, 3_000, false);
        let bright = render_udar(&[("chat_tone", 0.95)], 42, 3_000, false);
        assert_ne!(dark, bright, "окраска хэта Кротоса не слышна");
    }

    #[test]
    fn udar_crash_length_follows_the_cymbal_knob() {
        let short = render_udar(&[("crash_decay", 0.25)], 49, 6_000, false);
        let long = render_udar(&[("crash_decay", 2.4)], 49, 6_000, false);
        assert_ne!(short, long, "тарелка Кротоса не слушает длину");
    }

    #[test]
    fn udar_kick_harmonic_reaches_the_body() {
        let plain = render_udar(
            &[("kick_punch", 0.0), ("kick_decay", 0.4)],
            36,
            3_000,
            false,
        );
        let body = render_udar(
            &[("kick_punch", 1.0), ("kick_decay", 0.4)],
            36,
            3_000,
            false,
        );
        assert_ne!(plain, body, "гармоника бочки не звучит");
    }

    #[test]
    fn udar_snare_wires_brighten_the_noise() {
        let dull = render_udar(&[("snare_tone", 0.05)], 38, 3_000, false);
        let bright = render_udar(&[("snare_tone", 0.95)], 38, 3_000, false);
        assert_ne!(dull, bright, "пружины малого не слышны");
    }

    #[test]
    fn udar_hats_are_not_only_on_the_left() {
        let right = render_udar(&[], 42, 2_000, true);
        let energy = right.iter().map(|x| x * x).sum::<f32>();
        assert!(
            energy > 0.01,
            "хэт сидит только слева, энергия справа {energy}"
        );
    }
}
