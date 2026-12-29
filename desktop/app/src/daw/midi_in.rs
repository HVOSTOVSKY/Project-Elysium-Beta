
use std::path::Path;

pub type Note = (f64, f64, u8, u8);

#[derive(Clone, Debug, Default)]
pub struct Part {
    pub name: String,
    pub channel: u8,
    pub program: Option<u8>,
    pub drums: bool,
    pub notes: Vec<Note>,
}

#[derive(Clone, Debug)]
pub struct Midi {
    pub tempo: f64,
    pub meter: (u8, u8),
    pub tempo_changes: Vec<(f64, f64)>,
    pub meter_changes: Vec<(f64, (u8, u8))>,
    pub parts: Vec<Part>,
}

fn vlq(b: &[u8], i: &mut usize) -> Result<u32, String> {
    let mut v: u32 = 0;
    for _ in 0..4 {
        let byte = *b.get(*i).ok_or("MIDI оборван")?;
        *i += 1;
        v = (v << 7) | u32::from(byte & 0x7F);
        if byte & 0x80 == 0 {
            return Ok(v);
        }
    }
    Err("испорченное число длины в MIDI".into())
}

pub fn read(path: &Path) -> Result<Midi, String> {
    let meta = std::fs::metadata(path).map_err(|e| e.to_string())?;
    if meta.len() > 4_000_000 {
        return Err("MIDI больше 4 МБ — это не мелодия".into());
    }
    parse(&std::fs::read(path).map_err(|e| e.to_string())?)
}

pub fn parse(b: &[u8]) -> Result<Midi, String> {
    if b.len() < 14 || &b[0..4] != b"MThd" {
        return Err("это не MIDI-файл".into());
    }
    let hlen = u32::from_be_bytes([b[4], b[5], b[6], b[7]]) as usize;
    let ntrks = u16::from_be_bytes([b[10], b[11]]) as usize;
    let div = u16::from_be_bytes([b[12], b[13]]);
    let tpq = if div & 0x8000 != 0 || div == 0 {
        480.0
    } else {
        f64::from(div)
    };
    let mut i = 8 + hlen;
    let mut tempo = None;
    let mut meter = None;
    let mut tempo_changes = Vec::new();
    let mut meter_changes = Vec::new();
    let mut parts: Vec<Part> = Vec::new();
    for t in 0..ntrks {
        if i + 8 > b.len() {
            break;
        }
        let len = u32::from_be_bytes([b[i + 4], b[i + 5], b[i + 6], b[i + 7]]) as usize;
        let start = i + 8;
        let end = (start + len).min(b.len());
        let is_track = &b[i..i + 4] == b"MTrk";
        i = end;
        if !is_track {
            continue;
        }
        let trk = &b[start..end];
        let mut j = 0;
        let mut tick: u64 = 0;
        let mut status = 0u8;
        let mut name = String::new();
        let mut open: std::collections::HashMap<(u8, u8), Vec<(u64, u8)>> = Default::default();
        let mut by_ch: [Part; 16] = std::array::from_fn(|c| Part {
            channel: c as u8,
            drums: c == 9,
            ..Default::default()
        });
        while j < trk.len() {
            tick += u64::from(vlq(trk, &mut j)?);
            let mut ev = *trk.get(j).ok_or("MIDI оборван")?;
            if ev & 0x80 != 0 {
                j += 1;
                if ev < 0xF0 {
                    status = ev;
                }
            } else {
                ev = status;
            }
            match ev {
                0xFF => {
                    let kind = *trk.get(j).ok_or("MIDI оборван")?;
                    j += 1;
                    let l = vlq(trk, &mut j)? as usize;
                    let data = trk.get(j..j + l).ok_or("MIDI оборван")?;
                    j += l;
                    match kind {
                        0x03 if name.is_empty() => {
                            name = String::from_utf8_lossy(data).trim().to_string()
                        }
                        0x51 if l == 3 => {
                            let us = u32::from_be_bytes([0, data[0], data[1], data[2]]);
                            if us > 0 {
                                let bpm = (60_000_000.0 / f64::from(us)).clamp(20.0, 400.0);
                                tempo_changes.push((tick as f64 / tpq, bpm));
                                if tick == 0 && tempo.is_none() {
                                    tempo = Some(bpm);
                                }
                            }
                        }
                        0x58 if l >= 2 => {
                            let value = (data[0].max(1), 1u8 << data[1].min(5));
                            meter_changes.push((tick as f64 / tpq, value));
                            if tick == 0 && meter.is_none() {
                                meter = Some(value);
                            }
                        }
                        0x2F => break,
                        _ => {}
                    }
                }
                0xF0 | 0xF7 => {
                    let l = vlq(trk, &mut j)? as usize;
                    j += l;
                }
                _ => {
                    let ch = ev & 0x0F;
                    let kind = ev & 0xF0;
                    let need = if matches!(kind, 0xC0 | 0xD0) { 1 } else { 2 };
                    let data = trk.get(j..j + need).ok_or("MIDI оборван")?;
                    j += need;
                    match kind {
                        0x90 if data[1] > 0 => {
                            open.entry((ch, data[0])).or_default().push((tick, data[1]))
                        }
                        0x80 | 0x90 => {
                            if let Some(list) = open.get_mut(&(ch, data[0]))
                                && !list.is_empty()
                            {
                                let (t0, vel) = list.remove(0);
                                by_ch[ch as usize].notes.push((
                                    t0 as f64 / tpq,
                                    (tick - t0) as f64 / tpq,
                                    data[0],
                                    vel,
                                ));
                            }
                        }
                        0xC0 if by_ch[ch as usize].program.is_none() => {
                            by_ch[ch as usize].program = Some(data[0]);
                        }
                        _ => {}
                    }
                }
            }
        }
        for ((ch, pitch), list) in open {
            for (t0, vel) in list {
                by_ch[ch as usize].notes.push((
                    t0 as f64 / tpq,
                    (tick.saturating_sub(t0)).max(1) as f64 / tpq,
                    pitch,
                    vel,
                ));
            }
        }
        let used: Vec<Part> = by_ch.into_iter().filter(|p| !p.notes.is_empty()).collect();
        let many = used.len() > 1;
        for mut p in used {
            p.notes
                .sort_by(|a, b| a.0.total_cmp(&b.0).then(a.2.cmp(&b.2)));
            let base = if name.is_empty() {
                format!("Дорожка {}", t + 1)
            } else {
                name.clone()
            };
            p.name = if many || name.is_empty() {
                format!("{base} · {}", part_name(&p))
            } else {
                base
            };
            parts.push(p);
        }
    }
    if parts.is_empty() {
        return Err("в файле нет нот".into());
    }
    tempo_changes.sort_by(|a, b| a.0.total_cmp(&b.0));
    meter_changes.sort_by(|a, b| a.0.total_cmp(&b.0));
    Ok(Midi {
        tempo: tempo.unwrap_or(120.0).clamp(20.0, 400.0),
        meter: meter.unwrap_or((4, 4)),
        tempo_changes,
        meter_changes,
        parts,
    })
}

pub fn part_name(p: &Part) -> String {
    if p.drums {
        return "Ударные".into();
    }
    const FAM: [&str; 16] = [
        "Фортепиано",
        "Хроматическая перкуссия",
        "Орган",
        "Гитара",
        "Бас",
        "Струнные",
        "Ансамбль",
        "Медные",
        "Язычковые",
        "Флейты",
        "Синт-лид",
        "Синт-пэд",
        "Синт-эффекты",
        "Этника",
        "Перкуссия",
        "Звуковые эффекты",
    ];
    match p.program {
        Some(pr) => FAM[(pr / 8) as usize].to_string(),
        None => format!("Канал {}", p.channel + 1),
    }
}

#[derive(Clone, Debug, PartialEq)]
pub enum Choice {
    Ely(&'static str, &'static str),
    Orfey(&'static str),
    Gm(&'static str),
}

pub fn choose(p: &Part, orfey: bool) -> Choice {
    use Choice::*;
    if p.drums {
        return Ely("udar", "");
    }
    let pr = p.program.unwrap_or(0);
    let o = |stem: &'static str, gm: &'static str| if orfey { Orfey(stem) } else { Gm(gm) };
    match pr {
        0..=7 => o("UprightPiano", "рояль"),
        8 => o("Glockenspiel", "челеста"),
        9 | 10 | 14 => o(
            if pr == 14 {
                "TubularBells"
            } else {
                "Glockenspiel"
            },
            "челеста",
        ),
        11 | 12 => o("Marimba", "челеста"),
        13 => o("Xylophone", "челеста"),
        15 => Ely("nyx", "Glass Bell · Frost"),
        16..=23 => o("OrganQuiet", "орган"),
        24..=31 => Ely("ansambl", "Nylon · Ribbon"),
        32 => o("ContrabassPizz", "бас"),
        33..=37 => Ely("sylph", "Sub Pulse · Velvet"),
        38 | 39 => Ely("sylph", "Bass Pluck · Nickel"),
        40 => o("SViolinVib", "скрипка"),
        41 => o("ViolaEnsSusVib", "струнные"),
        42 => o("CelloEnsSusVib", "виолончель"),
        43 => o("ContrabassSusVB", "виолончель"),
        44 => o("ViolinEnsTrem", "струнные"),
        45 => o("ViolinEnsPizz", "щипок"),
        46 => o("Harp", "арфа"),
        47 => o("Timpani", "ударные"),
        48..=51 => o("ViolinEnsSusVib", "струнные"),
        52..=54 => Ely("ansambl", "Vox Bed · Porcelain"),
        55 => o("ViolinEnsSpic", "струнные"),
        56 => o("TrumpetSus", "труба"),
        57 => o("TromboneSus", "труба"),
        58 => o("TubaSus", "труба"),
        59 => o("TrumpetStraightMuteSus", "труба"),
        60 => o("FHornSus", "валторна"),
        61 => o("FHornSus", "валторна"),
        62 | 63 => Ely("sylph", "House Brass · Copper"),
        64..=67 => Ely("nyx", "Reed Lead · Nickel"),
        68 => o("OboeSusVib", "гобой"),
        69 => o("OboeSusNV", "гобой"),
        70 => o("BassoonSus", "кларнет"),
        71 => o("ClarinetSus", "кларнет"),
        72 => o("PiccoloSus", "флейта"),
        73 => o("FluteSusVib", "флейта"),
        74..=79 => Ely("ansambl", "Air Flute · Ribbon"),
        80..=87 => Ely("sirin", "Hyper Lead · Nickel"),
        88..=95 => Ely("sylph", "Cloud Pad · Tide"),
        96..=103 => Ely("sirin", "Spectral FX · Halo"),
        104..=111 => Ely("ansambl", "Koto · Ripple"),
        112 => o("Glockenspiel", "челеста"),
        113..=119 => Ely("udar", ""),
        _ => Ely("sirin", "Spectral FX · Halo"),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample() -> Vec<u8> {
        let mut trk = vec![
            0x00, 0xFF, 0x03, 0x04, b'S', b'o', b'n', b'g', 0x00, 0xFF, 0x51, 0x03, 0x09, 0x27,
            0xC0, // 600000 microseconds per beat = 100 BPM
            0x00, 0xC0, 0x28, // Channel 1, violin (40)
            0x00, 0x90, 60, 100, // C
            0x00, 64, 90, // Running status, E
            0x83, 0x60, 0x80, 60, 0, // Release C after 480 ticks
            0x00, 0x80, 64, 0, 0x00, 0x99, 36, 120, // Kick on channel 10
            0x60, 0x89, 36, 0, 0x00, 0xFF, 0x2F, 0x00,
        ];
        let mut b = b"MThd".to_vec();
        b.extend_from_slice(&6u32.to_be_bytes());
        b.extend_from_slice(&0u16.to_be_bytes());
        b.extend_from_slice(&1u16.to_be_bytes());
        b.extend_from_slice(&480u16.to_be_bytes());
        b.extend_from_slice(b"MTrk");
        b.extend_from_slice(&(trk.len() as u32).to_be_bytes());
        b.append(&mut trk);
        b
    }

    #[test]
    fn reads_tempo_parts_programs_and_drums() {
        let m = parse(&sample()).unwrap();
        assert!((m.tempo - 100.0).abs() < 0.01, "темп {}", m.tempo);
        assert_eq!(m.parts.len(), 2, "формат 0 делится по каналам");
        let strings = &m.parts[0];
        assert_eq!(strings.program, Some(40));
        assert_eq!(strings.notes, vec![(0.0, 1.0, 60, 100), (0.0, 1.0, 64, 90)]);
        assert!(
            strings.name.contains("Song") && strings.name.contains("Струнные"),
            "{}",
            strings.name
        );
        let drums = &m.parts[1];
        assert!(drums.drums);
        assert_eq!(drums.notes, vec![(1.0, 0.2, 36, 120)]);
    }

    fn with_clock(events: &[u8]) -> Vec<u8> {
        let mut bytes = sample();
        bytes.splice(22..22, events.iter().copied());
        let len = (bytes.len() - 22) as u32;
        bytes[18..22].copy_from_slice(&len.to_be_bytes());
        bytes
    }

    #[test]
    fn later_clock_changes_do_not_replace_the_initial_midi_clock() {
        let m = parse(&with_clock(&[
            0, 0xFF, 0x51, 3, 0x07, 0xA1, 0x20, // Start at 120 BPM
            0, 0xFF, 0x58, 4, 3, 2, 24, 8, // Start in 3/4
            0x83, 0x60, 0xFF, 0x51, 3, 0x0B, 0x71, 0xB0, // Change to 80 BPM after one beat
            0, 0xFF, 0x58, 4, 7, 3, 24, 8, // Then 7/8
        ]))
        .unwrap();
        assert_eq!(m.tempo, 120.0);
        assert_eq!(m.meter, (3, 4));
    }

    #[test]
    fn reads_the_complete_clock_map() {
        let m = parse(&with_clock(&[
            0, 0xFF, 0x51, 3, 0x07, 0xA1, 0x20, 0, 0xFF, 0x58, 4, 3, 2, 24, 8, 0x83, 0x60, 0xFF,
            0x51, 3, 0x0B, 0x71, 0xB0, 0, 0xFF, 0x58, 4, 7, 3, 24, 8, 0x83, 0x60, 0xFF, 0x51, 3,
            0x04, 0x93, 0xE0, 0, 0xFF, 0x58, 4, 5, 2, 24, 8,
        ]))
        .unwrap();
        assert_eq!(
            m.tempo_changes,
            vec![(0.0, 120.0), (1.0, 80.0), (2.0, 200.0), (2.0, 100.0)]
        );
        assert_eq!(
            m.meter_changes,
            vec![(0.0, (3, 4)), (1.0, (7, 8)), (2.0, (5, 4))]
        );
        assert_eq!((m.tempo, m.meter), (120.0, (3, 4)));
    }

    #[test]
    fn late_clock_events_leave_the_initial_smf_defaults() {
        let m = parse(&with_clock(&[
            0x83, 0x60, 0xFF, 0x51, 3, 0x0B, 0x71, 0xB0, 0, 0xFF, 0x58, 4, 3, 2, 24, 8,
        ]))
        .unwrap();
        assert_eq!(m.tempo, 120.0);
        assert_eq!(m.meter, (4, 4));
    }

    #[test]
    fn round_trips_our_own_export() {
        let dir = std::env::temp_dir().join(format!("midi-in-{}", std::process::id()));
        let path = dir.join("t.mid");
        super::super::deliver::write_midi(
            &path,
            140.0,
            &[
                vec![(0.0, 0.5, 60, 100), (1.0, 0.25, 67, 80)],
                vec![(0.5, 1.0, 40, 90)],
            ],
        )
        .unwrap();
        let m = read(&path).unwrap();
        assert!((m.tempo - 140.0).abs() < 0.01);
        assert_eq!(m.parts.len(), 2);
        assert_eq!(
            m.parts[0].notes,
            vec![(0.0, 0.5, 60, 100), (1.0, 0.25, 67, 80)]
        );
        assert_eq!(m.parts[1].notes, vec![(0.5, 1.0, 40, 90)]);
    }

    #[test]
    fn exported_arrangement_round_trips_the_initial_meter() {
        let dir = std::env::temp_dir().join(format!("midi-meter-{}", std::process::id()));
        std::fs::create_dir_all(&dir).unwrap();
        for (num, den) in [(3, 4), (7, 8)] {
            let piece = serde_json::json!({
                "tempo": 90, "meter": [num, den],
                "tracks": [{"name": "Пианино", "instrument": "gm", "gm": {"program": 0}}],
                "patterns": [{"id": 1, "beats": 4, "notes": [
                    {"track": 0, "pitch": 60, "start": 0, "dur": 1, "vel": 100}
                ]}],
                "clips": [{"pattern": 1, "start": 0, "lane": 0}]
            });
            let project =
                super::super::model::build(&piece, &super::super::model::Mode::Song, &[], &[]);
            let path = dir.join(format!("{num}-{den}.mid"));
            super::super::engine::export_midi(&project, &path, &["Пианино".into()]).unwrap();
            let imported = read(&path).unwrap();
            assert_eq!(
                imported.meter,
                (num, den),
                "размер {num}/{den} потерян при экспорте"
            );
            assert_eq!(imported.parts[0].notes, vec![(0.0, 1.0, 60, 100)]);
        }
        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn studio_conductor_survives_midi_export() {
        let piece = serde_json::json!({
            "tempo":120, "meter":[4,4],
            "playlist":{"markers":[{"beat":8,"meter":[7,8],"tempo":140},
                {"beat":4,"meter":[6,8],"tempo":100},{"beat":4,"tempo":80}]},
            "tracks":[{"instrument":"синт"}],
            "patterns":[{"id":1,"beats":12,"notes":[{"track":0,"pitch":60,"start":9,"dur":1,"vel":100}]}],
            "clips":[{"pattern":1,"start":0,"lane":0}]
        });
        let pr = super::super::model::build(&piece, &super::super::model::Mode::Song, &[], &[]);
        let path = std::env::temp_dir().join(format!("conductor-{}.mid", std::process::id()));
        super::super::engine::export_midi(&pr, &path, &[]).unwrap();
        let m = read(&path).unwrap();
        let _ = std::fs::remove_file(path);
        assert_eq!(
            m.meter_changes,
            vec![(0., (4, 4)), (4., (6, 8)), (8., (7, 8))]
        );
        assert_eq!(
            m.tempo_changes
                .iter()
                .map(|&(t, b)| (t, b.round()))
                .collect::<Vec<_>>(),
            vec![(0., 120.), (4., 80.), (8., 140.)]
        );
        assert_eq!(m.parts[0].notes, vec![(9., 1., 60, 100)]);
    }

    #[test]
    fn programs_pick_our_instruments() {
        let part = |program: u8, drums: bool| Part {
            program: Some(program),
            drums,
            ..Default::default()
        };
        assert_eq!(choose(&part(0, true), true), Choice::Ely("udar", ""));
        assert_eq!(choose(&part(40, false), true), Choice::Orfey("SViolinVib"));
        assert_eq!(choose(&part(40, false), false), Choice::Gm("скрипка"));
        assert_eq!(choose(&part(73, false), true), Choice::Orfey("FluteSusVib"));
        assert_eq!(
            choose(&part(25, false), true),
            Choice::Ely("ansambl", "Nylon · Ribbon")
        );
        assert_eq!(
            choose(&part(90, false), false),
            Choice::Ely("sylph", "Cloud Pad · Tide")
        );
    }

    #[test]
    fn every_factory_program_resolves() {
        for program in 0..=127 {
            let part = Part {
                program: Some(program),
                ..Default::default()
            };
            if let Choice::Ely(id, prefix) = choose(&part, false) {
                assert!(
                    crate::daw::forge::presets::of(id)
                        .iter()
                        .any(|(name, _)| name.starts_with(prefix)),
                    "{program}: {id}/{prefix}"
                );
            }
        }
    }

    #[test]
    fn rejects_garbage() {
        assert!(parse(b"RIFF....").is_err());
    }
}
