# Set up your own Elysium

[English](guide.md) · [Русский](guide.ru.md) · [日本語](guide.ja.md) · [中文](guide.zh.md)

Use a Python 3.11+ interpreter with SQLite. Run the commands from the root of the checkout. If your shell calls Python `python3` or `py -3`, use that throughout. Start the wizard with `python install.py`, `./install.sh` or `.\install.ps1`. Choose a **new** profile directory. Keep it private and outside any shared repository. A normal installation refuses to overwrite an existing profile. Back up your profile before editing its configuration.

[Подробная инструкция на русском](first-run.ru.md)

## First launch

From a new directory on Linux or macOS, clone the repository and launch the wizard.

```sh
git clone --depth 1 --branch v0.9.0-beta.3 https://github.com/HVOSTOVSKY/Project-Elysium-Beta.git && cd Project-Elysium-Beta && python3 install.py
```

Select a new profile, the name Eliza should use **for you**, personality, model, clients, modules and optional generators. The discovery prompt checks running local servers for model IDs. The name applies to your desktop and configured Telegram owner. Other Telegram users keep their own usernames or given names. A Telegram owner ID grants administrator access. Leave it empty for no owner. Store tokens in environment variables or enter them at the hidden prompt to save them in plain text in the private profile's secrets.json. Environment variables take precedence.

The wizard displays installation paths, model size estimates and system commands before asking for approval. Optional features are `ace` for ACE-Music V1 Flash, `qwen` for Qwen Image 2.1 Turbo editing and `h3` for MiniMax H3 Flash. Enter multiple names separated by commas. See [the pinned component list](../distribution/components.json). Model weights alone can exceed 65 GB. Budget extra space for ACE, Python environments, downloads and compilation. Provide extra search locations with repeated `--search-root` arguments or change the default sibling engine directory using `--component-dir`. Search is limited to known layouts and PATH. Confirm only trusted locations.

For automation, `--features ace,qwen,h3` selects the generators and their required modules. Use `--yes --fetch` to authorize setup and component downloads. System package changes require separate approval or `--install-tools`. The wizard can reuse an existing profile-independent engine directory after an interrupted installation. Existing profiles require the update flow below.

Try a dry run, repeat without the flag, and check the installed roles before connecting a model.

```sh
python install.py --yes --home ./ely-profile --locale en --inference ollama --model llama3.2 --add gm --channels web --dry-run
python install.py --yes --home ./ely-profile --locale en --inference ollama --model llama3.2 --add gm --channels web
python ./ely-profile/run.py roles
python ./ely-profile/run.py
```

Follow the private link in the terminal. Web listens on loopback port 8765. The fragment contains a session key. Close the server with Ctrl+C. You can choose a subset of installed clients with `run.py run --channel web`. Desktop and Web work independently of messengers. For a different language select `--locale ru`, `ja` or `zh` at installation.

## Connect a model

Start a model server separately and use an ID it actually serves. The wizard leaves chat model downloads to you. You can change the endpoint in the profile's `ely.toml` and restart. See the [default endpoints](../src/ely/providers.py) and [connection discovery](connections.md).

- Local options for `--inference` include `llama.cpp`, [ollama](https://docs.ollama.com/api/openai-compatibility), [lmstudio](https://lmstudio.ai/docs/developer/openai-compat), [vllm](https://docs.vllm.ai/en/latest/serving/openai_compatible_server/) and [tabbyapi](https://github.com/theroyallab/tabbyAPI). Override the base URL with `--url`.
- For hosted models set `ELY_API_KEY` in the environment before installation and launch. Choose `--inference cloud --provider openai`, [openrouter](https://openrouter.ai/docs/api/reference/overview), [anthropic](https://platform.claude.com/docs/en/api/messages/create) or `compatible` with a trusted HTTPS base URL. Cloud chat sends conversation context to the chosen service. Tool and image support depend on your model.
- For local Ollama chat with a separate code model use `--inference hybrid --provider openrouter --model LOCAL_ID --code-model REMOTE_ID`. Set `--cloud-url` to override that endpoint. Replace the capitalized IDs with real model names.
- Repeat `--role ROLE PROVIDER MODEL URL_OR_DASH KEY_ENV_OR_DASH` for individual overrides. For example, `--role fast ollama llama3.2 - -` uses the built-in endpoint. Specify an environment variable **name** beginning with `ELY_` for a key. The installer reads your shell environment and stores the names. At runtime you may also put secrets in a private profile `.env` file.
- The last dash in `--role` means the role has no key, even in hybrid mode. Explicit OpenAI, Anthropic and OpenRouter roles require a key variable name. For example, `--role code openrouter writer - ELY_CODE_KEY` uses a separate credential.
- Use `--context 8192` for chat and `--role-context code 4096` for a configured code role. The minimum is 1024 tokens. The role setting takes precedence. Set the context to match the server. This setting does not resize a running server. By default the output budget is at most half of the configured window.
- For local weights, use `--inference llama.cpp --gguf-profile chat "/models/chat.gguf" --gguf-profile writer "/models/writer.gguf"`. Repeat the option for each file. Use unique names of 1–48 ASCII letters, digits, underscores or hyphens. The first name becomes the default unless you select another with `--model`. Profiles share the chat context at setup. You can edit `ctx` and `ngl` (GPU layers, initially zero) under each `[profiles.NAME]` later.
- The installer enables `models`, checks the GGUF header (v2 or v3) and records absolute paths. It leaves the files in place. You need a working `llama-server` on PATH and a free local HTTP port such as `http://127.0.0.1:8080/v1`. The installer does not launch the model or check the tensor data. Leave the path blank if you already run a separate server. Local process controls require a native loopback address without an API key.
- Studios can temporarily unload a running local profile and restore it after generation. They leave independently managed servers alone. If another application occupies GPU memory, free the required memory there before starting a large job.
- `chat` handles ordinary conversations. `/fast`, `/code` and `/vision` send a single request without history. Unassigned roles use chat. A failed request stays on its configured provider. For a local image, install ImageMagick with the `magick` command and try `python ./ely-profile/run.py ask "Describe this" --image photo.jpg`.

<a name="update-or-recover-an-installed-profile"></a>

## Update or recover an installed profile

Close all Elysium clients and stop its background services first. Run these commands from a trusted checkout or unpacked release outside the profile. Replace `./ely-profile` with the existing profile directory. Keep an independent backup of your user data.

```sh
python install.py --home ./ely-profile --update --dry-run
python install.py --home ./ely-profile --update
python ./ely-profile/run.py roles
```

The dry run lists the code paths selected for replacement. The update stages the Python core, translations, launcher, license and installed modules known to this distribution. It checks Python syntax and starts the staged command-line help before replacing files. Existing settings, databases, API keys, downloaded assets, custom plugin directories with other names and installed dependency directories remain in place. Local edits inside a replaced code directory move into the backup. Use a separate profile to change the module selection. The update does not fetch dependencies.

An active studio job blocks the update. A failed replacement restores the previous files. After a process interruption, use `python install.py --home ./ely-profile --recover` from the release directory. To reverse the last successful replacement, use `python install.py --home ./ely-profile --rollback`. The previous code stays under `backups/updates` in the profile. Rolling back code leaves data and any later changes to settings intact. Keep these backups private. Restoring a database after a schema migration requires a separate data backup.

The workstation executable stays in place unless you explicitly supply a matching release. On profiles with an existing workstation, append `--workstation-binary PATH` to the update command. Verify its provenance before use. The installer runs the supplied program with `--forge-catalog` in a temporary directory, checks its catalog and includes the executable in the same rollback as the Python code. A running application may prevent file replacement on Windows.

For a trusted local Git checkout, `python tools/deploy.py --home ./ely-profile --ref HEAD` stages a committed revision instead of the working files. This command runs that revision’s installer without an interactive prompt. It checks local studio activity and the local model service on port 8000. Set `ELY_LOCAL_MODEL_PORT` for a different local port. It cannot detect work running on unrelated or hosted providers. Leave `--legacy-service` off for modular profiles. That option is only for original Linux installations managed by the Elysium user service.

## Standard installation

Omit `--modules` to install the standard assistant. In the default wizard, entering `gm` adds GM to the standard profile. Enter `core,gm` to install a minimal profile with GM. Explicit module lists on the command line keep their original meaning. A compatible core can also [add the standard assistant from the catalog](catalog.md#add-the-standard-assistant). The [module graph](../distribution/modules.toml) covers 35 shared components and a Russian-only gender checker (`voice`). These include every agent, memory, personality, diagnostics and integrations module, plus model routing, the local API and development tools. The [43 shared skills](skills.md) include both GM development and campaign play. Modifying a skill in your own profile keeps the change across restarts.

| Selection | What you get |
|---|---|
| `--add gm,design` | Standard assistant plus GM and design |
| `--modules standard,gm` | Same as `--add gm` |
| `--without rss,briefing` | Standard assistant without RSS and briefing |
| `--modules core` | Minimal installation with the selected channels |
| `--modules skills,memory` | Only those two modules, dependencies and selected channels |

The default client is web chat. The standard profile starts reminders, scheduling, goal recovery, health monitoring and preparation for confirmed habits when running clients. Local reminders wait for a visible web chat to acknowledge them. Optional services require configuration. The `will` module requires explicit activation for independent activity. Installing voice routing alone does not download speech models. External accounts, media studios, GM and GameSmith are separate selections.

The installer places seven tools in the profile with their plugins disabled. Add only the ones you want to activate, for example `--add desktop_control`. The other names are `fs`, `git`, `mcp`, `sandbox`, `selfdev` and `shell`. Selecting a tool activates required dependencies as well. In an existing profile, close the clients and preview changes with `python run.py plugins enable git selfdev --dry-run`. Remove `--dry-run` to apply. Restart the clients to pick up changes. Use `python run.py plugins disable selfdev git` to reverse that choice. Include required plugins explicitly. The command accepts both `desktop_control` and `desktop`. Check the result with `python run.py plugins`. Installation always targets a new folder.

## Choose modules

See the [graph](../distribution/modules.toml) and [source map](modules.md). Separate IDs with commas. A failed mandatory check blocks installation. With `--skip-unavailable` the installer omits unavailable modules and their dependents. Use `--fetch` to let pip obtain missing Python packages in the profile and Cargo fetch build dependencies. Use `--install-tools` only if you want the wizard to invoke the system package manager. This can change your system and prompt for administrator access.

| Choice | What to prepare |
| --- | --- |
| `--channels desktop,web` | Cargo and the desktop build dependencies, or a trusted matching Slint executable via `--desktop-binary`. A graphical session is required to open the window. |
| `--modules music,design --native` | NumPy and SciPy for music and Rust for the [native studio](studio.md). Without native builds you can still write scores and edit layouts. Faust and an audio device are optional for file workflows. |
| `--vcsl` | Opt in to about 6.15 GB of [VCSL samples](vcsl.md) plus staging space. Supply an existing collection with `--vcsl-source`. Files are checked against the manifest. |
| `--modules imagine` | Managed ComfyUI with GGUF and DDRK Omega, exposed as imagegen. Choose a base checkpoint separately or add `--features qwen`. The old remote workflow requires `--external-comfy` and a running server. |
| `--modules gamesmith` | Steam, plus Wine or Proton outside Windows. Point `--steam` at a nonstandard installation. |
| `--modules avatar,video` | Blender for a character you supply as `avatar/avatar.glb`. FFmpeg and ffprobe for clips in `video/import`. Paths are relative to your profile. |
| `--modules stt,tts` | Speech recognition defaults to faster-whisper. Neural speech prepares ZONOS3 Mini and CosyVoice3 with Eliza’s studio voice. Use `--basic-tts` for eSpeak or `--tts-model` for Piper. |

The default recognizer downloads its Small model on first use. To reuse a local CTranslate2 model, pass `--stt-model /path/to/model`. Keep the weights, configuration, tokenizer and vocabulary together. Set `download = false` in the installed `[stt]` section to require a local directory or cached snapshot. Check for `model.bin`, `config.json` and `tokenizer.json` if an offline profile reports missing files. Choose `--stt whisper.cpp --stt-model /path/to/model.bin` for an existing whisper-cli installation. Only Russian profiles include the optional GigaAM worker.

For Japanese eSpeak, the installer checks for Janome and includes it in the dependency plan when needed. Approve the plan or use `--fetch` to install missing Python packages. Piper, ZONOS3 and CosyVoice3 receive the original Japanese text. Existing basic Japanese profiles need Janome in their runtime to read kanji. Proper names may need a phonetic spelling.

When Telegram and `stt` are both enabled, an allowed private chat can send voice messages, audio or video notes. An interrupted GigaAM transcript with an empty active interval is withheld. For photos, the main model keeps the caption and answer in the guest conversation and drops the pixels after the turn. A dedicated vision model receives a separate request without the conversation history. To disable photo analysis, set `vision = false` in `[model]`. With the drawing tools enabled, an explicit edit or collage request can still supply temporary reference files to the drawing engine. Only the instructions go to the language model for that request. Send the instructions and reference images together. Selecting a cloud provider can send media or transcripts outside your device. Temporary downloads are removed after processing. Media captions and dictated commands are handled as conversation input.

With `tts` installed and `attachments = true` in `[telegram]`, a private chat can enable or disable automatic voice replies from the main menu. The preference applies only to that chat. Voice messages and round video messages get a spoken follow-up by default. Regular audio attachments are transcribed. An explicit request can enable speech for one reply. A request for text only suppresses speech. For engines that produce WAV, install FFmpeg with the Opus encoder on the host.

The bot confirms the text first. A pending text retry preserves the speech request without repeating recognition. Audio delivery is best effort. A restart after text confirmation, a full speech queue or a synthesis failure can leave a text-only reply. For GigaAM, set `download = false` in `[stt]` to require local weights under `speech/gigaam` in the profile. The health check reports missing weights and tokenizer files before first use.

Try `python ./ely-profile/run.py listen voice.wav` and `python ./ely-profile/run.py say "Hello"`. Use the same interpreter you installed with.

## Local model tools

Run these optional tools from the source tree. Use an isolated Python environment. For the GGUF utility, install the reader and its dependencies with `python -m pip install "gguf>=0.17.1" "numpy>=1.26"`.

```bash
python tools/mtp_graft.py base.gguf donor.gguf combined.gguf
```

The donor must contain the same base block range followed by its NextN prediction blocks. The utility checks the architecture, layer counts, embedding and attention dimensions, byte order and ordered vocabulary. It keeps the base tensors and copies only the donor's prediction blocks. It requires a new output path, enough space for the combined file and a filesystem that supports hard links. Structural checks cannot predict decoding quality or speed. Benchmark the combined file with your chosen runtime.

For speech, use a Python environment with the dependencies required by your local CosyVoice installation, including Torch, torchaudio, NumPy and SoundFile. The utility looks for the engine in `engines/CosyVoice` under the public profile. Set `ELY_HOME` if the profile is elsewhere. Supply a reference clip you have permission to use and transcribe its words in `--prompt-text`.

```bash
python tools/cosyvoice_smoke.py --model weights --reference sample.wav --prompt-text "Good morning." --text "Welcome back." --out render.wav --cpu
```

The tool checks the output sample rate and rejects silent or nonfinite results. A successful render replaces the specified output file. The reference file must be separate. The test suite uses small synthetic GGUF files and a simulated voice engine. It does not download weights.

## Offline avatar tools

These utilities run from the source tree. They do not install or replace the avatar in a running profile. Use your own files and choose new output paths. Basic VRM 0.x viseme binding and sparse morph conversion use the Python standard library. Other utilities use the optional `avatar-tools` dependencies listed in `pyproject.toml`.

```bash
python -m pip install "numpy>=1.26" "Pillow>=10" "scipy>=1.11"
python -m tools.asphodel_vrm rig.vrm edited.glb rebound.vrm
python -m tools.eliza_visemes input.vrm speech.vrm
python -m tools.eliza_vrm_sparse speech.vrm compact.vrm
python -m tools.bake_moves poses.glb --out moves.js
```

Run only the commands that match the input. Viseme binding needs the existing mouth targets `Fcl_MTH_Close` and `Fcl_MTH_Small`. The sparse converter expects a single embedded buffer and processes float VEC3 position and normal deltas. Motion conversion uses the bone and clip names in `tools/bake_moves.py`. For instance, a skeleton with a `pelvis` node and an `Idle_Loop` animation produces the `idle` clip. For a compatible bank containing `heart_phone` and `heart_wave`, run `python -m tools.eliza_contacts moves.js corrected.js` to adjust hand placement. The source archive contains no motion datasets or personal models.

The Asphodel tool targets compatible VRM 1.0 rigs. Export an embedded GLB from Blender with unique matching node names and named morph targets. The face mesh must carry the Japanese shape names in `tools/asphodel_vrm.py`. The exporter remaps expression and spring references by name, transfers collider endpoints and applies the MToon preset. An optional skirt uses 16 six-joint chains (`Petal00_0` through `Petal15_5`) and requires four leg contact groups. Supply a fresh output filename. No model or textures are included.

## Linux workstation

The `workstation` channel starts the Rust/Slint editor and its private profile API. It includes the instrument rack, sequencer, mixer and visual editors. The `desktop` channel starts the lightweight chat client. Select one desktop client per process.

The panel can start without NumPy. On Linux, the avatar's rhythm response uses NumPy and the `parec` command to analyse the default sound output while the panel polls the avatar. Each poll requests another minute of analysis. If NumPy is unavailable at the first request, the panel skips sound analysis for that run. Restart the client after adding the library.

Use Python with SQLite and a Rust toolchain supporting edition 2024. For Linux source builds the wizard checks Cargo, a C++ compiler, pkg-config and development files for ALSA, EGL, fontconfig and xkbcommon. Supported package managers can install missing tools after approval. Check your distribution’s Rust version before building. FFmpeg and ffprobe are required by the video module. For interactive video playback install libmpv 2 at runtime. The player can use an absolute path set in `ELY_LIBMPV` to a trusted library. On Linux it can also load `libmpv.so.2`, on Windows it looks for `mpv-2.dll` or `libmpv-2.dll` next to the executable and on macOS for `libmpv.2.dylib` in the library directories. Windows and macOS runtime support is experimental. Use an isolated Python environment and a new profile directory.

```sh
python -m venv .venv
. .venv/bin/activate
python install.py --yes --fetch --locale ru --inference ollama --model llama3.2 --channels workstation --add studios,gm --home ./ely-profile
python ./ely-profile/run.py plugins
python ./ely-profile/run.py
```

Choose the exact installed model ID. Change `[roles.chat]` in `ely.toml` to switch the default. See [connections](connections.md) for other providers. No model weights or private profiles are included. The installer builds the editor in release mode. With a trusted existing binary supply `--workstation-binary PATH` instead. Use `--dry-run` to inspect the selected modules. Omit `--fetch` when dependencies are already available locally. Do not run two clients against the same active profile.

To test a Linux binary in a disposable directory, run `python tools/check_workstation.py PATH_TO_BINARY`. The test compares factory banks, checks VCSL mappings, renders audio and graphics, installs a fresh profile and reopens a campaign across processes. It does not download sample audio.

Background routines require explicit selection in `[services]` via `enabled = ["will"]`. Individual feature flags still apply. To turn on autonomous activity also set `enabled = true` under `[will]`. Review permissions before enabling filesystem, shell or desktop automation.

## Game master

Select GM in the installer. In Telegram, open **Menu → Game** or use the **Game** shortcut. Choose **New campaign**, reply to the title prompt and complete the character sheet. To play a ready-made scenario, choose **The Salt Ward**, pick a role and reply with a name. Model-backed questions require a working model. The Telegram client also needs the settings below.

To create your own setting in Telegram, choose **Game → Campaign builder**. Enter a **Setting** and an **Opening**. For example, start at an empty harbour where a ferry has just returned with nobody aboard. Leave **Character** blank to fill out the character sheet later. An empty **Story goal** leaves the ending open. You can still limit travel to known routes.

The builder remembers one draft per user and bot for seven days after the last edit or visit. **Start campaign** saves a separate game and clears the draft. **Discard draft** asks for confirmation. Neither action requires a model.

For help, use **Suggest an opening** or **From a description**. Check what you are about to share before pressing **Ask the model**. The selected provider may be a cloud service. You can review the proposal, apply it to the draft or go back without changing the fields. Applying a proposal leaves the final decision to start the game with you.

The desktop game panel and Mini App have their own controls. See the [interface walkthrough](release/gm-scenarios.md) for creating a world, changing outfits and resuming a campaign across clients.

The public game tools take explicit campaign keys. Scripts written against an implicit active party require migration.

### View a character and request a portrait

In a private campaign, open **Heroes**, select a character and choose **Character sheet**. Appearance, conditions and backstory have their own sections. Open **Progress clocks** from the scene to check active goals and threats. Reading a sheet or a clock leaves the turn unchanged.

**Show character** displays the portrait description for the selected hero. With Imagine installed, a working model selected and Telegram attachments enabled, the owner can confirm the request with **Draw portrait**. Check the description before confirming. Changing the campaign or cancelling invalidates the confirmation. If delivery is uncertain, check the original chat topic before requesting another portrait.

### Care for outfits and refresh a look

Select a hero before opening **Wardrobe**. At home, move an item between storage and the character’s bag. **Pack** takes it along for the next trip. **Wash** is available for dirty, wet or creased garments. A wash removes creases and moisture, reduces wear by 15 points and leaves tears intact. Each midnight adds 7 points of wear to clothes the hero has on, up to 100. Travelling in rain wets exposed layers. They dry after three game hours.

Use the appearance editor to apply a look or touch up an individual feature. Ordinary makeup smudges during sleep or after 12 game hours. Every 10 points of makeup skill add two hours. Lock a feature to keep it through a wash. If the hero removes makeup before bed and applies a new look after waking, the new look starts fresh.

| Finish | Chips after | Wears off after |
| --- | --- | --- |
| Polish | 5 days | 10 days |
| Gel polish or shellac | 14 days | 21 days |
| Gel extensions or acrylic | 21 days | 28 days |

A saved nail colour without an explicit finish follows the polish schedule. Nail shape and length survive wear. To try a different finish, unlock the manicure first. Game time starts counting on the first turn after upgrading an older save.

### Keep a hero diary

Open a character’s sheet, choose **Hero diary** and select **Start diary**. In a private Telegram conversation, the diary sits beside the party journal. In the Mini App, open the hero tab. For example, record a character’s Focus at 14 and raise it to 47. **Before and after** will show the difference. If Focus returns to 14, the comparison clears and both changes remain in the dated entries.

The diary follows the character through renaming. It keeps up to 60 entries including short notes of up to 200 characters. Each automatic entry lists up to six changes. The comparison shows up to 24 differences. Clearing the diary requires confirmation and removes the starting snapshot. Anyone with access to the character sheet may be able to read it. Keep sensitive information out of campaign saves.

### Finish an interrupted scene

If the game saved a move but lost the narration, check the current turn before entering another action. **Retry scene description** asks the configured narrator for that turn again. It reuses the saved roll and clock. If you bought something, your balance and inventory already reflect the purchase. A successful description may advance a quest when it confirms the player’s stated goal.

In Telegram, reopen the party to get a fresh button. Only the owner can request this in a shared topic. The control also appears in the Mini App scene and the desktop quick actions. It is only available for the current saved turn. A later move, an edit or undo can invalidate it. The game makes no automatic request on startup.

### Start a campaign

Open **Game** and create a campaign. Describe your character, give the opening scene a setting and enter one world fact per line. You can play freely or set a victory condition. The option to follow mapped routes works in either mode.

In the Mini App, expand **Story settings** on the second page. Choose a cast size, a narrative style and any specific preferences for pace or point of view. Choosing another pace replaces the earlier one. You can go back to change the opening without losing the rest of the form.

By default, supporting characters come from the bundled cast. If you opt into generation, the configured model receives the setting, era, character description, opening, objective and narrative preferences. The model may run in the cloud. To keep this step local, leave generation off. If generation fails, retry or turn it off and start again.

### Set up a fight and hand over a turn

Open a free campaign and choose **Game Master → Party and combat** on desktop or **Party** in the Mini App. On desktop, a name is enough to add a hero. For a scout with 18 HP, enter `Mira | Scout | 18`. To keep the default role and set HP, enter `Mira | | 18`. The remaining fields are player, strength, weakness and backstory. For an opponent, try `Guard | 30 | 11 | d2` to set health, defence and damage.

Use the arrows to set the order. **Sit out** keeps a character out of this encounter. At least one hero with HP must participate. Review the order before choosing **Start combat**. Changes to the campaign reset the draft order.

The active hero can attack a target, cast an available spell or pass. On an opponent's turn the header names the opponent and the sheet belongs to the responding hero. If you are viewing another sheet, switch back to the responding hero to play. **End combat** keeps the opponents in the campaign.

For a private Telegram campaign, select its **Telegram** entry on desktop. Reopen the party after switching clients so that the controls reflect the latest turn. A local campaign with the same name has a separate history.

### Give a hero a routine

In a free campaign, select your character and open **Habits**. Choose **New habit** to set a trigger and write a short action, such as “Lock the door” before sleep. You can disable the entry without deleting it. Most habits add a line to the story. Some, such as breakfast, also affect the character’s needs.

The desktop Game Master, Telegram and the Mini App all offer **Presets**. The choices depend on the setting and the character. Each hero can have up to 40 entries, including disabled ones. **Add all** appears when every remaining preset fits.

For a routine that grows out of play, try “In the morning I drink coffee.” Repeat the action in three accepted turns spanning at least two game days. If you repeat it three times on the first day, try it once more on another day. The game recognises a limited set of phrases. **Learning progress** shows the counters for the selected character. **Reset counters** clears unfinished repetitions after confirmation and keeps established habits.

On the desktop, search for **Habits** in the Game Master. To add one routine, click its name under the appropriate trigger. **Add all** asks for confirmation. Both that confirmation and the one for clearing unfinished repetitions apply to the current character and turn. If another player has moved, refresh the sheet before trying again.

### Manage a quest or an investigation

In a free campaign, open **Game Master → Quests and clues** on desktop. Try `Harbor | Repair the pier | Find timber;Build`. The first step becomes current. Add another step or assign the current one to a contact. **Finish step** advances to the next step. **Complete** and **Fail** close the entire quest. Closed quests remain available for reference.

In the Mini App, open the journal and expand **＋ Quests**. Enter the title, objective and steps in separate fields. Separate steps with a semicolon. Expand a quest to see its description, assignments and progress. To link evidence, select two different clues in the journal and save the link. Confirming one clue leaves the other unverified.

In a conversation with Kai, try “Kai, please find the compass.” if the current step is “Find the compass”. The character needs to be present and understand the hero. Check the journal for the assignment. With narration on, the game can also recognize a step played by the hero when the action and the outcome agree. Recognition covers a limited range of phrases. Use the journal when the game cannot identify one step.

The journal holds 60 entries. When it fills up, the next new quest replaces the earliest closed entry. If all 60 are active, close a quest before adding another. Editing a quest keeps its position. Starting a quest with the same title as a closed one creates a separate entry.

### Change one character’s appearance

Choose the hero first. In the Mini App, open the character sheet and expand **Appearance**. Save each field separately. Use **Makeup and nails** to try a look, then lock any shade you want to keep when switching presets or washing off makeup. The nail lock applies to all currently selected nail details. You can still change a specific detail explicitly. To remove an entry from the desktop **Body** form, type a single hyphen in that field and save.

### Edit contacts, languages and daily life on desktop

Open **Game Master → People**. To introduce a character, enter a name and a role separated by a vertical bar, such as `Kai | Pilot`. Use the character card to set a goal, schedule or relationship. The **Belief** field records a mistaken belief. The birthday uses day and month, for example `14.03`. Enter a single hyphen to clear an individual profile detail.

In **Languages**, add a language your hero knows. Edit the list for someone nearby with comma-separated names. A leading `+` or `-` changes just one language. **No shared language** indicates a barrier for the selected hero. Disabling the language system removes this warning. **Daily life** lets you set a 24-hour alarm such as `07:15` and turn it off again. Choose a different section to start at the top of its form.

### Change a hero’s appearance

In the desktop Game Master, open **Ancestry and features**. In the Mini App, open the same section on the character sheet. Check the selected character first. For instance, add wings and set the voice to “Quiet”. Those details belong to this character alone. Enter a single hyphen to remove a custom field.

To change from a human to an elf over time, choose one stage per day or one stage every three days. There are three stages. You can pause the clock for this transformation, advance a stage manually, go back one stage or cancel the transition. Once it finishes, **Restore previous ancestry** returns the character to the last completed form. The instant option skips the wait.

### Change the campaign’s narration

Open **Campaign** in the desktop Game Master or expand **Campaign** on the Mini App’s rules tab. Changing the era affects everyone and can change which routine presets are available. Select **Siege** for short scenes with time pressure, scarce resources and moral dilemmas. To change only one aspect, open the relevant group and toggle it. **Restore default narration** clears the selected directions. Hero features and the setting stay in place.

### Edit a hero and campaign in a private Telegram chat

Open **Heroes**, select a character and tap **Character sheet**. In a custom campaign, the sheet offers two kinds of changes outside combat.

- **Ancestry and features** applies to the selected hero. Choose **Features → Voice** and reply directly to the prompt in the same chat topic. Enter `-` to clear the field. **Distinctive traits** toggles features such as wings. To become an elf gradually, choose **Start transformation → One stage every three days → Elf**. You can pause, resume, step forward or backward, and cancel an unfinished change. Check the sheet for the current stage and pace.
- **⚙ Campaign** applies to everyone at this table. Select the era, supporting cast and narrative themes. Choose a narration style to apply a preset, then refine individual options. **Restore default narration** asks for confirmation and retains the current era, themes and character details.

If you switch characters or another turn is saved while you are answering a prompt, reopen the sheet for the intended character. Editing controls on the private sheet are unavailable in a shared forum topic. In clients without rich messages, the same details are sent as plain text.

### Run a game in a Telegram forum

A private chat needs no group configuration. For a shared table, select **GM** and **Telegram**. The installer includes the button interface even in a minimal profile. Enter the private IDs of permitted players and the owner's private ID. In the optional forum field, enter a negative group ID followed by the player IDs, for example `-1007:72,73`. Separate multiple groups with spaces. Each player must already be on the Telegram allowlist. Only the first administrator can switch between shared and separate tables.

For a new profile, set `ELY_TELEGRAM_TOKEN` privately and replace all three example IDs with your own values. Repeat `--telegram-game-group` for additional forums.

```sh
python install.py --modules core,gm --channels telegram --telegram-users 72,73 --telegram-owner 72 --telegram-game-group=-1007:72,73
```

For an existing profile with GM and the Telegram extension, merge these values into `ely.toml` and restart the polling client. Keep the rest of the Telegram settings.

```toml
[telegram]
enabled = true
allowed_chats = ["72", "73"]
admin_chats = ["72"]

[telegram.game_groups]
"-1007" = ["72", "73"]
```

**Everyone who can read the topic can see the game and any character details shared there.** Choose a dedicated forum. The allowlist controls who can play. The group menu exposes only **Game**. Each participant should open their own menu to get buttons bound to their account. After someone sits at the table, ordinary text received by the bot from allowed players counts as moves. Reply directly to a bot message if the bot only receives replies. Leave the table to stop playing.

In your own menu, open the campaign and choose **Heroes → Add character**. Reply to the bot's questions in the same topic. Two players can fill in their sheets at the same time. Cancelling yours leaves the other player's answers intact. If a turn changes the world before you save, reopen the sheet. After an upgrade, restart any unfinished forum sheet or table proposal that the previous version recorded without an author. Private drafts keep their progress.

Choose your character under **Heroes** before sending moves. The bot remembers your choice for this campaign across restarts. Other players can choose the same hero. During combat the initiative order decides who acts. Browsing another campaign leaves the shared table in place. To switch the whole group to another game, select **Leave game**, open the other campaign and choose **Join the table**.

In a forum battle, check the character name and the round before you act. After your attack, your menu stays on your character. If the next player is the target of the enemy’s move, that player opens **Scene** in their own menu and chooses **Enemy turn**. When the turn returns to you, refresh the scene for new buttons. Choosing a different hero under **Heroes** invalidates the previous character’s action buttons, even within the same turn. In a private chat you can play the whole party in order.

The owner can turn **Stream replies** on or off in Mini App settings. This setting applies to the bot. With streaming enabled, an answer to a question about the scene can appear in stages. In narrated play, the bot can also show complete sentences as the narrator writes them. Private chats use Telegram drafts when available. In a forum, the bot edits one temporary message in the originating topic and requests its deletion after delivery. Everyone with access to the topic can read this preview. Turn streaming off if only the final answer should be visible.

Short answers and providers that return the entire scene at once may skip the preview. The final message carries the action buttons. Stopping an in-progress narration does not undo a move the game has already recorded.

A forum starts with one shared table. Once everyone is out of play, the owner can select **Separate games by topic**. Previous games stay in General. Switching back keeps the separate saves for the next time you split the topics. The bot credential is part of the forum identifier. A replacement token opens a different game space.

Private Telegram topics have independent conversations and games. Work delegation, shared panel history and moderator access stay in the main private conversation.

## Add a messenger

Provide comma-separated ID lists. Set the indicated token in your environment before running the installer and client. Use dedicated rooms and a single consumer per account. Messages cross the selected chat service. Remote conversations start with guest privileges. The Telegram owner work link below is optional and grants administrator access.

| Channel | Settings |
| --- | --- |
| [telegram](https://core.telegram.org/bots/api) | `ELY_TELEGRAM_TOKEN` and `--telegram-users` with private user IDs. Use polling with no active webhook. |
| [miniapp](https://core.telegram.org/bots/webapps) | Include Telegram settings and choose a public HTTPS `--origin` or `--quick-tunnel` with cloudflared. Only the dedicated listener on port 8766 should be exposed. |
| [discord](https://docs.discord.com/developers/resources/message) | `ELY_DISCORD_TOKEN`, `--discord-users`, `--discord-rooms` with channel IDs. Enable message content access and allow the bot to read history and send replies. |
| [matrix](https://spec.matrix.org/latest/client-server-api/) | `ELY_MATRIX_TOKEN`, `--matrix-url`, `--matrix-users`, `--matrix-rooms`. Use full Matrix IDs and unencrypted rooms. |

Discord and Matrix start with new messages. Keep the profile database to preserve cursors. A lost acknowledgement can lead to a duplicate reply on Telegram.


### Extended Telegram features

In the standard profile, `--channels telegram` includes formatted replies, delivery receipts and the service for subscribed morning briefings. Selecting `--channels miniapp` adds both the Telegram extension and the enhanced Mini App. With an exact module list, include `telegram_tools` or `miniapp_studio` explicitly. Only the Mini App listener goes behind your HTTPS proxy. Never forward the workstation API. For a stable address, use `--origin https://mini.example.org` and route that host to the Mini App (by default `127.0.0.1:8766`). The enhanced Mini App sets the Telegram menu button in permitted private chats. Owner-only mode limits this to listed administrators.

Alternatively, with `cloudflared` on the service PATH, accept the Cloudflare prompt in the wizard or explicitly select `--channels miniapp --quick-tunnel` in the standard profile. This saves `quick_tunnel = true` under `[clients]`. Every launch with the enhanced Mini App and Telegram opens a temporary public HTTPS endpoint through Cloudflare. Requests and Telegram sign-in data travel through that service. The app refreshes the button on URL changes and attempts to restore the commands menu on clean shutdown. To disable the route, stop the app and remove the setting before restarting. Use one of the two options at a time.

Incoming Telegram documents can supply text from TXT, Markdown, CSV, TSV, DOCX, PPTX and XLSX. PDF previews require `pdftotext`. Text previews are limited to 12,000 characters. Images and extracted text enter the conversation and may be sent to the configured provider. A sticker supplies its emoji and pack name. Albums are collected per chat before processing.

Owner notifications and attachment delivery are disabled by default. To opt in, set `notifications = true` and/or `attachments = true` in the existing `[telegram]` section and specify `admin_chats` with an ID already in `allowed_chats`. This does not grant chat participants local administrative privileges.


### Drawing and personal context

Use `--add imagegen` with the Telegram channel to install the drawing controls and the ComfyUI integration. In **Drawing**, choose the aspect ratio for this chat. The primary administrator can select an installed model, return to automatic selection, adjust the sampler and review blind pairs from completed comparisons. Changing the engine affects all chats. The menu does not install model weights or start a generation server.

For delivery from ComfyUI, enable attachments and configure the workflow to save its output in the profile’s `output` folder. Set `output_dir` under `[comfyui]` to that same absolute directory. Keep unrelated files outside this directory. The profile root is not an approved export location. The local image generator uses `imagegen/out`.

The memory overview shows counts for the current conversation and up to six confirmed facts. The mood link is independent of the lesson link. A prepared habit provides context for a reply when the user brings up the topic.

### Telegram queue and optional owner work

With the Telegram extension, the polling client stores incoming messages in the profile database before advancing its cursor. The client can receive new messages during a model turn. Send `/stop` to discard waiting messages from that private chat and stop the active turn between steps. Use `/forcestop` to request cancellation of the current agent call. Actions that already ran may still have effects. Back up the database as private data because it can contain pending message text.

In a private chat, the Telegram client can show a draft as a reply is generated. The stop button applies to the matching active draft in that chat. If the bot reports that drafts are unsupported, the client updates one temporary message and requests its removal when the turn ends. A timeout disables the preview for that turn. A final reply is delivered separately. The client checks the recipient again before each part and before retrying a rejected rich message in plain text.

To grant a moderator access to model and service controls, put the private chat ID in both `moderator_chats` and `allowed_chats` under `[telegram]`. Only direct text goes to the moderator agent. Forwarded messages and media use guest tools. The moderator has a separate conversation and cannot resume owner work. The client checks the role again before processing queued requests and sending replies. Remove the ID from `moderator_chats` and restart to revoke this access.

**Administrator access is disabled by default.** To allow your own direct text messages to use administrator tools and resume work in Telegram, enable the standard Telegram client and the goals service. In the existing `[telegram]` section of the profile's `ely.toml`, set `enabled = true` and set `owner_work_chat` to the quoted numeric ID of your own private chat. The same ID must be first in `admin_chats` and present in `allowed_chats`. Restart the client. Anyone who controls that Telegram account could now act with administrator privileges through this bot. Review the enabled tools and approval settings before opting in.

Only direct text qualifies. Forwarded messages, media, menu callbacks and other administrators stay outside this link. Each work session is tied to the bot credential and the private chat. Changing the credential breaks automatic recovery for that session. An unfinished action whose result is unknown blocks automatic replay. Inspect the outcome before continuing. Remove `owner_work_chat` and restart to disable access. The mood, lesson and panel sharing options remain independent.

While the client's Telegram queue is running, the desktop and the owner's Mini App can list and pause tasks from this bot's private chat. Open the task list and select the task by title. If a Telegram task disappears, check that the original bot is running and that the chat still has owner access. Stopping the queue hides these tasks without deleting them. A task paused from the desktop stays paused after a restart.

The first administrator in `admin_chats` must also be in `allowed_chats` to see the following controls in their private Telegram menu. They are independent of `owner_work_chat`.

- **Skills** lists installed skills with drafts first. Open a draft to read its instructions before approving it or confirming removal. If the draft changes, reopen it before acting. Approved drafts become eligible for skill suggestions.
- **Settings** lets you choose whether the morning brief starts a model and whether memory processing switches models. These choices apply to the whole profile and are shared with the Mini App. Each option appears when its corresponding service is available.

### Check computer load in a private Telegram chat

To display **Computer** in the main menu, activate the optional `desktop_control` integration and enable Telegram. Set `computer_chat` in the existing `[telegram]` section to the quoted ID of your private chat. Use the first entry in `admin_chats` and include that ID in `allowed_chats`. Restart the client and open the menu in the main private chat. Leave `computer_chat` empty to disable this panel. Work, mood and lesson permissions do not enable it.

**Refresh** requests a new CPU and RAM sample and shows temperatures, GPU load and VRAM when available. The panel omits process names, volume paths, screenshots and clipboard text. It uses Linux system counters or the optional `psutil` package on systems without procfs. After an interrupted delivery, refresh to request current readings. The delivery queue only retains a prompt to refresh.

The desktop integration also provides local automation tools. On Linux, loading it and checking these counters do not start the input helper. An input action can start the user service for the current session without enabling autostart.

### Share a conversation with the workstation

In the workstation panel, the chat toggle links the panel to the first private administrator. Confirm the account in `admin_chats` and `allowed_chats` before you enable sharing. The panel can send questions and answers to this account even when administrator work is off. **For two-way history**, enable `owner_work_chat` as described above, then turn on sharing in the panel. If sharing was already on, turn it off and on again. This setting applies to the workstation panel and its local web interface. The smaller standalone web client has a separate conversation.

The next direct text from this account can use earlier panel messages as context. The panel displays replies from both clients. Forwarded messages, files, other users and game turns stay separate. Work and permissions remain tied to the original Telegram session. Switching sharing off stops incoming linked turns and keeps the existing panel transcript. Starting a new conversation archives that transcript. A pending message from an earlier link cannot join a new one.

When Will is enabled, Eliza uses recent panel messages to choose follow-up topics. A linked turn counts toward your activity and diary while the private owner link is active. Turning sharing off keeps local turns available and excludes linked turns from those suggestions. A new conversation clears the previous panel topics from the suggestion list. This leaves saved facts, past diary entries and the archived transcript intact. Older profiles may have only the original session label for an entire conversation. Elysium uses that label for messages without individual scope information.

The panel checks the connection again before it forwards progress, files, stickers and replies. Disconnecting and reconnecting the same account starts a new link. A reply still in progress stays on the panel. A message that Telegram has already received remains in the chat. The panel keeps its local image and download links. Telegram receives the text and any separately approved attachments.

### Choose a sticker pack in Telegram

A pack is a local catalog of Telegram stickers that your bot can already send. Place a UTF-8 file named `pack.json` in a separate folder for each pack, for example `stickers/Spring/pack.json` under the profile directory. Replace the sample ID with a sticker `file_id` available to this bot.

```json
{
  "name": "Spring",
  "stickers": [
    {
      "file_id": "REPLACE_WITH_THIS_BOTS_FILE_ID",
      "emotion": "welcome",
      "words": "hello hi",
      "when": "Greeting someone at the start of a conversation"
    }
  ]
}
```

1. Open the bot's main menu in the first administrator's private chat. **Sticker packs** appears when there is a readable catalog with at least one usable entry. The bot lists the folder names, eight per page.
2. Tap a pack to use it for this bot and the desktop panel. A check mark identifies the current selection. The profile stores it in `stickers/active`. If the catalog changed while the menu was open, reopen the menu and select it again.
3. Reopen the desktop sticker picker to refresh its contents. To forward a sticker from the desktop, enable conversation sharing and Telegram attachments before choosing the sticker.

Each entry needs a `file_id` and an `emotion`. The optional `words` field supplies synonyms. Set `rare` to `true` for stickers Eliza should use only when explicitly selected. Set `owner_only` to `true` to keep an entry out of the general catalog. Choosing a new pack preserves the pause between automatic sticker replies. Keep the pack files and IDs in your own profile. The public package contains no personal sticker collection.

### Let Eliza start a conversation

To allow occasional messages when the panel is closed, install the Telegram and Will modules, pin the private owner with `owner_work_chat`, enable Telegram notifications and add `"will"` to the existing `[services].enabled` list. Keep the other services you already use. Merge these settings into `ely.toml` and restart the client with Telegram enabled.

```toml
[will]
enabled = true
initiative = true
telegram = true
study = false
draw = false
```

This starts the Will service, including its background routines. Review its permissions before enabling it. Sending an illustration also requires `draw = true`, an available image generator and Telegram attachments. Conversation sharing is optional. The bot skips unsolicited messages during a campaign and while a request for quiet is active. A pending opener expires after ten minutes. If you disable the service or remove the owner link, the queue checks the new permissions before trying delivery again.

### Move an existing ACE recording into the Telegram library

Eliza and the Mini App look up Telegram tracks under `telegram:ID`. Older recordings and some panel sessions use `tg:ID`. The libraries are separate. To move a recording, close clients using that profile. From the checkout, run the preview with your profile directory and the numeric ID of the **private** Telegram chat.

```sh
python tools/migrate_ace.py --profile "PROFILE" --chat-id 123456
```

Replace `PROFILE` and `123456` with your values. The preview lists eligible recording IDs without changing files. Append `--apply TRACK` to the same command for one listed ID. The recording leaves the old library and becomes available to this Telegram account after restart. No audio is uploaded. To reverse the move, close the clients and use `--restore TRACK` instead. Restoration refuses to overwrite subsequent edits.

The tool only transfers a completed track whose FLAC master and MP3 preview are present in `music/generations` at their original paths. It keeps a sibling `.before-telegram` backup of the metadata. It excludes uploads, chat topics, other accounts and unfinished exports. It does not relocate audio or rewrite project files.

After the move, open the Mini App from the destination account. Check normal playback first. With FFmpeg available, the softened preview generates a separate `.soft.mp3` from the FLAC. The original FLAC and standard MP3 stay unchanged.

### Local owner notifications

For the public web client, set `ELY_PANEL_SESSION` to the secret after the hash in the current private web address. Keep that value local. Set `ELY_PANEL_PORT` if the web port differs from 8765. From the source checkout run `python tools/codex_say.py "Render finished"` to request delivery to the first private administrator. This requires owner notifications. Optional repeated `--file` arguments require attachments and files from permitted profile export directories. The client checks the full file list before sending. A partial delivery failure can still leave earlier items in the chat. Without `ELY_PANEL_SESSION` the command targets the legacy local panel on port 8770. The Mini App does not expose this endpoint.

### Shared chat with Telegram

Enable Telegram and configure your private ID as the first administrator and an allowed chat. In the local owner panel, turn on the shared chat with Telegram. The panel can now send the question, reply and task progress to that chat. Progress updates edit a single status message. The Telegram progress setting controls those updates separately. Switching to a different administrator requires enabling sharing again for that account.

Use a separate chat for material that should stay local. Turning sharing off stops future mirroring. Previously delivered messages remain in Telegram. This setting does not grant remote administrative access.

## Video captions on macOS

Timeline captions require the FFmpeg `drawtext` filter. Check your current build with `ffmpeg -hide_banner -filters | grep drawtext`. If it is missing, install [ffmpeg-full](https://formulae.brew.sh/formula/ffmpeg-full) and put its tools first on the search path before starting the application.

```sh
brew install ffmpeg-full
export PATH="$(brew --prefix ffmpeg-full)/bin:$PATH"
```

### Personal lesson review

Use `/lesson` in local chat to review learning rules offline. You can use `/lesson list 2`, `/lesson show 7`, `/lesson accept 7` and `/lesson reject 7` with your own page and lesson numbers. To share lessons with your private Telegram conversation, explicitly set `lesson_chat` in the existing `[telegram]` section to the same numeric chat ID as the first entry in `admin_chats`. The ID must also be in `allowed_chats`. Restart the client. This links lessons across local sessions, the internal learning process and that Telegram chat. Reviewed text may be sent to Telegram and relevant approved rules may be passed to your configured model. Leave the field unset for local use only. Changing the first administrator will break the link. Removing the setting and restarting disables sharing for future requests.

### Interrupted Telegram replies

When a connection fails before a request goes out, the queue can retry after checking the recipient's access. An explicit rate limit also allows a retry. If the connection breaks during delivery, Telegram may already have accepted the message. The client logs `Telegram delivery unconfirmed` and stops that reply, including any remaining parts and voice playback. Restarting the client preserves that decision.

Check the conversation before asking for a missing part. If the reply concerned an action such as a file edit, check the result before asking Eliza to repeat the action.

### Telegram routines and private links

In a private chat, open the main menu and select **Routine**. The morning briefing belongs to that chat. Administrators can review the evening recap and manage scheduled tasks when those modules are installed. Reply to a time prompt with a 24-hour time. For a new recurring task, choose the days and reply with a time and an instruction, such as `09:15 Water the plants`. Review the preview before saving.

By default, mood stays separate between Telegram and local sessions. To share it, set `mood_chat` under `[telegram]` to your own private chat ID, enable Telegram, and list that ID first in `admin_chats` and also in `allowed_chats`. Restart the application. The most recent mood can be carried into the local profile. Removing the link stops future sharing and preserves the existing local mood. This setting grants no access to other local data. The lesson link is separate.

The watchdog checks the installed modules, Python syntax, bundled skill headers, locale packs and a temporary database. It writes the result to `health/nightly.json` inside the selected profile. The full developer test suite is a separate check.

## Reusing an installed module directory

For a separate data profile you can set `ELY_PLUGIN_DIR` in the launcher environment to the absolute path of an existing, trusted, unpacked module directory. This directory contains executable code. Only share it with profiles that should be able to load those modules. Use the same version of the core and the modules.

An explicit `[plugins].dirs` list in the profile takes precedence, including an empty list. If the profile already has a `plugins` directory, Elysium keeps using it. The selected profile's disabled list still applies. The database, settings and editable copies of skills stay in the data profile. A relative or missing shared directory is rejected when selected. No other installation is searched automatically.


## Profile maintenance from a source checkout

Set `ELY_HOME` to the intended profile directory before running these tools. Use a separate test profile for model diagnostics.

- `python tools/smoke.py` runs real model turns and requests tools. The configured model can receive prompts. The script declines confirmation requests.
- `python tools/eval_learning.py --output learning.json` measures retrieval with synthetic lessons and a temporary database. Set `ELY_EVAL_EMBED_MODEL` to your local embedding model or configure `memory.embed_model`. This check can start a local embedding server. Add `--model` for the optional local generation comparison.
- `python tools/merge_owner_memory.py --current --dry-run` counts rows that can move from the local web scope to the linked Telegram owner scope. Stop the clients and back up the database before removing `--dry-run`. Conflicting rows stay in their original scope. Omitting `--current` selects the older `tg:` scope of the first administrator. This is a one-time migration, independent of automatic work recovery.

### GameSmith overlay

For a local offline project you control, close the game, enable the optional F10 menu in GameSmith and launch from GameSmith. Turn it off and launch again to restore the original files. Keep the same profile until restoration. If a managed file has changed, save your edits separately before restoring. For RPG Maker the menu updates the HTML entry point and can adjust the NW.js package name and developer tools flag. A compiled Ren’Py menu cache is backed up in the profile on removal. GameSmith refuses unknown cache formats.

For RPG Maker hints, open GameSmith from the local administrator panel. Asking sends the game title, location and question to the configured model. The game receives a limited hint key. Offline questions are stored in the profile and answered in panel notifications when the model becomes available. Restart GameSmith and the game after restarting the panel to renew the key.
