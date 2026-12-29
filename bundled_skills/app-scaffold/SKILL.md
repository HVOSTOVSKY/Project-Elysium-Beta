---
name: app-scaffold
description: Use this guide to build a working application. Identify the first task a person must complete and the environment where it will run.
stage: tested
tags: app scaffold,application scaffold
author: Elysium
created: 2026-08-20
updated: 2026-12-28
---

# Build a working application

## Before you start

Identify the first task a person must complete and the environment where it will run. Check the existing entry point, dependencies and launch command before choosing a framework. Use a single local page for a browser tool, a script for a batch process or the existing desktop toolkit when native integration matters.

## Procedure

Build one complete path from input to a saved result. Include an empty state, validation, recovery from invalid input and a way back. Keep storage separate from rendering and avoid dependencies the target cannot load.

## Choose an entry point

For a local command use argparse, document stdin, output and exit codes, and include one example with expected output. For a small service choose a loopback route and persist only the data that must survive restart. For a browser tool start with one offline HTML file and a sample record. Load design-direction before building a visual interface. Check available interpreters and packages in the target environment. Create files without replacing existing work. Test the real command or open the page from a new directory with no cached assets.

## Make the first run useful

For a file converter, start with one known input in a temporary directory. Read without modifying it, write the result to a separate path and reopen the output. Reject an existing destination unless replacement was requested. Verify that a malformed input leaves both originals intact. On the command line put diagnostics on stderr, return a failing exit code and keep stdout usable by the next command.

For a browser tool, reload with the network disabled and check what survives. Tell the user where local data lives and provide an export when the browser owns the only copy. For a service, make a real request from a second process and verify the response after restart. Check that closing the process releases its port.

## Choose a workspace

Check the available tools first. In an authorized project, use write_file for a new path and inspect existing files before editing. In a sandbox, run sandbox_test against its project directory. If a dependency is missing, identify the package from the project manifest and get approval before using sandbox_pip. Keep the user's environment separate. When execution is unavailable, provide the launch command and identify which checks are still pending.

## Match the application to the machine

For an offline browser utility, start with a local HTML page and test saving and reopening without a server. For a small Python desktop tool, check that tkinter and a display are available before selecting it. A game loop needs input, a clock and drawing. Confirm pygame is available before promising a playable build. For Android, check the JDK, SDK and Gradle wrapper and distinguish source generation from a built and tested package.

Prefer JSON for one small document and SQLite for related records or transactional updates. Try adding a record, closing, reopening and editing it. Test an unwritable destination without replacing a good file.

## Verification

Launch from outside the source directory. Try spaces and Unicode in paths. Save, quit, reopen and verify the same result with a fresh profile. Document the exact launch command and any unavailable platform checks.
