
use crate::{MdBlock, MdRow};
use slint::{ModelRc, SharedString, StyledText, VecModel};
use std::rc::Rc;

thread_local! {
    static ACCENT: std::cell::RefCell<String> = std::cell::RefCell::new("#c9a7ff".into());
}

pub fn set_accent(hex: &str) {
    ACCENT.with(|a| *a.borrow_mut() = hex.to_string());
}

fn tint_code(text: &str) -> String {
    let accent = ACCENT.with(|a| a.borrow().clone());
    let mut out = String::new();
    let mut rest = text;
    while let Some(i) = rest.find('`') {
        let Some(j) = rest[i + 1..].find('`') else {
            break;
        };
        out.push_str(&rest[..i]);
        let code = &rest[i + 1..i + 1 + j];
        let mut esc = String::new();
        for c in code.chars() {
            if "\\*_[]~#!".contains(c) {
                esc.push('\\');
            }
            esc.push(c);
        }
        out.push_str(&format!("<font color=\"{accent}\">{esc}</font>"));
        rest = &rest[i + 2 + j..];
    }
    out.push_str(rest);
    out
}

fn styled(text: &str) -> StyledText {
    let safe = text.replace('<', "&lt;").replace('>', "&gt;");
    let marked = tint_code(&safe);
    StyledText::from_markdown(&marked)
        .or_else(|_| StyledText::from_markdown(&safe))
        .unwrap_or_else(|_| StyledText::from_plain_text(text))
}

fn rows(list: Vec<MdRow>) -> ModelRc<MdRow> {
    ModelRc::from(Rc::new(VecModel::from(list)))
}

fn block(kind: &str, gap: f32) -> MdBlock {
    MdBlock {
        kind: SharedString::from(kind),
        body: StyledText::from_plain_text(""),
        marker: SharedString::new(),
        depth: 0,
        gap,
        code: SharedString::new(),
        lang: SharedString::new(),
        rows: rows(Vec::new()),
        img: slint::Image::default(),
        aspect: 0.66,
    }
}


thread_local! {
    static IMAGES: std::cell::RefCell<std::collections::HashMap<String, (slint::Image, f32)>> = Default::default();
}

pub static WANT: std::sync::Mutex<Vec<String>> = std::sync::Mutex::new(Vec::new());

pub fn put_image(url: &str, img: slint::Image, aspect: f32) {
    IMAGES.with(|m| m.borrow_mut().insert(url.to_string(), (img, aspect)));
}

fn image_line(t: &str) -> Option<(String, String)> {
    let t = t.trim();
    if !t.starts_with("![") || !t.ends_with(')') {
        return None;
    }
    let mid = t.find("](")?;
    let alt = t[2..mid].to_string();
    let url = t[mid + 2..t.len() - 1].trim().to_string();
    if url
        .strip_prefix("/api/stickers/file?id=")
        .is_some_and(|id| !id.is_empty())
    {
        return Some((alt, url));
    }
    let name = url.rsplit('/').next().unwrap_or("").to_string();
    let local =
        url.starts_with("/img/") || url.contains("/output/") || url.contains("files.elysium.local");
    let ok = [".png", ".jpg", ".jpeg", ".webp"]
        .iter()
        .any(|e| name.to_lowercase().ends_with(e));
    if local && ok && !name.is_empty() {
        Some((alt, format!("/img/{name}")))
    } else {
        None
    }
}

fn file_line(t: &str) -> Option<(String, String)> {
    let t = t.trim();
    if !t.starts_with('[') || !t.ends_with(')') || !t.contains("](/file/") {
        return None;
    }
    let mid = t.find("](")?;
    Some((
        t[1..mid].trim_start_matches('📎').trim().to_string(),
        t[mid + 2..t.len() - 1].to_string(),
    ))
}

fn is_item(line: &str) -> Option<(usize, String, String)> {
    let indent = line.len() - line.trim_start().len();
    let t = line.trim_start();
    for m in ["- ", "* ", "+ "] {
        if let Some(rest) = t.strip_prefix(m) {
            return Some((indent, "•".into(), rest.to_string()));
        }
    }
    let digits: String = t.chars().take_while(|c| c.is_ascii_digit()).collect();
    if !digits.is_empty() && digits.len() < 4 {
        let rest = &t[digits.len()..];
        if let Some(rest) = rest.strip_prefix(". ").or_else(|| rest.strip_prefix(") ")) {
            return Some((indent, format!("{digits}."), rest.to_string()));
        }
    }
    None
}

fn is_rule(line: &str) -> bool {
    let t = line.trim();
    t.len() >= 3
        && (t.chars().all(|c| c == '-')
            || t.chars().all(|c| c == '*')
            || t.chars().all(|c| c == '_'))
}

fn is_table_sep(line: &str) -> bool {
    let t = line.trim().trim_matches('|').trim();
    !t.is_empty() && t.chars().all(|c| matches!(c, '-' | ':' | '|' | ' ')) && t.contains("---")
}

fn cells(line: &str) -> Vec<String> {
    line.trim()
        .trim_start_matches('|')
        .trim_end_matches('|')
        .split('|')
        .map(|c| c.trim().to_string())
        .collect()
}

pub fn speech(src: &str) -> String {
    let starts_block = |l: &str| {
        let t = l.trim_start();
        t.starts_with('#')
            || t.starts_with('>')
            || t.starts_with("- ")
            || t.starts_with("* ")
            || t.starts_with('|')
            || t.starts_with("```")
            || t.split_once(". ")
                .is_some_and(|(n, _)| !n.is_empty() && n.chars().all(|c| c.is_ascii_digit()))
    };
    let mut out: Vec<String> = Vec::new();
    let mut para: Vec<&str> = Vec::new();
    let mut fence = false;
    let flush = |para: &mut Vec<&str>, out: &mut Vec<String>| {
        let speech = para.first().is_some_and(|f| {
            let t = f.trim_start();
            t.starts_with("— ") || t.starts_with("– ") || t.starts_with('«')
        });
        if speech && !para.iter().any(|l| starts_block(l)) {
            out.extend(para.iter().map(|l| format!("> {l}")));
        } else {
            out.extend(para.iter().map(|l| l.to_string()));
        }
        para.clear();
    };
    for line in src.lines() {
        if line.trim_start().starts_with("```") {
            flush(&mut para, &mut out);
            fence = !fence;
            out.push(line.to_string());
        } else if fence {
            out.push(line.to_string());
        } else if line.trim().is_empty() {
            flush(&mut para, &mut out);
            out.push(String::new());
        } else {
            para.push(line);
        }
    }
    flush(&mut para, &mut out);
    out.join("\n")
}

pub fn blocks(src: &str) -> Vec<MdBlock> {
    let lines: Vec<&str> = src.lines().collect();
    let mut out: Vec<MdBlock> = Vec::new();
    let mut i = 0;
    let gap = |out: &Vec<MdBlock>, kind: &str| -> f32 {
        if out.is_empty() {
            return 0.0;
        }
        let prev = out.last().unwrap().kind.as_str();
        match (prev, kind) {
            ("li", "li") => 4.0,
            (_, "h") => 18.0,
            ("h", _) => 8.0,
            _ => 12.0,
        }
    };
    let mut seen: Vec<String> = Vec::new();
    while i < lines.len() {
        let line = lines[i];
        let t = line.trim();
        if let Some((alt, url)) = image_line(t) {
            i += 1;
            if seen.contains(&url) {
                continue;
            }
            seen.push(url.clone());
            let mut b = block("img", gap(&out, "img"));
            b.marker = SharedString::from(alt);
            b.code = SharedString::from(url.as_str());
            match IMAGES.with(|m| m.borrow().get(&url).cloned()) {
                Some((img, aspect)) => {
                    b.img = img;
                    b.aspect = aspect;
                }
                None => {
                    let mut w = WANT.lock().unwrap();
                    if !w.contains(&url) {
                        w.push(url);
                    }
                }
            }
            out.push(b);
            continue;
        }
        if let Some((name, url)) = file_line(t) {
            i += 1;
            let mut b = block("file", gap(&out, "file"));
            b.marker = SharedString::from(name);
            b.code = SharedString::from(url);
            out.push(b);
            continue;
        }
        if t.starts_with("```") {
            let lang = t.trim_start_matches('`').trim().to_string();
            let mut body = Vec::new();
            i += 1;
            while i < lines.len() && !lines[i].trim().starts_with("```") {
                body.push(lines[i]);
                i += 1;
            }
            i += 1;
            let mut b = block("code", gap(&out, "code"));
            b.code = SharedString::from(body.join("\n"));
            b.lang = SharedString::from(if lang.is_empty() {
                "текст".to_string()
            } else {
                lang
            });
            out.push(b);
            continue;
        }
        if line.contains('|') && i + 1 < lines.len() && is_table_sep(lines[i + 1]) {
            let mut list = vec![MdRow {
                head: true,
                cells: ModelRc::from(Rc::new(VecModel::from(
                    cells(line).iter().map(|c| styled(c)).collect::<Vec<_>>(),
                ))),
            }];
            i += 2;
            while i < lines.len() && lines[i].contains('|') && !lines[i].trim().is_empty() {
                list.push(MdRow {
                    head: false,
                    cells: ModelRc::from(Rc::new(VecModel::from(
                        cells(lines[i])
                            .iter()
                            .map(|c| styled(c))
                            .collect::<Vec<_>>(),
                    ))),
                });
                i += 1;
            }
            let mut b = block("table", gap(&out, "table"));
            b.rows = rows(list);
            out.push(b);
            continue;
        }
        if t.starts_with('#') {
            let level = t.chars().take_while(|c| *c == '#').count();
            if level <= 6 && t[level..].starts_with(' ') {
                let mut b = block("h", gap(&out, "h"));
                b.body = styled(t[level..].trim());
                out.push(b);
                i += 1;
                continue;
            }
        }
        if is_rule(line) {
            out.push(block("hr", gap(&out, "hr")));
            i += 1;
            continue;
        }
        if let Some((indent, marker, mut text)) = is_item(line) {
            i += 1;
            while i < lines.len()
                && lines[i].starts_with("  ")
                && !lines[i].trim().is_empty()
                && is_item(lines[i]).is_none()
            {
                text.push(' ');
                text.push_str(lines[i].trim());
                i += 1;
            }
            let mut b = block("li", gap(&out, "li"));
            b.marker = SharedString::from(marker);
            b.depth = (indent / 2).min(4) as i32;
            b.body = styled(&text);
            out.push(b);
            continue;
        }
        if t.starts_with('>') {
            let mut q = Vec::new();
            while i < lines.len() && lines[i].trim_start().starts_with('>') {
                q.push(
                    lines[i]
                        .trim_start()
                        .trim_start_matches('>')
                        .trim()
                        .to_string(),
                );
                i += 1;
            }
            let mut b = block("quote", gap(&out, "quote"));
            b.body = styled(&q.join("  \n"));
            out.push(b);
            continue;
        }
        if t.is_empty() {
            i += 1;
            continue;
        }
        let mut para = Vec::new();
        while i < lines.len() {
            let l = lines[i];
            let lt = l.trim();
            if lt.is_empty()
                || lt.starts_with("```")
                || lt.starts_with('>')
                || is_item(l).is_some()
                || is_rule(l)
                || (lt.starts_with('#') && lt.trim_start_matches('#').starts_with(' '))
                || (l.contains('|') && i + 1 < lines.len() && is_table_sep(lines[i + 1]))
            {
                break;
            }
            para.push(lt.to_string());
            i += 1;
        }
        let mut b = block("p", gap(&out, "p"));
        b.body = styled(&para.join("  \n"));
        out.push(b);
    }
    out
}

pub fn plain(text: &str) -> Vec<MdBlock> {
    let mut b = block("plain", 0.0);
    b.body = StyledText::from_plain_text(text);
    vec![b]
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn speech_paragraphs_become_quotes() {
        let t = speech(
            "Ты открываешь холодильник.\n\n— Раз уж мы решили, — говоришь ты.\nОна кивает.\n\n- пункт\n- второй",
        );
        assert!(t.contains("> — Раз уж мы решили"));
        assert!(t.contains("> Она кивает."));
        assert!(t.contains("\n- пункт"));
        assert!(t.starts_with("Ты открываешь"));
        let b = blocks(&t);
        assert!(b.iter().any(|x| x.kind == "quote"));
    }

    #[test]
    fn images_dedup_and_files() {
        assert_eq!(
            image_line("![Frieren](https://files.elysium.local/output/imagine-1.png)"),
            Some(("Frieren".into(), "/img/imagine-1.png".into()))
        );
        assert_eq!(
            image_line("![картинка](/img/imagine-1.png)").unwrap().1,
            "/img/imagine-1.png"
        );
        assert_eq!(
            image_line("![привет](/api/stickers/file?id=one)")
                .unwrap()
                .1,
            "/api/stickers/file?id=one"
        );
        assert_eq!(image_line("просто текст"), None);
        assert_eq!(
            file_line("[📎 отчёт.pdf](/file/ab12)"),
            Some(("отчёт.pdf".into(), "/file/ab12".into()))
        );
    }
}
