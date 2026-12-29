# Python delivery checklist

- **Correctness** — Try empty and missing inputs, boundary values, Unicode and an older saved record. Check defaults, mutation and return types.
- **Failures** — Exercise the first rejected input and a failure midway through a write. Preserve the original exception. Provide an actionable message without credentials.
- **Resources** — Close files, sockets and database transactions on every exit. Bound retries, memory and output size. Remove only temporary paths owned by the current run.
- **External data** — Validate configuration and decoded payloads at the boundary. Use parameterized queries and argument lists. Check resolved paths and permissions.
- **Concurrency** — Handle cancellation and timeouts. Test duplicate submissions and shutdown. Keep blocking work off the event loop.
- **Performance** — Measure a representative workload before optimizing. Check for repeated I/O, needless copies and per-row queries.
- **Project conventions** — Use the supported interpreter and configured checks. Test from another directory with an isolated profile. Record the actual command, outcome and skips.

## Failure probes

- [ ] Trace each return path. Test a missing key, an empty input, zero as a valid value, and malformed numeric text. Use `is None` for the missing sentinel. Distinguish a rejected conversion from an internal programming error.
- [ ] Mutate a dictionary while iterating over a snapshot of its keys. Invoke each callback after the loop ends. Bind the loop value explicitly, for example `lambda item=item: show(item)`.
- [ ] Inject a write failure. Create a temporary sibling of the destination, close it before `os.replace`, remove a failed temporary file and check the previous file survived. Chain a translated exception with `raise ... from error`.
- [ ] Pass a filename with spaces and punctuation as one argument with `shell=False`. Bound network and subprocess waits. Resolve symlinks before checking the allowed root. Check that logs and exception messages omit secrets.
- [ ] Initialise locks before sharing state. Use `copy_context()` per submitted task only when its worker should inherit the caller’s context. Submit work for two different users on the same thread and check the scope after an exception. Cancel queued work and join owned workers before closing storage.
- [ ] Measure with `time.perf_counter()` or `cProfile`. Count database calls for one row and a hundred. For large text output, collect pieces and join once or stream incrementally.
