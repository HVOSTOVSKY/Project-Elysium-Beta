use hound::{SampleFormat, WavReader};
use std::io::Read;

pub(super) fn visit<R: Read>(
    reader: &mut WavReader<R>,
    limit: usize,
    mut push: impl FnMut(usize, f32),
) -> Result<(), String> {
    let spec = reader.spec();
    let channels = usize::from(spec.channels);
    if channels == 0 || spec.sample_rate == 0 || reader.duration() == 0 {
        return Err("Пустой WAV или неверный заголовок".into());
    }
    let count = (reader.duration() as usize)
        .min(limit)
        .checked_mul(channels)
        .ok_or("Слишком большая запись WAV")?;
    let mut seen = 0usize;
    let mut store = |sample: f32| -> Result<(), String> {
        if !sample.is_finite() {
            return Err("Повреждённый отсчёт WAV".into());
        }
        push(seen % channels, sample);
        seen += 1;
        Ok(())
    };
    match spec.sample_format {
        SampleFormat::Float => {
            for sample in reader.samples::<f32>().take(count) {
                store(sample.map_err(|e| e.to_string())?)?;
            }
        }
        SampleFormat::Int => {
            let scale = 2f32.powi(1 - i32::from(spec.bits_per_sample));
            for sample in reader.samples::<i32>().take(count) {
                store(sample.map_err(|e| e.to_string())? as f32 * scale)?;
            }
        }
    }
    if seen != count {
        return Err("Неполный кадр WAV".into());
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Cursor;

    #[test]
    fn prefix_does_not_decode_or_allocate_the_entire_recording() {
        let mut buf = Cursor::new(Vec::new());
        let mut w = hound::WavWriter::new(
            &mut buf,
            hound::WavSpec {
                sample_rate: 44_100,
                channels: 2,
                bits_per_sample: 16,
                sample_format: SampleFormat::Int,
            },
        )
        .unwrap();
        for s in [i16::MIN, 16384, 8192, -8192, 10, 20] {
            w.write_sample(s).unwrap();
        }
        w.finalize().unwrap();
        buf.set_position(0);
        let mut r = WavReader::new(buf).unwrap();
        let mut frames = Vec::new();
        visit(&mut r, 2, |ch, value| frames.push((ch, value))).unwrap();
        assert_eq!(frames, vec![(0, -1.), (1, 0.5), (0, 0.25), (1, -0.25)]);
        assert_eq!(r.samples::<i16>().next().unwrap().unwrap(), 10);
    }
}
