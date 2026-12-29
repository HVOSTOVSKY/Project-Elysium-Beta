//! CLI used by the cross-studio sketch worker.
#![cfg(all(feature = "audio", feature = "design"))]

use std::process::Command;

#[test]
fn sketch_catalog() {
    let output = Command::new(env!("CARGO_BIN_EXE_ely-studio"))
        .arg("--forge-catalog")
        .output()
        .unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let catalog: serde_json::Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(catalog.as_object().unwrap().len(), 9);
    assert!(!catalog["orfey"]["params"].as_array().unwrap().is_empty());
    for key in ["sirin", "razlom", "udar", "nyx", "sylph", "kislota"] {
        assert!(!catalog[key]["params"].as_array().unwrap().is_empty());
        assert!(!catalog[key]["presets"].as_object().unwrap().is_empty());
    }
    for (key, family) in [
        ("sirin", "Glass Pluck"),
        ("razlom", "Riddim Block"),
        ("nyx", "Alt Piano"),
    ] {
        assert!(
            catalog[key]["presets"]
                .as_object()
                .unwrap()
                .keys()
                .any(|name| name.split(" · ").next() == Some(family)),
            "Missing {family}"
        );
    }
}

#[test]
fn sketch_cover() {
    let dir = std::env::temp_dir().join(format!("ely-sketch-{}", std::process::id()));
    std::fs::create_dir(&dir).unwrap();
    let doc = dir.join("doc.json");
    let png = dir.join("cover.png");
    std::fs::write(&doc, r#"{"pages":[{"frames":[{"w":160,"h":90}]}]}"#).unwrap();
    let output = Command::new(env!("CARGO_BIN_EXE_ely-studio"))
        .arg("--dz-render")
        .arg(&doc)
        .arg(&png)
        .arg("1")
        .output()
        .unwrap();
    let size = image::image_dimensions(&png);
    std::fs::remove_dir_all(&dir).unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    assert_eq!(size.unwrap(), (160, 90));
}
