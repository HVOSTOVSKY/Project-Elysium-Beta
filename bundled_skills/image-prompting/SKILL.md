---
name: image-prompting
description: Use this guide to compose and revise an image prompt. Separate required subject traits from pose, action, composition, lighting and medium.
stage: tested
tags: draw a picture,draw an image,generate an image,illustration
tools: image_registry, image_prompting, imagine
author: Elysium
created: 2026-08-20
updated: 2026-12-28
---

# Compose and revise an image prompt

## Before you start

Separate required subject traits from pose, action, composition, lighting and medium. Use image_registry to check the chosen model, supported reference inputs and LoRAs. For edits keep the original image, identify the exact change and list the features to preserve.

## Procedure

Put the main subject and spatial relationships first. Match the model's expected tag or natural-language format. Use a short negative prompt only where supported. Choose the aspect ratio for the final surface. Use a mask for a specific region and conservative denoise for identity-sensitive edits.

## Select the generation path

Use image_registry to confirm the installed base, supported size and compatible adapters. For a new drawing call image_prompting with the brief, inspect the prepared prompt and use imagine in the same conversation. Preserve any quoted lettering exactly.

## Edit a photo or reuse a reference

Check that the last image in this conversation is the intended source. With the Imagine engine, use edit=True and a short English prompt such as “Remove the background, preserve the hair and glasses”. Skip image_prompting for this direct edit. For a new scene, prepare the prompt first and use from_last_image=True with hold set to style, character or structure. Verify the chosen model supports the operation. If only a queue is available, explain the limitation before redrawing anything.

## Imagine Comics

For sequential artwork plan the shot, dialogue, actors and visible changes separately. Keep a consistent character card and record prop changes in reading order. Use a fresh MOSS scene for a new camera angle with visual references, or an edit for a correction to an existing frame. Place speech in a separate lettering layer. Check one representative panel and the next scene for continuity before submitting the chapter. Keep accepted panels when another one fails.

## Prepare a consistent two-panel scene

Inspect `image_registry()` and select a compatible installed model. For an explicit drawing request use `image_prompting(description="Wide shot of a courier in a violet coat at a ferry landing, brass lantern in her right hand, dusk, no lettering", model=model_id)`. Review the returned description, model and reference settings before generating.

For the second shot keep the coat, time of day and lantern hand constant. Change the framing to a close view of the ticket. In Imagine Comics record what moved between shots. Reuse the approved reference for identity. Correct a single panel through an edit when only the lantern hand is wrong. Avoid redrawing accepted panels.

## Try a manual storyboard in Imagine Comics

Open Comics and manga, choose Manual storyboard and turn off automatic drawing. Paste these three lines. Each contains a shot, dialogue, comma-separated cast and one visible change. Leave a field empty by keeping both separators.

```text
Mina holds her ticket at the pier | Last ferry? | Mina | ticket=intact
Close view of the conductor punching the ticket | | Mina | ticket=punched
Mina boards and slips the ticket into her pocket | All aboard! | Mina | ticket=
```

Use one panel per page for the first check. The second value replaces the first. The empty value clears the ticket state when it disappears from view. Inspect the first and last prompts for details leaking across panels. The dialogue belongs in two editable bubbles. Save and reopen the chapter before drawing. For a new MOSS scene choose up to six compatible references. Review the files in an editable ZIP for private reference images before sharing.

## Keep game frames separate from chat drafts

For an ordinary drawing prepared by image_prompting in this chat, invoke `imagine(prompt="")` once with the full ComfyUI studio. A queue-only interface needs a real prompt. Check the available signature and never reuse an unrelated draft.

For a game portrait use the selected party's portrait action. Check the selected campaign and name the hero in gm_portrait. A preview returns a frame description with dimensions. Only the owner can explicitly request rendering through gm_campaign_portrait with the exact campaign key and render=True. That path submits the frame itself. The table preview cannot render. In Telegram use the confirmation button once. Never translate the returned frame again or send it through the ordinary chat generator.

## Tune one visual property

Check `image_registry(model=model_id)` for compatible adapters. A slider adjusts one property by signed weight. Compare the same seed at zero and a small signed weight. Avoid competing prompt terms and leave the other controls fixed. At CFG 1 omit the negative prompt. Verify the actual result visually before commenting on details.

## Verification

Inspect the result at full and display size. Trace limbs from shoulder to hand, check reflections, lettering, emblem placement and crop. For transparency verify the alpha channel. Keep the model, seed, dimensions and reference roles for a repeatable revision.
