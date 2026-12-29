# External dependencies

Prefer the local presentation library for an offline deck, a single-file handoff, restricted viewers and any project that must run without installation.

For an interactive site, establish what the existing stack provides and what additional behavior is required. Compare the cost of a dependency with a small local implementation. A charting library can justify its weight for interactive data exploration. A simple labeled comparison can usually use native SVG.

Check licensing, accessible alternatives, supported browsers, transfer size, performance and behavior without a network connection. Confirm external access is permitted before requesting any remote resource. Never expose private content to a hosted renderer.

Pin an exact version and keep the required license files with distributed assets. Load code once. Check initialization order, resize handling and cleanup when the viewer changes slides. Provide a readable fallback when scripts are unavailable. Verify the final package in the target browser with network requests visible.
