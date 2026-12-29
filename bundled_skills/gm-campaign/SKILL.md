---
name: gm-campaign
description: Use this guide to start and run a campaign. Use gm_list to find the player's own campaign.
stage: core
tags: new campaign,start a campaign,game master
tools: gm_list, gm_select, gm_party, gm_create, gm_state, gm_campaign_create
author: Elysium
updated: 2026-12-28
---

# Start and run a campaign

## Before you start

Use gm_list to find the player's own campaign. In Telegram open the game menu, create a party, agree on a premise and character, then review the sheet. Add another hero through the party screen. The Mini App uses its world form and the desktop uses its game panel. Use the labels available in each client.

## Procedure

Sit at the table to play through ordinary messages. Ask the narrator for clarification or preview a proposed action. Only the player confirms it. Reopen stale choices. Leave the table to return to normal chat. Use the clock for waiting or sleep, the wardrobe for clothes and the backpack for item details.

## Check the selected party

Read `gm_list()` in the current chat. Check the selected key and keep spaces intact. Ask which party the player means if there is any doubt. After confirmation use `gm_select(campaign=party_id)`, then `gm_state(campaign=party_id)` to check the character and turn. A missing selection never implies the first or most recently played party. Stop if the session changes. Clear the selection with `gm_select(campaign="")`.

## Open a new table

Only create a party on request. For a blank sheet use `gm_party(title="Harbour Lights", tone="Quiet")`. It selects the new party. Collect the player's answers, then use `gm_create(player="Blue", name="Iris", role="Pilot")` for their character. Calling `gm_party()` without a title reads the selected party.

For an agreed setting and hero in one step, use `gm_campaign_create(campaign="dock", world="Pier", premise="Recover the chart", hero="Iris")` with the player's details. This explicit call keeps any previous selection. Confirm the new key before switching. Never create a second party to recover a failed selection.

For “drink my tonic”, check the selected hero, turn, current count and effect. Explain which hero would use one dose. Wait for confirmation. If the revision has changed, refresh the card and let the player decide again. Keep private notes out of shared replies.

## Host an in-game broadcast

Check the selected hero in a modern or future world with money. Open the broadcast panel to see the audience, task and equipment prices. Confirm purchases and use the current action once. Answering viewers advances the game clock. End the session and check the history before claiming any income. The audience, tips and patrols exist only inside this campaign. Keep real streaming services and payments out of play.

## Verification

Keep player decisions separate from narration. Resolve rules once and describe confirmed outcomes. On interruption retry the pending scene without repeating the move or charging twice. Preserve party boundaries and never reveal hidden notes.
