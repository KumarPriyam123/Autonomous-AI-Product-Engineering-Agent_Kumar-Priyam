---
kind: resolved_case
title: "Resolved: dashboard showed yesterday's numbers until noon"
tags: [dashboard, cache, stale-data, bug]
authority: 50
source: Case CR-0912 (resolved 2026-07-14)
effective_from: 2026-07-14
---
Symptom: the collection dashboard kept showing the previous day's totals until ~12:00.
Root cause: summary cache TTL was 12 hours and was keyed by date computed in UTC.
Fix: cache TTL reduced to 5 minutes and the cache key now uses the IST date. PR #41.
Lesson: anything that groups by day must use IST (Asia/Kolkata), not UTC.
