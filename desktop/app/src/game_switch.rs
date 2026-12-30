// Workstation selection and per-character, in-memory move drafts.
use serde_json::Value;
use std::{
    collections::{HashMap, HashSet},
    fs,
    io::{self, Write},
    path::Path,
};

#[derive(Default)]
pub struct PartyRow {
    pub key: String,
    pub title: String,
    pub sub: String,
    pub unavailable: bool,
}

pub fn choose<'a>(
    list: &'a [Value],
    requested: &str,
    hero: &'a str,
    remembered: &str,
    selected: &str,
) -> (&'a str, &'a str) {
    let row = |id: &str| {
        list.iter()
            .find(|p| !id.is_empty() && p["key"].as_str() == Some(id))
    };
    let target = row(requested)
        .or_else(|| row(remembered))
        .or_else(|| row(selected))
        .or_else(|| list.iter().find(|p| p["current"] == true));
    // A broken selection may have disappeared from the server's selected field.
    // In that case let the player choose instead of opening someone else's sheet.
    let chosen = target.or_else(|| {
        if list.iter().any(|p| p["unavailable"] == true) {
            return None;
        }
        list.iter()
            .find(|p| p["at_table"] == true)
            .or_else(|| list.first())
    });
    let key = chosen
        .filter(|p| p["unavailable"] != true)
        .and_then(|p| p["key"].as_str())
        .unwrap_or("");
    (key, if !key.is_empty() && key == requested { hero } else { "" })
}

pub fn read(path: &Path) -> String {
    let Ok(meta) = path.symlink_metadata() else {
        return String::new();
    };
    if !meta.is_file() || meta.len() > 4096 {
        return String::new();
    }
    fs::read(path)
        .ok()
        .and_then(|b| serde_json::from_slice(&b).ok())
        .unwrap_or_default()
}

pub fn save(path: &Path, key: &str) -> io::Result<()> {
    if path.symlink_metadata().is_ok_and(|m| !m.is_file()) {
        return Err(io::Error::other("Invalid campaign bookmark"));
    }
    let tmp = path.with_extension(format!("{}.tmp", std::process::id()));
    let mut options = fs::OpenOptions::new();
    options.write(true).create_new(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let mut file = options.open(&tmp)?;
    let wrote = file.write_all(serde_json::to_string(key)?.as_bytes());
    drop(file);
    let result = wrote.and_then(|_| fs::rename(&tmp, path));
    if result.is_err() {
        let _ = fs::remove_file(tmp);
    }
    result
}

type Identity = (String, String, String);

pub struct Submission {
    identity: Identity,
    text: Option<String>,
}

pub fn accepted(receipt: &Value) -> Result<bool, &str> {
    if let Some(message) = receipt["error"].as_str() {
        return Err(message);
    }
    if receipt["ok"] == false || !receipt["error"].is_null() {
        return Err("");
    }
    if receipt["queued"] == true {
        Ok(true)
    } else if receipt["revision"].is_u64() {
        Ok(false)
    } else {
        Err("")
    }
}

#[derive(Default)]
pub struct Drafts {
    active: Option<Identity>,
    saved: HashMap<Identity, String>,
    sending: HashSet<Identity>,
}

impl Drafts {
    pub fn pending(&self) -> bool {
        self.active
            .as_ref()
            .is_some_and(|key| self.sending.contains(key))
    }

    pub fn submit(&mut self, text: Option<&str>) -> Option<Submission> {
        let identity = self.active.clone()?;
        self.sending.insert(identity.clone()).then(|| Submission {
            identity,
            text: text.map(str::to_owned),
        })
    }

    // True means the visible editor still contains exactly the accepted move.
    pub fn finish(&mut self, job: Submission, accepted: bool, visible: &str) -> bool {
        self.sending.remove(&job.identity);
        let Some(text) = job.text.filter(|_| accepted) else {
            return false;
        };
        if self.active.as_ref() == Some(&job.identity) {
            return visible == text;
        }
        if self.saved.get(&job.identity) == Some(&text) {
            self.saved.remove(&job.identity);
        }
        false
    }

    pub fn change(
        &mut self,
        party: &str,
        state: &Value,
        text: &str,
        list: &[PartyRow],
    ) -> String {
        let next = (!party.is_empty()).then(|| {
            (
                party.to_owned(),
                state["created_at"].to_string(),
                state["hero"]["name"]
                    .as_str()
                    .unwrap_or_default()
                    .to_owned(),
            )
        });
        let changed = self.active != next;
        if changed {
            if let Some(old) = self.active.take().filter(|_| !text.is_empty()) {
                self.saved.insert(old, text.to_owned());
            }
            self.active = next;
        }
        self.saved.retain(|(key, created, _), _| {
            list.iter().any(|p| p.key == *key)
                && self
                    .active
                    .as_ref()
                    .is_none_or(|a| key != &a.0 || created == &a.1)
        });
        self.active
            .as_ref()
            .and_then(|k| self.saved.remove(k))
            .unwrap_or_else(|| {
                if changed || self.active.is_none() {
                    String::new()
                } else {
                    text.to_owned()
                }
            })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn only_clear_the_acknowledged_move_in_its_original_sheet() {
        let mut d = Drafts::default();
        let list = [PartyRow { key: "bay".into(), ..Default::default() }];
        let iris = json!({"created_at": 1, "hero":{"name":"Iris"}});
        let kai = json!({"created_at": 1, "hero":{"name":"Kai"}});
        d.change("bay", &iris, "", &list);
        let first = d.submit(Some("walk")).unwrap();
        assert!(d.pending());
        assert!(d.submit(Some("walk")).is_none());
        assert!(!d.finish(first, false, "walk"));
        assert!(!d.pending());
        let retry = d.submit(Some("walk")).unwrap();
        assert_eq!(d.change("bay", &kai, "walk", &list), "");
        assert!(!d.pending());
        let second = d.submit(Some("walk")).unwrap();
        assert!(!d.finish(retry, true, "walk"));
        assert!(d.pending());
        assert!(!d.finish(second, true, "walk faster"));
        assert_eq!(d.change("bay", &iris, "walk faster", &list), "");
        assert_eq!(d.change("bay", &kai, "", &list), "walk faster");
        let choice = d.submit(None).unwrap();
        assert!(!d.finish(choice, true, "walk faster"));
        let outgoing = d.submit(Some("walk faster")).unwrap();
        assert!(d.finish(outgoing, true, "walk faster"));
    }

    #[test]
    fn acknowledgement_requires_a_saved_turn_or_queue_receipt() {
        assert_eq!(accepted(&json!({"queued":true})), Ok(true));
        assert_eq!(accepted(&json!({"revision":5})), Ok(false));
        for rejected in [
            json!({}),
            json!({"queued":false}),
            json!({"error":"stale","revision":5}),
            json!({"ok":false,"queued":true}),
            Value::Null,
        ] {
            assert!(accepted(&rejected).is_err());
        }
    }

    #[test]
    fn unreadable_world_keeps_the_draft_until_the_same_hero_returns() {
        let mut drafts = Drafts::default();
        let mut row = [PartyRow { key: "port".into(), ..Default::default() }];
        let hero = json!({"created_at":7, "hero":{"name":"Iris"}});
        drafts.change("port", &hero, "", &row);
        row[0].unavailable = true;
        assert_eq!(drafts.change("", &Value::Null, "my turn", &row), "");
        assert!(drafts.submit(Some("my turn")).is_none());
        row[0].unavailable = false;
        assert_eq!(drafts.change("port", &hero, "", &row), "my turn");
    }

    #[test]
    fn unavailable_party_waits_for_user_and_does_not_redirect_a_draft() {
        let mut rows = vec![
            json!({"key":"pier","hero":"Iris","at_table":true}),
            json!({"key":"port","hero":"Iris","unavailable":true}),
        ];
        for (want, bookmark, selection) in [
            ("port", "pier", "pier"),
            ("", "port", "pier"),
            ("", "", "port"),
            ("", "", ""),
        ] {
            assert_eq!(choose(&rows, want, "Iris", bookmark, selection), ("", ""));
        }
        assert_eq!(choose(&rows[1..], "", "", "", ""), ("", ""));
        assert_eq!(choose(&rows, "pier", "Iris", "port", ""), ("pier", "Iris"));
        assert_eq!(choose(&rows, "", "", "pier", "port"), ("pier", ""));
        rows[1]["current"] = json!(true);
        assert_eq!(choose(&rows, "", "", "", ""), ("", ""));
        rows[1].as_object_mut().unwrap().remove("unavailable");
        assert_eq!(choose(&rows, "", "", "port", ""), ("port", ""));
    }

    #[test]
    fn resume_only_a_visible_party_and_drop_the_previous_hero_on_fallback() {
        let list = vec![
            json!({"key":"bay","at_table":true}),
            json!({"key":"old","current":true}),
            json!({"key":"east"}),
        ];
        assert_eq!(
            choose(&list, "east", "Iris", "bay", "old"),
            ("east", "Iris")
        );
        assert_eq!(choose(&list, "", "", "east", "old"), ("east", ""));
        assert_eq!(
            choose(&list, "removed", "Kai", "removed", "old"),
            ("old", "")
        );
        assert_eq!(choose(&list, "", "", "removed", ""), ("old", ""));
        assert_eq!(choose(&list[..1], "missing", "Kai", "", ""), ("bay", ""));
        assert_eq!(choose(&[], "gone", "Iris", "", ""), ("", ""));
    }

    #[test]
    fn separate_unsent_moves_by_party_incarnation_and_hero() {
        let mut drafts = Drafts::default();
        let iris = json!({"hero":{"name":"Iris"},"created_at":5});
        let kai = json!({"hero":{"name":"Kai"},"created_at":5});
        let keys = |k: &str| vec![PartyRow { key: k.to_owned(), ..Default::default() }];
        let mut both = keys("east");
        both.extend(keys("west"));
        assert_eq!(drafts.change("east", &iris, "", &both), "");
        assert_eq!(drafts.change("east", &iris, "unsent", &both), "unsent");
        assert_eq!(drafts.change("east", &kai, "unsent", &both), "");
        assert_eq!(drafts.change("west", &iris, "dive", &both), "");
        assert_eq!(drafts.change("east", &iris, "wait", &both), "unsent");
        assert_eq!(drafts.change("east", &kai, "", &both), "dive");
        assert_eq!(drafts.change("east", &iris, "dive", &both), "");
        assert_eq!(
            drafts.change(
                "east",
                &json!({"hero":{"name":"Iris"},"created_at":8}),
                "hidden",
                &both
            ),
            ""
        );
        drafts.change("east", &iris, "", &keys("east"));
        assert_eq!(drafts.change("west", &iris, "", &both), "");
    }

    #[test]
    fn profile_bookmark_handles_restart_invalid_files_and_empty_list() {
        let dir = std::env::temp_dir().join(format!("gm-resume-{}", std::process::id()));
        std::fs::create_dir(&dir).unwrap();
        let file = dir.join("game-selection.json");
        assert_eq!(read(&file), "");
        save(&file, "маяк #2").unwrap();
        assert_eq!(read(&file), "маяк #2");
        save(&file, "port").unwrap();
        assert_eq!(read(&file), "port");
        save(&file, "").unwrap();
        assert_eq!(read(&file), "");
        std::fs::write(&file, "{").unwrap();
        assert_eq!(read(&file), "");
        #[cfg(unix)]
        {
            let link = dir.join("link");
            std::os::unix::fs::symlink(&file, &link).unwrap();
            assert!(save(&link, "party").is_err());
            assert_eq!(std::fs::read_to_string(&file).unwrap(), "{");
            std::fs::remove_file(link).unwrap();
        }
        std::fs::remove_file(file).unwrap();
        std::fs::remove_dir(dir).unwrap();
    }
}
