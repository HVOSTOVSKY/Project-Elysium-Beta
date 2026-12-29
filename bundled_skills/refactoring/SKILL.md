---
name: refactoring
description: Use this guide to refactor while preserving behavior. Identify the public contract, callers, persisted data format, errors and side effects.
stage: tested
tags: refactor,refactoring,restructure code
tools: verify_code, code_review, git_diff, git_commit
author: Elysium
created: 2026-09-22
updated: 2026-12-28
---

# Refactor while preserving behavior

## Before you start

Identify the public contract, callers, persisted data format, errors and side effects. Capture current behavior with characterization tests. Include an old record, a failing request and the ordering of important events.

## Procedure

Separate mechanical moves from changes in behavior. Move one responsibility at a time, update imports and retain compatibility adapters where supported clients depend on them. Check all callers before removing a duplicate implementation.

## Separate the moves

Capture the current external result with characterization tests including one rejected input. Map call sites, dynamic registrations, serialized names and configuration keys. Extract one seam at a time and keep old entry points while consumers move. Compare behavior and error paths after every step. Search for the old name in tests, manifests and documentation before removing a compatibility path. Record any deliberate behavior change separately.

## Move a function in two steps

Capture the existing behavior on normal, empty and invalid input. Run `verify_code(path=project_root, tests=True)` before moving the function. Keep an import alias when callers or saved settings still use its old path. Check callbacks and registrations that refer to the name as a string.

Use `git_diff(staged=False)` for the local change and `git_diff(staged=True)` for the proposed commit. Repeat the same checks against both import paths. If behavior changed, isolate that change and document the decision independently.

## Verification

Repeat the original checks after each meaningful step. Compare output, resource cleanup and performance. Inspect the final diff for accidental changes to defaults, serialization, permissions or error text that another component consumes.
