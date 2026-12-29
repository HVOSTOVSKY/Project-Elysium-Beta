//! Desktop navigation for a revision-bound campaign log.
use serde_json::{Value, json};

#[derive(PartialEq)]
pub(crate) struct Request {
    pub before: u64,
    pub revision: u64,
    newer: bool,
    depth: usize,
}

impl Request {
    pub fn new(st: &Value, newer: bool) -> Option<Self> {
        let revision = st["journal_revision"].as_u64()?;
        let trail = st["journal_trail"]
            .as_array()
            .map_or(&[][..], Vec::as_slice);
        let before = if newer {
            trail.last()?;
            if trail.len() == 1 {
                0
            } else {
                trail[trail.len() - 2].as_u64()?
            }
        } else {
            st["journal_before"].as_u64().filter(|&n| n > 0)?
        };
        Some(Self {
            before,
            revision,
            newer,
            depth: trail.len(),
        })
    }

    pub fn apply(&self, st: &mut Value, mut page: Value) -> bool {
        if Self::new(st, self.newer).as_ref() != Some(self)
            || page.get("error").is_some()
            || page["revision"].as_u64() != Some(self.revision)
        {
            return false;
        }
        let Some(cursor) = page["before"].as_u64() else {
            return false;
        };
        let Some(rows) = page["entries"].as_array() else {
            return false;
        };
        let mut upper = self.before;
        if rows.is_empty() || rows.len() > 15 {
            return false;
        }
        for row in rows {
            let Some(n) = row["turn"].as_u64() else {
                return false;
            };
            if n == 0 || n >= upper {
                return false;
            }
            upper = n;
        }
        if cursor != 0 && cursor != upper {
            return false;
        }
        if !st["journal_trail"].is_array() {
            st["journal_trail"] = json!([])
        }
        let trail = st["journal_trail"].as_array_mut().unwrap();
        if self.newer {
            trail.pop();
        } else {
            trail.push(json!(self.before));
        }
        st["journal_entries"] = page["entries"].take();
        st["journal_before"] = cursor.into();
        true
    }
}

pub(crate) fn lines(st: &Value) -> Vec<String> {
    if let Some(rows) = st["journal_entries"].as_array() {
        return rows
            .iter()
            .map(|row| {
                let text = row["text"].as_str().unwrap_or_default();
                let actor = row["actor"].as_str().unwrap_or_default();
                let action = if row["spoken"] == true {
                    row["action"].as_str().unwrap_or_default()
                } else {
                    row["caption"].as_str().unwrap_or_default()
                };
                let heading = if action.is_empty() || actor == action || action == text {
                    actor.to_owned()
                } else if actor.is_empty() {
                    action.to_owned()
                } else {
                    format!("{actor} · {action}")
                };
                if heading.is_empty() {
                    text.to_owned()
                } else {
                    format!("{heading}\n{text}")
                }
            })
            .collect();
    }
    let mut lines: Vec<_> = st["log"]
        .as_array()
        .into_iter()
        .flatten()
        .filter_map(|v| v.as_str().map(str::to_owned))
        .collect();
    if st["journal_revision"].is_number() {
        lines.reverse()
    }
    lines
}

#[cfg(test)]
mod tests {
    use super::*;

    fn state() -> Value {
        json!({"journal_before":30, "journal_revision":44,
               "journal_entries":[{"turn":30,"actor":"Jo","action":"look","text":"Sea","spoken":true}]})
    }

    #[test]
    fn log_pages_move_in_both_directions_without_caching_old_text() {
        let mut st = state();
        let p = Request::new(&st, false).unwrap();
        assert_eq!(p.before, 30);
        assert!(Request::new(&st, true).is_none());
        let page = json!({"revision":44,"before":15,"entries":[{"turn":15,"text":"Hill"}]});
        assert!(p.apply(&mut st, page.clone()));
        assert_eq!(st["journal_entries"][0]["text"], "Hill");
        assert!(!p.apply(&mut st, page.clone()));
        let q = Request::new(&st, false).unwrap();
        assert!(q.apply(
            &mut st,
            json!({"revision":44,"before":0,"entries":[{"turn":1,"text":"Port"}]})
        ));
        assert!(!st.to_string().contains("Hill"));
        assert!(Request::new(&st, false).is_none());
        let back = Request::new(&st, true).unwrap();
        assert_eq!(back.before, 30);
        assert!(back.apply(&mut st, page));
        assert_eq!(Request::new(&st, true).unwrap().before, 0);
    }

    #[test]
    fn log_rejects_changed_revision_repeated_or_unordered_turns() {
        for page in [
            json!({"error":"stale"}),
            json!({"revision":45,"before":0,"entries":[]}),
            json!({"revision":44,"before":30,"entries":[{"turn":30}]}),
            json!({"revision":44,"before":0,"entries":[{"turn":1},{"turn":2}]}),
            json!({"revision":44,"before":2,"entries":[{"turn":3}]}),
        ] {
            let mut st = state();
            let request = Request::new(&st, false).unwrap();
            assert!(!request.apply(&mut st, page));
            assert_eq!(st, state());
        }
    }

    #[test]
    fn classic_sheet_keeps_existing_log_on_the_first_page() {
        let st = json!({"journal_revision":3429,"journal_before":29,"log":["A","B"]});
        assert_eq!(lines(&st), ["B", "A"]);
        assert_eq!(lines(&state()), ["Jo · look\nSea"]);
        assert_eq!(lines(&json!({"log":["A","B"]})), ["A", "B"]);
    }
}
