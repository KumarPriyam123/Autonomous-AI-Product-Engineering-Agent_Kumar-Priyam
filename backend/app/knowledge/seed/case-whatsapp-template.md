---
kind: resolved_case
title: "Resolved: customers not receiving WhatsApp reminders (template paused)"
tags: [whatsapp, config, template, operational]
authority: 50
source: Case CR-0977 (resolved 2026-10-03)
effective_from: 2026-10-03
---
Symptom: no reminders delivered since the morning; send log full of `failed`.
Root cause: provider paused template `payment_reminder_v2` after a quality rating drop (error 132001). Not a code bug.
Resolution: switched to the approved `payment_reminder_v3` template in config; Ops informed. Classified as configuration/operational.
