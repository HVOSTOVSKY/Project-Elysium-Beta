use std::collections::BTreeMap;

#[derive(Clone, Debug, PartialEq)]
pub struct Token {
    pub prefix: String,
    pub text: String,
    pub kind: &'static str,
}
#[derive(Clone, Debug, PartialEq)]
pub struct Line {
    pub number: usize,
    pub indent: usize,
    pub tokens: Vec<Token>,
}
pub struct Edit {
    pub start: usize,
    pub end: usize,
    pub text: String,
}

pub(crate) fn code_outline(text: &str) -> String {
    const MARKS: &[&str] = &[
        "fn ",
        "def ",
        "class ",
        "struct ",
        "enum ",
        "impl ",
        "component ",
        "export ",
        "function ",
        "# ",
        "## ",
        "TODO",
        "FIXME",
    ];
    text.lines()
        .enumerate()
        .filter(|(_, line)| {
            let mut trim = line.trim_start();
            for prefix in [
                "pub ",
                "pub(crate) ",
                "pub(super) ",
                "async ",
                "const ",
                "unsafe ",
            ] {
                if let Some(rest) = trim.strip_prefix(prefix) {
                    trim = rest.trim_start();
                }
            }
            MARKS.iter().any(|mark| trim.starts_with(mark))
        })
        .take(50)
        .map(|(n, line)| {
            let mut chars = line.trim().chars();
            let mut preview = chars.by_ref().take(200).collect::<String>();
            if chars.next().is_some() {
                preview.push('…');
            }
            format!("{:>4}  {}", n + 1, preview)
        })
        .collect::<Vec<_>>()
        .join("\n")
}

fn boundary(text: &str, offset: usize) -> usize {
    let mut n = offset.min(text.len());
    while !text.is_char_boundary(n) {
        n -= 1;
    }
    n
}

pub fn position(text: &str, offset: usize) -> (usize, usize) {
    let prefix = &text[..boundary(text, offset)];
    (
        prefix.bytes().filter(|c| *c == b'\n').count() + 1,
        prefix.rsplit('\n').next().unwrap_or("").chars().count() + 1,
    )
}

pub fn columns(text: &str) -> usize {
    text.split('\n')
        .map(|line| {
            line.chars()
                .map(|c| {
                    if c == '\t' {
                        16
                    } else if c.is_ascii() {
                        1
                    } else {
                        2
                    }
                })
                .sum()
        })
        .max()
        .unwrap_or(0)
}

fn word_kind(path: &str, word: &str, next: &str) -> &'static str {
    let words = if path.ends_with(".py") {
        "def class return if elif else for while in not and or is None True False import from as with try except finally raise lambda yield pass break continue global nonlocal async await del assert"
    } else {
        "fn let mut pub struct enum impl trait use mod match if else for while loop in return self Self crate super where as move ref const static true false null None Some Ok Err async await dyn type unsafe function var new class extends import from export default try catch finally throw typeof component property callback inherits pure public global"
    };
    if words.split_whitespace().any(|w| w == word) {
        "keyword"
    } else if next.trim_start().starts_with('(') {
        "function"
    } else {
        "plain"
    }
}

pub fn lines(path: &str, text: &str, first: usize, count: usize) -> Vec<Line> {
    if count == 0 {
        return Vec::new();
    }
    let python = path.ends_with(".py");
    let hash_comment = python
        || [".sh", ".toml", ".yaml", ".yml", ".ini"]
            .iter()
            .any(|x| path.ends_with(x));
    let cstyle = [
        ".rs", ".js", ".ts", ".mjs", ".cjs", ".slint", ".css", ".json",
    ]
    .iter()
    .any(|x| path.ends_with(x));
    let mut quote: Option<(&str, &str)> = None;
    let mut out = Vec::new();
    for (row, src) in text
        .split('\n')
        .take(first.saturating_add(count.min(256)))
        .enumerate()
    {
        let mut tokens: Vec<Token> = Vec::new();
        let mut i = 0;
        while i < src.len() {
            let start = i;
            let rest = &src[i..];
            let kind;
            if let Some((end, color)) = quote {
                kind = color;
                if let Some(n) = rest.find(end) {
                    i += n + end.len();
                    quote = None;
                } else {
                    i = src.len();
                }
            } else if (hash_comment && rest.starts_with('#')) || (cstyle && rest.starts_with("//"))
            {
                kind = "comment";
                i = src.len();
            } else if cstyle && rest.starts_with("/*") {
                kind = "comment";
                i += 2;
                quote = Some(("*/", "comment"));
            } else if python && (rest.starts_with("\"\"\"") || rest.starts_with("'''")) {
                kind = "string";
                let end = if rest.starts_with("'''") {
                    "'''"
                } else {
                    "\"\"\""
                };
                i += 3;
                if let Some(n) = src[i..].find(end) {
                    i += n + 3;
                } else {
                    i = src.len();
                    quote = Some((end, "string"));
                }
            } else {
                let c = rest.chars().next().unwrap();
                if c == '\'' || c == '"' || (c == '`' && cstyle) {
                    kind = "string";
                    i += c.len_utf8();
                    let mut escaped = false;
                    let mut closed = false;
                    for (n, ch) in src[i..].char_indices() {
                        if ch == c && !escaped {
                            i += n + ch.len_utf8();
                            closed = true;
                            break;
                        }
                        escaped = ch == '\\' && !escaped;
                    }
                    if !closed {
                        i = src.len();
                        if c == '`' {
                            quote = Some(("`", "string"));
                        }
                    }
                } else if c.is_alphanumeric() || c == '_' {
                    if row < first {
                        i += c.len_utf8();
                        continue;
                    }
                    i += rest
                        .char_indices()
                        .take_while(|(_, ch)| ch.is_alphanumeric() || *ch == '_')
                        .last()
                        .map(|(n, ch)| n + ch.len_utf8())
                        .unwrap_or(1);
                    kind = if c.is_ascii_digit() {
                        "number"
                    } else {
                        word_kind(path, &src[start..i], &src[i..])
                    };
                } else {
                    i += c.len_utf8();
                    kind = "plain";
                }
            }
            if row >= first {
                let full = tokens.len() >= 128 || start > 4096;
                if let Some(last) = tokens.last_mut().filter(|t| t.kind == kind || full) {
                    last.text.push_str(&src[start..i]);
                    if full {
                        last.kind = "plain";
                    }
                } else {
                    tokens.push(Token {
                        prefix: src[..start].into(),
                        text: src[start..i].into(),
                        kind,
                    });
                }
            }
        }
        if row >= first {
            let indent = src
                .chars()
                .take_while(|c| *c == ' ' || *c == '\t')
                .fold(0, |n, c| if c == '\t' { n + 4 - n % 4 } else { n + 1 });
            out.push(Line {
                number: row + 1,
                indent,
                tokens,
            });
        }
    }
    out
}

pub fn command(text: &str, anchor: usize, cursor: usize, command: &str) -> Edit {
    let (a, c) = (boundary(text, anchor), boundary(text, cursor));
    let (start, end) = (a.min(c), a.max(c));
    let line_start = text[..start].rfind('\n').map_or(0, |n| n + 1);
    if command == "newline" {
        let prefix = &text[line_start..start];
        let indent: String = prefix
            .chars()
            .take_while(|c| *c == ' ' || *c == '\t')
            .collect();
        let extra = if prefix.trim_end().ends_with([':', '{']) {
            "    "
        } else {
            ""
        };
        let line_break = if text
            .split_once('\n')
            .is_some_and(|(line, _)| line.ends_with('\r'))
        {
            "\r\n"
        } else {
            "\n"
        };
        return Edit {
            start,
            end,
            text: format!("{line_break}{indent}{extra}"),
        };
    }
    if command == "indent" && a == c {
        let column = text[line_start..start]
            .chars()
            .fold(0usize, |n, c| if c == '\t' { n + 4 - n % 4 } else { n + 1 });
        return Edit {
            start,
            end,
            text: " ".repeat(4 - column % 4),
        };
    }
    let last = if end > start && text[..end].ends_with('\n') {
        end - 1
    } else {
        end
    };
    let line_end = text[last..].find('\n').map_or(text.len(), |n| last + n);
    let changed = text[line_start..line_end]
        .split('\n')
        .map(|line| {
            if command == "outdent" {
                if let Some(rest) = line.strip_prefix('\t') {
                    rest.into()
                } else {
                    line[line.bytes().take(4).take_while(|c| *c == b' ').count()..].to_string()
                }
            } else {
                format!("    {line}")
            }
        })
        .collect::<Vec<String>>()
        .join("\n");
    Edit {
        start: line_start,
        end: line_end,
        text: changed,
    }
}

#[derive(Default)]
pub struct Drafts(BTreeMap<String, (String, String, String)>);
impl Drafts {
    pub fn open(&mut self, path: &str, source: &str, hash: &str) -> (String, String) {
        self.0.retain(|_, d| d.0 != d.1);
        let d = self
            .0
            .entry(path.into())
            .or_insert_with(|| (source.into(), source.into(), hash.into()));
        (d.0.clone(), d.2.clone())
    }
    pub fn edit(&mut self, path: &str, text: &str) {
        if let Some(d) = self.0.get_mut(path) {
            d.0 = text.into();
        }
    }
    pub fn saved(&mut self, path: &str, text: &str, hash: &str) {
        if let Some(d) = self.0.get_mut(path) {
            d.1 = text.into();
            d.2 = hash.into();
        }
    }
}

#[cfg(test)]
mod retention_tests {
    use super::*;

    #[test]
    fn moving_between_files_keeps_unsaved_buffers_only() {
        let mut docs = Drafts::default();
        docs.open("edited", "v1", "sha1");
        docs.edit("edited", "v2");
        for i in 0..100 {
            docs.open(&i.to_string(), "unchanged", "h");
        }
        assert_eq!(docs.0.len(), 2);
        assert_eq!(
            docs.open("edited", "external", "sha2"),
            ("v2".into(), "sha1".into())
        );
        docs.saved("edited", "v2", "sha3");
        docs.open("last", "ok", "h");
        assert_eq!(docs.0.len(), 1);
    }
}
