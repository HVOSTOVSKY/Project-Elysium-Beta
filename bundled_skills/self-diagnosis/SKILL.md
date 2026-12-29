---
name: self-diagnosis
description: Use this guide to diagnose an assistant failure. Find the affected conversation turn, scope, build and time.
stage: tested
tags: system diagnostics,diagnose Elysium
tools: trace_last, trace_show, log_search, health_report, engine_status
author: Elysium
created: 2026-09-22
updated: 2026-12-28
---

# Diagnose an assistant failure

## Before you start

Find the affected conversation turn, scope, build and time. Use trace_last, trace_show and relevant logs to reconstruct the request, chosen model, offered tools and actual results. Redact private data.

## Procedure

Distinguish transport failures, malformed output, routing mistakes, tool exceptions and unsupported conclusions. Check whether the side effect already happened before a retry. Compare with one nearby successful turn.

## Correlate one turn

Start with trace_last, then inspect the relevant entry with trace_show. Follow the selected tool, arguments, elapsed time, outcome and final response. Check health_report, log_search and engine_status for the same interval and build. Separate model selection, tool failure, persistence and delivery. If an action succeeded but its receipt was lost, read back the committed result before repeating it. State what remains uncertain.

## Locate the interrupted turn

Read `trace_last(limit=5)` in the affected conversation. Select the matching timestamp and inspect `trace_show(turn=turn_id)`. Identify the last successful stage and the first missing or failed stage. Compare it with `engine_status()` and `health_report()`.

A healthy engine now cannot explain whether an earlier delivery succeeded. Check the recorded result for that turn before proposing a retry. Report the observed state, the remaining uncertainty and the next read-only check. Remove personal messages and credentials from the summary.

## Verification

Report the earliest confirmed divergence, its visible consequence and a focused way to check the fix. Keep untested explanations provisional. Do not change live profiles, restart models or repeat a delivery during diagnosis.
