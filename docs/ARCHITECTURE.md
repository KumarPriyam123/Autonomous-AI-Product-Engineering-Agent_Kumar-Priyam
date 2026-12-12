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

## Components (status after Phase 4)

| Component | File(s) | Status |
| --- | --- | --- |
| Settings | `backend/app/config.py` | done |
| Data model (22 tables) | `backend/app/models.py` | done |
| Auth (JWT) + RBAC permission table | `backend/app/core/security.py`, `core/rbac.py` | done |
| Hash-chained audit log | `backend/app/core/audit.py` | done |
| Live events (SSE) | `backend/app/core/events.py`, `api/cases.py` | done |
| Fault injection | `backend/app/core/faults.py` | done; tool faults and `llm_malformed` wired into the loop |
| LLM layer | `backend/app/llm/` (base, gemini, fake, router) | done |
| Tool registry / gateway | `backend/app/agent/tools/registry.py` | done; provider-portable schemas |
| Conversation + decision tools | `agent/tools/conversation.py`, `decisions.py` | done: ask_user, record_fact, update_summary, notify, set_classification, escalate, find_similar_cases, search_knowledge |
| Policy engine | `backend/app/agent/policy.py`, `policy.yaml` | done |
| Background dispatch | `backend/app/agent/dispatch.py` | done |
| Case orchestrator (agent loop) | `backend/app/agent/orchestrator.py` | done |
| Context builder | `backend/app/agent/context.py` | done |
| Stage prompts | `backend/app/agent/prompts.py` | done |
| Shared case actions | `backend/app/agent/actions.py` | done (used by tools and the override API) |
| Knowledge base | `backend/app/knowledge/seed/`, `knowledge/search.py` | done: BM25 + authority + validity, optional Gemini embeddings |
| Sandbox access layer | `backend/app/sandbox/` | done: path guard (answer key hidden), read-only SQL with authorizer masking, log queries, temp-copy test runner |
| Investigation tools | `agent/tools/investigation.py` | done: query_logs, query_db_readonly, call_api_readonly, search_code, read_file, get_config, get_config_history, get_business_rule, add/update_hypothesis, conclude_investigation |
| Fix tools | `agent/tools/fixing.py`, `integrations/github.py` | done: propose_fix, run_tests, open_pr (GitHub REST or local patch), automatic escalation after the last failed attempt |
| Investigation API + UI | `GET /api/cases/{id}/investigation`, `frontend/src/components/investigation.tsx` | done: hypothesis board, evidence cards, fix attempts with diff and test output, finding and PR cards in chat |
| Product rules | `agent/product.py` | done: decisions (proposed / agreed, who may agree), conflicts, PRD versions rebuilt from decisions, approval and ticket preconditions, PRD diff |
| Product tools | `agent/tools/product.py` | done: propose_decision, raise_conflict, update_prd, request_approval, create_ticket |
| Product API | `api/product.py` | done: `GET /api/cases/{id}/product`, `GET /api/cases/{id}/prd/diff`, `GET /api/conflicts`, `POST /api/conflicts/{id}/resolve`, `GET /api/approvals`, `POST /api/approvals/{id}/decide`, `GET /api/inbox/summary` |
| Product UI | `frontend/src/components/product.tsx`, `pages/Approvals.tsx` | done: PRD document with versions and diff, decision log, conflict resolution, tickets, approvals inbox, chat cards |
| Scripted demo | `backend/app/demo/` | done: offline replay of all five scenarios (`scripted.py`, `product_flows.py`); CR-1004 seed (`product_seed.py`) |
| Sandbox app | `sandbox/collectx/` | done |
| Web app | `frontend/` | shell + core screens; more per phase |

## The agent loop (Phase 2)

```
trigger (new case, message, override)  ->  dispatch (one run per case, queued)
  run_case: AgentRun row, case.agent_busy = true
  loop (max_steps_per_run LLM calls):
    case cost >= budget?            -> escalate with a message (never silent)
    system = stage prompt + CASE STATE block (summary, classification, facts, requester profile, knowledge titles)
    turns  = transcript (newest first until the token budget) + this run's model/tool turns
    tools  = policy.tools_for_stage(stage), each with an optional "why" argument
    response = router.generate(tier="agent")        LLMError -> escalate to admin
    persist llm step (tokens, cost, latency)
    malformed output?  -> repair prompt (max 2), then escalate
    plain text?        -> post as reply, end run
    for each call (ask_user / escalate last):
        policy.check -> deny: step + reason fed back to the model
                     -> needs_approval: approvals row, stage awaiting_approval, end run
                     -> allow: registry.execute (fault injection, validation, timing), step row
    ask_user / escalate / approval -> end run
```

Every step commits before its SSE event is published, so the UI never refetches stale state. Requirement gathering
is driven by the intake prompt (information needs per case type, vague-word challenges, max two questions, explicit
sufficiency statement) and enforced in code where it matters: `ask_user` rejects a question whose fact is already
known (confidence >= 0.6), that targets the requester's profile, or that repeats an answered question.
Classification is append-only: each call writes a new version, links the previous one through `superseded_by`,
posts an inline system message, and moves the case to the next stage. A human override
(`POST /api/cases/{id}/classification/override`, permission `classification.override`) is stored the same way plus a
`feedback` row; the agent may only overturn it with new evidence.

## Product path (Phase 4)

```
feature / enhancement -> stage product
  problem, users, workaround, impact, metric first (tools before questions: knowledge, read replica)
  propose_decision  -> proposed (agent idea or unconfirmed ask)
                    -> agreed only with a cited message from the requester, a PM or an approver
                    -> refused if it contradicts an agreed decision  => raise_conflict
  raise_conflict    -> conflicts row (open), new input kept as a proposal, agreed one stays active,
                       PM + approver + both sides notified, conflict card in chat
  PM / approver     -> POST /api/conflicts/{id}/resolve: keep_existing | accept_new | combine
                       (losers superseded / rejected, never deleted) -> agent woken (conflict_resolved)
  update_prd        -> new version: narrative from the model, requirements / proposed / conflicts from the table
  request_approval  -> refused with open conflicts, no agreed requirement, metric or acceptance criteria
                       -> approvals row, stage awaiting_approval, end of turn
  approver          -> POST /api/approvals/{id}/decide -> PRD approved (or changes requested), stage restored,
                       agent woken (approval)
  create_ticket     -> only from an approved PRD with no open conflict -> stage tracking
```

The same rules apply in `tracking` and `awaiting_approval`: input that arrives while work is in flight still goes
through decisions and conflicts, and changed requirements need a new approved version before new tickets.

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
