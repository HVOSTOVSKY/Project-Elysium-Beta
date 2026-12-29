# Project Elysium 0.9.0 · Public beta 1

[English](README.md#install) · [Русский](README.ru.md#install) · [日本語](README.ja.md#install) · [中文](README.zh.md#install)

This beta is intended for testing on Linux. Development and hardware testing take place on CachyOS with an RTX 2070. Other Linux distributions, Windows and macOS still need independent testing.

## Try it

1. Download `elysium-public-source.tar.gz` and `SHA256SUMS` from the same release. On Linux run `sha256sum --ignore-missing -c SHA256SUMS` in the download directory. Check for an OK result for the file you intend to use.
2. Extract the archive, enter `elysium-public` and run `python3 install.py --locale en`. Choose a new profile outside the checkout. Keep any existing profile and projects backed up.
3. Start with the web client and a model you can already reach. The assistant requires a local model server or a configured provider. Review selected downloads and disk requirements before confirming. Model weights are separate.
4. In the new profile run `python3 run.py plugins`, then `python3 run.py`. Keep the private chat link to yourself.
5. Add studios one at a time. The optional `elysium-modules.zip` contains the module catalog and packages. You do not need to extract it over your profile.

## What to test

- Reopen a conversation, check saved preferences and try a task with a clear end condition.
- For Imagine, check that the configured ComfyUI installation and libraries on other drives are recognized. The engine directory is separate from the model search paths.
- In GM, create your own campaign, save, restart, and resume. Report any duplicate turns or lost choices, especially after a connection interruption.
- Use copies of projects for editing and export tests. Irida is a preview.

Please include your OS, hardware, Python version, selected modules and reproduction steps in a [compatibility report](https://github.com/HVOSTOVSKY/Project-Elysium-Beta/issues/new?template=compatibility.md). Remove tokens, personal paths, private conversations and account identifiers.

The [code license](LICENSE) and the terms for the [avatar](resources/eliza/avatar/LICENSE) and [voice](plugins/tts/voices/LICENSE) apply separately.
