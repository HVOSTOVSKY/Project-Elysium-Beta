use crate::{
    AppWindow, VClip, VStudio,
    daemon::Client,
    imagine::{Pixels, load},
    model, s,
};
use serde_json::{Value, json};
use slint::ComponentHandle;
use std::{collections::HashMap, path::PathBuf, time::Duration};

use crate::latest::Latest;
#[path = "video_player.rs"]
mod player;
use player::Control;
use std::{
    cell::RefCell,
    sync::mpsc::{Sender, channel},
};
thread_local! {
    static PLAYER: RefCell<Option<Sender<Control>>> = const { RefCell::new(None) };
}
fn send(cmd: Control) -> bool {
    PLAYER.with(|x| x.borrow().as_ref().is_some_and(|tx| tx.send(cmd).is_ok()))
}
pub(crate) fn leave(a: &AppWindow) {
    if a.global::<VStudio>().get_loaded() {
        stop(a);
        a.global::<VStudio>().set_status(s("Просмотр остановлен"));
    }
}

fn stop(a: &AppWindow) {
    let v = a.global::<VStudio>();
    send(Control::Stop);
    PLAYER.with(|x| x.borrow_mut().take());
    v.set_session(v.get_session().wrapping_add(1));
    v.set_playing(false);
    v.set_loaded(false);
}
fn start(a: &AppWindow, file: String) {
    stop(a);
    let v = a.global::<VStudio>();
    let id = v.get_session();
    let format = v.get_format();
    let start = v.get_playhead();
    let (tx, rx) = channel();
    PLAYER.with(|x| *x.borrow_mut() = Some(tx));
    v.set_playing(true);
    v.set_loaded(true);
    v.set_status(s("Воспроизведение"));
    let weak = a.as_weak();
    let frames = Latest::new();
    std::thread::spawn(move || {
        let result = player::play(&file, start as f64, format, rx, |time, w, h, pixels| {
            let mut buf = slint::SharedPixelBuffer::<slint::Rgba8Pixel>::clone_from_slice(
                pixels, w as u32, h as u32,
            );
            for px in buf.make_mut_slice() {
                px.a = 255;
            }
            let Some(pending) = frames.push((time, buf)) else {
                return true;
            };
            weak.upgrade_in_event_loop(move |a| {
                let Some((time, buf)) = pending.take() else {
                    return;
                };
                let v = a.global::<VStudio>();
                if v.get_session() != id {
                    return;
                }
                if a.get_page() != 11 {
                    stop(&a);
                    return;
                }
                v.set_frame(slint::Image::from_rgba8(buf));
                v.set_seeking(true);
                v.set_playhead(time as f32);
            })
            .is_ok()
        });
        let _ = weak.upgrade_in_event_loop(move |a| {
            let v = a.global::<VStudio>();
            if v.get_session() == id {
                stop(&a);
                v.set_status(s(result.err().unwrap_or_else(|| "Конец просмотра".into())));
            }
        });
    });
}

pub fn wire(app: &AppWindow, client: Client) {
    let weak = app.as_weak();
    app.global::<VStudio>().on_act(move |op,i|{
        let Some(a)=weak.upgrade() else{return};
        let v=a.global::<VStudio>();
        if v.get_waiting() || (v.get_busy() && !matches!(op.as_str(),"cancel"|"state")) {return}
        if op=="preview" && v.get_loaded() && send(Control::Pause){
            v.set_playing(!v.get_playing());
            v.set_status(s(if v.get_playing(){"Воспроизведение"}else{"Пауза"}));
            return
        }
        if op=="seek" && i<0 && v.get_loaded() && send(Control::Seek(v.get_target() as f64)){
            v.set_playhead(v.get_target());
            return
        }
        if op=="preview" {
            if v.get_playhead()>=v.get_scale()-0.05{v.set_playhead(0.);}
            v.set_from(v.get_playhead());
        } else if !matches!(op.as_str(),"state"|"folder") { stop(&a); }
        let mut body=json!({"action":op.as_str(),"index":i});
        match op.as_str(){
            "soundtrack" => return choose(&a, client.clone(), op.as_str(), body),
            "story-plan"|"story-auto"=>body=json!({"action":op.as_str(),"brief":v.get_brief().as_str(),"shot_seconds":v.get_shot_seconds().as_str(),"seconds":v.get_seconds().as_str(),"music":v.get_music(),"track":if v.get_music(){v.get_track()}else{Default::default()}.as_str(),"portrait":v.get_portrait(),"large":v.get_quality()==1,"hd":v.get_quality()==2}),
            "story-edit"|"story-retake"=>body=json!({"action":op.as_str(),"index":v.get_shot(),"prompt":v.get_script().as_str(),"link":v.get_linked(),"hd":v.get_quality()==2,"large":v.get_quality()==1}),
            "story-resume"=>body=json!({"action":"story-resume","hd":v.get_quality()==2,"large":v.get_quality()==1}),
            "seek"|"move"=>body=json!({"action":op.as_str(),"index":i,"time":v.get_target()}),
            "cut-head"=>body["time"]=json!(v.get_playhead()),
            "drop-audio"=>body=json!({"action":"move","index":i,"time":v.get_target(),"lane":v.get_destination()}),
            "drop-layer"=>body=json!({"action":"layer","index":i,"layer":v.get_destination(),"time":v.get_target()}),
            "layer"=>body["layer"]=json!(v.get_destination()),
            "open"=>{
                use slint::Model;
                let Some(key)=v.get_keys().row_data(i as usize) else{return};
                body["id"]=json!(key.as_str());
            }
            "folder"=>{crate::profile::open_folder(&a,crate::profile::root().join("video/exports"));return}
            "import"|"music"|"images"|"voices" => return choose(&a, client.clone(), op.as_str(), body),
            "generate"|"image"|"pair"=>{
                body=json!({"action":"generate","prompt":v.get_prompt().as_str(),"portrait":v.get_portrait(),"seconds":v.get_scene_seconds().as_str(),"large":v.get_quality()==1,"hd":v.get_quality()==2,"seed":v.get_seed().as_str()});
                if op!="generate" { return choose(&a, client.clone(), op.as_str(), body); }
            }
            "rename"=>body["title"]=json!(v.get_title().as_str()),
            "split"|"frame"=>body["at"]=json!(v.get_cut().as_str()),
            "edit"=>body=json!({"action":"edit","index":i,"start":v.get_start().as_str(),"duration":v.get_duration().as_str(),
                "gain":v.get_gain().as_str(),"offset":v.get_offset().as_str(),"caption":v.get_caption().as_str()}),
            _=>{}
        }
        if op=="enhance" || (v.get_enhance_film() && matches!(op.as_str(),"story-auto"|"story-resume"|"export")){
            body["upscaler"]=json!(v.get_upscaler());
        }
        request(&a,client.clone(),body);
    });
}

enum Choice {
    Track(PathBuf),
    Request(Value),
}

fn pick(op: &str, mut body: Value) -> Option<Choice> {
    let dir = match op {
        "music" | "soundtrack" => "music/generations",
        "images" | "image" | "pair" => "imagegen/out",
        "voices" => "media/voice-studio",
        _ => "video",
    };
    let dialog = || rfd::FileDialog::new().set_directory(crate::profile::root().join(dir));
    match op {
        "soundtrack" => {
            return dialog()
                .add_filter("Саундтрек", &["wav", "flac", "mp3", "ogg", "m4a", "opus"])
                .pick_file()
                .map(Choice::Track);
        }
        "image" | "pair" => {
            let image = |title: &str| {
                dialog()
                    .set_title(title)
                    .add_filter("Картинка", &["jpg", "jpeg", "png", "webp"])
                    .pick_file()
            };
            body["image"] = json!(image("Первый кадр")?);
            if op == "pair" {
                body["end"] = json!(image("Последний кадр")?);
            }
        }
        _ => {
            let paths = dialog()
                .add_filter(
                    "Медиа",
                    &[
                        "mp4", "mkv", "mov", "webm", "avi", "m4v", "wav", "flac", "mp3", "ogg",
                        "m4a", "opus", "jpg", "jpeg", "png", "webp",
                    ],
                )
                .pick_files()?;
            body = json!({"action":"import", "paths":paths});
        }
    }
    Some(Choice::Request(body))
}

fn choose(a: &AppWindow, client: Client, op: &str, body: Value) {
    let v = a.global::<VStudio>();
    v.set_waiting(true);
    let weak = a.as_weak();
    let op = op.to_owned();
    std::thread::spawn(move || {
        let result = pick(&op, body);
        let _ = weak.upgrade_in_event_loop(move |a| {
            let v = a.global::<VStudio>();
            v.set_waiting(false);
            if a.get_page() != 11 {
                return;
            }
            match result {
                Some(Choice::Track(path)) => {
                    v.set_track(s(path.to_string_lossy()));
                    v.set_track_name(s(path.file_name().unwrap_or_default().to_string_lossy()));
                }
                Some(Choice::Request(payload)) => request(&a, client, payload),
                None => v.set_status(s("Выбор отменён")),
            }
        });
    });
}

#[derive(Default)]
struct Pictures {
    monitor: Option<Pixels>,
    clips: HashMap<String, Pixels>,
}

fn pictures(data: &Value, mut decode: impl FnMut(&str, u32, u32) -> Option<Pixels>) -> Pictures {
    let mut out = Pictures::default();
    let monitor = data["frame"].as_str().or_else(|| data["monitor"].as_str());
    out.monitor = monitor
        .filter(|p| !p.is_empty())
        .and_then(|p| decode(p, 720, 450));
    for clip in data["clips"].as_array().into_iter().flatten() {
        for (key, w, h) in [("thumb", 240, 150), ("wave", 960, 54)] {
            if let Some(path) = clip[key].as_str().filter(|p| !p.is_empty())
                && !out.clips.contains_key(path)
                && let Some(px) = decode(path, w, h)
            {
                out.clips.insert(path.to_owned(), px);
            }
        }
    }
    out
}

fn checked_snapshot(data: &Value, frame: bool) -> Result<(), String> {
    if let Some(error) = data["error"].as_str() {
        return Err(error.to_owned());
    }
    if data["ok"] == false {
        return Err("Видеостудия отклонила запрос".into());
    }
    if frame {
        return data["frame"]
            .as_str()
            .map(|_| ())
            .ok_or_else(|| "Кадр не получен".into());
    }
    if data["busy"] == true {
        return Ok(());
    }
    let projects = crate::daemon::project_rows(data, "projects")?;
    if !data["clips"].is_array()
        || !data["title"].is_string()
        || projects.iter().any(|row| !row["title"].is_string())
    {
        return Err("Получены неполные данные монтажа".into());
    }
    Ok(())
}

fn request(a: &AppWindow, client: Client, body: Value) {
    let v = a.global::<VStudio>();
    if v.get_waiting() {
        return;
    }
    v.set_waiting(true);
    if body["action"] == "import" {
        v.set_status(s("Читаю медиафайлы…"));
    }
    let restore = matches!(body["action"].as_str(), Some("open" | "state"));
    let frame = body["action"] == "frame";
    let weak = a.as_weak();
    std::thread::spawn(move || {
        let res = client.post_slow("/api/video", body).and_then(|data| {
            checked_snapshot(&data, frame)?;
            let images = pictures(&data, load);
            Ok((data, images))
        });
        let _ = weak.upgrade_in_event_loop(move |a| {
            let v = a.global::<VStudio>();
            v.set_waiting(false);
            let (data, images) = match res {
                Ok(d) => d,
                Err(e) => {
                    v.set_failed(true);
                    let note = if v.get_busy() {
                        "Работа могла продолжиться. "
                    } else {
                        ""
                    };
                    v.set_status(s(format!("{note}{e}")));
                    return;
                }
            };
            v.set_failed(false);
            if frame {
                if let Some(img) = images.monitor {
                    v.set_frame(slint::Image::from_rgba8(img));
                    v.set_seeking(true);
                    v.set_status(s("Кадр в точке разреза"));
                } else {
                    v.set_status(s("Кадр недоступен"));
                }
                return;
            }
            let busy = data["busy"].as_bool().unwrap_or(false);
            let default = if busy {
                "Видеостудия обрабатывает задание…"
            } else {
                "Готово к монтажу"
            };
            v.set_status(s(data["status"]
                .as_str()
                .filter(|v| !v.trim().is_empty())
                .unwrap_or(default)));
            v.set_busy(busy);
            if busy {
                let weak = a.as_weak();
                slint::Timer::single_shot(Duration::from_millis(1200), move || {
                    if let Some(a) = weak.upgrade()
                        && a.global::<VStudio>().get_busy()
                    {
                        request(&a, client, json!({"action":"state"}));
                    }
                });
                return;
            }
            let play = data["play"].as_str();
            let selected = data["selected"].as_i64().unwrap_or(-1) as i32;
            v.set_seeking(false);
            v.set_projects(model(
                data["projects"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .filter_map(|x| x["title"].as_str().map(s))
                    .collect(),
            ));
            v.set_keys(model(
                data["projects"]
                    .as_array()
                    .into_iter()
                    .flatten()
                    .filter_map(|x| x["id"].as_str().map(s))
                    .collect(),
            ));
            v.set_selected(-1);
            let shots = data["story"]["shots"]
                .as_array()
                .map(Vec::as_slice)
                .unwrap_or_default();
            let idx = (v.get_shot().max(0) as usize).min(shots.len().saturating_sub(1));
            if restore && !shots.is_empty() && play.is_none() {
                let story = &data["story"];
                v.set_brief(s(story["brief"].as_str().unwrap_or_default()));
                v.set_brief_stamp(v.get_brief_stamp().wrapping_add(1));
                if story["hd"].is_boolean() {
                    v.set_quality(if story["hd"] == true {
                        2
                    } else if story["large"] == true {
                        1
                    } else {
                        0
                    });
                }
                v.set_portrait(story["portrait"] == true);
                let track = story["track"]["path"].as_str().unwrap_or_default();
                v.set_music(!track.is_empty());
                v.set_track(s(track));
                v.set_track_name(s(story["track"]["name"].as_str().unwrap_or_default()));
                let frames: u64 = shots.iter().filter_map(|x| x["frames"].as_u64()).sum();
                v.set_shot_seconds(s(story["shot_seconds"].as_str().unwrap_or("Авто")));
                v.set_seconds(s(format!("{:.3}", frames as f64 / 24.)));
            }
            v.set_shot(idx as i32);
            v.set_summary(s(data["summary"].as_str().unwrap_or_default()));
            v.set_shots(model(
                shots
                    .iter()
                    .enumerate()
                    .map(|(j, x)| {
                        s(format!(
                            "{:02}   {}  ·  {:.2} с   {}",
                            j + 1,
                            if x["path"].is_string() { "✓" } else { "○" },
                            x["frames"].as_f64().unwrap_or_default() / 24.,
                            x["title"].as_str().unwrap_or_default()
                        ))
                    })
                    .collect(),
            ));
            v.set_scripts(model(
                shots
                    .iter()
                    .map(|x| s(x["prompt"].as_str().unwrap_or_default()))
                    .collect(),
            ));
            v.set_links(model(shots.iter().map(|x| x["link"] == true).collect()));
            v.set_script(s(shots
                .get(idx)
                .and_then(|x| x["prompt"].as_str())
                .unwrap_or_default()));
            v.set_linked(shots.get(idx).is_some_and(|x| x["link"] == true));
            v.set_stamp(v.get_stamp().wrapping_add(1));
            v.set_scale(data["scale"].as_f64().unwrap_or(1.) as f32);
            v.set_playhead(data["head"].as_f64().unwrap_or_default() as f32);
            if let Some(img) = images.monitor {
                v.set_frame(slint::Image::from_rgba8(img));
                v.set_seeking(true);
            } else if data["monitor"].is_string() {
                v.set_frame(Default::default());
            }
            let clips: HashMap<_, _> = images
                .clips
                .into_iter()
                .map(|(k, px)| (k, slint::Image::from_rgba8(px)))
                .collect();
            let picture = |key: &Value| {
                key.as_str()
                    .and_then(|p| clips.get(p))
                    .cloned()
                    .unwrap_or_default()
            };
            v.set_title(s(data["title"].as_str().unwrap_or_default()));
            v.set_format(data["format"].as_i64().unwrap_or(0) as i32);
            v.set_fade(data["fade"].as_bool().unwrap_or(false));
            let total = data["total"].as_f64().unwrap_or(0.);
            v.set_total(s(format!("{total:.2} с")));
            let mut rows = vec![];
            for (i, c) in data["clips"].as_array().into_iter().flatten().enumerate() {
                let dur = c["duration"].as_f64().unwrap_or_default();
                let audio = c["kind"] == "audio";
                rows.push(VClip {
                    name: s(c["name"].as_str().unwrap_or_default()),
                    info: s(format!("{dur:.2} с")),
                    thumb: picture(&c["thumb"]),
                    wave: picture(&c["wave"]),
                    video: c["kind"] == "video",
                    linked: !audio && c["sound"] == true,
                    audio,
                    pos: c["pos"].as_f64().unwrap_or_default() as f32,
                    span: c["span"].as_f64().unwrap_or_default() as f32,
                    lane: c["lane"].as_i64().unwrap_or(0) as i32,
                });
                if selected == i as i32 {
                    v.set_start(s(c["start"].to_string()));
                    v.set_duration(s(c["duration"].to_string()));
                    v.set_offset(s(c["offset"].to_string()));
                    v.set_gain(s(c["gain"].to_string()));
                    v.set_caption(s(c["caption"].as_str().unwrap_or_default()));
                    let at = data["cut"].as_f64().unwrap_or(dur / 2.);
                    v.set_cut(s(format!("{at:.3}")));
                }
            }
            let count = rows.iter().map(|c| c.lane + 1).max().unwrap_or(0).max(6);
            v.set_audio_count(count);
            v.set_muted(model(
                (0..count)
                    .map(|i| {
                        data["muted"]
                            .as_array()
                            .is_some_and(|xs| xs.contains(&json!(i)))
                    })
                    .collect(),
            ));
            if data["monitor"] == "" {
                v.set_seeking(true);
            }
            if restore && play.is_none() && data["head"].is_null() {
                v.set_playhead(0.);
            }

            v.set_clips(model(rows));
            v.set_selected(selected);
            if let Some(file) = play {
                v.set_playhead(v.get_from());
                if a.get_page() == 11 {
                    start(&a, file.to_owned());
                }
            }
        });
    });
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn incomplete_snapshots_cannot_clear_the_timeline_or_mismatch_keys() {
        let mut project = json!({"title":"Ночь","clips":[],"projects":[{"id":"p","title":"Ночь"}]});
        assert!(checked_snapshot(&project, false).is_ok());
        assert!(checked_snapshot(&json!({"busy":true}), false).is_ok());
        assert!(checked_snapshot(&json!({"frame":"ok.png"}), true).is_ok());
        assert!(checked_snapshot(&json!({"frame":"ok.png"}), false).is_err());
        assert!(checked_snapshot(&json!({}), false).is_err());
        project["projects"] = json!([{"id":"first"},{"title":"other"}]);
        assert!(checked_snapshot(&project, false).is_err());
        project["projects"] = json!([{"id":"first"}]);
        assert!(checked_snapshot(&project, false).is_err());
        assert_eq!(
            checked_snapshot(&json!({"error":"тайм-аут"}), false).unwrap_err(),
            "тайм-аут"
        );
    }

    #[test]
    fn timeline_decodes_repeated_images_only_once_and_keeps_full_monitor_size() {
        let data = json!({"monitor":"a.jpg", "clips":[
            {"thumb":"a.jpg","wave":"b.png"},
            {"thumb":"a.jpg","wave":"b.png"},
            {"thumb":"","wave":null}
        ]});
        let mut calls = Vec::new();
        let got = pictures(&data, |key, w, h| {
            calls.push((key.to_owned(), w, h));
            Some(Pixels::new(1, 1))
        });
        assert!(got.monitor.is_some());
        assert_eq!(got.clips.len(), 2);
        assert_eq!(
            calls,
            vec![
                ("a.jpg".into(), 720, 450),
                ("a.jpg".into(), 240, 150),
                ("b.png".into(), 960, 54)
            ]
        );
    }
}
