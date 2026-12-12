---
kind: doc
title: WhatsApp reminder pipeline
tags: [whatsapp, notifications, templates, opt-in, delivery]
authority: 60
source: Engineering handbook
effective_from: 2025-06-01
---
- Reminders are sent through the WhatsApp Business provider using pre-approved templates (`payment_reminder_v3`).
- A message is only sent if the borrower has `whatsapp_opt_in = 1`.
- Delivery status comes back via webhook: `sent`, `delivered`, `read`, `failed`. Failures carry a provider error code (e.g. `131026` = recipient not on WhatsApp, `132001` = template not approved / paused).
- The send log is the `whatsapp_messages` table; errors are also in `logs/collectx.log` with `module = "whatsapp"`.
