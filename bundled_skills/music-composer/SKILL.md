---
name: music-composer
description: Use this guide to compose and audition music in Euterpe. Establish the role of the cue, tempo, key, meter and intended duration.
stage: tested
tags: compose a song,compose music,write a song,music production
author: Elysium
created: 2026-11-17
tools: music_pieces, music_new, music_show, music_write, music_change, music_analyze, music_chord, music_listen, music_midi, music_history, music_patch, music_samples, music_clip, music_vst, music_instrument, music_ace
updated: 2026-12-28
---

# Compose and audition music in Euterpe

## Before you start

Establish the role of the cue, tempo, key, meter and intended duration. Inspect music_pieces and music_show before editing. For a new score use music_new and write a short motif in ABC. Check the unit note length, rests, pickups, ties and total beats per bar.

## Procedure

Build a section with contrasting rhythm, register and dynamics. Give bass and kick distinct space. Read music_instrument show before changing controls. Use music_analyze for harmony and music_listen to audition the real engine. Check level jumps, release tails, mono compatibility and the transition into the next section.

## Write and audition a phrase

In ABC with M:4/4 and L:1/8 each bar contains eight units. A2 occupies a quarter note. Count rests and pickups, then inspect the voices with music_show. For an existing score use music_change and preserve a recoverable revision in music_history. Inspect the instrument before selecting a preset. Use music_samples and music_clip for recorded material, music_patch for the legacy synth and music_vst for installed plugins. Compare stems and the full mix using music_listen with send=false. Measure peak level and release tails separately from musical judgment.

## Keep the output editable

Use music_midi for note exchange and verify the reimported tempo and bar alignment. Instrument timbre depends on the playback engine. For ACE use music_ace with separate song direction and lyric sections. Record the job identifier, poll it before a retry and audition the chosen result locally. Keep the source take and check that any vocal, stem or retake stays aligned before exporting.

## Audition before delivery

Inspect `music_history(piece=piece_id)` and `music_show(piece=piece_id, bars="1-4")` for the selected score. Use a copy for destructive edits. After changing one voice, compare the same bars at the same tempo and render locally with `music_listen(piece=piece_id, send=False)`. Verify the resulting file before offering it. For an existing ACE generation, pass the original ID to `music_ace(action="status", job_id=job_id, send=False)`. A pending job is a reason to wait, never a reason to submit a second generation.

## Build a two-bar answer

Check `music_chord(notes="C4 E4 G4", key="C")` before choosing a bass note. On a disposable copy in 4/4 with an eighth-note unit, try `music_write(piece=copy_id, abc="C2 E2 G2 z2 | A2 G2 E4 |", mode="append")`. Each bar takes eight units. Confirm the intended voice and starting bar in the updated score.

Listen to the transition from the previous bar and the release after the final E. For a different answer, change the pickup or final rest before changing the instrument. Compare at matched playback gain. Keep the original score available until the new phrase is accepted.

## Replace a measure safely

The default mode is replace. Without bars it replaces the entire named tracks. Make a copy and check the voice name. On the two-bar example above try `music_write(piece=copy_id, abc="D2 F2 A2 z2 |", bars="1-1", mode="replace")`. Verify that bar two still starts on A and ends on E. Use add for an overlay and append for a continuation. In ABC, [CEG]2 sounds together, A2-A2 ties two notes, z2 rests and (3abc plays a triplet. A comma lowers a note by one octave.

## Find a sound and exchange notes

Ask `music_instrument(action="list")` and then `music_instrument(action="presets", instrument=instrument_id)`. Choose use for the intended track, inspect its ranges with show and pass only supported values to set. Keep a new preset under its own name. Export notes locally with `music_midi(action="export", piece=copy_id, send=False)`.

## Recover an ACE take

For lyrics alone return text. For a requested recording use `music_ace(action="generate", caption=direction, lyrics=lyrics, wait=False, send=False)`. Leave duration unset unless requested. If the connection breaks, locate the job via `music_ace(action="list", send=False)`. A complete status and a readable file establish delivery readiness. Keep the original job_id for retake with seconds, stems or midi. A score's piece ID belongs to a different library.

## Verification

For generated audio use music_ace with separate musical direction and lyrics. Preserve the job ID, seed, tempo and structure. Check the result before a retake or stem export. Keep editable score, MIDI and rendered audio distinct. Send only the requested files.
