
use std::sync::Arc;

use serde::Deserialize;
use serde_json::{Value, json};

use super::assistant::Proposal;
use super::{engine, mastering, model, project as pj, reference, shelf, voice};

#[derive(Clone, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Route {
    pub kind: String,
    pub from: usize,
    pub to: usize,
    #[serde(default)]
    pub level_pct: Option<u32>,
    #[serde(default)]
    pub pre: Option<bool>,
}

#[derive(Clone, Default, Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Query {
    pub text: String,
    #[serde(default)]
    pub bpm: u32,
    #[serde(default)]
    pub key: String,
    #[serde(default)]
    pub kind: Option<String>,
}

fn name_of(p: &Value, ins: usize) -> String {
    let n = model::txt(&pj::insert(p, ins)["name"]);
    if ins == 0 {
        "Мастер".into()
    } else if n.is_empty() {
        format!("Вставка {ins}")
    } else {
        n
    }
}

fn text_only(piece: &Value, text: String, details: String) -> Proposal {
    Proposal {
        piece: piece.clone(),
        notes: None,
        a: None,
        b: None,
        text,
        details,
        warning: String::new(),
        picture: None,
    }
}

pub(super) fn route(piece: &Value, routes: &[Route]) -> Result<Proposal, String> {
    if !(1..=8).contains(&routes.len()) {
        return Err("Маршрут: от одного до восьми соединений.".into());
    }
    let n = pj::n_inserts(piece);
    let mut after = piece.clone();
    let mut lines = Vec::new();
    for r in routes {
        let to_ok = (1..=n).contains(&r.to);
        match r.kind.as_str() {
            "group" if to_ok && (1..=n).contains(&r.from) && r.from != r.to => {
                pj::route_to_group(&mut after, r.from, r.to);
                lines.push(format!(
                    "{} → группа {}",
                    name_of(piece, r.from),
                    name_of(piece, r.to)
                ));
            }
            "send" if to_ok && (1..=n).contains(&r.from) && r.from != r.to => {
                let level = f64::from(r.level_pct.unwrap_or(30).min(100)) / 100.0;
                pj::set_send(&mut after, r.from, r.to, Some(level));
                if r.pre == Some(true) && !pj::send_pre(&after, r.from, r.to) {
                    pj::toggle_send_pre(&mut after, r.from, r.to);
                }
                lines.push(format!(
                    "посыл {} → {} · {:.0}%{}",
                    name_of(piece, r.from),
                    name_of(piece, r.to),
                    level * 100.0,
                    if r.pre == Some(true) {
                        " · до фейдера"
                    } else {
                        ""
                    }
                ));
            }
            "sidechain" if to_ok && r.from <= n && r.from != r.to => {
                let x = pj::insert_mut(&mut after, r.to).ok_or("Нет вставки.")?;
                let fx = pj::arr(x, "fx");
                if let Some(c) = fx.iter_mut().find(|f| f["type"] == "comp") {
                    c["p"]["key"] = json!(r.from);
                    lines.push(format!(
                        "компрессор {} слушает {}",
                        name_of(piece, r.to),
                        name_of(piece, r.from)
                    ));
                } else if let Some(e) = fx.iter_mut().find(|f| f["type"] == "eq") {
                    e["p"]["dyn_sc"] = json!(r.from);
                    lines.push(format!(
                        "динамический EQ {} слушает {}",
                        name_of(piece, r.to),
                        name_of(piece, r.from)
                    ));
                } else if fx.len() < 10 {
                    let duck = super::fx_presets::slot(
                        "comp",
                        "Сайдчейн · 808 под бочку",
                        &json!({"key": r.from}),
                    )
                    .ok_or("Нет пресета «Сайдчейн · 808 под бочку».")?;
                    fx.push(duck);
                    lines.push(format!(
                        "{}: новый компрессор — приседает от {}",
                        name_of(piece, r.to),
                        name_of(piece, r.from)
                    ));
                } else {
                    return Err(format!(
                        "На вставке {} нет места для компрессора.",
                        name_of(piece, r.to)
                    ));
                }
            }
            "channel" if to_ok && after["tracks"].get(r.from).is_some() => {
                after["tracks"][r.from]["insert"] = json!(r.to);
                lines.push(format!(
                    "канал «{}» → {}",
                    model::txt(&piece["tracks"][r.from]["name"]),
                    name_of(piece, r.to)
                ));
            }
            _ => {
                return Err(format!(
                    "Соединение «{}» {}→{} не подходит проекту.",
                    r.kind, r.from, r.to
                ));
            }
        }
    }
    Ok(Proposal {
        piece: after,
        notes: None,
        a: None,
        b: None,
        text: "Маршрут микшера".into(),
        details: lines.join("\n"),
        warning: String::new(),
        picture: None,
    })
}

fn bpm_close(a: f32, b: f32) -> bool {
    if a <= 0.0 || b <= 0.0 {
        return false;
    }
    [1.0f32, 2.0, 0.5]
        .iter()
        .any(|k| ((a * k) - b).abs() / b < 0.06)
}

pub(super) fn find(piece: &Value, q: &Query) -> Result<Proposal, String> {
    let kind = q.kind.clone().unwrap_or_else(|| "any".into());
    let words = q.text.trim();
    let mut hits: Vec<(i32, String)> = Vec::new();
    if kind != "preset" {
        for rel in shelf::indexed() {
            let card = shelf::cached(&model::samples_root().join(&rel));
            let stem = std::path::Path::new(&rel)
                .file_stem()
                .map(|s| s.to_string_lossy().into_owned())
                .unwrap_or_default();
            let mut score = if words.is_empty() {
                0
            } else {
                let Some(s) = super::palette::score(&rel, words) else {
                    continue;
                };
                s
            };
            if let Some(c) = &card {
                let ok_kind = match kind.as_str() {
                    "drums" => c.kind == shelf::Kind::Drum,
                    "loop" => matches!(c.kind, shelf::Kind::Loop | shelf::Kind::Drum),
                    "oneshot" => c.kind == shelf::Kind::Oneshot,
                    _ => true,
                };
                if !ok_kind {
                    continue;
                }
                if q.bpm > 0 {
                    if bpm_close(c.bpm, q.bpm as f32) {
                        score += 15
                    } else if c.bpm > 0.0 {
                        score -= 10
                    }
                }
                if !q.key.is_empty() && !c.key.is_empty() {
                    if shelf::near_key(&c.key, &q.key) {
                        score += 12
                    } else {
                        score -= 8
                    }
                }
                let what = if c.bpm > 0.0 {
                    format!(" · {:.0} BPM", c.bpm)
                } else {
                    String::new()
                };
                let key = if c.key.is_empty() {
                    String::new()
                } else {
                    format!(" · {}", c.key)
                };
                hits.push((score, format!("сэмпл: {stem}{what}{key}")));
            } else {
                hits.push((score, format!("сэмпл: {stem}")));
            }
        }
    }
    if matches!(kind.as_str(), "any" | "preset") {
        for (id, synth) in voice::NATIVE {
            for (preset, _) in voice::presets(id) {
                let hay = format!("{synth} {preset}");
                if let Some(s) = if words.is_empty() {
                    Some(0)
                } else {
                    super::palette::score(&hay, words)
                } {
                    hits.push((s, format!("пресет: {synth} · {preset}")));
                }
            }
        }
    }
    hits.sort_by_key(|hit| std::cmp::Reverse(hit.0));
    hits.truncate(8);
    if hits.is_empty() {
        return Ok(text_only(
            piece,
            "Ничего подходящего не нашлось".into(),
            format!("Запрос: «{words}»"),
        ));
    }
    let details = hits
        .into_iter()
        .map(|(_, t)| t)
        .collect::<Vec<_>>()
        .join("\n");
    Ok(text_only(
        piece,
        format!("Нашла по «{words}» — добавь из браузера или Ctrl+K"),
        details,
    ))
}

pub(super) fn resonance(p: &reference::Profile, min_db: f32) -> Option<(f32, f32)> {
    (2..reference::BANDS - 2)
        .filter(|&b| (150.0..6_000.0).contains(&reference::center(b)))
        .map(|b| {
            let around = (p.bands[b - 2] + p.bands[b - 1] + p.bands[b + 1] + p.bands[b + 2]) / 4.0;
            (reference::center(b), p.bands[b] - around)
        })
        .filter(|(_, d)| *d >= min_db)
        .max_by(|a, b| a.1.total_cmp(&b.1))
}

pub(super) fn starting_chain(
    lufs: f64,
    peak_db: f64,
    prof: Option<&reference::Profile>,
) -> Vec<Value> {
    let mut out = Vec::new();
    if let Some((hz, over)) = prof.and_then(|p| resonance(p, 2.5)) {
        out.push(json!({"type": "eq", "on": true, "mix": 1.0, "p": {"p1_f": hz, "p1_q": 2.0, "p1_g": 0.0, "dyn1_thr": -30.0,
            "dyn1_rng": -(over.clamp(2.0, 6.0)), "dyn_att": 5.0, "dyn_rel": 120.0}}));
    }
    let threshold = (lufs + 4.0).clamp(-40.0, -6.0);
    out.extend(super::fx_presets::slot(
        "comp",
        "Склейка микса",
        &json!({"threshold": threshold.round(), "makeup": 0, "key": 0}),
    ));
    let crest = (peak_db - lufs).max(0.0);
    out.extend(super::fx_presets::slot(
        "clipper",
        "Мастер · Перед ограничителем",
        &json!({"drive": (crest - 12.0).clamp(0.0, 6.0).round()}),
    ));
    out
}

pub(super) fn analyze(piece: &Value, insert: usize, at: f64) -> Result<Proposal, String> {
    if insert > pj::n_inserts(piece) {
        return Err("Нет такой вставки.".into());
    }
    let solo = |p: &Value| {
        let mut pr = model::build(p, &model::Mode::Song, &[], &[]);
        if insert > 0 {
            pr.audio.retain(|c| c.insert == insert);
            for (c, n) in pr.chans.iter_mut().zip(pr.notes.iter_mut()) {
                if c.insert != insert {
                    n.clear();
                }
            }
            pr.inserts[0] = model::InsertDef::default();
            for s in &mut pr.inserts {
                s.sends.clear();
            }
            pr.inserts[insert].to_master = true;
        }
        pr
    };
    let seconds = mastering::SECONDS;
    let a = engine::audition_render(solo(piece), at, seconds)?;
    if a.peak < 0.0004 {
        return Err("На этой вставке у курсора тишина — анализировать нечего.".into());
    }
    let m = mastering::Meter::read(&a);
    let mono: Vec<f32> = a.l.iter().zip(&a.r).map(|(l, r)| (l + r) * 0.5).collect();
    let prof = reference::profile(&mono, a.sr);
    let chain = starting_chain(m.loudness, m.peak, prof.as_ref());
    let mut after = piece.clone();
    let x = pj::insert_mut(&mut after, insert).ok_or("Нет вставки.")?;
    let fx = pj::arr(x, "fx");
    let at_slot = fx
        .iter()
        .position(|v| v["analyze_assist"] == true)
        .unwrap_or(fx.len());
    fx.retain(|v| v["analyze_assist"] != true);
    if fx.len() + chain.len() > 10 {
        return Err("Не хватает свободных слотов для стартовой цепочки.".into());
    }
    let at_slot = at_slot.min(fx.len());
    for (n, slot) in chain.iter().enumerate() {
        let mut slot = slot.clone();
        slot["analyze_assist"] = json!(true);
        fx.insert(at_slot + n, slot);
    }
    let b = engine::audition_render(solo(&after), at, seconds)?;
    let res = prof.as_ref().and_then(|p| resonance(p, 2.5));
    let details = format!(
        "Замер: {:.1} LUFS, пик {:.1} dBFS, пик-фактор {:.1} дБ{}\nКомпрессор «Склейка микса»: порог {:.0} дБ, 2:1 · Клиппер «Мастер · Перед ограничителем»: потолок −1 дБ, вход +{:.0} дБ",
        m.loudness,
        m.peak,
        m.peak - m.loudness,
        res.map(|(hz, d)| format!(
            "\nРезонанс {hz:.0} Гц (+{d:.1} дБ над соседями) — динамический EQ его прижимает"
        ))
        .unwrap_or_default(),
        (m.loudness + 4.0).clamp(-40.0, -6.0),
        (m.peak - m.loudness - 12.0).clamp(0.0, 6.0)
    );
    Ok(Proposal {
        piece: after,
        notes: None,
        a: Some(Arc::new(a)),
        b: Some(Arc::new(b)),
        text: format!("Стартовая цепочка для «{}»", name_of(piece, insert)),
        details,
        warning: String::new(),
        picture: None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn piece() -> Value {
        json!({"tracks": [{"name": "Бочка", "insert": 1}, {"name": "Бас", "insert": 2}],
            "mixer": {"master": {}, "inserts": [{"name": "Бочка", "fx": []}, {"name": "Бас", "fx": []}, {"name": "Шина", "fx": []}]}})
    }

    #[test]
    fn sidechain_puts_a_ducking_compressor_and_groups_route() {
        let p = piece();
        let got = route(
            &p,
            &[
                Route {
                    kind: "sidechain".into(),
                    from: 1,
                    to: 2,
                    level_pct: None,
                    pre: None,
                },
                Route {
                    kind: "group".into(),
                    from: 2,
                    to: 3,
                    level_pct: None,
                    pre: None,
                },
                Route {
                    kind: "send".into(),
                    from: 1,
                    to: 3,
                    level_pct: Some(40),
                    pre: Some(true),
                },
            ],
        )
        .unwrap();
        let bass = pj::insert(&got.piece, 2);
        assert_eq!(bass["fx"][0]["type"], "comp");
        assert_eq!(bass["fx"][0]["p"]["key"], 1);
        assert_eq!(bass["master"], false);
        assert_eq!(pj::send_level(&got.piece, 2, 3), Some(1.0));
        assert!(pj::send_pre(&got.piece, 1, 3));
        assert!(
            route(
                &p,
                &[Route {
                    kind: "group".into(),
                    from: 2,
                    to: 9,
                    level_pct: None,
                    pre: None
                }]
            )
            .is_err()
        );
    }

    #[test]
    fn analysis_numbers_come_from_the_measurement() {
        let chain = starting_chain(-18.0, -2.0, None);
        assert_eq!(chain.len(), 2, "без резонанса — без EQ");
        assert_eq!(chain[0]["p"]["threshold"], json!(-14.0));
        assert_eq!(
            chain[0]["preset"], "Склейка микса",
            "основа — пресет по имени"
        );
        assert_eq!(
            chain[1]["p"]["drive"],
            json!(4.0),
            "пик-фактор 16 дБ → вход +4"
        );
        let mut bands = [0.0f32; reference::BANDS];
        let b = (0..reference::BANDS)
            .find(|&b| reference::center(b) > 900.0)
            .unwrap();
        bands[b] = 5.0;
        let prof = reference::Profile {
            bands,
            crest_db: 12.0,
        };
        let with_eq = starting_chain(-18.0, -6.0, Some(&prof));
        assert_eq!(with_eq[0]["type"], "eq");
        assert!(
            (with_eq[0]["p"]["p1_f"].as_f64().unwrap() - f64::from(reference::center(b))).abs()
                < 1.0
        );
    }
}
