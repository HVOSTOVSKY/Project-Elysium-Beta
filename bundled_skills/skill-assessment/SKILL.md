---
name: skill-assessment
description: Use this guide to evaluate a skill after use. Separate discovery, loading, application and a verified result.
stage: draft
tags: assess skills,review skills
tools: skill_stats, skill_check, skill_search, skill_feedback
author: Elysium
created: 2026-12-26
updated: 2026-12-27
---

# Evaluate a skill after use

## Before you start

Separate discovery, loading, application and a verified result. Read skill_stats and inspect suspicious entries with skill_check. Compare the skill's intended trigger with what actually happened in the current task.

## Procedure

Give skill_feedback once in the same session within the feedback window after applying the skill. Pass a Boolean helped and a concrete observation. A load alone is insufficient evidence. Leave the assessment unknown when no outcome was observed.

## Rate a recent use

Use skill_feedback(name, helped, note) once after actually loading and applying the guide in the same conversation and session. Cite the step that helped or conflicted with the real tool. A repeated section read is one observation. Skip drafts and stopped work. If the window expired, wait for the next genuine use. Do not manufacture historical votes.

## Interpret the evidence

Compare skill_stats and skill_check with a direct request, a paraphrase and an unrelated chat. Count observed ratings, misses and unrated loads separately. A draft missing from automatic hints is expected. Confirm the tool contract and guide revision before changing a procedure. One rating cannot establish a trend.

## Record one observation

After a real successful use, an example is `skill_feedback(name="debugging", helped=True, note="The minimal case reproduced the failure before the change")`. Replace the example with the actual skill and observed outcome. Use helped=False for a demonstrated failure. A rejection for a stale or duplicate vote ends that attempt.

## Verification

Propose one testable improvement, a contrasting request that should not trigger the skill and a way to check the result. Leave approval and stage changes to the owner.
