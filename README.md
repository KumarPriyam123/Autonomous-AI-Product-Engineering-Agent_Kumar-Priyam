# CredResolve

**An autonomous AI product and engineering agent.** Business and operations teams describe a problem in plain
language ("the collection dashboard is showing incorrect numbers"). CredResolve works out what they mean, asks only
what it cannot find out itself, classifies the request, and then owns it: it investigates and fixes bugs with a pull
request, turns feature asks into an approved PRD and tickets, and follows up until the requester confirms the problem
is solved.

> Status: **Phase 1 of 7 (foundation)**. The platform skeleton, data model, security, LLM layer, policy engine,
> sandbox app and web UI are in place. The agent loop itself lands in Phase 2. See [docs/ROADMAP.md](docs/ROADMAP.md).

## What is in the repo

| Path | What it is |
| --- | --- |
| `backend/` | FastAPI platform: API, data model, RBAC, audit chain, Gemini client, tool registry, policy engine |
| `backend/app/agent/policy.yaml` | Every rule about what the agent may do, editable without code changes |
| `backend/app/knowledge/seed/` | The organisation's knowledge base: business rules, docs, past cases, an approved PRD |
| `sandbox/collectx/` | CollectX, a small collections app the agent investigates and fixes (code, config, logs, DB, tests) |
| `frontend/` | React web app |
| `docs/` | Architecture, decision log, roadmap, limitations |

## Run it locally

Requirements: Python 3.12+, Node 22+.

```bash
cp .env.example .env          # add GEMINI_API_KEY (or set LLM_PROVIDER=fake to click around offline)
make setup                    # venv, Python + npm deps, builds the sandbox data
make api                      # terminal 1: API on http://localhost:8000
make web                      # terminal 2: web app on http://localhost:5173
```

Or with Docker: `docker compose up --build`, then open http://localhost:8000.

Sign in with any demo persona (password `demo1234` for all), then open **Demo scenarios** to start any of the five scenarios with one click: *live* with Gemini when `GEMINI_API_KEY` is set, otherwise a paced *scripted replay* through the real agent loop, tools and sandbox. Press ⌘K / Ctrl+K anywhere to jump to a screen or case.

| Persona | Role | Use it to |
| --- | --- | --- |
| Priya Sharma | requester (Ops) | raise issues, answer the agent, confirm fixes; ask for hourly Excel on CR-1004 to trigger a conflict |
| Rahul Verma | requester (Finance) | owns CR-1004 (approved daily CSV export); the other side in the conflict demo |
| Ananya Iyer | product manager | shape PRDs, resolve conflicts, override classifications |
| Vikram Rao | engineer | review fix PRs, take escalations |
| Meera Nair | approver | approve PRDs in the approvals inbox |
| Arjun Mehta | compliance | own regulatory rules (calling hours) |
| Platform Admin | admin | fault injection, audit verification, evals |

## Tests

```bash
make test        # platform tests (fake LLM, no key needed) + CollectX sandbox tests

# No Gemini key yet? Replay the five scenarios with scripted model decisions (real tools, rules and tests):
cd backend && LLM_PROVIDER=fake python -m app.demo.replay   # or pick: dashboard productivity calling_hours conflict emi
                                                            # add 'emi --forced-failure' for the escalation path
cd backend && LLM_PROVIDER=fake python -m app.demo.replay ownership   # all five, then merge / validate / tickets / feedback / memory / follow-ups
```

## Configuration

All settings are environment variables; see [.env.example](.env.example). The important ones:

| Variable | Default | Notes |
| --- | --- | --- |
| `GEMINI_API_KEY` | (empty) | Required for the real agent. Never commit it. |
| `LLM_MODEL_AGENT` | `gemini-4-hydrogen` | Main agent loop (available on the free tier) |
| `LLM_MODEL_STRONG` | `gemini-4-neon` | Hard root-cause analysis and eval judging (paid tier) |
| `LLM_MODEL_CHEAP` | `gemini-3.5-flash-lite` | Summaries, fact extraction, duplicate checks |
| `DATABASE_URL` | SQLite file | Any SQLAlchemy URL; PostgreSQL for deployment |
| `GITHUB_TOKEN` | (empty) | Lets the agent open real PRs against `sandbox/collectx` |
| `GITHUB_WEBHOOK_SECRET` | (empty) | HMAC secret for `POST /api/webhooks/github` (pull_request events); required outside `APP_ENV=dev` |
| `FOLLOWUP_SCHEDULER` | `true` | Background follow-up loop; timings live in `backend/app/agent/policy.yaml` (`followups:`) |

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Decision log](docs/DECISIONS.md)
- [Roadmap and build phases](docs/ROADMAP.md)
- [Known limitations](docs/LIMITATIONS.md)
- [CollectX sandbox](sandbox/collectx/README.md)
