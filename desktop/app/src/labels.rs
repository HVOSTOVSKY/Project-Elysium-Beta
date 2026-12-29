use crate::{AppWindow, UiLang, s};
use slint::ComponentHandle;
use std::{collections::HashMap, sync::OnceLock};

#[derive(serde::Deserialize)]
struct Pack {
    workstation: HashMap<String, String>,
}

fn load(locale: &str) -> HashMap<String, String> {
    let source = match locale {
        "ru" => include_str!("../../../locales/ru.toml"),
        "ja" => include_str!("../../../locales/ja.toml"),
        "zh" => include_str!("../../../locales/zh.toml"),
        _ => include_str!("../../../locales/en.toml"),
    };
    toml::from_str::<Pack>(source)
        .expect("embedded workstation translations")
        .workstation
}

pub fn t(key: &str) -> &str {
    static LABELS: OnceLock<HashMap<String, String>> = OnceLock::new();
    LABELS
        .get_or_init(|| load(&std::env::var("ELY_LOCALE").unwrap_or_default()))
        .get(key)
        .map(String::as_str)
        .unwrap_or(key)
}

pub fn fill(key: &str, values: &[&str]) -> String {
    let mut pieces = t(key).split("{}");
    let mut out = String::from(pieces.next().unwrap_or_default());
    for value in values {
        out.push_str(value);
        out.push_str(pieces.next().unwrap_or_default());
    }
    out
}

pub fn wire(app: &AppWindow) {
    let lang = app.global::<UiLang>();
    lang.on_translate(|key| s(t(key.as_str())));
    lang.set_ready(true);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn embedded_locales_have_matching_placeholders() {
        let english = load("en");
        assert_eq!(load("unsupported"), english);
        assert_eq!(english["home"], "Home");
        for locale in ["ru", "ja", "zh"] {
            let pack = load(locale);
            assert_eq!(pack.len(), english.len());
            for (key, text) in &english {
                assert!(!pack[key].trim().is_empty());
                assert_eq!(pack[key].matches("{}").count(), text.matches("{}").count());
            }
        }
        assert!(fill("frames", &["A{}B", "24"]).contains("A{}B"));
    }
}
