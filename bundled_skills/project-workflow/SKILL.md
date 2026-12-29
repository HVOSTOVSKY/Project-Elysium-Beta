---
name: project-workflow
description: Use this guide to take a project from brief to verification. Read goal_status, inspect existing work and choose one authorized project root.
stage: tested
tags: project plan,project milestones
tools: goal_status, goal_project_stage, goal_project_check, goal_project_review, goal_step_done, goal_step_failed, goal_finish
author: Elysium
created: 2026-12-14
updated: 2026-12-28
---

# Take a project from brief to verification

## Before you start

Read goal_status, inspect existing work and choose one authorized project root. For engineering, move from brief to architecture and implementation. For a presentation or visual project add content and design before architecture. Register each real file inside the root with goal_project_stage, its stage and a concise decision summary.

## Procedure

The brief fixes the audience, outcome and acceptance checks. Content records the claims and sources. Design tests a representative screen. Architecture identifies file boundaries, dependencies and verification commands. Give delegate_to_coder explicit target_files and only required context_files. Inspect what actually changed.

## Record the approved stages

Call goal_status first. Use the project type returned by the assignment. For presentations prepare brief, content, design, architecture and implementation in that order. The brief identifies audience, outcome and acceptance tests. Content records sources and slide order. Design demonstrates a representative screen. Architecture records module boundaries, file paths and verification commands. Record each actual artifact with goal_project_stage(root, stage, artifact, summary) in the same approved project directory.

## Delegate and verify

If the assignment requires a coding route, invoke delegate_to_coder with the target files and only the relevant context. Inspect the resulting file changes. A plan or an empty diff cannot satisfy implementation. Use goal_project_check with a JSON array of command objects containing kind and argv. Include lint and test for code, lint and browser for presentations. Run goal_project_review after successful checks. Resolve critical and important findings and repeat checks after edits. Record the result with goal_step_done or the concrete failure with goal_step_failed. Resume by reading saved state after a restart.

## Check a resumed presentation

Use `goal_status()` to recover the active project and stage. For an existing brief use `goal_project_stage(root=project_root, stage="brief", artifact="brief.md", summary=brief_summary)` only if the stage is still pending. Confirm the artifact belongs to this project. Continue from the first missing stage.

For a deck, keep the browser check separate from lint. Review the final files with `goal_project_review()` after the required checks pass. If a finding blocks delivery, correct the specific file and rerun affected checks and review. Finishing the last planned step alone cannot clear a blocking review.

## Close the active assignment

Read goal_status again after a restart. Compare the active assignment, remaining steps, saved checks and review findings against the deliverable. When all are complete, an explicit close can use `goal_finish(note=verified_summary)` if the assignment is still active. Read the returned status. A blocked review or missing check leaves work open. Preserve an intentional pause.

## Verification

Run goal_project_check with JSON objects containing kind and argv. Code needs lint and test. A presentation needs lint and browser. Run goal_project_review, fix blockers and repeat affected checks. Resume from saved evidence after interruption. Deliver a usable path, verified behavior and outstanding limitations.
