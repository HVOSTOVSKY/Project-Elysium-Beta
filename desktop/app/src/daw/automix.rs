
use std::sync::Arc;

use serde_json::{Value, json};

use super::assistant::Proposal;
use super::mastering::LiveLoud;
use super::model::{self, Mode};
use super::project as pj;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Role {
    Drums,
    Bass,
    Vocal,
    Music,
    Pads,
    Fx,
}

pub(super) const ROLES: [Role; 6] = [
    Role::Drums,
    Role::Bass,
    Role::Vocal,
    Role::Music,
    Role::Pads,
    Role::Fx,
];

impl Role {
    pub(super) fn bus(self) -> &'static str {
        match self {
            Role::Drums => "Шина · Ударные",
            Role::Bass => "Шина · Бас и 808",
            Role::Vocal => "Шина · Вокал",
            Role::Music => "Шина · Музыка",
            Role::Pads => "Шина · Пэды",
            Role::Fx => "Шина · FX",
        }
    }

    fn name(self) -> &'static str {
        match self {
            Role::Drums => "Ударные",
            Role::Bass => "Бас и 808",
            Role::Vocal => "Вокал",
            Role::Music => "Музыка",
            Role::Pads => "Пэды",
            Role::Fx => "FX",
        }
    }
}

pub(super) const REVERB_BUS: &str = "Шина · Ревер";

pub(super) fn role_of(text: &str) -> Role {
    let t = text.to_lowercase();
    let has = |words: &[&str]| words.iter().any(|w| t.contains(w));
    if has(&[
        "impact",
        "riser",
        "sweep",
        "whoosh",
        "uplift",
        "downlift",
        "импакт",
        "райзер",
        "свип",
        " fx",
        "эффект",
    ]) {
        Role::Fx
    } else if has(&["808", "bass", "бас", "суб"]) {
        Role::Bass
    } else if has(&[
        "вокал",
        "vocal",
        "vox",
        "голос",
        "take-",
        "takes/",
        "бэк",
        "адлиб",
        "adlib",
        "⟨rec⟩",
    ]) {
        Role::Vocal
    } else if has(&[
        "kick",
        "бочк",
        "snare",
        "малый",
        "снэр",
        "hat",
        "хэт",
        "clap",
        "хлоп",
        "perc",
        "перк",
        "drum",
        "ударн",
        "тарел",
        "cymbal",
        "crash",
        "ride",
        "tom",
        "shaker",
        "rim",
    ]) {
        Role::Drums
    } else if has(&[
        "pad",
        "пэд",
        "ambience",
        "атмосф",
        "drone",
        "дрон",
        "choir",
        "хор",
        "аура",
    ]) {
        Role::Pads
    } else {
        Role::Music
    }
}

fn sources_text(p: &Value, k: usize) -> String {
    let mut parts = Vec::new();
    for t in p["tracks"].as_array().into_iter().flatten() {
        if t["insert"].as_u64() == Some(k as u64) {
            let rec = if t["instrument"] == "запись" {
                "⟨rec⟩"
            } else {
                ""
            };
            parts.push(format!(
                "{} {} {rec}",
                model::txt(&t["name"]),
                model::txt(&t["sample"])
            ));
        }
    }
    for c in p["clips"].as_array().into_iter().flatten() {
        if c.get("path").is_some() && c["insert"].as_u64() == Some(k as u64) {
            parts.push(format!(
                "{} {}",
                model::txt(&c["name"]),
                model::txt(&c["path"])
            ));
        }
    }
    if parts.is_empty() {
        return String::new();
    }
    parts.push(model::txt(&pj::insert(p, k)["name"]));
    parts.join(" ")
}

fn find_insert(p: &Value, name: &str) -> Option<usize> {
    (1..=pj::n_inserts(p)).find(|&k| pj::insert(p, k)["name"].as_str() == Some(name))
}

fn bus_for(p: &mut Value, name: &str) -> usize {
    find_insert(p, name).unwrap_or_else(|| {
        let k = pj::add_insert(p);
        if let Some(x) = pj::insert_mut(p, k) {
            x["name"] = json!(name);
        }
        k
    })
}

pub(super) fn targets(genre: &str) -> [(Role, f32); 6] {
    let g = genre.to_lowercase();
    if [
        "электрон",
        "edm",
        "хаус",
        "house",
        "техно",
        "techno",
        "дабстеп",
        "dubstep",
        "клуб",
    ]
    .iter()
    .any(|w| g.contains(w))
    {
        [
            (Role::Drums, 0.0),
            (Role::Bass, -1.0),
            (Role::Vocal, -2.0),
            (Role::Music, -4.0),
            (Role::Pads, -7.0),
            (Role::Fx, -8.0),
        ]
    } else if ["поп", "pop", "r&b", "рнб"].iter().any(|w| g.contains(w)) {
        [
            (Role::Vocal, 0.0),
            (Role::Drums, -3.0),
            (Role::Bass, -4.0),
            (Role::Music, -5.0),
            (Role::Pads, -8.0),
            (Role::Fx, -10.0),
        ]
    } else {
        [
            (Role::Vocal, 0.0),
            (Role::Drums, -1.5),
            (Role::Bass, -2.0),
            (Role::Music, -6.0),
            (Role::Pads, -9.0),
            (Role::Fx, -10.0),
        ]
    }
}

pub(super) fn gain_to(measured: f32, anchor: f32, target_lu: f32) -> f32 {
    (anchor + target_lu - measured).clamp(-12.0, 12.0)
}

pub(super) fn max_boost(role: Role) -> f32 {
    match role {
        Role::Fx => 3.0,
        Role::Pads => 6.0,
        _ => 12.0,
    }
}

fn busiest(p: &Value) -> f64 {
    let bpb = model::beats_per_bar(p).max(1.0);
    let clips: Vec<(f64, f64)> = p["clips"]
        .as_array()
        .into_iter()
        .flatten()
        .filter(|c| c["mute"].as_bool() != Some(true))
        .map(|c| {
            let s = c["start"].as_f64().unwrap_or(0.0);
            (s, s + model::clip_beats(p, c))
        })
        .collect();
    let end = clips.iter().map(|c| c.1).fold(0.0, f64::max);
    let mut best = (0usize, 0.0);
    let mut bar = 0.0;
    while bar < end {
        let n = clips
            .iter()
            .filter(|(a, b)| *a < bar + bpb && *b > bar)
            .count();
        if n > best.0 {
            best = (n, bar);
        }
        bar += bpb;
    }
    best.1
}

pub(super) fn plan(p: &Value) -> (Value, Vec<(Role, usize)>, Vec<String>) {
    let mut q = p.clone();
    let mut lines = Vec::new();
    let mut groups: Vec<(Role, Vec<usize>)> = Vec::new();
    let n0 = pj::n_inserts(p);
    let bus_names: Vec<&str> = ROLES.iter().map(|r| r.bus()).chain([REVERB_BUS]).collect();
    for k in 1..=n0 {
        let name = model::txt(&pj::insert(p, k)["name"]);
        if bus_names.contains(&name.as_str()) {
            continue;
        }
        let text = sources_text(p, k);
        if text.is_empty() || pj::insert(p, k)["master"].as_bool() == Some(false) {
            continue;
        }
        let role = role_of(&text);
        match groups.iter_mut().find(|g| g.0 == role) {
            Some(g) => g.1.push(k),
            None => groups.push((role, vec![k])),
        }
    }
    let mut buses = Vec::new();
    for role in ROLES {
        let Some((_, from)) = groups.iter().find(|g| g.0 == role) else {
            if let Some(k) = find_insert(&q, role.bus()) {
                buses.push((role, k));
            }
            continue;
        };
        let bus = bus_for(&mut q, role.bus());
        for &k in from {
            pj::route_to_group(&mut q, k, bus);
        }
        let names: Vec<String> = from
            .iter()
            .map(|&k| model::txt(&pj::insert(p, k)["name"]))
            .collect();
        lines.push(format!(
            "{}: {} → «{}»",
            role.name(),
            names.join(", "),
            role.bus()
        ));
        buses.push((role, bus));
    }
    let bus_of = |r: Role| buses.iter().find(|b| b.0 == r).map(|b| b.1);
    if let (Some(d), Some(b)) = (bus_of(Role::Drums), bus_of(Role::Bass)) {
        let has_comp = pj::insert(&q, b)["fx"]
            .as_array()
            .is_some_and(|f| f.iter().any(|x| x["sidechain_assist"] == true));
        if !has_comp
            && let (Some(mut slot), Some(x)) = (
                super::fx_presets::slot("comp", "Сайдчейн · 808 под бочку", &json!({"key": d})),
                pj::insert_mut(&mut q, b),
            )
        {
            slot["sidechain_assist"] = json!(true);
            pj::arr(x, "fx").insert(0, slot);
        }
        if pj::send_level(&q, d, b).is_none() {
            pj::set_send(&mut q, d, b, Some(0.0));
        }
        lines.push("Бас приседает от ударных: компрессор «Сайдчейн · 808 под бочку» — бочка и 808 не спорят за низ".into());
    }
    let wet: Vec<(Role, f64)> = [(Role::Vocal, 0.22), (Role::Pads, 0.25), (Role::Music, 0.12)]
        .into_iter()
        .filter(|(r, _)| bus_of(*r).is_some())
        .collect();
    if !wet.is_empty() {
        let fresh = find_insert(&q, REVERB_BUS).is_none();
        let rv = bus_for(&mut q, REVERB_BUS);
        if fresh
            && let (Some(slot), Some(x)) = (
                super::fx_presets::slot("reverb", "Посыл · Тёмный длинный (трэп)", &Value::Null),
                pj::insert_mut(&mut q, rv),
            )
        {
            pj::arr(x, "fx").push(slot);
        }
        let mut parts = Vec::new();
        for (r, level) in wet {
            let from = bus_of(r).unwrap_or(0);
            if pj::send_level(&q, from, rv).is_none() {
                pj::set_send(&mut q, from, rv, Some(level));
                parts.push(format!("{} {:.0}%", r.name(), level * 100.0));
            }
        }
        if !parts.is_empty() {
            lines.push(format!(
                "Посыл в «{REVERB_BUS}» (тёмный длинный): {}",
                parts.join(", ")
            ));
        }
    }
    let has_master = q["mixer"]["master"]["fx"]
        .as_array()
        .is_some_and(|f| f.iter().any(|x| x["type"] == "master"));
    if !has_master
        && let Some(slot) =
            super::fx_presets::slot("master", "Стриминг −14 LUFS", &json!({"target": -14.0}))
    {
        pj::arr(&mut q["mixer"]["master"], "fx").push(slot);
        lines.push("Мастер: «Мастер · Стриминг −14 LUFS»".into());
    }
    (q, buses, lines)
}

fn bus_loudness(q: &Value, bus: usize, at: f64, seconds: f64) -> Result<f32, String> {
    let mut song = model::build(q, &Mode::Song, &[], &[]);
    for (k, ins) in song.inserts.iter_mut().enumerate() {
        if k == 0 {
            ins.fx.clear();
        } else {
            ins.solo = k == bus;
            ins.to_master = k == bus;
        }
    }
    let s = super::engine::audition_render(song, at, seconds)?;
    let mut m = LiveLoud::new(s.sr);
    m.feed(&s.l, &s.r);
    Ok(m.integrated())
}

pub(super) fn propose(p: &Value, prompt: &str) -> Result<Proposal, String> {
    if p["clips"].as_array().is_none_or(Vec::is_empty) {
        return Err("В плейлисте нет клипов — сводить нечего.".into());
    }
    let (mut q, buses, mut lines) = plan(p);
    if buses.is_empty() {
        return Err("Не нашёл вставок с источниками: каналы и клипы идут прямо в мастер. Разведи их по вставкам (Ctrl+L в стойке).".into());
    }
    let at = busiest(p);
    let seconds = 16.0;
    let tg = targets(prompt);
    let mut measured = Vec::new();
    for &(role, bus) in &buses {
        let lufs = bus_loudness(&q, bus, at, seconds)?;
        if lufs > -60.0 {
            measured.push((role, bus, lufs));
        }
    }
    let anchor = measured
        .iter()
        .find(|m| m.0 == Role::Vocal)
        .or_else(|| measured.iter().find(|m| m.0 == Role::Drums))
        .or_else(|| measured.iter().max_by(|a, b| a.2.total_cmp(&b.2)))
        .map(|m| (m.0, m.2));
    if let Some((anchor_role, anchor_lufs)) = anchor {
        let base = tg.iter().find(|t| t.0 == anchor_role).map_or(0.0, |t| t.1);
        for &(role, bus, lufs) in &measured {
            let want = tg.iter().find(|t| t.0 == role).map_or(-6.0, |t| t.1) - base;
            let g = gain_to(lufs, anchor_lufs, want).min(max_boost(role));
            let x = pj::insert_mut(&mut q, bus).ok_or("Шина пропала.")?;
            let vol = x["vol"].as_f64().unwrap_or(0.8);
            let next = (vol * 10f64.powf(f64::from(g) / 20.0)).clamp(0.02, 1.5);
            x["vol"] = json!((next * 1000.0).round() / 1000.0);
            lines.push(
                format!(
                    "{}: {:.1} LUFS → цель {:+.1} LU от «{}»: фейдер {:+.1} дБ",
                    role.name(),
                    lufs,
                    want,
                    anchor_role.name(),
                    g
                )
                .replace('.', ",")
                .replace('-', "−"),
            );
        }
    }
    if let Some(slot) = q["mixer"]["master"]["fx"]
        .as_array()
        .and_then(|f| f.iter().position(|x| x["type"] == "master"))
    {
        let target = q["mixer"]["master"]["fx"][slot]["p"]["target"]
            .as_f64()
            .filter(|t| *t < -1.0)
            .unwrap_or(-14.0) as f32;
        match super::mastering::fit_target(&q, slot, target) {
            Ok((fitted, note)) => {
                q = fitted;
                lines.push(format!("Мастер: {note}"));
            }
            Err(e) => lines.push(format!("Мастер не подогнан: {e}")),
        }
    }
    let audition = |v: &Value| {
        super::engine::audition_render(model::build(v, &Mode::Song, &[], &[]), at, 12.0)
    };
    let a = audition(p)?;
    let b = audition(&q)?;
    let bar = 1 + (at / model::beats_per_bar(p).max(1.0)).floor() as i64;
    Ok(Proposal {
        piece: q,
        notes: None,
        a: Some(Arc::new(a)),
        b: Some(Arc::new(b)),
        text: format!("Сведение: {} шин, сравнение с такта {bar}", buses.len()),
        details: lines.join("\n"),
        warning: String::new(),
        picture: None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn roles_come_from_source_names() {
        assert_eq!(role_of("Cymatics - 808 Vista _C_ сэмплер"), Role::Bass);
        assert_eq!(
            role_of("Бочка сэмплер Элиза-кит/Ударные/Бочка.wav"),
            Role::Drums
        );
        assert_eq!(role_of("Запись takes/take-1796.wav ⟨rec⟩"), Role::Vocal);
        assert_eq!(
            role_of("Запись Импорт/Cymatics - 808 Vista _C_.wav  808"),
            Role::Bass,
            "«5»: сэмплер 808 по имени «Запись»"
        );
        assert_eq!(role_of("Cymatics - Light Impact _Taiko_"), Role::Fx);
        assert_eq!(role_of("Cymatics - Tonal Ambience _IceHall_"), Role::Pads);
        assert_eq!(
            role_of("Cymatics - Baptism - 143 BPM G# Min Piano"),
            Role::Music
        );
    }

    fn song() -> Value {
        json!({
            "tempo": 120, "meter": [4, 4],
            "tracks": [
                {"name": "Бочка", "instrument": "элизиум", "ely": {"id": "udar", "params": {}}, "insert": 1},
                {"name": "808", "instrument": "элизиум", "ely": {"id": "razlom", "params": {}}, "insert": 2},
                {"name": "Пэд", "instrument": "элизиум", "ely": {"id": "sirin", "params": {}}, "insert": 3}],
            "patterns": [{"id": 1, "beats": 4.0, "notes": [
                {"track": 0, "pitch": 36, "start": 0, "dur": 0.5, "vel": 120}, {"track": 0, "pitch": 36, "start": 2, "dur": 0.5, "vel": 120},
                {"track": 1, "pitch": 36, "start": 0, "dur": 3.5, "vel": 100}, {"track": 2, "pitch": 60, "start": 0, "dur": 4, "vel": 70}]}],
            "clips": [{"lane": 0, "pattern": 1, "start": 0.0}, {"lane": 0, "pattern": 1, "start": 4.0}],
            "mixer": {"inserts": [{"name": "Бочка"}, {"name": "808"}, {"name": "Пэд"}], "master": {"vol": 0.8}},
        })
    }

    #[test]
    fn the_plan_builds_buses_sidechain_and_sends() {
        let p = song();
        let (q, buses, lines) = plan(&p);
        let bus = |r: Role| buses.iter().find(|b| b.0 == r).map(|b| b.1).expect("шина");
        let (d, b, pads) = (bus(Role::Drums), bus(Role::Bass), bus(Role::Pads));
        assert_eq!(pj::send_level(&q, 1, d), Some(1.0));
        assert_eq!(pj::insert(&q, 1)["master"], false);
        assert_eq!(pj::send_level(&q, d, b), Some(0.0), "ключ сайдчейна");
        assert_eq!(
            pj::insert(&q, b)["fx"][0]["p"]["key"].as_u64(),
            Some(d as u64)
        );
        let rv = find_insert(&q, REVERB_BUS).expect("ревер");
        assert!(pj::send_level(&q, pads, rv).is_some_and(|l| l > 0.1));
        assert_eq!(q["mixer"]["master"]["fx"][0]["type"], "master");
        assert!(lines.len() >= 4, "{lines:?}");
        let (q2, _, _) = plan(&q);
        assert_eq!(
            pj::n_inserts(&q2),
            pj::n_inserts(&q),
            "второй раз — те же шины"
        );
    }

    #[test]
    fn bus_gain_reaches_the_genre_target() {
        assert!((gain_to(-20.0, -16.0, -1.5) - 2.5).abs() < 1e-6);
        assert_eq!(gain_to(-50.0, -10.0, 0.0), 12.0, "не больше ±12");
        assert_eq!(targets("дабстеп")[0], (Role::Drums, 0.0));
        assert_eq!(
            max_boost(Role::Fx),
            3.0,
            "редкие импакты не поднимать на +10"
        );
        assert_eq!(targets("")[0], (Role::Vocal, 0.0));
    }

    #[test]
    fn automix_balances_buses_by_measurement() {
        let got = propose(&song(), "").expect("сведение");
        assert!(got.a.is_some() && got.b.is_some());
        let (_, buses, _) = plan(&song());
        let tg = targets("");
        let loud: Vec<(Role, f32)> = buses
            .iter()
            .map(|&(r, k)| (r, bus_loudness(&got.piece, k, 0.0, 4.0).unwrap()))
            .filter(|x| x.1 > -60.0)
            .collect();
        let anchor = loud.iter().find(|x| x.0 == Role::Drums).expect("ударные").1;
        let base = tg.iter().find(|t| t.0 == Role::Drums).unwrap().1;
        for (r, l) in &loud {
            let want = tg.iter().find(|t| t.0 == *r).unwrap().1 - base;
            assert!(
                (l - anchor - want).abs() < 1.5,
                "{r:?}: {:.1} LU от ударных, цель {want}",
                l - anchor
            );
        }
        assert!(got.details.contains("Мастер"), "{}", got.details);
    }
}

#[cfg(test)]
mod lab {
    #[test]
    #[ignore = "Read-only report on a live MIX_LAB project"]
    fn automix_lab() {
        let id = std::env::var("MIX_LAB").unwrap_or_else(|_| "5".into());
        let p = super::super::mix_lab::load(&id);
        let t = std::time::Instant::now();
        let got =
            super::propose(&p, &std::env::var("MIX_GENRE").unwrap_or_default()).expect("сведение");
        println!(
            "{}\n{}\n— {:.1} с",
            got.text,
            got.details,
            t.elapsed().as_secs_f64()
        );
    }
}
