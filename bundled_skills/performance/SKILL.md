---
name: performance
description: Use this guide to measure and improve performance. Define the user-visible metric, representative input, hardware, build and target.
stage: tested
tags: performance,profiling,optimize speed
tools: sandbox_run, resources, trace_last, trace_show
author: Elysium
created: 2026-09-24
updated: 2026-12-28
---

# Measure and improve performance

## Before you start

Define the user-visible metric, representative input, hardware, build and target. Separate startup from steady state. For audio include sample rate, buffer size, missed deadlines, channels and voices. For generation separate prompt and output throughput.

## Procedure

Establish a baseline with repeated warm and cold runs. Measure latency distribution, memory, CPU and I/O. Profile the expensive path before optimizing. Change one variable and repeat the same workload. Check contention with background tasks.

## Compare equivalent runs

Freeze the input, device, build flags and concurrency. Measure a cold start separately from repeated warm runs. Capture wall time, CPU time, peak memory and tail latency. For real-time audio count buffer deadlines missed at a fixed sample rate and block size. Profile the slow path to distinguish waiting, allocation, I/O and computation. Compare the rendered result or exact output on the same input. Report variability and the smallest remaining bottleneck.

## Explain a slow reply

Use `trace_last(limit=5)` to find the right turn in the current conversation and `trace_show(turn=turn_id)` for its timings. Compare prompt_n, cache_n and prompt_ms separately from predicted_n and predicted_ms when available. For a nonzero generation time, output tokens per second are 1000 × predicted_n / predicted_ms. Compare identical prompts with and without a warm cache. Missing counters remain unknown.

## Measure the isolated cost

For a pure Python hot path, `sandbox_run(code=benchmark_source, lang="python", timeout=30)` can compare two local implementations on the same synthetic inputs. Check that outputs agree before timing. Separate startup from warm runs and report a median across repeats. Repeat the original end-to-end operation to check whether the change helps the user.

## Find the expensive call

On a disposable Python workload, run `python -m cProfile -s cumulative workload.py`. Compare cumulative time with time inside each function. A high call count often points to repeated work inside a loop. Separate file access and remote waits from CPU time. For a slow local model, measure loading, prompt processing and generation separately before consulting llama-tuning.

Try moving an invariant calculation outside the loop before caching. Limit any cache, include the caller's scope when data is private, and exercise a changed input, eviction and a second account. Measure the cold run and warmed repetitions with identical inputs and compare results as well as elapsed time.

## Verification

Compare the result against natural variation. Verify output equivalence and peak resource use. Report trade-offs, regressions, the test fixture and a rollback path. Keep quality and workload settings fixed unless the user explicitly accepts a change.
