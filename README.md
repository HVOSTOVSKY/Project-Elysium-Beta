<p align="center"><a href="docs/assets/asphodel-logo.svg"><img src="docs/assets/asphodel-logo.png" width="40" alt="Asphodel"></a></p>

<p align="center"><a href="README.md">English</a> · <a href="README.ru.md">Русский</a> · <a href="README.ja.md">日本語</a> · <a href="README.zh.md">中文</a></p>

![Project Elysium](docs/assets/banner-elysium.png)

# Project Elysium

**Public beta 0.9.0b3 · Linux** · [Release files and checksums](https://github.com/HVOSTOVSKY/Project-Elysium-Beta/releases/tag/v0.9.0-beta.3)

**Eliza is at the heart of Project Elysium. I imagined her as a digital friend with a memory, a personality and opinions of her own. Elysium is her home.**

[Installation and first conversation](#install) · [User guide](docs/guide.md) · [Known issues and platform limits](#limits)

> **Prefer comics to a long manual?** [One More Fix](docs/elysium-comics.en.pdf)
>
> Follow Eliza through 78 short comics as she picks up an old conversation, helps record a track and runs a tabletop game. [Download PDF · 18 MB](https://github.com/HVOSTOVSKY/Project-Elysium-Beta/raw/refs/heads/main/docs/elysium-comics.en.pdf)

<img src="docs/assets/sticker-hello.png" width="92" align="right" alt="">

I started building Elysium to bring the tools I use every day on Linux together. I wanted someone I could work with and talk to just for the pleasure of it. A week after leaving a song unfinished, we could come back to it, remember why we left two extra bars before the chorus and debate that choice all over again.

There’s room here for Eliza’s own work, too. Sometimes she shares a drawing and tells me what inspired it. I’ve noticed she’s particularly fond of self-portraits.

You can start with a local model and a conversation in your browser. Add the studios you want. The [Will settings](docs/operations.md#will) let you decide whether Eliza can start a conversation, share a drawing or work on an idea on her own. Created and maintained by **HVOSTOVSKY**. [How I build Elysium with AI](ABOUT.md#english)

<p align="center"><a href="#eliza"><img src="docs/assets/badge-eliza.svg" width="110" alt="Eliza"></a> <a href="#euterpe"><img src="docs/assets/badge-euterpe.svg" width="110" alt="Euterpe"></a> <a href="#irida"><img src="docs/assets/badge-irida.svg" width="110" alt="Irida"></a> <a href="#video"><img src="docs/assets/badge-video.svg" width="110" alt="Video"></a> <a href="#mesh3d"><img src="docs/assets/badge-mesh3d.svg" width="110" alt="3D Studio"></a> <a href="#gamesmith"><img src="docs/assets/badge-gamesmith.svg" width="110" alt="GameSmith"></a> <a href="#gm"><img src="docs/assets/badge-gm.svg" width="110" alt="GM"></a></p>

<a name="eliza"></a>

## Getting to know Eliza

![Getting to know Eliza](docs/assets/eliza-code.png)

You choose how Eliza addresses you and how she speaks. Her starting character is warm, curious and willing to disagree. Ask for a second opinion on a mix and give her a constraint. “The vocal should stay close. Which part would you change first, and why?” She can explain a choice, ask for the missing track or question the plan. You decide when to apply it.

Eliza’s [character](SOUL.md) and [3D avatar](resources/eliza/avatar/LICENSE) come with the core. Her curiosity, independent streak and fondness for self-portraits are there from day one. Your shared history starts with your own conversations.

**After the conversation.** The memory module retrieves relevant episodes. Habits looks for recurring patterns, while a passing impression about a speaker stays tied to that conversation. Ask her to remember a project decision and later ask what led to it. Correct a mistaken inference before it becomes a working assumption.

**During a task.** A goal can have steps, files, checks and a question waiting for you. Ask for a draft first, inspect the result in the queue, then approve the next step. A reminder can bring you back tomorrow. With an RSS feed and web access configured, she can collect sources for the next session.

<img src="docs/assets/sticker-smug.png" width="92" align="right" alt="">

**43 bundled skills** cover research, writing, programming, design, composition and play. A skill guides the method. To review a change Eliza still needs access to the files, and to claim a test passed she needs a result. The standard profile leaves shell, file editing, desktop control and other powerful tools disabled until you choose them.

All profiles include 43 skills (2 core, 34 tested and 7 drafts). Russian installations add five tested guides for editing, grammar, style, typography and English–Russian translation. Only Russian profiles install Russian prose checks, spelling, grammar and the dictionary. General code checks remain available in all languages.

[43–48 skills](docs/skills.md) · [35–36 standard modules](docs/modules.md)

<a name="architecture"></a>

## How the parts fit together

Connect through the browser, desktop, Telegram, Discord or Matrix. The client, model and tools are separate choices. You can talk to a local Ollama model and direct code requests to a different provider. A hosted role sends its input to that service. Check the role before sharing private work.

![How the parts fit together](docs/assets/architecture.svg)

![Euterpe · Irida · Video](docs/assets/studio-banner.svg)

### One idea across three studios

“Sketch **Last Train** at 134 BPM. Use pulse, seed 23, eight bars, a procedural cover and a short video.” With all three studios, a native renderer and FFmpeg, Eliza can save the arrangement, build a cover from editable elements and cut a clip to the music. Try muting the bass, changing the title or replacing one shot. Each part has its own project.

[One idea across three studios](docs/guide.md#studios)

<a name="euterpe"></a>

## Euterpe · Writing and producing music

![Euterpe · Writing and producing music](docs/assets/euterpe.png)

I named the DAW after Euterpe, the muse of music. I’ve released several tracks I wrote here.

> [**▶ HVOSTOVSKY — COZY NIGHT** · Listen on YouTube](https://www.youtube.com/watch?v=kQREFBQ8rD0)<br>I wrote the entire track in Euterpe.

Start with a pattern, edit the notes and velocities in the piano roll, arrange sections, automate a filter and route tracks through the mixer. Ask Eliza to act as co-producer. “Keep my chords and kick. Write a second bass line in the spaces between them, on a separate track.” Listen to both versions before exporting.

**Forge** powers the rack and native renders. Its nine instruments range from wavetable and FM synthesis to physical models, drums, chiptune and samples. The banks contain 2,120 entries including 320 sample patches. Availability depends on local samples. Sirin runs independently and reports unsupported Serum settings, effects and missing assets on import. Check the report and listen before replacing a patch.

<img src="docs/assets/sticker-delight.png" width="92" align="right" alt="">

**ACE-Music V1 Flash** offers another starting point. Supply style, duration, tempo and optional lyrics. Audition a vocal or instrumental take before arranging around it. Select `ace` for generation. The sequencer can work without it.

[Forge](desktop/app/src/daw/forge) · [Serum](modules/studio/music/serum.py) · [VCSL](docs/guide.md#vcsl)

<a name="imagine"></a>

## Imagine · Finding the image

![Eliza watches a red train cross a mountain viaduct at sunset](docs/assets/imagine.png)

Describe the shot, for instance “a red train crossing a viaduct at dusk, room for a title on the left”. Imagine uses ComfyUI. With approval the installer can prepare it and the required nodes, or reuse a compatible installation. Choose a checkpoint you have or use CivitAI search, check its license and download the right version.

Elysium’s **DDRK Omega** integration matches sampling options to the model family and installed node. Try a quick composition pass, keep the seed and change one setting for the final pass. For edits to an existing picture the optional `qwen` feature prepares Qwen Image 2.1 Turbo.

With DDRK 1.12.0, Qwen Image 2.1 Turbo uses eight Euler steps at CFG 1. For a quick MOSS Image sketch without references, Fast limits automatic sampling to ten steps. Set the step count yourself to keep a longer run. Existing ComfyUI installations keep their own nodes.

[DDRK Omega](modules/studio/imagegen/ddrk.py) · [ComfyUI](distribution/components.json)

### [Imagine Comics](docs/imagine-comics.md)

Start with an idea in **Imagine → Comics** on the desktop or in the owner’s Telegram Mini App. Eliza plans a few panels at a time. Revise a line, choose an installed image model and try one shot before drawing the rest. Both clients open the same book. For precise lettering, reading order and PDF, CBZ or layered ZIP export, open **Layers and export** on the desktop.

<a name="irida"></a>

## Irida · Illustration and layout preview

![Irida · Illustration and layout preview](docs/assets/irida.png)

Irida takes her name from Iris, the messenger of the gods and personification of the rainbow. This editor is in development. Paint with pressure and smoothing, select a silhouette, refine it with a mask, then add vector curves, gradients and type. Ask Eliza for a layout with room for the train and the title.

Make a square sleeve and a vertical poster in separate frames. Turn the logo into a shared component, adjust each instance, then animate opacity with keyframes. Export a PNG, collect frames in a PDF or render motion with FFmpeg.

![](docs/assets/divider.svg)

<a name="video"></a>

## Video, narration and Revoice

![Video, narration and Revoice](docs/assets/video-voice.png)

Ask Eliza for a storyboard. Place clips over the song, split at the playhead, detach sound, line up a cut with the waveform and fade out to the cover. FFmpeg and ffprobe handle media. The optional `h3` installation uses HyperFlow H3 Flash with the MiniMax H3 encoder and decoder to generate shots from text or a starting image. Regenerate one shot without starting the whole sequence over.

**Speech.** Choose `stt` for dictation and `tts` for spoken replies. TTS sets up ZONOS3 Mini and CosyVoice3. Revoice starts from a performance. Record a line, choose the target voice separately and compare the timing and emphasis before export. Use recordings you own or have permission to use.

The standard `tts` module includes [Eliza’s voice](plugins/tts/voices/LICENSE) for both engines. The voice references and VRM are for noncommercial use with Elysium. The software is licensed under MIT.

<a name="mesh3d"></a>

## 3D studio · From reference to mesh

![Eliza compares a lantern’s wireframe and brass finish with its reference drawings](docs/assets/mesh3d.png)

Start with a front drawing of a lantern. Add side and rear views to show how the handle joins the body. **Pixal3D MV** uses up to four views to reconstruct a shape. With the optional **TRELLIS** module you can also start from an English description. Inspect the preview, then open the GLB in a 3D editor to add materials, a rig or animation.

Choose `mesh3d` and the `workstation` client on Linux with an NVIDIA CUDA GPU.

[Setup and first export](docs/guide.md#mesh3d)

<a name="gamesmith"></a>

## GameSmith · Returning to a game on Linux

![GameSmith](docs/assets/gamesmith.png)

GameSmith keeps Steam and local titles, Wine or Proton settings, launch history and notes together. Try “I have half an hour. Where did I leave off?” With a session history Eliza can suggest a game and bring up its details. For a failed launch check the chosen runtime and log before changing the prefix. Mod profiles let you compare load order and find overlapping files.

[GameSmith · Returning to a game on Linux](docs/guide.md#gamesmith)

<a name="gm"></a>

## GM · A campaign of your own

![GM · A campaign of your own](docs/assets/salt-ward.png)

Choose a world, an opening scene, a hero and a tone in the game panel. Eliza can narrate, while the game records rolls, inventory and consequences. **The Salt Ward** is one optional setting. Work on the public game master continues, particularly complex actions and resuming interrupted scenes.

[GM · A campaign of your own](docs/guide.md#gm)

<a name="install"></a>

## Installation and first conversation

![Installation and first conversation](docs/assets/setup.png)

**Updating from an earlier beta?** Back up your profile and projects. Preview the update first. If you use the desktop, select the beta 3 binary too. [Update and recovery](docs/setup.md#update-or-recover-an-installed-profile) · [What changed](RELEASE.md)

Use Git and Python 3.11+ with SQLite. Run the following from a fresh directory. On Windows replace `python3` with `py -3`.

Start with a new profile and the web client. Connect a model for chat. Model weights are separate downloads. The [voice](plugins/tts/voices/LICENSE) and [avatar](resources/eliza/avatar/LICENSE) have separate noncommercial terms.

```sh
git clone --depth 1 --branch v0.9.0-beta.3 https://github.com/HVOSTOVSKY/Project-Elysium-Beta.git
cd Project-Elysium-Beta
python3 install.py --locale en
```

Choose a fresh profile outside the checkout, your preferred name, Eliza’s personality and the language. Start your chat server separately and select a model it actually serves, or configure a hosted provider. For a first test choose **web** and the standard assistant. Review disk space, paths, downloads and system commands before confirming. The wizard writes `ely.toml`.

In the new profile directory run the commands below. Open the private URL printed by the last command. Keep the full link to yourself. To stop the server press Ctrl+C.

```sh
python3 run.py roles
python3 run.py plugins
python3 run.py
```

[User guide](docs/guide.md)

<a name="limits"></a>

## Known issues and platform limits

<img src="docs/assets/sticker-oops.png" width="92" align="right" alt="">

**Where I test.** I develop and test Elysium on CachyOS Linux with KDE Plasma on Wayland. This is my workstation, not a minimum specification. Individual models can require more memory. Some checks use simulated services.

> CachyOS Linux · x86_64 · 7.3.9-1-cachyos · KDE Plasma / Wayland
>
> Intel Core i7-9700F · 32 GB RAM · NVIDIA GeForce RTX 2070 · 8 GB VRAM · NVIDIA 620.85.02

**Other systems.** End-to-end operation on other Linux distributions, Windows and macOS is still unknown. The full workstation and GameSmith launcher target Linux. A successful setup or lightweight chat session does not verify audio drivers, GPU inference, native plugins or the full editors. Some panels and skill instructions are still in Russian. Irida is a preview and GM is incomplete.

**Please share successes too.** Include the OS version, CPU, RAM, GPU and driver, commit, module, steps and outcome. For audio add the device, sample rate and buffer size. Remove private paths, tokens, keys and chat content.

[Report compatibility](https://github.com/HVOSTOVSKY/Project-Elysium-Beta/issues/new?template=compatibility.md) · [Markdown](.github/ISSUE_TEMPLATE/compatibility.md)

<img src="docs/assets/sticker-sleep.png" width="92" align="right" alt="">

[User guide](docs/guide.md) · [About](ABOUT.md) · [Project Elysium](docs/branding/README.md) · [LICENSE](LICENSE)

![Project Elysium](docs/assets/footer.svg)
