---
kind: doc
title: CollectX product overview
tags: [collectx, overview, architecture, dashboard, dialer, whatsapp, reports]
authority: 60
source: Engineering handbook
effective_from: 2025-01-15
---
CollectX is the in-house collections platform used by ~120 tele-calling agents across two centres (Pune, Jaipur).

Modules:
- **Accounts**: borrower accounts, dues, bucket (DPD 0-30, 31-60, 61-90, 90+).
- **Payments**: payments posted from the payment gateway and branch deposits; a bounced cheque or failed NACH is posted as a reversal.
- **Dashboard** (`collectx/dashboard.py`): daily collected amount, efficiency, reversals, per-agent leaderboard. API: `GET /api/dashboard/summary?date=YYYY-MM-DD`.
- **Dialer** (`collectx/dialer.py`): click-to-call and auto-dialer with calling-hours rules from `config/calling_hours.yaml`. API: `POST /api/dialer/call`.
- **WhatsApp notifications** (`collectx/whatsapp.py`): payment reminders via an approved template; requires borrower opt-in.
- **Reports** (`collectx/reports.py`): daily CSV export for Finance.

Logs are structured JSON lines in `logs/collectx.log`. The read replica is `data/collectx.db` (SQLite in the sandbox).
