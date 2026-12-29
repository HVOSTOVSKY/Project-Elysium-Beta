
use std::io::Write;
use std::process::{Command, Stdio};
use std::sync::Mutex;
use std::time::{Duration, Instant};

use serde_json::json;
use slint::ComponentHandle;

use crate::avatar::viseme;
use crate::daemon::{Client, enc};
use crate::{AppWindow, player};

const RATE: u32 = 24_000;

static SPEECH: player::Source = player::Source::new();

struct MouthState {
    ticket: player::Ticket,
    clip: viseme::Clip,
    started: Instant,
}

static MOUTH: Mutex<Option<MouthState>> = Mutex::new(None);

pub fn mouth() -> viseme::Frame {
    if !player::playing() {
        return viseme::Frame::default();
    }
    let ticket = SPEECH.current();
    MOUTH
        .lock()
        .unwrap_or_else(|e| e.into_inner())
        .as_ref()
        .filter(|state| state.ticket == ticket && ticket.live())
        .map(|state| state.clip.sample(state.started.elapsed().as_secs_f32()))
        .unwrap_or_default()
}

pub fn speaking() -> bool {
    SPEECH.current().live()
}

fn decode(ogg: &[u8]) -> Option<Vec<f32>> {
    decode_at(ogg, RATE)
}

pub fn decode_at(ogg: &[u8], rate: u32) -> Option<Vec<f32>> {
    decode_channels(ogg, rate, 1)
}

pub fn decode_channels(ogg: &[u8], rate: u32, channels: u8) -> Option<Vec<f32>> {
    if ogg.is_empty() || rate == 0 || !matches!(channels, 1 | 2) {
        return None;
    }
    let mut child = Command::new("ffmpeg")
        .args([
            "-v",
            "error",
            "-i",
            "pipe:0",
            "-f",
            "f32le",
            "-ac",
            &channels.to_string(),
            "-ar",
            &rate.to_string(),
            "pipe:1",
        ])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .ok()?;
    let mut stdin = child.stdin.take()?;
    let out = std::thread::scope(|scope| {
        let writer = scope.spawn(move || stdin.write_all(ogg));
        let out = child.wait_with_output();
        writer.join().ok()?.ok()?;
        out.ok()
    })?;
    if !out.status.success()
        || out.stdout.is_empty()
        || !out.stdout.len().is_multiple_of(4 * channels as usize)
    {
        return None;
    }
    Some(
        out.stdout
            .as_chunks::<4>()
            .0
            .iter()
            .map(|b| f32::from_le_bytes(*b))
            .collect(),
    )
}

pub fn speak(client: &Client, text: String) {
    let ticket = SPEECH.reserve();
    let client = client.clone();
    std::thread::spawn(move || {
        let result = speak_parts(&client, text, ticket);
        if SPEECH.release(ticket)
            && let Err(error) = result
        {
            eprintln!("озвучка — {error}");
        }
    });
}

fn speak_parts(client: &Client, text: String, ticket: player::Ticket) -> Result<(), String> {
    let started = client.post("/api/voice/say", json!({ "text": text }))?;
    let id = started["id"].as_str().ok_or("Нет номера задания")?;
    let chunks = started["chunks"].as_u64().unwrap_or(0);
    let deadline = Instant::now() + Duration::from_secs(600);
    let mut playback = None;
    for n in 0..chunks {
        let part = loop {
            if !ticket.live() {
                return Ok(());
            }
            if Instant::now() > deadline {
                return Err("Время ожидания речи истекло".into());
            }
            let job = client
                .get(&format!("/api/voice/job?id={}", enc(id)))
                .unwrap_or_default();
            if job["state"] == "error" {
                return Err("Ошибка синтеза речи".into());
            }
            if job["ready"]
                .as_array()
                .is_some_and(|r| r.iter().any(|x| x.as_u64() == Some(n)))
            {
                break job["text"][n as usize].as_str().unwrap_or("").to_string();
            }
            std::thread::sleep(Duration::from_millis(250));
        };
        let Ok(ogg) = client.bytes(&format!("/api/voice/audio?id={}&n={n}", enc(id))) else {
            continue;
        };
        let Some(pcm) = decode(&ogg) else { continue };
        wait_part(playback.take())?;
        if !ticket.live() {
            return Ok(());
        }
        let clip = viseme::compile(&part, pcm.len() as f32 / RATE as f32);
        let mut mouth = MOUTH.lock().unwrap_or_else(|e| e.into_inner());
        if !ticket.live() {
            return Ok(());
        }
        *mouth = Some(MouthState {
            ticket,
            clip,
            started: Instant::now(),
        });
        drop(mouth);
        playback = Some(std::thread::spawn(move || ticket.play(pcm, RATE, 1)));
    }
    wait_part(playback)
}

fn wait_part(part: Option<std::thread::JoinHandle<Result<(), String>>>) -> Result<(), String> {
    if let Some(part) = part {
        part.join()
            .map_err(|_| "Поток воспроизведения речи остановлен")??;
    }
    Ok(())
}

pub fn hush(client: &Client) {
    SPEECH.stop();
    *MOUTH.lock().unwrap_or_else(|e| e.into_inner()) = None;
    let client = client.clone();
    std::thread::spawn(move || {
        let _ = client.post("/api/voice/stop", json!({}));
    });
}

thread_local! {
    static TICK: std::cell::RefCell<Option<slint::Timer>> = const { std::cell::RefCell::new(None) };
}

pub fn wire(app: &AppWindow, client: Client) {
    {
        let client = client.clone();
        app.on_speak(move |t| speak(&client, t.to_string()));
    }
    {
        let client = client.clone();
        app.on_hush(move || hush(&client));
    }
    {
        let weak = app.as_weak();
        let t = slint::Timer::default();
        t.start(
            slint::TimerMode::Repeated,
            Duration::from_millis(200),
            move || {
                if let Some(app) = weak.upgrade() {
                    let now = speaking();
                    if app.get_speaking() != now {
                        app.set_speaking(now);
                    }
                }
            },
        );
        TICK.with(|x| *x.borrow_mut() = Some(t));
    }
}

#[cfg(test)]
mod decode_tests {
    use super::*;

    #[test]
    fn preview_rejects_failed_decoder_and_invalid_formats() {
        assert!(decode_channels(b"bad media", 44_100, 2).is_none());
        assert!(decode_channels(b"", 0, 1).is_none());
        assert!(decode_channels(b"", 44_100, 0).is_none());
    }
}
