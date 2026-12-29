use std::sync::Arc;

use serde_json::{Value, json};

use super::{
    assistant::{Ask, Proposal},
    engine,
    mastering::Meter,
    model::{self, InsertDef, Mode},
    project,
};

const PARAMETERS: [(&str, f64, f64); 6] = [
    ("quiet", -56.0, -28.0),
    ("range", 0.0, 20.0),
    ("frequency", 4200.0, 10000.0),
    ("sibilance", 0.0, 12.0),
    ("threshold", -35.0, -10.0),
    ("ratio", 1.0, 5.0),
];

pub(super) fn propose(
    p: &Value,
    insert: usize,
    at: f64,
    profile: usize,
    prompt: &str,
    ask: &Ask<'_>,
) -> Result<Proposal, String> {
    if insert == 0 || project::insert(p, insert).is_null() {
        return Err("Выбери отдельную вставку вокала.".into());
    }
    let mut before = model::build(p, &Mode::Song, &[], &[]);
    before.audio.retain(|clip| clip.insert == insert);
    for (channel, notes) in before.chans.iter_mut().zip(&mut before.notes) {
        if channel.insert != insert {
            notes.clear();
        }
    }
    before.inserts[0] = InsertDef::default();
    for strip in &mut before.inserts {
        strip.sends.clear();
    }
    before.inserts[insert].to_master = true;
    before.autos.retain(|a| match a.target {
        model::Target::InsVol(k)
        | model::Target::InsPan(k)
        | model::Target::FxMix(k, _)
        | model::Target::FxParam(k, _, _) => k == insert,
        _ => true,
    });
    let seconds = ((before.length - at) * 60.0 / before.tempo).clamp(0.5, 12.0);
    let a = engine::audition_render(before.clone(), at, seconds)?;
    if a.peak < 0.0004 {
        return Err("На этой вставке от курсора нет слышимого сигнала. Проверь маршрут и положение курсора.".into());
    }

    let measured = Meter::read(&a);
    let mut settings = [
        [-48.0, 7.0, 6700.0, 4.0, -18.0, 2.0],
        [-43.0, 12.0, 6500.0, 7.0, -23.0, 3.0],
        [-41.0, 15.0, 7200.0, 8.0, -25.0, 4.0],
    ][profile.min(2)];
    let answer = if prompt.is_empty() {
        Value::Null
    } else {
        ask(
            "vocal",
            json!({"measurements":measured.context(), "settings":settings, "seconds":seconds}),
        )?
    };
    if let Some(values) = answer["vocal"].as_object() {
        for (i, (key, lo, hi)) in PARAMETERS.iter().copied().enumerate() {
            if let Some(value) = values.get(key) {
                settings[i] = value
                    .as_f64()
                    .filter(|v| (lo..=hi).contains(v))
                    .ok_or_else(|| format!("Элиза вернула недопустимое значение для {key}."))?;
            }
        }
    }
    let [quiet, range, frequency, sibilance, threshold, ratio] = settings;
    let k = profile.min(2);
    let named = [
        (
            "vocal_expand",
            ["Деликатно", "Сохранить тихие окончания", "Прибрать паузы"][k],
            json!({"threshold":quiet, "range":range}),
        ),
        ("eq", "Вокал · Чистка: срез 90 Гц и гул 300", Value::Null),
        (
            "deesser",
            ["Мягкие сибилянты", "Яркий вокал", "Трэп · После яркого EQ"][k],
            json!({"frequency":frequency, "amount":sibilance}),
        ),
        (
            "comp",
            [
                "Вокал · Мягко 2:1",
                "Вокал · Ровный лид 4:1",
                "Вокал · Плотный трэп 6:1",
            ][k],
            json!({"threshold":threshold, "ratio":ratio, "makeup":0, "key":0}),
        ),
    ];
    let chain: Vec<Value> = named
        .iter()
        .map(|(kind, preset, over)| {
            super::fx_presets::slot(kind, preset, over)
                .ok_or_else(|| format!("Нет пресета «{preset}»."))
        })
        .collect::<Result<_, _>>()?;
    let preset_names: Vec<String> = chain.iter().map(|c| model::txt(&c["preset"])).collect();
    let mut after = p.clone();
    let dest = project::insert_mut(&mut after, insert).unwrap();
    let fx = project::arr(dest, "fx");
    let at_slot = fx
        .iter()
        .position(|v| v["vocal_assist"] == true)
        .unwrap_or(fx.len());
    fx.retain(|v| v["vocal_assist"] != true);
    if fx.len() + chain.len() > 10 {
        return Err("Не хватает свободных слотов для вокальной цепочки.".into());
    }
    let at_slot = at_slot.min(fx.len());
    for (n, mut slot) in chain.into_iter().enumerate() {
        slot["vocal_assist"] = json!(true);
        fx.insert(at_slot + n, slot);
    }
    let preview = InsertDef::from_json(dest, false);
    before.inserts[insert].fx = preview.fx;
    let b = engine::audition_render(before, at, seconds)?;
    let note = model::txt(&answer["summary"]);
    let details = format!(
        "Экспандер −{range:.0} дБ · EQ: срез 90 Гц, −3 дБ у 300 Гц · Де-эссер {frequency:.0} Гц, −{sibilance:.0} дБ · Компрессор {ratio:.0}:1\nПресеты: {}\n{note}",
        preset_names.join(" → ")
    );
    let peak_after = 20.0 * f64::from(b.peak.max(1e-8)).log10();
    Ok(Proposal {
        piece: after,
        notes: None,
        a: Some(Arc::new(a)),
        b: Some(Arc::new(b)),
        text: format!(
            "Вокальная цепочка · {:.1} → {peak_after:.1} dBFS по пику",
            measured.peak
        ),
        details,
        warning: String::new(),
        picture: None,
    })
}
