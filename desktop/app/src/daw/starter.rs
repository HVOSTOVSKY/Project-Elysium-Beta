use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

const SOURCES: &str = "Стартовый набор Элизиума (собран daw/starter.rs).\n\
         Живые барабаны: Karoryfer Swirly Drums — CC0.\n\
         Перкуссия и FX: Versilian Community Sample Library (VCSL) — CC0.\n\
         808 и суб: синтез Элизиума.\n";

pub const FOLDER: &str = "Стартовый набор";

const FROM_SWIRLY: &[(&str, &str, &str)] = &[
    ("Бочки", "kick_buzz", "Бочка живая"),
    ("Бочки", "marching_kick", "Бочка маршевая"),
    ("Бочки", "cajon_kick", "Кахон бас"),
    ("Малые", "snare_main", "Малый"),
    ("Малые", "snare_edge", "Малый край"),
    ("Малые", "snare_dig", "Малый глубокий"),
    ("Малые", "snare_flutter", "Малый дробь"),
    ("Хэты", "hat_closed", "Хэт закрытый"),
    ("Хэты", "hat_tight", "Хэт плотный"),
    ("Хэты", "hat_half", "Хэт полуоткрытый"),
    ("Хэты", "hat_open", "Хэт открытый"),
    ("Хэты", "hat_foot", "Хэт педаль"),
    ("Тарелки", "crash", "Крэш"),
    ("Тарелки", "ride", "Райд"),
    ("Тарелки", "china", "Чайна"),
    ("Тарелки", "splash", "Сплэш"),
    ("Томы", "tom_vhi", "Том высокий"),
    ("Томы", "tom_mhi", "Том средне-высокий"),
    ("Томы", "tom_mlow", "Том средне-низкий"),
    ("Томы", "tom_floor", "Том напольный"),
    ("Перкуссия", "cowbell", "Ковбелл"),
    ("Перкуссия", "darbouka", "Дарбука"),
    ("Перкуссия", "djembe", "Джембе"),
    ("Перкуссия", "hbongo", "Бонго высокий"),
    ("Перкуссия", "lbongo", "Бонго низкий"),
];

const FROM_VCSL: &[(&str, &str, &str)] = &[
    ("Хлопки", "Idiophones/Struck Idiophones/Claps", "Хлопок"),
    (
        "Перкуссия",
        "Idiophones/Struck Idiophones/Shaker, Small",
        "Шейкер",
    ),
    (
        "Перкуссия",
        "Idiophones/Struck Idiophones/Tambourine 1",
        "Бубен",
    ),
    (
        "Перкуссия",
        "Membranophones/Struck Membranophones/Conga",
        "Конга",
    ),
    (
        "Перкуссия",
        "Idiophones/Struck Idiophones/Woodblock",
        "Вудблок",
    ),
    (
        "Перкуссия",
        "Idiophones/Struck Idiophones/Triangles",
        "Треугольник",
    ),
    (
        "Перкуссия",
        "Idiophones/Struck Idiophones/Claves",
        "Клавесы",
    ),
    (
        "Перкуссия",
        "Idiophones/Struck Idiophones/Agogo Bells",
        "Агого",
    ),
    (
        "Перкуссия",
        "Membranophones/Struck Membranophones/Frame Drum",
        "Рамочный барабан",
    ),
    (
        "Тарелки",
        "Idiophones/Struck Idiophones/Finger Cymbals",
        "Пальчиковые тарелочки",
    ),
    ("FX", "Idiophones/Struck Idiophones/Ratchet", "Трещотка"),
    ("FX", "Idiophones/Struck Idiophones/Slapstick", "Хлопушка"),
    ("FX", "Idiophones/Struck Idiophones/Sleigh Bells", "Бубенцы"),
];

fn rel_name(path: &Path) -> String {
    path.file_stem()
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_default()
}

fn layer_of(stem: &str) -> Option<(u32, u32)> {
    let vl = stem
        .split('_')
        .find_map(|t| t.strip_prefix("vl").and_then(|n| n.parse().ok()))?;
    let rr = stem
        .split('_')
        .find_map(|t| t.strip_prefix("rr").and_then(|n| n.parse().ok()))
        .unwrap_or(1);
    Some((vl, rr))
}

fn wavs(dir: &Path) -> Vec<PathBuf> {
    let mut v: Vec<PathBuf> = std::fs::read_dir(dir)
        .into_iter()
        .flatten()
        .flatten()
        .map(|e| e.path())
        .filter(|p| p.extension().is_some_and(|e| e.eq_ignore_ascii_case("wav")))
        .collect();
    v.sort();
    v
}

fn mix(files: &[PathBuf]) -> Option<(u32, Vec<f32>, Vec<f32>)> {
    let mut sr = 0;
    let (mut l, mut r): (Vec<f32>, Vec<f32>) = (Vec::new(), Vec::new());
    for f in files {
        let s = super::model::read_wav(f).ok()?;
        sr = s.sr;
        if s.l.len() > l.len() {
            l.resize(s.l.len(), 0.0);
            r.resize(s.l.len(), 0.0);
        }
        for i in 0..s.l.len() {
            l[i] += s.l[i];
            r[i] += s.r[i];
        }
    }
    (sr > 0).then_some((sr, l, r))
}

pub fn polish(sr: u32, l: &mut Vec<f32>, r: &mut Vec<f32>) {
    let peak = l.iter().chain(r.iter()).fold(0.0f32, |m, x| m.max(x.abs()));
    if peak < 1e-6 {
        return;
    }
    let g = 10f32.powf(-1.0 / 20.0) / peak;
    l.iter_mut().chain(r.iter_mut()).for_each(|x| *x *= g);
    let floor = 10f32.powf(-60.0 / 20.0);
    let end = (0..l.len())
        .rev()
        .find(|&i| l[i].abs() > floor || r[i].abs() > floor)
        .map(|i| i + 1)
        .unwrap_or(l.len());
    let fade = (sr as usize / 200).min(end);
    let end = (end + fade).min(l.len());
    l.truncate(end);
    r.truncate(end);
    for k in 0..fade.min(end) {
        let g = k as f32 / fade.max(1) as f32;
        l[end - 1 - k] *= g;
        r[end - 1 - k] *= g;
    }
}

fn write(path: &Path, sr: u32, l: &[f32], r: &[f32]) -> Result<(), String> {
    if let Some(d) = path.parent() {
        std::fs::create_dir_all(d).map_err(|e| e.to_string())?;
    }
    let spec = hound::WavSpec {
        channels: 2,
        sample_rate: sr,
        bits_per_sample: 32,
        sample_format: hound::SampleFormat::Float,
    };
    let mut w = hound::WavWriter::create(path, spec).map_err(|e| e.to_string())?;
    for i in 0..l.len() {
        w.write_sample(l[i]).map_err(|e| e.to_string())?;
        w.write_sample(r[i]).map_err(|e| e.to_string())?;
    }
    w.finalize().map_err(|e| e.to_string())
}

pub fn kick808(sr: u32, hz: f32, decay: f32, drive: f32) -> Vec<f32> {
    let n = (sr as f32 * (decay * 4.6 + 0.05)) as usize;
    let mut ph = 0.0f32;
    (0..n)
        .map(|i| {
            let t = i as f32 / sr as f32;
            let f = hz * (1.0 + 3.0 * (-t / 0.035).exp());
            ph += f / sr as f32 * std::f32::consts::TAU;
            let env = (-t / decay).exp() * (1.0 - (-t / 0.001).exp());
            let x = ph.sin() * env * (1.0 + drive * 4.0);
            x.tanh()
        })
        .collect()
}

pub fn build(force: bool) -> Result<usize, String> {
    let main = super::forge::rompler::library_dir();
    let root = main.parent().ok_or("Не найдена папка библиотек")?;
    build_from(&super::model::samples_root(), root, force)
}

fn source_files(root: &Path, samples: &Path, relative: &str, dir: &str) -> Vec<PathBuf> {
    let files = wavs(&root.join(relative).join(dir));
    if files.is_empty() {
        wavs(&samples.join(relative).join(dir))
    } else {
        files
    }
}

fn add_sample(
    path: &Path,
    force: bool,
    render: impl FnOnce() -> Option<(u32, Vec<f32>, Vec<f32>)>,
) -> Result<usize, String> {
    use std::fs;
    use std::io::ErrorKind;
    if path.parent().is_some_and(Path::is_symlink) {
        return Err(format!("Ссылка вместо папки набора: {}", path.display()));
    }
    if path.is_symlink() || (!force && path.exists()) {
        return Ok(0);
    }
    let Some((sr, mut l, mut r)) = render() else {
        return Ok(0);
    };
    polish(sr, &mut l, &mut r);
    let tmp = super::deliver::Scratch::beside(path)?;
    let ready = tmp.0.join("sample");
    write(&ready, sr, &l, &r)?;
    if force {
        fs::rename(&ready, path).map_err(|e| e.to_string())?;
    } else {
        match fs::hard_link(&ready, path) {
            Ok(()) => (),
            Err(err) if err.kind() == ErrorKind::AlreadyExists => return Ok(0),
            Err(_) => {
                // Removable drives may not support hard links.
                let mut source = fs::File::open(&ready).map_err(|e| e.to_string())?;
                let mut dest = match fs::File::create_new(path) {
                    Ok(file) => file,
                    Err(err) if err.kind() == ErrorKind::AlreadyExists => return Ok(0),
                    Err(err) => return Err(err.to_string()),
                };
                if let Err(err) = std::io::copy(&mut source, &mut dest) {
                    drop(dest);
                    let _ = fs::remove_file(path);
                    return Err(err.to_string());
                }
            }
        }
    }
    Ok(1)
}

fn build_from(samples: &Path, root: &Path, force: bool) -> Result<usize, String> {
    let out = samples.join(FOLDER);
    if out.is_symlink() {
        return Err(format!("Ссылка вместо папки набора: {}", out.display()));
    }
    let mut made = 0;
    for (cat, dir, name) in FROM_SWIRLY {
        let files = source_files(root, samples, "karoryfer.swirly-drums/Samples", dir);
        let mut by: BTreeMap<(u32, u32), Vec<PathBuf>> = BTreeMap::new();
        for f in files {
            if let Some(k) = layer_of(&rel_name(&f)) {
                by.entry(k).or_default().push(f);
            }
        }
        let top = by.keys().map(|k| k.0).max().unwrap_or(0);
        if top == 0 {
            continue;
        }
        let mid = ((top as f32) * 0.6).round().max(1.0) as u32;
        for (vl, label) in [(top, "сильно"), (mid, "средне")] {
            let Some(files) = by
                .iter()
                .filter(|(k, _)| k.0 == vl)
                .min_by_key(|(k, _)| k.1)
                .map(|(_, v)| v.clone())
            else {
                continue;
            };
            let path = out.join(cat).join(format!("{name} ({label}).wav"));
            made += add_sample(&path, force, || mix(&files))?;
        }
    }
    for (cat, dir, name) in FROM_VCSL {
        let mut best: BTreeMap<String, (i32, u32, PathBuf)> = BTreeMap::new();
        for f in source_files(root, samples, "VCSL", dir) {
            let s = super::forge::vcsl::parse_name(&f);
            let e = best
                .entry(s.stem.clone())
                .or_insert((s.rank, s.rr, f.clone()));
            if (s.rank, std::cmp::Reverse(s.rr)) > (e.0, std::cmp::Reverse(e.1)) {
                *e = (s.rank, s.rr, f.clone());
            }
        }
        for (i, (kind, (_, _, f))) in best.iter().take(6).enumerate() {
            let tag = match (best.len() > 1, kind.trim().is_empty()) {
                (false, _) => String::new(),
                (true, true) => format!(" {}", i + 1),
                (true, false) => format!(" {} ({})", i + 1, kind.trim()),
            };
            let path = out.join(cat).join(format!("{name}{tag}.wav"));
            made += add_sample(&path, force, || mix(std::slice::from_ref(f)))?;
        }
    }
    for (name, hz, decay, drive) in [
        ("808 короткая", 50.0, 0.25, 0.1),
        ("808 длинная", 45.0, 0.9, 0.15),
        ("808 грязная", 48.0, 0.6, 0.8),
        ("Суб-бочка", 40.0, 0.45, 0.0),
        ("808 высокая", 62.0, 0.5, 0.3),
    ] {
        let path = out.join("808 и суб").join(format!("{name}.wav"));
        made += add_sample(&path, force, || {
            let pulse = kick808(48_000, hz, decay, drive);
            Some((48_000, pulse.clone(), pulse))
        })?;
    }
    let note = out.join("ИСТОЧНИКИ.txt");
    if let Ok(mut file) = std::fs::File::create_new(note) {
        use std::io::Write;
        file.write_all(SOURCES.as_bytes())
            .map_err(|e| e.to_string())?;
    }
    Ok(made)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn starter_uses_installed_vcsl() {
        let scratch =
            crate::daw::deliver::Scratch::beside(&std::env::temp_dir().join("starter")).unwrap();
        let samples = scratch.0.join("samples");
        let libraries = scratch.0.join("libraries");
        let clap = samples.join("VCSL/Idiophones/Struck Idiophones/Claps/clap.wav");
        let audio = kick808(48_000, 120.0, 0.1, 0.0);
        write(&clap, 48_000, &audio, &audio).unwrap();
        assert_eq!(build_from(&samples, &libraries, false).unwrap(), 6);
        let output = samples.join(FOLDER).join("Хлопки/Хлопок.wav");
        assert!(output.is_file());
        assert_eq!(build_from(&samples, &libraries, false).unwrap(), 0);
        let custom = libraries.join("VCSL/Idiophones/Struck Idiophones/Claps/clap.wav");
        let pulse = [0.25; 1024];
        write(&custom, 48_000, &pulse, &pulse).unwrap();
        assert_eq!(build_from(&samples, &libraries, true).unwrap(), 6);
        assert_eq!(hound::WavReader::open(output).unwrap().duration(), 1024);
    }

    #[test]
    fn starter_adds_late_libraries_without_replacing_user_files() {
        let scratch =
            crate::daw::deliver::Scratch::beside(&std::env::temp_dir().join("starter")).unwrap();
        let samples = scratch.0.join("samples");
        let libraries = scratch.0.join("libraries");
        let out = samples.join(FOLDER);
        assert_eq!(build_from(&samples, &libraries, false).unwrap(), 5);
        let mine = out.join("808 и суб/808 короткая.wav");
        let missing = out.join("808 и суб/808 высокая.wav");
        let note = out.join("ИСТОЧНИКИ.txt");
        let pulse = [0.25; 1024];
        write(&mine, 48_000, &pulse, &pulse).unwrap();
        let original = std::fs::read(&mine).unwrap();
        std::fs::remove_file(&missing).unwrap();
        std::fs::write(&note, "custom").unwrap();
        let clap = samples.join("VCSL/Idiophones/Struck Idiophones/Claps/clap.wav");
        write(&clap, 48_000, &pulse, &pulse).unwrap();
        assert_eq!(build_from(&samples, &libraries, false).unwrap(), 2);
        assert!(missing.exists() && out.join("Хлопки/Хлопок.wav").exists());
        let swirly = libraries.join("karoryfer.swirly-drums/Samples/kick_buzz");
        for layer in [6, 10] {
            let path = swirly.join(format!("kick_vl{layer}_rr1.wav"));
            write(&path, 48_000, &pulse, &pulse).unwrap();
        }
        assert_eq!(build_from(&samples, &libraries, false).unwrap(), 2);
        assert!(out.join("Бочки/Бочка живая (сильно).wav").exists());
        assert!(out.join("Бочки/Бочка живая (средне).wav").exists());
        assert_eq!(build_from(&samples, &libraries, false).unwrap(), 0);
        assert_eq!(std::fs::read(&mine).unwrap(), original);
        assert_eq!(std::fs::read_to_string(note).unwrap(), "custom");
    }

    #[test]
    fn concurrent_refreshes_publish_each_sample_once() {
        let scratch =
            crate::daw::deliver::Scratch::beside(&std::env::temp_dir().join("starter")).unwrap();
        let samples = scratch.0.join("samples");
        let libraries = scratch.0.join("libraries");
        let refresh = || build_from(&samples, &libraries, false).unwrap();
        std::thread::scope(|scope| {
            let first = scope.spawn(refresh);
            assert_eq!(refresh() + first.join().unwrap(), 5);
        });
        assert_eq!(refresh(), 0);
    }

    #[cfg(unix)]
    #[test]
    fn refuses_linked_output_folders() {
        let scratch =
            crate::daw::deliver::Scratch::beside(&std::env::temp_dir().join("starter")).unwrap();
        let samples = scratch.0.join("samples");
        let folder = samples.join(FOLDER);
        let external = scratch.0.join("other");
        std::fs::create_dir_all(&external).unwrap();
        std::fs::create_dir_all(&samples).unwrap();
        std::os::unix::fs::symlink(&external, &folder).unwrap();
        assert!(build_from(&samples, &external, false).is_err());
        std::fs::remove_file(&folder).unwrap();
        std::fs::create_dir(&folder).unwrap();
        std::os::unix::fs::symlink(&external, folder.join("808 и суб")).unwrap();
        assert!(build_from(&samples, &external, false).is_err());
        assert_eq!(std::fs::read_dir(external).unwrap().count(), 0);
    }

    #[test]
    fn polish_peaks_and_trims_the_tail() {
        let mut l: Vec<f32> = (0..4800)
            .map(|i| if i < 1000 { 0.3 } else { 0.0 })
            .collect();
        let mut r = l.clone();
        polish(48_000, &mut l, &mut r);
        let peak = l.iter().fold(0.0f32, |m, x| m.max(x.abs()));
        assert!((peak - 0.891).abs() < 0.01);
        assert!(l.len() < 1300, "хвост тишины срезан: {}", l.len());
        assert_eq!(*l.last().unwrap(), 0.0);
    }

    #[test]
    fn kick808_drops_in_pitch_and_decays() {
        let k = kick808(48_000, 50.0, 0.3, 0.0);
        let early = k[100..2_000].iter().fold(0.0f32, |m, x| m.max(x.abs()));
        let late = k[k.len() - 2_000..]
            .iter()
            .fold(0.0f32, |m, x| m.max(x.abs()));
        assert!(early > 0.5 && late < 0.05, "{early} {late}");
        assert_eq!(layer_of("snare_main_vl12_rr1_top"), Some((12, 1)));
    }

    #[test]
    #[ignore = "Library generator writes starter kit files"]
    fn starter_build() {
        let n = build(true).unwrap();
        eprintln!(
            "стартовый набор: {n} файлов в {}",
            super::super::model::samples_root().join(FOLDER).display()
        );
        assert!(n > 60);
    }
}
