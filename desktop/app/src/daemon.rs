use std::sync::OnceLock;
use std::time::Duration;

use serde_json::{Value, json};

#[derive(Clone)]
pub struct Client {
    base: String,
    agent: ureq::Agent,
    slow: ureq::Agent,
}

type Res<T> = Result<T, String>;

fn why(e: ureq::Error) -> String {
    match e {
        ureq::Error::Timeout(_) => {
            "демон не ответил вовремя (что его держало — в ely.log)".to_string()
        }
        ureq::Error::Io(io) if io.kind() == std::io::ErrorKind::ConnectionRefused => {
            "демон не запущен или перезапускается".to_string()
        }
        e => e.to_string(),
    }
}

const DEFAULT_URL: &str = "http://127.0.0.1:18770";
static ACTIVE: OnceLock<Client> = OnceLock::new();

fn endpoint(snapshot: bool, explicit: Option<&str>) -> Option<&str> {
    let Some(url) = explicit else {
        return Some(DEFAULT_URL);
    };
    let base = url.strip_suffix('/').unwrap_or(url);
    let port = base.strip_prefix("http://127.0.0.1:")?;
    (snapshot && port.bytes().all(|b| b.is_ascii_digit()) && port.parse::<u16>().ok()? > 0)
        .then_some(base)
}

pub fn connect(snapshot: bool, explicit: Option<&str>) -> Option<Client> {
    let local = std::env::var("ELY_WORKSTATION_PORT")
        .ok()
        .and_then(|s| s.parse::<u16>().ok())
        .filter(|port| *port != 0)
        .map(|port| format!("http://127.0.0.1:{port}"));
    let base = if explicit.is_some() {
        endpoint(snapshot, explicit)?
    } else {
        local.as_deref().unwrap_or(DEFAULT_URL)
    };
    let client = Client::new(base);
    ACTIVE.set(client.clone()).ok()?;
    Some(client)
}

pub fn base() -> &'static str {
    ACTIVE.get().map_or(DEFAULT_URL, |c| c.base.as_str())
}

impl Client {
    pub fn active() -> Self {
        ACTIVE.get_or_init(|| Self::new(DEFAULT_URL)).clone()
    }

    pub fn new(base: &str) -> Self {
        let make = |secs| -> ureq::Agent {
            ureq::Agent::config_builder()
                .timeout_global(Some(Duration::from_secs(secs)))
                .max_redirects(0)
                .http_status_as_error(false)
                .build()
                .into()
        };
        Self {
            base: base.trim_end_matches('/').to_string(),
            agent: make(25),
            slow: make(330),
        }
    }

    pub fn get(&self, path: &str) -> Res<Value> {
        let resp = self
            .agent
            .get(&format!("{}{}", self.base, path))
            .header("Origin", &self.base)
            .header(
                "X-Elysium-Key",
                std::env::var("ELY_WORKSTATION_KEY").unwrap_or_default(),
            )
            .call()
            .map_err(why)?;
        answer(resp, false)
    }

    pub fn post(&self, path: &str, body: Value) -> Res<Value> {
        self.post_with(&self.agent, path, body)
    }

    pub fn model_action(&self, action: &str, profile: &str) -> Res<Value> {
        self.post_with(
            &self.slow,
            "/api/control",
            json!({ "action": action, "profile": profile }),
        )
    }

    pub fn post_slow(&self, path: &str, body: Value) -> Res<Value> {
        self.post_with(&self.slow, path, body)
    }

    pub fn render_music(&self, body: Value) -> Res<Value> {
        self.post_with(&self.slow, "/api/music", body)
    }

    pub(crate) fn save_score(&self, piece: &Value) -> Res<Value> {
        let data = json!({"action":"save", "piece":piece, "expect":piece["updated"]});
        let response = self.post_json(&self.agent, "/api/music", data)?;
        let status = response.status().as_u16();
        Ok(answer(response, false)
            .unwrap_or_else(|reason| json!({"saved":false, "http_status":status, "result":reason})))
    }

    fn post_with(&self, agent: &ureq::Agent, path: &str, body: Value) -> Res<Value> {
        answer(self.post_json(agent, path, body)?, path == "/api/control")
    }

    fn post_json(
        &self,
        agent: &ureq::Agent,
        path: &str,
        body: Value,
    ) -> Res<ureq::http::Response<ureq::Body>> {
        agent
            .post(&format!("{}{}", self.base, path))
            .header("Origin", &self.base)
            .header(
                "X-Elysium-Key",
                std::env::var("ELY_WORKSTATION_KEY").unwrap_or_default(),
            )
            .send_json(body)
            .map_err(why)
    }

    pub fn bytes(&self, path: &str) -> Res<Vec<u8>> {
        self.agent
            .get(&format!("{}{}", self.base, path))
            .header("Origin", &self.base)
            .header(
                "X-Elysium-Key",
                std::env::var("ELY_WORKSTATION_KEY").unwrap_or_default(),
            )
            .call()
            .map_err(why)
            .and_then(|r| {
                if r.status().is_success() {
                    Ok(r)
                } else {
                    Err(format!("демон ответил {}", r.status()))
                }
            })?
            .body_mut()
            .with_config()
            .limit(64 * 1024 * 1024)
            .read_to_vec()
            .map_err(why)
    }

    pub fn control(&self, action: &str) -> Res<Value> {
        self.post("/api/control", json!({ "action": action }))
    }

    pub fn send(&self, text: &str, files: &[std::path::PathBuf], revision: &str) -> Res<String> {
        use base64::Engine;
        let mut list = Vec::new();
        for path in files {
            let data = std::fs::read(path).map_err(|e| format!("{}: {e}", path.display()))?;
            let name = path
                .file_name()
                .map(|n| n.to_string_lossy().to_string())
                .unwrap_or_default();
            list.push(json!({ "name": name, "data": base64::engine::general_purpose::STANDARD.encode(data) }));
        }
        let body = json!({ "text": text, "files": list, "revision": revision });
        let agent = if files.is_empty() {
            &self.agent
        } else {
            &self.slow
        };
        let sent = self.post_with(agent, "/api/chat/send", body)?;
        sent["job"]
            .as_str()
            .filter(|id| !id.trim().is_empty())
            .map(str::to_string)
            .ok_or_else(|| "демон не дал номер хода".into())
    }

    pub fn listen(&self, wav: &[u8]) -> Res<String> {
        use base64::Engine;
        let audio = base64::engine::general_purpose::STANDARD.encode(wav);
        let got = self.post_with(&self.slow, "/api/voice/listen", json!({ "audio": audio }))?;
        Ok(got["text"].as_str().unwrap_or("").trim().to_string())
    }

    pub fn job(&self, id: &str) -> Res<Value> {
        self.get(&format!("/api/chat/job?id={}", enc(id)))
    }
}

fn answer(mut resp: ureq::http::Response<ureq::Body>, control: bool) -> Res<Value> {
    let status = resp.status();
    if status.as_u16() == 204 {
        return Ok(Value::Null);
    }
    let body: Value = resp.body_mut().read_json().map_err(|e| {
        if status.is_success() {
            format!("Ответ демона не удалось прочитать как JSON: {e}")
        } else {
            format!("Демон ответил {status}")
        }
    })?;
    if status.is_success() && (!control || body["ok"].as_bool() != Some(false)) {
        return Ok(body);
    }
    Err(body["error"]
        .as_str()
        .map(str::to_string)
        .unwrap_or_else(|| {
            if status.is_success() {
                "Демон отклонил запрос".into()
            } else {
                format!("Демон ответил {status}")
            }
        }))
}

pub fn enc(text: &str) -> String {
    let mut out = String::new();
    for b in text.bytes() {
        match b {
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~' => {
                out.push(b as char)
            }
            _ => out.push_str(&format!("%{b:02X}")),
        }
    }
    out
}

pub fn project_rows<'a>(response: &'a Value, key: &str) -> Res<&'a [Value]> {
    if let Some(error) = response["error"].as_str().filter(|e| !e.trim().is_empty()) {
        return Err(error.to_owned());
    }
    if response["ok"] == false {
        return Err("Не удалось загрузить список. Повтори запрос.".into());
    }
    let rows = response[key]
        .as_array()
        .ok_or("Нет списка в ответе студии. Проверь версию Элизиума.")?;
    if rows
        .iter()
        .any(|row| row["id"].as_str().is_none_or(|id| id.trim().is_empty()))
    {
        return Err("Получена запись без идентификатора. Обнови список.".into());
    }
    Ok(rows)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn project_rows_distinguish_empty_and_unavailable() {
        use serde_json::json;
        let empty = json!({"pieces":[]});
        assert!(project_rows(&empty, "pieces").unwrap().is_empty());
        assert!(project_rows(&empty, "docs").is_err());
        assert!(project_rows(&json!({"docs":[{"id":" "}]}), "docs").is_err());
        assert!(project_rows(&json!({"ok":false,"docs":[]}), "docs").is_err());
        assert_eq!(
            project_rows(&json!({"error":"занято"}), "docs").unwrap_err(),
            "занято"
        );
        assert_eq!(
            project_rows(&json!({"docs":[{"id":"d"}]}), "docs").unwrap()[0]["id"],
            "d"
        );
    }

    #[test]
    fn override_is_a_loopback_port_for_snapshots_only() {
        assert_eq!(endpoint(false, None), Some(DEFAULT_URL));
        assert_eq!(
            endpoint(true, Some("http://127.0.0.1:1234/")),
            Some("http://127.0.0.1:1234")
        );
        assert!(endpoint(false, Some("http://127.0.0.1:1234")).is_none());
        for address in [
            "http://127.0.0.1:0",
            "http://127.0.0.1:65536",
            "http://127.0.0.1:1234/api",
            "http://localhost:1234",
            "http://127.0.0.1:7777@invalid.local",
        ] {
            assert!(endpoint(true, Some(address)).is_none());
        }
    }

    fn response(body: &str, control: bool) -> Res<Value> {
        let response = ureq::http::Response::builder()
            .body(ureq::Body::builder().data(body.as_bytes().to_vec()))
            .unwrap();
        answer(response, control)
    }

    #[test]
    fn invalid_daemon_reply_cannot_report_success() {
        assert!(response("not json", false).is_err());
        assert_eq!(
            response(r#"{"ok":false,"error":"модель занята"}"#, true).unwrap_err(),
            "модель занята"
        );
        assert_eq!(response(r#"{"ok":true}"#, true).unwrap()["ok"], true);
        assert_eq!(
            response(r#"{"ok":false,"checks":[]}"#, false).unwrap()["ok"],
            false
        );
    }
}
