---
kind: business_rule
title: Calling hours for recovery calls (RBI)
tags: [dialer, compliance, calling-hours, rbi, recovery]
authority: 95
source: RBI circular "Outsourcing of Financial Services - Responsibilities of regulated entities employing Recovery Agents", 12 Aug 2022
effective_from: 2022-08-12
---
Recovery agents and the dialer must not call borrowers before 08:00 or after 19:00 local time (IST, Asia/Kolkata).

- The CollectX dialer enforces this through `config/calling_hours.yaml` (`start: "08:00"`, `end: "19:00"`, `timezone: Asia/Kolkata`).
- A call attempt outside the window is blocked with error code `CALL_WINDOW_CLOSED` and logged at INFO level. This is intended behaviour, not a bug.
- Exceptions (for example a borrower who explicitly asked to be called later) require written approval from Compliance and must be recorded on the account. Engineering must never widen the window without a Compliance approval.
- Owner: Compliance (Arjun Mehta).
