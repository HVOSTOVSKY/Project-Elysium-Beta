---
name: shell-linux
description: Use this guide to run Linux commands safely. Confirm the working directory, distribution, shell, installed tools and target paths.
stage: tested
tags: shell script,linux command
tools: shell, job_status, resources, health_report
author: Elysium
updated: 2026-12-28
---

# Run Linux commands safely

## Before you start

Confirm the working directory, distribution, shell, installed tools and target paths. Inspect system state with read-only commands first. Check health_report when the issue concerns memory, disk or services.

## Procedure

Quote paths, bound output and use explicit timeouts. Avoid mixing user data and test directories. Check each pipeline stage. For a background task retain the job ID, read progress with job_status and verify ownership before stopping it.

## Match the active environment

Check the distribution, shell, account, working directory and service manager first. Use explicit Bash for Bash syntax if the interactive shell is fish. Inspect user services with systemctl --user only when available. Confirm whether a package is installed before proposing changes and match the package manager to the actual distribution. Check disk and process usage before starting expensive work. Track long jobs by their identifiers and verify the exit status.

## Diagnose a slow workstation

Check `resources()` and `health_report()` before changing services. Separate a capacity reading from a rate measured over an interval. Compare available memory, active swap traffic, free disk space and the process responsible for load. A missing GPU reading means unknown capacity.

Confirm the active shell before suggesting startup settings. In fish, use fish_add_path for an approved persistent PATH change. In Bash, test a temporary export in the current shell first. Distinguish user services from system services and inspect the matching logs before considering a restart.

## Inspect a user service

On a systemd host, identify the unit and account. For a user unit, inspect `systemctl --user status UNIT --no-pager` and `journalctl --user -u UNIT -b -n 50 --no-pager`. Replace UNIT with the observed unit name. Redact private values before quoting output. Check the executable, working directory and exit status against the expected profile. After an approved restart, verify the original operation as that user.

For a Bash script, quote path expansions, test paths containing spaces and handle expected nonzero statuses explicitly. Check the exit status of each important pipeline stage. In fish use `$status` immediately after a command, or `$pipestatus` after a pipeline. Check the installed package with the distribution’s own query command before suggesting a repair.

## Verification

Confirm the exit status and intended effect independently. Report the exact failing command and actionable error. Do not expose credentials, alter system policies or install packages without the required authorization.
