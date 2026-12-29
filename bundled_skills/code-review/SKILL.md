---
name: code-review
description: Use this guide to review a proposed change. Begin with the intended behavior, the full diff and its callers.
stage: tested
tags: code review,review my code,review the changes
tools: git_diff, verify_code, code_review, where_is
author: Elysium
created: 2026-09-22
updated: 2026-12-28
---

# Review a proposed change

## Before you start

Begin with the intended behavior, the full diff and its callers. Check whether changing one path leaves older clients, imports or persisted records inconsistent. Trace success, rejected input, retry, partial writes, interrupted work and shutdown.

## Procedure

For each suspected defect construct a concrete input and follow it to an incorrect observable result. Check role and session boundaries, concurrent access, ownership of handles, transaction order and resource limits. Run the smallest reproducer available.

## Test the claim made by the patch

Read the staged and unstaged changes separately and inspect the callers of each changed contract. Follow a rejected request and a successful retry across the transaction boundary. Look for swallowed errors, accidental success after a partial write, stale state, a changed default or a result delivered to the wrong scope. For a concrete finding give the triggering input, location, consequence and smallest test. Separate a reproduced failure from an untested risk. Keep style suggestions out of the blocking findings.

## Review a retry

Compare `git_diff(staged=True)` with `git_diff(staged=False)` in the selected repository. Use `where_is(name="gm_use")` to find the writer. On a disposable party send the same revision twice. Check the response, inventory count, recipient and journal after reopening. If the second request fails after writing, the refusal alone hides a duplicate charge.

Run `verify_code(path=project_root, tests=True)` in the test checkout. Include its actual result in `code_review(path=project_root, focus="State after a repeated action", checks=check_summary)`. Verify reviewer findings against the diff before presenting them.

## Verification

Lead with the highest-impact confirmed issue. Give file, line, trigger, consequence and a focused regression check. Separate optional cleanup from defects. If no issue survives, state what was reviewed and what remains untested.
