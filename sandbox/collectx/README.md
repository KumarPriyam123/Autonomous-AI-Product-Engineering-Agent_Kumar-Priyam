# CollectX (sandbox)

A small but realistic debt-collections app that CredResolve's agent investigates and fixes.
It stands in for "production": it has its own code, config, logs, a read-only
replica database, an HTTP API and a test suite. The agent may only change code in
this folder, only on a branch, and only through a pull request.

| Module | File | What it does |
| --- | --- | --- |
| Dashboard | `collectx/dashboard.py` | Daily collected amount, reversals, efficiency, agent leaderboard |
| Ledger | `collectx/ledger.py` | Finance's source-of-truth daily totals |
| Dialer | `collectx/dialer.py` | Click-to-call with calling-hours rules from `config/calling_hours.yaml` |
| WhatsApp | `collectx/whatsapp.py` | Payment reminders through an approved template |
| EMI schedule | `collectx/emi.py` | Splits a loan amount into instalments |
| Reports | `collectx/reports.py` | Daily CSV export for Finance |
| API | `collectx/api.py` | FastAPI app exposing all of the above (read-only) |

```bash
python -m collectx.seed      # (re)build data/collectx.db and logs/collectx.log
python -m pytest tests -q    # run the suite
uvicorn collectx.api:app --port 8100
```

## Seeded issues (for the demo scenarios; the agent is not told about these)

See `SEEDED_ISSUES.md` (kept for reviewers; excluded from the agent's code search).
