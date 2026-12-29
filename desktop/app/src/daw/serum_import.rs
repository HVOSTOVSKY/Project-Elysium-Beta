use super::*;

fn read(
    path: &std::path::Path,
    library: Option<&std::path::Path>,
) -> Result<(Value, String), String> {
    let meta = path.metadata().map_err(|e| e.to_string())?;
    if !meta.is_file() || meta.len() > 32 * 1024 * 1024 {
        return Err("Нужен файл пресета до 32 МБ.".into());
    }
    let script = crate::profile::plugin_file("music/serum.py")
        .ok_or("Обнови приложение для импорта Serum.")?;
    let python = std::env::var_os("ELY_WORKSTATION_PYTHON")
        .filter(|p| std::path::Path::new(p).is_absolute())
        .unwrap_or_else(|| "python3".into());
    let mut command = std::process::Command::new(python);
    command
        .args(["-I", "-B"])
        .arg(script)
        .arg("--cache")
        .arg(model::music_root().join("seiren"));
    if let Some(root) = library.or_else(|| {
        path.ancestors()
            .find(|p| p.join("Tables").is_dir() && p.join("Presets").is_dir())
    }) {
        command.arg("--library").arg(root);
    }
    let proc = command
        .stdin(std::fs::File::open(path).map_err(|e| e.to_string())?)
        .output()
        .map_err(|e| e.to_string())?;
    if !proc.status.success() {
        return Err(String::from_utf8_lossy(&proc.stderr)
            .lines()
            .last()
            .unwrap_or("Ошибка импорта Serum")
            .chars()
            .take(200)
            .collect());
    }
    let data: Value = serde_json::from_slice(&proc.stdout).map_err(|e| e.to_string())?;
    let specs = faust::specs("sirin");
    let mut params = data["params"]
        .as_object()
        .filter(|o| !o.is_empty())
        .ok_or("Пустой патч")?
        .clone();
    for (key, raw) in &mut params {
        let sp = specs
            .iter()
            .find(|s| &s.key == key)
            .ok_or_else(|| format!("Неизвестная ручка {key}"))?;
        let n = raw
            .as_f64()
            .filter(|v| v.is_finite())
            .ok_or("Некорректное значение ручки")?;
        *raw = json!((n as f32).clamp(sp.min, sp.max));
    }
    let patch: Vec<_> = params
        .iter()
        .filter_map(|(k, v)| Some((k.clone(), v.as_f64()? as f32)))
        .collect();
    let resources = crate::daw::forge::patch::linked::id(&patch);
    let hold = params
        .get("e1_a")
        .and_then(Value::as_f64)
        .unwrap_or_default() as f32;
    crate::daw::forge::render_offline::render(
        "sirin",
        &patch,
        48,
        110,
        (hold + 0.5).clamp(0.65, 4.0),
        0.1,
    )
    .map_err(|e| {
        if resources.is_some() {
            format!("Не удалось воспроизвести пресет. Проверь файлы библиотеки. {e}")
        } else {
            format!("Пресет не применён. {e}")
        }
    })?;
    let report = data["warnings"]
        .as_array()
        .ok_or("Нет отчёта импорта")?
        .iter()
        .filter_map(Value::as_str)
        .collect::<Vec<_>>()
        .join(" ");
    Ok((Value::Object(params), report))
}

pub(super) fn open(app: &AppWindow, p: &Value, ch: usize) {
    if p["tracks"][ch]["ely"]["id"] != "sirin" {
        return;
    }
    let snapshot = p.clone();
    let weak = slint::ComponentHandle::as_weak(app);
    std::thread::spawn(move || {
        let Some(path) = rfd::FileDialog::new()
            .set_title("Перенос пресета Serum")
            .add_filter("Serum", &["fxp", "FXP", "SerumPreset", "serumpreset"])
            .pick_file()
        else {
            return;
        };
        let name = path
            .file_stem()
            .unwrap_or_default()
            .to_string_lossy()
            .chars()
            .filter(|c| !c.is_control())
            .take(60)
            .collect::<String>();
        let result = read(&path, None).or_else(|err| {
            if !err.starts_with("Проверь папку Serum 2 Presets.") {
                return Err(err);
            }
            let root = rfd::FileDialog::new()
                .set_title("Библиотека звуков · папка с Tables, Samples и Multisamples")
                .pick_folder()
                .ok_or(err)?;
            read(&path, Some(&root))
        });
        let _ = weak.upgrade_in_event_loop(move |app| {
            if !app.get_music_piece().open || st(|x| x.settings) != Some(ch) || piece() != snapshot
            {
                return crate::toast(&app, "Проект изменился. Повтори импорт.", false);
            }
            match result {
                Ok((params, report)) => {
                    apply_device_patch(&app, ch, 1, &(name, params));
                    crate::toast(&app, &report, false);
                }
                Err(e) => crate::toast(&app, &e, true),
            }
        });
    });
}
