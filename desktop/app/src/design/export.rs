
use std::collections::HashMap;
use std::path::Path;
use std::sync::{Arc, OnceLock};

use pdf_writer::{Content, Finish, Name, Pdf, Rect, Ref};
use svg2pdf::usvg;

use super::doc::{Document, Node};

pub(super) fn fonts() -> Arc<usvg::fontdb::Database> {
    static DB: OnceLock<Arc<usvg::fontdb::Database>> = OnceLock::new();
    DB.get_or_init(|| {
        let mut db = usvg::fontdb::Database::new();
        for &bytes in super::embedded_fonts() {
            db.load_font_data(bytes.to_vec());
        }
        for d in super::font_dirs() {
            load(&mut db, &d, 0);
        }
        db.set_sans_serif_family("Onest");
        db.set_serif_family("PT Serif");
        Arc::new(db)
    })
    .clone()
}

fn load(db: &mut usvg::fontdb::Database, dir: &Path, depth: usize) {
    let Ok(rd) = std::fs::read_dir(dir) else {
        return;
    };
    for e in rd.flatten() {
        let p = e.path();
        if p.is_dir() && depth < 4 {
            load(db, &p, depth + 1);
        } else if matches!(
            p.extension().and_then(|x| x.to_str()),
            Some("ttf" | "otf" | "ttc")
        ) && e.metadata().is_ok_and(|m| m.len() < 30 << 20)
            && let Ok(data) = std::fs::read(&p)
        {
            db.load_font_data(data);
        }
    }
}

pub fn pdf(doc: &Document, frames: &[&Node], assets: Option<&Path>) -> Result<Vec<u8>, String> {
    if frames.is_empty() {
        return Err("нет кадров".into());
    }
    let opt = usvg::Options {
        fontdb: fonts(),
        resources_dir: assets.map(Path::to_path_buf),
        ..usvg::Options::default()
    };
    let mut next = Ref::new(1);
    let mut bump = || {
        let r = next;
        next = Ref::new(next.get() + 1);
        r
    };
    let (catalog, tree_id) = (bump(), bump());
    let mut out = Pdf::new();
    let mut pages = Vec::new();
    let mut chunks = Vec::new();
    for f in frames {
        let svg = super::render::to_svg(doc, f, assets);
        let tree = usvg::Tree::from_str(&svg, &opt).map_err(|e| format!("PDF: {e}"))?;
        let (chunk, x_ref) = svg2pdf::to_chunk(&tree, svg2pdf::ConversionOptions::default())
            .map_err(|e| format!("PDF: {e}"))?;
        let mut map = HashMap::new();
        let chunk = chunk.renumber(|old| *map.entry(old).or_insert_with(&mut bump));
        let x_ref = *map.get(&x_ref).ok_or("PDF: потерялся объект кадра")?;
        let (page, content) = (bump(), bump());
        let (w, h) = (f.w * 0.75, f.h * 0.75);
        let mut p = out.page(page);
        p.media_box(Rect::new(0.0, 0.0, w, h));
        p.parent(tree_id);
        p.contents(content);
        p.resources().x_objects().pair(Name(b"F0"), x_ref);
        p.finish();
        let mut c = Content::new();
        c.transform([w, 0.0, 0.0, h, 0.0, 0.0])
            .x_object(Name(b"F0"));
        out.stream(content, &c.finish());
        pages.push(page);
        chunks.push(chunk);
    }
    out.catalog(catalog).pages(tree_id);
    out.pages(tree_id)
        .kids(pages.iter().copied())
        .count(pages.len() as i32);
    for c in &chunks {
        out.extend(c);
    }
    Ok(out.finish())
}

pub fn video(
    doc: &Document,
    frame: &Node,
    assets: Option<&Path>,
    out: &Path,
    kind: &str,
    scale: f32,
) -> Result<(), String> {
    let fps = if frame.fps == 0 { 24 } else { frame.fps };
    let dur = if frame.dur > 0.0 { frame.dur } else { 3.0 };
    let (n, dt) = super::anim::frames(dur, fps);
    let tmp = std::env::temp_dir().join(format!(
        "irida-video-{}-{}",
        std::process::id(),
        chrono::Local::now().format("%H%M%S%3f")
    ));
    std::fs::create_dir_all(&tmp).map_err(|e| e.to_string())?;
    let res = (|| {
        for i in 0..n {
            let f = super::anim::at(frame, i as f32 * dt);
            let png = super::render::png(doc, &f, scale, assets)?;
            std::fs::write(tmp.join(format!("f{i:05}.png")), png).map_err(|e| e.to_string())?;
        }
        let mut cmd = std::process::Command::new("ffmpeg");
        cmd.args([
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-framerate",
            &fps.to_string(),
            "-i",
        ])
        .arg(tmp.join("f%05d.png"));
        match kind {
            "gif" => cmd.args(["-vf", "split[a][b];[a]palettegen=reserve_transparent=1:stats_mode=full[p];[b][p]paletteuse=dither=sierra2_4a", "-loop", "0"]),
            "webm" => cmd.args(["-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-b:v", "0", "-crf", "30"]),
            _ => cmd.args(["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-movflags", "+faststart"]),
        };
        let run = cmd
            .arg(out)
            .output()
            .map_err(|e| format!("ffmpeg не запустился: {e}"))?;
        if !run.status.success() {
            return Err(format!(
                "ffmpeg: {}",
                String::from_utf8_lossy(&run.stderr).trim()
            ));
        }
        Ok(())
    })();
    let _ = std::fs::remove_dir_all(&tmp);
    res
}

#[cfg(test)]
mod tests {
    use super::super::doc::{Kind, Page};
    use super::*;

    #[test]
    fn frames_become_pdf_pages() {
        let mut t = Node::new(Kind::Text, 40.0, 40.0, 600.0, 120.0).with_fill("#16121f");
        t.text = "Ирида · PDF".into();
        t.font = "Tenor Sans".into();
        t.size = 72.0;
        let a = Node {
            children: vec![t],
            ..Node::new(Kind::Frame, 0.0, 0.0, 1920.0, 1080.0).with_fill("#ffffff")
        };
        let b = Node::new(Kind::Frame, 0.0, 0.0, 1080.0, 1080.0).with_fill("#7c5cff");
        let doc = Document {
            pages: vec![Page {
                name: "1".into(),
                frames: vec![a.clone(), b.clone()],
            }],
            ..Document::default()
        };
        let bytes = pdf(&doc, &[&a, &b], None).unwrap();
        let text = String::from_utf8_lossy(&bytes);
        assert!(bytes.starts_with(b"%PDF-"), "не PDF");
        assert!(text.contains("/Count 2"), "две страницы");
        assert!(
            text.contains("/MediaBox [0 0 1440 810]") && text.contains("/MediaBox [0 0 810 810]"),
            "размеры страниц"
        );
        assert!(
            text.contains("/FontFile2") || text.contains("/FontFile3"),
            "шрифт встроен"
        );
    }

    #[test]
    fn animation_exports_gif_and_mp4() {
        if std::process::Command::new("ffmpeg")
            .arg("-version")
            .output()
            .is_err()
        {
            return; // Skip when FFmpeg is unavailable.
        }
        let mut sq = Node {
            id: "s".into(),
            ..Node::new(Kind::Rect, 0.0, 40.0, 40.0, 40.0).with_fill("#7c5cff")
        };
        super::super::anim::set_key(&mut sq, 0.0);
        sq.x = 160.0;
        super::super::anim::set_key(&mut sq, 0.5);
        let f = Node {
            children: vec![sq],
            dur: 0.5,
            fps: 10,
            ..Node::new(Kind::Frame, 0.0, 0.0, 201.0, 120.0).with_fill("#ffffff")
        };
        let doc = Document {
            pages: vec![Page {
                name: "1".into(),
                frames: vec![f.clone()],
            }],
            ..Document::default()
        };
        let dir = std::env::temp_dir().join(format!("irida-test-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        for kind in ["gif", "mp4"] {
            let out = dir.join(format!("a.{kind}"));
            video(&doc, &f, None, &out, kind, 1.0).unwrap();
            let bytes = std::fs::read(&out).unwrap();
            if kind == "gif" {
                assert!(bytes.starts_with(b"GIF8"), "не GIF");
            } else {
                assert_eq!(&bytes[4..8], b"ftyp", "не MP4");
            }
        }
        let _ = std::fs::remove_dir_all(&dir);
    }
}
