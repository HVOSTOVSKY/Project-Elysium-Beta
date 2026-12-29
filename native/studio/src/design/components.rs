//! Components — design.
use super::doc::{Document, Node, Over};
use std::collections::HashMap;

fn masters(n: &Node, out: &mut HashMap<String, Node>) {
    if n.component {
        out.insert(n.id.clone(), n.clone());
    }
    for c in &n.children {
        masters(c, out);
    }
}

fn index<'a>(n: &'a Node, out: &mut HashMap<&'a str, &'a Node>) {
    out.insert(n.id.as_str(), n);
    for c in &n.children {
        index(c, out);
    }
}

fn record(inst: &mut Node, old: &Node) {
    let pre = format!("{}/", inst.id);
    if inst.fills != old.fills {
        inst.over.entry(String::new()).or_default().fills = Some(inst.fills.clone());
    }
    if (inst.w, inst.h) != (old.w, old.h) {
        inst.over.entry(String::new()).or_default().size = Some((inst.w, inst.h));
    }
    let mut was = HashMap::new();
    for c in &old.children {
        index(c, &mut was);
    }
    let mut now: Vec<(String, Option<String>, Option<Vec<super::doc::Paint>>)> = Vec::new();
    fn each(n: &Node, f: &mut dyn FnMut(&Node)) {
        f(n);
        for c in &n.children {
            each(c, f);
        }
    }
    for c in &inst.children {
        each(c, &mut |n| {
            let Some(orig) = n.id.strip_prefix(&pre) else {
                return;
            };
            let Some(o) = was.get(n.id.as_str()) else {
                return;
            };
            let text = (n.text != o.text).then(|| n.text.clone());
            let fills = (n.fills != o.fills).then(|| n.fills.clone());
            if text.is_some() || fills.is_some() {
                now.push((orig.to_string(), text, fills));
            }
        });
    }
    for (orig, text, fills) in now {
        let o = inst.over.entry(orig).or_default();
        if text.is_some() {
            o.text = text;
        }
        if fills.is_some() {
            o.fills = fills;
        }
    }
}

fn stamp(
    n: &Node,
    inst: &str,
    master: &str,
    over: &std::collections::BTreeMap<String, Over>,
) -> Node {
    let mut c = n.clone();
    c.id = format!("{inst}/{}", n.id);
    c.component = false;
    if let Some(o) = over.get(&n.id) {
        if let Some(t) = &o.text {
            c.text = t.clone();
        }
        if let Some(f) = &o.fills {
            c.fills = f.clone();
        }
    }

    c.children = n
        .children
        .iter()
        .filter(|k| k.instance != master)
        .map(|k| stamp(k, inst, master, over))
        .collect();
    c
}

fn rebuild(n: &mut Node, all: &HashMap<String, Node>, old: &HashMap<&str, &Node>) {
    for c in &mut n.children {
        rebuild(c, all, old);
    }
    if n.instance.is_empty() {
        return;
    }
    if let Some(o) = old.get(n.id.as_str()).filter(|o| o.instance == n.instance) {
        record(n, o);
    }
    let Some(m) = all.get(&n.instance) else {
        return;
    };
    let mut fresh = m.clone();
    fresh.component = false;
    fresh.id = n.id.clone();
    fresh.name = n.name.clone();
    (
        fresh.x,
        fresh.y,
        fresh.rot,
        fresh.opacity,
        fresh.visible,
        fresh.locked,
    ) = (n.x, n.y, n.rot, n.opacity, n.visible, n.locked);
    fresh.instance = n.instance.clone();
    fresh.over = std::mem::take(&mut n.over);
    if let Some(me) = fresh.over.get("") {
        if let Some(f) = &me.fills {
            fresh.fills = f.clone();
        }
        if let Some((w, h)) = me.size {
            (fresh.w, fresh.h) = (w, h);
        }
    }
    fresh.children = m
        .children
        .iter()
        .filter(|k| k.instance != m.id)
        .map(|k| stamp(k, &n.id, &m.id, &fresh.over))
        .collect();
    *n = fresh;
}

pub fn sync(before: Option<&Document>, doc: &mut Document) {
    let mut all = HashMap::new();
    for p in &doc.pages {
        for f in &p.frames {
            masters(f, &mut all);
        }
    }
    let mut old = HashMap::new();
    if let Some(b) = before {
        for p in &b.pages {
            for f in &p.frames {
                index(f, &mut old);
            }
        }
    }
    for p in &mut doc.pages {
        for f in &mut p.frames {
            rebuild(f, &all, &old);
        }
    }
}

pub fn count(doc: &Document, master: &str) -> usize {
    fn walk(n: &Node, m: &str) -> usize {
        usize::from(n.instance == m) + n.children.iter().map(|c| walk(c, m)).sum::<usize>()
    }
    doc.pages
        .iter()
        .flat_map(|p| &p.frames)
        .map(|f| walk(f, master))
        .sum()
}

pub fn locate(doc: &Document, master: &str) -> Option<(usize, usize)> {
    fn has(n: &Node, m: &str) -> bool {
        (n.id == m && n.component) || n.children.iter().any(|c| has(c, m))
    }
    for (pi, p) in doc.pages.iter().enumerate() {
        for (fi, f) in p.frames.iter().enumerate() {
            if has(f, master) {
                return Some((pi, fi));
            }
        }
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::design::doc::{Kind, Page, Paint};

    fn button() -> Node {
        let label = Node {
            id: "lbl".into(),
            name: "Надпись".into(),
            text: "Купить".into(),
            ..Node::new(Kind::Text, 10.0, 10.0, 80.0, 20.0)
        };
        Node {
            id: "btn".into(),
            name: "Кнопка".into(),
            component: true,
            fills: vec![Paint::solid("#7c5cff")],
            children: vec![label],
            ..Node::new(Kind::Frame, 0.0, 0.0, 100.0, 40.0)
        }
    }
    fn doc(nodes: Vec<Node>) -> Document {
        let f = Node {
            id: "f1".into(),
            children: nodes,
            ..Node::new(Kind::Frame, 0.0, 0.0, 800.0, 600.0)
        };
        Document {
            pages: vec![Page {
                name: "1".into(),
                frames: vec![f],
            }],
            ..Default::default()
        }
    }
    fn inst(d: &Document) -> &Node {
        &d.pages[0].frames[0].children[1]
    }
    fn inst_mut(d: &mut Document) -> &mut Node {
        &mut d.pages[0].frames[0].children[1]
    }

    #[test]
    fn instances_follow_master_and_keep_overrides() {
        let copy = Node {
            id: "i1".into(),
            name: "Кнопка".into(),
            instance: "btn".into(),
            ..Node::new(Kind::Frame, 300.0, 0.0, 10.0, 10.0)
        };
        let mut d = doc(vec![button(), copy]);
        sync(None, &mut d);
        let i = inst(&d);
        assert_eq!(
            (i.x, i.w, i.h),
            (300.0, 100.0, 40.0),
            "место своё, размер главного"
        );
        assert_eq!(i.children[0].id, "i1/lbl");
        assert_eq!(i.children[0].text, "Купить");
        assert!(!i.component);

        let before = d.clone();
        inst_mut(&mut d).children[0].text = "Скачать".into();
        sync(Some(&before), &mut d);
        assert_eq!(inst(&d).over["lbl"].text.as_deref(), Some("Скачать"));

        let before = d.clone();
        let m = &mut d.pages[0].frames[0].children[0];
        m.fills = vec![Paint::solid("#ff7a59")];
        m.children[0].text = "Заказать".into();
        m.children[0].size = 30.0;
        sync(Some(&before), &mut d);
        let i = inst(&d);
        assert_eq!(i.fills, vec![Paint::solid("#ff7a59")]);
        assert_eq!(i.children[0].text, "Скачать");
        assert_eq!(i.children[0].size, 30.0);

        let before = d.clone();
        inst_mut(&mut d).fills = vec![Paint::solid("#2ec4b6")];
        sync(Some(&before), &mut d);
        let before = d.clone();
        d.pages[0].frames[0].children[0].fills = vec![Paint::solid("#000000")];
        sync(Some(&before), &mut d);
        assert_eq!(inst(&d).fills, vec![Paint::solid("#2ec4b6")]);
        assert_eq!(count(&d, "btn"), 1);
        assert_eq!(locate(&d, "btn"), Some((0, 0)));
    }

    #[test]
    fn master_inside_itself_does_not_explode() {
        let mut m = button();
        m.children.push(Node {
            id: "self".into(),
            instance: "btn".into(),
            ..Node::new(Kind::Frame, 0.0, 0.0, 10.0, 10.0)
        });
        let copy = Node {
            id: "i1".into(),
            instance: "btn".into(),
            ..Node::new(Kind::Frame, 0.0, 0.0, 10.0, 10.0)
        };
        let mut d = doc(vec![m, copy]);
        for _ in 0..3 {
            let b = d.clone();
            sync(Some(&b), &mut d);
        }
        assert_eq!(inst(&d).children.len(), 1);
    }
}
