---
name: nightly-tests
description: Use this guide to interpret a nightly run. Locate the latest completed report and check its timestamp, build and suite.
stage: draft
tags: nightly tests,nightly build
tools: read_file, list_dir, search_files, log_search
author: Elysium
created: 2026-12-26
updated: 2026-12-28
---

# Interpret a nightly run

## Before you start

Locate the latest completed report and check its timestamp, build and suite. A missing report, stale file, interrupted process and failed assertion need different responses. Compare the revision with the version actually running.

## Procedure

For suite=installed report the numbers of modules, scripts and skills checked. Manifest, syntax and plugin loading checks cannot establish complete functional coverage. For a test run read the final counts, skips, collection errors and first failure in context.

## Read the latest complete run

Identify the build and time range, then compare the scheduled suites with the suites that actually finished. Separate setup errors, skipped cases, assertions, timeouts and an interrupted runner. Read the earliest actionable traceback in context. Check feature flags, optional dependencies and stale fixtures. Reproduce that selector from the same revision in an isolated profile. Record the original result even if a retry passes. Verify the repaired case, adjacent tests and the same schedule before reporting recovery.

## Distinguish a skipped suite from a passing one

Use `list_dir(path=reports_root, depth=1)` to locate the run for the revision under review. Read `read_file(path=summary_path)` and look for `search_files(pattern="FAILED|ERROR|SKIPPED", path=run_dir, glob="*.log")`. Inspect the first failure in full, including setup and collection.

Compare the expected suite list with completed reports. A missing log, a killed process and zero collected tests need separate explanations. Preserve the original result when rerunning a failure. Run the smallest failing case alone and in the original order to check for state left by another suite.

## Check the date before reporting a result

In the selected profile, compare `health/morning.json` with `health/nightly.json`. Only read files you have permission to inspect. The scheduler records `tests_day` when it schedules work. The previous `tests` object may still be present. Convert `tests.at` from Unix seconds to the machine's local calendar date and compare it with the day of the expected run. For a summary on Monday with a Sunday result, report that Monday's result is missing. Check for a running job before considering a retry.

Compare `at`, `suite`, `ok` and `failed` across the two records. For `suite="installed"` quote the installation checks and counts only. The morning record keeps at most eight failures. Read the full report for further failures and check its timestamp before combining results.

## Verification

Group related failures and repeat a focused case in a clean profile. Record commands and exit codes. Label intermittent failures explicitly. Preserve the original evidence and avoid restarting services or loading models merely to inspect a report.
