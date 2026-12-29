# Design checks from previous failures

## A canvas stays at 300 × 150

Measure the visible container after layout. Set the drawing buffer from the rendered dimensions and pixel ratio. Reapply the transform after resizing. A canvas may report its default width before layout. Validate the dimensions against the parent and repeat after the relevant panel becomes visible.

## Intent and behavior disagree

Read the code that runs. Inspect computed styles, active classes, event listeners and the effect of the last update. Check reduced motion and a background tab. An explanatory comment is a hypothesis until verified.

## A string match passes while the interaction fails

Drive the actual control. Check the visible result after the event, focus movement and navigation back. Test both the narrow layout and the normal desktop size. Check screenshots for clipping and missing images.

## Repeated exports overwrite the previous result

Keep a stable project ID and distinct revision or export names. Reopen the exact output file, verify its contents and link to that revision. Preserve the original source and references.
