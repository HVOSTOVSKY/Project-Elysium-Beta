# Creative studios

[English](guide.md#studios) · [Русский](guide.ru.md#studios) · [日本語](guide.ja.md#studios) · [中文](guide.zh.md#studios)

For the graphical editor, follow the [Linux workstation setup](setup.md#linux-workstation). Choose `studios` to include the music, design and video modules together. The editor reads Forge banks from the same binary used for native renders. User patches are saved under `music/presets-forge`. Serum 2 import requires cbor2 and Zstandard support. External resources and unsupported synthesis settings can affect playback. Review the import report before replacing an existing patch.

The catalog also offers independent packages. Follow the [local catalog setup](catalog.md#try-a-local-release) to create the profile and set the shell variables. In that shell, select the names you want. For example, install music alone from the repository root.

```sh
python -m pip install '.[music]'
ely-modules "$catalog" music --sha256 "$digest"
ely-preview plugins
```

The Python extra installs NumPy for audio processing. The music ZIP includes eight Faust instruments and their shared library. Use the [VCSL option](catalog.md#add-optional-daw-samples) to add sample instruments. Standard MIDI sounds in the native renderer require a separately obtained GeneralUser-GS.sf2 under the profile's music/soundfonts directory.

Choose design for briefs, editable documents and layout operations. The optional native renderer creates PNG previews. HTML slides need a separate presentation template library and browser setup.

Choose video for the editing backend. Its Python API supports cuts, timelines and export with FFmpeg and ffprobe on PATH. Use the video_edit chat tool with files under video/import in your profile. For the graphical timeline, choose the Linux workstation instead of installing just the ZIP. Video generation, upscaling, stem separation and external instrument hosts require separate runtimes and model files. Installing the ZIP does not fetch them.

## Reproduce the Last Train sketch

Select `workstation` and `studios`, or use `--channels web --add studios --native --fetch` for the separate command-line renderer. Both builds compile the [same Forge engine and factory banks](../desktop/app/src/daw/forge). Keep the source tree together when building. The installer checks for Pillow when design is selected.

In the owner profile ask Eliza for a sketch named **Last Train** with style `pulse`, 134 BPM, seed `23` and video enabled. Leave the picture prompt, reference and narration empty. This example uses an eight-bar arrangement, a procedural cover and a timeline made from cover variations. It needs no external model for these assets. Check the job with `studio_sketch_status` and the returned ID. The project is saved separately so an open edit stays in place. Look under `music/renders`, `design/docs` and `video/exports` in the profile.

## Native rendering on Linux

Use the full source tree with Rust supporting edition 2024, Cargo, pkg-config, ALSA development headers and system fonts. The audio engine reads the shared instrument definitions at compile time. From the repository root run

```sh
cargo build --locked --manifest-path native/studio/Cargo.toml
export ELY_STUDIO="$PWD/native/studio/target/debug/ely-studio"
python tools/check_studio.py
```

The check generates a disposable score and document, verifies non-silent stereo audio and renders the same preview twice. To build one engine, append `--no-default-features --features audio` or `--no-default-features --features design` to the build command. The combined check needs both features. To render trusted projects, choose fresh output paths.

```sh
"$ELY_STUDIO" --render-daw mix.wav < piece.json
"$ELY_STUDIO" --render-design doc.json preview.png
```

For Python projects containing raw track notes, use the music module's native.render helper to convert notes to the sequencer format before export. Use trusted local files and plugins only. Native VST hosting still uses Linux libraries. Windows and macOS native builds remain unverified.
