# CredResolve

**An autonomous AI product and engineering agent.** Business and operations teams describe a problem in plain
language ("the collection dashboard is showing incorrect numbers"). CredResolve works out what they mean, asks only
what it cannot find out itself, classifies the request, and then owns it: it investigates and fixes bugs with a tested
pull request, turns feature asks into an approved PRD and tickets, and follows up until the requester confirms the
problem is solved.

## Live demo

**[credresolve-app.mangofield-cd719088.eastasia.azurecontainerapps.io](https://credresolve-app.mangofield-cd719088.eastasia.azurecontainerapps.io)**, running on Azure Container Apps (East Asia) with PostgreSQL.

1. Pick any persona on the sign-in screen. Every demo account uses the password **`demo1234`**.
2. Open **Demo scenarios** and start any of the five situations from the brief with one click.
3. Switch persona (sign out, pick another) to see the same case as the requester, PM, engineer or approver.

The live app runs the real agent on Gemini, with NVIDIA NIM as a fallback when the free Gemini quota runs out, so
a live run can take a minute or two per step. Every merge to `main` rebuilds the image and redeploys it automatically
through [GitHub Actions](.github/workflows/publish-and-deploy.yml), so the link always shows the latest `main`.

**Start here:** [Demo script](docs/DEMO_SCRIPT.md) · [Live session playbook](docs/LIVE_SESSION_PLAYBOOK.md) ·
[Architecture](docs/ARCHITECTURE.md) · [Evaluation](docs/EVALS.md) and [results](docs/EVAL_RESULTS.md) ·
[Deploy to Azure](docs/DEPLOY_AZURE.md)

![A bug case: the agent's conversation with the requester, the stage rail, and what the agent knows](docs/screenshots/case-conversation.png)

## How it works in one minute

1. A requester writes a problem in plain words. The agent checks the knowledge base, data and logs **before**
   asking, then asks at most two sharp questions and challenges vague words ("incorrect", "slow", "need AI").
2. It classifies the request (bug, feature, enhancement, config, duplicate) with a reason, and **reclassifies on
   evidence** later; every version is kept.
3. **Bugs:** hypotheses tested with read-only tools against CollectX (logs, SQL, API, code, config history), a fix
   proposed as edits, the sandbox's tests run, then a pull request. Up to three attempts, then escalation with a report.
   **Config / intended behaviour:** explained with the rule behind it, no code change.
   **Features:** problem, users, impact and a success metric first, alternatives offered, a versioned PRD, conflicts
   with agreed decisions raised (never overwritten), approval, tickets.
4. It **owns** the case: chases approvals and answers, tracks tickets and PRs, asks the requester to confirm, reopens
   when it isn't solved, and turns corrections into lessons.
5. **The LLM proposes, the policy disposes:** every tool call passes a YAML policy engine (roles, budgets, approvals,
   forbidden tools). There is no tool that writes production. Every step is traced with cost and latency, and the
   audit log is hash-chained.

## A tour of the app

| | |
| --- | --- |
| ![Sign in as a demo persona](docs/screenshots/login.png) **Sign in.** Seven personas, one per role, so you can see the same case from the requester's, PM's, engineer's and approver's side. | ![Role home for an engineer](docs/screenshots/home.png) **Role home.** What needs this person now: escalations, fixes to review, blocked tickets, sign-offs. |
| ![Investigation tab with hypotheses, evidence and the fix diff](docs/screenshots/case-investigation.png) **Investigation.** Competing hypotheses, each tied to evidence (SQL, logs, code), and every fix attempt with its diff and test output. | ![A versioned PRD with decisions and conflicts](docs/screenshots/case-prd.png) **Product work.** Versioned PRDs built only from agreed decisions; conflicting asks are raised for a person to resolve. |
| ![The tickets board](docs/screenshots/tickets.png) **Tickets.** Work created from approved PRDs; the agent chases blockers and asks the requester to confirm when everything is done. | ![The five demo scenarios](docs/screenshots/demo-scenarios.png) **Demo scenarios.** The five situations from the brief, each one click: live on Gemini or as a paced scripted replay. |
| ![Evaluation results across 25 scenarios](docs/screenshots/evaluations.png) **Evaluations.** 25 scenarios (the five from the brief, variants with injected faults, unseen problems), deterministic checks plus an LLM judge. | ![Insights: outcomes, corrections, cost and latency](docs/screenshots/insights.png) **Insights.** Resolution, override and reopen rates, the learning loop, follow-ups, cost and latency, computed from the trace. |
| ![The knowledge base: business rules, docs, resolved cases, PRDs and lessons](docs/screenshots/knowledge.png) **Knowledge.** What the agent reads before it asks anyone: business rules with their source, docs, past resolutions, approved PRDs, and lessons learned from human corrections. | ![Control room: fault injection, follow-up scheduler, audit chain and agent configuration](docs/screenshots/control-room.png) **Control room.** Switch on faults (logs down, slow API, failing tests) to watch the agent retry or escalate, fire follow-ups now, and verify the hash-chained audit log. |

The interface is a light, dense working surface set in Geist, with one ink-blue accent for what is interactive.
Colour is kept for meaning (case type, state, risk), so the screens read at a glance. It works down to phone width
(<a href="docs/screenshots/mobile.png">mobile screenshot</a>).

## Architecture

One modular Python service and a React web app. Every request becomes a **case**, a durable record of the
conversation, facts (with sources), classification history, evidence, decisions and actions. A case orchestrator runs
a hand-written function-calling loop over that state; a deterministic policy engine decides whether each proposed
action is allowed, needs a human approval, or is refused. More detail in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

```
 Web app (React, Vite, Tailwind)  ──REST + SSE──►  API (FastAPI, JWT, RBAC)
                                                      │
                                                      ▼
                                   Case orchestrator ──► context builder (facts, summary, recent turns, knowledge)
                                                      │
                              Gemini (tiered models, fallbacks, retries, cost tracking)
                                                      │  proposes tool calls
                                                      ▼
                                   Policy engine (policy.yaml): allow / needs approval / deny
                                                      │
                                                      ▼
                                   Tool gateway: validation, fault injection, timing, evidence
                  ┌───────────────┬──────────────┬────┴─────────┬────────────────┬──────────────┐
                  ▼               ▼              ▼              ▼                ▼              ▼
             Knowledge base   CollectX logs  CollectX DB   CollectX code    GitHub PRs     People
             (rules, docs,    (JSON lines)   (read-only)   + test runner    (sandbox only) (questions,
              past cases)                                                                   approvals)
                                                      │
                                                      ▼
                    PostgreSQL / SQLite: cases, facts, classifications, evidence, agent trace, PRDs,
                    decisions, conflicts, approvals, tickets, follow-ups, hash-chained audit log
```

| Layer | Stack |
| --- | --- |
| Agent runtime | Python 3.12, FastAPI, SQLAlchemy, Google Gen AI SDK (Gemini), NVIDIA NIM as a fallback provider |
| Web app | React 19, TypeScript, Vite, Tailwind CSS 4, TanStack Query, Geist |
| Sandbox | CollectX, a small collections app with real code, config, logs, a database and a pytest suite |
| Deployment | Azure Container Apps, PostgreSQL Flexible Server, Key Vault (Bicep), image on GitHub Container Registry, GitHub Actions deploy on every merge to `main` |

## What is in the repo

| Path | What it is |
| --- | --- |
| `backend/` | FastAPI platform: API, data model, RBAC, audit chain, Gemini client, tool registry, policy engine |
| `backend/app/agent/policy.yaml` | Every rule about what the agent may do, editable without code changes |
| `backend/app/knowledge/seed/` | The organisation's knowledge base: business rules, docs, past cases, an approved PRD |
| `backend/evals/` | Eval harness: 25 scenario files, simulated requester, deterministic metrics, LLM judge |
| `deploy/azure/` | Bicep template and `deploy.sh` for Azure Container Apps + PostgreSQL + Key Vault |
| `sandbox/collectx/` | CollectX, a small collections app the agent investigates and fixes (code, config, logs, DB, tests) |
| `frontend/` | React web app (design tokens in `frontend/src/index.css`) |
| `docs/screenshots/` | Screenshots of the current UI used in this README |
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

# Evaluation (docs/EVALS.md)
cd backend && python -m evals run                         # scripted: 6 replayable scenarios, no key
cd backend && python -m evals run --mode live --report    # all 25 on Gemini, rewrites docs/EVAL_RESULTS.md
```

## Deploy

The [live demo](#live-demo) was created once with the deploy script, from Azure Cloud Shell:

```bash
export GEMINI_API_KEY=...       # after `az login` (or in Azure Cloud Shell)
./deploy/azure/deploy.sh        # Container Apps + PostgreSQL + Key Vault, ~15 min; asks for optional NVIDIA / GitHub keys
```

After that, nobody runs anything by hand. On every push to `main`,
[publish-and-deploy.yml](.github/workflows/publish-and-deploy.yml) builds the image, pushes it to
`ghcr.io/kumarpriyam123/credresolve`, points the container app at the new image and waits for `/api/health`.
It signs in to Azure with a managed identity and a GitHub federated credential, so no Azure password is stored in
GitHub; the app's secrets, database and URL stay as the deploy script set them.

Step by step, costs, the one-time auto-deploy setup and operations: [docs/DEPLOY_AZURE.md](docs/DEPLOY_AZURE.md).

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

- [Demo script for the five scenarios](docs/DEMO_SCRIPT.md)
- [Live session playbook: faults, contradictions, policy changes](docs/LIVE_SESSION_PLAYBOOK.md)
- [Evaluation method](docs/EVALS.md) and [latest results](docs/EVAL_RESULTS.md)
- [Deploying to Azure](docs/DEPLOY_AZURE.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Decision log](docs/DECISIONS.md)
- [Roadmap and build phases](docs/ROADMAP.md)
- [Known limitations](docs/LIMITATIONS.md)
- [CollectX sandbox](sandbox/collectx/README.md)
