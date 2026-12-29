
use std::cell::RefCell;

use serde_json::{Value, json};

use super::{
    AppWindow, DLane, Menu, Prompt, change, color_of, open_menu, open_prompt, pj, s, st, txt,
};

pub(super) const BASE: f32 = 34.0;

thread_local! {
    static LAYOUT: RefCell<Vec<(f32, f32)>> = const { RefCell::new(Vec::new()) };
}

pub(super) const COLORS: [(&str, u32); 12] = [
    ("Сиреневый", 0xc9a7ff),
    ("Коралловый", 0xff9d86),
    ("Бирюзовый", 0x6fe3d0),
    ("Голубой", 0xa9c4ff),
    ("Песочный", 0xffd27a),
    ("Розовый", 0xff8fb4),
    ("Травяной", 0x9be38a),
    ("Небесный", 0x8fd3ff),
    ("Фиалковый", 0xe0a2ff),
    ("Абрикосовый", 0xf3b27a),
    ("Алый", 0xff6b6b),
    ("Серый", 0x8a94ad),
];

const PLAIN: u32 = 0x7d89a8;

pub(super) const ICONS: [(&str, &str, &str); 11] = [
    ("", "Без значка", ""),
    (
        "drums",
        "Барабаны",
        "M4 9c0-2 4-3 8-3s8 1 8 3v6c0 2-4 3-8 3s-8-1-8-3ZM4 9c0 2 4 3 8 3s8-1 8-3M9 3l3 5M17 3l-3 5",
    ),
    (
        "bass",
        "Бас",
        "M5 19c3 0 4-2 4-5V5M9 5l9-2v4l-9 2M15 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z",
    ),
    (
        "keys",
        "Клавиши",
        "M3 6h18v12H3ZM8 6v7M12 6v7M16 6v7M8 13v5M12 13v5M16 13v5",
    ),
    (
        "lead",
        "Мелодия",
        "M9 18V5l10-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0ZM19 16a3 3 0 1 1-6 0 3 3 0 0 1 6 0Z",
    ),
    ("pad", "Пэд", "M2 12c2-5 4-5 6 0s4 5 6 0 4-5 6 0 2 3 2 3"),
    (
        "voice",
        "Голос",
        "M12 3a3 3 0 0 1 3 3v6a3 3 0 0 1-6 0V6a3 3 0 0 1 3-3ZM6 11a6 6 0 0 0 12 0M12 17v4M9 21h6",
    ),
    (
        "guitar",
        "Гитара",
        "M14 4l6 6M17 7l-6 6M11 13a4 4 0 1 0-4 4 3 3 0 0 1 3-3 4 4 0 0 0 1-1ZM7 17l-2 2",
    ),
    (
        "fx",
        "Эффекты",
        "M12 3l2 5 5 2-5 2-2 5-2-5-5-2 5-2ZM19 15l1 2 2 1-2 1-1 2-1-2-2-1 2-1Z",
    ),
    (
        "wave",
        "Аудио",
        "M3 12h2M7 8v8M11 5v14M15 9v6M19 11v2M21 12h0",
    ),
    ("auto", "Автоматизация", "M3 17l5-6 4 3 5-7 4 4M3 21h18"),
];

pub(super) fn icon_path(key: &str) -> &'static str {
    ICONS
        .iter()
        .find(|(k, _, _)| *k == key)
        .map(|x| x.2)
        .unwrap_or("")
}

fn zoom(p: &Value) -> f32 {
    p["playlist"]["lane_zoom"]
        .as_f64()
        .unwrap_or(1.0)
        .clamp(0.4, 4.0) as f32
}

fn factor(t: &Value) -> f32 {
    t["h"].as_f64().unwrap_or(1.0).clamp(0.35, 6.0) as f32
}

pub(super) fn count(p: &Value) -> usize {
    let used = p["clips"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|c| c["lane"].as_i64())
        .max()
        .unwrap_or(0) as usize
        + 1;
    let named = p["playlist"]["tracks"]
        .as_array()
        .map(|a| a.len())
        .unwrap_or(0);
    used.max(named).max(16) + 4
}

pub(super) fn heads(p: &Value, n: usize) -> Vec<Option<usize>> {
    let mut head = None;
    (0..n)
        .map(|i| {
            if p["playlist"]["tracks"][i]["child"].as_bool() == Some(true) && head.is_some() {
                head
            } else {
                head = Some(i);
                None
            }
        })
        .collect()
}

pub(super) fn model(p: &Value, solo: Option<usize>) -> Vec<DLane> {
    let n = count(p);
    let hd = heads(p, n);
    let z = zoom(p);
    let mut y = 0.0;
    let mut layout = Vec::with_capacity(n);
    let lanes = (0..n)
        .map(|i| {
            let t = &p["playlist"]["tracks"][i];
            let folded =
                hd[i].is_some_and(|h| p["playlist"]["tracks"][h]["fold"].as_bool() == Some(true));
            let h = if folded {
                0.0
            } else {
                (BASE * z * factor(t)).round()
            };
            let kind = if hd[i].is_some() {
                2
            } else if hd.get(i + 1).copied().flatten() == Some(i) {
                1
            } else {
                0
            };
            let name = txt(&t["name"]);
            let color = if txt(&t["color"]).starts_with('#') {
                color_of(t, i)
            } else {
                crate::rgb(PLAIN)
            };
            layout.push((y, h));
            let lane = DLane {
                name: s(if name.is_empty() {
                    format!("Дорожка {}", i + 1)
                } else {
                    name
                }),
                mute: t["mute"].as_bool() == Some(true),
                solo: solo == Some(i),
                num: i as i32 + 1,
                color,
                icon: s(icon_path(&txt(&t["icon"]))),
                y,
                h,
                kind,
                fold: t["fold"].as_bool() == Some(true),
            };
            y += h;
            lane
        })
        .collect();
    LAYOUT.with(|l| *l.borrow_mut() = layout);
    lanes
}

pub fn pos(px: f32) -> f32 {
    LAYOUT.with(|l| {
        let l = l.borrow();
        if px <= 0.0 {
            return px / BASE;
        }
        for (i, &(y, h)) in l.iter().enumerate() {
            if h > 0.0 && px < y + h {
                return i as f32 + (px - y) / h;
            }
        }
        let end = l.last().map(|(y, h)| y + h).unwrap_or(0.0);
        l.len() as f32 + (px - end) / BASE
    })
}

fn track(q: &mut Value, i: usize) -> &mut Value {
    pj::ensure(q);
    let t = pj::arr(&mut q["playlist"], "tracks");
    while t.len() <= i {
        t.push(json!({}));
    }
    if !t[i].is_object() {
        t[i] = json!({});
    }
    &mut t[i]
}

pub(super) fn swap(q: &mut Value, a: usize, b: usize) {
    let hi = a.max(b);
    track(q, hi);
    pj::arr(&mut q["playlist"], "tracks").swap(a, b);
    for c in pj::arr(q, "clips").iter_mut() {
        match c["lane"].as_u64().map(|x| x as usize) {
            Some(l) if l == a => c["lane"] = json!(b),
            Some(l) if l == b => c["lane"] = json!(a),
            _ => {}
        }
    }
}

pub(super) fn insert(q: &mut Value, at: usize) {
    track(q, at);
    pj::arr(&mut q["playlist"], "tracks").insert(at, json!({}));
    for c in pj::arr(q, "clips").iter_mut() {
        if let Some(l) = c["lane"].as_u64().filter(|&l| l as usize >= at) {
            c["lane"] = json!(l + 1);
        }
    }
}

pub(super) fn remove(q: &mut Value, at: usize) {
    pj::arr(q, "clips").retain(|c| c["lane"].as_u64() != Some(at as u64));
    for c in pj::arr(q, "clips").iter_mut() {
        if let Some(l) = c["lane"].as_u64().filter(|&l| l as usize > at) {
            c["lane"] = json!(l - 1);
        }
    }
    let t = pj::arr(&mut q["playlist"], "tracks");
    if at < t.len() {
        t.remove(at);
    }
}

#[derive(Clone, Copy)]
enum Op {
    Rename,
    Color,
    Icon,
    Height,
    Group,
    Ungroup,
    Fold,
    Up,
    Down,
    InsertAbove,
    Mute,
    Solo,
    Clear,
    Delete,
}

fn items(p: &Value, l: usize) -> Vec<(String, Op)> {
    let n = count(p);
    let hd = heads(p, n);
    let t = &p["playlist"]["tracks"][l];
    let mut v: Vec<(String, Op)> = vec![
        ("Переименовать…".into(), Op::Rename),
        ("Цвет…".into(), Op::Color),
        ("Значок…".into(), Op::Icon),
        ("Высота…".into(), Op::Height),
    ];
    if hd[l].is_some() {
        v.push(("Убрать из группы".into(), Op::Ungroup));
    } else if l > 0 {
        v.push(("В группу с верхней".into(), Op::Group));
    }
    if hd.get(l + 1).copied().flatten() == Some(l) {
        v.push((
            if t["fold"].as_bool() == Some(true) {
                "Развернуть группу"
            } else {
                "Свернуть группу"
            }
            .into(),
            Op::Fold,
        ));
    }
    if l > 0 {
        v.push(("Поднять выше".into(), Op::Up));
    }
    v.push(("Опустить ниже".into(), Op::Down));
    v.push(("Вставить дорожку выше".into(), Op::InsertAbove));
    v.push(("Заглушить / включить".into(), Op::Mute));
    v.push(("Соло".into(), Op::Solo));
    v.push(("Очистить дорожку".into(), Op::Clear));
    v.push(("Удалить дорожку".into(), Op::Delete));
    v
}

pub(super) fn open(app: &AppWindow, p: &Value, l: usize) {
    open_menu(
        app,
        Menu::Lane(l),
        items(p, l).into_iter().map(|x| x.0).collect(),
    );
}

pub(super) fn rename(app: &AppWindow, p: &Value, l: usize) {
    open_prompt(
        app,
        Prompt::RenameLane(l),
        "Имя дорожки плейлиста",
        &txt(&p["playlist"]["tracks"][l]["name"]),
    );
}

fn reorder(app: &AppWindow, f: impl FnOnce(&mut Value)) {
    st(|x| x.lane_solo = None);
    change(app, f);
}

pub(super) fn pick(app: &AppWindow, p: &Value, l: usize, i: usize) {
    let Some((_, op)) = items(p, l).get(i).cloned() else {
        return;
    };
    match op {
        Op::Rename => rename(app, p, l),
        Op::Color => open_menu(
            app,
            Menu::LaneColor(l),
            std::iter::once("Как у пустой".to_string())
                .chain(COLORS.iter().map(|c| c.0.to_string()))
                .collect(),
        ),
        Op::Icon => open_menu(
            app,
            Menu::LaneIcon(l),
            ICONS.iter().map(|c| c.1.to_string()).collect(),
        ),
        Op::Height => open_menu(
            app,
            Menu::LaneHeight(l),
            HEIGHTS.iter().map(|c| c.0.to_string()).collect(),
        ),
        Op::Group => change(app, |q| track(q, l)["child"] = json!(true)),
        Op::Ungroup => change(app, |q| {
            track(q, l).as_object_mut().map(|o| o.remove("child"));
        }),
        Op::Fold => change(app, |q| {
            let t = track(q, l);
            let f = t["fold"].as_bool() == Some(true);
            t["fold"] = json!(!f);
        }),
        Op::Up => reorder(app, |q| swap(q, l, l - 1)),
        Op::Down => reorder(app, |q| swap(q, l, l + 1)),
        Op::InsertAbove => reorder(app, |q| insert(q, l)),
        Op::Mute => super::act(app, "lane-mute", l as i32, 0, 0.0, ""),
        Op::Solo => super::act(app, "lane-solo", l as i32, 0, 0.0, ""),
        Op::Clear => change(app, |q| {
            pj::arr(q, "clips").retain(|c| c["lane"].as_u64() != Some(l as u64))
        }),
        Op::Delete => reorder(app, |q| remove(q, l)),
    }
}

pub(super) const HEIGHTS: [(&str, f64); 5] = [
    ("Низкая", 0.6),
    ("Обычная", 1.0),
    ("Высокая", 1.6),
    ("Очень высокая", 2.5),
    ("Огромная", 4.0),
];

pub(super) fn pick_color(app: &AppWindow, l: usize, i: usize) {
    change(app, |q| {
        let t = track(q, l);
        match i.checked_sub(1).and_then(|k| COLORS.get(k)) {
            Some((_, c)) => t["color"] = json!(format!("#{c:06x}")),
            None => {
                t.as_object_mut().map(|o| o.remove("color"));
            }
        }
    });
}

pub(super) fn pick_icon(app: &AppWindow, l: usize, i: usize) {
    let key = ICONS.get(i).map(|x| x.0).unwrap_or("");
    change(app, |q| track(q, l)["icon"] = json!(key));
}

pub(super) fn pick_height(app: &AppWindow, l: usize, i: usize) {
    let k = HEIGHTS.get(i).map(|x| x.1).unwrap_or(1.0);
    change(app, |q| track(q, l)["h"] = json!(k));
}

pub(super) fn set_height(app: &AppWindow, p: &Value, l: usize, px: f32) {
    let k = (px / (BASE * zoom(p))).clamp(0.35, 6.0);
    change(app, |q| {
        track(q, l)["h"] = json!((k * 100.0).round() / 100.0)
    });
}

pub(super) fn zoom_all(app: &AppWindow, p: &Value, dir: i32) {
    let z = (zoom(p) * if dir > 0 { 1.15 } else { 1.0 / 1.15 }).clamp(0.4, 4.0);
    change(app, |q| {
        pj::ensure(q);
        q["playlist"]["lane_zoom"] = json!((z * 100.0).round() / 100.0);
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    fn piece() -> Value {
        json!({"playlist": {"tracks": [{"name": "Бочка", "h": 2.0}, {"child": true}, {"child": true}, {}]},
            "clips": [{"lane": 0, "start": 0}, {"lane": 1, "start": 0}, {"lane": 3, "start": 4}]})
    }

    #[test]
    fn layout_follows_heights_and_folds() {
        let mut p = piece();
        let m = model(&p, None);
        assert_eq!(
            (m[0].h, m[1].y, m[0].kind, m[1].kind, m[3].kind),
            (68.0, 68.0, 1, 2, 0)
        );
        assert!(
            (pos(68.0 + 17.0) - 1.5).abs() < 1e-4,
            "середина второй дорожки"
        );
        p["playlist"]["tracks"][0]["fold"] = json!(true);
        let m = model(&p, None);
        assert_eq!((m[1].h, m[2].h, m[3].y), (0.0, 0.0, 68.0));
        assert!(
            (pos(70.0) - (3.0 + 2.0 / 34.0)).abs() < 1e-4,
            "свёрнутые пропущены: {}",
            pos(70.0)
        );
    }

    #[test]
    fn swap_insert_remove_carry_clips() {
        let mut p = piece();
        swap(&mut p, 0, 3);
        assert_eq!(p["playlist"]["tracks"][3]["name"], "Бочка");
        let lanes: Vec<u64> = p["clips"]
            .as_array()
            .unwrap()
            .iter()
            .map(|c| c["lane"].as_u64().unwrap())
            .collect();
        assert_eq!(lanes, vec![3, 1, 0]);
        insert(&mut p, 1);
        let lanes: Vec<u64> = p["clips"]
            .as_array()
            .unwrap()
            .iter()
            .map(|c| c["lane"].as_u64().unwrap())
            .collect();
        assert_eq!(lanes, vec![4, 2, 0]);
        remove(&mut p, 2);
        let lanes: Vec<u64> = p["clips"]
            .as_array()
            .unwrap()
            .iter()
            .map(|c| c["lane"].as_u64().unwrap())
            .collect();
        assert_eq!(
            lanes,
            vec![3, 0],
            "клип удалённой дорожки ушёл, нижние поднялись"
        );
    }
}
