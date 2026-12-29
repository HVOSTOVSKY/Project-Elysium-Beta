---
name: data-analysis
description: Use this guide to analyze a dataset. State the decision, population, units, observation interval and denominator.
stage: tested
tags: data analysis,analyze data,dataset,spreadsheet
tools: sandbox_run, sandbox_write
author: Elysium
created: 2026-09-22
updated: 2026-12-28
---

# Analyze a dataset

## Before you start

State the decision, population, units, observation interval and denominator. Preserve the source. Inspect encoding, schema, row counts, missing values, duplicate keys and outliers before aggregating.

## Procedure

Write reproducible transformations. Measure how many rows each join adds or drops. Compare medians, ranges and subgroup sizes alongside averages. Explain sampling limits and keep observed associations separate from causal claims.

## Make the calculation reproducible

Inspect encoding, delimiter, row count, types and key uniqueness before grouping. Write down the unit of observation and the denominator of each rate. Compare totals before and after a join. Separate missing values, measured zero and filtered rows. Test one group by hand and compare it with the aggregate. Round at presentation time. Use a time axis for change, sorted bars for a comparison and a table for exact values. Keep the query or script with the result and document any excluded rows.

## Reconcile a small sample

For readings 3, missing and 9, `sandbox_run(code="x = [3, None, 9]\ny = [n for n in x if n is not None]\nprint(len(x), len(y), sum(y) / len(y))")` should print 3, 2 and 6.0. Counting the absent reading as zero would change the mean to 4. Report how many observations were excluded. Handle an empty group explicitly.

Once the calculation is checked, use `sandbox_write(path=new_script_path, content=analysis_code)` for a new script when a saved analysis is requested. Save the units, missing-value rule and input version alongside the result. Verify any joined total against the source before rounding.

## Verification

Recalculate one key figure independently and reconcile totals with the input. Give the result, uncertainty and the assumption most likely to change the conclusion. Include the query or script when the user needs to reproduce it.
