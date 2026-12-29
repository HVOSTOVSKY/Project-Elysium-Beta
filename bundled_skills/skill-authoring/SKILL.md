---
name: skill-authoring
description: Use this guide to draft and test a reusable skill. Search existing guides for overlap.
stage: tested
tags: new skill,write a skill,create a skill
tools: skill_write, skill_update, skill_search, skill_check, skill_stats, skill_feedback, tool_search
author: Elysium
created: 2026-09-22
updated: 2026-12-28
---

# Draft and test a reusable skill

## Before you start

Search existing guides for overlap. Identify a recurring task, the words that should trigger it, a nearby counterexample and a measurable completion condition. Prefer updating a suitable existing skill over creating a duplicate.

## Procedure

Use a stable lower-case name, a description explaining when to load, specific tags and only actual tool IDs. Give ordered actions, constraints, recovery and verification. Put long reference material in adjacent files. Leave credentials and chat-specific details out.

## Check routing and availability

Use skill_search and skill_load before adding another guide. Read skill_check and skill_stats. Reproduce the trigger with a direct request, a paraphrase and a negative example. Confirm tool names and arguments with tool_search. List callable tools under tools and prerequisite guides under requires. Describe a small procedure with a concrete acceptance check and a recovery path. Keep credentials and chat transcripts out of examples.

## Preserve the previous version

Use skill_write for a new draft or skill_update for an intentional edit. Read back the saved guide and inspect its section headings, tool availability and first-load size. Check the retained version before rollback. Run the procedure manually and retain its evidence. A draft stays out of automatic discovery until the owner approves it.

## Test a candidate against the existing library

Try `skill_search(query="review a patch")` and compare the closest matches with `skill_check(name="code-review")`. Inspect `skill_stats()` for existing usage. If an existing guide covers the trigger, improve the missing step in that guide. A separate draft needs its own trigger and counterexample. Check that a missing optional tool yields a clear recovery step.

## Record a result after use

After trying the loaded revision on a real task, record one assessment in the same session. A failed verification can justify `skill_feedback(name=guide_name, helped=False, note=observed_failure)` when the procedure caused the failure. Include the failing step and evidence. Leave untried procedures unrated. Read the new revision before assessing it again.

## Test an upgrade without losing edits

Compare the shipped `bundled_skills` directory with a fresh disposable profile. Keep a new procedure in draft for review. For a revision of an existing guide, record the previous stock digest from the unmodified release before changing `SKILL.md`. Check the complete directory, including each attachment.

Test the upgrade on three copies. Leave the first unchanged, edit a paragraph in the second and edit only an attachment in the third. Check that the first receives the new guide and both edited copies retain their local files. Repeat after restart. A revision with different instructions needs its own feedback. Never add the digest of a personal edit to the stock upgrade list.

## Verification

Use skill_write or skill_update, then skill_check. Try one matching request and one unrelated request. Keep a new or substantially revised procedure in draft pending owner review. Record feedback only after real use.
