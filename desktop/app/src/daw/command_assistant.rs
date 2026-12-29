
use std::collections::HashSet;
use std::sync::Arc;

use serde::Deserialize;
use serde_json::{Value, json};

use super::assistant::{self, Ask, Proposal, Target};
use super::{
    engine, mastering,
    model::{self, Mode},
    project,
    timeline::Span,
    voice,
};

#[derive(Clone)]
pub(super) struct Scope {
    pub channel: usize,
    pub pattern: i64,
    pub notes: Vec<usize>,
    pub insert: usize,
    pub song_mode: bool,
    pub song_cursor: f64,
    pub roll_cursor: f64,
    pub range: Option<Span>,
}

impl Scope {
    fn position(&self) -> (Mode, f64) {
        if self.song_mode {
            (Mode::Song, self.song_cursor)
        } else {
            (Mode::Pattern(self.pattern), self.roll_cursor)
        }
    }

    fn context(&self, piece: &Value) -> Value {
        let pat = model::pattern(piece, self.pattern);
        let mut counts = std::collections::HashMap::new();
        for note in pat
            .and_then(|p| p["notes"].as_array())
            .into_iter()
            .flatten()
        {
            if note["mute"].as_bool() != Some(true)
                && let Some(id) = note["track"].as_u64()
            {
                *counts.entry(id).or_insert(0usize) += 1;
            }
        }
        let rows = |value: &Value, selected: usize, offset: usize, limit: usize| {
            let len = value.as_array().map_or(0, Vec::len);
            let tail = selected
                .checked_sub(offset)
                .filter(|id| (limit..len).contains(id));
            (0..len.min(limit - usize::from(tail.is_some())))
                .chain(tail)
                .collect::<Vec<_>>()
        };
        let tracks = &piece["tracks"];
        let tracks: Vec<_> = rows(tracks, self.channel, 0, 42)
            .into_iter()
            .map(|id| {
                let track = &tracks[id];
                let device = track["ely"]["id"].as_str().unwrap_or("");
                let native = voice::NATIVE
                    .iter()
                    .find_map(|(key, label)| (*key == device).then_some(*label));
                json!({"id":id,"name":label(&track["name"]),"instrument":native.map(str::to_owned)
                .unwrap_or_else(|| label(&track["instrument"])),
                "native":native.is_some(),"insert":track["insert"].as_u64().unwrap_or(0),
                "volume_pct":(track["volume"].as_f64().unwrap_or(0.8) * 100.0).round(),
                "pan":(track["pan"].as_f64().unwrap_or(0.0) * 100.0).round(),
                "mute":track["mute"].as_bool().unwrap_or(false),
                "notes_in_pattern":counts.get(&(id as u64)).copied().unwrap_or(0)})
            })
            .collect();
        let inserts = &piece["mixer"]["inserts"];
        let inserts: Vec<_> = rows(inserts, self.insert, 1, 30)
            .into_iter()
            .map(|id| json!({"id":id + 1,"name":label(&inserts[id]["name"])}))
            .collect();
        json!({"title":label(&piece["title"]),"bpm":piece["tempo"],"meter":piece["meter"],"key":piece["key"],
            "mode":if self.song_mode { "SONG" } else { "PAT" },
            "pattern":pat.map(|p| label(&p["name"])),"selected_track":self.channel,"selected_insert":self.insert,
            "selected_notes":self.notes.len(),"roll_cursor":self.roll_cursor,"playlist_cursor":self.song_cursor,
            "playlist_selection":self.range.map(|r| [r.start, r.end]),"tracks":tracks,"inserts":inserts})
    }
}

fn label(value: &Value) -> String {
    model::txt(value).chars().take(48).collect()
}

#[derive(Clone, Copy, Deserialize)]
#[serde(rename_all = "snake_case")]
enum Action {
    Sound,
    MidiRevise,
    MidiCompose,
    Arrange,
    Vocal,
    Master,
    Mix,
    Inspect,
    Route,
    Find,
    Analyze,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Decision {
    action: Action,
    target: i32,
    changes: Vec<MixChange>,
    #[serde(default)]
    routes: Vec<super::coproducer::Route>,
    #[serde(default)]
    query: Option<super::coproducer::Query>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct MixChange {
    track: usize,
    gain_db: Option<i32>,
    volume_pct: Option<i32>,
    pan: Option<i32>,
    mute: Option<bool>,
}

fn chosen(target: i32, default: usize) -> Result<usize, String> {
    if target == -1 {
        Ok(default)
    } else {
        usize::try_from(target).map_err(|_| "Элиза указала неверный объект проекта.".into())
    }
}

pub(super) fn run(
    piece: &Value,
    scope: &Scope,
    prompt: &str,
    ask: &Ask<'_>,
) -> Result<Proposal, String> {
    let answer = ask("command", scope.context(piece))?;
    let decision: Decision = serde_json::from_value(answer["command"].clone())
        .map_err(|_| "Элиза вернула неверную команду студии.")?;
    let summary = model::txt(&answer["summary"]);
    if !matches!(decision.action, Action::Mix) && !decision.changes.is_empty() {
        return Err("Правки баланса относятся к другой команде.".into());
    }
    let target = match decision.action {
        Action::Sound => Target::Sound(chosen(decision.target, scope.channel)?),
        Action::MidiRevise | Action::MidiCompose => {
            let channel = chosen(decision.target, scope.channel)?;
            Target::Midi {
                pattern: scope.pattern,
                channel,
                selected: if channel == scope.channel {
                    scope.notes.clone()
                } else {
                    Vec::new()
                },
                cursor: scope.roll_cursor,
            }
        }
        Action::Arrange => Target::Arrange {
            span: scope
                .range
                .ok_or("Выдели исходный диапазон в плейлисте и поставь курсор в место вставки.")?,
            at: scope.song_cursor,
        },
        Action::Vocal => {
            let insert = chosen(decision.target, scope.insert)?;
            if insert == 0 || project::insert(piece, insert).is_null() {
                return Err("Выбери вокальную вставку или укажи её название в запросе.".into());
            }
            Target::Vocal {
                insert,
                at: scope.song_cursor,
            }
        }
        Action::Master => {
            let (mode, at) = scope.position();
            Target::Master { mode, at }
        }
        Action::Mix => return mix(piece, scope, &decision.changes),
        Action::Route => return super::coproducer::route(piece, &decision.routes),
        Action::Find => return super::coproducer::find(piece, &decision.query.unwrap_or_default()),
        Action::Analyze => {
            let insert = chosen(decision.target, scope.insert)?;
            return super::coproducer::analyze(piece, insert, scope.song_cursor);
        }
        Action::Inspect => {
            if summary.trim().is_empty() {
                return Err("Элиза не вернула ответ по проекту.".into());
            }
            return Ok(Proposal {
                piece: piece.clone(),
                notes: None,
                a: None,
                b: None,
                text: summary,
                details: String::new(),
                warning: String::new(),
                picture: None,
            });
        }
    };
    let profile = usize::from(!matches!(decision.action, Action::MidiRevise));
    assistant::propose(piece, target, profile, prompt, ask)
}

fn mix(piece: &Value, scope: &Scope, edits: &[MixChange]) -> Result<Proposal, String> {
    if !(1..=8).contains(&edits.len()) {
        return Err("Команда должна менять от одного до восьми каналов.".into());
    }
    let mut after = piece.clone();
    let mut seen = HashSet::new();
    let mut details = Vec::new();
    for edit in edits {
        if !seen.insert(edit.track) {
            return Err("Элиза повторила канал в команде.".into());
        }
        let t = after["tracks"]
            .get_mut(edit.track)
            .ok_or("Элиза указала неизвестный канал.")?;
        let mut changes = Vec::new();
        let volume = t["volume"].as_f64().unwrap_or(0.8);
        let new_volume = match (edit.gain_db, edit.volume_pct) {
            (Some(db @ -240..=120), None) => {
                Some((volume * 10f64.powf(f64::from(db) / 200.0)).clamp(0.0, 1.0))
            }
            (None, Some(percent @ 0..=100)) => Some(f64::from(percent) / 100.0),
            (None, None) => None,
            _ => return Err("Элиза указала неверную громкость.".into()),
        };
        if let Some(next) = new_volume.filter(|next| (next - volume).abs() > 1e-6) {
            t["volume"] = json!(next);
            changes.push(format!(
                "громкость {:.0}% → {:.0}%",
                volume * 100.0,
                next * 100.0
            ));
        }
        if let Some(pan) = edit.pan {
            if !(-100..=100).contains(&pan) {
                return Err("Панорама вне диапазона.".into());
            }
            let old = t["pan"].as_f64().unwrap_or(0.0);
            let next = f64::from(pan) / 100.0;
            if (next - old).abs() > 1e-6 {
                t["pan"] = json!(next);
                changes.push(format!("панорама {:+.0} → {pan:+}", old * 100.0));
            }
        }
        if let Some(mute) = edit
            .mute
            .filter(|flag| *flag != t["mute"].as_bool().unwrap_or(false))
        {
            t["mute"] = json!(mute);
            changes.push(if mute {
                "выключен".into()
            } else {
                "включён".into()
            });
        }
        if !changes.is_empty() {
            let name = label(&t["name"]);
            details.push(format!(
                "{}  ·  {}",
                if name.is_empty() {
                    format!("Канал {}", edit.track + 1)
                } else {
                    name
                },
                changes.join(", ")
            ));
        }
    }
    if details.is_empty() {
        return Err("Настройки каналов уже совпадают с запросом.".into());
    }
    let (mode, at) = scope.position();
    let render = |project| {
        engine::audition_render(
            model::build(project, &mode, &[], &[]),
            at,
            mastering::SECONDS,
        )
    };
    let (a, b, warning) = match (render(piece), render(&after)) {
        (Ok(a), Ok(b)) if a.peak.max(b.peak) > 1e-5 => {
            (Some(Arc::new(a)), Some(Arc::new(b)), String::new())
        }
        (Ok(_), Ok(_)) => (
            None,
            None,
            "В отрывке у курсора нет звучащего материала для A/B.".into(),
        ),
        (Err(e), _) | (_, Err(e)) => (None, None, format!("Прослушивание недоступно. {e}")),
    };
    Ok(Proposal {
        piece: after,
        notes: None,
        a,
        b,
        text: "Баланс каналов".into(),
        details: details.join("\n"),
        warning,
        picture: None,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn state() -> (Value, Scope) {
        let piece = json!({"id":"команда","title":"Песня","key":"Cm","tempo":120,"meter":[4,4],
            "tracks":[
                {"name":"Лид","instrument":"элизиум","ely":{"id":"pixel","params":{}}},
                {"name":"Бас","volume":0.8,"instrument":"элизиум","ely":{"id":"razlom","params":{}}}],
            "patterns":[{"id":2,"name":"Куплет","beats":4,"notes":[
                {"track":0,"pitch":64,"start":0,"dur":2,"vel":106},
                {"track":1,"pitch":36,"start":0,"dur":2,"vel":110}
            ]}],"clips":[{"pattern":2,"start":0,"lane":0}]});
        let scope = Scope {
            channel: 0,
            pattern: 2,
            notes: vec![0],
            insert: 0,
            song_mode: false,
            song_cursor: 0.0,
            roll_cursor: 0.0,
            range: None,
        };
        (piece, scope)
    }

    #[test]
    fn named_channel_mix_makes_audible_preview_without_editing_input() {
        let (piece, scope) = state();
        let got = run(&piece, &scope, "Убавь бас на 3 дБ и поставь его левее", &|mode, cmd| {
            assert_eq!(mode, "command");
            assert_eq!(cmd["tracks"][1]["name"], "Бас");
            assert_eq!(cmd["tracks"][1]["notes_in_pattern"], 1);
            assert_eq!(cmd["key"], "Cm");
            Ok(json!({"command":{"action":"mix","target":-1,"changes":[{"track":1,"gain_db":-30,"pan":-25}]}}))
        }).unwrap();
        assert_eq!(got.piece["tracks"][0], piece["tracks"][0]);
        assert_eq!(got.piece["tracks"][1]["pan"], -0.25);
        assert!(
            (got.piece["tracks"][1]["volume"].as_f64().unwrap() - 0.8 * 10f64.powf(-0.15)).abs()
                < 1e-9
        );
        assert_eq!(piece["tracks"][1]["volume"], 0.8);
        assert_ne!(got.a.unwrap().l, got.b.unwrap().l);
    }

    #[test]
    fn routed_midi_on_named_channel_keeps_current_channels_selection_untouched() {
        let (piece, scope) = state();
        let got = run(&piece, &scope, "Поменяй бас", &|mode, ctx| {
            if mode == "command" {
                return Ok(json!({"command":{"action":"midi_revise","target":1,"changes":[]}}));
            }
            assert_eq!(mode, "midi");
            assert_eq!(ctx["instrument"], "Бас");
            assert_eq!(ctx["notes"][0]["pitch"], 36);
            Ok(json!({"summary":"Новая нота", "notes":[{"pitch":38,"start":0,"dur":1,"vel":106}]}))
        })
        .unwrap();
        assert_eq!(got.notes, Some((2, 1, vec![1])));
        assert_eq!(
            got.piece["patterns"][0]["notes"][0],
            piece["patterns"][0]["notes"][0]
        );
        assert_eq!(got.piece["patterns"][0]["notes"][1]["pitch"], 38);
    }

    #[test]
    fn invalid_command_aborts_and_inspection_does_not_change_piece() {
        let (piece, scope) = state();
        assert!(
            run(
                &piece,
                &scope,
                "поменяй два канала",
                &|_, _| Ok(json!({"command":{
            "action":"mix","target":-1,"changes":[{"track":0,"pan":30},{"track":42,"mute":true}]}}))
            )
            .is_err()
        );
        let got = run(&piece, &scope, "Что открыто?", &|_, _| {
            Ok(json!({"summary":"Куплет в Cm", "command":{"action":"inspect","target":-1,"changes":[]}}))
        }).unwrap();
        assert_eq!(got.piece, piece);
        assert_eq!(got.text, "Куплет в Cm");
        assert!(got.a.is_none() && got.b.is_none());
    }
}
