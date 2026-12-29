//! Command line renderer for studio projects.
use std::path::Path;

fn run() -> Result<(), String> {
    let args: Vec<_> = std::env::args_os().skip(1).collect();
    match args.as_slice() {
        [help] if help == "--help" => {
            #[cfg(feature = "audio")]
            println!(
                "ely-studio --render-daw output.wav < project.json\nely-studio --forge-catalog\nely-studio --refresh-samples"
            );
            #[cfg(feature = "design")]
            println!(
                "ely-studio --render-design doc.json output.png\nely-studio --dz-render doc.json output.png scale"
            );
            Ok(())
        }
        #[cfg(feature = "audio")]
        [cmd] if cmd == "--refresh-samples" => {
            println!("{}", ely_studio::daw::starter::build(false)?);
            Ok(())
        }
        #[cfg(feature = "audio")]
        [cmd] if cmd == "--forge-catalog" => {
            println!("{}", ely_studio::daw::voice::forge_catalog());
            Ok(())
        }
        #[cfg(feature = "design")]
        [cmd, input, output, scale] if cmd == "--dz-render" && !Path::new(output).exists() => {
            let factor = scale
                .to_str()
                .and_then(|value| value.parse::<f32>().ok())
                .filter(|value| (0.05..=4.0).contains(value))
                .ok_or("Invalid scale")?;
            ely_studio::design::render::png_file(Path::new(input), Path::new(output), factor)
        }
        #[cfg(feature = "audio")]
        [cmd, output] if cmd == "--render-daw" && !Path::new(output).exists() => {
            ely_studio::daw::render_stdin(Path::new(output))
        }
        #[cfg(feature = "design")]
        [cmd, input, output] if cmd == "--render-design" && !Path::new(output).exists() => {
            ely_studio::design::render::png_file(Path::new(input), Path::new(output), 1.0)
        }
        _ => Err("Check enabled features, arguments and output path. See --help.".into()),
    }
}

fn main() {
    if let Err(message) = run() {
        eprintln!("{message}");
        std::process::exit(1);
    }
}
