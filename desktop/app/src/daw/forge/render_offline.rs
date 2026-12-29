
use std::path::PathBuf;

pub const SR: u32 = 48_000;

pub fn render(
    id: &str,
    params: &[(String, f32)],
    note: u8,
    vel: u8,
    hold: f32,
    tail: f32,
) -> Result<(Vec<f32>, Vec<f32>), String> {
    let mut rack = crate::daw::voice::Rack::new(id, SR, params)
        .ok_or_else(|| format!("Нет встроенного синта «{id}»."))?;
    const B: usize = 256;
    let (mut l, mut r) = (Vec::new(), Vec::new());
    let (mut bl, mut br) = ([0.0f32; B], [0.0f32; B]);
    rack.note_on(note, vel.max(1));
    let hold_n = (hold.clamp(0.01, 30.0) * SR as f32) as usize;
    while l.len() < hold_n {
        rack.render(&mut bl, &mut br);
        l.extend_from_slice(&bl);
        r.extend_from_slice(&br);
    }
    rack.note_off(note);
    let tail_n = (tail.clamp(0.0, 30.0) * SR as f32) as usize;
    let mut quiet = 0usize;
    let mut done = 0usize;
    while done < tail_n {
        rack.render(&mut bl, &mut br);
        let peak = bl.iter().chain(&br).fold(0.0f32, |m, v| m.max(v.abs()));
        l.extend_from_slice(&bl);
        r.extend_from_slice(&br);
        done += B;
        quiet = if peak < 1e-4 { quiet + B } else { 0 };
        if quiet > SR as usize / 20 {
            break;
        }
    }
    if l.iter().chain(&r).any(|v| !v.is_finite()) {
        return Err("Синт вернул некорректный сигнал.".into());
    }
    let end = l
        .iter()
        .zip(&r)
        .rposition(|(a, b)| a.abs().max(b.abs()) > 1e-4)
        .map_or(0, |i| i + 1);
    l.truncate(end);
    r.truncate(end);
    if l.is_empty() {
        return Err("Рецепт дал тишину.".into());
    }
    Ok((l, r))
}

pub fn normalize(l: &mut [f32], r: &mut [f32]) {
    let peak = l.iter().chain(r.iter()).fold(0.0f32, |m, v| m.max(v.abs()));
    if peak > 1e-6 {
        let k = 10f32.powf(-1.0 / 20.0) / peak;
        for v in l.iter_mut().chain(r.iter_mut()) {
            *v *= k;
        }
    }
}

pub fn save(l: &[f32], r: &[f32], name: &str) -> Result<String, String> {
    let clean: String = name
        .chars()
        .map(|c| {
            if c.is_alphanumeric() || matches!(c, ' ' | '-' | '_') {
                c
            } else {
                '_'
            }
        })
        .take(48)
        .collect();
    let stamp = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_or(0, |d| d.as_millis() % 1_000_000_000);
    let rel = format!("Правки/{}-{stamp}.wav", clean.trim());
    let path: PathBuf = crate::daw::model::samples_root().join(&rel);
    if let Some(dir) = path.parent() {
        std::fs::create_dir_all(dir).map_err(|e| e.to_string())?;
    }
    let spec = hound::WavSpec {
        channels: 2,
        sample_rate: SR,
        bits_per_sample: 32,
        sample_format: hound::SampleFormat::Float,
    };
    let mut w = hound::WavWriter::create(&path, spec).map_err(|e| e.to_string())?;
    for (a, b) in l.iter().zip(r) {
        w.write_sample(*a).map_err(|e| e.to_string())?;
        w.write_sample(*b).map_err(|e| e.to_string())?;
    }
    w.finalize().map_err(|e| e.to_string())?;
    Ok(rel)
}

pub fn kind_defaults(kind: &str, tonic: i32) -> Option<(&'static str, u8, f32, f32)> {
    let low = (36 + tonic.rem_euclid(12)) as u8; // Tonic in octave two
    Some(match kind {
        "kick" => ("udar", 36, 0.05, 1.5),
        "snare" => ("udar", 38, 0.05, 1.2),
        "clap" => ("udar", 39, 0.05, 1.2),
        "hat" | "hihat" => ("udar", 42, 0.03, 0.6),
        "openhat" => ("udar", 46, 0.05, 1.5),
        "perc" | "tom" => ("udar", 45, 0.05, 1.0),
        "rim" => ("udar", 37, 0.03, 0.6),
        "808" => ("razlom", low, 1.2, 1.5),
        "bass" => ("razlom", low + 12, 0.8, 0.8),
        "fx" | "riser" | "impact" => ("sirin", 60 + tonic.rem_euclid(12) as u8, 2.0, 3.0),
        _ => return None,
    })
}

pub fn generate(
    kind: &str,
    params: &[(String, f32)],
    tonic: i32,
    note: Option<u8>,
    name: &str,
) -> Result<String, String> {
    let (id, n, hold, tail) = kind_defaults(kind, tonic)
        .ok_or_else(|| format!("Не знаю, чем синтезировать «{kind}»."))?;
    let base: Vec<(String, f32)> = if params.is_empty() {
        crate::daw::voice::initial_patch(id)
            .as_object()
            .map(|o| {
                o.iter()
                    .filter_map(|(k, v)| Some((k.clone(), v.as_f64()? as f32)))
                    .collect()
            })
            .unwrap_or_default()
    } else {
        params.to_vec()
    };
    let (mut l, mut r) = render(id, &base, note.unwrap_or(n), 110, hold, tail)?;
    normalize(&mut l, &mut r);
    save(&l, &r, name)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_kick_renders_short_loud_and_normalized() {
        let (mut l, mut r) = render("udar", &[], 36, 110, 0.05, 1.5).expect("бочка");
        assert!(
            l.len() > SR as usize / 20 && l.len() < SR as usize * 2,
            "длина {}",
            l.len()
        );
        normalize(&mut l, &mut r);
        let peak = l.iter().chain(&r).fold(0.0f32, |m, v| m.max(v.abs()));
        assert!((20.0 * peak.log10() + 1.0).abs() < 0.01, "пик {peak}");
    }

    #[test]
    fn an_808_sits_on_the_project_tonic() {
        let (id, note, _, _) = kind_defaults("808", 9).unwrap();
        assert_eq!((id, note), ("razlom", 45)); // A in octave two
        assert!(kind_defaults("гудок", 0).is_none());
    }
}
