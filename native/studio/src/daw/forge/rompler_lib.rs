//! Rompler lib — DAW.
type Kv = Vec<(String, f32)>;

const LIST: &[(&str, &str)] = &[
    ("Струнные", "ViolinEnsSusVib"),
    ("Струнные", "ViolinEnsSusVib-Quiet"),
    ("Струнные", "ViolinEns-KS"),
    ("Струнные", "ViolinEnsSpic"),
    ("Струнные", "ViolinEnsPizz"),
    ("Струнные", "ViolinEnsTrem"),
    ("Струнные", "ViolaEnsSusVib"),
    ("Струнные", "ViolaEnsSusVib-Quiet"),
    ("Струнные", "ViolaEns-KS"),
    ("Струнные", "ViolaEnsSpic"),
    ("Струнные", "ViolaEnsPizz"),
    ("Струнные", "ViolaEnsTrem"),
    ("Струнные", "CelloEnsSusVib"),
    ("Струнные", "CelloEnsSusVib-Quiet"),
    ("Струнные", "CelloEns-KS"),
    ("Струнные", "CelloEnsSpic"),
    ("Струнные", "CelloEnsPizz"),
    ("Струнные", "CelloEnsTrem"),
    ("Струнные", "ContrabassSusVB"),
    ("Струнные", "ContrabassSusVB-Quiet"),
    ("Струнные", "ContrabassSusNV"),
    ("Струнные", "Contrabass-KS"),
    ("Струнные", "ContrabassSpic"),
    ("Струнные", "ContrabassPizz"),
    ("Струнные", "ContrabassTrem"),
    ("Струнные", "SViolinVib"),
    ("Струнные", "SViolinVib-Quiet"),
    ("Струнные", "SViolin-KS"),
    ("Струнные", "SViolinSpic"),
    ("Струнные", "SViolinPizz"),
    ("Струнные", "SViolinTrem"),
    ("Деревянные духовые", "FluteSusVib"),
    ("Деревянные духовые", "FluteSusNV"),
    ("Деревянные духовые", "FluteExpVib"),
    ("Деревянные духовые", "Flute-KS"),
    ("Деревянные духовые", "FluteStac"),
    ("Деревянные духовые", "PiccoloSus"),
    ("Деревянные духовые", "PiccoloStac"),
    ("Деревянные духовые", "OboeSusVib"),
    ("Деревянные духовые", "OboeSusNV"),
    ("Деревянные духовые", "OboeStac"),
    ("Деревянные духовые", "ClarinetSus"),
    ("Деревянные духовые", "Clarinet-KS"),
    ("Деревянные духовые", "ClarinetStac"),
    ("Деревянные духовые", "BassoonSus"),
    ("Деревянные духовые", "BassoonVib"),
    ("Деревянные духовые", "BassoonStac"),
    ("Медные", "TrumpetSus"),
    ("Медные", "TrumpetSusVib"),
    ("Медные", "TrumpetStac"),
    ("Медные", "TrumpetStraightMuteSus"),
    ("Медные", "TrumpetHarmonMuteSus"),
    ("Медные", "FHornSus"),
    ("Медные", "FHornStac"),
    ("Медные", "FHornMute"),
    ("Медные", "TromboneSus"),
    ("Медные", "TromboneVib"),
    ("Медные", "TromboneStac"),
    ("Медные", "TubaSus"),
    ("Медные", "Tuba-KS"),
    ("Медные", "TubaStac"),
    ("Клавишные и орган", "UprightPiano"),
    ("Клавишные и орган", "VSUpright1"),
    ("Клавишные и орган", "OrganLoud"),
    ("Клавишные и орган", "OrganQuiet"),
    ("Клавишные и орган", "OrganLoudPedal"),
    ("Клавишные и орган", "OrganQuietPedal"),
    ("Арфа и мелодическая перкуссия", "Harp"),
    ("Арфа и мелодическая перкуссия", "Glockenspiel"),
    ("Арфа и мелодическая перкуссия", "Xylophone"),
    ("Арфа и мелодическая перкуссия", "Marimba"),
    ("Арфа и мелодическая перкуссия", "TubularBells"),
    ("Ударные", "Timpani"),
    ("Ударные", "TimpaniRolls"),
    ("Ударные", "GM-StylePerc"),
];

fn tune(stem: &str) -> Kv {
    let short = ["Stac", "Spic", "Pizz"].iter().any(|a| stem.contains(a));
    let perc = [
        "Timpani",
        "Glockenspiel",
        "Xylophone",
        "Marimba",
        "Tubular",
        "GM-Style",
        "Harp",
        "Piano",
        "Upright",
    ]
    .iter()
    .any(|a| stem.contains(a));

    let width = if ["Contrabass", "Tuba", "Timpani", "GM-Style"]
        .iter()
        .any(|a| stem.contains(a))
    {
        0.15
    } else if stem.starts_with("Violin") || stem.starts_with("Viola") || stem.starts_with("Cello") {
        0.6
    } else {
        0.4
    };
    let mut kv: Kv = vec![
        ("or_inst".into(), super::super::rompler::index_of(stem)),
        ("or_width".into(), width),
        (
            "or_hall".into(),
            if short {
                0.35
            } else if perc {
                0.25
            } else {
                0.2
            },
        ),
        ("or_vel".into(), if perc || short { 0.6 } else { 0.35 }),
        ("_target".into(), -16.0),
    ];

    if !short && !perc && (stem.contains("Sus") || stem.contains("Vib") || stem.contains("Trem")) {
        kv.push(("or_attack".into(), 0.02));
    }
    kv
}

pub fn library() -> Vec<(String, Kv)> {
    use super::super::rompler as r;
    if !r::available() {
        return Vec::new();
    }
    let mut out: Vec<(String, Kv)> = LIST
        .iter()
        .filter(|(_, stem)| {
            r::files()
                .iter()
                .any(|p| p.file_stem().is_some_and(|s| s == *stem))
        })
        .map(|(cat, stem)| (format!("{cat} · {}", r::label(stem)), tune(stem)))
        .collect();

    for (i, path) in r::files().iter().enumerate() {
        let lib = r::library_of(path);
        if lib == "VSCO-2-CE" || lib.is_empty() {
            continue;
        }
        let stem = path
            .file_stem()
            .map(|s| s.to_string_lossy().to_string())
            .unwrap_or_default();
        let pretty = stem
            .replace(['_', '-'], " ")
            .split_whitespace()
            .collect::<Vec<_>>()
            .join(" ");
        let (cat, name) = match lib.as_str() {
            "SalamanderGrandPiano" => (
                "Фортепиано и клавишные".to_string(),
                "Рояль Salamander (Yamaha C5)".to_string(),
            ),
            "GregSullivan.E-Pianos" => (
                "Фортепиано и клавишные".to_string(),
                format!("Электропиано {pretty}"),
            ),

            "karoryfer.swirly-drums" => (
                "Ударные установки".to_string(),
                format!(
                    "Swirly · {pretty}{}",
                    if stem.ends_with(" kit") || stem.ends_with("_kit") {
                        " (большой, грузится ~30 с)"
                    } else {
                        ""
                    }
                ),
            ),
            "VCSL" => {
                let fam = path
                    .strip_prefix(
                        r::library_dir()
                            .parent()
                            .unwrap_or(std::path::Path::new("/")),
                    )
                    .ok()
                    .and_then(|x| x.components().nth(1))
                    .map(|c| c.as_os_str().to_string_lossy().to_string())
                    .unwrap_or_default();
                (format!("VCSL · {}", r::vcsl_family(&fam)), pretty)
            }
            other => (other.to_string(), pretty),
        };
        let drums =
            cat == "Ударные установки" || cat.ends_with("Барабаны") || cat.ends_with("Идиофоны");
        out.push((
            format!("{cat} · {name}"),
            vec![
                ("or_inst".into(), i as f32),
                ("or_width".into(), if drums { 0.2 } else { 0.4 }),
                ("or_hall".into(), if drums { 0.15 } else { 0.2 }),
                ("or_vel".into(), 0.5),
                ("_target".into(), if drums { -24.0 } else { -16.0 }),
            ],
        ));
    }

    let mut seen: std::collections::HashMap<String, usize> = std::collections::HashMap::new();
    for (n, _) in out.iter_mut() {
        let c = seen.entry(n.clone()).or_default();
        *c += 1;
        if *c > 1 {
            n.push_str(&format!(" {c}"));
        }
    }
    out
}
