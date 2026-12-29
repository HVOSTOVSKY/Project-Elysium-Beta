---
name: python-craft
description: Use this guide to write maintainable Python. Inspect pyproject.toml, supported versions and nearby patterns.
stage: tested
tags: python script,python function
tools: verify_code, code_review, sandbox_test, sandbox_run
requires: code-ladder
author: Elysium
created: 2026-09-24
updated: 2026-12-28
---

# Write maintainable Python

## Before you start

Inspect pyproject.toml, supported versions and nearby patterns. Define the input, return type and expected exceptions. Separate parsing and pure transformations from file, network or database operations. Review checklist.md before delivery.

## Procedure

Prefer explicit dependencies, small functions and names tied to the domain. Use context managers for owned resources, bounded timeouts for I/O and parameterized SQL. Preserve exception context and catch only failures the caller can handle. Avoid import-time work on user data.

## Make cleanup observable

Handle OSError, JSONDecodeError and invalid input at the boundary that can explain or recover from the failure. Use context managers for files, transactions and worker pools. Set an explicit text encoding and timeout. Validate external data before mutating state. For a thread handoff capture the correct scope, propagate errors to the caller and avoid waiting while holding a shared lock. Exercise cancellation during a write and verify a clean restart with the previous data intact.

## Exercise the failure path

For a subprocess use an argument list, an explicit timeout and a bounded output policy. Inspect the return code before interpreting stdout. A driver can print a human-readable error where a CSV row was expected. Test a normal row, no output, a nonzero exit, an invalid field and a timeout.

Run `sandbox_test(path=sandbox_project)` for a supported sandbox project. For an authorized checkout use `verify_code(path=checkout, tests=True)`. Inspect the selected tests and exit status. Check that a failed operation closes files and leaves the previous result intact.

## Reproduce a boundary case

For a date parser, isolate the library assumption with `sandbox_run(code="from datetime import date\nprint(date.fromisoformat('2024-02-29'))", lang="python")`. Repeat with 2023 and expect a ValueError. Then run both inputs through the actual application and verify its public error handling.

## Test a worker with two callers

A pooled worker can run several conversations in succession. Pass the intended scope explicitly or capture a fresh `copy_context` for each submission to a trusted worker that should inherit the caller's permissions. Never rely on a worker's default identity. Exercise both requests on one thread in an isolated checkout.

```python
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from ely.core.scope import current_scope, reset_scope, set_scope

before = current_scope()
with ThreadPoolExecutor(max_workers=1) as pool:
    jobs = []
    for caller in ("harbour", "garden"):
        token = set_scope(caller)
        try:
            jobs.append(pool.submit(copy_context().run, current_scope))
        finally:
            reset_scope(token)
    assert [job.result(timeout=5) for job in jobs] == ["harbour", "garden"]
assert current_scope() == before
```

Repeat with a failing job and check that the next request still sees its own scope. Keep heavy optional imports inside the feature that needs them so a missing package cannot prevent unrelated plugins from starting.

## Verification

Exercise empty input, Unicode paths, malformed values, cancellation and cleanup. Run the focused tests, relevant static checks and the real entry point in an isolated environment. Confirm compatibility with the oldest supported interpreter.
