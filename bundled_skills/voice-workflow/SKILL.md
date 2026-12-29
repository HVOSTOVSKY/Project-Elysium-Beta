---
name: voice-workflow
description: Use this guide to transcribe or synthesize speech. Identify whether the user wants transcription, a local audio file or a delivered voice reply.
stage: draft
tags: transcribe,voice message,speech recognition
tools: transcribe_audio, say_aloud
author: Elysium
created: 2026-12-26
updated: 2026-12-27
---

# Transcribe or synthesize speech

## Before you start

Identify whether the user wants transcription, a local audio file or a delivered voice reply. Confirm the input language, pronunciation, intended voice and destination. Check that the selected speech module and dependencies are available.

## Procedure

For transcription use transcribe_audio with the authorized recording. Preserve names, mark uncertain words and review timing. For speech prepare readable sentences, expand ambiguous symbols and render a short sample before a long passage.

## Separate input from delivery

For transcription use transcribe_audio(path) and preserve names, numbers and uncertain words. For minutes, include only explicit decisions, owners and deadlines. A recorded question alone does not authorize sending audio. For a local preview use say_aloud with send=false, then verify a readable path and positive duration. A transcription round trip can catch omissions but cannot establish natural delivery.

## Avoid duplicate voice replies

When the channel will speak the response, provide just the intended text. Otherwise use send=true only for an explicit request to deliver a voice message. Keep links and formatting out of spoken copy. Split long material at natural boundaries within the tool limit. If a local recording succeeded but delivery is uncertain, preserve its path and check the receipt before another send.

## Separate input from output

For a transcript call `transcribe_audio(path=recording_path)`. A voice attachment alone gives no instruction to send a recording. For a requested local audition use `say_aloud(text=approved_text, send=False)`. Check decoding and duration, then listen for missing words and names. If a recording was already delivered in the requested chat, avoid a second send.

## Verification

Verify the audio opens, duration is plausible and speech is intelligible. Keep a local export separate from sending it. Use say_aloud with delivery only when requested. Report a missing voice or engine instead of silently changing it.
