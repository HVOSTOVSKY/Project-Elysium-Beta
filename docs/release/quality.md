# Shared core quality programme

Baseline commit `9273772` contains the public Linux checkpoint accepted at the end of the port. This programme tracks runtime behaviour after that checkpoint. A successful import or an entry in the module catalogue alone does not establish readiness.

## Acceptance plan

| Scope | Evidence required | State |
| --- | --- | --- |
| Reused installations | Compare installed settings, selected executable, weights and actual output. Cover external drives, spaces, disabled components, missing files and offline mode. | In progress |
| Profile compatibility | Check fresh installs and upgrades, explicit overrides, optional modules, role boundaries, local and remote providers, restart recovery and rollback. | In progress |
| Studios | Open, modify, save, reopen and export representative projects. Exercise image, comics, audio, video, design and 3D pipelines, cancellation, queue contention and GPU handoff. | In progress |
| Agent and channels | Verify memory isolation, skills, initiatives, long tasks, attachments, reconnects, delivery retries and permission changes across desktop, web, Telegram and other configured clients. | In progress |
| Public game master | Create a party from the client, build a character, complete turns, check world state, inventory, dialogue, time, combat and journal, switch parties and resume after a restart. Check simultaneous turns, replay, access boundaries, recovery and save migration. | In progress |
| Extension compatibility | Run identical fixtures against the shared API and the extended build. Compare state and events after each turn. Keep private fixtures and adapters outside the public package. | In progress |
| Release gate | Run the full packaged test suite, native checks and installation scenarios. Record failures and skips by platform and distinguish simulated services from live runs. | In progress |

## Release comics

For each major public update, add a short chapter to *One More Fix*. Pick features that give people a new way to work or play with Eliza. Keep routine fixes and internal changes in the written release notes.

1. Reproduce each story on the public build. Record the build, the scenario and its test in the release checklist. Use fictional projects and conversations.
2. Give one character a goal. Show the snag, let the character try the feature and end on a joke. Add a short caption explaining what the reader can try.
3. Keep previous issue numbers stable. Append the chapter to the contents in English, Russian, Japanese and Simplified Chinese. Adapt each punchline to its language.
4. Check the art, lettering and navigation on a phone and desktop. Update the four README links, counts and file sizes. Link the chapter from the release notes alongside the full list of changes.
5. Compare all four PDFs in the source archive with the reviewed copies. After publication, follow the download link in each README and verify its checksum.

## Evidence

- Imagine now checks the explicit image generator path, then the configured ComfyUI working directory, then the profile engine directory. A model library is never taken as permission to run code from its parent. The regression is covered by `tests/test_studio_metrics.py::test_imagine_reuses_configured_comfy_workdir`.
- The initial focused run passed 198 checks. The isolated extended build loaded 48 plugins and 256 tools across two starts and opened the desktop. Network access was disabled during that check.
- A live Imagine run produced a 512 × 512 image and a metadata file using the existing ComfyUI environment. The language model resumed with the same profile. The server startup and failure tests use a short-lived local child process.
- Missing runtimes are now checked for individual images, albums and comic jobs. Batch jobs recheck after waiting in the queue. Delayed or disconnected storage is covered by tests/test_imagegen_reservation.py and tests/test_comfy_service.py.
- A packaged Linux installation played a 24-revision campaign across restarts, including payments, mail, branching, undo and combat. Client tests cover different players, simultaneous confirmation, reconnects, and disabling and re-enabling the module without losing saved parties.
- The native workstation check verified nine instrument catalogues, 2,120 preset names and 184 orchestral mappings. Sample mappings were checked from metadata. Audio and image export produced a non-silent WAV and two 320 × 240 PNG renders. These checks do not assess the musical quality of each patch.
- The public test groups and dependency-specific reruns were executed separately. The browser tests use local Telegram fixtures. The live Mini App check is limited to the owner menu and HTTPS delivery. Native validation on other operating systems, long-running campaign play and the full cross-edition parity review remain open.

## Campaign and message recovery

- Check the request identifier against the original user input, including a lost reply followed by a service restart. The receipt must never appear in the language model prompt, journal or another party. The shared history tests are in `tests/core/test_submission_history.py`. Campaign-specific tests are in `tests/modules/test_campaign_receipts.py` and `tests/test_miniapp_moves.py`.
- Exercise the Mini App with a delayed Telegram SDK, a failed first request, a retry with reduced motion enabled, and a lost turn acknowledgement. The Chromium run covers all four languages when `ELY_TEST_MINIAPP_BROWSER=1`.
- A migration rehearsal used two synthetic campaigns with separate wallets, backpacks, equipped clothing and a declared custom skill. Both editions advanced time by an hour. A second run crossed midnight, imported a fight in round three, restarted on the opponent’s turn and undid the start of round four. The legacy opening needs `--with-concept` when the structured story is missing. Check `skipped_skill_levels` in the preview. Undeclared skills outside the public catalogue do not carry over.
- A packaged campaign reached revision 83 after a six-move undo. All 76 retained journal entries survived a restart, including the 16 outside the recent history window. This run used deterministic actions.
- Undoing back to a move with unfinished narration restores its retry and keeps the matching illustration on hold. Tests in `tests/modules/test_campaign_resume.py` check the saved price, inventory, time, rolls, journal number and image seed. An old retry cannot change the new branch.
- The narrator now receives rules selected for the current scene. One local model used 1,695 input tokens for the same opening that previously took 2,538. Both warm runs took about 37 seconds. A second move through the workstation API survived a restart and matched the Mini App state. These runs used local HTTP clients with a longer timeout and simulated Telegram identities.
- The public workstation still waits synchronously for a narrated move. Its 25-second request limit can expire before the model replies. Check the saved history before resubmitting. The extended client checks for a matching saved input before clearing a queued draft. Longer live sessions and cross-edition parity beyond these cases remain open.

## Installing modules

- Creating a standard profile with `ELY_LOCALE` now records the selected language in the new configuration. An existing profile with no language field keeps the installer’s default, English. An explicit locale in the existing file takes precedence during installation.
- Both regular installations and `--ensure` recheck the profile language, module directory and dependency plan after staging. The installer stops before activating the modules if any of these checks fail. Check the profile and storage, then retry. The checks do not lock a profile against concurrent edits or undo a separate VCSL download.
- Regression tests in `tests/modules/test_catalog.py` and `tests/modules/test_catalog_ensure.py` change the profile language from Russian to Japanese, move an installed dependency and redirect a module directory during staging.

## Shutdown and recovery

- Reload and shutdown checks use real registry entries. Replacing a plugin invalidates its cached tools and queued hooks. Losing a required plugin also removes dependent registrations, including listeners, services and language model extensions. These checks do not cover cancellation of a call already executing inside a plugin.
- The interrupted assignment fixture checks both old action names and structured receipts. The original receipt stays in the assignment. Only the tool name is needed in the recovery notice. Replaying an unconfirmed write still requires a separate check.
- A non-table preset is ignored with a warning that names the entry. Other presets retain their overrides. The loader distinguishes common sampling keys from possible typos. A provider can still filter parameters for its own protocol.
- Each Imagine instance owns its job records and comic cancellation controls. A second instance with the same guest scope cannot read the first instance’s jobs or cancel its comic batches. Shutdown removes only that instance’s pending work.
- Video exports started by Eliza are visible to the workstation and accept cancellation. Tests cover pending work, late generator results, failed progress handlers and a closed timeline. H3 can reuse configured model files with the ComfyUI service disabled.
- Mesh jobs restore the last visible result if a thread cannot start. A Linux process test checks that a cancelled worker leaves no running helper. CPU tests exercise Pixal3D and TRELLIS operations with the optional runtime installed. These checks do not measure GPU generation quality.
- ACE Music rejects late events after cancellation. The library reports malformed receipts separately and shows interrupted sessions as stopped after restart. Reading the library keeps the original files intact.
- The temporary Telegram tunnel checks the public Mini App page over HTTPS before advertising it. A DNS failure, redirect, error page or different build keeps the menu pending. Tests cover a delayed response, address rotation and shutdown during the check. This is a startup check. It cannot guarantee continuous connectivity on a phone.

## Irida storage and previews

- HTML projects now use the last registered revision number even after the 30-note window fills. Save operations use the shared studio lock. Tests cover 35 saves, simultaneous writers, unregistered snapshots, a failed metadata replacement and a damaged neighbour. A file left by an interrupted save keeps its number. This does not recover snapshots overwritten by older versions.
- The project list skips internal folders. A failed Firefox process, truncated PNG, incorrect size or concurrent page change cannot confirm a new preview. The browser test uses a local sample page.
- Canvas documents keep a separate history. Pruning is limited to timestamped snapshots. A busy history file produces a warning after a successful save and cleanup is retried on the next edit. See `tests/studio/test_design_history.py`.

## Character sheets across sessions

- Renaming either hero now updates the subject of that hero’s chronicle notes. The text, note ID, world notes and the other hero’s entries stay unchanged. Repeating a note after a rename keeps its original ID. The rename and its subject changes rewind together.
- Legacy spaces around a recognised ancestry key no longer prevent the native and web character sheet from loading. The compatibility check handles the current form, a staged change and the previous form. Reading a campaign leaves the saved JSON untouched. Four language settings are covered in `tests/modules/test_campaign_hero_transfer.py`.

## Scheduled work

- Pausing or deleting a task cancels its queued launch and any deferred repeat after the change is saved. Work that already started can finish. A failed save leaves the original task in place. Reusing a name cannot reactivate an old request.
- Running a paused task manually leaves its schedule paused. A second manual click while a run is pending or active cannot queue a repeat. With recurring work, `skip` covers overlapping ticks once and `coalesce` retains only the latest repeat.
- The queue is in memory. These checks cover a busy worker, rejected launches, shutdown, a schedule edited on disk and failed notifications in `tests/modules/test_scheduler_queue.py`. They do not establish exactly-once delivery after a process crash.

## Recovering an empty model reply

- When the model spends its reply on reasoning, the agent can ask once for a short text answer. Cancellation prevents a new request. The reserved time for recovery stays within the original turn deadline.
- An explicit length limit, a timeout, an interrupted reply and a provider failure have separate messages in all four languages. When the provider omits the finish reason the client avoids guessing which limit applied.
- A text-only request ignores returned tool calls, including calls inferred from text. Normal requests can still use tools. See `tests/core/test_answer_recovery.py` for simulated provider responses, streams and cancellation.

## Mood and Telegram identity

Linking mood requires a configured owner, an enabled channel and an explicit choice of the owner's private chat. The mood plugin uses the registered channel's exact scope prefix. A different administrator, a topic, a guest and the same numeric ID under another prefix remain separate. Removing the link stops sharing. The setting does not grant control of the computer or access to other conversations.

## Imagine output files

- Repeated renders keep the seed in the filename and increase the suffix past 999. Each writer opens a new file exclusively. A competing render or a dangling link occupies that name.
- The worker decodes the PNG before reporting success. It writes optional generation parameters to a temporary file in the same directory and verifies the file before replacing the original. If this step fails, the image remains usable and the worker records a warning.
- The output tests exercise concurrent writers, an interrupted write, corrupt or missing files, and a metadata encoder that silently truncates its output. They run the worker with a test engine and require no GPU.
