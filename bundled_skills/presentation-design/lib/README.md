# Local presentation assets

Choose a structure from [the template index](../templates/index.md). Copy the required assets into the project and keep relative paths valid when exporting. Confirm the delivery constraints before adding [external libraries](libraries.md).

## Start with a representative page

1. Read tokens.css for palettes, spacing, type scale, radii, shadows and easing. Use a palette class on the body. Check fonts.css for font files and fallbacks.
2. Inspect [compositions](compositions.html), [styles](styles.html) and [additional styles](styles-extra.html) to choose a layout that fits the content.
3. Use layouts.css for the page grid and ui.css for controls. Inspect [components](components.html) and [charts](charts.html) for working examples. Label units, time periods and data sources.
4. Add atmosphere.css and motion.css selectively. The [effects](effects.html), [extended effects](effects-extra.html) and [SVG examples](svg-effects.html) demonstrate individual techniques. Load only the scripts you use.

## Check the export

Open the delivered page with network access disabled. Test keyboard and touch navigation, focus, reduced motion, long text, missing assets and a narrow viewport. Check the console and inspect the first, densest and last pages at the intended display size. For a deck, visit every slide.

The _src directory contains sources for the demonstration pages. Regenerate them only in a working copy and review the resulting changes before replacing a shared library.

## Assemble a single HTML file

Start with one template. Inline tokens.css in the head and choose one body class. Use `t-ink` or `t-carbon` for dark work, `t-sand` for warm paper, or inspect `t-cobalt`, `t-neon`, `t-mono`, `t-rose` and `t-forest` against the actual images. Set the palette, spacing and type scale once. Copy only the layout and motion rules used by the page. Embed the required images and use available fallback fonts.

Place the required parts of interactions.js at the end of the body. Its selectors form a contract with the markup.

| Markup | Behavior to verify |
| --- | --- |
| `.slide`, `.slide-bar`, `.slide-num` | Arrow keys, Home, End and clicks on the left and right halves move through slides. Reopen with `#s2` and check slide two and the progress indicator. |
| `[data-tabs]`, `[data-tab]`, `[data-panel]` | Match the buttons to the panels in the same group. Test two groups side by side. |
| `.rv`, `.stagger`, `.split` | The observer adds `.on` when the element enters view. Check initial visibility and the last line on mobile. |
| `[data-count]`, `[data-parallax]`, `.draw` | Verify final values, stable scrolling and the finished SVG with reduced motion enabled. |

Use at most one expensive effect per page. Emulate `prefers-reduced-motion: reduce` and verify every key point stays visible. Keep arrow and space key handling out of focused form controls. Copy the finished file to an empty directory and open it locally while offline to catch hidden dependencies.
