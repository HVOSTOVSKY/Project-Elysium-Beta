---
name: gamesmith-guide
description: Use this guide to diagnose a Linux game launch. Identify the game, store, App ID, executable, prefix, runner and last known working version.
stage: draft
tags: game library,steam discounts
tools: gamesmith
author: Elysium
created: 2026-12-26
updated: 2026-12-27
---

# Diagnose a Linux game launch

## Before you start

Identify the game, store, App ID, executable, prefix, runner and last known working version. Read the GameSmith library and history. Check whether the game is already running and whether the current Steam or Wine path is visible.

## Procedure

Inspect the first relevant log error, launch arguments, working directory, architecture and graphics support. Preserve the existing prefix, saves and mod order. Compare one reversible runner or configuration change at a time.

## Separate discovery from launching

Use progress and the requested play time to narrow the list. Distinguish an owned title, an installed copy and a store offer. Check region, currency and end date for live deals. Start a game only when asked and verify the process or session. Report when Steam, Proton or Wine is unavailable.

## Resolve a mod conflict

Identify the edition, game directory, active profile and mod loader. Compare each mod's files, dependencies and load order. Preserve the current profile before changing anything. Test one conflicting pair on a copy and verify both launch and a loadable save. A launcher entry alone cannot establish that the mod loaded.

## Choose the right GameSmith view

For the owner, compare `gamesmith(action="steam_library")` with `gamesmith(action="steam_installed")`. For a short session try `gamesmith(action="suggest", minutes=30)`. Check store results from steam_deals or steam_free with `gamesmith(action="steam_verify", query=app_id)` using the actual App ID. Leave purchase and activation to the owner.

For a specific installation call `gamesmith(action="mod_guide", query=game)`. Inspect `gamesmith(action="mods", query=game)` for file overrides and `gamesmith(action="plugins", query=game)` for missing masters and load-order cycles. Report the exact file or plugin involved before proposing a profile change.

## Verification

Verify startup, input, audio, a saved-game load and a clean exit. Record the working profile and rollback steps. Never infer that a Windows game is supported from a successful launcher startup alone.
