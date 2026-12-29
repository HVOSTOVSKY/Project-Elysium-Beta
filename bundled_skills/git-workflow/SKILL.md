---
name: git-workflow
description: Use this guide to prepare a focused Git change. Locate the correct worktree and inspect branch, remote, status, staged diff and unstaged changes.
stage: tested
tags: commit changes,merge branch,git history
tools: git_status, git_diff, git_review, git_commit, git_log, verify_code
author: Elysium
created: 2026-09-24
updated: 2026-12-28
---

# Prepare a focused Git change

## Before you start

Locate the correct worktree and inspect branch, remote, status, staged diff and unstaged changes. Distinguish the requested work from unrelated edits. Check the repository's contribution rules.

## Procedure

Stage only the intended paths or hunks. Group changes by one verifiable purpose. Inspect generated output, binaries, local paths and credentials before committing. Run the relevant checks and review the staged diff again.

## Keep a recoverable history

Use git_status and git_diff to distinguish existing work, your changes and generated files. Inspect the staged diff including new files. Run the checks for that exact tree. Write a short imperative subject and explain the reason and verification when needed. For a shared revision prefer a revert after checking dependent changes. For a regression, identify a known-good revision and use a repeatable test in a clean worktree. Do not discard local edits or rewrite remote history to simplify a change.

## Review the actual selection

Run `git_status(repo=project_root)` and compare `git_diff(repo=project_root, staged=False)` with `git_diff(repo=project_root, staged=True)`. Check recent conventions with `git_log(repo=project_root, limit=5)`. Before an authorized commit, run `git_review(repo=project_root, staged=True)` on the reviewed selection. Stop if unrelated changes entered the index. Preserve them for their owner.

## Commit the reviewed files

For an authorized checkout, run `verify_code(path=project_root, tests=True)` and check which tests ran. This checks the working tree. If it differs from the staged changes, verify the selection separately. Only with permission and a reviewed index use `git_commit(message=reviewed_subject, repo=project_root, add_all=False)`. Read the result and confirm the new revision and any remaining changes.

## Verification

Write a concise subject explaining the change. Verify the commit and remaining status. Only push to a confirmed destination when requested. Stop on unexpected divergence and preserve local work.
