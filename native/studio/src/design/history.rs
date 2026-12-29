//! History — design.
use super::doc::{Document, Node};
use std::collections::BTreeMap;

fn walk<'a>(n: &'a Node, out: &mut BTreeMap<&'a str, &'a Node>) {
    out.insert(n.id.as_str(), n);
    for c in &n.children {
        walk(c, out);
    }
}

fn nodes(d: &Document) -> BTreeMap<&str, &Node> {
    let mut out = BTreeMap::new();
    for p in &d.pages {
        for f in &p.frames {
            walk(f, &mut out);
        }
    }
    out
}

fn what(a: &Node, b: &Node) -> Vec<&'static str> {
    let mut out = Vec::new();
    if (a.x, a.y) != (b.x, b.y) {
        out.push("положение");
    }
    if (a.w, a.h) != (b.w, b.h) {
        out.push("размер");
    }
    if a.rot != b.rot {
        out.push("поворот");
    }
    if a.radius != b.radius {
        out.push("углы");
    }
    if (a.sides, a.star) != (b.sides, b.star) {
        out.push("лучи");
    }
    if (a.clip, a.lock_alpha) != (b.clip, b.lock_alpha) {
        out.push("маска");
    }
    if (a.component, &a.instance) != (b.component, &b.instance) {
        out.push("компонент");
    }
    if a.over != b.over {
        out.push("свои правки");
    }
    if (a.align, a.line, a.tracking, a.wrap) != (b.align, b.line, b.tracking, b.wrap) {
        out.push("абзац");
    }
    if a.fills != b.fills {
        out.push("заливка");
    }
    if a.strokes != b.strokes {
        out.push("обводка");
    }
    if a.effects != b.effects {
        out.push("эффекты");
    }
    if a.text != b.text {
        out.push("текст");
    }
    if (&a.font, a.size, a.weight, a.italic) != (&b.font, b.size, b.weight, b.italic) {
        out.push("шрифт");
    }
    if a.opacity != b.opacity || a.blend != b.blend {
        out.push("наложение");
    }
    if a.visible != b.visible {
        out.push(if b.visible {
            "показан"
        } else {
            "скрыт"
        });
    }
    if a.locked != b.locked {
        out.push(if b.locked {
            "закреплён"
        } else {
            "откреплён"
        });
    }
    if a.path != b.path {
        out.push("контур");
    }
    if a.raster != b.raster || a.image != b.image {
        out.push("пиксели");
    }
    if a.adjust != b.adjust {
        out.push("коррекция");
    }
    if a.name != b.name {
        out.push("имя");
    }
    if a.layout != b.layout || a.gap != b.gap || a.pad != b.pad {
        out.push("раскладка");
    }
    if a.boolean != b.boolean {
        out.push("булева");
    }
    if a.keys != b.keys {
        out.push("ключи");
    }
    if (a.dur, a.fps) != (b.dur, b.fps) {
        out.push("длительность");
    }
    out
}

fn shown(n: &Node) -> String {
    if n.name.is_empty() {
        n.id.clone()
    } else {
        n.name.clone()
    }
}

pub fn describe(before: &Document, after: &Document) -> String {
    let (a, b) = (nodes(before), nodes(after));

    fn tops<'a>(m: &BTreeMap<&str, &'a Node>, other: &BTreeMap<&str, &Node>) -> Vec<&'a Node> {
        let fresh: Vec<&Node> = m
            .iter()
            .filter(|(k, _)| !other.contains_key(*k))
            .map(|(_, v)| *v)
            .collect();
        let mut inner = std::collections::HashSet::new();
        fn mark<'b>(n: &'b Node, out: &mut std::collections::HashSet<&'b str>) {
            for c in &n.children {
                out.insert(c.id.as_str());
                mark(c, out);
            }
        }
        for n in &fresh {
            mark(n, &mut inner);
        }
        fresh
            .into_iter()
            .filter(|n| !inner.contains(n.id.as_str()))
            .collect()
    }
    let added = tops(&b, &a);
    let gone = tops(&a, &b);
    let added: Vec<&&Node> = added.iter().collect();
    let gone: Vec<&&Node> = gone.iter().collect();
    let many = |v: &[&&Node], one: &str, lots: &str| match v.len() {
        1 => format!("{one} «{}»", shown(v[0])),
        n => format!("{lots}: {n}"),
    };
    if !added.is_empty() && !gone.is_empty() {
        if added.len() == 1 && !added[0].children.is_empty() {
            return format!("Собрано в «{}»", shown(added[0]));
        }
        return format!("Замена: {} → {}", gone.len(), added.len());
    }
    if !added.is_empty() {
        return many(&added, "Добавлен", "Добавлено");
    }
    if !gone.is_empty() {
        return many(&gone, "Удалён", "Удалено");
    }

    let mut changed: Vec<(String, Vec<&str>)> = Vec::new();
    let mut derived: Vec<(String, Vec<&str>)> = Vec::new();
    for (k, x) in &a {
        if let Some(y) = b.get(k) {
            let w = what(x, y);
            if !w.is_empty() {
                if k.contains('/') {
                    derived.push((shown(y), w))
                } else {
                    changed.push((shown(y), w))
                }
            }
        }
    }
    if changed.is_empty() {
        changed = derived;
    }

    let order = |d: &BTreeMap<&str, &Node>| {
        d.values()
            .map(|n| n.children.iter().map(|c| c.id.clone()).collect::<Vec<_>>())
            .collect::<Vec<_>>()
    };
    match changed.len() {
        0 if order(&a) != order(&b) => "Порядок слоёв".into(),
        0 if before.title != after.title => format!("Имя документа: «{}»", after.title),
        0 => "Правка".into(),
        1 => {
            let (name, w) = &changed[0];
            format!("«{name}»: {}", w.join(", "))
        }
        n => {
            let mut all: Vec<&str> = changed
                .iter()
                .flat_map(|(_, w)| w.iter().copied())
                .collect();
            all.dedup();
            all.sort();
            all.dedup();
            let word = match (n % 10, n % 100) {
                (1, x) if x != 11 => "слой",
                (2..=4, x) if !(12..=14).contains(&x) => "слоя",
                _ => "слоёв",
            };
            format!("{n} {word}: {}", all.join(", "))
        }
    }
}

pub fn steps_to(k: i64, undo: usize, redo: usize) -> i64 {
    let target = (k + 1).clamp(0, (undo + redo) as i64);
    target - undo as i64
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::design::doc::{Kind, Page};

    fn doc(nodes: Vec<Node>) -> Document {
        let f = Node {
            id: "f1".into(),
            name: "Слайд".into(),
            children: nodes,
            ..Node::new(Kind::Frame, 0.0, 0.0, 100.0, 100.0)
        };
        Document {
            pages: vec![Page {
                name: "1".into(),
                frames: vec![f],
            }],
            ..Default::default()
        }
    }
    fn rect(id: &str, name: &str) -> Node {
        Node {
            id: id.into(),
            name: name.into(),
            ..Node::new(Kind::Rect, 0.0, 0.0, 10.0, 10.0)
        }
    }

    #[test]
    fn history_names_each_edit() {
        let a = doc(vec![]);
        let b = doc(vec![rect("n1", "Кнопка")]);
        assert_eq!(describe(&a, &b), "Добавлен «Кнопка»");
        assert_eq!(describe(&b, &a), "Удалён «Кнопка»");
        let mut c = b.clone();
        let n = &mut c.pages[0].frames[0].children[0];
        n.x = 40.0;
        n.w = 20.0;
        assert_eq!(describe(&b, &c), "«Кнопка»: положение, размер");
        let two = doc(vec![rect("n1", "А"), rect("n2", "Б")]);
        let mut sw = two.clone();
        sw.pages[0].frames[0].children.reverse();
        assert_eq!(describe(&two, &sw), "Порядок слоёв");
        let g = doc(vec![Node {
            id: "g".into(),
            name: "Группа".into(),
            children: vec![rect("n1", "А"), rect("n2", "Б")],
            ..Node::new(Kind::Group, 0.0, 0.0, 10.0, 10.0)
        }]);

        assert_eq!(describe(&two, &g), "Добавлен «Группа»");

        let inst = Node {
            id: "i".into(),
            name: "Кнопка".into(),
            instance: "g".into(),
            children: vec![rect("i/n1", "А"), rect("i/n2", "Б")],
            ..Node::new(Kind::Group, 0.0, 0.0, 10.0, 10.0)
        };
        let mut gi = g.clone();
        gi.pages[0].frames[0].children.push(inst);
        assert_eq!(describe(&g, &gi), "Добавлен «Кнопка»");

        let mut gi2 = gi.clone();
        gi2.pages[0].frames[0].children[0].children[0].fills =
            vec![crate::design::doc::Paint::solid("#ff0000")];
        gi2.pages[0].frames[0].children[1].children[0].fills =
            vec![crate::design::doc::Paint::solid("#ff0000")];
        assert_eq!(describe(&gi, &gi2), "«А»: заливка");
        let mut r = b.clone();
        r.pages[0].frames[0].children[0].radius = 12.0;
        assert_eq!(describe(&b, &r), "«Кнопка»: углы");
        let three = doc(vec![rect("n1", "А"), rect("n2", "Б"), rect("n3", "В")]);
        let mut moved = three.clone();
        for n in &mut moved.pages[0].frames[0].children {
            n.y = 5.0;
        }
        assert_eq!(describe(&three, &moved), "3 слоя: положение");
    }

    #[test]
    fn history_steps_to_item() {
        assert_eq!(steps_to(0, 3, 2), -2);
        assert_eq!(steps_to(4, 3, 2), 2);
        assert_eq!(steps_to(-1, 3, 2), -3);
        assert_eq!(steps_to(2, 3, 2), 0);
        assert_eq!(steps_to(99, 3, 2), 2);
    }
}
