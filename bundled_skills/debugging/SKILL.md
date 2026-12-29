---
name: debugging
description: Use this guide to diagnose a reproducible failure. Capture the first failing operation, actual error, expected result, exact build and relevant configuration.
tags: debug,bug,crash,not working,traceback
stage: tested
tools: log_search, search_files, sandbox_run, trace_show, sandbox_test
author: Elysium
updated: 2026-12-28
---

# Diagnose a reproducible failure

## Before you start

Capture the first failing operation, actual error, expected result, exact build and relevant configuration. Preserve the user's work. Reproduce in an isolated profile with the smallest realistic input.

## Procedure

Trace the value or event through the caller and owning component. Rank competing explanations. Select a probe whose outcomes distinguish them, change one variable and keep a control run. Follow asynchronous failures back to their initiating action.

## Follow the first failure

Read a Python traceback from its final exception to the first relevant application frame. Match the failing turn in trace_show to the same time interval in log_search. For a hang, identify the waiting operation and the last completed one. Distinguish a timeout, a server error and an invalid response before changing retry policy. Stop once independent evidence rules out a hypothesis. If the failure cannot be reproduced, give the smallest remaining probe and preserve the original diagnostic.

## Follow one failing request

Start with `log_search(needle=error_fragment, since="1 hour ago", limit=10)`. Use a stable fragment without secrets. Trace the first failure with `search_files(pattern=error_fragment, path=project_root)` and inspect the caller. Compare a successful request under the same settings before changing a timeout or adding a retry.

## Separate input from parser behavior

For a failing CSV import, reproduce a quoted comma with `sandbox_run(code="import csv\nprint(next(csv.reader(['1,\"red,blue\"'])))", lang="python")`. Expect two fields. Compare with the actual importer on the same synthetic row. If the boundary is already lost before parsing, inspect the earlier split.

## Reproduce a failure in the application

After a small parser example fails, save the same input as a fixture in an isolated copy of the affected revision. If the sandbox tool is available and authorized, select the actual test module and run it in the project, for example `sandbox_test(path=checkout, command="python -m pytest -q tests/test_skill_examples.py", timeout=90)` for a skill example failure. Check that the failing case was collected and inspect the exit status. A setup error, a timeout or zero selected tests cannot demonstrate the reported fault.

Change one condition at a time. Run the failing case, a nearby valid case and the original suite. Include the revision, fixture and first relevant error so the next person can repeat the diagnosis.

## Verification

Add a regression test before editing the cause. Repeat the original scenario, a nearby success and the recovery path. Report the evidence, remaining risks and any temporary workaround separately.
