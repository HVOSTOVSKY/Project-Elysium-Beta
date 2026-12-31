//! The daemon owns the model deadline. Only short requests run on this worker.
use serde_json::{Value, json};
use std::time::Duration;

const POLL: Duration = Duration::from_secs(2);
const MAX_FAILURES: usize = 5;

pub(super) fn run(
    mut request: Value,
    mut post: impl FnMut(Value) -> Result<Value, String>,
    mut wait: impl FnMut(Duration),
) -> Result<Value, String> {
    // Choose the ticket first. Even if the start reply is lost we can recover
    // the result without sending the idea or starting the model twice.
    let mut bytes = [0; 16];
    getrandom::fill(&mut bytes).map_err(|_| "Не удалось создать номер задачи")?;
    let ticket = format!("{:032x}", u128::from_be_bytes(bytes));
    request["action"] = json!("assist_start");
    request["job"] = json!(ticket);
    let start_error = match post(request) {
        Ok(ack) if ack["job"] == ticket => None,
        Ok(ack) => return Err(message(&ack, "Не удалось запустить подготовку промпта")),
        Err(error) => Some(error),
    };
    let mut failures = 0;
    loop {
        wait(POLL);
        let reply = match post(json!({"action":"assist_status", "job":ticket})) {
            Ok(response) => response,
            Err(error) => {
                failures += 1;
                if failures >= MAX_FAILURES {
                    return Err(error);
                }
                continue;
            }
        };
        failures = 0;
        match reply["state"].as_str() {
            Some("running") => continue,
            Some("done")
                if reply["prompt"]
                    .as_str()
                    .is_some_and(|s| !s.trim().is_empty())
                    && reply["negative"].is_string() =>
            {
                return Ok(reply);
            }
            Some("missing") => {
                return Err(start_error.unwrap_or_else(|| {
                    "Задача больше недоступна. Черновик сохранён в окне, попробуй ещё раз.".into()
                }));
            }
            _ => return Err(message(&reply, "Не удалось получить готовый промпт")),
        }
    }
}

fn message(reply: &Value, fallback: &str) -> String {
    reply["error"]
        .as_str()
        .or_else(|| reply["message"].as_str())
        .filter(|s| !s.trim().is_empty())
        .unwrap_or(fallback)
        .to_string()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn slow_model_and_lost_replies_use_one_ticket() {
        let request = json!({"model":"M", "loras":"ink:0.6", "ask":"Вечер", "prompt":"sea"});
        let mut ticket = Value::Null;
        let mut elapsed = Duration::ZERO;
        let mut polls = 0;
        let output = run(
            request.clone(),
            |mut body| {
                if ticket.is_null() {
                    assert_eq!(body["action"], "assist_start");
                    ticket = body["job"].clone();
                    let id = ticket.as_str().unwrap();
                    assert!(
                        id.len() == 32
                            && id
                                .bytes()
                                .all(|b| b.is_ascii_hexdigit() && !b.is_ascii_uppercase())
                    );
                    body.as_object_mut().unwrap().remove("action");
                    body.as_object_mut().unwrap().remove("job");
                    assert_eq!(body, request);
                    return Err("ack lost".into());
                }
                assert_eq!(body, json!({"action":"assist_status","job":ticket}));
                polls += 1;
                match polls {
                    12..=15 | 800..=802 => Err("temporary disconnect".into()),
                    905 => Ok(json!({"state":"done","prompt":"sunset","negative":""})),
                    _ => Ok(json!({"state":"running"})),
                }
            },
            |duration| elapsed += duration,
        )
        .unwrap();
        assert!(elapsed > Duration::from_secs(1800));
        assert_eq!(output["prompt"], "sunset");
    }

    #[test]
    fn failure_restart_and_invalid_results_do_not_apply() {
        for status in [
            json!({"state":"failed","message":"Модель занята"}),
            json!({"state":"missing"}),
            json!({"state":"done","prompt":"","negative":"sky"}),
            json!({"state":"done","prompt":"sky"}),
            json!({"error":"Ошибка"}),
        ] {
            let result = run(
                json!({}),
                |body| {
                    if body["action"] == "assist_start" {
                        Ok(json!({"job":body["job"]}))
                    } else {
                        Ok(status.clone())
                    }
                },
                |_| {},
            );
            let error = result.unwrap_err();
            if status["state"] == "failed" {
                assert_eq!(error, "Модель занята");
            }
        }
    }

    #[test]
    fn rejects_wrong_ack_and_bounds_transport_failure() {
        for ack in [json!({"job":"other"}), json!({"error":"Занято"})] {
            assert!(
                run(
                    json!({}),
                    |_| Ok(ack.clone()),
                    |_| panic!("unexpected poll")
                )
                .is_err()
            );
        }
        let mut calls = 0;
        assert!(
            run(
                json!({}),
                |_| {
                    calls += 1;
                    Err("offline".into())
                },
                |_| {}
            )
            .is_err()
        );
        assert_eq!(calls, MAX_FAILURES + 1);
    }
}
