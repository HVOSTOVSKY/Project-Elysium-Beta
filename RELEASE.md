# Project Elysium 0.9.0 · Public beta 2

[English](README.md#install) · [Русский](README.ru.md#install) · [日本語](README.ja.md#install) · [中文](README.zh.md#install)

This beta is intended for testing on Linux. Development and hardware testing take place on CachyOS with an RTX 2070. Other Linux distributions, Windows and macOS still need independent testing.

## What changed since beta 1

- **Imagine and Comics** find models in nested libraries, keep track of the selected file and respect an explicit CPU setting for ComfyUI. Comic exports preserve saved pages when an export fails.
- **Eliza** can retry a failed local model launch once if CUDA runs out of memory while preparing the prompt. The retry uses a smaller microbatch. A successful setting stays in memory for that launch configuration until the service restarts. Explicit microbatch settings take priority.
- **Local web chat** can verify the owner of a local connection on Linux. Chat access stays separate from administrative access.
- **Euterpe, Irida and video** use the selected profile for more rendering and recovery operations. Euterpe retains pending edits while disconnected. Video export checks the rendered frames and invalidates stale previews after source changes.
- **GM** protects saved turns against duplicate requests and conflicting edits. Campaign navigation stays available if a saved game fails to open. Long campaigns still need testing.
- The updated collection of 77 comics is available in [English](docs/elysium-comics.en.pdf), [Russian](docs/elysium-comics.ru.pdf), [Japanese](docs/elysium-comics.ja.pdf) and [Simplified Chinese](docs/elysium-comics.zh.pdf).

## Try it

If you use beta 1, back up your profile and projects first. Keep the original installation and try beta 2 in a separate directory. For a Git installation, use the [beta 2 instructions](README.md#install).

1. Download `elysium-public-source.tar.gz` and `SHA256SUMS` from the same release. On Linux run `sha256sum --ignore-missing -c SHA256SUMS` in the download directory. Check for an OK result for the file you intend to use.
2. Extract the archive, enter `elysium-public` and run `python3 install.py --locale en`. Choose a new profile outside the checkout. Keep any existing profile and projects backed up.
3. Start with the web client and a model you can already reach. The assistant requires a local model server or a configured provider. Review selected downloads and disk requirements before confirming. Model weights are separate.
4. In the new profile run `python3 run.py plugins`, then `python3 run.py`. Keep the private chat link to yourself.
5. Add studios one at a time. The optional `elysium-modules.zip` contains the module catalog and packages. You do not need to extract it over your profile.

### Optional desktop for Linux x86_64

The prebuilt workstation requires glibc 2.44 or later and the desktop libraries. Check your version with `ldd --version`. Verify `elysium-desktop-linux-x86_64.tar.gz` against `SHA256SUMS` and extract it next to the source directory. From `elysium-public` run the following command.

```sh
python3 install.py --channels workstation --workstation-binary ../linux-x86_64/elysium-desktop
```

On older systems start with the web client or follow the [local build instructions](docs/setup.md). The desktop archive includes its dependency licenses.

## What to test

- Reopen a conversation, check saved preferences and try a task with a clear end condition.
- For Imagine, check that the configured ComfyUI installation and libraries on other drives are recognized. The engine directory is separate from the model search paths.
- In GM, create your own campaign, save, restart, and resume. Report any duplicate turns or lost choices, especially after a connection interruption.
- Use copies of projects for editing and export tests. Irida is a preview.

Please include your OS, hardware, Python version, selected modules and reproduction steps in a [compatibility report](https://github.com/HVOSTOVSKY/Project-Elysium-Beta/issues/new?template=compatibility.md). Remove tokens, personal paths, private conversations and account identifiers.

The [code license](LICENSE) and the terms for the [avatar](resources/eliza/avatar/LICENSE) and [voice](plugins/tts/voices/LICENSE) apply separately.
