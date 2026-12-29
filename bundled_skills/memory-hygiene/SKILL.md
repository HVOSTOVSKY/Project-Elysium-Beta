---
name: memory-hygiene
description: Use this guide to maintain accurate memory. Identify the person, chat, project and time period before recall.
stage: tested
tags: memory cleanup,clean up memories
tools: remember, recall, memory_waiting, memory_about, memory_update, forget
author: Elysium
created: 2026-09-22
updated: 2026-12-27
---

# Maintain accurate memory

## Before you start

Identify the person, chat, project and time period before recall. Inspect memory_about and existing decisions. Separate direct statements from inferences, quotations, fictional events and temporary plans.

## Procedure

Keep one durable fact per entry. Use an expiry for short-lived information. If claims conflict, inspect their sources and ask for a decision only when it affects the outcome. Never store credentials or expose a private chat to another participant.

## Keep evidence and scope together

Before saving a preference, distinguish an explicit durable instruction from a temporary choice. Check the current conversation, owner and scope. Search for an existing record and update the specific outdated fact. Keep its supporting evidence and date. An observation may justify a candidate lesson. Only an approved lesson belongs in future decisions. Check retrieval in the intended scope and absence in an unrelated conversation. Never copy private messages, tokens or speculative personality traits into a shared skill.

## Correct one fact

For a confirmed change in working hours, locate the record with `recall(query="working hours")`. Confirm its scope and ID, then replace the full statement with `memory_update(fact_id=confirmed_id, text=corrected_fact)`. A guest submission can be pending. Check `memory_waiting()` in the authorized review context. For an explicit deletion request use `forget(fact_id=confirmed_id)`, then check retrieval. Leave the deleted statement out of subsequent notes. Deleting one fact makes no guarantee about transcripts or backups.

## Verification

Read the saved fact back in its intended scope. Check that obsolete information no longer guides the response. Confirm deletion by the selected ID when the user asks to forget something.
