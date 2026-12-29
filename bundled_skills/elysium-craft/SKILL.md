---
name: elysium-craft
description: Use this guide to develop and verify an Elysium module. Read plugin.toml, the implementation and distribution/modules.toml.
stage: draft
tags: elysium plugin,plugin manifest
tools: verify_code, code_review, read_file, search_files
author: Elysium
updated: 2026-12-28
---

# Develop and verify an Elysium module

## Before you start

Read plugin.toml, the implementation and distribution/modules.toml. Identify the service, hook or tool that owns the behavior. Follow a real event from producer through its consumers. Verify role and scope before reading or mutating state.

## Procedure

Use declared plugin interfaces. Check optional dependencies, disabled plugins, upgrade defaults and compatibility with existing profiles. Keep user data separate from code and run tests with an isolated ELY_HOME.

## Trace a module in the public distribution

Read src/ely, the relevant directory under modules or plugins, its manifest and distribution/modules.toml. Compare declared capabilities with the tools registered by setup(ctx). Check that an event has exactly one owner and that short synchronous hooks hand long work off safely. Confirm cancellation, error reporting and scope isolation. Keep secrets and profile data outside the checkout. Package the module, install it into an empty directory and verify the loaded file path. Rerun without the optional dependency. A source checkout passing tests cannot establish that an installed plugin loads.

## Trace a public installation

Read the module manifest with `read_file(path=manifest_path)`. Find consumers with `search_files(pattern=tool_name, path=checkout, glob="*.py")`. A module can live under modules in the checkout and under plugins in the installed profile. Check the installed import path and payload, including locale keys and optional data files.

Run `verify_code(path=test_checkout, tests=True)` with an isolated profile. Exercise both a minimal installation and the module enabled. Confirm that disabling it removes its actions without breaking startup or touching a working profile.

## Check manifests and hooks

Compare the version in plugin.toml with the implementation manifest. Match each advertised tool to the registered method, permission and actual argument names. Start a second profile with the plugin disabled and check that optional consumers tolerate its absence.

Follow one request through `turn.start`, `tool.pre`, `tool.post` and `turn.end`. A lower priority value runs earlier. For a hint attached to a successful result, preserve the original result and verify that a failed or timed-out handler cannot mark an undelivered hint as seen. Retry in the same session, then change sessions to check isolation. Set ELY_HOME before importing the application in a test process.

## Verification

Use verify_code and code_review when available. Install the module into a fresh temporary profile and exercise the intended client outside the checkout. Confirm missing permissions deny the action without changing stored state.
