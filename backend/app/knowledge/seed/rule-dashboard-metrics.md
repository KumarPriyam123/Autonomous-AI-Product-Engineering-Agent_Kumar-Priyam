---
kind: business_rule
title: Collection dashboard metric definitions
tags: [dashboard, collections, metrics, reporting, finance]
authority: 80
source: Finance & Ops metric glossary v3 (approved by Finance Controller)
effective_from: 2025-04-01
---
- **Collected amount (day)**: sum of `payments.amount` where `status = 'success'` and the payment is not reversed, for payments whose `paid_at` falls on that calendar day in **IST (Asia/Kolkata)**.
- **Reversed / bounced** payments (`status = 'reversed'`) must be excluded from collected amount and shown separately as "Reversals".
- **Collection efficiency** = collected amount / amount due for the period, rounded to 1 decimal place at the end (never round intermediate values).
- **Promise-to-pay (PTP) kept rate** = PTPs with a matching payment within 3 days / all PTPs due.
- The Finance ledger is the source of truth. The dashboard must match the ledger to the rupee for any closed day.
