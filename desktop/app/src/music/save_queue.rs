//! Serialize writes per score. Never hold the editor lock during an HTTP request.
use crate::music_pending::{self as pending, Sent};
use serde_json::{Value, json};
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::{LazyLock, Mutex};
use std::time::Duration;

#[derive(Default)]
struct Slot {
    queued: Option<(Value, bool)>,
}

static SAVING: LazyLock<Mutex<HashMap<String, Slot>>> =
    LazyLock::new(|| Mutex::new(HashMap::new()));

pub(super) fn begin(current: &Mutex<Value>, explicit: bool) -> Option<(String, Value)> {
    let mut jobs = SAVING.lock().unwrap();
    let snapshot = current.lock().unwrap()["piece"].clone();
    let id = snapshot["id"].as_str()?.to_string();
    if id.is_empty() {
        return None;
    }
    if let Some(slot) = jobs.get_mut(&id) {
        slot.queued = Some((snapshot, explicit));
        return None;
    }
    jobs.insert(id.clone(), Slot::default());
    Some((id, snapshot))
}

pub(super) fn reserve_replay(dir: &std::path::Path, id: &str, draft: &Value) -> bool {
    let mut jobs = SAVING.lock().unwrap();
    if jobs.contains_key(id) || pending::get(dir, id).as_ref() != Some(draft) {
        return false;
    }
    jobs.insert(id.to_string(), Slot::default());
    true
}

pub(super) struct Job {
    pub dir: PathBuf,
    pub id: String,
    pub snapshot: Value,
    pub explicit: bool,
    pub replay: bool,
}

impl Job {
    pub(super) fn run(
        self,
        current: &Mutex<Value>,
        mut send: impl FnMut(&Value) -> Sent,
        mut notify: impl FnMut(String, bool),
    ) {
        let Self {
            dir,
            id,
            mut snapshot,
            explicit,
            mut replay,
        } = self;
        let mut force = explicit;

        loop {
            let prior = pending::get(&dir, &id).filter(|p| pending::same_base(p, &snapshot));
            let mut sent = send(&snapshot);
            if let Sent::Conflict(current) = &sent
                && force
            {
                force = false;
                let mut retry = snapshot.clone();
                retry["updated"] = json!(current);
                sent = send(&retry);
            }
            let mut notice = None;
            let mut reconnect = false;
            let mut updated = None;
            match &sent {
                Sent::Saved(stamp) => {
                    updated = Some(*stamp);
                    if let Some(previous) = prior
                        && let Err(error) = pending::settle(&dir, &id, &previous, &sent)
                    {
                        notice = Some((
                            crate::labels::fill("score_cleanup", &[&id, &error.to_string()]),
                            true,
                        ));
                    } else if force || replay {
                        notice = Some((crate::labels::fill("score_saved", &[&id]), false));
                    }
                }
                _ => {
                    let latest = SAVING.lock().unwrap().get_mut(&id).and_then(|slot| {
                        slot.queued
                            .take_if(|(next, _)| pending::same_base(next, &snapshot))
                    });
                    if let Some((newer, manual)) = latest {
                        snapshot = newer;
                        replay = false;
                        if manual || matches!(sent, Sent::Rejected(_)) {
                            force = manual;
                            continue;
                        }
                    }
                    let error = match &sent {
                        Sent::Blocked(reason) | Sent::Rejected(reason) | Sent::Down(reason) => {
                            reason.as_str()
                        }
                        _ => crate::labels::t("score_conflict"),
                    };
                    let backup = if prior.as_ref() == Some(&snapshot) {
                        Ok(())
                    } else {
                        pending::put(&dir, &id, &snapshot)
                    };
                    let backup = backup.and_then(|()| {
                        if matches!(sent, Sent::Rejected(_) | Sent::Conflict(_))
                            && !pending::settle(&dir, &id, &snapshot, &sent)?
                        {
                            return Err(std::io::Error::other("Recovery copy changed"));
                        }
                        Ok(())
                    });
                    let message = match backup {
                        Err(e) => {
                            crate::labels::fill("score_no_backup", &[&id, error, &e.to_string()])
                        }
                        Ok(()) if pending::local_recovery(&dir) => {
                            crate::labels::fill("score_untrusted", &[&id])
                        }
                        Ok(()) => {
                            reconnect = matches!(sent, Sent::Down(_));
                            let key = match &sent {
                                Sent::Down(_) => "score_waiting",
                                Sent::Conflict(_) => "score_conflict_copy",
                                Sent::Rejected(_) => "score_rejected",
                                _ => "score_blocked",
                            };
                            crate::labels::fill(key, &[&id, error])
                        }
                    };
                    if !replay || !reconnect {
                        notice = Some((message, true));
                    }
                }
            }
            let next = {
                let mut jobs = SAVING.lock().unwrap();
                if let Some(stamp) = updated {
                    let mut current = current.lock().unwrap();
                    let piece = &mut current["piece"];
                    if pending::same_base(piece, &snapshot)
                        && piece["updated"].as_f64().unwrap_or_default() < stamp
                    {
                        piece["updated"] = json!(stamp);
                    }
                }
                let queued = jobs.get_mut(&id).and_then(|slot| slot.queued.take());
                if queued.is_none() {
                    jobs.remove(&id);
                }
                queued
            };
            if let Some((mut newer, manual)) = next {
                if let Some(stamp) = updated
                    && pending::same_base(&newer, &snapshot)
                {
                    newer["updated"] = json!(stamp);
                }
                snapshot = newer;
                force = manual;
                replay = false;
                continue;
            }
            if let Some((text, warning)) = notice {
                notify(text, warning);
            }
            if reconnect {
                std::thread::sleep(Duration::from_secs(5));
                if dir == pending::dir() && reserve_replay(&dir, &id, &snapshot) {
                    force = false;
                    replay = true;
                    continue;
                }
            }
            break;
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn start(dir: &std::path::Path, id: &str, explicit: bool) -> (Mutex<Value>, Job) {
        let current = Mutex::new(json!({"piece":{"id":id,"updated":1.0,"title":"first"}}));
        let (id, snapshot) = begin(&current, explicit).unwrap();
        (
            current,
            Job {
                dir: dir.to_owned(),
                id,
                snapshot,
                explicit,
                replay: false,
            },
        )
    }

    #[test]
    fn recovery_identity_acknowledgement_cannot_erase_another_draft() {
        let root = crate::atomic_file::Scratch::beside(&std::env::temp_dir().join("mix")).unwrap();
        let old = json!({"id":"prior","created":10,"updated":1.0,"title":"old"});
        pending::put(&root.0, "prior", &old).unwrap();
        let (current, mut job) = start(&root.0, "prior", false);
        job.snapshot["created"] = json!(20);
        job.run(&current, |_| Sent::Saved(4.0), |_, _| {});
        assert_eq!(pending::get(&root.0, "prior"), Some(old));
    }

    #[test]
    fn recovery_identity_delayed_acknowledgement_does_not_rebase_another_score() {
        let root = crate::atomic_file::Scratch::beside(&std::env::temp_dir().join("mix")).unwrap();
        let (current, mut job) = start(&root.0, "switched", false);
        job.snapshot["created"] = json!(10);
        let mut requests = vec![];
        job.run(
            &current,
            |piece| {
                requests.push(piece["updated"].clone());
                if requests.len() == 1 {
                    current.lock().unwrap()["piece"]["created"] = json!(20);
                    assert!(begin(&current, false).is_none());
                    Sent::Saved(10.0)
                } else {
                    Sent::Blocked("offline".into())
                }
            },
            |_, _| {},
        );
        assert_eq!(requests, [json!(1.0), json!(1.0)]);
        assert_eq!(current.lock().unwrap()["piece"]["updated"], 1.0);
    }

    #[test]
    fn recovery_identity_failed_save_keeps_both_generations() {
        let root = crate::atomic_file::Scratch::beside(&std::env::temp_dir().join("mix")).unwrap();
        let (current, mut job) = start(&root.0, "reused", false);
        job.snapshot["created"] = json!(10);
        let mut sent = 0;
        job.run(
            &current,
            |_| {
                sent += 1;
                if sent == 1 {
                    current.lock().unwrap()["piece"]["created"] = json!(20);
                    assert!(begin(&current, false).is_none());
                }
                Sent::Blocked("readonly".into())
            },
            |_, _| {},
        );
        assert_eq!(sent, 2);
        let copy = std::fs::read(root.0.join("reused.rejected.json")).unwrap();
        assert_eq!(
            serde_json::from_slice::<Value>(&copy).unwrap()["piece"]["created"],
            10
        );
        assert_eq!(pending::get(&root.0, "reused").unwrap()["created"], 20);
    }

    #[test]
    fn edit_during_save_uses_latest_title_and_confirmed_stamp() {
        let root = crate::atomic_file::Scratch::beside(&std::env::temp_dir().join("mix")).unwrap();
        let (current, job) = start(&root.0, "changing", false);
        let mut received = vec![];
        job.run(
            &current,
            |piece| {
                received.push((piece["title"].clone(), piece["updated"].clone()));
                if received.len() == 1 {
                    for title in ["second", "third"] {
                        current.lock().unwrap()["piece"]["title"] = json!(title);
                        assert!(begin(&current, false).is_none());
                    }
                }
                Sent::Saved(1.0 + received.len() as f64)
            },
            |_, _| {},
        );
        assert_eq!(
            received,
            [(json!("first"), json!(1.0)), (json!("third"), json!(2.0))]
        );
        assert_eq!(current.lock().unwrap()["piece"]["updated"], 3.0);
    }

    #[test]
    fn explicit_retry_stays_with_its_own_score() {
        let root = crate::atomic_file::Scratch::beside(&std::env::temp_dir().join("mix")).unwrap();
        let (a, manual) = start(&root.0, "manual", true);
        let (b, auto) = start(&root.0, "automatic", false);
        let mut attempts = 0;
        auto.run(
            &b,
            |_| {
                attempts += 1;
                Sent::Conflict(4.0)
            },
            |_, _| {},
        );
        assert_eq!(attempts, 1);
        assert!(root.0.join("automatic.rejected.json").exists());
        let mut versions = vec![];
        manual.run(
            &a,
            |piece| {
                versions.push(piece["updated"].clone());
                if versions.len() == 1 {
                    Sent::Conflict(4.0)
                } else {
                    Sent::Saved(5.0)
                }
            },
            |_, _| {},
        );
        assert_eq!(versions, [json!(1.0), json!(4.0)]);
        assert_eq!(a.lock().unwrap()["piece"]["updated"], 5.0);
        assert_eq!(b.lock().unwrap()["piece"]["updated"], 1.0);
    }

    #[test]
    fn refusal_preserves_newest_edit_and_replay_is_exclusive() {
        let root = crate::atomic_file::Scratch::beside(&std::env::temp_dir().join("mix")).unwrap();
        let (current, job) = start(&root.0, "refused", false);
        let mut failures = 0;
        job.run(
            &current,
            |_| {
                failures += 1;
                current.lock().unwrap()["piece"]["title"] = json!("latest");
                assert!(begin(&current, false).is_none());
                Sent::Blocked("No access".into())
            },
            |_, failed| assert!(failed),
        );
        assert_eq!(failures, 1);
        let snapshot = pending::get(&root.0, "refused").unwrap();
        assert_eq!(snapshot["title"], "latest");
        assert!(reserve_replay(&root.0, "refused", &snapshot));
        assert!(!reserve_replay(&root.0, "refused", &snapshot));
        let replay = Job {
            dir: root.0.clone(),
            id: "refused".into(),
            snapshot,
            explicit: false,
            replay: true,
        };
        replay.run(&current, |_| Sent::Saved(2.0), |_, failed| assert!(!failed));
        assert!(pending::get(&root.0, "refused").is_none());
    }
}
