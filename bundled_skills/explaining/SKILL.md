---
name: explaining
description: Use this guide to explain a difficult idea. Identify the reader's starting point and what they want to decide or do.
tags: explain how,how it works
stage: tested
updated: 2026-12-28
---

# Explain a difficult idea

## Before you start

Identify the reader's starting point and what they want to decide or do. Start with the short answer in their language. Define only the terms needed for the next step.

## Procedure

Use one concrete example throughout. Trace the input, the operation and the visible result. For software, show a small valid command and explain what its output means. Mark assumptions and identify an important exception.

## Check that the example works

Start with a question the reader can answer after the explanation. Trace one concrete value through each step and name any prerequisite before using it. Define an unfamiliar term once. When a distinction matters, change just one condition and show how the result changes. Close with a prediction or a small check the reader can run. If a mechanism is uncertain, identify the observation that would settle it.

## Separate observation, inference and advice

For a timeout, first say which operation ran out of time. A connection timeout occurs while establishing contact. A read timeout can occur after a connection exists while the client waits for data. If all you have is a delay, ask for the phase in the log or compare connection time with time to first byte. State which explanation that evidence would support before recommending a change.

Preserve the reader’s language and use ordinary prose for a single chain of reasoning. If an analogy helps, keep it consistent and give the point where it stops applying.

## Verification

Check numbers, names and examples against the source. Close with a usable decision or a way to verify understanding. Avoid unexplained acronyms and analogies that break on the main example.
