// Lint scripts extracted from HTML pages.
//
// Most scripts are inline.
//
// Combine script blocks per page to share their scope.
//
// Each rule targets a runtime failure.
//
// Protect restricted globals from shadowing.
export default [
  {
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: "script",
      globals: {
        window: "readonly", document: "readonly", console: "readonly",
        navigator: "readonly", location: "readonly", history: "readonly",
        screen: "readonly", performance: "readonly", localStorage: "readonly",
        sessionStorage: "readonly", fetch: "readonly", URL: "readonly",
        URLSearchParams: "readonly", Headers: "readonly", Request: "readonly",
        Response: "readonly", FormData: "readonly", Blob: "readonly",
        File: "readonly", FileReader: "readonly", Image: "readonly",
        Audio: "readonly", Event: "readonly", CustomEvent: "readonly",
        MouseEvent: "readonly", KeyboardEvent: "readonly",
        requestAnimationFrame: "readonly", cancelAnimationFrame: "readonly",
        setTimeout: "readonly", clearTimeout: "readonly",
        setInterval: "readonly", clearInterval: "readonly",
        queueMicrotask: "readonly", structuredClone: "readonly",
        IntersectionObserver: "readonly", MutationObserver: "readonly",
        ResizeObserver: "readonly", WebSocket: "readonly",
        EventSource: "readonly", AbortController: "readonly",
        getComputedStyle: "readonly", matchMedia: "readonly",
        alert: "readonly", confirm: "readonly", prompt: "readonly",
        HTMLElement: "readonly", Node: "readonly", NodeList: "readonly",
        DOMParser: "readonly", XMLHttpRequest: "readonly",
        Math: "readonly", JSON: "readonly", Date: "readonly",
        Promise: "readonly", Map: "readonly", Set: "readonly",
        WeakMap: "readonly", WeakSet: "readonly", Symbol: "readonly",
        Proxy: "readonly", Reflect: "readonly", BigInt: "readonly",
        Intl: "readonly", Array: "readonly", Object: "readonly",
        String: "readonly", Number: "readonly", Boolean: "readonly",
        RegExp: "readonly", Error: "readonly", TypeError: "readonly",
        parseInt: "readonly", parseFloat: "readonly", isNaN: "readonly",
        encodeURIComponent: "readonly", decodeURIComponent: "readonly",
        Uint8Array: "readonly", Float32Array: "readonly",
        ArrayBuffer: "readonly", TextEncoder: "readonly",
        TextDecoder: "readonly", crypto: "readonly", THREE: "readonly",
      },
    },
    linterOptions: { reportUnusedDisableDirectives: false },
    rules: {
      // Catch misspelled names before a ReferenceError.
      "no-undef": "error",
      // Detect redeclarations in adjacent scripts.
      "no-redeclare": "error",
      // Overwriting the step function broke requestAnimationFrame.
      "no-func-assign": "error",
      // Prevent shadowing of restricted globals such as undefined.
      "no-shadow-restricted-names": "error",
      "no-dupe-keys": "error",
      "no-dupe-args": "error",
      "no-dupe-else-if": "error",
      "no-duplicate-case": "error",
      "no-unreachable": "error",
      // Guard against accidental assignment in conditions.
      "no-cond-assign": "error",
      // Detect comparisons with constant results.
      "no-constant-binary-expression": "error",
      "no-self-assign": "error",
      "no-self-compare": "error",
      "no-constant-condition": "error",
      "use-isnan": "error",
      "valid-typeof": "error",
      "no-sparse-arrays": "error",
      "no-empty": ["error", { allowEmptyCatch: false }],
      // Do not silently swallow exceptions.
      "no-unused-vars": ["warn", { args: "none" }],
    },
  },
];
