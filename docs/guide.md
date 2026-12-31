[English](guide.md) · [Русский](guide.ru.md) · [日本語](guide.ja.md) · [中文](guide.zh.md)

[Project Elysium](../README.md) · [Skill directory](skills.md) · [Modules and dependencies](modules.md) · [Operations and examples](operations.md)

# User guide

- [Your first profile](#profile)
- [Models, roles and privacy](#models)
- [Clients and access](#clients)
- [A task you can verify](#agent)
- [One idea across three studios](#studios)
- [Euterpe · Writing and producing music](#euterpe)
- [Imagine · Finding the image](#imagine)
- [3D studio · From reference to mesh](#mesh3d)
- [GameSmith · Returning to a game on Linux](#gamesmith)
- [GM · A campaign of your own](#gm)
- [Updating, recovery and troubleshooting](#maintenance)

<a name="profile"></a>

## Your first profile

Use Git and Python 3.11+ with SQLite. Run the following from a fresh directory. On Windows replace `python3` with `py -3`.

Run these commands in a terminal with Git and Python 3.11+ available. The last command is an offline installation plan for a model called fixture. It neither starts a model nor creates a usable chat. Check the destination and enabled modules.

```sh
git clone --depth 1 --branch v0.9.0-beta.3 https://github.com/HVOSTOVSKY/Project-Elysium-Beta.git
cd Project-Elysium-Beta
python3 install.py --home ../ely-profile --locale en --yes --channels web --model fixture --dry-run
```

For real use start your chat server and run the wizard below. The example puts the profile beside the checkout. Keep this directory private. Choose an empty destination. The profile contains settings, chat records, traces, projects and possibly credentials in plain text. To try a different set of modules, choose another directory.

```sh
python3 install.py --home ../ely-profile --locale en
```

Choose a fresh profile outside the checkout, your preferred name, Eliza’s personality and the language. Start your chat server separately and select a model it actually serves, or configure a hosted provider. For a first test choose **web** and the standard assistant. Review disk space, paths, downloads and system commands before confirming. The wizard writes `ely.toml`.

Use repeated `--search-root` paths for existing installations in known layouts. Check the detected version. `--fetch` permits dependency downloads and builds. `--install-tools` can change system packages. `--skip-unavailable` drops unavailable modules and dependents. Review what remains. Large generators may need more than 65 GB together before temporary files. Allow room for builds.

From the checkout, switch to the new profile as shown below. Adjust the path if you chose another directory. Check that chat points to the intended model, that the plugins you need are enabled and that the browser opens the session link on port 8765. Ask “What can you use in this profile?” Compare the answer with the plugin list. Leave the web server on loopback.

```sh
cd ../ely-profile
python3 run.py roles
python3 run.py plugins
python3 run.py
```

Keep the complete link private. Stop the server with Ctrl+C.

![Elysium · Desktop](screens/desktop-home.png)

<a name="models"></a>

## Models, roles and privacy

The wizard can query local servers for model IDs. Choose a chat model and set the actual context size. In the profile, `[roles.chat]` in `ely.toml` takes priority over `connection.json`. Restart after editing. The local defaults below end in `/v1`.

Set the chat window with `--context 8192`. To set a different window for a second model, add `--role fast ollama small - - --role-context fast 4096`. Use at least 1024 tokens and stay within the server’s limit. The final dash in `--role` leaves that connection without a key. For OpenAI, Anthropic or OpenRouter, replace it with the name of the key variable, for example `ELY_API_KEY`.

For local llama.cpp models, add `--inference llama.cpp --gguf-profile chat "/path/to/chat.gguf" --gguf-profile writer "/path/to/writer.gguf"`. The wizard also accepts one path at a time. Press Enter at an empty path to finish. The files stay where they are. Put `llama-server` on your PATH before starting a model. The first profile is the default unless you choose another with `--model writer`.

| `--inference` | `--url` |
| --- | --- |
| `llama.cpp` | `http://127.0.0.1:8080/v1` |
| `ollama` | `http://127.0.0.1:11434/v1` |
| `lmstudio` | `http://127.0.0.1:1234/v1` |
| `vllm` | `http://127.0.0.1:8000/v1` |
| `tabbyapi` | `http://127.0.0.1:5000/v1` |

For cloud use `--inference cloud --provider openrouter`, or choose openai, anthropic or compatible. Set `ELY_API_KEY` in the environment at setup and runtime. Use a trusted HTTPS endpoint. Keep keys out of commands and URLs. Hybrid mode can send code to a separate provider. The shortcuts `/fast`, `/code` and `/vision` send one request without history. Missing roles use chat. Check the destination with `run.py roles`.

Eliza asks the model to write new contact summaries and memory pages in the profile language. Changing the language leaves your saved notes intact. To change a profile you edited by hand, edit it again in the memory panel. Automatic refreshes preserve manual edits even if a reply is already in progress.

<a name="clients"></a>

## Clients and access

Use `--channels web,telegram` or choose clients in the wizard. Desktop is a lightweight chat. Workstation opens the Linux editors. Pick one graphical client per process. The chosen name applies to you on desktop and to the designated Telegram owner. Guests keep their own usernames or given names. Only assign owner access to your private account.

The name from setup applies to a signed-in owner session. In a direct Telegram chat without owner access, Eliza uses your Telegram username or first name. Only admin sessions include the custom style and the profile’s `SOUL.md`. Changes to that file take effect on the next turn. If the file cannot be read, Eliza continues with the built-in instructions. Moderators can use the diagnostics and model controls offered in their chat.

Setup copies the selected language’s character profile to `SOUL.md` and the model to `avatar/eliza.vrm`. Both paths are relative to your profile. The desktop can display Eliza without installing Blender. An update fills in missing files and leaves your existing copies alone. The private character file stays out of guest chats and role-playing sessions.

**Local web chat.** Select `--channels web` and open the printed link. Keep it private as it grants owner access. The standard profile opens Eliza’s conversation panel with history, a status indicator and a stop button. Press Enter during a reply to add a clarification. New conversation clears the view and archives the previous journal. Excluding `local_web` leaves a basic chat.

Use the paperclip, paste or drop up to 10 files totalling 20 MiB. Supported formats are JPEG and PNG up to 8 MB each, TXT, MD, CSV, TSV, PDF (requires `pdftotext`), DOCX, XLSX and PPTX. Use the × beside a filename to remove it. The arrow beside the paperclip restores the last batch in this tab until reload. Files supply context for one request to the selected model. The reply can still include details from them.

Open **Memory** to review entries for the current chat mode. In the standard panel, Web holds local chat notes and Terminal shows the default profile. Linking the owner’s chat adds Web with Telegram. This view covers the linked panel only. If another tab disconnects Telegram, the panel rejects pending decisions for the disconnected view. Check the selected tab before trying again. New requests in the browser history show your original text without instructions added for the model.

With Telegram connected, enable forwarding only to the owner’s private chat. For two-way history, set `telegram.owner_work_chat` to the allowed owner ID before linking. The button distinguishes forwarding from a shared conversation.

For the standard Telegram Mini App installation, select `--channels miniapp` or `--channels telegram --add miniapp`. Both include the Mini App interface and Telegram tools. Configure an HTTPS origin and authorized Telegram users.

| Client | ENV | CLI |
| --- | --- | --- |
| Telegram | `ELY_TELEGRAM_TOKEN` | `--telegram-users` · `--telegram-owner` |
| Mini App | `ELY_TELEGRAM_TOKEN` | `--origin` / `--quick-tunnel` · `--telegram-users` |
| Discord | `ELY_DISCORD_TOKEN` | `--discord-users` · `--discord-rooms` |
| Matrix | `ELY_MATRIX_TOKEN` | `--matrix-url` · `--matrix-users` · `--matrix-rooms` |

For a temporary HTTPS address, install `cloudflared` and make it available on the service's PATH. Accept the Cloudflare prompt in the wizard or use `--channels miniapp --quick-tunnel`. Requests and Telegram sign-in data travel through Cloudflare. After a restart, reopen the bot menu to use the new address. For a fixed address, choose `--origin https://mini.example.org` instead. Forward only the Mini App listener on port 8766. Keep the workstation API private.

Telegram uses polling. Remove a conflicting webhook and avoid a second poller. For Mini App publish only the Mini App endpoint on 8766 behind an HTTPS proxy. Discord needs message content, history and send permissions. Matrix needs full IDs and unencrypted rooms. Start by testing with a single allowed account. Keep the database to preserve delivery cursors.

**Catching up after a disconnect.** On first connection Matrix skips existing history. If the server returns a limited timeline later, Eliza requests the missing pages in allowed rooms before handling the newest messages. Keep the profile database when restarting. If the server stops returning usable page tokens, sync pauses at the previous position. Check room membership and server logs before trying again.

Matrix and Discord keep an unconfirmed reply for retry, using the same transaction ID or nonce for each part. Discord checks nonces only for a short time. A delayed retry can still duplicate a message.

**Research in Telegram.** With the `research` module installed, the owner can open **Research** in a private chat outside topics. It shows the total document count and the five newest titles, including drafts. Refresh reads the local database. With `web` installed, **Check search** sends only the sample query “weather forecast” to the configured provider. It sends no conversation or document text.

**Local models in Telegram.** With the `models` module and native local profiles, the owner can open **Local models** in a private chat outside topics. The list shows the context window and an estimated startup time from successful launches. Missing files and the dedicated coding profile are skipped. Choose a profile and confirm to replace the running model, or confirm an unload. Refresh after a restart. External services are managed separately.

<a name="agent"></a>

## A task you can verify

Try “Make a plan for a two-minute track. Show me the structure before creating files.” Check the queue for a waiting question, then change the length to 90 seconds and inspect the next step. Compare the final message with the saved file and the check result. If the task stopped, reopen the existing goal before asking for another copy.

![A task you can verify](screens/work-queue.png)

Ask Eliza which decision she remembers and where it came from. Correct the source if a preference is temporary. Keep diagnostics private. Trace can keep parts of prompts and replies. Review opt-in tools one by one with clients closed. The following is a preview only.

```sh
python3 run.py plugins enable git selfdev --dry-run
```

<a name="studios"></a>

## One idea across three studios

For the full editor choose `--channels workstation --add studios`. For web with a command-line renderer use `--channels web --add studios --native`. Build on Linux with Rust 2024 support, Cargo, C++, pkg-config and development packages for ALSA, EGL, fontconfig and xkbcommon. Install FFmpeg with ffprobe. Interactive playback also uses libmpv 2.

“Sketch **Last Train** at 134 BPM. Use pulse, seed 23, eight bars, a procedural cover and a short video.” With all three studios, a native renderer and FFmpeg, Eliza can save the arrangement, build a cover from editable elements and cut a clip to the music. Try muting the bass, changing the title or replacing one shot. Each part has its own project.

Use the owner account. Leave the image prompt, reference and narration empty. Keep the job ID and check `studio_sketch_status` before retrying. Inspect the WAV, open the editable cover, then check picture and sound in the MP4. This exercise needs no image or video generation model.

`music/renders` · `design/docs` · `video/exports`

![Last Train · Irida](screens/last-train.png)

<a name="euterpe"></a>

## Euterpe · Writing and producing music

![Forge](screens/forge-rack.png)

**Forge** powers the rack and native renders. Its nine instruments range from wavetable and FM synthesis to physical models, drums, chiptune and samples. The banks contain 2,120 entries including 320 sample patches. Availability depends on local samples. Sirin runs independently and reports unsupported Serum settings, effects and missing assets on import. Check the report and listen before replacing a patch.

| Forge | Sound | Entries |
| --- | --- | --- |
| [Сейрен](../desktop/app/src/daw/forge/flux/sirin.tsv) | Wavetables and unison | 336 |
| [Аура](../desktop/app/src/daw/forge/flux/sylph.tsv) | Analog pads and leads | 224 |
| [Никта](../desktop/app/src/daw/forge/flux/nyx.tsv) | FM bells and keys | 224 |
| [Кротос](../desktop/app/src/daw/forge/flux/udar.tsv) | Drum synthesis | 48 |
| [Талос](../desktop/app/src/daw/forge/flux/pixel.tsv) | Chiptune | 184 |
| [Тартар](../desktop/app/src/daw/forge/flux/razlom.tsv) | Rhythmic bass and growls | 336 |
| [Оксис](../desktop/app/src/daw/forge/flux/kislota.tsv) | Acid sequences | 224 |
| [Лира](../desktop/app/src/daw/forge/flux/ansambl.tsv) | Strings, wind and mallets | 224 |
| [Орфей](../desktop/app/src/daw/forge/flux/orfey.tsv) | Sample playback | 320 |

Save personal Forge sounds in `music/presets-forge`. For Serum 2 imports check cbor2, Zstandard and referenced wave files. Compare presets with the same note, velocity and release. If playback breaks up, note the device, buffer size and dropout counter, export the same bars and compare. A clean WAV alone cannot confirm real-time playback.

<a name="vcsl"></a>

### VCSL

Select `--vcsl` to download or `--vcsl-source PATH` to reuse a matching directory or archive. Reserve at least 6.2 GB plus temporary space. After installation refresh the sample library in Euterpe. Expect 4,231 WAVs and 165 SFZ maps in `music/samples/VCSL`. For the commands below use the source directory with the preview core installed and ELY_HOME set to this profile.

```sh
python3 tools/install_vcsl.py
python3 tools/install_vcsl.py --verify
```

**ACE-Music V1 Flash** offers another starting point. Supply style, duration, tempo and optional lyrics. Audition a vocal or instrumental take before arranging around it. Select `ace` for generation. The sequencer can work without it.

<a name="imagine"></a>

## Imagine · Finding the image

Add only the features you want. The generation options are `--features ace,qwen,h3`. For Imagine alone select `--add imagine` and supply a base checkpoint. Managed ComfyUI includes GGUF and DDRK. To use a running external instance check `--external-comfy`. When a job fails check the missing node or model in the log before downloading anything again.

Describe the shot, for instance “a red train crossing a viaduct at dusk, room for a title on the left”. Imagine uses ComfyUI. With approval the installer can prepare it and the required nodes, or reuse a compatible installation. Choose a checkpoint you have or use CivitAI search, check its license and download the right version.

Elysium’s **DDRK Omega** integration matches sampling options to the model family and installed node. Try a quick composition pass, keep the seed and change one setting for the final pass. For edits to an existing picture the optional `qwen` feature prepares Qwen Image 2.1 Turbo.

For lettering, describe the sign and quote the exact words, for example `a station sign reading “North Pier”`. Imagine keeps the lettering separate while translating the scene for the model. Check the result at full size. The model can still misspell a word, especially in a script it rarely sees. For a cover that needs exact typography, add the final title in Irida.

**Use a model you already have.** If the file is `/data/ComfyUI/models/checkpoints/landscapes/night.safetensors`, enter `landscapes/night.safetensors` in the installer. The equivalent command is shown below. Imagine also checks `models/diffusion_models`. If names collide, use the full path. Setup checks tensor names and offsets without loading weights. A standalone model may still need a VAE and a text encoder. Leave this field blank to choose later or to use the Qwen package with `--features qwen`. A selection in the drawing menu overrides the initial choice.

```bash
python3 install.py --add imagine --search-root /data --checkpoint landscapes/night.safetensors
```

**Editing photos in Telegram.** With Imagine and its editing model set up, send a photo or an album in a private chat. In the same topic, write “Remove the background” or “Merge the photos” as your next message. To choose an earlier upload, reply directly to it. Replying to a photo in an album selects that whole album, in order. You can request an edit even with vision turned off.

The bot keeps temporary Telegram file IDs for up to ten minutes in memory, scoped to the chat and topic. It downloads the originals again for the edit and deletes the temporary copies after each request. After a restart, `/stop` or expiry, resend the originals with instructions in the caption.

### [Imagine Comics](imagine-comics.md)

Build a chapter in the desktop studio. Eliza can turn a premise into a storyboard, while you choose the framing, reading direction and lettering. Mark a prop as `cup=broken` and subsequent panels retain that change. Replace a single drawing, export PDF or CBZ for reading, or take the layered project with you in a ZIP.

### Irida · Illustration and layout preview

Irida takes her name from Iris, the messenger of the gods and personification of the rainbow. This editor is in development. Paint with pressure and smoothing, select a silhouette, refine it with a mask, then add vector curves, gradients and type. Ask Eliza for a layout with room for the train and the title.

Make a square sleeve and a vertical poster in separate frames. Turn the logo into a shared component, adjust each instance, then animate opacity with keyframes. Export a PNG, collect frames in a PDF or render motion with FFmpeg.

**Versioned web pages.** Ask Eliza to start a web page with `design_new`, then revise it with `design_save`. The latest page is `design/<project>/index.html`. Each save creates a numbered HTML file, and the project keeps notes for the last 30 revisions. Firefox generates previews at four sizes. Without Firefox you can still save and inspect the source. The page history is separate from Irida’s editable canvas, which retains 30 previous document versions.

**Checking HTML slides.** With the `design` module enabled, save a standalone HTML file in the profile’s `sandbox` directory. Ask Eliza to check slide 2 with `design_deck`. Use 2–32 `section.slide` elements, show one at a time and handle the right arrow key. Keep the file under 2 MB and embed its assets. The preview checks layouts at 1,440 and 390 pixels without loading external resources.

The capture tool needs Node.js, Chrome or Chromium, Python with Pillow and the Node package `playwright-core`. Elysium checks the profile’s `design/runtime/node_modules` before the directories in `NODE_PATH`. If you already have the package, pass its parent `node_modules` directory to the service through that variable.

### Video, narration and Revoice

Ask Eliza for a storyboard. Place clips over the song, split at the playhead, detach sound, line up a cut with the waveform and fade out to the cover. FFmpeg and ffprobe handle media. The optional `h3` installation uses HyperFlow H3 Flash with the MiniMax H3 encoder and decoder to generate shots from text or a starting image. Regenerate one shot without starting the whole sequence over.

Import a clip through `video/import`. Check a frame at each end of the cut, preview the mix, then export. For dictation, try a ten-second recording in a quiet room before testing voice messages. For avatar rendering, select `avatar`, install Blender and supply your own `avatar/avatar.glb`. The still portrait is independent of the 3D model.

**Speech.** Choose `stt` for dictation and `tts` for spoken replies. TTS sets up ZONOS3 Mini and CosyVoice3. Revoice starts from a performance. Record a line, choose the target voice separately and compare the timing and emphasis before export. Use recordings you own or have permission to use.

The speech module carries the studio recording for CosyVoice3 and matching reference data for ZONOS3 Mini. Personal recordings in `models/voices` and custom `[tts]` paths take precedence. An update recognises the old demo files by their exact contents. The eSpeak and Piper options use their own voices.

For a lightweight local voice, select `--modules tts --basic-tts --fetch`. Japanese eSpeak also installs Janome to read kanji. For dictation, `--modules stt --fetch` uses faster-whisper Small by default. You can reuse a local model directory with `--stt-model`. In `ely.toml`, set `download = false` under `[stt]` to require local files. GigaAM is available only in Russian profiles.

**Choose a Whisper model.** Use `--stt faster-whisper --stt-model large-v3` to select a model by name. The installer checks the local Hugging Face cache for that model. To use a specific offline copy, supply its folder with `model.bin`, `config.json` and `tokenizer.json`. For `--stt whisper.cpp`, pass the GGML file itself and make sure `whisper-cli` and FFmpeg are on your PATH. A local model path disables downloads.

The `max_sec` setting under `[stt]` defaults to 900 seconds and accepts 1–7200. The recognizer checks decoded audio, including Telegram voice notes. Split longer recordings before sending them.

**Reuse GigaAM for Russian dictation.** Add `--locale ru --modules stt --stt gigaam` to the install command. If a separate environment already has GigaAM and PyTorch, select its interpreter with `--stt-python /path/to/venv/bin/python`. Decoding requires FFmpeg.

The installer looks for `v3_e2e_rnnt.ckpt` and `v3_e2e_rnnt_tokenizer.model` in `~/.cache/gigaam`. Use `--stt-model` to select another name or file. Keep the original filename for stock models. For a fine-tune, choose a trusted checkpoint with a distinct name and place any required base weights and tokenizer beside it. A local selection saves the path and disables downloading. The weights directory can stay read-only.

Run `python run.py listen recording.ogg` in the profile directory to check the result. Selecting Telegram with either `stt` or `tts` includes voice message handling even in a custom installation. Sending audio requires opting in with `attachments = true` in `[telegram]`.

The same permission applies to exported files, images and albums. For local WAV speech, FFmpeg converts the recording to an Opus voice message in the original topic. The original file stays on disk. If you edit `ely.toml`, restart the channel to load your changes. Revoking permission stops pending uploads once the running channel receives the new settings. It cannot recall a file already sent.

<a name="mesh3d"></a>

## 3D studio · From reference to mesh

![Workstation with four image slots, a preview and GLB export controls](screens/mesh3d.en.png)

Choose `mesh3d` and the `workstation` client on Linux with an NVIDIA CUDA GPU.

Preview the plan for a new profile. Set the model name to the identifier served by your LLM. Add `--features trellis` for text generation. Replace `--dry-run` with `--fetch` to approve the plan interactively. To reuse a complete installation, add `--search-root` followed by the trusted directory containing `pixal3d` or `trellis-text`. The installer checks resource sizes and SHA-256 hashes.

```bash
python3 install.py --locale en --channels workstation --add mesh3d --model my-local-model --dry-run
```

Allow 18.8 GB for Pixal3D and another 6.2 GB for TRELLIS, plus the client, source checkouts and Python packages. Git and a compatible NVIDIA driver are required. The installer uses uv to prepare Python 3.12 and PyTorch CUDA in a private environment. Review the upstream licenses before using the models.

In **Studio → 3D models**, add a front view, then optionally left, back and right. Keep the same pose and scale on white or transparent backgrounds. PNG, JPEG and WebP are accepted up to 32 MiB per view, at least 48 pixels on each side and at most 24 MP. Start with 512 and try 1024 if VRAM allows. TRELLIS accepts one object, up to 75 CLIP tokens. Leave the seed blank to randomize or save it to repeat a run in the same environment.

> A small brass lantern with a curved handle, a wide base and a domed top.

Only one heavy job runs at a time. Cancelling keeps previous exports. The preview is a still image. Find untextured GLB files in `mesh3d/exports`. References, prompts, seeds and logs remain in `mesh3d/jobs/<id>` in your profile.

[Pixal3D](https://github.com/TencentARC/Pixal3D) · [NAF](https://github.com/valeoai/NAF) · [DINOv3](https://huggingface.co/camenduru/dinov3-vitl16-pretrain-lvd1689m) · [TRELLIS](https://github.com/microsoft/TRELLIS) · [FlexiCubes](https://github.com/MaxtirError/FlexiCubes) · [CLIP](https://huggingface.co/openai/clip-vit-large-patch14)

<a name="gamesmith"></a>

## GameSmith · Returning to a game on Linux

Install with `--add gamesmith` and check Steam and Proton or Wine. Set `--steam` if discovery chose the wrong installation. The editor game panel also needs `desktop_control`. Run these commands from the profile. Replace the example title. Start with a clean mod profile, add one package, inspect conflicts and keep a backup of saves.

```sh
python3 run.py gamesmith library --cards
python3 run.py gamesmith settings show --query "Game title"
python3 run.py gamesmith mods list --query "Game title"
python3 run.py gamesmith ui
```

The full and compact launchers show notes and play history together for a Steam game installed in the same profile. Use `python3 run.py gamesmith progress --query "steam:42"` with your game’s Steam ID. For local copies, use the full game folder path. Identical titles in separate folders have separate journals. The 100-entry limit applies to the list of recent events, not the totals on the game card.

**Review a draft before sending.** In the full Linux launcher, choose **Journal and Eliza**, then **Discuss with Eliza** or **Hint**. The draft includes the game title, the latest session if available and up to three notes, starting with any unsaved text. It opens in the same profile’s workstation. Review and send it yourself. If the workstation is unavailable, choose **Copy draft** to copy the text.

**Ask Eliza during a game.** Launch GameSmith from the local panel and enable the overlay for a supported offline, single-player RPG Maker MV or MZ game. Press **F10**, choose **Ask Eliza** and select a clue, a suggested next step or the solution. Along with your question, the model receives the game title and any available map name, party leader and level, party size and gold balance. If the model is busy, look for the answer in panel notifications. Questions submitted from the desktop have a separate queue and replies appear in chat.

If two games share a title, pass the absolute game folder to `history` or `progress`. A partial title matches all copies.

```sh
python3 run.py gamesmith history --query "/games/Port"
python3 run.py gamesmith progress --query "/games/Port"
```

![GameSmith](screens/game-hint.png)

<a name="gm"></a>

## GM · A campaign of your own

Add `gm`. In the panel create a campaign, pick a hero and inspect the sheet. Give the hero a ration before trying “I eat a ration.” Verify inventory and hunger, then undo and reopen the save. If another player changed the sheet, refresh before acting. In Telegram keep access to a game group separate from owner access.

**Returning to a campaign.** The desktop remembers the last campaign you successfully opened in this profile. Switching campaigns or heroes keeps each unsent move separate until you close the window. Drafts are not saved to disk. If a campaign is no longer available, check the hero shown on the new sheet before making a move.

**If a move fails.** Desktop and Mini App keep drafts in memory separately for each hero and campaign. On your phone you can check your equipment and return to the move you were typing. A rejected move stays in the field. If you lose the connection, refresh the sheet and check the journal before sending again. Reloading the Mini App clears drafts.

**If the connection drops after sending.** In an open campaign, the Mini App checks whether the server saved your typed move. It does not resend the move automatically. If someone else advanced the game, your text stays in the draft. Review the new scene before submitting. If the check fails, use **Refresh** to check again before closing the page. Receipts cover up to 64 recent turns.

**Earlier turns.** On desktop, expand the campaign journal and use **← Older** and **Newer →** to read up to 15 entries at a time, newest first. In the Mini App, open **Journal** and choose **More** to load 15 earlier entries. In Telegram, open **Journal** and choose **Next** for six older entries. If someone takes another turn, reopen the journal before paging back. Undoing a move also removes it from the journal. An upgrade preserves the events still present in the save. It cannot recover turns discarded by an older version.

**Choosing a party in chat.** Ask Eliza to list your saved parties and tell her which one you mean. This choice belongs to the current conversation and session. If you start another session, select the party again before changing a sheet. Choosing a party costs no game time. For a new party, give it a title and tone, then answer the character questions. The party screen still has its own character selector.

**Returning after a break.** If at least three hours have passed since your last move, open the scene or take a seat in Telegram. The recap shows up to five recent events, the selected hero’s location, nearby characters and the current goal when available. Switching heroes updates the recap. Reading it leaves the game clock unchanged.

**When the narrator contradicts the record.** In narrated mode, Eliza can check references to a character’s past or family while you read. A possible conflict shows the passage alongside an earlier fact. Choose **Rewrite scene** to retry the wording and choices while keeping the same move, time, rolls and inventory. If you keep playing, the narrator receives the correction with the next scene while the fact is still valid. The check is selective and may miss a contradiction.

**Telegram.** Open a campaign and choose **Heroes → Add character**. Reply directly to each question and select two different traits. Review the sheet before you save it. To change the game world, choose **Action** and describe a single move. Check the campaign, character and item before you choose **Confirm**. If an older button expires or a save is busy, reopen the campaign and check the inventory before trying again.

**Portraits and scenes.** Add Imagine and select an image model. In the owner’s album, choose **Portrait** for the selected hero or **Scene** for a wide shot. Portraits use current features, form, clothing and visible wear. A scene also takes account of the location, time, weather and people present. Automatic scene art waits for the GM’s narration to be saved. If narration stops, retry it from the turn card. In a private Telegram chat, review the selected hero’s description before confirming the drawing. You can read the description without Imagine. Image models may change visual details and output dimensions.

**Playing several characters.** Choose Mira in the party roster and ask the GM “What am I carrying?” The GM sees Mira’s inventory even if Kai took the last turn. Under **Action**, “Give me a compass” defaults to Mira. “Give Kai a compass” names Kai as the recipient. Check the recipient before confirming. If you switch characters while waiting, open the action again for the new character.

**Using an item.** Open your character’s backpack. Check the type and effect shown next to the item. Drinking one dose of a tonic with +4 HP restores up to four missing health points. Food reduces hunger. A document or a key stays in the backpack. In combat, wait for your turn.

A change to an item’s description or effects applies to every copy in the campaign. For example, if two heroes own the same charm, adding a bonus affects both wearers. To create a unique charm, give it a distinct name. Check the shared item warning before confirming.

**Weather and clothing.** Open the campaign settings on desktop or in the Mini App to choose a season without changing the date. Select **Follow calendar** to undo the override. Check the weather and the proposed changes in your character’s wardrobe. In winter you can put on a coat from the closet. Away from the closet you can only use what you carry. You decide whether to change.

Outdoors, heavy clothing in summer increases thirst and fatigue. An unsuitable outfit in cold conditions increases stress. Each character can incur this penalty once every four game hours. You can switch off **Seasonal clothing** and **Weather exposure** independently.

**Treatment during play.** When a hero is injured or ill, open **Clinic** in the desktop World tab, in Telegram or in the Mini App. Choose treatment or a one- or two-day stay. Each price covers the full stay. If the hero is short of funds, you can see how much debt they will take on before confirming. The whole party shares a clock. Play another hero during the stay or use the clinic’s wait button to advance up to a day at a time, stopping at discharge.

**Crafting.** Open **Workshop** in the inventory. In the Mini App, choose the ingredients and quantities. In Telegram or the desktop sheet, save a recipe such as `Travel kit | 2×Ration; Bandage | 35`. Append `| Cooking` to require a skill. Saving the recipe takes no game time. **Craft** spends 35 minutes on the shared clock and takes the materials from the selected hero. A count of 1/2 means the hero has one of the two required items.

**Wallet.** In the Mini App, open Wallet on the scene tab. On desktop or in Telegram, open Inventory and choose Wallet. Select a transaction and enter the amount. In Telegram, review the total and confirm or go back. A bank loan goes straight to the account. At midnight each living hero earns 0.5% on a positive balance (1–200 coins) and owes 2% on an outstanding bank loan (1–500 coins). The same clock applies to the whole party. In the Mini App, choose Wait under More actions and enter `30m`, `8` or `23:00` for minutes, hours or a time of day.

**Housing.** Open Housing on the scene tab of the Mini App or in Inventory on desktop and Telegram. Compare five districts and five floor plans. Rent includes the first week, then payments fall due every seven game days. Walk home, choose a room and store or collect one item at a time. If you leave your only phone at home, mobile messages stop until you collect it. Empty all rooms before moving out.

To record an existing home, use a GM record such as `home: Iris|Lighthouse|0|Kitchen|Study`. Enter the hero's exact name, location, weekly rent and one to twelve room names. Zero means the hero owns the property. A positive amount starts a weekly bill in seven days. The record cannot replace an existing home.

**Starting at home.** For a new story, describe the hero's living arrangements in the opening or character sheet. For example, use *Pink room* as the starting location and *I live alone in my own flat* as the premise. Open Housing to check the address, weekly rent and due date. In a modern or future setting the game may assign a rental by default. If the character has no home, state that explicitly. No rent is charged on creation. For an inferred lease the first payment falls seven game days later. Collect any belongings before moving out.

Select a room and choose **Enter room**. Walking between rooms takes one game minute. The map, wardrobe and home routines use the same address. This applies to new story homes, new leases and GM records. Loading an existing campaign leaves its map and leases intact.

**Importing a home from an older campaign.** Close the game and use a reviewed copy of the old database. Run this preview in the source folder with an isolated target profile that has GM installed. Replace the example paths and party identifiers with your own.

```sh
python tools/import_campaign.py --source demo.sqlite --party port --campaign new-port --profile demo-profile --with-housing
```

Review the imported effects (`item_effects`) and skipped properties (`skipped_item_effects`). The importer keeps supported numeric bonuses, health, mana, satiety and warmth. Compare the number of equipped items (`worn_items`) with those moved to the backpack (`unequipped_items`). A missing or occupied slot sends a removable item to the backpack. If this would remove a locked item, import stops before writing.

Check `homes`, `rental_bills` and `skipped_hiding_places` before repeating the command with `--apply`. The importer keeps the original rent interval and due date when recorded. It leaves rooms empty and skips private hiding-place text. A missing price or conflicting bills stop the import. Without `--with-housing`, homes are skipped.

**Hiding places.** In Housing, select your home and choose **Hide at home**. A note can contain up to 120 characters on one line. To move an inventory item, use **Store** in a room. **Search home** is available at home with the law system enabled. Confirming a search can reveal one note to the group. A hero gets one attempt per location per game minute. Moving out clears the notes.

Only add `--with-hiding-places` alongside `--with-housing` after reviewing the notes. Check `hiding_places` in the preview. Notes are stored in the local save and undo history. Use fictional details. Other players can read messages sent in a group.

Check `linked_rooms` for the number of rooms linked across all hero profiles. Open Housing and walk from one room to another. This takes one game minute and costs nothing. Existing exits stay on the map. If the same room belongs to two different homes, review the addresses in the source copy before importing again.

**Continuing a hospital stay.** To include active ordinary illnesses and hospital stays for the party’s heroes, add `--with-health` to the preview. Use it on its own or together with `--with-housing`. Review the names of the illnesses in the source copy first. The transfer skips clinical history, case notes and staff records. Check `active_illnesses`, `hospital_stays` and `intensive_care` before adding `--apply`.

**Injuries.** With `--with-health`, review the body part names in the source and check `active_injuries` in the preview. The hero sheet shows severity and time left in hours and minutes. Recovery takes 2, 7 or 21 game days from the original injury. Recorded care halves that time. The transfer skips healed injuries and free-form notes. It does not apply the original damage a second time.

**Timed effects.** Try “I drink three glasses of wine.” with habits enabled. The character sheet shows the stage and the time to the next change. Each stage lasts two game hours. After stage three wears off completely, a hangover lasts six hours. “I take Ember.” uses the fictional substance from the habits system. Its stages last 90 minutes each. Taking it again at stage three causes an injury. These effects change the selected character’s rolls. Another player’s turn can advance the clock for everyone. With `--with-health`, check `active_effects` in the import preview. The importer skips substance names and notes.

**Care during play.** Select a hero and type “I sprain my left ankle.” Check the character sheet. A sprain affects body and agility checks for seven days of game time. If you have a bandage, type “I bandage my left ankle.” This uses one bandage and moves recovery to 84 hours after the original injury. A second dressing cannot shorten the same timer again. Left and right wrists are tracked separately. Complex phrasing may stay in the story only. Check the sheet before editing an injury by hand.

**Crises.** When an injured hero falls ill, open **Crises → Injury and illness** in Telegram or the Mini App. You might decide to call a doctor. Reply to the prompt in Telegram or enter your text and press **Record decision** in the Mini App. Confirm to share up to 120 characters with the party. The clock stays put. Play out any treatment and payment separately.

The decision stays on the character sheet. While the cause persists, select **Reopen choice** to move your earlier answer to **Decision history**. If the hero recovers before choosing, the log records the recovery automatically. Other dilemmas cover rent when unemployed and in debt, guards taking an interest in a hero with a poor reputation, and bleeding while hungry.

**Ask the GM or propose an action.** In a free campaign, select your hero and open **Ask the GM** on the Mini App scene or in the desktop hero sheet. A question such as “What did the guild ask me to do?” leaves the turn unchanged. To give someone an item, choose **Action** and describe one change. Check the recipient, the item and any warning about shared properties or renaming a hero. Choose **Confirm** or **Cancel**. You can return to the proposal under the same hero until the turn changes.

**Scene guidance.** Select your hero and open **Scene guidance** in the Telegram game menu, on the Mini App scene screen or in the desktop hero sheet. You can check the scene objective, stakes, current task and nearby characters without a running model. An assignment stays with the named character. A reminder about a rescue or treatment does not resolve it. The guide shows up to six names and six unfinished clocks. A plus sign indicates how many more there are.

**Factions.** In a free campaign, open **Factions** on the world tab in the Mini App or in the Telegram game menu. Pick a group or create one from six templates. Review the change in attitude before joining. Attitude is shared across the party. Each hero has their own rank and can take one assignment per group per game day. Record a merit when earned. Every third merit advances the hero one rank, up to Delegate. In a shared Telegram game, the host creates factions and awards merits.

**Bringing a journal across.** Review the text in your old save first. Add `--with-story` to the preview with `tools/import_campaign.py` to count quests, stages with assignees, conflict progress, factions, ranks and future events. Check the skipped entries before repeating with `--apply`. Past events and ranks with no matching hero or faction are skipped.

**Older campaign openings.** Some saves keep the opening in `concept`. The importer skips this field by default. If `story` is empty, review the original text and add `--with-concept` to the preview. A value of `true` in `used_concept` means the opening will be restored. Repeat the same command with `--apply` to save it. The importer keeps an existing story, joins lines and stops before writing if the opening exceeds 1,600 characters.

A title alone starts a blank party. The sample world and plot stay out of imported games. To bring the current scene across, review it and add `--with-scene` to the preview. Check `scene` in the report before repeating with `--apply`. This option is independent of `--with-story`. It restores up to 4,096 characters as the latest event without copying the chat. Longer scenes stop the import before any write.

Review each hero’s backstory, former names and pose before sharing them with the party. To include them, add `--with-hero-details` to both the preview and the import. The report shows counts under `backstories`, `former_names` and `poses`. Backstories can contain up to 2,000 characters. The importer skips the player account field.

When a fighter has changed names, the importer matches an old initiative slot to a single hero. Check `relinked_fighters` for the count. If a name is ambiguous, review a separate copy of the save. When nobody can act, `combat_closed` indicates that the fight ended. Unconscious heroes can still make a death save.

To open an older profile, set `ELY_LEGACY_PROFILE=1` in the process environment. The loader fills in missing language, model and speech settings with their earlier defaults without rewriting `ely.toml`. To share lessons with Telegram, explicitly set `telegram.lesson_chat` to the owner’s allowed private chat. Test with an isolated copy first.

When the running kernel is installed in the profile’s `app/ely` directory, compatibility mode also checks `app/plugins` before the profile plugins. Explicit plugin directories take precedence. Without a `clients` or `services` section, `ely serve` starts native background services and channels under a single client lock.

On Linux, launch the separate window with `ely run --channel workstation` after the classic daemon starts. The desktop must be installed at `app/bin/elysium-desktop`. The window obtains the current session key from the running daemon over a local socket.

**Giving items to another hero.** Select the sender and open their inventory. In Telegram, open the item first. In the Mini App, expand **Give an item** under the item. Select the recipient and check both names and the item before confirming. Each confirmation moves one copy. Take clothing off and retrieve stored items first.

**Giving an item to someone in the scene.** Iris can give Ada a ticket even in a solo game. Select Iris, open the inventory and choose Ada under **Give an item**. On the desktop, open Ada’s group and check the item and recipient before pressing the transfer button. The receipt names both people. If the narrator later writes “Ada returned the ticket to Iris”, the ticket must already be on Ada’s card and Iris must have room. The owner can replace the list in **Inventory**. Enter one name per item, separated by commas. Importing these lists from a classic save requires `--with-characters`.

**Check a purchase in the journal.** If the narrator says “You bought the Atlas for 77” and the local shop lists it for 4, look for the receipt with the hero’s name and **-4**. The shelf price takes precedence. A closed shop, insufficient funds or a full backpack prevents the purchase. A new item with an explicit whole price can enter the catalogue when just one nearby shop is open. In a world without shops, the agreed price can be used directly.

During the next 24 hours of game time a narrated loss cannot remove the purchase. A confirmed sale can still return money. Taking a coat off puts it back in the backpack or wardrobe. Check the current hero and the place before undoing a turn. For an ambiguous deal, choose the item on the shop panel.

**When someone else pays.** Set the balance in the contact’s **Wallet** field. A blank field lets the game assign a starting balance based on the era and role at the first purchase. Zero means the wallet is empty. To try a purchase for Kai, bring Ada into the scene and enter two lines in the game master’s records.

```text
Wallet Ada: +10
Purchase Kai: Atlas | 4 | payer Ada
```

The first line adds 10 to Ada’s wallet. The second gives Kai the atlas and charges Ada. A local shelf price takes precedence. Use `payer family` for the shared fund or `prepaid` for a settled purchase. Insufficient funds cancel the purchase. Repeating the record while Kai has the atlas or it is in storage incurs no further charge. Food and consumables can be bought again. Importing with `--with-characters` includes contacts’ balances and spending totals.

**Appraising and selling an item.** If Kai still has the atlas from the previous example, enter this appraisal in the game master’s records.

```text
Appraisal Kai: Atlas | 9
```

Open Kai’s bag and choose **Sell · 9** to exchange one copy for 9. Alternatively, enter the sale in the records. The second line below pays for delivery from Kai’s funds.

```text
Sale Kai: Atlas
Service Kai: Delivery | 3 | Port
```

Kai gains 6 in total. For a different agreed price, enter it on the sale line, for example `Sale Kai: Atlas | 12`. The campaign keeps the last 60 appraisals. For school marks use `Grade Kai: Math 4`. If a line is invalid or Kai cannot afford the service, the whole batch is rolled back.

**A shop shared by the party.** In a fresh campaign with money, add these two records together at the current location.

```text
Shop: Pier | 24/7
Goods: Pier | Atlas | 4
```

In Telegram, open the inventory, choose **Store → Pier**, select the atlas and check the hero and price before confirming. After one hero buys it, the listing disappears for everyone. Undo the turn to put it back. In a campaign without named shops the basic supply list stays available.

When the day changes, a shop with fewer than four listings can bring back one item sold in the last 14 days. Its base price can change by up to 20% before rounding. A local reputation of +40 or higher gives a 10% discount. At −40 or lower the price rises by 15%. Town reputation applies only where there is no local score. The displayed price already includes the adjustment.

**Household warmth.** Open Traditions on the hero tab or enter `Household: tradition | Evening tea` in the journal. All heroes share the tradition. Reminders follow the time of day, appear at most once per game hour and stop during sleep. To remove one tradition, enter `Household: tradition - Evening tea`.

Warmth starts at 40 out of 100. Caring gestures add 2 and quarrels subtract 3. You can record a reason with an adjustment, for example `Household: warmth +5 | Shared breakfast`. The net daily change from scenes and journal entries stays between −8 and +8. Use the ±10 buttons for manual corrections. `Household: reset` clears warmth and traditions while keeping the shared funds. When importing a campaign, use `--with-family` to keep warmth and traditions.

**Family.** Open **Family** on the hero tab. Select a contact and choose their relationship to the hero. If Ada adopted Kai, choose Mother and Adoption. Mark the box if the contact does not know about the tie. Switch heroes to see their own relatives. Check both names before confirming removal.

**Recover family ties from an older campaign.** Select a hero and open **Review history**. In Telegram, start from the hero’s profile. Under **Family ties**, check both names and the relationship before choosing **Restore**. “Mira is Kai’s adopted daughter” identifies Kai. “Your daughter” in a shared chronicle with several heroes does not identify the parent. Set conflicting or ambiguous roles manually in Family. Recovery preserves existing links and skips those you removed.

Family and Relationships share the same marriage. A marriage without a specific role appears as Spouse. On desktop, select a contact in Relationships to edit the role, the basis of the tie and whether the contact knows. Removing a spouse marks a separation. With `--with-family`, only active marriage status is imported from legacy relationship records. Personal details are excluded.

For a party with Kai and Ada, enter `Family Kai: Ada | mother` in the journal, followed by `Family Kai: Ada: warmth +5 | dinner together`. Warmth starts at 40 and tension at 0. Each can move up to 12 points from its start-of-day value. Manual +10 controls bypass that limit. At 65 warmth, rumours about Kai expire one day earlier. At 70, a relative can send money once every three days in the local currency. Barter worlds have no transfers. At 55 tension the relative may ask for a serious talk.

Use `--with-family` for both preview and import to carry over roles, awareness, scores and aid dates. Secret text stays in the original save. To set a new story secret, enter `Family Kai: Ada: secret: map at the lighthouse`. Use `Family Kai: Ada: clear secret` to remove it. Anyone who can open Kai’s sheet can see the secret. Keep personal data out of the game.

**Name and documents.** Open the hero sheet in the Mini App, the appearance editor on desktop or the profile in a private Telegram chat. After a wedding you can keep both names, take your spouse’s surname, give them yours or combine the two. If a contact has only a first name, add a journal entry such as `Surname Lee: Stone`. A double surname needs both names. After a divorce you can restore your former name.

Your old papers keep the printed name. Choose **Update documents** when the story calls for a replacement. Historical worlds use charters and future worlds use identity chips. Fantasy settings offer no papers unless the premise mentions them. When importing a reviewed copy, `--with-family` includes the surname decision. Only `--with-documents` imports in-game papers, including aliases. Check `surname_choices` and `documents` before using `--apply`.

**Contact names.** A contact named Мира can become Мира Соколова in Moscow or Мира Сато in Tokyo. Each turn by the first hero fills in up to three cards with single Cyrillic given names. Existing full names stay intact. Write “first names only” in the premise to opt out, or mention surnames explicitly in a fantasy setting. In Chinese and Korean settings, enter the family name first when separating names with a space, as in “Kim Minji”. The interface language does not affect this order.

**Contact map.** In the Mini App or a private Telegram chat, open the hero’s sheet and select **Contact map**. On desktop, open the relationships editor and select the first person. Choose a second person, a role and an optional tone. For example, write `Connection: Ada — Bo friend warm` in the journal to make Ada and Bo friends. Both must already be in the cast. The arrow shows who the record starts with. Friendships appear on both cards. A boss relationship is directional.

**Main rivals** lists the strongest rivalry for each person with outgoing records. Reports can travel between connected people. Removing a connection leaves previously learned facts in place. To delete all records starting with Ada, select Ada and confirm **Remove outgoing connections**. Incoming records and other heroes’ maps survive. Use **Clear this hero’s map** to remove all connections for the selected hero. Turn off Reputation to pause the system without losing the map. When importing a reviewed campaign, use `--with-knowledge` and check `social_links` in the preview.

**What witnesses know.** In the journal, enter `Knows Ada: Harbour key | confidence 2` for an existing contact. Use 1 for uncertain information, 2 for a credible report or 3 for direct knowledge. The default is 3. In chat you can also write `Ada knows: Harbour key`. When the game passes midnight, a contact may retell important news to someone they know. Each retelling lowers confidence by one level. A level 1 report goes no further.

In the Mini App, open **Other actions** and choose **Forget a report**. Remove one report or select all reports for one person, check the name and count, then confirm. The journal equivalent is `Knows Ada: -`. This clears Ada’s pending reactions to these facts and leaves other witnesses’ memories intact. In a shared chat only the owner may clear reports this way.

**Temporary emotions.** Enter `Emotion Ada: worried | 2 hours` in the journal or active game chat. Ada must already be a contact. Her card shows how much game time remains. Emotions last one day by default and up to 30 days. Each contact keeps the three most recent feelings. Entering the same feeling again can extend its duration.

Use `Emotion Ada: —` to clear Ada’s feelings. The World tab in the Mini App lets you clear feelings for everyone present after confirmation. Absent characters keep their feelings until they expire. Only the host can make these changes in a group. Include character cards when importing an old campaign to keep unexpired feelings.

**How attitudes change.** Enter `Contact Lea: +10, pilot; wants: reach port` in the journal to create a contact with a role and a goal. Then enter `NPC Lea: +45, helped during the storm`. The score rises from 10 to 25 and the reason goes into her notes. A gain is capped at 15 points. At 30, 60, 80 and 95 points the cap drops to 5, 3, 2 and 1 respectively. Losses apply in full. Consecutive identical reactions from the narrator count once.

For an exact correction, enter a score from −100 to 100 in the card editor or write `Contact Lea: attitude 73`. Use `Axes Lea: trust 40; fear +5` to change individual traits. Add an event with `Memory Lea: met at the lighthouse`. Each contact retains 12 events and shows the latest three on the card. Import notes and memories with both `--with-characters --with-facts`.

Scripts calling `gm_npc` or `gm_campaign_npc` now pass a change in points as `attitude`. Multiply the previous input by 10 for the same effect. Existing saves need no changes. Read `attitude_points` in the `gm_npcs` response for the precise score.

**First encounters.** Enter `NPC Lea: appearance: blue scarf` in the journal. The card shows who knows whose name. Use `Introduction Lea: heard` when the party has only heard her name. Once she introduces herself, use `Introduction Lea: introduced`. When the party gives their names too, use `Introduction Lea: both` or choose “Introduce everyone here” for the whole scene.

**Forms of address.** For an existing contact, enter `Address Lea: Beacon | Captain`. The party calls Lea “Beacon” and she calls the hero “Captain”. To change just the reply, use `Address Lea: - | Pilot`. To remove one side, clear that field on the contact card. The pair is shared across heroes and leaves the contact’s name unchanged. Import requires both `--with-characters` and `--with-facts`.

**When someone introduces themselves.** If the only unnamed contact is Stranger and they say “My name is Rain,” their card becomes Rain. If Rain is already nearby, the game combines compatible cards and keeps the score furthest from zero. Multiple unnamed contacts or conflicting wallets, plans or schedules leave the cards separate.

When you have just one companion, try “I’ll call you Echo.” The name must appear in the reply without a refusal. The journal remembers up to four previous names. Importing them requires both `--with-characters --with-facts`. If a line was misread, undo the turn.

The party shares introductions. In the Mini App the host can reset introductions for those present after confirmation. Each contact remembers each hero’s appearance separately and may notice a new hairstyle or outfit next time. Import introductions with `--with-characters`. To include memories of appearance, also enable `--with-facts`.

**Activities and trips.** Open Ada’s card, choose Edit card and select Activity. You can also enter `Activity Ada: away for 2 days` in the journal or game chat. In a shared topic the host manages cards. Combine fields in one entry with `NPC Ada: profession: cartographer; activity: drawing a map`.

An activity stays on the card for three game hours. A trip lasts until the indicated time, or three days by default. You can message Ada while she is away. She cannot join local scenes even if her routine puts her at home. Enter `Activity Ada: back home` to end the trip early. Her regular schedule applies again after the trip. Use `--with-characters` to import both times from older cards.

**Recent dialogue.** Enter `Quote Ada: “Meet me at the lighthouse”` in the journal or game chat. A character card keeps the two most recent lines for six game hours each. They help the narrator maintain the character’s tone. Repeating a line does not extend its lifetime. Use `Quote Ada: —` to clear Ada’s recent lines. Her usual speaking style stays intact.

When someone proposes a plan or sends a letter on their own, the narrator gets a reminder to wait three turns before another unsolicited approach from that character. You can still speak to them. The World tab in the Mini App has separate controls for resetting this pause for everyone and clearing the lines of those present. The host manages these controls in groups. To import old quotes, include both character cards and reviewed facts (`--with-characters --with-facts`).

**Word of mouth.** In the Mini App, select a hero and open **Other actions**. Choose **Start a rumour** to tell the people nearby. Anyone named in the story is excluded from the initial audience. A story that nobody hears dies out the next game day. The profile lists up to two recent stories about the selected hero and shows how the locals react.

You can also type `Start a rumour: Iris found the missing map` in the game chat. Use the number in the profile to choose between `Deny a rumour: #1` and `Quiet a rumour: #1 | 3`. A denial leaves the witnesses on record. Quieting stops the story from spreading and removes every second witness. The optional 3 comes from the selected hero's wallet and available account. Leave the amount out to pay nothing.

**Neighbors.** In a scene set at Home, enter `Neighbors: yes` in the Mini App journal. A narrated shout adds one point of noise. Slamming a door or starting a quarrel adds two. At three, the neighbors knock. You decide whether to open the door. Both heroes see the same notice in their profiles until the next game day. Use `Neighbors: quiet` to clear the notice or `Neighbors: no` to disable it. A neighbor in the cast can also enable this automatically.

**Household produce.** In the Mini App journal, add these lines together. The party starts with six apples, uses two and puts away 1.75 litres of milk.

```text
Harvest: apples 6
Harvest: apples -2
Harvest: milk +1.75 L
```

Open either hero's profile to see four apples and 1.75 litres of milk. A number sets the total. A plus or minus changes it. Undo restores the previous entry. Use `Harvest: -` to clear all produce. These totals are shared across heroes and kept separately from backpacks and shop stock. In narrated play, “You picked two apples and collected 4 eggs” updates the totals. Check the receipt under the story. If the estimate is off, enter the actual total in the journal. A pail of milk counts as three litres. An explicit volume takes priority.

**Caring for a companion.** Start a campaign with Kai at Home. In the Mini App, open the journal and add the following record. Each hero can have one pet.

```text
Pet Kai: cat Soot | curious
```

Select Kai. At home, use **Feed** or **Play** in the scene, or open Kai’s profile in Telegram. You can also say “I feed my cat” or “I play with Soot”. The character sheet shows hunger and bond. Other heroes’ turns advance the same clock. The homecoming routine for feeding pets takes care of Kai’s cat when Kai returns.

Hunger starts at 20 and rises by 3 per game hour. At 80, the pet can demand attention at home once per day. Each full day spent hungry costs 3 bond points. Feeding a hungry animal adds 2 and playing adds 3. Change the temperament with `Pet Kai: Soot | quiet` or clear the record with `Pet Kai: -`.

In a free campaign, type `Give Kai: Gate key, Map` to hand over both items at once. Use exact item names. If a name is ambiguous or the recipient has no space, both inventories stay unchanged. A successful handoff takes one turn and advances the clock by zero minutes.

**In-game broadcasts.** In a modern or future campaign that uses money, select your hero in Telegram or the Mini App and open **In-game broadcasts → Go live**. Reply to viewers, play a round or complete the chat task once. Each interaction takes ten game minutes. At home, a studio adds 25% to the task reward. You can upgrade eight types of equipment between sessions. Check the price before confirming.

The planned duration is two to four game hours. End the broadcast to see your income and new followers. Sleeping ends your own session. Three hours past its planned end, even another hero advancing the clock can close it. High guard attention can trigger a patrol dilemma. Viewers and payments exist only in the game. Nothing goes online.

**In-game feed.** In modern and future worlds, open the hero’s feed in Telegram or the Mini App. Enter a caption of up to 80 characters and confirm the post. It takes ten game minutes. Everyone at the table can read it. The last ten posts and completed broadcasts share a single feed. Nothing is sent to an outside service.

Posts and broadcasts share followers. At 800 likes a post earns one point of fame. **Announce a broadcast** brings extra viewers to the next show on the same or following game day. During the show select **Invite a guest** and enter the name of a living contact whose card confirms they are at least 18. You can have one guest per show. Their appearance raises the audience by half and may start a rumour.

When moving an older campaign, add `--with-channels` to the preview command and check `channels` and `skipped_live` before applying it. This option imports equipment and totals for followers, completed shows and earnings. It skips post text and active shows. If two follower counts exist, the larger one wins. No money is paid again.

**Channel rivalry.** Open **In-game feed → Channel rivalry** in the Mini App or choose **Choose a rival** in the Telegram feed. Enter a contact’s full name, a new name or `*` for a new character. The difference is your follower count minus theirs. Their audience grows at midnight, faster during a dispute. A challenge raises tension once per day. A joint post or a broadcast with that same person lowers it by two. Ending the rivalry keeps the contact.

At tension 2 or 3, an unverified accusation can reach contacts and appear on the evidence board. With reputation enabled, a recognized hero in a public place can add one **Paparazzi photo** per party per day. Check the location in the preview. The game creates a written clue and never accesses a camera. When importing with `--with-channels`, compare `rivals` and `skipped_rivals`. Only links to imported living contacts are restored.

**Fan clubs and newspapers.** Open **In-game feed** to see the selected hero’s fan club. Once it reaches 50 members, choose **Hold a fan meeting** and review the proceeds before confirming. The hero receives the money once per game day. Finish any live broadcast first. Meetings require a currency-based economy.

Enter a news item in the game chat, for example `Critical article: Late ferry | A storm delayed the ferry` or `Positive article: Captain saves crew`. Contacts learn the fact after the bar. **Newspaper archive** keeps the last eight articles. Enter a topic and select **Give an interview** once per game day to gain 400 followers and mark the hero’s oldest unanswered criticism as addressed. These events stay within the game.

When using `--with-channels`, check `fan_clubs` and `news_cycles` for the number of heroes with clubs and ongoing controversies. The transfer includes counters and the last meeting day. Old newspaper text stays in the original save.

**Game timers.** In Telegram, open **Wait → Timers → New timer**. Reply with `90 Ferry departure` and confirm. This sets a timer for 90 in-game minutes. To remove one, select it and confirm removal. A reminder appears within three game hours of the event. **Until event** stops at the earlier of the next appointment and the next visible timer.

To transfer timers from a reviewed copy, pass `--with-deadlines` for both preview and import. The report counts all active timers under `deadlines`, including `hidden_deadlines`. Expired timers (`expired_deadlines`) are skipped. Players only see hidden events when they happen. Anyone with access to the save file can read them earlier.

**Promises.** In Telegram open **Wait → Promises → Give my word**. Pick the recipient or **No recipient**. Reply with `90 Return the book` and confirm. The clock reminds you after 90 game minutes. Use 0 for no deadline. You can record a nearby character’s promise to your hero in the same menu. In a shared forum the table owner handles promises made by non-player characters.

In the Mini App, expand the action list on the scene tab. Enter the time limit in minutes and the promise. You can leave the recipient blank. For an NPC promise, choose someone at the current location. To record the outcome, select the exact promise from the list of outstanding commitments.

In chat, try “I promise to return the book” and then “I kept my word” or “I broke my word”. If several promises are open, specify the exact text, for example “I kept my word: return the book”. A reminder leaves the promise open. Keeping it adds 10 credibility points and breaking it costs 15. Each speaker starts at 50 out of 100. An unpaid favour stays separate.

To import reviewed commitments, add `--with-promises` to both the preview and import commands. The report counts promises (`pledges`), saved scores (`word_scores`) and favours (`favors`). The records can contain personal text. Omit the flag to leave them out.

**Who knows what.** In the Mini App, open the scene actions and select **Connect two people**. Pick the pair, their relationship and its tone. Then use **Record what someone knows** to choose a witness, source and confidence from 1 to 3. In chat, try “Jo knows: The beacon went dark”. Jo’s card shows the source, day and confidence. Each character keeps the latest eight reports separately from permanent card notes.

At midnight a character can pass news to a contact. Confidence drops by one. Routine news and reports at confidence 1 go no further. Each hero records their own connections. The clock and what each character knows are shared across the party. Choose **Forget a report** and confirm to remove a specific entry.

Review the saved copy first. Add `--with-knowledge` to both preview and import to include these records. The report counts entries (`npc_knowledge`) and connections (`social_links`). Without that flag both are skipped, even when importing character card facts.

**Who hears a rumour?** Choose **Tell nearby witnesses** for a local report or **Spread publicly** to let it reach strangers. Each day, up to two more people can hear it. Friends and other contacts get priority, followed by people in the same place as a listener. Only public reports can then spread elsewhere. Pick a report from the list to deny it. Reports stop circulating after ten days.

To bring the rumour journal over from a reviewed save, use `--with-rumors` for both preview and import. The report shows a count, without the text. Include `--with-knowledge` to keep the relationships that determine who hears the news first.

**Who is present?** Open **More actions → People in this scene** in the Mini App. Keep one character and add others, up to six at the current location, or select **No one nearby**. **Everyone here** restores automatic selection. Moving to another place resets the selection. Either `--with-knowledge` or `--with-rumors` restores saved participants when available.

**Departures and returns.** If Jo leaves before a theft, Jo cannot witness it. A later return does not change that. The game recognises direct statements such as “Jo left the room”. When the narrator misses a change, use the same menu or enter `Presence Jo: away` and later `Presence Jo: back`. Clearing all marks keeps the current selection and each character’s location. The people panel shows recent sightings for up to three game hours. Either import flag above includes absences and sightings. Check the counts `absent_npcs` and `seen_npcs` before applying.

**Guest visits.** Open People → Guest visits in Telegram or Manage visits in the Mini App. Try `Visit: Courier | Parcel | 45` to add a guest for 45 minutes of game time. The default is 90 minutes, with a range of 15–480. A clear arrival in the story can start a visit for a known courier or doctor. An invitation alone does not start the timer. To send the courier home early, enter `Visit Courier: -`. Use `--with-visits` to import reviewed guest names, purposes and times. Add `--with-knowledge` to preserve the selected group and absences.

**Court and charges.** After a charge, select **Court** in Telegram or under More actions in the Mini App. Check the hero, charges, guard attention and the cost of a fine. The preview shows how much would become debt after using cash and available bank funds. Select probation, community service, a fine or release and confirm. For example, `Court: probation` applies the decision directly in chat. Probation imposes a 22:00–06:00 curfew for 14 days. In a barter economy, no cash payments are offered. A bribe lowers attention by 12 and leaves the charges open. Use `--with-law` only on a reviewed copy to carry over each hero’s charges, convictions, sentences and wanted status.

The narrator can pick up fights, thefts, killings, secret deals, spells and drunkenness from a completed scene. Outside public places, a report needs at least two people who can tell the story. A market or another public place can generate town talk without named witnesses. Detection looks for direct statements about the acting hero. Complex wording or indirect speech can go unrecorded.

**Reputation.** Home, work and town keep separate scores. Try “Work rumour: The lighthouse has a new keeper”. The report stays in the work circle and costs five points once. In **Adjust reputation**, enter `+12` to add twelve points or `12` to set the score. Scores range from −100 to +100. The last 12 circle reports are kept separately from the witness journal. Review those reports and place scores when importing with `--with-rumors`.

Select the patient and open the clinic. The remaining time follows the shared game clock, even when another player acts. The existing fee stays on the record and is never charged again. If a stay has expired or the dates conflict, resolve the case in the old game and make another copy.

<a name="maintenance"></a>

**Money in a new story.** Give the wizard an era, a city and your character’s occupation. A student in present-day Tokyo starts with 180,000 JPY. A standard flat in a residential district costs 45,000 JPY a week. Open Housing to check the first payment date. Each character has a separate wallet.

Rates are fictional. The game picks the currency from the setting when you create the story. Travel and language changes keep it in place. Enter custom prices directly in that currency. Existing saves retain their prices and balances.

**Education.** Choose **Education** in the scene or the desktop world sheet. In Telegram, open **Inventory → Education**. Enrol in school, college, university or courses. Use **Submit** next to an assignment to turn it in. An overdue assignment blocks progress in that subject. A school break suspends attendance, while deadlines and stipends continue. A stipend is paid every 28 game days.

The director can add `subject Iris: History 20`, then `homework Iris: History essay | tomorrow` and `exam Iris: History | day 3 | ready 40`. Record the result with `grade Iris: History 4`. Use `year Iris: +1` for each year and again after the final year to graduate. School has 11 grades, college has four years and university has six. School grants a certificate, college and university grant a degree. Courses do not grant a degree.

The scene shows up to three reminders for the selected hero. Tomorrow’s exams appear first, followed by overdue assignments in deadline order.

**Academy.** Open **Education** and scroll past the general programmes. In Telegram, use **Next** to turn the page. Field medicine has three years, teaching and investigation have two. A hero may also attend a regular school or university.

A one-hour practical session adds 10 points of progress and up to two points in the current skill. Existing skills count towards progress. To advance, reach 100 and pass the current exam. Check the skill requirement first. A failed attempt costs 30 minutes and you can try again. Graduation meets the qualification requirement for the corresponding career only. Withdrawing from the board requires confirmation. The director can record enrolment with `academy Iris: teaching` and credit a completed session with `academy Iris: lesson`.

In narrated play, a sentence such as “Iris completed a teaching lesson.” can credit one practical session per turn. When the hero also attends school, the narrator must specify the academy or the subject. A session taken with the practice button counts only once.

**Finding the workplace.** The party shares one location. Use the same building name in the contract, timetable and map, for example `Swan Inn` and `Swan Inn / Kitchen`. Give similar buildings distinct names or numbers. Up to 90 minutes before a shift, the assigned hero sees its location. If the shift begins elsewhere, the late notice clears on arrival or when the shift ends.

**Party calendar.** Open Wait → Week ahead in Telegram, expand a week in the Mini App, or open the world calendar on desktop. Appointments, birthdays and holidays are shared. The next shift belongs to the selected hero. The second week and later appointments are listed separately. The wait button still advances to an appointment.

In the narrator’s records, try `event: on Wednesday at 19:00 | Ferry | Pier`. A date without a time defaults to 10:00. A time alone means the next occurrence. A weekday whose time has passed rolls forward a week. An explicit past date is rejected.

**An appointment before work.** From 90 game minutes before the next appointment, the scene offers routes that you can afford and that arrive on time. Selecting a route spends the displayed fare. At the destination, choose to wait until the scheduled time. If the shift starts later at the same address, you can attend the appointment first. Open the work options separately to compare routes or change into your saved “Work” outfit if you have it with you or can reach your wardrobe. In Telegram these actions also appear on the clock panel.

**Getting to work.** Say “I’m going to work” during a shift or up to three game hours before it starts. The game selects an active contract first, then the next one due. To pick another job, open the work board and choose **Go to work** beside it. Check the arrival time and fare. You only pay when you choose the route. If no affordable route gets you there before the end of the shift, you can stay put. Arrive early and choose **Play three scenes** to wait until the start, or skip to the end for pay.

**Dice, cards and lottery.** In a private Telegram game, open your profile and choose Leisure. In the Mini App, open your character sheet. In the desktop client, open Leisure in Inventory. Enter a whole number in the displayed currency. Only fictional funds are used. The game checks cash and an available debit card, without borrowing or using the family cashbox.

The dealer and hero each roll a d20. Cards add 2 to the hero’s roll. The higher roll wins the stake, and a draw leaves the balance unchanged. Lottery tickets cost one stake and pay back twice the stake on 15–19 or ten times on 20. The receipt shows the net change. A narrator can also record `game Iris: cards | 4` or `lottery Iris: 4` in a modern setting. In historical coin records, specify the denomination, for example `game Iris: dice | 4 мед.` for four copper coins.

**Hobbies and stress.** In the journal, open the narrator’s records and enter `hobby Iris: Flute | 60 min` with your hero’s name. The sheet shows the current activity, experience and up to three previous interests. A record describes time already spent, so the clock stays put. Enter 1–720 minutes or omit the duration for an hour. Each full half hour earns one point, with a minimum of one per session. With needs enabled, stress drops by six points, or eight once experience reaches 100. Switching activities keeps experience. To clear all interests and reset progress, enter `hobby Iris: -`.

**Playing a shift.** At work during your scheduled hours, look around or advance the clock to open the shift prompt. Choose **Skip to the end** or **Play three scenes**. Choose **Decide later** to close the question without spending time or collecting pay. While you are at work, open the work board and select **Show shift options** to bring it back. If a saved message has outdated buttons, reopen the board before choosing. Reply in your own words or press **Next scene**. The last scene takes you to the scheduled end and settles pay. **Leave scene mode** keeps your job and the current time. Other players share the clock and can reach the end of your shift while you play.

**Shift alarm.** Open the work board to see the day and time of the next alarm or switch it off. A shift or gig normally wakes the hero an hour before it starts. For a 05:30 start, the alarm rings at 05:00. A manual alarm takes priority for one wake-up. The alarm follows game time. Only the sleeping hero’s own alarm cuts their rest short.

**Career.** Open the work board to see the current rank, progress and risk. A completed shift on the career contract adds 8 progress points and removes up to 5 risk points. Missing it adds 15 risk points. At 100 progress, **Promote** shows the next rank and rate if you qualify. Medical and teaching jobs require a degree from the first promotion. The director can record one with `credential Iris: degree`. The new rate applies only to that contract. A scene at work can improve an existing job skill once per game day.

**Work and income.** Open the jobs list in the scene, or choose **Inventory → Work** in Telegram. Each contract has its own shift and leave buttons. If the party is at the workplace when the shift ends, the hero earns the wage automatically. Away from the workplace, the game records an absence. A job without a workplace requires manual completion. Every completed shift increases the hero’s next bonus by one percentage point, up to 50%.

The game master can add records such as `job Iris: Porter | weekdays 8-16 | 100 | Dock`, `gig Iris: Runner | 12-14 | 60 | Dock` and `income Kai: Grant | 9-10 | 25`. A gig ends after the first paid shift. Scheduled income arrives at the start of its time window, regardless of location. Use `income Kai: - Grant` to stop it.

**Family fund.** In a party with a home or multiple heroes, open the banking panel to move cash into the shared fund. Another hero can take cash out or transfer it to their own account if banking is available. Everyday purchases use personal funds.

**Provisional currency.** If a modern story starts without a known country, the game may convert balances, debts and prices once a saved scene identifies the location. It uses fixed game rates. Choose a currency manually to keep the current amounts. Older saves without the provisional flag keep their balances.

**Changing currency.** In a modern or future setting, open **Campaign → Currency** in the desktop client, Mini App or private Telegram chat. A manual change applies to new catalogue prices and starting budgets. Amounts already recorded stay the same. For example, a wallet with 700 JPY will show 700 KRW after selecting KRW. Fantasy and historical settings use copper coins. Barter campaigns have no currency control.

**Importing a classic campaign.** In the preview above, check `currency` and `accounts`. An empty currency means the save had no recorded unit or era. `shared_debt` means that everyone can repay the same debt from their own wallet or card. It can be true even when the balance is zero. Interest accrues once per game day after rent. A barter save with cash, a positive account balance, debt or an imported rent obligation needs review before import. The importer leaves the source untouched.

**A world without money.** Start at “Market” with the premise “The village uses barter.” Open Inventory in Telegram or find Barter in the Mini App or desktop client. The arrow points from the item you give to the one you receive. One ration buys one water. The remaining count is shared by the party at that location. Undo restores both items and stock.

In GM records, `barter: ration|herb|2` offers two local swaps. `exchange Iris: ration → Knife` immediately replaces one ration in Iris’s bag. Banks, cash rewards, paid transport and rent are unavailable. Walking, medical care and home storage still work. A penniless character alone does not trigger barter.

## Updating, recovery and troubleshooting

**Video memory.** A dash means there is no reliable reading. Zero means the device reported no memory in use. The desktop and the owner's Mini App use a single card. Check `nvidia-smi` or `rocm-smi` in the service environment. The first CUDA device or the first numeric entry in a single HIP or ROCR mask selects the card. Combining HIP and ROCR masks leaves AMD memory unknown.

For a sandbox without device access, set `ELY_VRAM_SNAPSHOT` to an absolute path on a read-only mount. Replace the file atomically with one ASCII line containing Unix time in nanoseconds, used MiB and total MiB separated by spaces. Samples expire after eight seconds. This only feeds the displays and never authorizes a model launch.

Close clients and services, finish jobs and back up the whole profile. From a trusted new checkout, preview the update. It replaces managed code, keeping settings and data. It does not install new dependencies. After updating verify the roles, plugins, a new message and a copy of an existing project.

The updater reads the language from the profile’s `ely.toml`. You can run it in a different language without changing which writing skills and grammar checks are installed.

When Skills starts after the update, it checks the installed guides and their supporting files. Recognized, unchanged copies are upgraded and the previous versions are saved in the profile’s `skills/.history` folder. If you have changed the guide or added, edited or removed an attachment, compare your copy with `plugins/skills/bundled` and merge the changes you want. The automatic upgrade leaves your folder in place.

```sh
python3 install.py --home ../ely-profile --update --dry-run
python3 install.py --home ../ely-profile --update
```

For an interrupted replacement use `--recover` instead of `--update`. To undo a completed code update use `--rollback`. Code backups live under `backups/updates`. Restoring an older database needs your independent backup. For a missing reply check the role, model ID, server status, account allowlist and queue before resending.

**Other systems.** End-to-end operation on other Linux distributions, Windows and macOS is still unknown. The full workstation and GameSmith launcher target Linux. A successful setup or lightweight chat session does not verify audio drivers, GPU inference, native plugins or the full editors. Some panels and skill instructions are still in Russian. Irida is a preview and GM is incomplete.

**Please share successes too.** Include the OS version, CPU, RAM, GPU and driver, commit, module, steps and outcome. For audio add the device, sample rate and buffer size. Remove private paths, tokens, keys and chat content.

[Report compatibility](https://github.com/HVOSTOVSKY/Project-Elysium-Beta/issues/new?template=compatibility.md)

[Project Elysium](../README.md) · [Skill directory](skills.md) · [Modules and dependencies](modules.md) · [Operations and examples](operations.md)
