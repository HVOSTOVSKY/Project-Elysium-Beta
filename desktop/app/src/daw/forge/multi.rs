
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex, OnceLock};

pub const SLOTS: usize = 4;

#[derive(Clone, Copy, Debug, PartialEq)]
pub enum LoopMode {
    None,
    OneShot,
    Loop,
}

#[derive(Clone)]
pub struct Region {
    pub lo: u8,
    pub hi: u8,
    pub lovel: u8,
    pub hivel: u8,
    pub center: f32,
    pub gain: f32,
    pub sr: f32,
    pub data: Arc<Vec<f32>>,
    pub offset: usize,
    pub mode: LoopMode,
    pub loop_start: usize,
    pub loop_end: usize,
}

#[derive(Clone, Default)]
pub struct Multi {
    pub regions: Vec<Region>,
}

impl Multi {
    pub fn pick(&self, key: u8, vel: u8) -> Option<&Region> {
        self.regions
            .iter()
            .find(|r| key >= r.lo && key <= r.hi && vel >= r.lovel && vel <= r.hivel)
            .or_else(|| {
                self.regions
                    .iter()
                    .filter(|r| vel >= r.lovel && vel <= r.hivel)
                    .min_by_key(|r| (r.center as i32 - key as i32).abs())
            })
    }
}

pub(super) fn note(v: &str) -> Option<u8> {
    if let Ok(n) = v.parse::<i32>() {
        return Some(n.clamp(0, 127) as u8);
    }
    let v = v.to_lowercase();
    let mut ch = v.chars();
    let base = match ch.next()? {
        'c' => 0,
        'd' => 2,
        'e' => 4,
        'f' => 5,
        'g' => 7,
        'a' => 9,
        'b' => 11,
        _ => return None,
    };
    let rest: String = ch.collect();
    let (acc, oct) = if let Some(r) = rest.strip_prefix('#') {
        (1, r)
    } else if let Some(r) = rest.strip_prefix('b') {
        (-1, r)
    } else {
        (0, rest.as_str())
    };
    let o: i32 = oct.parse().ok()?;
    Some(((o + 1) * 12 + base + acc).clamp(0, 127) as u8)
}

pub(super) fn parse(text: &str) -> Vec<(String, Vec<(String, String)>)> {
    let mut out: Vec<(String, Vec<(String, String)>)> = Vec::new();
    for raw in text.lines() {
        let line = raw.split("//").next().unwrap_or("").trim();
        if line.is_empty() {
            continue;
        }
        let mut rest = line;
        while !rest.is_empty() {
            if let Some(r) = rest.strip_prefix('<') {
                let end = r.find('>').unwrap_or(r.len());
                out.push((r[..end].to_string(), Vec::new()));
                rest = r.get(end + 1..).unwrap_or("").trim_start();
                continue;
            }
            let Some(eq) = rest.find('=') else { break };
            let key = rest[..eq].trim().to_string();
            let after = &rest[eq + 1..];
            let spaced = matches!(
                key.as_str(),
                "sample"
                    | "default_path"
                    | "sw_label"
                    | "group_label"
                    | "master_label"
                    | "region_label"
            );
            let (val, next) = if spaced {
                let mut cut = after.len();
                for (i, _) in after.match_indices(' ') {
                    let tail = &after[i + 1..];
                    if let Some(e) = tail.find('=')
                        && !tail[..e].contains(' ')
                        && !tail[..e].is_empty()
                    {
                        cut = i;
                        break;
                    }
                }
                (after[..cut].trim().to_string(), &after[cut..])
            } else {
                let end = after.find(char::is_whitespace).unwrap_or(after.len());
                (after[..end].to_string(), &after[end..])
            };
            if out.is_empty() {
                out.push(("global".into(), Vec::new()));
            }
            if let Some(last) = out.last_mut() {
                last.1.push((key, val));
            }
            rest = next.trim_start();
        }
    }
    out
}

pub fn load(sfz: &Path) -> Result<Multi, String> {
    load_inner(sfz, None, None)
}

pub fn load_linked(sfz: &Path, root: &Path, embedded: Option<&str>) -> Result<Multi, String> {
    load_inner(sfz, Some(root), embedded)
}

fn load_inner(sfz: &Path, root: Option<&Path>, embedded: Option<&str>) -> Result<Multi, String> {
    let mut budget = 80_000_000usize;
    let text = match embedded {
        Some(s) => s.to_owned(),
        None => std::fs::read_to_string(sfz).map_err(|e| e.to_string())?,
    };
    let dir = sfz.parent().map(Path::to_path_buf).unwrap_or_default();
    let mut default_path = PathBuf::new();
    let mut global: HashMap<String, String> = HashMap::new();
    let mut group: HashMap<String, String> = HashMap::new();
    let mut cache: HashMap<PathBuf, (u32, Arc<Vec<f32>>)> = HashMap::new();
    let mut regions = Vec::new();
    for (head, ops) in parse(&text) {
        match head.as_str() {
            "control" => {
                for (k, v) in &ops {
                    if k == "default_path" {
                        default_path = PathBuf::from(v.replace('\\', "/"));
                    }
                }
            }
            "global" | "master" => {
                global = ops.into_iter().collect();
                group.clear();
            }
            "group" => group = ops.into_iter().collect(),
            "region" => {
                let mut op = global.clone();
                op.extend(group.clone());
                op.extend(ops);
                let Some(sample) = op.get("sample") else {
                    continue;
                };
                let path = dir.join(&default_path).join(sample.replace('\\', "/"));
                let path = if let Some(root) = root {
                    let real = path.canonicalize().map_err(|e| e.to_string())?;
                    if !real.starts_with(root)
                        || !real.is_file()
                        || cache.len() > 512
                        || !real.extension().is_some_and(|e| {
                            matches!(
                                e.to_str().unwrap_or("").to_ascii_lowercase().as_str(),
                                "flac" | "wav" | "aif" | "aiff"
                            )
                        })
                    {
                        return Err("Неверный ресурс SFZ".into());
                    }
                    real
                } else {
                    path
                };
                let (sr, data) = match cache.get(&path) {
                    Some(x) => x.clone(),
                    None => {
                        let (sr, v) = if root.is_some() {
                            super::audio::decode_linked(&path, None)?
                        } else {
                            super::audio::decode(&path, None)?
                        };
                        if root.is_some() {
                            budget = budget.checked_sub(v.len()).ok_or("Слишком большой SFZ")?;
                        }
                        let got = (sr, Arc::new(v));
                        cache.insert(path.clone(), got.clone());
                        got
                    }
                };
                let num =
                    |k: &str, d: f32| op.get(k).and_then(|v| v.parse::<f32>().ok()).unwrap_or(d);
                let key = op.get("key").and_then(|v| note(v));
                let lo = op.get("lokey").and_then(|v| note(v)).or(key).unwrap_or(0);
                let hi = op.get("hikey").and_then(|v| note(v)).or(key).unwrap_or(127);
                let center = op
                    .get("pitch_keycenter")
                    .and_then(|v| note(v))
                    .or(key)
                    .unwrap_or(60) as f32
                    - num("transpose", 0.0)
                    - num("tune", 0.0) / 100.0;
                let mode = match op.get("loop_mode").map(String::as_str) {
                    Some("loop_continuous") | Some("loop_sustain") => LoopMode::Loop,
                    Some("one_shot") => LoopMode::OneShot,
                    _ => LoopMode::None,
                };
                let len = data.len();
                regions.push(Region {
                    lo,
                    hi,
                    lovel: num("lovel", 1.0) as u8,
                    hivel: num("hivel", 127.0) as u8,
                    center,
                    gain: 10f32.powf(num("volume", 0.0) / 20.0),
                    sr: sr as f32,
                    offset: (num("offset", 0.0) as usize).min(len.saturating_sub(1)),
                    loop_start: (num("loop_start", 0.0) as usize).min(len.saturating_sub(2)),
                    loop_end: (num("loop_end", len as f32 - 1.0) as usize)
                        .min(len.saturating_sub(1)),
                    mode,
                    data,
                });
            }
            _ => {}
        }
    }
    if regions.is_empty() {
        return Err("в SFZ нет регионов с сэмплами".into());
    }
    Ok(Multi { regions })
}


fn slot_file(n: usize) -> PathBuf {
    super::super::model::music_root().join(format!("multis/user{n}.path"))
}

static CACHE: OnceLock<Mutex<HashMap<usize, Arc<Multi>>>> = OnceLock::new();

pub fn get(n: usize) -> Option<Arc<Multi>> {
    if !(1..=SLOTS).contains(&n) {
        return None;
    }
    let cache = CACHE.get_or_init(|| Mutex::new(HashMap::new()));
    if let Some(m) = cache.lock().unwrap_or_else(|e| e.into_inner()).get(&n) {
        return Some(m.clone());
    }
    let path = std::fs::read_to_string(slot_file(n)).ok()?;
    let m = Arc::new(load(Path::new(path.trim())).ok()?);
    Some(
        cache
            .lock()
            .unwrap_or_else(|e| e.into_inner())
            .entry(n)
            .or_insert(m)
            .clone(),
    )
}

pub fn prepare(n: usize, sfz: &Path) -> Result<super::slots::Pending<(usize, Arc<Multi>)>, String> {
    if !(1..=SLOTS).contains(&n) {
        return Err("Неизвестный слот SFZ".into());
    }
    let path = sfz.to_str().ok_or("Нужен путь SFZ в UTF-8")?;
    let bank = Arc::new(load(sfz)?);
    super::slots::Pending::prepare(slot_file(n), (n, bank), |file, _| {
        std::fs::write(file, path).map_err(|e| e.to_string())
    })
}

pub fn apply(job: super::slots::Pending<(usize, Arc<Multi>)>) -> Result<usize, String> {
    let (n, bank) = job.publish()?;
    let count = bank.regions.len();
    CACHE
        .get_or_init(|| Mutex::new(HashMap::new()))
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .insert(n, bank);
    Ok(count)
}

#[derive(Clone, Default)]
pub struct Player {
    region: Option<Region>,
    head: f64,
    done: bool,
}

impl Player {
    pub fn start(&mut self, m: &Multi, key: u8, vel: u8) {
        self.region = m.pick(key, vel).cloned();
        self.head = self.region.as_ref().map(|r| r.offset as f64).unwrap_or(0.0);
        self.done = false;
    }

    #[inline]
    pub fn tick(&mut self, pitch: f32, sr: f32, gate: bool) -> f32 {
        let Some(r) = &self.region else { return 0.0 };
        if self.done {
            return 0.0;
        }
        let n = r.data.len();
        if n < 2 {
            return 0.0;
        }
        let step = 2f64.powf(((pitch - r.center) / 12.0) as f64) * (r.sr / sr) as f64;
        let i = self.head as usize;
        if i + 1 >= n {
            self.done = true;
            return 0.0;
        }
        let v = crate::daw::interp::hermite(&r.data, self.head);
        self.head += step;
        if r.mode == LoopMode::Loop
            && r.loop_end > r.loop_start + 1
            && self.head >= r.loop_end as f64
            && gate
        {
            self.head -= (r.loop_end - r.loop_start) as f64;
        }
        v * r.gain
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn sfz_parses_groups_regions_and_spaces_in_names() {
        let p = parse(
            "<control> default_path=Samp les/\n<global> loop_mode=loop_continuous\n<region> sample=My Note C4.wav lokey=c4 hikey=d#4 pitch_keycenter=60 tune=-10\n",
        );
        assert_eq!(p.len(), 3);
        assert_eq!(
            p[0].1[0],
            ("default_path".to_string(), "Samp les/".to_string())
        );
        let r = &p[2].1;
        assert_eq!(r[0], ("sample".to_string(), "My Note C4.wav".to_string()));
        assert_eq!(note("c4"), Some(60));
        assert_eq!(note("d#4"), Some(63));
        assert_eq!(note("a0"), Some(21));
    }

    #[test]
    fn sfz_loads_and_plays_in_tune() {
        let dir = std::env::temp_dir().join(format!("forge-sfz-{}", std::process::id()));
        std::fs::create_dir_all(dir.join("s")).unwrap();
        let spec = hound::WavSpec {
            channels: 1,
            sample_rate: 48000,
            bits_per_sample: 16,
            sample_format: hound::SampleFormat::Int,
        };
        let mut w = hound::WavWriter::create(dir.join("s/a4.wav"), spec).unwrap();
        for i in 0..48000 {
            w.write_sample(
                ((std::f32::consts::TAU * 440.0 * i as f32 / 48000.0).sin() * 16000.0) as i16,
            )
            .unwrap();
        }
        w.finalize().unwrap();
        std::fs::write(dir.join("t.sfz"), "<control>\ndefault_path=s/\n<region>\nsample=a4.wav\npitch_keycenter=69 lokey=60 hikey=80\n").unwrap();
        let m = load(&dir.join("t.sfz")).unwrap();
        let mut pl = Player::default();
        pl.start(&m, 81, 100);
        for _ in 0..1000 {
            pl.tick(81.0, 48000.0, true);
        }
        assert!((pl.head - 2000.0).abs() < 1.0, "{}", pl.head);
        let _ = std::fs::remove_dir_all(&dir);
    }
}
