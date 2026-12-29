//! Palette — DAW.
pub fn score(hay: &str, query: &str) -> Option<i32> {
    let hay: Vec<char> = hay.to_lowercase().chars().collect();
    let mut total = 0;
    for word in query.to_lowercase().split_whitespace() {
        let mut at = 0usize;
        let mut prev: Option<usize> = None;
        let mut s = 0;
        for qc in word.chars() {
            let found = (at..hay.len()).find(|&i| hay[i] == qc)?;
            let start = found == 0 || !hay[found - 1].is_alphanumeric();
            s += if start { 10 } else { 1 };
            if prev == Some(found.wrapping_sub(1)) {
                s += 5;
            }
            s -= (found - at).min(8) as i32 / 2;
            prev = Some(found);
            at = found + 1;
        }
        total += s;
    }
    Some(total)
}

pub const ACTIONS: &[(&str, &str, &str, i32)] = &[
    ("Сохранить пьесу", "Ctrl+S", "save-now", 0),
    ("Отменить", "Ctrl+Z", "undo", 0),
    ("Повторить", "Ctrl+Y", "redo", 0),
    ("Добавить вставку микшера", "микшер", "ins-add", 0),
    ("Свести песню в WAV…", "экспорт", "export", 0),
    (
        "Окно «Звук»: устройства и задержка",
        "аудио",
        "aud-window",
        0,
    ),
    (
        "Элиза: вокальная цепочка",
        "ассистент вокала",
        "assist-vocal",
        0,
    ),
    ("Элиза: мастеринг", "ассистент мастера", "assist-master", 0),
    ("Элиза: аранжировка", "ассистент", "assist-arrange", 0),
    (
        "Элиза: Co-Producer — собрать трек по описанию",
        "кит, ритм, бас, гармония, замер",
        "assist-producer",
        0,
    ),
    ("Метка на плейлисте", "маркер", "marker-add", 0),
    ("Цикл вкл/выкл", "loop", "loop-toggle", 0),
    ("Снэпшот микшера A", "вызвать / сохранить", "snap", 0),
    ("Снэпшот микшера B", "вызвать / сохранить", "snap", 1),
    ("Снэпшот микшера C", "вызвать / сохранить", "snap", 2),
    ("Снэпшот микшера D", "вызвать / сохранить", "snap", 3),
    (
        "Собрать драм-кит из библиотеки…",
        "Cymatics + синтез в 16 пэдов",
        "kit-ask",
        0,
    ),
    (
        "Переиндексировать библиотеки",
        "Cymatics и подключённые",
        "lib-rebuild",
        0,
    ),
];

pub const GEN: &[(&str, &str)] = &[
    ("бочка", "kick"),
    ("малый", "snare"),
    ("клэп", "clap"),
    ("хэт", "hat"),
    ("открытый хэт", "openhat"),
    ("перкуссия", "perc"),
    ("808 на тонике", "808"),
    ("бас-ваншот на тонике", "bass"),
    ("FX / импакт", "fx"),
];

fn vst_cached() -> Vec<String> {
    use std::sync::Mutex;
    use std::time::{Duration, Instant};
    static CACHE: Mutex<Option<(Instant, Vec<String>)>> = Mutex::new(None);
    let mut g = CACHE.lock().unwrap_or_else(|e| e.into_inner());
    if let Some((at, list)) = g.as_ref() {
        if at.elapsed() < Duration::from_secs(60) {
            return list.clone();
        }
    }
    let list = super::browser::vst_names();
    *g = Some((Instant::now(), list.clone()));
    list
}

pub struct Entry {
    pub title: String,
    pub hint: String,
    pub action: String,
}

fn all() -> Vec<Entry> {
    let mut out = vec![Entry {
        title: "ACE: трек, луп и стемы".into(),
        hint: "генерация, MIDI, Demucs, импорт в проект".into(),
        action: "daw:ace".into(),
    }];
    for (title, hint, id, a) in ACTIONS {
        out.push(Entry {
            title: (*title).into(),
            hint: (*hint).into(),
            action: format!("daw:act:{id}:{a}"),
        });
    }
    for (title, kind) in GEN {
        out.push(Entry {
            title: format!("Синтез: {title}"),
            hint: "новый канал-сэмплер".into(),
            action: format!("daw:gen:{kind}"),
        });
    }
    for (id, name) in super::voice::NATIVE {
        out.push(Entry {
            title: format!("Синт: {name}"),
            hint: "новый канал".into(),
            action: format!("daw:synth:{id}"),
        });
        for (i, (preset, _)) in super::voice::presets(id).iter().enumerate() {
            out.push(Entry {
                title: format!("Пресет: {name} · {preset}"),
                hint: "новый канал с пресетом".into(),
                action: format!("daw:preset:{id}:{i}"),
            });
        }
    }
    for (_, key, name) in super::model::FX.iter() {
        out.push(Entry {
            title: format!("Эффект: {name}"),
            hint: "на выбранную вставку".into(),
            action: format!("daw:fx:{key}"),
        });
    }
    for name in vst_cached() {
        out.push(Entry {
            title: format!("VST3: {name}"),
            hint: "новый канал".into(),
            action: format!("daw:vst:{name}"),
        });
    }
    for rel in super::shelf::indexed() {
        let stem = std::path::Path::new(&rel)
            .file_stem()
            .map(|s| s.to_string_lossy().into_owned())
            .unwrap_or_default();
        out.push(Entry {
            title: format!("Сэмпл: {stem}"),
            hint: "на выбранный канал".into(),
            action: format!("daw:sample:{rel}"),
        });
    }
    out
}

pub fn find(query: &str, limit: usize) -> Vec<Entry> {
    let q = query.trim();
    let list = all();
    if q.is_empty() {
        return list
            .into_iter()
            .filter(|e| e.action.starts_with("daw:act:"))
            .take(limit)
            .collect();
    }
    let mut scored: Vec<(i32, Entry)> = list
        .into_iter()
        .filter_map(|e| score(&e.title, q).map(|s| (s, e)))
        .collect();
    scored.sort_by(|a, b| {
        b.0.cmp(&a.0)
            .then_with(|| a.1.title.len().cmp(&b.1.title.len()))
    });
    scored.into_iter().take(limit).map(|(_, e)| e).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn fuzzy_prefers_word_starts_and_keeps_order() {
        assert!(score("Эффект: Реверб", "рев").is_some());
        assert!(
            score("Эффект: Реверб", "брв").is_none(),
            "буквы — по порядку"
        );
        let start = score("Эффект: Реверб", "рв").unwrap();
        let middle = score("Эффект: Задержка", "др").unwrap_or(i32::MIN);
        assert!(start > middle);
        assert!(
            score("Пресет: Тартар · Бас · Рык", "тарт рык").is_some(),
            "слова запроса — по отдельности"
        );
    }

    #[test]
    fn the_studio_list_has_synths_effects_and_actions() {
        let rev = find("ревер", 5);
        assert!(
            rev.iter().any(|e| e.action == "daw:fx:reverb"),
            "{:?}",
            rev.iter().map(|e| &e.title).collect::<Vec<_>>()
        );
        assert!(
            find("сейрен", 3)
                .iter()
                .any(|e| e.action.starts_with("daw:synth:sirin")
                    || e.action.starts_with("daw:preset:sirin"))
        );
        assert!(
            !find("", 50).is_empty()
                && find("", 50)
                    .iter()
                    .all(|e| e.action.starts_with("daw:act:"))
        );
        assert!(find("ace", 5).iter().any(|e| e.action == "daw:ace"));
    }
}
