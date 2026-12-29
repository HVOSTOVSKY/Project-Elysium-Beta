fn main() {
    slint_build::compile_with_config(
        "ui/editor-harness.slint",
        slint_build::CompilerConfiguration::new().with_style("fluent-dark".into()),
    )
    .expect("Slint: тестовое окно редактора не собралось");
    let config = slint_build::CompilerConfiguration::new().with_style("fluent-dark".into());
    slint_build::compile_with_config("ui/app.slint", config).expect("Slint: интерфейс не собрался");
}
