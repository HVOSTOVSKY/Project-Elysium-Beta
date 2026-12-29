
use super::doc::Document;
use serde_json::{Value, json};

#[derive(Default)]
pub(super) struct Writes {
    pub dirty: bool,
    pub saving: bool,
    pub failed: bool,
    pub closing: bool,
    pub generation: u64,
    manual: bool,
}

#[derive(Debug, PartialEq)]
pub(super) enum Next {
    Idle,
    Again,
    Closed,
    Saved,
    Failed(String),
}

impl Writes {
    pub fn changed(&mut self) {
        self.dirty = true;
        self.failed = false;
        self.generation = self.generation.wrapping_add(1);
    }

    pub fn start(&mut self, doc: Option<&Document>, manual: bool) -> Option<Document> {
        let doc = doc?;
        self.manual |= manual;
        if self.saving
            || (!self.dirty && !self.manual)
            || (self.failed && !self.manual && !self.closing)
        {
            return None;
        }
        self.saving = true;
        self.failed = false;
        self.dirty = false;
        Some(doc.clone())
    }

    pub fn finish(&mut self, doc: &mut Document, result: Result<f64, String>) -> Next {
        self.saving = false;
        match result {
            Ok(revision) => doc.updated = revision,
            Err(message) => {
                self.dirty = true;
                self.failed = true;
                self.closing = false;
                self.manual = false;
                return Next::Failed(message);
            }
        }
        if self.dirty {
            return Next::Again;
        }
        let manual = std::mem::take(&mut self.manual);
        if self.closing {
            Next::Closed
        } else if manual {
            Next::Saved
        } else {
            Next::Idle
        }
    }
}

#[derive(Debug, PartialEq)]
pub(super) enum Answer {
    Saved,
    Retry,
    Failed(String),
}

pub(super) fn answer(v: &Value, doc: &mut Document) -> Answer {
    let revision = v["updated"]
        .as_f64()
        .filter(|n| n.is_finite() && *n > doc.updated);
    if let Some(u) = revision {
        if v["saved"] == true && v["error"].is_null() {
            doc.updated = u;
            return Answer::Saved;
        }
        if v["conflict"] == true && v["saved"] == false {
            doc.updated = u;
            return Answer::Retry;
        }
    }
    Answer::Failed(
        v["error"]
            .as_str()
            .or(v["result"].as_str())
            .unwrap_or("хранилище не подтвердило запись")
            .to_string(),
    )
}

pub(super) fn write(
    mut doc: Document,
    mut post: impl FnMut(Value) -> Result<Value, String>,
    confirm: impl FnOnce() -> bool,
) -> Result<f64, String> {
    let save = |d: &Document| json!({"action": "save", "doc": d, "expect": d.updated});
    match answer(&post(save(&doc))?, &mut doc) {
        Answer::Saved => return Ok(doc.updated),
        Answer::Failed(message) => return Err(message),
        Answer::Retry => {}
    }
    let got = post(json!({"action": "get", "id": doc.id}))?;
    let remote: Document = serde_json::from_value(got["doc"].clone())
        .map_err(|_| "не удалось прочитать другую версию. Правки остались в окне")?;
    if remote.id != doc.id || (remote.updated - doc.updated).abs() > 1e-6 {
        return Err("документ снова изменился. Повтори сохранение".into());
    }
    if remote == doc {
        return Ok(doc.updated);
    }
    if !confirm() {
        return Err(
            "есть другая версия. Правки остались в окне. Для выбора нажми «Сохранить»".into(),
        );
    }
    match answer(&post(save(&doc))?, &mut doc) {
        Answer::Saved => Ok(doc.updated),
        Answer::Retry => Err("документ снова изменился. Повтори сохранение".into()),
        Answer::Failed(message) => Err(message),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn snapshot() -> Document {
        Document {
            id: "id".into(),
            title: "A".into(),
            updated: 10.0,
            ..Document::default()
        }
    }

    #[test]
    fn close_waits_for_the_latest_edit_and_cannot_open_a_second_writer() {
        let mut state = Writes::default();
        let mut doc = snapshot();
        state.changed();
        let first = state.start(Some(&doc), false).unwrap();
        doc.title = "B".into();
        state.changed();
        state.closing = true;
        assert!(state.start(Some(&doc), false).is_none());
        assert_eq!(first.title, "A");
        assert_eq!(state.finish(&mut doc, Ok(11.0)), Next::Again);
        let latest = state.start(Some(&doc), false).unwrap();
        assert_eq!(latest.title, "B");
        assert_eq!(latest.updated, 11.0);
        assert_eq!(state.finish(&mut doc, Ok(12.0)), Next::Closed);
    }

    #[test]
    fn error_keeps_edits_and_manual_save_can_recover() {
        let mut state = Writes::default();
        assert!(state.start(None, true).is_none());
        assert!(!state.saving);
        let mut doc = snapshot();
        state.changed();
        state.closing = true;
        assert!(state.start(Some(&doc), false).is_some());
        assert_eq!(
            state.finish(&mut doc, Err("error".into())),
            Next::Failed("error".into())
        );
        assert!(state.dirty && state.failed && !state.closing);
        assert_eq!(doc.updated, 10.0);
        assert!(state.start(Some(&doc), true).is_some());
        assert_eq!(state.finish(&mut doc, Ok(12.0)), Next::Saved);
        assert!(!state.dirty && !state.failed);
    }

    #[test]
    fn conflict_only_overwrites_after_consent_and_never_retries_twice() {
        for (same, confirm, changed_again, expected) in [
            (true, false, false, Some(12.0)),
            (false, false, false, None),
            (false, true, false, Some(13.0)),
            (false, true, true, None),
        ] {
            let mut count = 0;
            let mut remote = snapshot();
            remote.updated = 12.0;
            if !same {
                remote.title = "B".into();
            }
            let result = write(
                snapshot(),
                |body| {
                    count += 1;
                    Ok(match count {
                        1 => {
                            assert_eq!(body["expect"], 10.0);
                            json!({"saved":false, "conflict":true, "updated":12.0})
                        }
                        2 => {
                            assert_eq!(body, json!({"action":"get","id":"id"}));
                            json!({"doc":remote})
                        }
                        3 => {
                            assert_eq!(body["expect"], 12.0);
                            json!({"saved":!changed_again,"conflict":changed_again,"updated":13.0})
                        }
                        _ => panic!("unbounded retry"),
                    })
                },
                || {
                    assert!(!same);
                    confirm
                },
            );
            assert_eq!(result.ok(), expected);
            assert_eq!(count, if same || !confirm { 2 } else { 3 });
        }
    }
}
