//! Refresh the sample browser from an isolated command-line profile.
#![cfg(feature = "audio")]

use std::process::Command;

#[test]
fn refresh_late_samples_from_cli() {
    let root = std::env::temp_dir().join(format!("ely-refresh-{}", std::process::id()));
    std::fs::create_dir(&root).unwrap();
    let refresh = || {
        let output = Command::new(env!("CARGO_BIN_EXE_ely-studio"))
            .arg("--refresh-samples")
            .env("ELY_HOME", &root)
            .output()
            .unwrap();
        assert!(
            output.status.success(),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
        String::from_utf8(output.stdout)
            .unwrap()
            .trim()
            .parse::<usize>()
            .unwrap()
    };
    assert_eq!(refresh(), 5);
    let samples = root.join("music/samples");
    let original = samples.join("Стартовый набор/808 и суб/808 короткая.wav");
    let clap = samples.join("VCSL/Idiophones/Struck Idiophones/Claps/clap.wav");
    std::fs::create_dir_all(clap.parent().unwrap()).unwrap();
    std::fs::copy(&original, &clap).unwrap();
    let kick = samples.join("karoryfer.swirly-drums/Samples/kick_buzz");
    std::fs::create_dir_all(&kick).unwrap();
    std::fs::copy(&original, kick.join("kick_vl10_rr1.wav")).unwrap();
    assert_eq!(refresh(), 2);
    assert_eq!(refresh(), 0);
    assert!(samples.join("Стартовый набор/Хлопки/Хлопок.wav").is_file());
    assert!(
        samples
            .join("Стартовый набор/Бочки/Бочка живая (сильно).wav")
            .is_file()
    );
    std::fs::remove_dir_all(&root).unwrap();
}
