---
name: gm-system-dev
description: Use this guide to change campaign rules safely. Specify the initial state, legal action and observable outcome.
stage: tested
tags: game mechanics,game rules
tools: selfdev_read, selfdev_search, selfdev_write, selfdev_edit, selfdev_test
author: Elysium
updated: 2026-12-28
---

# Change campaign rules safely

## Before you start

Specify the initial state, legal action and observable outcome. Trace options, view and advance in plugins/gm/campaigns.py. Separate hero, party and world data. Provide defaults for older saves and check the for_campaign adapter where applicable.

## Procedure

Validate access, actor, revision, resources and constraints before GameMaster.gm_act writes anything. Rejection must leave the journal and queue unchanged. Use actors.active and initiative.sync for combat. Check round boundaries, unconscious actors and recovery. Derive narration from stored results.

## Test a rule as a player

Find the action owner, actor selection and persisted fields in plugins/gm. Trace the same choice through the character sheet, desktop, web and messenger. Use an isolated party with two characters and a second unrelated world. Check success, refusal, repeated submission with the old revision, undo and reopening. Verify both the event shown to the narrator and the underlying state. Preserve the player's choice and prevent narration retries from charging another turn. Keep public campaigns and test fixtures free of private scenarios.

## Check an action in an isolated branch

Use `selfdev_search(pattern="gm_use", where="plugins/gm")` and `selfdev_read(path="plugins/gm/director.py")` for a consumable action. Follow the transaction through the table, inventory rules, client view and saved event. The server must enforce the same restrictions when no button was involved.

For two doses, verify that an allowed action spends one, a replay spends none and undo restores both. Test a second hero and a second campaign. Request `selfdev_test()` when the branch is ready. Check which suites actually ran before drawing conclusions.

## Carry a rule across a shared clock

Test a party just before midnight. Have a different player advance the clock. Apply a daily effect once per eligible hero, even if the active player has no record of that type. Inspect both personal sheets and the shared journal after saving, reloading and rewinding. Confirm that a disabled system leaves its counters untouched.

For a rule naming a contact, try two people sharing a given name. Reject ambiguous input, resolve a full name and check what happens after a rename or deletion. In an import preview, count unresolved links without copying the source text into the report. Confirm that the old save remains readable.

## Verification

Test two parties, duplicate delivery, stale revisions, invalid targets, cancellation and reload. Run tests/modules/test_world_simulation.py, tests/modules/test_campaign_transfer.py and tools/check_campaign.py in isolation. Check all four locales and exercise the installed client for UI changes.
