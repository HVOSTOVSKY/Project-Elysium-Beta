
#[derive(Clone, Debug, PartialEq)]
pub enum Val {
    Bool(bool),
    Num(String),
    Str(String),
}

#[derive(Clone, Debug)]
pub struct Field {
    pub line: usize,
    pub section: String,
    pub key: String,
    pub val: Val,
    pub note: String,
}

pub const ENUMS: [(&str, &[&str]); 4] = [
    ("safety.approvals", &["manual", "off"]),
    ("router.mode", &["preset", "ask", "auto", "off"]),
    ("web.backend", &["searxng", "duckduckgo"]),
    ("webui.role", &["admin", "guest"]),
];

pub fn title(section: &str) -> &str {
    match section {
        "model" => "Модель",
        "agent" => "Агент",
        "router" => "Маршрутизатор",
        "web" => "Поиск в сети",
        "memory" => "Память",
        "gm" => "Игра",
        "comfyui" => "ComfyUI",
        "telegram" => "Telegram",
        "rss" => "Новости",
        "webui" => "Панель",
        "safety" => "Безопасность",
        "tom" => "Теория разума",
        "will" => "Воля",
        "imagegen" => "Рисование",
        "paths" => "Пути",
        s => s,
    }
}

fn scalar(line: &str) -> Option<(String, String, String, String, String)> {
    let indent: String = line.chars().take_while(|c| c.is_whitespace()).collect();
    let rest = &line[indent.len()..];
    let key_len =
        rest.find(|c: char| !(c.is_ascii_alphanumeric() || c == '_' || c == '.' || c == '-'))?;
    if key_len == 0 {
        return None;
    }
    let key = &rest[..key_len];
    let after = &rest[key_len..];
    let eq = after.find('=')?;
    if !after[..eq].trim().is_empty() {
        return None;
    }
    let sep_end = eq
        + 1
        + after[eq + 1..]
            .chars()
            .take_while(|c| c.is_whitespace())
            .map(|c| c.len_utf8())
            .sum::<usize>();
    let sep = &after[..sep_end];
    let val = &after[sep_end..];
    let (raw, tail) = if val.starts_with('"') {
        let mut end = None;
        let mut esc = false;
        for (i, c) in val.char_indices().skip(1) {
            if esc {
                esc = false;
            } else if c == '\\' {
                esc = true;
            } else if c == '"' {
                end = Some(i + 1);
                break;
            }
        }
        let end = end?;
        (&val[..end], &val[end..])
    } else {
        let end = val
            .find(|c: char| c.is_whitespace() || c == '#')
            .unwrap_or(val.len());
        (&val[..end], &val[end..])
    };
    let ok = raw == "true"
        || raw == "false"
        || raw.starts_with('"')
        || raw
            .trim_start_matches('-')
            .replace('.', "")
            .chars()
            .all(|c| c.is_ascii_digit())
            && !raw.is_empty();
    let tail_ok = tail.trim().is_empty() || tail.trim_start().starts_with('#');
    if !ok || !tail_ok {
        return None;
    }
    Some((
        indent,
        key.to_string(),
        sep.to_string(),
        raw.to_string(),
        tail.to_string(),
    ))
}

pub fn parse(text: &str) -> Vec<Field> {
    let mut out = Vec::new();
    let mut section = String::new();
    for (i, line) in text.lines().enumerate() {
        let t = line.trim();
        if t.starts_with('[') && !t.starts_with("[[") {
            if let Some(end) = t.find(']') {
                section = t[1..end].trim().to_string();
            }
            continue;
        }
        let Some((_, key, _, raw, tail)) = scalar(line) else {
            continue;
        };
        let val = if raw == "true" || raw == "false" {
            Val::Bool(raw == "true")
        } else if raw.starts_with('"') {
            let v: String =
                serde_json::from_str(&raw).unwrap_or_else(|_| raw.trim_matches('"').to_string());
            if v == "***" {
                continue; // Text-only secret
            }
            Val::Str(v)
        } else {
            Val::Num(raw.clone())
        };
        let note = tail.trim().trim_start_matches('#').trim().to_string();
        out.push(Field {
            line: i,
            section: section.clone(),
            key,
            val,
            note,
        });
    }
    out
}

pub fn choices(f: &Field, all: &[Field]) -> Option<Vec<String>> {
    let id = format!("{}.{}", f.section, f.key);
    if let Some((_, list)) = ENUMS.iter().find(|(k, _)| *k == id) {
        return Some(list.iter().map(|s| s.to_string()).collect());
    }
    let prefix = if f.key.ends_with("_profile") {
        "profiles."
    } else if f.key.ends_with("_preset") {
        "model.presets."
    } else {
        return None;
    };
    let mut names: Vec<String> = Vec::new();
    for x in all.iter().filter(|x| x.section.starts_with(prefix)) {
        let n = x.section[prefix.len()..]
            .split('.')
            .next()
            .unwrap_or("")
            .to_string();
        if !n.is_empty() && !names.contains(&n) {
            names.push(n);
        }
    }
    if let Val::Str(v) = &f.val
        && !names.contains(v)
    {
        names.insert(0, v.clone());
    }
    Some(names)
}

pub fn set(text: &str, line: usize, value: &str) -> String {
    let mut lines: Vec<String> = text.lines().map(str::to_string).collect();
    if let Some(l) = lines.get(line).cloned()
        && let Some((indent, key, sep, raw, tail)) = scalar(&l)
    {
        let new_raw = if raw == "true" || raw == "false" {
            if value == "true" {
                "true".to_string()
            } else {
                "false".to_string()
            }
        } else if raw.starts_with('"') {
            serde_json::to_string(value).unwrap_or_default()
        } else {
            let v = value.trim().replace(',', ".");
            if v.parse::<f64>().is_ok() { v } else { raw }
        };
        lines[line] = format!("{indent}{key}{sep}{new_raw}{tail}");
    }
    let mut out = lines.join("\n");
    if text.ends_with('\n') {
        out.push('\n');
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    const T: &str = "# шапка\n[model]\nname = \"Eliza\"  # имя\nctx = 64000\nvision = true\nkey = \"***\"\nlist = [1, 2]\n[profiles.fast]\nx = 1\n[router]\nmode = \"auto\"\n";

    #[test]
    fn parses_scalars_skips_secrets_and_arrays() {
        let f = parse(T);
        let keys: Vec<_> = f
            .iter()
            .map(|x| format!("{}.{}", x.section, x.key))
            .collect();
        assert_eq!(
            keys,
            [
                "model.name",
                "model.ctx",
                "model.vision",
                "profiles.fast.x",
                "router.mode"
            ]
        );
        assert_eq!(f[0].note, "имя");
    }

    #[test]
    fn set_keeps_comment_and_spacing() {
        let t = set(T, 2, "Элиза");
        assert!(t.contains("name = \"Элиза\"  # имя"));
        let t = set(&t, 4, "false");
        assert!(t.contains("vision = false"));
        let t = set(&t, 3, "abc");
        assert!(t.contains("ctx = 64000"), "не число — строка не меняется");
        assert!(t.ends_with('\n'));
    }

    #[test]
    fn enum_choices() {
        let f = parse(T);
        let m = f.iter().find(|x| x.key == "mode").unwrap();
        assert_eq!(choices(m, &f).unwrap(), ["preset", "ask", "auto", "off"]);
    }
}

#[cfg(test)]
mod live {
    #[test]
    #[ignore = "Explicit opt-in only, reads personal ely.toml"]
    fn real_config_roundtrip() {
        let path = crate::profile::root().join("ely.toml");
        let text = std::fs::read_to_string(path).unwrap();
        let fields = super::parse(&text);
        assert!(fields.len() > 20, "полей: {}", fields.len());
        for f in &fields {
            let v = match &f.val {
                super::Val::Bool(b) => b.to_string(),
                super::Val::Num(n) => n.clone(),
                super::Val::Str(s) => s.clone(),
            };
            assert_eq!(
                super::set(&text, f.line, &v),
                text,
                "{}.{}",
                f.section,
                f.key
            );
        }
        eprintln!("полей формой: {}", fields.len());
    }
}
