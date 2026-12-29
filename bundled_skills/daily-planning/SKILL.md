---
name: daily-planning
description: Use this guide to plan reminders and recurring tasks. Distinguish a one-time reminder from a recurring task and a suggestion.
stage: draft
tags: daily plan,reminder,remind me,schedule my day
tools: now, daily_list, reminder_list, reminder_add, reminder_cancel_last, schedule_list, schedule_add, schedule_remove, evening_setup
author: Elysium
created: 2026-12-26
updated: 2026-12-28
---

# Plan reminders and recurring tasks

## Before you start

Distinguish a one-time reminder from a recurring task and a suggestion. Check the user's time zone, date, intended chat and actual current time. Resolve ambiguous dates before scheduling anything.

## Procedure

Inspect reminder_list or schedule_list for an existing entry. Prefer a one-time reminder for a single event. For cron verify weekdays and local time, consider missed runs and prevent duplicate delivery.

## Confirm one delivery

Read now(), daily_list() and reminder_list(). The list of upcoming reminders can include questions beyond today. If the channel has already confirmed a reminder, check that entry before adding anything. For one occurrence use reminder_add with a supported time expression and the message in the intended private chat. Confirm the returned date, local time and destination. reminder_cancel_last affects the last item created, which can differ from the next one due.

## One request, one schedule

For a single reminder, use `reminder_add(when="tomorrow at 09:30", text="Bring the documents")`. Use the equivalent local wording for Russian, Japanese or Chinese. A future local date uses YYYY-MM-DD HH:MM. For a delay use “in 20 minutes” or its local equivalent. Keep the reminder text separate. Clarify an elapsed time before retrying.

For a requested weekday briefing in a private Telegram chat, check `schedule_list()` first. An example is `schedule_add(task_id="weekday-plan", schedule="0 9 * * 1-5", kind="ask", payload="Summarize the morning plan", chat_id="current")`. The task has its own context. Include what it needs without private conversation excerpts. An empty chat_id gives no chat delivery. A deferred model call still needs a delivery check. For weekends at 10:30 use `30 10 * * 0,6`. Remove a confirmed ID with `schedule_remove(task_id="weekday-plan")` only on request. For the built-in evening summary use `evening_setup(time_value="20:30", enabled=True)`.

## Verification

Read back the saved schedule and the next occurrence. Explain how to cancel or adjust it. A proposed routine needs the user's confirmation before enabling it. Never infer successful delivery from successful registration.
