---
name: http-integration
description: Use this guide to integrate an HTTP service. Identify the API contract, authentication, supported versions and limits.
stage: tested
tags: api integration,http request,webhook
tools: sandbox_run, web_fetch, verify_code
requires: python-craft
author: Elysium
created: 2026-09-24
updated: 2026-12-28
---

# Integrate an HTTP service

## Before you start

Identify the API contract, authentication, supported versions and limits. Keep secrets outside URLs, logs and errors. Validate destinations and redirects before forwarding credentials. Set connection and response deadlines and a maximum response size.

## Procedure

Validate status, content type and the required response fields. Distinguish missing data from service failure. Retry only idempotent operations within a bounded budget. Respect Retry-After. For a timed-out write reconcile the actual result first.

## Handle partial results

Set separate expectations for connection, response and the whole operation. Inspect the HTTP status and content type before decoding the body. Handle empty responses, malformed JSON and missing fields independently. On 429 respect Retry-After and the task deadline. Retry only a safe operation or one with confirmed idempotency. For an uncertain write, read back its state. Redact credentials from logs and errors. Test a delayed response, a truncated page and an expired credential with local fixtures.

## Test the response before sending a request

Start with a synthetic response. `sandbox_run(code="import json\nrow = json.loads('[]')\nprint(isinstance(row, dict))")` prints False. Valid JSON can still have the wrong shape. Exercise a missing field, an empty body, a rate limit and a timeout after the server accepted the write.

Use `verify_code(path=project_root, tests=True)` against a fake transport. Check the method, timeout and retry count. A timeout on a write leaves the outcome uncertain. Look up the operation by its identifier before retrying. Use web_fetch only for an approved public page without private headers or credentials.

## Distinguish transport failures from bad data

Use separate fixtures for a timeout, HTTP 429 with Retry-After, a 503, a truncated body and an HTML response with status 200. Bound the total time, attempts and bytes read. Check the content type, decode the expected encoding and validate required fields before committing any change. Return the last meaningful failure with sensitive headers removed.

For a create request whose response was lost, look up the operation by its recorded ID before retrying. If the provider supports idempotency keys, reuse the original key for the same operation. On a redirect check the destination again and never forward a private authorization header to another origin.

## Verification

Test success, wrong credentials, throttling, malformed data, truncation, timeout and cancellation with a local fixture. Keep a useful error and the previous valid result when possible. Report which live requests were actually made.
