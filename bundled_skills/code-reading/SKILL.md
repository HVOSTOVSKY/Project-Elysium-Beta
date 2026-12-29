---
name: code-reading
description: Use this guide to trace unfamiliar code. Start with project_map and the component manifest.
stage: tested
tags: read the code,understand the code,explain the code
tools: project_map, where_is, code_deps, code_impact, search_files, read_file
author: Elysium
created: 2026-09-24
updated: 2026-12-28
---

# Trace unfamiliar code

## Before you start

Start with project_map and the component manifest. Locate an entry point with where_is or search_files. For an agent turn inspect Agent.ask, then follow the relevant hook into its plugin. For an interface trace one action through the client and service.

## Procedure

Use code_deps to find what the handler calls and code_impact to find other callers. Follow configuration defaults, authorization, storage, error paths and the emitted event back to the screen.

## Follow one request

Start at a visible symptom. Use project_map or search_files when available to locate the registered command, action or callback. Trace one input through validation, dispatch, the state change and the read that makes the result visible. For Elysium follow the CLI or channel into the active plugin and inspect @tool and @hook registrations. Check which optional modules the profile loads. Distinguish a stored value from a cached projection. Report a file, symbol and observable proof for each important link. Mark unexecuted branches as hypotheses.

## Follow one call across a boundary

Use `project_map()` to identify the configured project. For an inventory change, `where_is(name="gm_use")` locates the definition. Compare `code_deps(name="gm_use", depth=1)` with `code_impact(name="gm_use", depth=1)`. The former follows calls made by the function. The latter finds callers that rely on it.

Read the matching lines with `read_file(path=source_path, offset=first_line, limit=60)`. For a tool dispatched by name also search for its quoted name, decorator and event registration. An empty call graph cannot rule out dynamic dispatch. Report where input is checked, persisted and returned to the player.

## Trace an Elysium startup

Start with `where_is(name="cmd_serve")`. In the public checkout, read `src/ely/cli.py` to see how the command opens the profile's `serve.lock`. Trace the early return when another process owns the lock. A file can remain after the process exits, so its presence alone cannot establish that a server is running. Leave it in place.

Follow `launch` in `src/ely/run.py` to see how the enabled channels are selected. For a question about a reply, switch to `Agent.ask` in `src/ely/core/loop.py` and follow one request to the relevant plugin. Record the last boundary reached by the failing request before editing anything.

## Verification

Confirm the trace with a small fixture or existing test. Explain which component owns each decision. Cite actual paths and symbols. Distinguish observed behavior from hypotheses before recommending a change.
