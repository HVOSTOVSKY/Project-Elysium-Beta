use std::sync::Arc;

use serde_json::{Value, json};

use super::{
    assistant::{Ask, Proposal},
    engine,
    model::{self, Mode},
    timeline::Span,
};

pub(super) fn arrange(
    piece: &Value,
    span: Span,
    at: f64,
    ask: &Ask<'_>,
) -> Result<Proposal, String> {
    let clips = piece["clips"].as_array().ok_or("В плейлисте нет клипов.")?;
    let start = |c: &Value| c["start"].as_f64().unwrap_or_default();
    let mut candidates = Vec::new();
    for clip in clips {
        let left = start(clip);
        let right = left + model::clip_beats(piece, clip);
        if !span.contains(left) || right > span.end + 1e-6 || clip.get("auto").is_some() {
            continue;
        }
        let name = if let Some(id) = clip["pattern"].as_i64() {
            model::pattern(piece, id)
                .map(|p| model::txt(&p["name"]))
                .unwrap_or_default()
        } else {
            std::path::Path::new(clip["path"].as_str().unwrap_or(""))
                .file_stem()
                .map(|s| s.to_string_lossy().chars().take(80).collect())
                .unwrap_or_default()
        };
        if name.is_empty() {
            continue;
        }
        let position = at + left - span.start;
        let occupied = clips.iter().any(|existing| {
            let e = start(existing);
            existing["lane"].as_i64().unwrap_or_default()
                == clip["lane"].as_i64().unwrap_or_default()
                && e < position + (right - left) - 1e-6
                && e + model::clip_beats(piece, existing) > position + 1e-6
        });
        if !occupied {
            candidates.push((clip, name, position));
        }
        if candidates.len() > 48 {
            return Err("Выдели фрагмент с 48 клипами или меньше.".into());
        }
    }
    if candidates.is_empty() {
        return Err("Нет целых клипов, которые можно перенести без наложения. Поставь курсор в свободное место.".into());
    }
    let items: Vec<Value> = candidates
        .iter()
        .enumerate()
        .map(|(i, (clip, name, _))| {
            json!([
                i,
                name.chars().take(80).collect::<String>(),
                clip["lane"],
                start(clip) - span.start,
                model::clip_beats(piece, clip)
            ])
        })
        .collect();
    let response = ask(
        "arrange",
        json!({"clips":items, "duration":span.end-span.start,"tempo":piece["tempo"]}),
    )?;
    let ids = response["clips"]
        .as_array()
        .filter(|ids| !ids.is_empty())
        .ok_or("Элиза не выбрала клипы.")?;
    let mut after = piece.clone();
    let mut unique = std::collections::HashSet::new();
    let mut used = Vec::new();
    for item in ids {
        let i = item.as_u64().ok_or("Элиза вернула неверный номер клипа.")? as usize;
        let (clip, name, location) = candidates
            .get(i)
            .ok_or("Элиза выбрала клип вне выделенного участка.")?;
        if !unique.insert(i) {
            return Err("Элиза повторила номер клипа.".into());
        }
        let mut copy = (*clip).clone();
        copy["start"] = json!(location);
        after["clips"].as_array_mut().unwrap().push(copy);
        used.push(name.as_str());
    }
    let seconds = ((span.end - span.start) * 60.0
        / piece["tempo"].as_f64().unwrap_or(120.0).clamp(20.0, 400.0))
    .min(12.0);
    let preview = |p| {
        engine::audition_render(model::build(p, &Mode::Song, &[], &[]), at, seconds).map(Arc::new)
    };
    let (a, b, warning) = match (preview(piece), preview(&after)) {
        (Ok(a), Ok(b)) => (Some(a), Some(b), String::new()),
        (Err(e), _) | (_, Err(e)) => (None, None, format!("Предпрослушивание недоступно: {e}")),
    };
    Ok(Proposal {
        piece: after,
        notes: None,
        a,
        b,
        text: model::txt(&response["summary"]),
        details: format!("Клипы в черновике ({})\n{}", used.len(), used.join(" · ")),
        warning,
        picture: None,
    })
}
