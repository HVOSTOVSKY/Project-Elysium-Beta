---
name: telegram-ux
description: Use this guide to format a clear Telegram reply. Lead with the result, blocker or decision the reader needs.
stage: tested
tags: telegram bot,bot keyboard
author: Elysium
created: 2026-09-22
updated: 2026-12-28
---

# Format a clear Telegram reply

## Before you start

Lead with the result, blocker or decision the reader needs. Keep the first screen useful. Use short paragraphs and group facts under descriptive headings. Reserve emphasis for the most important information.

## Procedure

Escape user content before applying supported formatting. Quote names or paths as inline code when helpful. Keep links readable and split long messages at semantic boundaries without breaking entities. Put verbose logs behind a deliberate follow-up.

## Check the phone view

Lead with the outcome or the single choice the reader needs. Keep a receipt short and put long diagnostics behind an explicit details action. Avoid echoing a whole command or local path. Use inline buttons for actions on this message and a persistent keyboard for common navigation. Check escaping, line breaks, wide characters and callback expiry. A second tap or reconnect must preserve a single durable action and one final response.

## Keep one message current

For a long operation store the original chat, topic and message identifier. Edit that progress message in place and end with a single result. Group repeated errors by cause and show one short recovery step. Use a list or a short monospaced block for aligned values. Check the rendered message with a filename containing angle brackets and an ampersand.

Keep callback_data within 64 UTF-8 bytes. Use a short action and record identifier. Resolve the record on the server and check the actor, conversation, topic, permissions and current state on every tap. Acknowledge the tap promptly. If the action expired, reopen the current view. Include Back on nested screens and omit actions that do not apply to the selected item. Route recognized reply-keyboard text before handing free text to the model.

## Verification

Review the actual mobile layout. Eliminate duplicate warnings, repeated status lines and internal instructions. Verify callback ownership and stale state. Confirm delivery before reporting it and reconcile uncertain sends before retrying.
