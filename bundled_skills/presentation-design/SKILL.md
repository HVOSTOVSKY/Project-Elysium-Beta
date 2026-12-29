---
name: presentation-design
description: Use this guide to design and verify a presentation. Use project-workflow for a multi-stage deck.
stage: tested
tags: presentation,slides,slide deck,slideshow
tools: design_brief, design_new, design_save, design_look, design_list, design_deck, read_file
author: Elysium
created: 2026-08-20
updated: 2026-12-28
---

# Design and verify a presentation

## Before you start

Use project-workflow for a multi-stage deck. Establish the audience, desired decision, source facts, duration and display constraints. Plan each slide as one claim supported by evidence. Pick an opening and closing that fit the occasion.

## Procedure

Use design_brief and design_new when available. Consult lib/README.md and the local composition examples. Establish type, color, spacing and a consistent grid on a real slide. Vary diagrams, full-width evidence and focused text. For an offline deck package all dependencies locally and implement keyboard, pointer and touch navigation.

## Save a reviewable deck

For a project assignment load project-workflow first. For an existing deck use design_list. Otherwise call design_new with kind=deck or kind=page and preserve its identifier and brief. Read the generated entry point and use relative paths for local assets. Choose one layout from templates/index.md or lib/compositions.html. Replace the sample copy and data. Send a complete updated document to design_save and confirm the new revision. Use design_look to ask about the densest slide.

## Test the audience view

At 1440 and 390 pixels inspect text wrapping, overflow, contrast, keyboard navigation, focus, the first and last slide and any interactive controls. Verify the exported file from a fresh directory with the network disabled. Record any optional feature that needs the network. Distinguish an automated layout check from actually viewing the screenshots. Repeat the checks on the final saved version.

## Inspect the final file

Check `design_list()` before creating a project. For a new deck use `design_new(title="Ferry timetable", purpose="Help commuters choose a crossing", kind="deck")`. Save the revised source, then ask `design_look(project=project_id, question="Can the last departure be read on a phone?")`.

For standalone HTML in the sandbox use `design_deck(path="deck/index.html", slide=1)` with the actual relative path. Inspect the resulting image. Repeat on the busiest slide. If the browser is unavailable, identify that gap even when the markup check passed.

For the optional local browser checker, supply at least one HTML file. A usage error means no page was inspected. Only report a visual check after inspecting the captured slides.

## Verification

Save with design_save and inspect the rendered result with design_deck or design_look. Test every slide, phone width, focus, first and last controls, text overflow, missing fonts and images. Verify the final file offline. State checks and limitations before delivery.
