---
name: draw-settings
description: Tune Imagine and DDRK Omega for detail, speed or softer shading. Check which settings actually affect the selected model.
stage: tested
tags: image generation settings,sampler settings
author: Elysium
created: 2026-09-22
updated: 2026-12-29
---

# Tune an Imagine render

## Start with the saved result

Confirm the backend, checkpoint, sampler, dimensions, prompt, seed, steps, adapters, strengths and reference roles. In Telegram the owner can inspect the sampler in drawing settings. Check the current chat’s overrides before assuming global defaults. These controls apply to DDRK. Read the actual sampler trace after rendering.

## Choose a quality setting

DDRK 1.12.0 supports Qwen Image 2.1 Turbo with eight Euler steps, CFG 1 and the fixed `ddrk_qwen21_turbo` schedule. The native ComfyUI path keeps the same sigmas for older nodes, masks and partial denoise. For a quick MOSS Image composition without references, fast caps automatic steps at ten. Short full runs use HC3 and `ddrk_beta_tail` when available. Keep explicit step counts and compare the actual schedules recorded in the trace.

For other flow matching models, fast and balanced use the same base solver, HC3 when available and HC2 otherwise. On a full generation with a compatible node, best uses the following scale for the refinement pass. A value of 1.0 means a single pass.

| Base | Scale |
| --- | ---: |
| Krea 2 | 1.33 |
| Anima | 1.33 |
| Qwen | 1.0 |
| Flux | 1.0 |

Refinement runs at 0.35 denoise. A noise mask, input denoise below 1 or a node without refinement support disables it. For example, correcting a hand with a mask should leave the canvas size unchanged. Check the dimensions of the saved result.

On EDM models such as SDXL, best requests RK4. It takes four model evaluations per step when active. The actual solver depends on the step count.

| Steps | Effective solver |
| ---: | --- |
| 6 | euler |
| 10 | heun |
| 12 | rk4 |

The cutoffs are six steps for Euler and ten for Heun. Above ten the requested RK4 remains active.

## Adjust detail and time independently

Start at neutral. For a sharper flow matching portrait try sharp at the same seed. On EDM that control has no effect. Smooth trades detail for smoother shadows. Keep lettering, diagrams and pixel art neutral. If a pose repeats, reduce structural reference strength separately from style or identity.

For slow runs measure model loading separately from sampling. Try fewer steps at the model’s preferred resolution first. A smaller canvas may cost facial detail. If memory is the constraint, try a supported smaller size at the same aspect ratio or fewer references. Record the compromise.

## Verify

Compare faces, shadow gradients, small text, line edges and texture noise at the same display size. Keep the reproducible baseline and report the settings actually used, including any solver fallback and whether a second pass ran.
