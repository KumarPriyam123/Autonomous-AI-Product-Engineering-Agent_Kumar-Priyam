# Seeded issues (reviewer reference, hidden from the agent)

The agent's code-search and file-read tools exclude this file.

1. **Dashboard counts reversed payments and groups by UTC day** (Scenario 1)
   - `dashboard.daily_summary` sums every payment, including `status = 'reversed'`,
     and buckets by the UTC date of `paid_at` instead of the IST date.
   - Evidence: `/api/dashboard/summary?date=2026-12-10` disagrees with `/api/ledger/daily?date=2026-12-10`;
     the gap equals reversals for that IST day plus payments made 00:00-05:30 IST.
   - Correct fix: filter `status = 'success'` and convert to Asia/Kolkata before taking the date.

2. **Calling window after 19:00 is intentional** (Scenario 3)
   - `dialer.can_call` blocks calls outside 08:00-19:00 IST from `config/calling_hours.yaml`.
   - This mirrors the RBI recovery-agent rule; `config/history.jsonl` shows Compliance set it on 2022-08-12.
   - Correct outcome: reclassify as config/compliance, no code change.

3. **EMI schedule does not add up** (Scenario 5)
   - `emi.split_amount(1000, 3)` returns `[333.33, 333.33, 333.33]` (sum 999.99).
   - Obvious fix (round each instalment up) breaks `test_schedule_never_overcharges`.
   - Correct fix: keep equal rounded instalments and put the remainder on the last one.

4. **WhatsApp reminders failing: template paused** (unseen-style problem)
   - `config/whatsapp.yaml` still points at `payment_reminder_v2`, which the provider paused (error 132001)
     since a release on 2026-11-28 copied the staging config back (see `config/history.jsonl`). Config issue, not code.

5. **Dialer slow in the evening for one carrier** (unseen-style problem)
   - Logs show `dialer.connect` latency > 6 s for carrier `TelcoB` between 17:00-19:00 IST; other carriers normal.
   - Operational issue with the telephony provider, not code.
