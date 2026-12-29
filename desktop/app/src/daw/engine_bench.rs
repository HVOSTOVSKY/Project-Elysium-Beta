
use super::*;
use crate::daw::model::{Mode, build};
use serde_json::{Value, json};
use std::time::Instant;

pub static CHAN_NS: [std::sync::atomic::AtomicU64; 32] =
    [const { std::sync::atomic::AtomicU64::new(0) }; 32];
pub static GEN_NS: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

fn heavy(n: usize) -> Value {
    heavy_of(
        "sirin",
        n,
        &["Cinematic Air", "Future Chord", "Hyper Lead", "Reese"],
    )
}

fn heavy_of(id: &str, n: usize, pick: &[&str]) -> Value {
    let presets = crate::daw::forge::presets::of(id);
    let mut tracks = Vec::new();
    let mut notes = Vec::new();
    for i in 0..n {
        let want = pick[i % pick.len()];
        let (name, kv) = presets
            .iter()
            .filter(|(nm, _)| nm.starts_with(want))
            .nth(i / pick.len())
            .unwrap();
        let params: serde_json::Map<String, Value> =
            kv.iter().map(|(k, v)| (k.clone(), json!(v))).collect();
        tracks.push(json!({"name": name, "instrument": "элизиум", "insert": i + 1, "ely": {"id": id, "params": params}}));
        for bar in 0..4 {
            for (k, p) in [48, 55, 60, 64].iter().enumerate() {
                notes.push(json!({"track": i, "pitch": p + (bar % 2) * 2, "start": bar * 4 + k % 2, "dur": 3.5, "vel": 100}));
            }
        }
    }
    json!({"tempo": 140, "meter": [4, 4], "tracks": tracks,
        "patterns": [{"id": 1, "name": "А", "beats": 16, "notes": notes}],
        "clips": [{"pattern": 1, "start": 0, "lane": 0}]})
}

fn measure(label: &str, p: &Value, secs: f32) {
    let mut e = Engine::new(load_soundfont().ok(), 48_000);
    let t = Instant::now();
    e.command(Cmd::Load(Arc::new(build(p, &Mode::Song, &[], &[]))));
    let load = t.elapsed().as_secs_f64() * 1000.0;
    e.command(Cmd::Play(0.0));
    let (mut l, mut r) = (vec![0f32; SPAN], vec![0f32; SPAN]);
    let t = Instant::now();
    e.chunk(BLOCK, &mut l, &mut r);
    let first = t.elapsed().as_secs_f64() * 1000.0;
    let t = Instant::now();
    e.command(Cmd::Load(Arc::new(build(p, &Mode::Song, &[], &[]))));
    e.chunk(BLOCK, &mut l, &mut r);
    let reload = t.elapsed().as_secs_f64() * 1000.0;
    println!(
        "загрузка {load:.1} мс, первый блок {first:.1} мс, повторная загрузка (правка) + блок {reload:.1} мс"
    );
    let blocks = (48_000.0 * secs / SPAN as f32) as usize;
    GEN_NS.store(0, Ordering::Relaxed);
    for c in CHAN_NS.iter().chain(crate::daw::voice::PROF.iter()) {
        c.store(0, Ordering::Relaxed);
    }
    let t = Instant::now();
    let mut worst = 0f64;
    let mut worst_at = 0.0;
    for _ in 0..blocks {
        let at = e.beat;
        let b = Instant::now();
        e.chunk(SPAN, &mut l, &mut r);
        let el = b.elapsed().as_secs_f64();
        if el > worst {
            worst = el;
            worst_at = at;
        }
    }
    println!(
        "худший блок на доле {worst_at:.2}: {:.2} мс",
        worst * 1000.0
    );
    let ms_per_s = t.elapsed().as_secs_f64() * 1000.0 / secs as f64;
    let budget = SPAN as f64 / 48_000.0;
    println!(
        "генераторы {:.0} мс/с; по каналам в движке: {:?}",
        GEN_NS.load(Ordering::Relaxed) as f64 / 1e6 / secs as f64,
        CHAN_NS
            .iter()
            .take(e.chans.len())
            .map(|c| (c.load(Ordering::Relaxed) as f64 / 1e6 / secs as f64) as u32)
            .collect::<Vec<_>>()
    );
    let pr: Vec<f64> = crate::daw::voice::PROF
        .iter()
        .map(|c| c.load(Ordering::Relaxed) as f64 / 1e6 / secs as f64)
        .collect();
    println!(
        "стойка: пересборка патча {:.0}, голоса {:.0}, эффекты {:.0} мс/с; кусков {:.0}/с, кадров {:.0}/с",
        pr[0],
        pr[1],
        pr[2],
        pr[3] * 1e6,
        pr[4] * 1e6
    );
    println!(
        "НАГРУЗКА\t{label}\t{ms_per_s:.0} мс на 1 с звука\tхудший блок {:.0}% бюджета",
        worst / budget * 100.0
    );
    for c in e.chans.iter_mut() {
        c.generator.cut();
    }
    e.command(Cmd::Play(0.0));
    let mut per = vec![0f64; e.chans.len()];
    let mut peak = vec![(0f64, 0usize); e.chans.len()];
    for _ in 0..blocks.min(48_000 * 3 / BLOCK) {
        let end = e.beat + BLOCK as f64 * e.tempo / 60.0 / 48_000.0;
        for (i, c) in e.chans.iter_mut().enumerate() {
            while c.cur < c.notes.len() && c.notes[c.cur].0 < end {
                let (_, _, key, vel) = c.notes[c.cur];
                c.generator.on(key, vel);
                c.cur += 1;
            }
            let b = Instant::now();
            c.generator.render(&mut c.l[..BLOCK], &mut c.r[..BLOCK]);
            let el = b.elapsed().as_secs_f64();
            per[i] += el;
            if el > peak[i].0 {
                peak[i] = (el, (e.beat * 1000.0) as usize);
            }
        }
        e.beat = end;
    }
    let secs3 = (blocks.min(48_000 * 3 / BLOCK) * BLOCK) as f64 / 48_000.0;
    for (i, c) in e.chans.iter().enumerate() {
        let sig: String = c.sig.chars().take(14).collect();
        println!(
            "  канал {i}\t{sig}\t{:.0} мс/с\tпик {:.2} мс на доле {:.2}",
            per[i] * 1000.0 / secs3,
            peak[i].0 * 1000.0,
            peak[i].1 as f64 / 1000.0
        );
    }
}

#[test]
#[ignore = "Manual DSP load measurement in release mode"]
fn daw_load() {
    let only = std::env::var("ELY_LOAD_ONLY").ok();
    if only.as_deref() == Some("tartar") {
        let mut tails = heavy_of("razlom", 3, &["Growl", "Metalstep", "Riddim"]);
        if let Some(notes) = tails["patterns"][0]["notes"].as_array_mut() {
            notes.retain(|n| n["start"].as_f64() == Some(0.0));
            for n in notes.iter_mut() {
                n["dur"] = json!(0.5);
            }
        }
        measure("3 × Тартар, только хвосты", &tails, 6.0);
        measure(
            "1 × Тартар, аккорды",
            &heavy_of("razlom", 1, &["Metalstep"]),
            4.0,
        );
        measure(
            "3 × Тартар, аккорды",
            &heavy_of("razlom", 3, &["Growl", "Metalstep", "Riddim"]),
            4.0,
        );
        return;
    }
    measure("8 × Сейрен, аккорды", &heavy(8), 4.0);
    {
        let name = "без-названия-8";
        let path = crate::daw::model::music_root().join(format!("{name}.json"));
        if let Ok(text) = std::fs::read_to_string(&path)
            && let Ok(v) = serde_json::from_str::<Value>(&text)
        {
            measure(name, &v, 8.0);
            let mut bare = v.clone();
            bare["mixer"] = json!({});
            measure(&format!("{name} без микшера"), &bare, 8.0);
        }
    }
}

fn playback_fixture() -> (Engine, f64, usize) {
    let path = std::env::var_os("ELY_RT_SONG").expect("ELY_RT_SONG");
    let song: Value = serde_json::from_slice(&std::fs::read(path).unwrap()).unwrap();
    let project = Arc::new(build(&song, &Mode::Song, &[], &[]));
    let start = std::env::var("ELY_RT_BEAT")
        .ok()
        .and_then(|s| s.parse().ok())
        .unwrap_or(0.);
    let secs = std::env::var("ELY_RT_SECS")
        .ok()
        .and_then(|s| s.parse().ok())
        .unwrap_or(8usize);
    assert!(secs > 0);
    let mut e = Engine::new(None, 48000);
    let prepared = prepare(&project, &[], None, 48000);
    let mut active = 0;
    let mut samplers = 0;
    let mut voices = 0;
    let mut sirens = 0;
    for (i, _, generator) in &prepared {
        let channel = &project.chans[*i];
        assert!(
            !matches!(channel.generator, Gen::MissingSample(_)),
            "unavailable sample on channel {}",
            i + 1
        );
        samplers += usize::from(matches!(generator, GenRt::Smp(_)));
        if channel.mute || project.notes[*i].is_empty() {
            continue;
        }
        assert!(
            !matches!(generator, GenRt::Silent),
            "silent generator on channel {}",
            i + 1
        );
        active += 1;
        voices += usize::from(matches!(generator, GenRt::Voice(_)));
        sirens += usize::from(matches!(&channel.generator, Gen::Faust(id, _) if id == "sirin"));
    }
    println!("FIXTURE active={active} voices={voices} sirin={sirens} loaded_samplers={samplers}");
    e.load_with(project, prepared);
    e.command(Cmd::Play(start));
    (e, start, secs)
}

#[test]
#[ignore = "ELY_RT_SONG at 48 kHz with six 128-frame periods buffered"]
fn playback_deadlines() {
    let (mut e, start, secs) = playback_fixture();
    let (mut l, mut r) = ([0.; 128], [0.; 128]);
    let mut costs = Vec::with_capacity(375 * secs);
    let mut debt = 0f64;
    let mut late = 0;
    let mut peak = 0f32;
    let mut hash = 0u64;
    for c in CHAN_NS.iter() {
        c.store(0, Ordering::Relaxed);
    }
    for _ in 0..375 * secs {
        let t = Instant::now();
        e.chunk(128, &mut l, &mut r);
        let dt = t.elapsed().as_secs_f64() * 375.;
        costs.push(dt);
        debt += dt;
        while debt > 6. {
            late += 1;
            debt -= 1.;
        }
        debt = (debt - 1.).max(0.);
        for s in l.into_iter().chain(r) {
            assert!(s.is_finite());
            peak = peak.max(s.abs());
            hash = hash.rotate_left(7) ^ u64::from(s.to_bits());
        }
    }
    costs.sort_by(f64::total_cmp);
    let n = costs.len();
    println!(
        "RT beat {start} secs {secs} load {:.1}% p99 {:.2}ms max {:.2}ms missed {late} peak {peak} hash {hash:x}",
        100. * costs.iter().sum::<f64>() / n as f64,
        costs[n * 99 / 100] * 1000. / 375.,
        costs[n - 1] * 1000. / 375.
    );
    println!(
        "ms/s {:?}",
        CHAN_NS
            .iter()
            .take(e.chans.len())
            .map(|c| c.load(Ordering::Relaxed) / 1_000_000 / secs as u64)
            .collect::<Vec<_>>()
    );
    assert!(peak > 0.0001);
    assert_eq!(late, 0, "исчерпан запас шести блоков");
}

#[test]
#[ignore = "ELY_RT_SONG queue consumption at 48 kHz with 128-frame periods"]
fn playback_clocked() {
    use crate::daw::io::{Queue, Ring};

    let (mut engine, start, secs) = playback_fixture();
    let ring = Arc::new(Ring::new(32768));
    let queue = Queue::new(32768);
    let mut left = [0.0; SPAN];
    let mut right = [0.0; SPAN];
    let mut mic = [0.0; SPAN];
    let target = 6 * 128;
    let mut fill = |engine: &mut Engine, ready: usize| {
        let n = (target - ready).min(SPAN);
        queue.pop_into(&mut mic[..n]);
        engine.feed(&mic[..n]);
        engine.chunk(n, &mut left[..n], &mut right[..n]);
        assert_eq!(ring.push(&left[..n], &right[..n]), n);
    };
    while ring.ready() < target {
        fill(&mut engine, ring.ready());
    }
    crate::daw::pool::mark_audio();
    let output = ring.clone();
    let producer = std::thread::current();
    let reader = std::thread::spawn(move || {
        let mut buf = [0.0; 256];
        let mut missed = 0;
        let mut first = None;
        let mut minimum = target;
        let mut peak = 0.0_f32;
        let mut hash = 0_u64;
        let mut jitter = Duration::ZERO;
        let epoch = Instant::now();
        for block in 0..375 * secs {
            let clock = epoch + Duration::from_nanos(block as u64 * 1_000_000_000 / 375);
            std::thread::sleep(clock.saturating_duration_since(Instant::now()));
            jitter = jitter.max(clock.elapsed());
            minimum = minimum.min(output.ready());
            if output.pop(&mut buf, 2) < 128 {
                missed += 1;
                first.get_or_insert(block);
            }
            producer.unpark();
            for sample in buf {
                assert!(sample.is_finite());
                peak = peak.max(sample.abs());
                hash = hash.rotate_left(7) ^ u64::from(sample.to_bits());
            }
        }
        (missed, first, minimum, peak, hash, jitter)
    });
    let mut published = Instant::now();
    let mut slowest = Duration::ZERO;
    let mut slow_at = Duration::ZERO;
    let origin = Instant::now();
    while !reader.is_finished() {
        let ready = ring.ready();
        if ready < target {
            let begin = Instant::now();
            fill(&mut engine, ready);
            let elapsed = begin.elapsed();
            if elapsed > slowest {
                slowest = elapsed;
                slow_at = begin.duration_since(origin);
            }
        } else {
            if published.elapsed() >= Duration::from_millis(15) {
                engine.publish(ring.ready());
                published = Instant::now();
            }
            std::thread::park_timeout(Duration::from_micros(666));
        }
        if published.elapsed() > Duration::from_millis(30) {
            engine.publish(ring.ready());
            published = Instant::now();
        }
    }
    let (missed, first, minimum, peak, hash, jitter) = reader.join().unwrap();
    println!(
        "CLOCKED beat={start} secs={secs} blocks={} missed={missed} first={first:?} min_ready={minimum} peak={peak} hash={hash:x} jitter={jitter:?} slowest={slowest:?} at={slow_at:?}",
        375 * secs
    );
    assert!(peak > 0.0001);
    assert_eq!(missed, 0, "очередь не успела за чтением устройства");
}
