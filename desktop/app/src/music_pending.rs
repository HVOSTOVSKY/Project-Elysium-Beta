use std::path::{Path, PathBuf};

use serde_json::{Value, json};

#[derive(Debug, PartialEq)]
pub enum Sent {
    Saved(f64),
    Rejected(String),
    Down(String),
    Blocked(String),
    Conflict(f64),
}

pub fn outcome(got: Result<Value, String>) -> Sent {
    match got {
        Err(e) => Sent::Down(e),
        Ok(v) if v.get("http_status").is_some() || v.get("error").is_some() => {
            let error = v["error"]
                .as_str()
                .or_else(|| v["result"].as_str())
                .unwrap_or_else(|| crate::labels::t("score_unconfirmed"))
                .to_owned();
            match v["http_status"].as_u64() {
                Some(408 | 429 | 502..=504) => Sent::Down(error),
                _ => Sent::Blocked(error),
            }
        }
        Ok(v) => match v["updated"]
            .as_f64()
            .filter(|_| v["saved"].as_bool() == Some(true))
        {
            Some(updated) => Sent::Saved(updated),
            None => match v["current"]
                .as_f64()
                .filter(|_| v["conflict"].as_bool() == Some(true))
            {
                Some(current) => Sent::Conflict(current),
                None => Sent::Rejected(
                    v["result"]
                        .as_str()
                        .unwrap_or_else(|| crate::labels::t("score_unconfirmed"))
                        .to_string(),
                ),
            },
        },
    }
}

pub fn dir() -> PathBuf {
    let allowed = std::env::var_os("ELY_MUSIC_ROOT").map(PathBuf::from);
    journal_dir(&crate::daw::model::music_root(), allowed.as_deref())
}

pub fn local_recovery(dir: &Path) -> bool {
    dir.ends_with("music-recovery")
}

fn journal_dir(root: &Path, allowed: Option<&Path>) -> PathBuf {
    if !root.is_symlink() {
        return root.join("pending");
    }
    if let Some(target) = allowed
        && target.is_absolute()
        && target.parent().is_some()
        && target.is_dir()
        && root.read_link().as_deref().ok() == Some(target)
        && target.canonicalize().as_deref().ok() == Some(target)
    {
        return target.join("pending");
    }
    root.with_file_name("music-recovery")
}

fn file(dir: &Path, id: &str) -> PathBuf {
    let safe: String = id
        .chars()
        .map(|c| {
            if c.is_alphanumeric() || c == '-' || c == '_' {
                c
            } else {
                '_'
            }
        })
        .collect();
    dir.join(format!("{safe}.json"))
}

static JOURNAL: std::sync::Mutex<()> = std::sync::Mutex::new(());

pub fn put(dir: &Path, id: &str, piece: &Value) -> std::io::Result<()> {
    let _guard = JOURNAL.lock().unwrap();
    if dir.is_symlink() || file(dir, id).is_symlink() || piece["id"].as_str() != Some(id) {
        return Err(std::io::Error::other("Invalid recovery path or project ID"));
    }
    std::fs::create_dir_all(dir)?;
    let at = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|d| d.as_secs())
        .unwrap_or(0);
    let body = serde_json::to_vec(&json!({ "id": id, "at": at, "piece": piece }))
        .map_err(std::io::Error::other)?;
    let path = file(dir, id);
    if path.try_exists()? {
        if !path.is_file() {
            return Err(std::io::Error::other("Invalid recovery file"));
        }
        if !get(dir, id).is_some_and(|previous| same_base(&previous, piece)) {
            archive(&path)?;
        }
    }
    crate::atomic_file::write(&path, &body)
}

fn read(path: &Path) -> Option<(String, Value)> {
    let dir = path.parent()?;
    if dir.is_symlink() || !path.symlink_metadata().ok()?.is_file() {
        return None;
    }
    let mut v: Value = serde_json::from_slice(&std::fs::read(path).ok()?).ok()?;
    let id = v["id"].as_str()?.to_owned();
    if id.is_empty() || file(dir, &id) != path || v["piece"]["id"].as_str() != Some(&id) {
        return None;
    }
    Some((id, v["piece"].take()))
}

pub fn get(dir: &Path, id: &str) -> Option<Value> {
    let (stored, piece) = read(&file(dir, id))?;
    (stored == id).then_some(piece)
}

fn archive(path: &Path) -> std::io::Result<()> {
    let mut backup = path.with_extension("rejected.json");
    let mut n = 1;
    while backup.try_exists()? || backup.is_symlink() {
        backup = path.with_extension(format!("{n}.rejected.json"));
        n += 1;
    }
    std::fs::rename(path, backup)
}

// Old projects can lack stamps. A missing stamp must not match a known one.
pub fn same_base(a: &Value, b: &Value) -> bool {
    a["id"].is_string()
        && a["id"] == b["id"]
        && ["created", "updated"]
            .iter()
            .all(|&key| match (a.get(key), b.get(key)) {
                (None, None) => true,
                (Some(x), Some(y)) => x
                    .as_f64()
                    .zip(y.as_f64())
                    .is_some_and(|(x, y)| x >= 0.0 && y >= 0.0 && (x - y).abs() <= 1e-6),
                _ => false,
            })
}

pub fn restore(dir: &Path, id: &str, current: &Value) -> Option<Value> {
    (!local_recovery(dir))
        .then(|| get(dir, id))
        .flatten()
        .filter(|piece| piece != current && same_base(piece, current))
}

// Keep HTTP outside the lock. An acknowledgement belongs to the snapshot read before it.
pub fn settle(dir: &Path, id: &str, before: &Value, sent: &Sent) -> std::io::Result<bool> {
    let _guard = JOURNAL.lock().unwrap();
    if get(dir, id).as_ref() != Some(before) {
        return Ok(false);
    }
    let path = file(dir, id);
    match sent {
        Sent::Saved(_) => std::fs::remove_file(path)?,
        Sent::Rejected(_) | Sent::Conflict(_) => archive(&path)?,
        Sent::Down(_) | Sent::Blocked(_) => {}
    }
    Ok(true)
}

pub fn all(dir: &Path) -> Vec<(String, Value)> {
    if dir.is_symlink() {
        return Vec::new();
    }
    let Ok(rd) = std::fs::read_dir(dir) else {
        return Vec::new();
    };
    let mut out: Vec<(String, Value)> = rd
        .flatten()
        .filter_map(|e| {
            let name = e.file_name().to_string_lossy().to_string();
            if !name.ends_with(".json") || name.ends_with(".rejected.json") {
                return None;
            }
            read(&e.path())
        })
        .collect();
    out.sort_by(|a, b| a.0.cmp(&b.0));
    out
}

#[cfg(test)]
fn flush(
    dir: &Path,
    skip: Option<&str>,
    send: impl Fn(&str, &Value) -> Sent,
) -> Vec<(String, Sent)> {
    let mut out = Vec::new();
    for (id, piece) in all(dir) {
        if skip == Some(id.as_str()) {
            continue;
        }
        let sent = send(&id, &piece);
        match settle(dir, &id, &piece, &sent) {
            Ok(true) => out.push((id, sent)),
            Err(error) => out.push((id, Sent::Blocked(error.to_string()))),
            Ok(false) => {}
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    fn temp(tag: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("ely-pending-{tag}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&d);
        d
    }

    #[test]
    fn piano_edit_conflict_archives_exact_clip_speed() {
        let root = crate::atomic_file::Scratch::beside(&std::env::temp_dir().join("speed")).unwrap();
        let piece = json!({"id":"speed", "clips":[{"speed":0.9886364936828613_f64}]});
        put(&root.0, "speed", &piece).unwrap();
        let bytes = std::fs::read(file(&root.0, "speed")).unwrap();
        assert!(settle(&root.0, "speed", &piece, &Sent::Conflict(3.0)).unwrap());
        assert_eq!(std::fs::read(root.0.join("speed.rejected.json")).unwrap(), bytes);
        assert!(get(&root.0, "speed").is_none());
    }

    #[test]
    fn recovery_identity_checks_both_score_and_base_revision() {
        let root = crate::atomic_file::Scratch::beside(&std::env::temp_dir().join("mix")).unwrap();
        let live = json!({"id":"mix","created":10.0,"updated":20.0,"title":"saved"});
        let mut draft = live.clone();
        draft["title"] = json!("offline");
        draft["created"] = json!(10.00000025);
        put(&root.0, "mix", &draft).unwrap();
        assert_eq!(restore(&root.0, "mix", &live), Some(draft.clone()));
        assert!(restore(&root.0, "mix", &draft).is_none());
        for key in ["created", "updated", "id"] {
            let mut other = live.clone();
            other[key] = json!(42);
            assert!(restore(&root.0, "mix", &other).is_none(), "{key}");
            other.as_object_mut().unwrap().remove(key);
            assert!(restore(&root.0, "mix", &other).is_none(), "{key} missing");
        }
        assert_eq!(get(&root.0, "mix"), Some(draft));
    }

    #[test]
    fn recovery_identity_preserves_both_generations_on_disconnect() {
        let root = crate::atomic_file::Scratch::beside(&std::env::temp_dir().join("mix")).unwrap();
        let old = json!({"id":"mix","created":5,"updated":20,"title":"old"});
        let live = json!({"id":"mix","created":10,"updated":20,"title":"new"});
        put(&root.0, "mix", &old).unwrap();
        let original = std::fs::read(file(&root.0, "mix")).unwrap();
        put(&root.0, "mix", &live).unwrap();
        assert_eq!(all(&root.0), [("mix".into(), live)]);
        assert_eq!(
            std::fs::read(root.0.join("mix.rejected.json")).unwrap(),
            original
        );
    }

    #[test]
    fn recovery_identity_keeps_unreadable_journal_bytes() {
        let root = crate::atomic_file::Scratch::beside(&std::env::temp_dir().join("mix")).unwrap();
        let raw = b"{partial";
        std::fs::write(file(&root.0, "mix"), raw).unwrap();
        put(&root.0, "mix", &json!({"id":"mix","updated":5})).unwrap();
        assert_eq!(
            std::fs::read(root.0.join("mix.rejected.json")).unwrap(),
            raw
        );
    }

    #[test]
    fn a_failed_save_is_kept_and_the_newest_snapshot_wins() {
        let d = temp("keep");
        put(&d, "5", &json!({"id": "5", "title": "старое"})).unwrap();
        put(&d, "5", &json!({"id": "5", "title": "новое"})).unwrap();
        put(&d, "imp/7", &json!({"id": "imp/7"})).unwrap();
        assert_eq!(get(&d, "5").unwrap()["title"], "новое");
        let ids: Vec<String> = all(&d).into_iter().map(|(id, _)| id).collect();
        assert_eq!(
            ids,
            ["5", "imp/7"],
            "id с «/» — свой файл, id в журнале целый"
        );
        settle(&d, "5", &get(&d, "5").unwrap(), &Sent::Saved(1.0)).unwrap();
        assert!(get(&d, "5").is_none());
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn flushing_drops_saved_shelves_rejected_and_keeps_undelivered() {
        let d = temp("flush");
        for id in ["a", "b", "c", "open"] {
            put(&d, id, &json!({"id": id})).unwrap();
        }
        let got = flush(&d, Some("open"), |id, _| match id {
            "a" => Sent::Saved(2.0),
            "b" => Sent::Rejected("чужая правка".into()),
            _ => Sent::Down("connection refused".into()),
        });
        assert_eq!(got.len(), 3, "открытую пьесу шлёт окно, а не журнал");
        let left: Vec<String> = all(&d).into_iter().map(|(id, _)| id).collect();
        assert_eq!(left, ["c", "open"]);
        assert!(
            d.join("b.rejected.json").exists(),
            "отказанная правка не пропала"
        );
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn only_an_unreachable_daemon_counts_as_down() {
        assert_eq!(
            outcome(Err("Connection refused".into())),
            Sent::Down("Connection refused".into())
        );
        assert_eq!(
            outcome(Ok(json!({"saved": true, "updated": 7.5}))),
            Sent::Saved(7.5)
        );
        assert_eq!(
            outcome(Ok(json!({"saved": false, "result": "чужая правка"}))),
            Sent::Rejected("чужая правка".into())
        );
        assert_eq!(
            outcome(Ok(
                json!({"saved": false, "conflict": true, "current": 9.25, "result": "пьесу успели поменять"})
            )),
            Sent::Conflict(9.25)
        );
        let port = std::net::TcpListener::bind("127.0.0.1:0")
            .unwrap()
            .local_addr()
            .unwrap()
            .port();
        let client = crate::daemon::Client::new(&format!("http://127.0.0.1:{port}"));
        assert!(matches!(
            outcome(client.post("/api/music", json!({"action": "save"}))),
            Sent::Down(_)
        ));
    }

    #[test]
    fn slow_retry_cannot_consume_a_newer_snapshot() {
        for response in [
            Sent::Saved(12.0),
            Sent::Conflict(12.0),
            Sent::Rejected("stale".into()),
        ] {
            let d = temp("slow");
            put(&d, "mix", &json!({"id":"mix","title":"first"})).unwrap();
            let newer = json!({"id":"mix","title":"second"});
            let _ = flush(&d, None, |id, _| {
                put(&d, id, &newer).unwrap();
                match &response {
                    Sent::Saved(stamp) => Sent::Saved(*stamp),
                    Sent::Conflict(stamp) => Sent::Conflict(*stamp),
                    _ => Sent::Rejected("stale".into()),
                }
            });
            assert_eq!(get(&d, "mix"), Some(newer));
            let _ = std::fs::remove_dir_all(&d);
        }
    }

    #[test]
    fn consecutive_conflicts_preserve_both_drafts() {
        let d = temp("both");
        for i in 1..=2 {
            put(&d, "new", &json!({"id":"new","edit":i})).unwrap();
            flush(&d, None, |_, _| Sent::Conflict(9.0));
        }
        assert!(all(&d).is_empty());
        let mut edits = std::fs::read_dir(&d)
            .unwrap()
            .flatten()
            .filter(|e| e.file_name().to_string_lossy().ends_with(".rejected.json"))
            .map(|e| {
                serde_json::from_slice::<Value>(&std::fs::read(e.path()).unwrap()).unwrap()["piece"]
                    ["edit"]
                    .as_i64()
                    .unwrap()
            })
            .collect::<Vec<_>>();
        edits.sort();
        assert_eq!(edits, [1, 2]);
        let _ = std::fs::remove_dir_all(&d);
    }

    #[test]
    fn an_http_denial_is_not_a_disconnected_daemon() {
        use std::io::{BufRead, BufReader, Read, Write};
        let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
        let url = format!("http://{}", listener.local_addr().unwrap());
        let worker = std::thread::spawn(move || {
            let (mut stream, _) = listener.accept().unwrap();
            stream.set_read_timeout(Some(std::time::Duration::from_secs(5))).unwrap();
            // Closing with unread body bytes can reset the socket before the client sees the 400.
            let mut input = BufReader::new(&stream);
            let count = input
                .by_ref()
                .lines()
                .map(Result::unwrap)
                .take_while(|line| !line.is_empty())
                .filter_map(|line| {
                    let (name, value) = line.split_once(':')?;
                    name.eq_ignore_ascii_case("content-length")
                        .then(|| value.trim().parse::<usize>().unwrap())
                })
                .last()
                .unwrap();
            let mut request = vec![0; count];
            input.read_exact(&mut request).unwrap();
            assert_eq!(serde_json::from_slice::<Value>(&request).unwrap()["action"], "save");
            let body = r#"{"error":"Ссылка вместо каталога проекта"}"#;
            write!(stream,"HTTP/1.1 400 Bad Request\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{}",body.len(),body).unwrap();
        });
        let client = crate::daemon::Client::new(&url);
        let result = outcome(client.save_score(&json!({"id":"mix"})));
        worker.join().unwrap();
        assert_eq!(
            result,
            Sent::Blocked("Ссылка вместо каталога проекта".into())
        );
    }
    #[test]
    fn a_foreign_payload_never_enters_the_replay_queue() {
        let d = temp("wrong");
        std::fs::create_dir_all(&d).unwrap();
        std::fs::write(
            d.join("mine.json"),
            br#"{"id":"mine","piece":{"id":"different"}}"#,
        )
        .unwrap();
        std::fs::write(
            d.join("wrong.json"),
            br#"{"id":"other","piece":{"id":"other"}}"#,
        )
        .unwrap();
        assert!(get(&d, "mine").is_none());
        assert!(all(&d).is_empty());
        assert!(put(&d, "mine", &json!({"id":"other"})).is_err());
        let _ = std::fs::remove_dir_all(&d);
    }

    #[cfg(unix)]
    #[test]
    fn a_redirected_queue_does_not_receive_a_draft() {
        let d = temp("redirect");
        std::fs::create_dir_all(d.join("elsewhere")).unwrap();
        let alias = d.join("pending");
        std::os::unix::fs::symlink(d.join("elsewhere"), &alias).unwrap();
        assert!(put(&alias, "song", &json!({"id":"song"})).is_err());
        assert!(!alias.join("song.json").exists());
        let _ = std::fs::remove_dir_all(&d);
    }

    #[cfg(unix)]
    #[test]
    fn unapproved_library_uses_a_separate_recovery_folder() {
        let d = temp("library");
        let target = d.join("other");
        let root = d.join("music");
        std::fs::create_dir_all(&target).unwrap();
        std::os::unix::fs::symlink(&target, &root).unwrap();
        let local = journal_dir(&root, None);
        assert_eq!(local, d.join("music-recovery"));
        assert_eq!(journal_dir(&root, Some(&d)), local);
        assert_eq!(journal_dir(&root, Some(&target)), target.join("pending"));
        put(&local, "song", &json!({"id":"song"})).unwrap();
        assert!(!target.join("pending").exists());
        let _ = std::fs::remove_dir_all(&d);
    }
}
