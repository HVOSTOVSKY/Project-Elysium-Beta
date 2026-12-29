# Optional DAW samples

[English](guide.md#vcsl) · [Русский](guide.ru.md#vcsl) · [日本語](guide.ja.md#vcsl) · [中文](guide.zh.md#vcsl)

The preview prepares a VCSL library for the DAW. The Linux workstation and the headless renderer can use the same samples. The Python core and the optional modules never download samples on startup.

## Starter samples

Choose **Обновить библиотеку сэмплов** (Refresh sample library) in Euterpe to build the starter set. You can begin with five synthesized drums and add VCSL or Swirly Drums later. Refresh again after installing a library. This fills missing WAV files and preserves existing recordings, edits and source notes. If you delete a starter WAV, the next refresh can restore it from the available sources.

The desktop and the standalone audio renderer share the same generator. Each looks for `VCSL` and `karoryfer.swirly-drums/Samples` beside the configured orchestra, typically under `music/libraries`. If a category has no WAV files there, the generator checks the same subdirectory under `music/samples` in the current profile. Swirly Drums is supplied separately. Refresh works offline.

For a headless refresh, run `elysium-desktop --refresh-samples` or `ely-studio --refresh-samples` with the same profile. Each prints the number of new files. Zero means no files were added.

## Install through the catalog

The installed `ely-modules` command supports [selecting VCSL](catalog.md#add-optional-daw-samples) without a source checkout when the release offers it. An ordinary plugin installation never downloads library metadata or samples.

## Install from the source tree

Install the preview core in a virtual environment and run these commands from the project root. Use the same ELY_HOME value as the rest of the preview. The first command prints the destination and size without downloading anything.

```sh
python tools/install_vcsl.py
python tools/install_vcsl.py --download
python tools/install_vcsl.py --verify
```

For an offline installation, replace the download command with one of the following. Supply the root of a matching library or the original compressed tar archive.

```sh
python tools/install_vcsl.py --source "path/to/VCSL"
python tools/install_vcsl.py --source "path/to/VCSL.tar.gz"
```

Keep at least 6.2 GB free on the profile volume. The installer streams the compressed archive into a temporary directory on that volume. It checks each listed file by size and SHA-256, writes 165 SFZ maps with relative sample paths, then moves the directory into `music/samples/VCSL` under your profile. An existing library is left untouched. Verification reads all samples and compares the mappings with the shipped versions. Downloads do not resume after interruption.

## Source and contents

The pinned [Versilian Community Sample Library revision](https://github.com/sgossner/VCSL/tree/c1ea7bcc3c7309650ab0da9d15c9cd1fbc4a4c7e) contains a [CC0 1.0 license](https://github.com/sgossner/VCSL/blob/c1ea7bcc3c7309650ab0da9d15c9cd1fbc4a4c7e/LICENSE). The installer copies 4,231 WAV files and LICENSE. Demo recordings, artwork, scripts and pre-existing local maps are excluded. The source tree contains only the [file index](../resources/daw/vcsl/files.json) and [instrument maps](../resources/daw/vcsl/instruments.json). Mapping data comes from the DAW's note, velocity and articulation rules.

Testing so far covers Linux, a matching local library and a streamed test archive. Audio playback, full upstream download and native Windows and macOS installations still need verification.
