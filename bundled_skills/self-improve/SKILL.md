---
name: self-improve
description: Use this guide to prepare an isolated improvement. Start from a concrete repeated failure or an approved practice task.
stage: tested
tags: self improvement,improve your skills
author: Elysium
created: 2026-12-02
tools: coding_practice, selfdev_read, selfdev_search, selfdev_write, selfdev_edit, selfdev_test, selfdev_check, selfdev_diff
updated: 2026-12-28
---

# Prepare an isolated improvement

## Before you start

Start from a concrete repeated failure or an approved practice task. Define the expected behavior and a small independent check. Distinguish a training example from a transfer case before running coding_practice.

## Procedure

Read the relevant source through selfdev_read and selfdev_search. Work only in the permitted improvement branch. Add a reproducer, make a focused edit and inspect selfdev_diff for unrelated changes or personal information.

## Keep the running profile stable

Read the target implementation and adjacent tests with the available self-development tools. Identify the repository and current revision before writing. Reproduce the reported failure on a separate profile, apply the narrowest repair and compare the same selector. Review generated files, dependency changes and configuration defaults. Track the patch, test output and rollback point. Keep deployment and changes to user data separate from code review.

## Keep the change reviewable

In the isolated improvement branch use `selfdev_search(pattern=identifier, where="plugins")` and `selfdev_read(path=relative_path)`. Prefer selfdev_edit for a unique exact match. Reserve selfdev_write for a complete file whose previous contents have been reviewed. Stop and reread if the expected text changed.

Inspect `selfdev_diff()` and run `selfdev_check()` and the relevant tests. Keep the reproduction, changed behavior and remaining limits together for owner review. Never deploy the candidate or alter a live profile as a side effect of review.

## Test the same solution twice

Use the owner's private practice session with memory and sandbox available. Pick dedupe, api or sqlite. Request the exercise without a solution using `coding_practice(case="dedupe")`. Read its starter and expected interface. Keep the corrected source in one variable.

1. Run `coding_practice(case="dedupe", code=solution, phase="training")`. Inspect the result and regression count.
2. After a validated training run, use `coding_practice(case="dedupe", code=solution, phase="transfer")`. Any change to the source requires another training run. The exercise and source digest must match the recorded result.
3. If the sandbox or training record is unavailable, report the check as inconclusive. Record the limit of what the exercise demonstrates. Verify the real change independently in its existing assignment and budget.

Leave proposed general lessons pending evaluation. Respect rejected suggestions and never weaken an existing test to pass a candidate.

## Verification

Run selfdev_test and selfdev_check. Report failures, the exact tested revision and evidence from an independent case. A passing exercise does not authorize deployment, changes to permissions or automatic approval of a new skill.
