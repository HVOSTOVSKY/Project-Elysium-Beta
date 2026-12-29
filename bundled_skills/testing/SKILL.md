---
name: testing
description: Use this guide to test an observable behavior. Describe the initial state, user action and expected observable result.
stage: tested
tags: unit tests,write tests,test suite
tools: verify_code, sandbox_test, sandbox_run
author: Elysium
created: 2026-09-22
updated: 2026-12-27
---

# Test an observable behavior

## Before you start

Describe the initial state, user action and expected observable result. Reproduce the defect before changing code. Check that the failure comes from the intended assertion and not setup or collection.

## Procedure

Use an isolated profile and deterministic fixtures. Cover a normal action, invalid input, partial failure and retry. Mock external boundaries while exercising real internal contracts. For persisted state reopen it from a new process.

## Read a run as evidence

Record the exact selector, revision, environment and isolated test directory. Run the regression against the old behavior first and verify the intended assertion fails. Check collection counts and the final exit code. Separate failures, setup errors, skips and deselections. For an intermittent result preserve the seed and ordering and repeat under the same load. Compare the original failing case, an adjacent success and the wider suite after the fix.

## Reproduce in isolation

Use `sandbox_test(path=project_root)` for a supported sandbox project. For a code check use `verify_code(path=changed_path, tests=True)`. Read which checks actually ran. A missing test runner, an empty collection or a skipped integration needs a separate result. Verify the defect with the same input before and after the change.

## Verification

Run the same case again and then adjacent suites. Read the exit status and counts for failed, skipped and deselected tests. For intermittent failures record the seed, order, timing and environment. An empty run cannot establish success.
