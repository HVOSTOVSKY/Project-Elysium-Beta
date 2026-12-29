
use std::path::Path;

use super::mastering::LiveLoud;

pub struct Report {
    pub lufs: f32,
    pub true_peak: f32,
    pub lra: f32,
}

impl Report {
    pub fn text(&self) -> String {
        format!(
            "{:.1} LUFS · {:.1} dBTP · LRA {:.1}",
            self.lufs, self.true_peak, self.lra
        )
        .replace('.', ",")
        .replace('-', "−")
    }
}

pub fn report(path: &Path) -> Option<Report> {
    let out = std::process::Command::new("ffmpeg")
        .args(["-nostdin", "-v", "quiet", "-i"])
        .arg(path)
        .args(["-f", "f32le", "-ac", "2", "-ar", "48000", "-"])
        .output()
        .ok()?;
    if !out.status.success() || out.stdout.len() < 8 {
        return None;
    }
    let mut m = LiveLoud::new(48_000);
    let (mut l, mut r) = (Vec::with_capacity(4096), Vec::with_capacity(4096));
    for chunk in out.stdout.as_chunks::<{ 8 * 4096 }>().0 {
        l.clear();
        r.clear();
        for frame in chunk.as_chunks::<8>().0 {
            l.push(f32::from_le_bytes([frame[0], frame[1], frame[2], frame[3]]));
            r.push(f32::from_le_bytes([frame[4], frame[5], frame[6], frame[7]]));
        }
        m.feed(&l, &r);
    }
    let tail = out.stdout.len() / (8 * 4096) * (8 * 4096);
    let (l, r): (Vec<f32>, Vec<f32>) = out.stdout[tail..]
        .as_chunks::<8>()
        .0
        .iter()
        .map(|f| {
            (
                f32::from_le_bytes([f[0], f[1], f[2], f[3]]),
                f32::from_le_bytes([f[4], f[5], f[6], f[7]]),
            )
        })
        .unzip();
    m.feed(&l, &r);
    Some(Report {
        lufs: m.integrated(),
        true_peak: m.program_peak_db(),
        lra: m.lra(),
    })
}

#[cfg(test)]
mod tests {
    use super::super::deliver::{Delivery, MIXES, write_mix};
    use super::*;

    #[test]
    fn the_export_report_reads_the_written_file() {
        if std::process::Command::new("ffmpeg")
            .arg("-version")
            .output()
            .is_err()
        {
            return;
        }
        let dir = std::env::temp_dir().join(format!("ely-report-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        let path = dir.join("t.wav");
        let amp = 10f32.powf(-6.0 / 20.0);
        let x: Vec<f32> = (0..48_000 * 6)
            .flat_map(|i| {
                let v = (std::f32::consts::TAU * 997.0 * i as f32 / 48_000.0).sin() * amp;
                [v, v]
            })
            .collect();
        write_mix(
            &path,
            &x,
            Delivery {
                ceiling_db: f32::INFINITY,
                ..MIXES[0].1
            },
        )
        .unwrap();
        let r = report(&path).expect("отчёт");
        assert!((r.lufs - (-6.0)).abs() < 0.3, "LUFS {}", r.lufs);
        assert!((r.true_peak - (-6.0)).abs() < 0.3, "TP {}", r.true_peak);
        assert!(r.text().contains("LUFS") && r.text().contains("dBTP"));
        let _ = std::fs::remove_dir_all(&dir);
    }
}

#[cfg(test)]
mod lab {
    #[test]
    #[ignore = "Manual inspection of the completed REPORT_FILE"]
    fn report_of_a_file() {
        let path = std::env::var("REPORT_FILE").expect("REPORT_FILE");
        println!(
            "{}",
            super::report(std::path::Path::new(&path))
                .map(|r| r.text())
                .unwrap_or_default()
        );
    }
}
