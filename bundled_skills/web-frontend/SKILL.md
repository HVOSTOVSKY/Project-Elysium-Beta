---
name: web-frontend
description: Use this guide to build a browser interface. Start with the actual content, primary interaction, supported browsers and existing design system.
stage: tested
tags: web page,website,landing page
tools: verify_code, write_file, read_file, design_new, design_save, design_look
requires: design-direction
author: Elysium
created: 2026-09-24
updated: 2026-12-28
---

# Build a browser interface

## Before you start

Start with the actual content, primary interaction, supported browsers and existing design system. Use semantic HTML, a logical heading hierarchy and labeled native controls. Plan explicit loading, empty and error states.

## Procedure

Build a responsive layout that accommodates long translations and dynamic data. Preserve keyboard focus across updates. Escape untrusted text and keep network failures recoverable. Prevent duplicate submissions and stale responses from replacing newer results.

## Test the served page

Use native controls with visible labels and clear image alternatives. Connect loading, empty, error and retry states to real data. Cancel or ignore superseded requests when users switch views. Escape untrusted content and preserve the user's input after a failure. Check keyboard access and reduced motion, then load from the target base path at two widths. Inspect the console and failed requests before and after a reload.

## Test a stale response

For a new prototype start with `design_new(title="Library", purpose="Find a saved project")`. Preserve the returned identifier and save the complete page with `design_save(project=project_id, html=document)`. Inspect `design_look(project=project_id, question="Can the user clear the search with a keyboard?")`.

Start a slow query, issue a second query and let the first finish last. The most recent request must own the results and loading state. Cancel obsolete work or check the request ID before updating the page. Check focus after clearing and after an error. Run `verify_code(path=project_root, tests=True)` on the saved implementation.

## Verification

Run the interface in a browser. Check navigation, forms, refresh, narrow width, zoom and keyboard access. Inspect console errors and broken assets. For an offline deliverable disconnect the network and reopen the final entry point.
