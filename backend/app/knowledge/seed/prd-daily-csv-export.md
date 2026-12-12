---
kind: prd
title: "PRD (approved): Daily collection report export"
tags: [reports, export, csv, finance, prd]
authority: 70
source: Case CR-1004, approved by Meera Nair (Head of Collections) on 2026-11-20
effective_from: 2026-11-20
---
Problem: Finance and Ops reconcile collections manually from screenshots.
Agreed decisions:
1. `export.format`: CSV (agreed by Rahul Verma, Finance).
2. `export.frequency`: once daily at 07:00 IST for the previous day (agreed by Rahul Verma, Finance; rationale: matches ledger close).
3. `export.access`: Finance and Ops managers only.
Success metric: manual reconciliation time down from ~2 h/day to < 15 min/day.
