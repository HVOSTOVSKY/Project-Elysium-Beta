#[path = "../app/src/code_editor_logic.rs"]
mod logic;

#[test]
fn lexer_preserves_source_and_multiline_state() {
    let src = "x = '''Привет\n# not comment\n'''\n# comment\nreturn 12\n";
    let rows = logic::lines("a.py", src, 0, 100);
    assert_eq!(rows.len(), 6);
    assert_eq!(rows[1].tokens[0].kind, "string");
    assert_eq!(rows[3].tokens[0].kind, "comment");
    assert_eq!(logic::lines("a.py", src, 1, 1)[0], rows[1]);
    for (row, original) in rows.iter().zip(src.split('\n')) {
        assert_eq!(
            row.tokens
                .iter()
                .map(|t| t.text.as_str())
                .collect::<String>(),
            original
        );
    }
    assert!(rows[4].tokens.iter().any(|t| t.kind == "keyword"));
    assert!(rows[4].tokens.iter().any(|t| t.kind == "number"));
}

#[test]
fn cursor_and_edit_offsets_are_utf8_safe() {
    let src = "# да\n    имя = 1";
    let pos = logic::position(src, src.len());
    assert_eq!((pos.0, pos.1), (2, 12));
    let edit = logic::command(src, src.len(), src.len(), "newline");
    assert_eq!((edit.start, edit.end), (src.len(), src.len()));
    assert_eq!(edit.text, "\n    ");
    let indent = logic::command("  имя", 0, "  имя".len(), "indent");
    assert_eq!(indent.text, "      имя");
    let outdent = logic::command("    a\n    b", 0, 11, "outdent");
    assert_eq!(outdent.text, "a\nb");
    assert_eq!((outdent.start, outdent.end), (0, 11));
}

#[test]
fn minified_lines_have_bounded_paint_models_without_losing_text() {
    let src = "value=1;".repeat(10000);
    let row = &logic::lines("a.js", &src, 0, 1)[0];
    assert!(row.tokens.len() <= 128);
    assert_eq!(
        row.tokens
            .iter()
            .map(|t| t.text.as_str())
            .collect::<String>(),
        src
    );
    assert_eq!(logic::columns("short\n123456789"), 9);
    assert!(logic::columns("\t猫🙂") >= 8);
}

#[test]
fn drafts_survive_refresh_without_using_a_newer_disk_hash() {
    let mut drafts = logic::Drafts::default();
    assert_eq!(
        drafts.open("a", "original", "h1"),
        ("original".into(), "h1".into())
    );
    drafts.edit("a", "changed");
    assert_eq!(
        drafts.open("a", "external", "h2"),
        ("changed".into(), "h1".into())
    );
    drafts.saved("a", "changed", "h3");
    assert_eq!(
        drafts.open("a", "changed", "h3"),
        ("changed".into(), "h3".into())
    );
    drafts.edit("a", "newer unsaved");
    drafts.saved("a", "changed", "h3");
    assert_eq!(drafts.open("a", "changed", "h3").0, "newer unsaved");
}

#[test]
fn outline_recognizes_qualified_definitions_and_bounds_single_lines() {
    let text = format!(
        "pub(crate) async fn render() {{}}\n async def work():\nexport const x = '{}'\n",
        "猫".repeat(50_000)
    );
    let outline = logic::code_outline(&text);
    assert!(outline.contains("1  pub(crate) async fn render"));
    assert!(outline.contains("2  async def work"));
    assert!(outline.contains("3  export const x"));
    assert!(outline.chars().count() < 400);
}

#[test]
fn newline_indent_preserves_windows_documents_and_tab_stops() {
    let src = "def f():\r\n    return 0";
    let e = logic::command(src, 8, 8, "newline");
    assert_eq!(e.text, "\r\n    ");
    let e = logic::command("\t猫", 4, 4, "indent");
    assert_eq!(e.text, "   ");
}
