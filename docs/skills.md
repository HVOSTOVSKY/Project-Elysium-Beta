[English](skills.md) · [Русский](skills.ru.md) · [日本語](skills.ja.md) · [中文](skills.zh.md)

[Project Elysium](../README.md) · [User guide](guide.md)

# Skill directory

Eliza suggests up to two guides from a request and can offer a procedure when a tool is used. Drafts are available by name for manual review. Automatic hints and semantic retrieval use approved versions. A recently used guide can receive one assessment in the same session. An unrated use carries no negative vote. At startup an updated guide replaces a recognized stock version only when the companion files still match. Personal edits stay in the profile and previous versions are retained in history. The turn feed shows your original request. Eliza sees the skill reminders in the session where she worked on the task.

For a slow local model, open [the server notes](../bundled_skills/llama-tuning/flags.md) to compare prompt processing and generation times. For Python work, [the checklist](../bundled_skills/python-craft/checklist.md) covers failed writes and context isolation. For an offline presentation, [the asset guide](../bundled_skills/presentation-design/lib/README.md) maps the controls to their markup and explains how to test a standalone file.

In the same chat and session, a suggestion added to a request or tool result stays quiet for 30 minutes. If the handler times out or fails, the guide remains eligible on the next relevant request.

**Read a single section.** Ask Eliza to check the final steps in a project. With `skill_load(name="project-workflow", section="Verification")`, she gets just the checklist. A full heading takes priority over a partial match in the document title. If there is no exact match, the first heading containing the search text is used. The result includes its subsections.

**Is this really today’s result?** Ask Eliza to open “Check the date before reporting a result” in the nightly checks draft `nightly-tests`. The scheduler writes `tests_day` when it schedules a run. Check the local date of `tests.at` before interpreting the result. A successful `installed` run covers the installed files and modules. For a failing feature ask for the specific test and its result.

To remove a photo background while keeping glasses, open the **Edit a photo or reuse a reference** section of `image-prompting`. A direct edit needs an instruction and the intended source in this chat. For a new angle in [Imagine Comics](imagine-comics.md), keep the approved reference and prepare a new scene.

**When tags miss a request.** With the semantic index ready, Eliza can suggest one guide for a task in English, Russian, Japanese or Chinese in the owner’s default or local web chat. She compares guides separately from facts and lessons. Text after a label such as `Prompt:` stays in the original message and is excluded from the skill search.

**How feedback works.** If Eliza uses two guides on a task, she can assess each separately. Each vote belongs to the version she read in that session. Reopening a section in the same turn does not create another vote. Drafts and interrupted work are excluded. After a guide changes, Eliza must read and use the new version before assessing it.

**From a storyboard to a chapter.** Open the three-panel exercise (`image-prompting`) in [Imagine Comics](imagine-comics.md). You can check dialogue and continuity without generating images. For a render, use the DDRK guide (`draw-settings`) to check when a second pass runs and which solver is used.

**Updating your library.** On startup, Skills replaces a recognized older stock guide only if the guide and its supporting files still match a shipped version. It keeps the previous version in history. If you edited a file or added your own, compare the folder with the bundled edition before merging new steps.

**Try a single edit.** Ask Eliza to open `music-composer`, section `Replace a measure safely`. On a copy of a two-bar score, change bar one and check that bar two still starts on A and ends on E. The range matters because replacing a voice without a range rewrites that entire track.

All profiles include 43 skills (2 core, 34 tested and 7 drafts). Russian installations add five tested guides for editing, grammar, style, typography and English–Russian translation. Only Russian profiles install Russian prose checks, spelling, grammar and the dictionary. General code checks remain available in all languages.

**43 bundled skills** cover research, writing, programming, design, composition and play. A skill guides the method. To review a change Eliza still needs access to the files, and to claim a test passed she needs a result. The standard profile leaves shell, file editing, desktop control and other powerful tools disabled until you choose them.

**Preparing a presentation.** Browse the [31 HTML templates](../bundled_skills/presentation-design/templates/index.md) by purpose. The examples use Russian sample text. Ask Eliza to adapt the copy, labels and number formats to your audience. All examples open offline with local fonts. In the pavilion example, moving the slider updates the time and estimated shade. Loading the optional 3D view contacts unpkg.com only when you press its button.

**Trying a draft.** Open `daily-planning` manually. For a one-time reminder, ask Eliza to remind you to bring the documents tomorrow at 09:30. Check the local date, time and chat in the reply and list upcoming reminders. The reminder tool also accepts a future local date in `YYYY-MM-DD HH:MM` format. For a recurring weekday briefing, check the task list and the delivery destination in your private Telegram chat. A scheduled task can still be waiting for a model to come online.

| ID | Use | Stage |
| --- | --- | --- |
| [project-workflow](../bundled_skills/project-workflow/SKILL.md) | Brief, stages and acceptance checks | Tested |
| [long-task](../bundled_skills/long-task/SKILL.md) | Resume a long assignment at its checkpoint | Tested |
| [daily-planning](../bundled_skills/daily-planning/SKILL.md) | Arrange the day around constraints | Draft |
| [memory-hygiene](../bundled_skills/memory-hygiene/SKILL.md) | Check remembered facts and remove duplicates | Tested |
| [web-research](../bundled_skills/web-research/SKILL.md) | Compare sources and cite evidence | Tested |
| [data-analysis](../bundled_skills/data-analysis/SKILL.md) | Inspect a dataset and test a hypothesis | Tested |
| [explaining](../bundled_skills/explaining/SKILL.md) | Explain a mechanism with examples | Tested |
| [music-composer](../bundled_skills/music-composer/SKILL.md) | Develop a motif and arrange sections | Tested |
| [studio-workflow](../bundled_skills/studio-workflow/SKILL.md) | Plan handoffs between editors | Draft |
| [voice-workflow](../bundled_skills/voice-workflow/SKILL.md) | Prepare a recording and compare takes | Draft |
| [image-prompting](../bundled_skills/image-prompting/SKILL.md) | Specify subject, framing and light | Tested |
| [draw-settings](../bundled_skills/draw-settings/SKILL.md) | Tune sampling, resolution and speed | Tested |
| [design-direction](../bundled_skills/design-direction/SKILL.md) | Choose a palette and visual hierarchy | Tested |
| [ui-ux-design](../bundled_skills/ui-ux-design/SKILL.md) | Design an interaction and its states | Tested |
| [presentation-design](../bundled_skills/presentation-design/SKILL.md) | Structure a talk and compose slides | Tested |
| [telegram-ux](../bundled_skills/telegram-ux/SKILL.md) | Format a conversation for mobile | Tested |
| [longform](../bundled_skills/longform/SKILL.md) | Outline and revise a long text | Core |
| [storytelling](../bundled_skills/storytelling/SKILL.md) | Build a scene and sustain a narrative | Tested |
| [russian-editing](../bundled_skills/russian-editing/SKILL.md) | Edit a Russian draft | Tested |
| [russian-grammar](../bundled_skills/russian-grammar/SKILL.md) | Check Russian grammar | Tested |
| [russian-style](../bundled_skills/russian-style/SKILL.md) | Adjust Russian tone and register | Tested |
| [russian-typography](../bundled_skills/russian-typography/SKILL.md) | Polish Russian punctuation and spacing | Tested |
| [translation-en-ru](../bundled_skills/translation-en-ru/SKILL.md) | Translate between English and Russian | Tested |
| [gamesmith-guide](../bundled_skills/gamesmith-guide/SKILL.md) | Diagnose a Linux game launch | Draft |
| [gm-campaign](../bundled_skills/gm-campaign/SKILL.md) | Prepare and run a campaign | Core |
| [gm-system-dev](../bundled_skills/gm-system-dev/SKILL.md) | Change and test game rules | Tested |
| [code-ladder](../bundled_skills/code-ladder/SKILL.md) | Break programming work into verifiable steps | Tested |
| [code-reading](../bundled_skills/code-reading/SKILL.md) | Trace an unfamiliar code path | Tested |
| [app-scaffold](../bundled_skills/app-scaffold/SKILL.md) | Build the first working application flow | Tested |
| [web-frontend](../bundled_skills/web-frontend/SKILL.md) | Implement a browser interface | Tested |
| [python-craft](../bundled_skills/python-craft/SKILL.md) | Write maintainable Python | Tested |
| [sqlite-craft](../bundled_skills/sqlite-craft/SKILL.md) | Plan queries and schema changes | Tested |
| [http-integration](../bundled_skills/http-integration/SKILL.md) | Connect an API and handle outages | Tested |
| [shell-linux](../bundled_skills/shell-linux/SKILL.md) | Adapt commands to a distribution | Tested |
| [git-workflow](../bundled_skills/git-workflow/SKILL.md) | Review a working tree and history | Tested |
| [debugging](../bundled_skills/debugging/SKILL.md) | Reproduce and isolate a fault | Tested |
| [testing](../bundled_skills/testing/SKILL.md) | Write a regression test | Tested |
| [performance](../bundled_skills/performance/SKILL.md) | Measure a bottleneck before and after | Tested |
| [refactoring](../bundled_skills/refactoring/SKILL.md) | Restructure code while preserving behavior | Tested |
| [code-review](../bundled_skills/code-review/SKILL.md) | Check a patch for regressions | Tested |
| [security-review](../bundled_skills/security-review/SKILL.md) | Review protections before a release | Tested |
| [self-diagnosis](../bundled_skills/self-diagnosis/SKILL.md) | Compare a reply with the action log | Tested |
| [nightly-tests](../bundled_skills/nightly-tests/SKILL.md) | Summarize an overnight test run | Draft |
| [llama-tuning](../bundled_skills/llama-tuning/SKILL.md) | Compare local model settings and timing | Tested |
| [elysium-craft](../bundled_skills/elysium-craft/SKILL.md) | Build and check an Elysium module | Draft |
| [self-improve](../bundled_skills/self-improve/SKILL.md) | Propose a change for owner review | Tested |
| [skill-authoring](../bundled_skills/skill-authoring/SKILL.md) | Document a repeatable method | Tested |
| [skill-assessment](../bundled_skills/skill-assessment/SKILL.md) | Evaluate when a skill helps | Draft |

[Project Elysium](../README.md) · [User guide](guide.md)
