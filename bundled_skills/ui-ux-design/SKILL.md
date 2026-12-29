---
name: ui-ux-design
description: Use this guide to design a usable interface. Identify the primary action, user context and delivery surface.
tags: user interface,interface design,mobile layout
stage: tested
tools: design_new, design_save, design_look, design_list, design_brief
author: Elysium
created: 2026-11-10
updated: 2026-12-28
---

# Design a usable interface

## Before you start

Identify the primary action, user context and delivery surface. Sketch the shortest path to a meaningful result. Establish typography, spacing, hierarchy and contrast using real content and the longest supported labels.

## Procedure

Design loading, empty, success, error, retry and disabled states. Keep destructive actions distinct and reversible where practical. Support keyboard focus, touch targets and accessible names. Never encode important state by color alone.

## Exercise the complete interaction

Choose page, app, deck or component to match the actual deliverable. Before expanding a visual system, test the longest label, the densest list and the narrowest target. Check initial, empty, loading, partial, error, retry and saved states. Preserve typed values after a recoverable failure. Verify focus order, escape behavior, contrast, reduced motion and touch targets. Save the result and inspect the same screen at desktop and phone widths.

## Check the smallest screen first

For a requested prototype, start with `design_new(title="Session list", purpose="Resume an unfinished session")`. Pass the returned project identifier to `design_save(project=project_id, html=complete_html, note="Keyboard navigation and empty state")`. Check the saved version with `design_look(project=project_id, question="Can the entire primary action be read at the narrowest width?")`. Confirm by resizing the actual page and using only the keyboard.

## Test the path back to work

In a form keep labels visible after typing. Place an error next to its field and move focus to the first invalid value after submission. A failed save should leave all edits intact. Try retrying once and verify a single saved record. When a dialog closes, return focus to the control that opened it.

For a dashboard show the time range, unit, comparison period and last update beside the value. Distinguish zero from unavailable data. Test a narrow screen with a long localized label, a negative change and a missing value in adjacent rows. Keep the selected filter after opening a detail view and going back. On a landing page check that the first screen answers who it helps, what happens next and what the action costs.

## Adapt the layout to the task

For a dashboard, put the reporting period, units and last refresh next to the value. Align comparable numbers and label an empty series separately from a measured zero. Let the reader open the records behind an outlier. Check a stale reading during a failed refresh.

For a landing page, show one real result and the action that produces it. Test the first screen with the image unavailable. On a phone, keep the action reachable with the keyboard open, move secondary filters into a labelled disclosure and preserve the selection on return. Try navigating without hovering.

## Verification

Test a narrow phone, desktop viewport, zoom and long translations. Check wrapping, focus order, dialogs, scrolling and keyboard dismissal. Complete the primary task without a mouse and verify that state survives navigation.
