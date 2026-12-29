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
pub fn library() -> Vec<(String, f32)> {
    use super::super::rompler as r;
    if !r::available() {
        return Vec::new();
    }
    let mut out: Vec<(String, f32)> = LIST
        .iter()
        .filter(|(_, stem)| {
            r::files()
                .iter()
                .any(|p| p.file_stem().is_some_and(|s| s == *stem))
        })
        .map(|(cat, stem)| (format!("{cat} · {}", r::label(stem)), r::index_of(stem)))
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
                let fam = r::relative_library_path(path)
                    .and_then(|x| x.components().nth(1))
                    .map(|c| c.as_os_str().to_string_lossy().to_string())
                    .unwrap_or_default();
                (format!("VCSL · {}", r::vcsl_family(&fam)), pretty)
            }
            other => (other.to_string(), pretty),
        };
        out.push((format!("{cat} · {name}"), i as f32));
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
