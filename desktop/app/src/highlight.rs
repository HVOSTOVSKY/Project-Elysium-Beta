
use slint::StyledText;

const PY: &[&str] = &[
    "def", "class", "return", "if", "elif", "else", "for", "while", "in", "not", "and", "or", "is",
    "None", "True", "False", "import", "from", "as", "with", "try", "except", "finally", "raise",
    "lambda", "yield", "pass", "break", "continue", "global", "nonlocal", "async", "await", "self",
];
const RS: &[&str] = &[
    "fn", "let", "mut", "pub", "struct", "enum", "impl", "trait", "use", "mod", "match", "if",
    "else", "for", "while", "loop", "in", "return", "self", "Self", "crate", "super", "where",
    "as", "move", "ref", "const", "static", "true", "false", "Some", "None", "Ok", "Err", "async",
    "await", "dyn", "type", "unsafe",
];
const JS: &[&str] = &[
    "function",
    "const",
    "let",
    "var",
    "return",
    "if",
    "else",
    "for",
    "while",
    "of",
    "in",
    "new",
    "class",
    "extends",
    "import",
    "from",
    "export",
    "default",
    "async",
    "await",
    "try",
    "catch",
    "finally",
    "throw",
    "true",
    "false",
    "null",
    "undefined",
    "this",
    "typeof",
];
const SLINT: &[&str] = &[
    "component",
    "export",
    "import",
    "from",
    "inherits",
    "property",
    "in",
    "out",
    "in-out",
    "callback",
    "if",
    "for",
    "struct",
    "global",
    "function",
    "pure",
    "public",
    "animate",
    "states",
    "true",
    "false",
    "root",
    "parent",
    "self",
];
const SH: &[&str] = &[
    "if", "then", "else", "fi", "for", "do", "done", "while", "case", "esac", "function", "export",
    "local", "return", "in",
];

struct Lang {
    words: &'static [&'static str],
    line_comment: &'static str,
}

fn lang(path: &str) -> Lang {
    let ext = path.rsplit('.').next().unwrap_or("").to_lowercase();
    match ext.as_str() {
        "py" => Lang {
            words: PY,
            line_comment: "#",
        },
        "rs" => Lang {
            words: RS,
            line_comment: "//",
        },
        "js" | "ts" | "mjs" | "jsx" | "tsx" => Lang {
            words: JS,
            line_comment: "//",
        },
        "slint" => Lang {
            words: SLINT,
            line_comment: "//",
        },
        "sh" | "bash" | "zsh" | "toml" | "yaml" | "yml" | "cfg" | "ini" => Lang {
            words: SH,
            line_comment: "#",
        },
        _ => Lang {
            words: &[],
            line_comment: "",
        },
    }
}

fn esc(t: &str) -> String {
    let mut out = String::with_capacity(t.len() * 2);
    for c in t.chars() {
        match c {
            ' ' => out.push('\u{00a0}'),
            '\t' => out.push_str("\u{00a0}\u{00a0}\u{00a0}\u{00a0}"),
            '<' => out.push_str("&lt;"),
            '>' => out.push_str("&gt;"),
            '&' => out.push_str("&amp;"),
            '\\' | '`' | '*' | '_' | '[' | ']' | '#' | '|' | '~' | '!' | '{' | '}' | '(' | ')'
            | '+' | '-' | '.' => {
                out.push('\\');
                out.push(c);
            }
            c => out.push(c),
        }
    }
    out
}

fn paint(color: &str, t: &str) -> String {
    if t.is_empty() {
        return String::new();
    }
    format!("<font color=\"{color}\">{}</font>", esc(t))
}

pub struct Palette {
    pub keyword: &'static str,
    pub string: &'static str,
    pub comment: &'static str,
    pub number: &'static str,
    pub plain: &'static str,
}

pub const DUSK: Palette = Palette {
    keyword: "#c9a7ff",
    string: "#ffb38a",
    comment: "#7f7399",
    number: "#6fe3d0",
    plain: "#e8e0f5",
};

fn line(src: &str, l: &Lang, p: &Palette) -> String {
    let chars: Vec<char> = src.chars().collect();
    let mut out = String::new();
    let mut i = 0;
    let mut word = String::new();
    let flush = |word: &mut String, out: &mut String| {
        if word.is_empty() {
            return;
        }
        let color = if l.words.contains(&word.as_str()) {
            p.keyword
        } else if word
            .chars()
            .next()
            .map(|c| c.is_ascii_digit())
            .unwrap_or(false)
        {
            p.number
        } else {
            p.plain
        };
        out.push_str(&paint(color, word));
        word.clear();
    };
    while i < chars.len() {
        let rest: String = chars[i..].iter().collect();
        if !l.line_comment.is_empty() && rest.starts_with(l.line_comment) {
            flush(&mut word, &mut out);
            out.push_str(&paint(p.comment, &rest));
            return out;
        }
        let c = chars[i];
        if c == '"' || c == '\'' {
            flush(&mut word, &mut out);
            let mut j = i + 1;
            while j < chars.len() && chars[j] != c {
                if chars[j] == '\\' {
                    j += 1;
                }
                j += 1;
            }
            let end = (j + 1).min(chars.len());
            out.push_str(&paint(p.string, &chars[i..end].iter().collect::<String>()));
            i = end;
            continue;
        }
        if c.is_alphanumeric() || c == '_' {
            word.push(c);
        } else {
            flush(&mut word, &mut out);
            out.push_str(&paint(p.plain, &c.to_string()));
        }
        i += 1;
    }
    flush(&mut word, &mut out);
    out
}

pub fn code(path: &str, text: &str, max_lines: usize) -> StyledText {
    let l = lang(path);
    let lines: Vec<String> = text
        .lines()
        .take(max_lines)
        .enumerate()
        .map(|(n, src)| {
            format!(
                "<font color=\"#5c5175\">{}</font>{}",
                esc(&format!("{:>4}  ", n + 1)),
                line(src, &l, &DUSK)
            )
        })
        .collect();
    let mut md = lines.join("\\\n");
    if text.lines().count() > max_lines {
        md.push_str(&format!(
            "\\\n<font color=\"#7f7399\">… ещё {} строк — открой «Правка»</font>",
            text.lines().count() - max_lines
        ));
    }
    StyledText::from_markdown(&md)
        .unwrap_or_else(|_| StyledText::from_markdown(&esc(text)).unwrap_or_default())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn keeps_indent_and_escapes() {
        let l = lang("a.py");
        let out = line("    if x_1 < 2:  # да", &l, &DUSK);
        assert!(out.contains('\u{00a0}'));
        assert!(out.contains("&lt;"));
        assert!(out.contains("#7f7399"));
    }
}
