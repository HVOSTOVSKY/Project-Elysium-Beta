---
name: code-ladder
description: Use this guide to implement a verifiable code change. Write one observable example of the requested behavior.
stage: tested
tags: implementation plan,implement a feature
author: Elysium
source: Adapted from ponytail (DietrichGebert), MIT
created: 2026-08-18
tools: verify_code, code_review
updated: 2026-12-28
---

# Implement a verifiable code change

## Before you start

Write one observable example of the requested behavior. Trace its entry point through the owner of the data and back to the caller. Read the closest existing tests and note any public contract or migration requirement.

## Procedure

Reproduce the failure with a small test. Check that it fails for the intended reason. Change the narrowest owning component, repeat the same test and exercise failure, retry and cancellation. Use code-review on the actual diff.

## Decide how much machinery the problem needs

Look up the current implementation and an adjacent test. Write a small input with the expected output. Try a direct expression, an existing helper or a standard library function first. Use collections for grouping, itertools for streams, pathlib for paths and sqlite3 for durable local state. Introduce another dependency only after identifying an unmet requirement and checking the installation route. A small diff still needs checks for failure, ownership, cancellation and persistence. If the example fails unexpectedly, switch to debugging.

## Know when to stop

Before adding a new component, look for an existing call that meets the acceptance example. If configuration alone solves it, test that configuration. Otherwise try a local function and introduce a shared abstraction when separate callers need the same invariant. Use `verify_code(path=changed_path, tests=True)` and `code_review(path=changed_path, focus="Failure handling and compatibility")`. Review the exact diff and confirm that a rerun leaves saved data intact.

## Protect the boundary

A short solution still needs input validation, permission checks and a recovery path for failed writes. For example, when importing a list, validate every row before replacing saved records. Exercise a malformed final row, a second import of the same file and an attempt by a different account. Reopen the data after a failure and verify the previous version survives.

On a multi-step assignment attach the acceptance result to the relevant step. A successful syntax check leaves behavior unverified. Keep the step open if the reported failure can still be reproduced or a blocking review finding remains.

## Choose a solution before adding code

1. Describe the outcome and check whether an existing setting provides it.
2. Search the project for the behavior and its callers, including alternate names.
3. Check the standard library. For repeated pure calculations, consider functools.lru_cache with a size limit and an invalidation rule.
4. Check the platform. A browser date input handles local calendar selection. On a Linux host with systemd, a path unit can watch a file. Confirm availability on other targets.
5. Inspect installed dependencies and their supported versions.
6. Try a direct expression if it reads clearly and preserves error handling.
7. Write the smallest remaining change. Review the diff and rerun the checks after each consequential revision.

## Return after an interruption

Read the active assignment and any clarification or stop request. Check the actual file or delivery receipt before replaying an unfinished operation. Keep the original acceptance criteria. Attach checks to the exact project root and revision. Repeat them if the code changed. A progress note leaves unfinished steps open.

## Verification

Run verification for the affected package. Distinguish syntax checks, unit tests and a real run. If only a patch was prepared, say which test still needs an environment. Preserve unrelated working changes.
