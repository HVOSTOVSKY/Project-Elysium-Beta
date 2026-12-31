# Project Elysium 0.9.0 · Public beta 3

[English](README.md#install) · [Русский](README.ru.md#install) · [日本語](README.ja.md#install) · [中文](README.zh.md#install)

**A comic can now outgrow its first 24 panels.** Open **Imagine → Comics** on the desktop or in the owner's Telegram Mini App. Give Eliza an idea or a script, edit the storyboard and choose an installed image model. Add chapters to the same book and export them together. Each chapter holds 1–24 panels.

In episode 78 of *One More Fix*, the cat is still in the tree when Khvost runs out of panels. Turn to page 86 in [English](docs/elysium-comics.en.pdf#page=86), [Russian](docs/elysium-comics.ru.pdf#page=86), [Japanese](docs/elysium-comics.ja.pdf#page=86) or [Simplified Chinese](docs/elysium-comics.zh.pdf#page=86). See the [Imagine Comics guide](docs/imagine-comics.md) to try the same workflow.

## Changes since beta 2

- **Imagine** prepares prompts in the background. The desktop and Mini App can check the same request again after a connection drops. Long ideas remain editable. Civitai downloads use the active profile. Imagine now includes the DDRK Omega sampler with Best Arc for compatible models. MOSS and Qwen Image 2.1 can use character references across scenes. Results still depend on the model.
- **3D Studio** has separate controls for shape and detail and checks the exported mesh. Compare settings with the same input before committing to a longer render.
- **Euterpe** reuses waveform previews when editing notes and keeps the latest confirmed save revision. Frozen tracks resolve inside the active profile, and a late render cannot overwrite another project.
- **Eliza** can draw on personal principles in a linked owner conversation. Quiet periods and learning use that conversation only when sharing is enabled. Lesson recovery checks which conversation supplied the evidence.
- **Game Master** checks the history before undoing a turn, keeps unreadable campaigns in the list and accounts for interest and payments in game-time order.
- **Profiles and media** retain more project links after a move. Voice recording failures preserve existing takes, and the installer can reuse more local engines and nested model libraries.

## Install or update

This Linux beta was developed on CachyOS with an RTX 2070. Other hardware, Linux distributions, Windows and macOS need independent testing. Large models require separate downloads. Back up your profile and projects before updating. [Install from Git](README.md#install) or use the release files below.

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

### Existing installations

Stop Elysium and open the new source directory. Replace the example profile path with your existing installation directory. Preview the update before applying it.

```sh
python3 install.py --home ./ely-profile --update --dry-run
python3 install.py --home ./ely-profile --update
```

If you use the workstation, include `--workstation-binary ../linux-x86_64/elysium-desktop` in both commands to update the desktop too. Without that option, an installed binary stays in place. See [update and recovery](docs/setup.md#update-or-recover-an-installed-profile).

## What to test

Try a second chapter, reopen a prompt after a connection drop, or undo a turn in a copy of a campaign. Include your OS, hardware, model family, steps and expected result in a [compatibility report](https://github.com/HVOSTOVSKY/Project-Elysium-Beta/issues/new?template=compatibility.md). Remove tokens, personal paths and private content.

The [code license](LICENSE) and separate terms for the [avatar](resources/eliza/avatar/LICENSE) and [voice](plugins/tts/voices/LICENSE) apply.
