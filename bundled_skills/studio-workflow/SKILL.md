---
name: studio-workflow
description: Use this guide to move a project between creative tools. Identify the deliverable, source files, editor, aspect ratio, sample rate, duration and required output formats.
stage: draft
tags: music and cover art,multimedia project
tools: studio_assets, studio_transfer, studio_sketch, studio_sketch_status
author: Elysium
created: 2026-12-26
updated: 2026-12-28
---

# Move a project between creative tools

## Before you start

Identify the deliverable, source files, editor, aspect ratio, sample rate, duration and required output formats. Inspect studio_assets and distinguish an editable project from a flattened export.

## Procedure

Work on a revision. Verify the source asset ID and destination before studio_transfer. Keep references and timing intact. For a combined sketch supply only the requested visual, musical and narration inputs and check studio_sketch_status before continuing.

## Transfer one asset

Use studio_assets(source, limit=12, offset=0) and inspect assets, total and targets. Check imagine, design, music and video as appropriate. Query gamesmith separately for covers. Confirm the actual asset ID and revision. studio_transfer(asset_id, target) modifies a project. Video adds a clip, design creates a layout, music imports a sample or soundtrack and Imagine prepares a reference. Read the destination before retrying an uncertain transfer.

## Track a sketch

Use studio_sketch for an original eight-bar sketch and cover. Choose dusk, pulse or fracture and specify whether a montage is wanted. Keep the returned identifier for studio_sketch_status. Inspect each output independently and resume from the last successful stage if one studio is unavailable.

## Make a cover into a clip

Look up `studio_assets(source="imagine", limit=12, offset=0)`. Match the title, type and date, then check that video appears in targets. On a request to add that cover, use `studio_transfer(asset_id=cover_id, target="video")`. Check ok and inspect the new clip. Refresh the asset list if the file changed. After an interrupted transfer inspect the timeline first to avoid inserting the same clip twice.

## Specify a new sketch

For a requested montage try `studio_sketch(title="Beacon", style="dusk", video=True, reference=cover_id)`. Use an Imagine or Design image ID for reference. For a newly generated image supply subject instead. To revise the image keep its subject and seed and describe one change in feedback. The title limit is 44 characters. Choose 65–190 BPM or 0 for the style default. Narration requires video and fits on one line of up to 460 characters.

Poll `studio_sketch_status(id=sketch_id)`. While queued or working, retain the ID. On failed, identify the stage, show the error and list usable outputs. Confirm complete and inspect every requested file before offering delivery.

## Verification

Open the receiving project, check paths, sync, color, audio levels and final duration. Render a short representative segment before a full export. Reopen the finished file and provide separate paths for the editable project and the deliverable.
