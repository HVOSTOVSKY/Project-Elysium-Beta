---
name: long-task
description: Use this guide to resume a long assignment. Read goal_status and the latest saved evidence before planning.
stage: tested
tags: long task,multi-step task,resume the task
tools: goal_status, goal_step_done, goal_step_failed, goal_finish
author: Elysium
created: 2026-08-24
updated: 2026-12-28
---

# Resume a long assignment

## Before you start

Read goal_status and the latest saved evidence before planning. Reuse an existing assignment. Identify its current step, completion condition, budget and any pending user decision. Split new work into observable outcomes.

## Procedure

For each step inspect the current state, perform a bounded action, verify the result and record evidence. After interruption reconcile files and external effects before retrying. Do not repeat a successful action because its reply was lost.

## Resume from evidence

Read goal_status and identify the first stage without a verified artifact. Compare the saved path and revision with the actual output. Resume interrupted work from the last durable result. Check the status of an outstanding job before resubmission. For each completed step record what changed and how it was checked. Use goal_step_failed for a concrete blocker, including the missing input or failed command. Before goal_finish verify the requested deliverable, the latest review and outstanding checks.

## Resume after an interruption

Read `goal_status()` and match the active step to the last saved result. If an operation was pending, inspect its actual effect first. A file may already exist after a timeout. Reopening it is safer than repeating a write.

Only after verification, use `goal_step_done(n=step_number, note=observed_result)` with the number from the saved plan. If a check failed use `goal_step_failed(n=step_number, note=failure_and_next_check)` instead. Do not run both for one attempt. Confirm the resulting status before proceeding. A paused assignment stays paused until the owner resumes it.

## Verification

Use goal_step_failed for a concrete obstacle and state what would unblock it. Respect pauses. Finish only after checking the intended outcome, outstanding review findings and failed checks. Summarize artifacts and known limitations.
