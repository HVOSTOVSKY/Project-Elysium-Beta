//! Bind clinic actions to the sheet that offered them.
use serde_json::{Value, json};

pub fn request(st: &Value, offer: &Value, wait: bool) -> Value {
    let mut body = json!({
        "party":st["party"], "hero":st["hero"]["name"], "revision":st["revision"],
        "quote":offer["quote"], "action":if wait { "clinic_wait" } else { "clinic" }
    });
    if !wait {
        body["what"] = offer["key"].clone();
    }
    body
}

pub fn current(st: &Value, body: &Value, party: &str, revision: i64) -> bool {
    if body["party"] != party || body["revision"] != revision
        || body["quote"].as_str().is_none_or(str::is_empty)
    {
        return false;
    }
    let card = &st["clinic"];
    if body["action"] == "clinic_wait" {
        return request(st, &card["wait"], true) == *body;
    }
    ["actions", "hosp"].iter().any(|name| {
        card[*name].as_array().into_iter().flatten().any(|o| request(st, o, false) == *body)
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture() -> Value {
        json!({"party":"bay","revision":4,"hero":{"name":"Jo"},"clinic":{
            "actions":[], "hosp":[{"key":"admit 1","quote":"bill","debt":30,"label":"Day · 100"}]}})
    }

    #[test]
    fn treatment_is_bound_to_one_sheet_and_one_price() {
        let st = fixture();
        let body = request(&st, &st["clinic"]["hosp"][0], false);
        assert_eq!(body["hero"], "Jo");
        assert_eq!(body["what"], "admit 1");
        assert!(current(&st, &body, "bay", 4));
        assert!(!current(&st, &body, "bay", 5));
        assert!(!current(&st, &body, "elsewhere", 4));
        let mut changed = st.clone();
        changed["hero"]["name"] = json!("Kai");
        assert!(!current(&changed, &body, "bay", 4));
        changed = st.clone();
        changed["clinic"]["hosp"][0]["quote"] = json!("other");
        assert!(!current(&changed, &body, "bay", 4));
    }

    #[test]
    fn discharge_request_carries_no_client_duration() {
        let mut st = fixture();
        st["clinic"]["wait"] = json!({"minutes":1,"quote":"last"});
        let body = request(&st, &st["clinic"]["wait"], true);
        assert_eq!(body["action"], "clinic_wait");
        assert!(body.get("minutes").is_none());
        assert!(current(&st, &body, "bay", 4));
        st["clinic"]["wait"] = Value::Null;
        assert!(!current(&st, &body, "bay", 4));
    }
}
