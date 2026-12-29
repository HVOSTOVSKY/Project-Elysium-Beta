//! Vcsl — DAW.
use std::collections::BTreeMap;
use std::path::{Path, PathBuf};

#[derive(Clone, Debug, PartialEq)]
pub struct Sample {
    pub path: PathBuf,
    pub note: Option<u8>,
    pub rank: i32,
    pub rr: u32,
    pub stem: String,
}

fn dyn_rank(t: &str) -> Option<i32> {
    let low = t.to_ascii_lowercase();
    let word = match low.as_str() {
        "ppp" => 1,
        "pp" => 2,
        "p" => 3,
        "mp" => 4,
        "mf" => 5,
        "f" => 6,
        "ff" => 7,
        "fff" => 8,
        "soft" => 2,
        "med" | "medium" => 5,
        "loud" | "hard" => 7,
        _ => 0,
    };
    if word > 0 {
        return Some(word);
    }
    for pre in ["vl", "vel", "v"] {
        if let Some(n) = low.strip_prefix(pre) {
            if let Ok(n) = n.parse::<i32>() {
                return Some(n);
            }
        }
    }
    None
}

fn rr_of(t: &str) -> Option<u32> {
    let low = t.to_ascii_lowercase();
    for pre in ["rr", "var", "take"] {
        if let Some(n) = low.strip_prefix(pre) {
            if let Ok(n) = n.parse::<u32>() {
                return Some(n);
            }
        }
    }

    (t.len() >= 2 && t.chars().all(|c| c.is_ascii_digit()))
        .then(|| t.parse().ok())
        .flatten()
}

fn note_of(t: &str) -> Option<u8> {
    let b = t.as_bytes();
    if b.is_empty() || !(b'A'..=b'G').contains(&b[0].to_ascii_uppercase()) || b.len() > 4 {
        return None;
    }
    let rest = &t[1..];
    let rest = rest
        .strip_prefix('#')
        .or_else(|| rest.strip_prefix('b'))
        .unwrap_or(rest);
    if rest.is_empty()
        || !rest
            .trim_start_matches('-')
            .chars()
            .all(|c| c.is_ascii_digit())
    {
        return None;
    }
    super::multi::note(t)
}

pub fn parse_name(path: &Path) -> Sample {
    let name = path
        .file_stem()
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_default();
    let (mut note, mut rank, mut rr) = (None, 0, 0);
    let mut stem = Vec::new();
    for (i, t) in name.split(['_', ' ']).filter(|t| !t.is_empty()).enumerate() {
        if let Some(n) = note_of(t) {
            note = Some(n);
        } else if let Some(r) = dyn_rank(t) {
            rank = r;
        } else if let Some(r) = rr_of(t) {
            rr = r;
        } else if i > 0
            && !(t.len() > 1 && t.starts_with('k') && t[1..].chars().all(|c| c.is_ascii_digit()))
        {
            stem.push(t.to_string());
        }
    }
    Sample {
        path: path.to_path_buf(),
        note,
        rank,
        rr,
        stem: stem.join(" "),
    }
}

pub fn build(main: &[Sample], release: &[Sample]) -> String {
    let pitched = main.iter().filter(|s| s.note.is_some()).count() * 2 > main.len();
    let mut out = format!("{MARKER}\n<control>\n<global> ampeg_release=0.35\n");
    let region = |s: &Sample, out: &mut String, extra: &str| {
        out.push_str(&format!("<region> sample={} {extra}\n", s.path.display()));
    };
    if pitched {
        let mut count: BTreeMap<&str, usize> = BTreeMap::new();
        for s in main.iter().filter(|s| s.note.is_some()) {
            *count.entry(s.stem.as_str()).or_default() += 1;
        }
        let stem = count
            .iter()
            .max_by_key(|(_, n)| **n)
            .map(|(s, _)| s.to_string())
            .unwrap_or_default();
        let mine: Vec<&Sample> = main
            .iter()
            .filter(|s| s.note.is_some() && s.stem == stem)
            .collect();
        let rel: Vec<&Sample> = release.iter().filter(|s| s.note.is_some()).collect();
        let write = |list: &[&Sample], out: &mut String, trigger: &str| {
            let mut notes: Vec<u8> = list.iter().filter_map(|s| s.note).collect();
            notes.sort_unstable();
            notes.dedup();
            for (ni, &n) in notes.iter().enumerate() {
                let lo = if ni == 0 {
                    0
                } else {
                    (notes[ni - 1] as u16 + n as u16) / 2 + 1
                };
                let hi = if ni + 1 == notes.len() {
                    127
                } else {
                    (n as u16 + notes[ni + 1] as u16) / 2
                };

                let mut ranks: Vec<i32> = list
                    .iter()
                    .filter(|s| s.note == Some(n))
                    .map(|s| s.rank)
                    .collect();
                ranks.sort_unstable();
                ranks.dedup();
                for (ri, &r) in ranks.iter().enumerate() {
                    let lv = (ri * 128 / ranks.len()) as u16;
                    let hv = ((ri + 1) * 128 / ranks.len()) as u16 - 1;
                    let mut takes: Vec<&&Sample> = list
                        .iter()
                        .filter(|s| s.note == Some(n) && s.rank == r)
                        .collect();
                    takes.sort_by_key(|s| s.rr);
                    for (ti, s) in takes.iter().enumerate() {
                        let seq = if takes.len() > 1 {
                            format!("seq_length={} seq_position={}", takes.len(), ti + 1)
                        } else {
                            String::new()
                        };
                        region(
                            s,
                            out,
                            &format!(
                                "lokey={lo} hikey={hi} pitch_keycenter={n} lovel={lv} hivel={hv} {seq} {trigger}"
                            ),
                        );
                    }
                }
            }
        };
        write(&mine, &mut out, "");
        if !rel.is_empty() {
            out.push_str("<group> trigger=release volume=-6\n");
            write(&rel, &mut out, "");
        }
    } else {
        let mut kinds: Vec<String> = main.iter().map(|s| s.stem.clone()).collect();
        kinds.sort();
        kinds.dedup();
        out.push_str("<group> loop_mode=one_shot pitch_keytrack=0\n");
        for (ki, kind) in kinds.iter().enumerate() {
            let key = 36 + ki as u32;
            let list: Vec<&Sample> = main.iter().filter(|s| &s.stem == kind).collect();
            let mut ranks: Vec<i32> = list.iter().map(|s| s.rank).collect();
            ranks.sort_unstable();
            ranks.dedup();
            for (ri, &r) in ranks.iter().enumerate() {
                let lv = (ri * 128 / ranks.len()) as u16;
                let hv = ((ri + 1) * 128 / ranks.len()) as u16 - 1;
                let mut takes: Vec<&&Sample> = list.iter().filter(|s| s.rank == r).collect();
                takes.sort_by_key(|s| s.rr);
                for (ti, s) in takes.iter().enumerate() {
                    let seq = if takes.len() > 1 {
                        format!("seq_length={} seq_position={}", takes.len(), ti + 1)
                    } else {
                        String::new()
                    };
                    region(
                        s,
                        &mut out,
                        &format!("key={key} pitch_keycenter={key} lovel={lv} hivel={hv} {seq}"),
                    );
                }
            }
        }
    }
    out
}

fn wavs(dir: &Path) -> Vec<PathBuf> {
    let mut v: Vec<PathBuf> = std::fs::read_dir(dir)
        .into_iter()
        .flatten()
        .flatten()
        .map(|e| e.path())
        .filter(|p| {
            p.extension()
                .is_some_and(|e| e.eq_ignore_ascii_case("wav") || e.eq_ignore_ascii_case("flac"))
        })
        .collect();
    v.sort();
    v
}

pub const MARKER: &str = "// Орфей: разметка VCSL по именам файлов (forge/vcsl.rs)";

fn is_release(name: &str) -> bool {
    let l = name.to_ascii_lowercase();
    l == "rel" || l == "release" || l == "releases" || l.ends_with("rel")
}

fn is_noise(name: &str) -> bool {
    let l = name.to_ascii_lowercase();
    l == "pedal" || l.contains("blower") || l.contains("noise")
}

fn leaves(dir: &Path) -> Vec<(Vec<String>, PathBuf)> {
    let mut out = Vec::new();
    let mut stack = vec![(Vec::<String>::new(), dir.to_path_buf())];
    while let Some((parts, d)) = stack.pop() {
        if !wavs(&d).is_empty() {
            out.push((parts.clone(), d.clone()));
        }
        let mut subs: Vec<PathBuf> = std::fs::read_dir(&d)
            .into_iter()
            .flatten()
            .flatten()
            .map(|e| e.path())
            .filter(|p| p.is_dir())
            .collect();
        subs.sort();
        for sd in subs {
            let n = sd
                .file_name()
                .map(|x| x.to_string_lossy().to_string())
                .unwrap_or_default();
            if n.starts_with('.') {
                continue;
            }
            let mut p = parts.clone();
            p.push(n);
            stack.push((p, sd));
        }
    }
    out.sort();
    out
}

fn pair_key(parts: &[String]) -> Vec<String> {
    parts
        .iter()
        .filter(|c| !is_release(c) && !c.eq_ignore_ascii_case("sustains"))
        .cloned()
        .collect()
}

pub fn plan(inst: &Path) -> Vec<(String, Vec<PathBuf>, Vec<PathBuf>)> {
    let title = inst
        .file_name()
        .map(|s| s.to_string_lossy().replace(',', ""))
        .unwrap_or_default();
    let all = leaves(inst);
    let usable = |parts: &Vec<String>| !parts.iter().any(|c| is_noise(c));
    let (rel, sus): (Vec<_>, Vec<_>) = all
        .into_iter()
        .filter(|(p, _)| usable(p))
        .partition(|(p, _)| p.iter().any(|c| is_release(c)));

    let sus: Vec<_> = if sus.len() > 1 {
        sus.into_iter()
            .filter(|(p, d)| {
                let f = wavs(d);
                !p.is_empty()
                    || !(f.iter().all(|x| is_noise(&x.to_string_lossy()))
                        || (f.len() == 1 && parse_name(&f[0]).note.is_none()))
            })
            .collect()
    } else {
        sus
    };
    let single = sus.len() == 1;
    sus.iter()
        .map(|(parts, d)| {
            let art: Vec<&str> = parts
                .iter()
                .filter(|c| !c.eq_ignore_ascii_case("sustains"))
                .map(String::as_str)
                .collect();
            let name = if single || art.is_empty() {
                title.clone()
            } else {
                format!("{title} - {}", art.join(" "))
            };
            let key = pair_key(parts);
            let releases: Vec<PathBuf> = rel
                .iter()
                .filter(|(rp, _)| {
                    let k = pair_key(rp);
                    k.is_empty() || k == key
                })
                .flat_map(|(_, rd)| wavs(rd))
                .collect();
            (name, wavs(d), releases)
        })
        .collect()
}

pub fn generate(root: &Path) -> usize {
    let mut made = 0;
    let mut want = std::collections::HashSet::new();
    let sub = |d: &Path| -> Vec<PathBuf> {
        let mut v: Vec<PathBuf> = std::fs::read_dir(d)
            .into_iter()
            .flatten()
            .flatten()
            .map(|e| e.path())
            .filter(|p| {
                p.is_dir()
                    && !p
                        .file_name()
                        .is_some_and(|n| n.to_string_lossy().starts_with('.') || n == "Assets")
            })
            .collect();
        v.sort();
        v
    };
    for family in sub(root) {
        for category in sub(&family) {
            for inst in sub(&category) {
                for (name, files, rel) in plan(&inst) {
                    let out = inst.join(format!("{}.sfz", name.replace(['/', ','], "")));
                    want.insert(out.clone());
                    let old = std::fs::read_to_string(&out).ok();
                    if old.as_deref().is_some_and(|t| !t.starts_with(MARKER)) {
                        continue;
                    }
                    let main: Vec<Sample> = files.iter().map(|p| parse_name(p)).collect();
                    let release: Vec<Sample> = rel.iter().map(|p| parse_name(p)).collect();
                    let text = build(&main, &release);
                    if old.as_deref() != Some(text.as_str()) && std::fs::write(&out, text).is_ok() {
                        made += 1;
                    }
                }
            }
        }
    }

    let mut stack = vec![root.to_path_buf()];
    while let Some(d) = stack.pop() {
        for e in std::fs::read_dir(&d).into_iter().flatten().flatten() {
            let p = e.path();
            if p.is_dir() {
                stack.push(p);
            } else if p.extension().is_some_and(|x| x == "sfz")
                && !want.contains(&p)
                && std::fs::read_to_string(&p).is_ok_and(|t| t.starts_with(MARKER))
            {
                let _ = std::fs::remove_file(&p);
            }
        }
    }
    made
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn names_parse() {
        let s = parse_name(Path::new("/x/JHPiano_Sus_Close_A#0_vl2_rr1.wav"));
        assert_eq!(
            (s.note, s.rank, s.rr, s.stem.as_str()),
            (Some(22), 2, 1, "Sus Close")
        );
        let k = parse_name(Path::new("/x/Mbira6_Normal_MainSpirit_B2_k8_vl3_rr2.wav"));
        assert_eq!(
            (k.note, k.rank, k.rr, k.stem.as_str()),
            (Some(47), 3, 2, "Normal MainSpirit")
        );
        let c = parse_name(Path::new("/x/Cajon_hit1_fff_rr2.wav"));
        assert_eq!(
            (c.note, c.rank, c.rr, c.stem.as_str()),
            (None, 8, 2, "hit1")
        );
        let m = parse_name(Path::new("/x/Marimba_hit_Outrigger_B2_loud_01.wav"));
        assert_eq!((m.note, m.rank, m.rr), (Some(47), 7, 1));
    }

    #[test]
    fn pitched_zones_split_between_notes_and_layers() {
        let files = [
            "P_C4_vl1.wav",
            "P_C4_vl2.wav",
            "P_E4_vl1.wav",
            "P_E4_vl2.wav",
            "P_Far_C4_vl1.wav",
        ];
        let main: Vec<Sample> = files.iter().map(|f| parse_name(Path::new(f))).collect();
        let sfz = build(&main, &[]);
        let regions: Vec<_> = sfz.matches("<region>").collect();
        assert_eq!(regions.len(), 4, "второй микрофон не наслаивается:\n{sfz}");
        assert!(
            sfz.contains("lokey=0 hikey=62 pitch_keycenter=60 lovel=0 hivel=63"),
            "{sfz}"
        );
        assert!(
            sfz.contains("lokey=63 hikey=127 pitch_keycenter=64 lovel=64 hivel=127"),
            "{sfz}"
        );
    }

    #[test]
    fn plan_names_articulations_and_pairs_releases() {
        let root = std::env::temp_dir().join(format!("vcsl-plan-{}", std::process::id()));
        let touch = |rel: &str| {
            let p = root.join(rel);
            std::fs::create_dir_all(p.parent().unwrap()).unwrap();
            std::fs::write(p, b"").unwrap();
        };
        touch("Oc/Sustains/Sus/Oc_Sus_C4.wav");
        touch("Oc/Sustains/SusVib/Oc_SusVib_C4.wav");
        touch("Oc/Releases/Sus/Oc_RelSus_C4.wav");
        touch("Oc/Releases/SusVib/Oc_RelVib_C4.wav");
        touch("St/Sus/St_C4.wav");
        touch("St/NoSus/St_C4.wav");
        touch("St/Rel/St_rel_C4.wav");
        touch("St/Pedal/On/pedal_on.wav");
        touch("Org/Rode_Blower.wav");
        touch("Org/Loud/Org_C3.wav");
        touch("Org/Quiet/Org_C3.wav");
        touch("Agogo/Agogo_hi_f.wav");
        touch("Agogo/Agogo_lo_f.wav");
        touch("Agogo/Legacy/agogo_old.wav");
        let names = |d: &str| {
            plan(&root.join(d))
                .into_iter()
                .map(|(n, _, r)| (n, r.len()))
                .collect::<Vec<_>>()
        };
        assert_eq!(
            names("Oc"),
            vec![("Oc - Sus".into(), 1), ("Oc - SusVib".into(), 1)],
            "отпускание — своей артикуляции"
        );
        assert_eq!(
            names("St"),
            vec![("St - NoSus".into(), 1), ("St - Sus".into(), 1)],
            "общее Rel — обоим, педаль — не инструмент"
        );
        assert_eq!(
            names("Org"),
            vec![("Org - Loud".into(), 0), ("Org - Quiet".into(), 0)],
            "мотор органа — не инструмент"
        );
        assert_eq!(
            names("Agogo"),
            vec![("Agogo".into(), 0), ("Agogo - Legacy".into(), 0)]
        );
        let _ = std::fs::remove_dir_all(&root);
    }

    #[test]
    fn velocity_layers_are_per_note() {
        let files = [
            "B_C4_pp.wav",
            "B_C4_f.wav",
            "B_D4_pp.wav",
            "B_D4_ff.wav",
            "B_E4_fff.wav",
        ];
        let main: Vec<Sample> = files.iter().map(|f| parse_name(Path::new(f))).collect();
        let sfz = build(&main, &[]);
        assert!(
            sfz.contains("B_C4_f.wav lokey=0 hikey=61 pitch_keycenter=60 lovel=64 hivel=127"),
            "{sfz}"
        );
        assert!(
            sfz.contains("B_D4_ff.wav lokey=62 hikey=63 pitch_keycenter=62 lovel=64 hivel=127"),
            "{sfz}"
        );
        assert!(
            sfz.contains("B_E4_fff.wav lokey=64 hikey=127 pitch_keycenter=64 lovel=0 hivel=127"),
            "{sfz}"
        );
    }

    #[test]
    fn percussion_gets_one_key_per_hit() {
        let files = [
            "Cajon_hit1_f_rr1.wav",
            "Cajon_hit1_f_rr2.wav",
            "Cajon_slap_f_rr1.wav",
        ];
        let main: Vec<Sample> = files.iter().map(|f| parse_name(Path::new(f))).collect();
        let sfz = build(&main, &[]);
        assert!(sfz.contains("loop_mode=one_shot pitch_keytrack=0"));
        assert!(sfz.contains("key=36") && sfz.contains("key=37"), "{sfz}");
        assert!(sfz.contains("seq_length=2 seq_position=2"), "{sfz}");
    }
}
