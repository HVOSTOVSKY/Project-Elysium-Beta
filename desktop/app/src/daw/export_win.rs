
use std::cell::Cell;
use std::path::PathBuf;

use super::*;
use crate::DExport;
use crate::daw::deliver::{Fmt, Settings};

thread_local! {
    static JOB: Cell<Option<(Option<Span>, bool)>> = const { Cell::new(None) };
}

fn path() -> PathBuf {
    model::samples_root()
        .parent()
        .map(|p| p.join("export.json"))
        .unwrap_or_else(|| PathBuf::from("export.json"))
}

pub(super) fn apply(mut s: Settings, what: &str, a: i32) -> Option<Settings> {
    match what {
        "exp-format" => {
            s.format = a.clamp(0, 3);
            if s.format == 1 && s.depth == 2 {
                s.depth = 1;
            }
        }
        "exp-rate" => s.rate = a.clamp(0, 1),
        "exp-depth" => s.depth = a.clamp(0, if s.format == 1 { 1 } else { 2 }),
        "exp-mp3" => s.mp3 = a.clamp(0, 3),
        "exp-vorbis" => s.vorbis = a.clamp(0, 4),
        "exp-ceiling" => s.ceiling = a.clamp(0, 4),
        "exp-tail" => s.tail = a.clamp(0, 3),
        "exp-dither" => s.dither = a != 0,
        _ => return None,
    }
    Some(s)
}

pub(super) fn summary(s: Settings) -> String {
    let d = s.delivery();
    let mut parts = vec![d.fmt.title().to_string()];
    parts.push(match d.fmt {
        Fmt::Wav | Fmt::Flac if d.float => "32 float".into(),
        Fmt::Wav | Fmt::Flac => format!("{} бит", d.bits),
        Fmt::Mp3 => format!("{} кбит/с", d.bitrate),
        Fmt::Ogg => format!("q{}", d.vorbis_quality),
    });
    parts.push(if d.rate == 44_100 {
        "44.1 кГц".into()
    } else {
        "48 кГц".into()
    });
    parts.push(if d.ceiling_db.is_finite() {
        format!("потолок {} дБ", d.ceiling_db).replace('-', "−")
    } else {
        "без потолка".into()
    });
    if d.dither {
        parts.push("дизеринг".into());
    }
    parts.join(" · ")
}

fn model(s: Settings) -> DExport {
    let Some((span, stems)) = JOB.with(Cell::get) else {
        return DExport::default();
    };
    DExport {
        open: true,
        stems,
        fragment: span
            .map(|x| format!("{:.2}–{:.2} с", x.start, x.end))
            .unwrap_or_default()
            .into(),
        format: s.format,
        rate: s.rate,
        depth: s.depth,
        mp3: s.mp3,
        vorbis: s.vorbis,
        ceiling: s.ceiling,
        tail: s.tail,
        dither: s.dither,
        summary: summary(s).into(),
    }
}

pub(super) fn open(app: &AppWindow, span: Option<Span>, stems: bool) {
    JOB.with(|j| j.set(Some((span, stems))));
    app.set_daw_export(model(Settings::load(&path())));
}

pub(super) fn act(app: &AppWindow, what: &str, a: i32) -> bool {
    let settings = Settings::load(&path());
    match what {
        "exp-close" => JOB.with(|j| j.set(None)),
        "exp-go" => {
            let job = JOB.with(|j| j.take());
            if let Some((span, stems)) = job {
                if stems {
                    export_stems(app, settings)
                } else {
                    export(app, span, settings)
                }
            }
        }
        _ => {
            let Some(next) = apply(settings, what, a) else {
                return false;
            };
            if let Err(e) = next.save(&path()) {
                crate::toast(
                    app,
                    &format!("Настройки экспорта не сохранились: {e}"),
                    true,
                );
            }
            app.set_daw_export(model(next));
            return true;
        }
    }
    app.set_daw_export(DExport::default());
    true
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn flac_never_shows_thirty_two_bits() {
        let s = Settings {
            depth: 2,
            ..Settings::default()
        };
        let flac = apply(s, "exp-format", 1).unwrap();
        assert_eq!(flac.depth, 1);
        assert_eq!(apply(flac, "exp-depth", 2).unwrap().depth, 1);
        assert_eq!(flac.delivery().bits, 24);
    }

    #[test]
    fn choices_reach_the_summary_and_foreign_actions_pass() {
        let mp3 = apply(
            apply(Settings::default(), "exp-format", 2).unwrap(),
            "exp-mp3",
            1,
        )
        .unwrap();
        let line = summary(apply(mp3, "exp-ceiling", 0).unwrap());
        assert!(
            line.contains("192 кбит/с") && line.contains("без потолка"),
            "{line}"
        );
        assert!(apply(mp3, "aud-buffer", 1).is_none());
        assert!(apply(mp3, "exp-tail", 9).unwrap().tail == 3);
    }
}
