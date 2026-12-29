---
name: llama-tuning
description: Use this guide to measure local inference performance. Capture the installed binary version, supported flags, model and quantization, context length, GPU offload, batch size and current memory use.
stage: tested
tags: local model,inference speed,model tuning
tools: model_status, model_start, engine_status, resources, trace_show, log_search
requires: performance
author: Elysium
updated: 2026-12-28
---

# Measure local inference performance

## Before you start

Capture the installed binary version, supported flags, model and quantization, context length, GPU offload, batch size and current memory use. Consult flags.md and the actual executable's help. Preserve the working profile.

## Procedure

Use the performance guide. Measure cold start separately from at least three warm runs of the same prompts. Compare time to first token, prompt ingestion, generation speed, peak memory and output accuracy. Change one setting per run.

## Measure a profile

Record the provider, model file and quantization, context, active GPU layers, cache format and concurrent requests. Compare engine_status, model_status and actual free memory before and after warm-up. Repeat the same prompt and output length. Measure prompt processing, first token, decode speed and peak memory separately. Change one parameter between trials. Verify template handling, stop conditions, structured tool calls and context growth. Enable speculative decoding only for an engine and model that support it. Retain the last working configuration.

## Find where the time went

Capture `model_status()`, `engine_status()` and `resources()` before changing a profile. Read `trace_show(turn=turn_id)` for a measured turn. Check `log_search(needle="loading", since="1 hour ago")` for a cold start. Separate model loading, prompt processing, generation and time spent in tools.

When counters are available, calculate prompt tokens per second from 1000 × prompt_n / prompt_ms and decode tokens per second from 1000 × predicted_n / predicted_ms. Skip a zero or missing duration. Repeat with the same context and cache state. A faster warm prompt says little about decode speed. Record memory headroom and restore the previous settings if the comparison regresses.

## Fit a local model into memory

For a status question, inspect the active profile and logs without starting a model. Before a trial, agree on a restart window and leave the saved profile intact. Keep the same number of slots and test the longest intended request. Measure the extra memory used by the KV cache and any vision projector.

For mixture-of-experts weights, if supported, try increasing `--n-cpu-moe` in small steps. For dense weights, reduce GPU layers a few at a time and check whether memory bandwidth now limits generation. Test a smaller context separately if the task allows it. Reserve space for other active studios.

## Check speculative decoding

Read the engine verdict and the effective launch arguments. In automatic mode the local engine skips MTP for weights without a prediction head, mixtures of experts and profiles with a negative verdict. A dense model may trade GPU layers for the draft cache. Compare accepted tokens, total response time and memory use with speculation off and on. Keep an improvement only if it survives repeated trials with equivalent output.

## Verification

Check long context, structured tool calls and cancellation after changes to cache precision. For speculative decoding record acceptance and total memory. Prefer the stable configuration when differences fall within run-to-run variation. Restore the last working profile on memory pressure.
