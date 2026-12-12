# Architecture

CredResolve is one modular Python service plus a React web app. Every request becomes a **case**: a durable record of
the conversation, what is known (facts with sources), the classification history, evidence, decisions and actions.
A single **case orchestrator** runs an LLM function-calling loop over that state. At each step the model proposes the
next action and a deterministic **policy engine** decides whether it is allowed, needs a human approval, or is refused.

```
 Web app (React)  ──REST + SSE──►  API (FastAPI, JWT, RBAC)
                                        │
                                        ▼
                               Case orchestrator ──► Context builder (facts, summary, recent turns, knowledge)
                                        │
                                  Gemini (google-genai)  ◄── tiered models, retries, circuit breaker, cost
                                        │  proposes tool calls
                                        ▼
                                  Policy engine (policy.yaml) ── allow / needs_approval / deny
                                        │
                                        ▼
                                  Tool gateway ── validation, fault injection, timing, evidence
                     ┌──────────────┬──────┴───────┬───────────────┬──────────────┐
                     ▼              ▼              ▼               ▼              ▼
               Knowledge base   CollectX logs   CollectX DB     CollectX code   GitHub PRs
               (rules, docs,    (JSON lines)    (read-only)     + test runner   (sandbox only)
                past cases)
                                        │
                                        ▼
                     Database: cases, facts, classifications, evidence, agent trace,
                     PRDs/decisions/conflicts, approvals, tickets, follow-ups, audit chain
```

## Principles

1. **The LLM proposes, the policy disposes.** The model chooses actions dynamically; code enforces permissions,
   budgets and approval gates. Flexible behaviour without unsafe behaviour.
2. **State lives in the database, not the prompt.** Each model call gets context assembled fresh from structured
   case state, so cases survive restarts and long gaps between messages.
3. **Every decision is a record.** Classifications, facts and PRD decisions are append-only rows that point at what
   they replace. Nothing is silently overwritten; history is auditable and revisable.
4. **No production writes exist.** There is no tool that changes production. Fixes land only as pull requests.

## Components (Phase 1 status)

| Component | File(s) | Status |
| --- | --- | --- |
| Settings | `backend/app/config.py` | done |
| Data model (22 tables) | `backend/app/models.py` | done |
| Auth (JWT) + RBAC permission table | `backend/app/core/security.py`, `core/rbac.py` | done |
| Hash-chained audit log | `backend/app/core/audit.py` | done |
| Live events (SSE) | `backend/app/core/events.py`, `api/cases.py` | done |
| Fault injection | `backend/app/core/faults.py` | done (flags); wired into tools in Phase 2-3 |
| LLM layer | `backend/app/llm/` (base, gemini, fake, router) | done |
| Tool registry / gateway | `backend/app/agent/tools/registry.py` | done; tools added Phase 2-5 |
| Policy engine | `backend/app/agent/policy.py`, `policy.yaml` | done |
| Background dispatch | `backend/app/agent/dispatch.py` | done |
| Case orchestrator (agent loop) | `backend/app/agent/orchestrator.py` | placeholder, Phase 2 |
| Knowledge base | `backend/app/knowledge/seed/`, `models.KnowledgeItem` | seeded; search in Phase 3 |
| Sandbox app | `sandbox/collectx/` | done |
| Web app | `frontend/` | shell + core screens; more per phase |

## Data model

Rows that record a decision are append-only and point at what they replace:

| Table | Purpose |
| --- | --- |
| `users` | People and their role; `profile` holds requester memory across conversations |
| `cases`, `messages`, `case_participants` | The request, its conversation and stakeholders |
| `case_facts` | Known facts with value, confidence, source (message, evidence, knowledge, human), superseded chain |
| `classifications` | Versioned label + rationale + evidence; `superseded_by` keeps history |
| `hypotheses`, `evidence` | Bug investigation state and tool outputs |
| `agent_runs`, `agent_steps` | The trace: every model and tool call with tokens, cost, latency, outcome |
| `fix_attempts` | Each patch, its diff, test output and PR |
| `prds`, `decisions`, `conflicts` | Versioned PRD built from agreed decisions; contradictions become conflict records |
| `approvals`, `tickets`, `followups`, `notifications` | Ownership after the first answer |
| `knowledge_items`, `feedback` | Organisational knowledge with authority and validity dates; human corrections |
| `audit_log` | Hash-chained record of every action |
| `eval_runs`, `eval_results`, `fault_flags` | Evaluation results and fault injection switches |

## Security

- JWT bearer auth; the SSE endpoint also accepts `?access_token=` because `EventSource` cannot set headers.
- Permissions are a single table (`core/rbac.py`) checked by every endpoint. The tool gateway checks the case
  requester's role again, so the agent never acts with more rights than the person it works for.
- The sandbox database is opened read-only; PII columns are masked by the SQL tool (Phase 3).
- Secrets only come from environment variables.

## LLM layer

`llm/router.py` routes by tier (cheap / agent / strong), retries with exponential backoff, opens a circuit breaker
after repeated failures, prices every call, and repairs invalid JSON once before failing safely. The agent never
imports the Gemini SDK directly, so swapping models or providers is a config change. Automatic function calling is
disabled on purpose so every tool call passes the policy engine first.
