use super::*;

fn filter_bar(hint: &str, state: &State) -> Vec<SheetRow> {
    let mut rows = vec![input(hint, "Найти", "filter", "")];
    if !state.filter.is_empty() {
        rows.push(btnrow(vec![btn(
            &format!("Снять фильтр «{}»", state.filter),
            "filter_clear",
            "",
        )]));
    }
    rows
}

pub(super) fn plugins(data: &Value) -> Vec<CardRow> {
    let state = st();
    let mut controls = filter_bar("Имя плагина, инструмента или часть описания", &state);
    controls.push(btnrow(vec![
        tile("", "Только со сбоями", "", "issues", "", state.issues),
        btn("Обновить", "refresh", ""),
    ]));
    let mut out = vec![line(vec![card("Каталог плагинов", "", controls)])];
    let mut list = vec![];
    let query = state.filter.to_lowercase();
    for p in data["plugins"].as_array().into_iter().flatten() {
        let name = txt(&p["name"]);
        let desc = txt(&p["description"]);
        let status = p["status"].as_str().unwrap_or("");
        let trouble =
            matches!(status, "failed" | "broken") || p["failures"].as_i64().unwrap_or(0) > 0;
        if state.issues && !trouble {
            continue;
        }
        let plugin_matches = format!("{name} {desc}").to_lowercase().contains(&query);
        let commands: Vec<_> = p["commands"]
            .as_array()
            .into_iter()
            .flatten()
            .filter(|c| {
                plugin_matches
                    || format!("{} {}", txt(&c["name"]), txt(&c["description"]))
                        .to_lowercase()
                        .contains(&query)
            })
            .collect();
        if !plugin_matches && commands.is_empty() {
            continue;
        }
        let status_label = match status {
            "loaded" if trouble => "Есть сбои",
            "loaded" => "Загружен",
            "broken" => "Приостановлен",
            "disabled" => "Отключён",
            "failed" => "Ошибка загрузки",
            _ => "Неизвестно",
        };
        let meta = format!("{status_label} · {}", txt(&p["version"]));
        let expanded = state.open == name;
        let count = p["commands"].as_array().map_or(0, Vec::len);
        let button = if expanded {
            "Свернуть".into()
        } else {
            format!("Подробнее · {count}")
        };
        list.push(entry(
            &name,
            desc,
            meta,
            false,
            vec![btn(
                &button,
                "catalog_detail",
                if expanded { "" } else { &name },
            )],
        ));
        if expanded {
            if trouble && !txt(&p["error"]).is_empty() {
                list.push(sub(txt(&p["error"])));
            }
            let deps = p["requires"]
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(Value::as_str)
                .collect::<Vec<_>>();
            if !deps.is_empty() {
                list.push(kv("Зависимости", deps.join(", ")));
            }
            for tool in commands {
                list.push(crate::game_sheet::fact(
                    txt(&tool["name"]),
                    txt(&tool["description"]),
                ));
            }
            if count == 0 {
                list.push(sub("Инструментов для вызова Элизой нет."));
            }
        }
    }
    if list.is_empty() {
        list.push(sub("По заданному фильтру плагинов нет."));
    }
    out.push(line(vec![card("Модули Элизы", "", list)]));
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn panel_input_dispatches_the_named_operation_and_scope() {
        let field = input("Новый факт", "Добавить", "fact_add", "tg:12");
        assert_eq!(field.action.as_str(), "fact_add");
        assert_eq!(field.arg.as_str(), "tg:12");
    }
}
