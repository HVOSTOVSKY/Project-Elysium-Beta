
use std::sync::Arc;

use serde_json::Value;

use super::engine;
use super::mastering::{LiveLoud, Meter};
use super::model::{self, Project, Sample};
use super::reference::bands7;

pub(super) fn load(id: &str) -> Value {
    let home = crate::profile::root().display().to_string();
    let path = if id.ends_with(".json") {
        id.to_string()
    } else {
        format!("{home}/music/{id}.json")
    };
    serde_json::from_str(&std::fs::read_to_string(&path).expect("проект")).expect("json")
}

pub(super) struct Stat {
    pub lufs: f64,
    pub peak: f64,
    pub tp: f64,
    pub corr: f64,
    pub bands: [f32; 7],
}

pub(super) fn stat(s: &Sample) -> Stat {
    let m = Meter::read(s);
    let mut tp = LiveLoud::new(48_000);
    tp.feed(&s.l, &s.r);
    let mono: Vec<f32> = s.l.iter().zip(&s.r).map(|(a, b)| (a + b) * 0.5).collect();
    Stat {
        lufs: m.loudness,
        peak: m.peak,
        tp: 20.0 * f64::from(tp.true_peak.max(1e-9)).log10(),
        corr: m.correlation,
        bands: bands7(&mono, 48_000),
    }
}

pub(super) fn line(name: &str, s: &Stat) -> String {
    let b: Vec<String> = s
        .bands
        .iter()
        .map(|v| format!("{:>4.1}", v * 100.0))
        .collect();
    format!(
        "{name:<34} {:>6.1} LUFS  пик {:>5.1}  TP {:>5.1}  корр {:>4.2} | {}",
        s.lufs,
        s.peak,
        s.tp,
        s.corr,
        b.join(" ")
    )
}

pub(super) fn sections(p: &Project, s: &Sample, step: f64) -> Vec<(f64, f64)> {
    let mut out = Vec::new();
    let mut beat = 0.0;
    while beat < p.length {
        let a = (p.seconds_at(beat) * 48_000.0) as usize;
        let b = ((p.seconds_at(beat + step) * 48_000.0) as usize).min(s.l.len());
        if a + 4_800 >= b {
            break;
        }
        let part = Sample {
            sr: 48_000,
            l: s.l[a..b].to_vec(),
            r: s.r[a..b].to_vec(),
            peak: 0.0,
        };
        out.push((beat, Meter::read(&part).loudness));
        beat += step;
    }
    out
}

fn group_of(name: &str) -> String {
    let cut = name
        .split(" - ")
        .filter(|w| !w.contains("BPM") && !w.starts_with("Cymatics"))
        .collect::<Vec<_>>()
        .join(" ");
    cut.trim_end_matches(|c: char| c.is_ascii_digit() || c == ' ' || c == '-' || c == '_')
        .chars()
        .take(30)
        .collect()
}

fn only(song: &Project, chans: &[usize], clips: &[usize]) -> Project {
    let mut p = song.clone();
    for (i, c) in p.chans.iter_mut().enumerate() {
        c.mute = c.mute || !chans.contains(&i);
    }
    p.audio = song
        .audio
        .iter()
        .enumerate()
        .filter(|(i, _)| clips.contains(i))
        .map(|(_, a)| a.clone())
        .collect();
    p.inserts[0].fx.clear();
    p
}

fn insert_solo(song: &Project, n: usize) -> Project {
    group_solo(song, &[n])
}

fn group_solo(song: &Project, group: &[usize]) -> Project {
    let mut p = song.clone();
    for (k, ins) in p.inserts.iter_mut().enumerate() {
        if k == 0 {
            ins.fx.clear();
        } else {
            ins.solo = group.contains(&k);
        }
    }
    p
}

fn cut(p: &Project, s: Sample, a: f64) -> Sample {
    let from = ((p.seconds_at(a) * 48_000.0) as usize).min(s.l.len());
    let (l, r) = (s.l[from..].to_vec(), s.r[from..].to_vec());
    let peak = l.iter().chain(&r).fold(0.0f32, |m, x| m.max(x.abs()));
    Sample {
        sr: 48_000,
        l,
        r,
        peak,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    #[ignore = "Write stems from a live project to MIX_LAB_STEMS_DIR"]
    fn mix_lab_stems() {
        let id = std::env::var("MIX_LAB").unwrap_or_else(|_| "5".into());
        let dir = std::env::var("MIX_LAB_STEMS_DIR").expect("MIX_LAB_STEMS_DIR");
        let raw = load(&id);
        let song = model::build(&raw, &model::Mode::Song, &[], &[]);
        let end = song.length + 2.0;
        let write = |name: &str, s: &Sample| {
            let spec = hound::WavSpec {
                channels: 2,
                sample_rate: 48_000,
                bits_per_sample: 32,
                sample_format: hound::SampleFormat::Float,
            };
            let mut w = hound::WavWriter::create(format!("{dir}/{name}.wav"), spec).expect("wav");
            for (x, y) in s.l.iter().zip(&s.r) {
                w.write_sample(*x).unwrap();
                w.write_sample(*y).unwrap();
            }
            w.finalize().unwrap();
        };
        let only: Vec<usize> = std::env::var("MIX_LAB_ONLY")
            .unwrap_or_default()
            .split(',')
            .filter_map(|x| x.trim().parse().ok())
            .collect();
        for n in 1..song.inserts.len() {
            if song.inserts[n].mute || (!only.is_empty() && !only.contains(&n)) {
                continue;
            }
            let s = engine::render_raw(Arc::new(insert_solo(&song, n)), end).expect("стем");
            if s.peak >= 1e-4 {
                write(&format!("ins-{n}"), &s);
                println!("ins-{n} пик {:.3}", s.peak);
            }
        }
        for n in std::env::var("MIX_LAB_DRY")
            .unwrap_or_default()
            .split(',')
            .filter_map(|x| x.trim().parse::<usize>().ok())
        {
            let mut p = insert_solo(&song, n);
            if let Some(ins) = p.inserts.get_mut(n) {
                ins.fx.clear();
                ins.sends.clear();
            }
            let s = engine::render_raw(Arc::new(p), end).expect("сухой стем");
            write(&format!("ins-{n}-dry"), &s);
        }
        if !only.is_empty() {
            return;
        }
        let mix = engine::render_span(Arc::new(song.clone()), 0.0, end).expect("микс");
        write("mix", &mix);
        let pre = engine::render_raw(Arc::new(insert_solo(&song, 0)), end).expect("сумма");
        write("sum-pre-master", &pre);
    }

    #[test]
    #[ignore = "Manual TUNE_TAKES recordings, writes tuned WAV"]
    fn mix_lab_tune_takes() {
        let p: serde_json::Value =
            serde_json::from_str(&std::env::var("TUNE_P").expect("TUNE_P")).unwrap();
        let def = model::FxDef::from_json(&serde_json::json!({"type": "tune", "p": p})).unwrap();
        for path in std::env::var("TUNE_TAKES")
            .expect("TUNE_TAKES")
            .split(';')
            .filter(|x| !x.is_empty())
        {
            let mut rd = hound::WavReader::open(path).expect("wav");
            let x: Vec<f32> = rd.samples::<f32>().map(|v| v.unwrap()).collect();
            let (mut l, mut r) = (x.clone(), x);
            engine::fx_run(&def, &mut l, &mut r);
            let out = path.replace(".wav", "-tuned.wav");
            let spec = hound::WavSpec {
                channels: 1,
                sample_rate: 48_000,
                bits_per_sample: 32,
                sample_format: hound::SampleFormat::Float,
            };
            let mut w = hound::WavWriter::create(&out, spec).unwrap();
            for v in &l {
                w.write_sample(*v).unwrap();
            }
            w.finalize().unwrap();
        }
    }

    #[test]
    #[ignore = "Manual CHAIN_IN recordings with CHAIN processing"]
    fn mix_lab_chain() {
        let body: serde_json::Value =
            serde_json::from_slice(&std::fs::read(std::env::var("CHAIN").expect("CHAIN")).unwrap())
                .unwrap();
        let key = std::env::var("CHAIN_KEY").unwrap_or_else(|_| "G#m".into());
        let ins = model::InsertDef::from_json(&body, false).with_key(&key);
        for path in std::env::var("CHAIN_IN")
            .expect("CHAIN_IN")
            .split(';')
            .filter(|x| !x.is_empty())
        {
            let mut rd = hound::WavReader::open(path).expect("wav");
            let x: Vec<f32> = rd.samples::<f32>().map(|v| v.unwrap()).collect();
            let (mut l, mut r) = (x.clone(), x);
            for def in &ins.fx {
                engine::fx_run(def, &mut l, &mut r);
            }
            let spec = hound::WavSpec {
                channels: 2,
                sample_rate: 48_000,
                bits_per_sample: 32,
                sample_format: hound::SampleFormat::Float,
            };
            let mut w = hound::WavWriter::create(path.replace(".wav", "-chain.wav"), spec).unwrap();
            for (a, b) in l.iter().zip(&r) {
                w.write_sample(*a).unwrap();
                w.write_sample(*b).unwrap();
            }
            w.finalize().unwrap();
        }
    }

    #[test]
    #[ignore = "Manual render timing on a live project"]
    fn mix_lab_speed() {
        let id = std::env::var("MIX_LAB").unwrap_or_else(|_| "5".into());
        let beats: f64 = std::env::var("MIX_LAB_BEATS")
            .ok()
            .and_then(|v| v.parse().ok())
            .unwrap_or(128.0);
        let raw = load(&id);
        let song = model::build(&raw, &model::Mode::Song, &[], &[]);
        let secs = song.seconds_at(beats);
        let time = |label: &str, p: Project| {
            let t = std::time::Instant::now();
            engine::render_span(Arc::new(p), 0.0, beats).expect("рендер");
            let dt = t.elapsed().as_secs_f64();
            println!(
                "{label:<28} {dt:6.2} с ({:.1}× быстрее реального)",
                secs / dt
            );
        };
        time("прогрев (загрузка сэмплов)", song.clone());
        time("как есть", song.clone());
        if let Ok(n) = std::env::var("MIX_LAB_STEMS_SPEED").map(|v| v.parse::<usize>().unwrap_or(4))
        {
            let dir = std::env::temp_dir().join(format!("ely-lab-stems-{}", std::process::id()));
            std::fs::create_dir_all(&dir).unwrap();
            let p = Arc::new(song.clone());
            let d = crate::daw::deliver::MIXES[1].1;
            let jobs: Vec<(usize, std::path::PathBuf)> = (0..p.inserts.len().min(n + 1))
                .map(|i| (i, dir.join(format!("{i}.wav"))))
                .collect();
            for workers in [1, engine::stem_workers()] {
                let t = std::time::Instant::now();
                let w =
                    engine::export_stems(p.clone(), &jobs, d, 0.0, beats, workers).expect("стемы");
                println!(
                    "стемы ({} шт., записано {w}), потоков {workers}: {:6.2} с",
                    jobs.len(),
                    t.elapsed().as_secs_f64()
                );
            }
            let _ = std::fs::remove_dir_all(&dir);
        }
        for (label, kinds) in [
            ("без «Строя»", vec![model::FxKind::Tune]),
            (
                "без ограничителей/«Мастера»",
                vec![model::FxKind::Limiter, model::FxKind::Master],
            ),
            (
                "без ревера/дилея",
                vec![model::FxKind::Reverb, model::FxKind::Delay],
            ),
            ("без EQ", vec![model::FxKind::Eq]),
            (
                "без клипперов/драйва",
                vec![model::FxKind::Clipper, model::FxKind::Drive],
            ),
            (
                "без компрессоров",
                vec![model::FxKind::Comp, model::FxKind::DeEsser],
            ),
        ] {
            let mut p = song.clone();
            for ins in p.inserts.iter_mut() {
                ins.fx.retain(|f| !kinds.contains(&f.kind));
            }
            time(label, p);
        }
        let mut p = song.clone();
        for ins in p.inserts.iter_mut() {
            ins.fx.clear();
        }
        time("без всех эффектов", p.clone());
        p.audio.clear();
        time("…и без аудиоклипов", p.clone());
        for c in p.chans.iter_mut() {
            c.mute = true;
        }
        time("…и без каналов", p);
    }

    #[test]
    #[ignore = "Live MIX_LAB project and bus capture"]
    fn mix_lab_buses() {
        let id = std::env::var("MIX_LAB").unwrap_or_else(|_| "5".into());
        let raw = load(&id);
        let song = model::build(&raw, &model::Mode::Song, &[], &[]);
        let (a, b) = std::env::var("MIX_LAB_BARS")
            .ok()
            .and_then(|v| {
                let (x, y) = v.split_once('-')?;
                Some((
                    (x.parse::<f64>().ok()? - 1.0) * 4.0,
                    y.parse::<f64>().ok()? * 4.0,
                ))
            })
            .unwrap_or((0.0, song.length + 2.0));
        let names: Vec<String> = raw["mixer"]["inserts"]
            .as_array()
            .map(|v| v.iter().map(|i| model::txt(&i["name"])).collect())
            .unwrap_or_default();
        println!(
            "{:<34} {:>11}  {:>8}  {:>8}  {:>8} | саб  бас  н.ср  ср  през  верх возд",
            "вставка", "", "", "", ""
        );
        if std::env::var("MIX_LAB_STEMS").as_deref() != Ok("0") {
            for n in 1..song.inserts.len() {
                if song.inserts[n].mute {
                    continue;
                }
                let s = cut(
                    &song,
                    engine::render_raw(Arc::new(insert_solo(&song, n)), b).expect("стем"),
                    a,
                );
                if s.peak < 1e-4 {
                    continue;
                }
                println!(
                    "{}",
                    line(
                        &format!("{n} {}", names.get(n - 1).cloned().unwrap_or_default()),
                        &stat(&s)
                    )
                );
            }
        }
        for g in std::env::var("MIX_LAB_GROUPS")
            .unwrap_or_default()
            .split(';')
            .filter(|g| !g.is_empty())
        {
            let group: Vec<usize> = g
                .split('+')
                .filter_map(|x| x.trim().trim_end_matches('!').parse().ok())
                .collect();
            let mut p = group_solo(&song, &group);
            for x in g.split('+').filter(|x| x.trim().ends_with('!')) {
                if let Ok(n) = x.trim().trim_end_matches('!').parse::<usize>()
                    && let Some(ins) = p.inserts.get_mut(n)
                {
                    ins.to_master = false;
                }
            }
            let s = cut(
                &song,
                engine::render_raw(Arc::new(p), b).expect("группа"),
                a,
            );
            println!("{}", line(&format!("группа {g}"), &stat(&s)));
        }
        let pre = cut(
            &song,
            engine::render_raw(Arc::new(insert_solo(&song, 0)), b).expect("сумма"),
            a,
        );
        println!("{}", line("СУММА до мастера", &stat(&pre)));
        let mix = engine::render_span(Arc::new(song.clone()), a, b).expect("микс");
        println!("{}", line("МИКС", &stat(&mix)));
        let sec: Vec<String> = sections(&song, &mix, 16.0)
            .iter()
            .map(|(beat, l)| format!("{}:{:.1}", ((a + beat) / 4.0) as i64 + 1, l))
            .collect();
        println!("по 4 такта: {}", sec.join("  "));
        if let Ok(path) = std::env::var("MIX_LAB_WAV") {
            let spec = hound::WavSpec {
                channels: 2,
                sample_rate: 48_000,
                bits_per_sample: 24,
                sample_format: hound::SampleFormat::Int,
            };
            let mut w = hound::WavWriter::create(&path, spec).expect("wav");
            for (x, y) in mix.l.iter().zip(&mix.r) {
                w.write_sample((x.clamp(-1.0, 1.0) * 8_388_607.0) as i32)
                    .unwrap();
                w.write_sample((y.clamp(-1.0, 1.0) * 8_388_607.0) as i32)
                    .unwrap();
            }
            w.finalize().unwrap();
        }
    }

    #[test]
    #[ignore = "Analysis report on a live MIX_LAB project"]
    fn mix_lab_report() {
        let id = std::env::var("MIX_LAB").unwrap_or_else(|_| "5".into());
        let raw = load(&id);
        let song = model::build(&raw, &model::Mode::Song, &[], &[]);
        println!(
            "проект {id}: темп {}, длина {} долей, каналов {}, клипов {}",
            song.tempo,
            song.length,
            song.chans.len(),
            song.audio.len()
        );
        println!(
            "{:<34} {:>11}  {:>8}  {:>8}  {:>8} | саб  бас  н.ср  ср  през  верх возд",
            "источник", "", "", "", ""
        );
        for (i, c) in song.chans.iter().enumerate() {
            if c.mute || song.notes[i].is_empty() {
                continue;
            }
            let name = model::txt(&raw["tracks"][i]["name"]);
            let s = engine::render_raw(Arc::new(only(&song, &[i], &[])), song.length + 2.0)
                .expect("рендер");
            if s.peak < 1e-4 {
                continue;
            }
            println!("{}", line(&format!("к{i} {name} →{}", c.insert), &stat(&s)));
        }
        let mut groups: Vec<(String, Vec<usize>)> = Vec::new();
        let clips = raw["clips"].as_array().cloned().unwrap_or_default();
        for (i, a) in song.audio.iter().enumerate() {
            let name = clips
                .iter()
                .filter(|c| c.get("path").is_some())
                .nth(i)
                .map(|c| model::txt(&c["name"]))
                .unwrap_or_default();
            let key = format!("{} →{}", group_of(&name), a.insert);
            match groups.iter_mut().find(|(k, _)| *k == key) {
                Some((_, v)) => v.push(i),
                None => groups.push((key, vec![i])),
            }
        }
        for (key, idx) in &groups {
            let s = engine::render_raw(Arc::new(only(&song, &[], idx)), song.length + 2.0)
                .expect("рендер");
            if s.peak < 1e-4 {
                continue;
            }
            println!("{}", line(&format!("{key} ({})", idx.len()), &stat(&s)));
        }
        let all: Vec<usize> = (0..song.chans.len()).collect();
        let every: Vec<usize> = (0..song.audio.len()).collect();
        let sum = engine::render_raw(Arc::new(only(&song, &all, &every)), song.length + 2.0)
            .expect("сумма");
        println!("{}", line("СУММА до мастера", &stat(&sum)));
        let mix =
            engine::render_span(Arc::new(song.clone()), 0.0, song.length + 2.0).expect("микс");
        println!("{}", line("МИКС как есть", &stat(&mix)));
        let sec: Vec<String> = sections(&song, &mix, 16.0)
            .iter()
            .map(|(b, l)| format!("{}:{:.1}", (b / 4.0) as i64 + 1, l))
            .collect();
        println!("по 4 такта (такт:LUFS): {}", sec.join("  "));
    }
}
