---
name: security-review
description: Use this guide to review trust boundaries. Use code-review with the actual diff and data flow.
stage: tested
tags: security review,security audit
tools: search_files, git_diff, where_is, code_impact
requires: code-review
author: Elysium
updated: 2026-12-28
---

# Review trust boundaries

## Before you start

Use code-review with the actual diff and data flow. Identify the actor, resource, permitted operation and scope. Check where authentication happens and where the final side effect is authorized.

## Procedure

Review paths, redirects, external content, credentials, subprocess arguments, database queries, uploads and logs. Use bounded synthetic fixtures. Keep secrets out of diagnostics. Confirm cancellation and failed validation leave no partial state.

## Review a change defensively

List trusted callers and untrusted inputs. Confirm that each read and write checks the current role, scope and ownership. Resolve file paths under their allowed roots and account for symbolic links. Check parameterized SQL, argument-list subprocess calls, output escaping and redacted logs. Verify denied operations against a local fixture and confirm that private data and state stay unchanged. Include a successful authorized control for every refusal.

## Trace a permission change

Review `git_diff(staged=True)` with the corresponding working changes. Use `where_is(name=handler)` and `code_impact(name=handler)` to locate the authority check. Locate queued work with `search_files(pattern="callback_data", path=client_root, glob="*.py")` when reviewing a Telegram button.

In a local fixture, enqueue a permitted action, revoke the role and confirm that the queued action is refused before writing. Verify the destination conversation and topic before sending an answer. Use synthetic identities. Keep tokens, request bodies and private chat content out of reports.

## Inspect the data boundary

Follow the caller from transport to storage. Obtain the identity and role from the authenticated session. Verify the active chat and resource owner again when applying a delayed action. Exercise a denied guest request using a synthetic record and check that the store is unchanged.

Resolve file destinations beneath the allowed root, account for symbolic links and use a safe temporary file for replacement. Bind SQL values, allow only known identifiers and pass subprocess arguments as a list without a shell. Prefer typed JSON for untrusted data. Redact credentials, authorization headers and private paths before recording errors. Check the failure log with a dummy secret.

## Verification

For each finding document the affected boundary, input, expected policy and observed behavior. Propose a small defensive fix and a regression test for permitted and rejected cases. State what was outside the review.
