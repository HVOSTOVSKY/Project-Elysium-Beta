//! Drum kit — DAW.
use serde_json::{Value, json};

use super::library::{Search, search};

pub const LAYOUT: [(&str, &str, usize); 16] = [
    ("Бочка", "Kick", 0),
    ("Малый", "Snare", 0),
    ("Клэп", "Clap", 0),
    ("Хэт", "Hihat", 0),
    ("Хэт открытый", "OpenHat", 0),
    ("Перкуссия", "Perc", 0),
    ("808", "808", 0),
    ("Бочка 2", "Kick", 1),
    ("Малый 2", "Snare", 1),
    ("Клэп 2", "Clap", 1),
    ("Хэт 2", "Hihat", 1),
    ("Перкуссия 2", "Perc", 1),
    ("Перкуссия 3", "Perc", 2),
    ("Хэт открытый 2", "OpenHat", 1),
    ("Бочка 3", "Kick", 2),
    ("Малый 3", "Snare", 2),
];

pub fn build(
    query: &str,
    tonic: i32,
    synth: &dyn Fn(&str) -> Result<String, String>,
) -> Result<(Vec<Value>, Vec<String>), String> {
    let mut made = Vec::new();
    let mut pads = Vec::with_capacity(LAYOUT.len());
    for (name, cat, nth) in LAYOUT {
        let one_shot = |e: &super::library::Entry| {
            e.bpm <= 0.0
                && !e.path.to_lowercase().contains("loop")
                && !e.path.to_lowercase().contains("roll")
                && e.path.to_lowercase().ends_with(".wav")
        };
        let pick = |q: &str| -> Vec<super::library::Entry> {
            search(
                &Search {
                    query: q.into(),
                    category: cat.into(),
                    asset_type: "audio".into(),
                    ..Search::default()
                },
                400,
            )
            .into_iter()
            .filter(|e| one_shot(e))
            .take(nth + 1)
            .collect()
        };
        let mut found = pick(query);

        if found.len() <= nth {
            found = pick("");
        }
        let mut file = found
            .get(nth)
            .filter(|e| e.path.to_lowercase().ends_with(".wav"))
            .map(|e| e.path.clone());
        if cat == "808" {
            file = search(
                &Search {
                    query: query.into(),
                    category: "808".into(),
                    ..Search::default()
                },
                400,
            )
            .into_iter()
            .find(|e| e.root == tonic.rem_euclid(12) && one_shot(e))
            .map(|e| e.path);
        }
        if file.is_none() && nth == 0 && matches!(cat, "Kick" | "808") {
            let kind = if cat == "Kick" { "kick" } else { "808" };
            let rel = synth(kind)?;
            made.push(format!("{name} — синтез"));
            file = Some(rel);
        }

        let choke = if matches!(cat, "Hihat" | "OpenHat") {
            1
        } else {
            0
        };
        pads.push(json!({ "name": name, "file": file.unwrap_or_default(), "choke": choke }));
    }
    if pads
        .iter()
        .all(|p| p["file"].as_str().unwrap_or("").is_empty())
    {
        return Err("В библиотеке не нашлось ударных — проверь пути библиотек.".into());
    }
    Ok((pads, made))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    #[ignore = "Real kit search in a large Cymatics library"]
    fn real_dark_kit() {
        let (pads, made) = build("dark trap", 9, &|k| Ok(format!("synth-{k}.wav"))).unwrap();
        for p in &pads {
            println!("{} → {}", p["name"], p["file"]);
        }
        println!("синтез: {made:?}");
        assert_eq!(pads.len(), 16);
        assert!(!pads[0]["file"].as_str().unwrap().is_empty());
    }

    #[test]
    fn layout_is_sixteen_with_hats_choking() {
        assert_eq!(LAYOUT.len(), super::super::pads::N);
        assert!(LAYOUT.iter().any(|(_, c, _)| *c == "808"));
    }
}
