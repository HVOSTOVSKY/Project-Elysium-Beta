[English](operations.md) · [Русский](operations.ru.md) · [日本語](operations.ja.md) · [中文](operations.zh.md)

[Project Elysium](../README.md) · [User guide](guide.md)

# Operations and examples

## A task you can verify

From the installed profile, inspect the skill list and check an instruction before editing. Personal copies are in `skills/core`. Check the schedule before starting another worker. For a morning briefing pick a time in the private chat routine menu. Use the profile’s time zone.

```sh
python3 run.py skills list
python3 run.py skills check music-composer
python3 run.py schedule list
python3 run.py models list
```

### Assigning implementation to a coder

With goals, verify, router and sandbox installed, configure a separate model under `[roles.code]` or select a configured local coder profile. For an interactive session that lets you inspect and confirm the proposed actions, run `python3 run.py chat --session default` from your profile directory. Enable sandbox only for a project you trust. Start a request with the goal and end it with “use the coder”. If that role is missing, Eliza saves the assignment. Configure the role and resume in the same session, or explicitly request “continue without the coder”.

A blocking review stays attached to the checked revision across restarts. Repeating checks on the same files does not resolve the finding. Correct the project, register the updated implementation and repeat the checks and review. If checks finish after the plan has changed, their results are discarded.

### Assignment history and memory

Linking Telegram to the panel gives the planner the same conversation you see. Unlinking restores each private chat. A new conversation starts with an empty chat history. Saved assignments and long-term memories remain available.

With the memory module installed, run `python3 run.py digest --session default` from your profile directory to summarize the next batch of the default console conversation. Run it again for a long session. Each successful batch saves one episode and a checkpoint. If the model returns an empty summary, retry the same command when it is ready. A short conversation needs at least three eligible messages.

## Recovering scheduled tasks

Keep one active scheduler per profile. If another client saves a change, reopen the profile before running or editing tasks. The scheduler tries `schedule.json.bak` when it cannot parse `schedule.json`. The first save after recovery preserves the damaged file as `schedule.json.<hash>.rejected`. If both versions fail, stop the scheduler, copy both files to a safe location, restore a known good `schedule.json` and restart. An empty list `[]` is a valid schedule with no tasks.

## Reading the resource report

Ask Eliza how much memory is available before a large render. The report shows measured RAM and disk space. On Linux, it includes swap when available and checks the memory limit of the current container. If a sensor is unavailable, its value is omitted. A reading of zero means the device reported zero.

On NVIDIA systems, the resource report lists cards separately. The temperature alert uses the hottest valid reading. For local models, ComfyUI and speech, free memory refers to a single card. By default the probe uses the first row returned by `nvidia-smi`. If you set `CUDA_VISIBLE_DEVICES`, the probe uses the first listed index or GPU UUID. Device numbering can differ between CUDA and the driver. Prefer a full GPU UUID on multi-card machines. The probe cannot identify individual MIG instances.

## RSS

Merge these fields into the existing `ely.toml` sections. Replace the address and keywords. Restart and ask for the latest items. The read history applies to the entire profile.

```toml
[rss]
feeds = ["https://example.org/feed.xml"]
keywords = ["astronomy", "robotics"]
timeout_sec = 15
```

## Telegram

For private owner tasks check `owner_work_chat`, the first `admin_chats` entry and `allowed_chats` in `[telegram]`. They must include your own private chat ID. Test with direct text. Forwarded media does not carry these permissions. If delivery is interrupted, check both the chat and the task before repeating it. Use `/stop` to stop the active turn and discard queued messages in that private chat.

Save the example as `stickers/Spring/pack.json` in the profile. Use the file ID for this bot. Select the pack in Telegram and reopen the desktop picker. These Telegram IDs are separate from the illustrations in the README.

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

<a name="will"></a>

### Will and creative initiative

Will lets Eliza choose when to start a conversation and what to talk about. Enable `draw` and connect Imagine if you want her to share drawings. The `study` setting allows independent practice. With the studios installed, she can save a private music sketch and cover without sending a message.

For optional proactive messages, review the background permissions, enable Telegram notifications and add `"will"` to the existing `[services].enabled` array. Keep the other entries. With the owner chat configured, the following example allows initiative, leaving drawing and study off. Remove the added service and restart to turn it off.

```toml
[will]
enabled = true
initiative = true
telegram = true
study = false
draw = false
```

### Private and shared conversations in the web panel

Check the Telegram switch next to the composer before sending. Switching modes loads the selected conversation. Return to the previous mode to recover its text draft in the same tab. Drafts last until you reload or close the tab. Select attachments again after switching. If another tab changed the mode, the panel rejects a stale send. Check the recipient and retry once the history refreshes.

New conversation resets only the selected conversation. Saved facts and archives remain available. After an upgrade, Eliza rebuilds context from recent database entries for the selected conversation. The old combined journal stays on disk. Its internal messages stay out of the new conversation.

### Conversations on desktop

The chat header shows the active mode. Check the Telegram label and history before sending. Your draft and selected files stay with the previous conversation until you close the app. When you return, check the files again because their contents may have changed on disk.

An idle desktop window checks for changes in the web panel every few seconds. If the recipient changed, the server rejects the stale send. Wait for history to refresh, return to the intended conversation and try again. Finish recording or wait for the current reply before switching.

## GM · A campaign of your own

If a game action is already in the log and only the narration is missing, retry the scene description for that turn. Reopen the game for a fresh control. In a shared topic only the owner can do this. In combat confirm the active hero and turn order before advancing. Keep an independent save before changing campaign settings.

## Forge · Linux

Build the headless renderer from the checkout with the Linux dependencies above. Use a fresh output path. The check renders a test score and a document. When the rack and export differ, compare the same project and engine revision first.

```sh
cargo build --locked --manifest-path native/studio/Cargo.toml
export ELY_STUDIO="$PWD/native/studio/target/debug/ely-studio"
python tools/check_studio.py
```

[Project Elysium](../README.md) · [User guide](guide.md)

## Storing scores on another drive

If the profile’s `music` directory is a direct, absolute symlink, set `ELY_MUSIC_ROOT` in the service environment to its existing, canonical target before starting Euterpe. For example, a link pointing to `/srv/scores` requires exactly that path. The Python score editor checks it again on save. Keep `history` as a real directory inside the library. Score files and lock files must also be ordinary files. Leave the variable unset for a regular profile.

The desktop and service need the same setting. Keep a backup of the project and the files in `music/pending`. A conflict preserves a separate `*.rejected.json` snapshot. If the library link is untrusted, look in `music-recovery` in the profile. These copies are never replayed automatically. To recover one, extract the JSON object under `piece` into a separate test library, open it and compare it with the saved version before replacing anything.

The studio catalog, WAV rendering and sample imports use the same path. Keep `renders`, `export`, `generations` and `samples` as regular directories. If a video export stops, check `studio_sketch_status`. If it includes a `project` ID, open that timeline and retry the export. Calling `studio_sketch` again creates a separate project.

Move `music/samples` with the scores and keep its filenames and subfolders intact. If a sampler with notes cannot read its file, Euterpe stops the WAV export and identifies the channel. Restore the file or choose a replacement in the sampler. To leave that track out of the mix, mute it before exporting.

## Desktop rendering during playback

On the Linux desktop, a configured VRM starts rendering when Home becomes visible. Opening the studio directly skips the avatar worker. Leaving Home or hiding the window pauses frame generation. Minimize and occlusion events depend on the window manager.

With software rendering, start the desktop with `--calm` to keep a still frame on Home. The studio keeps its audio settings. If playback still breaks up, report the sample rate, buffer size, active instruments and dropout counts for the same passage with Home visible and hidden.

## Desktop graphics

If the halo or buttons flicker, close the window and try the same profile with `ELY_RENDERER=skia-software` in the launch environment. This uses the CPU for the interface. Remove the variable to return to the default Skia OpenGL renderer. The calm mode pauses the sky animation. A dash in the video memory gauge means no reading is available.
